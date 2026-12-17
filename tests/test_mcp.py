"""Tests for cfx mcp (copperfox.mcp): the cfx commands as tools of an MCP server."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import altium_monkey as am
import jsonschema_rs  # comes with altium-monkey

from copperfox.cli import build_parser
from copperfox.mcp import server as server_module
from copperfox.mcp.server import NOT_INITIALIZED, PROTOCOL_VERSIONS, Server
from copperfox.mcp.tools import OUTPUT_SCHEMA, ToolInputError, tools_from_parser

EXPECTED_TOOLS = {
    "version",
    "doctor",
    "sch_apply_job",
    "pcb_route",
    "pcb_millpath",
    "pcb_place",
    "pcb_pour_gnd",
    "pcb_repour",
    "lib_create_parts",
    "lib_normalize",
    "fab",
}

CONTOUR = """\
LAGE|20
TRACK|-500000|-500000|10500000|-500000|1000000
TRACK|10500000|-500000|10500000|9500000|1000000
TRACK|9500000|10500000|-500000|10500000|1000000
TRACK|-500000|10500000|-500000|-500000|1000000
"""


def tools() -> dict[str, Any]:
    return {tool.name: tool for tool in tools_from_parser(build_parser())}


def sample(param: Any) -> Any:
    """A value of the right kind for a parameter, starting with "-" where a string may."""
    match param.kind:
        case "boolean":
            return True
        case "integer":
            value: Any = 7
        case _:
            value = f"-odd {param.name}.txt"
    if param.choices:
        value = param.choices[0]
    return [value, value] if param.many else value


class ToolSchemaTest(unittest.TestCase):
    def test_one_tool_per_command_without_the_server_itself(self) -> None:
        self.assertEqual(set(tools()), EXPECTED_TOOLS)

    def test_schema_follows_argparse(self) -> None:
        found = tools()
        route = found["pcb_route"].input_schema()
        self.assertEqual(route["required"], ["routing"])
        self.assertEqual(route["properties"]["routing"]["type"], "array")
        self.assertEqual(route["properties"]["routing"]["minItems"], 1)
        self.assertEqual(route["properties"]["allow_altium"]["type"], "boolean")
        self.assertFalse(route["additionalProperties"])
        self.assertIn("cwd", route["properties"])
        mill = found["pcb_millpath"].input_schema()["properties"]
        self.assertEqual(mill["layer"]["type"], "integer")
        pour = found["pcb_pour_gnd"].input_schema()
        self.assertNotIn("required", pour)  # the PcbDoc may be left to the folder
        self.assertEqual(pour["properties"]["layers"]["items"]["type"], "string")
        self.assertEqual(pour["properties"]["net"]["default"], "GND")
        self.assertIn("GndFlaechen.pas", found["pcb_pour_gnd"].description)

    def test_schemas_are_valid_json_schema_and_agree_with_argv(self) -> None:
        jsonschema_rs.meta.validate(OUTPUT_SCHEMA)
        for name, tool in tools().items():
            with self.subTest(tool=name):
                schema = tool.input_schema()
                jsonschema_rs.meta.validate(schema)
                good = {p.name: sample(p) for p in tool.params}
                self.assertTrue(jsonschema_rs.is_valid(schema, {**good, "cwd": "."}))
                self.assertFalse(jsonschema_rs.is_valid(schema, {**good, "nope": 1}))

    def test_listing_by_protocol_version(self) -> None:
        tool = tools()["pcb_place"]
        new = tool.listing(structured=True)
        self.assertIn("outputSchema", new)
        self.assertEqual(new["title"], "cfx pcb place")
        self.assertTrue(new["annotations"]["destructiveHint"])
        self.assertNotIn("outputSchema", tool.listing(structured=False))
        self.assertTrue(tools()["version"].listing(True)["annotations"]["readOnlyHint"])
        doctor = tools()["doctor"]
        self.assertTrue(doctor.listing(True)["annotations"]["readOnlyHint"])
        self.assertEqual(doctor.outcome(1), "problems found, see the output")
        self.assertIn("written", tool.outcome(1))

    def test_every_tool_round_trips_through_the_parser(self) -> None:
        parser = build_parser()
        for name, tool in tools().items():
            with self.subTest(tool=name):
                arguments = {p.name: sample(p) for p in tool.params}
                parsed = vars(parser.parse_args(tool.argv(arguments)))
                for param in tool.params:
                    got = parsed[param.name]
                    want = arguments[param.name]
                    if param.many:
                        got = [str(v) for v in got]
                        want = [str(v) for v in want]
                    elif not isinstance(want, bool):
                        got, want = str(got), str(want)
                    self.assertEqual(got, want, param.name)

    def test_left_out_arguments_keep_the_command_defaults(self) -> None:
        tool = tools()["pcb_pour_gnd"]
        self.assertEqual(tool.argv({}), ["pcb", "pour-gnd"])
        argv = tool.argv({"pcbdoc": "b.PcbDoc", "layers": ["TOP"], "force": False})
        self.assertEqual(argv, ["pcb", "pour-gnd", "--layers=TOP", "--", "b.PcbDoc"])

    def test_bad_arguments_are_refused(self) -> None:
        found = tools()
        cases = [
            (found["pcb_place"], {}, "missing argument: placement"),
            (found["pcb_place"], {"placement": "p.txt", "pcbdoc": "x"}, "unknown argument"),
            (found["pcb_place"], {"placement": 3}, "must be a string"),
            (found["pcb_place"], {"placement": "p.txt", "force": "yes"}, "true or false"),
            (found["pcb_millpath"], {"contour": "c.txt", "layer": True}, "integer"),
            (found["pcb_route"], {"routing": []}, "at least one"),
            (found["pcb_route"], {"routing": "routing_a.txt"}, "array"),
        ]
        for tool, arguments, message in cases:
            with self.subTest(arguments=arguments):
                with self.assertRaisesRegex(ToolInputError, message):
                    tool.argv(arguments)
                self.assertFalse(jsonschema_rs.is_valid(tool.input_schema(), arguments))


def rpc(msg_id: Any, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    message: dict[str, Any] = {"jsonrpc": "2.0", "id": msg_id, "method": method}
    if params is not None:
        message["params"] = params
    return message


def init(version: str = "2025-06-18") -> dict[str, Any]:
    return rpc(0, "initialize", {"protocolVersion": version, "capabilities": {}})


class ServerProtocolTest(unittest.TestCase):
    def setUp(self) -> None:
        self.server = Server(tools_from_parser(build_parser()), Path.cwd())

    def test_tools_need_initialize_first(self) -> None:
        answer = self.server.handle(rpc(1, "tools/list"))
        self.assertEqual(answer["error"]["code"], NOT_INITIALIZED)
        self.assertEqual(
            self.server.handle(rpc(2, "ping")), {"jsonrpc": "2.0", "id": 2, "result": {}}
        )

    def test_initialize_negotiates_the_version(self) -> None:
        answer = self.server.handle(init("2025-06-18"))["result"]
        self.assertEqual(answer["protocolVersion"], "2025-06-18")
        self.assertEqual(answer["serverInfo"]["name"], "copperfox")
        self.assertIn("tools", answer["capabilities"])
        answer = self.server.handle(init("1999-01-01"))["result"]
        self.assertEqual(answer["protocolVersion"], PROTOCOL_VERSIONS[0])

    def test_tools_list_by_version(self) -> None:
        self.server.handle(init("2025-06-18"))
        listed = self.server.handle(rpc(1, "tools/list"))["result"]["tools"]
        self.assertEqual({t["name"] for t in listed}, EXPECTED_TOOLS)
        self.assertTrue(all("outputSchema" in t for t in listed))
        self.server.handle(init("2024-11-05"))
        listed = self.server.handle(rpc(2, "tools/list"))["result"]["tools"]
        self.assertFalse(any("outputSchema" in t for t in listed))

    def test_errors_and_notifications(self) -> None:
        self.server.handle(init())
        self.assertEqual(self.server.handle(rpc(1, "resources/list"))["error"]["code"], -32601)
        answer = self.server.handle(rpc(2, "tools/call", {"name": "nope", "arguments": {}}))
        self.assertEqual(answer["error"]["code"], -32602)
        self.assertIsNone(self.server.handle({"jsonrpc": "2.0", "method": "notifications/x"}))
        self.assertIsNone(self.server.handle({"jsonrpc": "2.0", "id": 9, "result": {}}))
        self.assertEqual(self.server.handle_line(b"{nope")["error"]["code"], -32700)
        self.assertEqual(self.server.handle({"id": 3, "method": "ping"})["error"]["code"], -32600)
        batch = self.server.handle_line(json.dumps([rpc(4, "ping"), rpc(5, "ping")]).encode())
        self.assertEqual([a["id"] for a in batch], [4, 5])

    def test_bad_tool_arguments_are_a_tool_error(self) -> None:
        self.server.handle(init())
        result = self.server.call("pcb_place", {"placement": 1})
        self.assertTrue(result["isError"])
        self.assertIn("must be a string", result["content"][0]["text"])
        result = self.server.call("version", {"cwd": "no such folder here"})
        self.assertTrue(result["isError"])

    def test_cancelled_call_that_waits_is_dropped(self) -> None:
        server = self.server

        def slow(tool: Any, arguments: dict[str, Any], cwd: Path) -> dict[str, Any]:
            deadline = time.monotonic() + 10
            while 2 not in server._cancelled and time.monotonic() < deadline:
                time.sleep(0.01)
            return {"exit_code": 0, "outcome": "ok"}

        lines = [
            init(),
            rpc(1, "tools/call", {"name": "version", "arguments": {}}),
            rpc(2, "tools/call", {"name": "version", "arguments": {}}),
            {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 2}},
        ]
        stdin = io.BytesIO(b"".join(json.dumps(m).encode() + b"\n" for m in lines))
        stdout = io.BytesIO()
        with mock.patch.object(server_module, "run_tool", slow):
            server.serve(stdin, stdout)
        answers = [json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual([a["id"] for a in answers], [0, 1])


class ServerProcessTest(unittest.TestCase):
    """cfx mcp as a client starts it: a child process spoken to over its stdin and stdout."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.src, self.out = root / "project", root / "copy"
        self.src.mkdir()
        doc = am.AltiumPcbDoc()
        doc.set_origin_mils(1000, 1000)
        doc.add_track((0, 0), (50, 0), width_mils=5, layer=am.PcbLayerRef.mechanical(1))
        doc.save(self.src / "board.PcbDoc")
        contour = self.src / "board_fraeskontur.txt"
        contour.write_text(CONTOUR, encoding="ascii", newline="\r\n")

    def test_session_over_stdio(self) -> None:
        call = {"name": "pcb_millpath", "arguments": {"contour": "board_fraeskontur.txt"}}
        call["arguments"].update(cwd=str(self.src), out=str(self.out))
        refused = {"name": "pcb_millpath", "arguments": {"contour": "missing.txt"}}
        refused["arguments"]["cwd"] = str(self.src)
        messages = [
            init(),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            rpc(1, "tools/list"),
            rpc(2, "tools/call", call),
            rpc(3, "tools/call", refused),
            rpc(4, "tools/call", {"name": "version", "arguments": {}}),
        ]
        done = subprocess.run(
            [sys.executable, "-m", "copperfox", "mcp"],
            input=b"".join(json.dumps(m).encode() + b"\n" for m in messages),
            capture_output=True,
            timeout=300,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))
        answers = {a["id"]: a for a in map(json.loads, done.stdout.splitlines())}
        self.assertEqual(sorted(answers), [0, 1, 2, 3, 4])
        self.assertEqual(len(answers[1]["result"]["tools"]), len(EXPECTED_TOOLS))

        placed = answers[2]["result"]
        self.assertFalse(placed["isError"], placed)
        outcome = placed["structuredContent"]
        for answer in (answers[2], answers[3], answers[4]):
            jsonschema_rs.validate(OUTPUT_SCHEMA, answer["result"]["structuredContent"])
        self.assertEqual((outcome["exit_code"], outcome["outcome"]), (0, "ok"))
        self.assertIn("4 tracks, 0 arcs placed", outcome["stdout"])
        self.assertEqual(json.loads(placed["content"][0]["text"]), outcome)
        self.assertTrue((self.out / "board.PcbDoc").is_file())
        (log,) = outcome["logs"]
        self.assertEqual(Path(log["path"]), (self.out / "board_fraeskontur.log").resolve())
        self.assertIn("TRACK", log["text"].upper())

        refusal = answers[3]["result"]
        self.assertTrue(refusal["isError"])
        self.assertEqual(refusal["structuredContent"]["exit_code"], 2)
        self.assertIn("missing.txt", refusal["structuredContent"]["stderr"])

        self.assertIn("copperfox", answers[4]["result"]["structuredContent"]["stdout"])


if __name__ == "__main__":
    unittest.main()
