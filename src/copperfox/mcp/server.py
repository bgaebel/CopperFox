"""The MCP server behind ``cfx mcp``: JSON-RPC 2.0 over stdio, one JSON message per line.

Only the part of the Model Context Protocol that the tools need: ``initialize``, ``ping``,
``tools/list`` and ``tools/call``. Tool calls run one after another in a worker thread, so a
second call never writes the same files as a running one, and ``ping`` is still answered while a
command runs. A cancelled call that has not started is dropped; one that runs is finished,
because stopping a command in the middle of writing would break the all-or-nothing rule (E18).
"""

from __future__ import annotations

import enum
import json
import queue
import sys
import threading
from pathlib import Path
from typing import Any, BinaryIO

import copperfox
from copperfox.mcp.tools import Tool, ToolInputError, run_tool, tools_from_parser

PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
"""Protocol versions the server speaks, newest first."""

STRUCTURED_SINCE = "2025-06-18"
"""First version with tool titles, output schemas and structured results."""

INSTRUCTIONS = (
    "CopperFox works directly on Altium Designer files. Each tool runs one cfx command, the "
    "same as on the command line: it writes the project files in place after a snapshot (git "
    "or a copy in .cfx/History), or a copy with `out`. The files must not be open in Altium. "
    "Read `outcome` and the logs: exit 1 means written with line problems, 2 to 4 mean "
    "nothing was written."
)

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
NOT_INITIALIZED = -32002


class State(enum.Enum):
    """Life cycle of the connection."""

    WAITING = enum.auto()  # no initialize yet: only ping and initialize
    INITIALIZED = enum.auto()  # initialize answered: tools may be listed and called
    CLOSED = enum.auto()  # input ended


class RpcError(Exception):
    """A JSON-RPC error answer."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class Server:
    """Protocol state and request handling; ``serve`` connects it to byte streams."""

    def __init__(self, tools: list[Tool], cwd: Path) -> None:
        self.tools = {tool.name: tool for tool in tools}
        self.cwd = cwd
        self.state = State.WAITING
        self.version = PROTOCOL_VERSIONS[0]
        self._out: BinaryIO | None = None
        self._out_lock = threading.Lock()
        self._jobs: queue.Queue[tuple[Any, str, dict[str, Any]] | None] = queue.Queue()
        self._cancelled: set[Any] = set()
        self._cancel_lock = threading.Lock()

    # --- transport -------------------------------------------------------------------------

    def serve(self, stdin: BinaryIO, stdout: BinaryIO) -> None:
        """Read messages until the input ends; answers go to stdout, one line each."""
        self._out = stdout
        worker = threading.Thread(target=self._work, name="cfx-mcp-tools", daemon=True)
        worker.start()
        for raw in stdin:
            line = raw.strip()
            if not line:
                continue
            answer = self.handle_line(line)
            if answer is not None:
                self._send(answer)
        self.state = State.CLOSED
        self._jobs.put(None)  # let a running command finish: never stop it mid-write
        worker.join()

    def _send(self, message: Any) -> None:
        data = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        with self._out_lock:
            assert self._out is not None
            self._out.write(data + b"\n")
            self._out.flush()

    def handle_line(self, line: bytes) -> Any:
        """Answer to one input line (a message or a batch); None if nothing is to be sent."""
        try:
            message = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return _error(None, PARSE_ERROR, f"parse error: {exc}")
        if isinstance(message, list):  # batches exist in protocol version 2025-03-26
            if not message:
                return _error(None, INVALID_REQUEST, "empty batch")
            answers = [a for a in map(self.handle, message) if a is not None]
            return answers or None
        return self.handle(message)

    # --- messages --------------------------------------------------------------------------

    def handle(self, message: Any) -> dict[str, Any] | None:
        """Answer to one message; None for notifications, responses and queued tool calls."""
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return _error(_id_of(message), INVALID_REQUEST, "not a JSON-RPC 2.0 message")
        method = message.get("method")
        if method is None:
            return None  # a response to a request of ours; the server sends none
        is_request = "id" in message
        msg_id = message.get("id")
        params = message.get("params") or {}
        if not isinstance(method, str) or not isinstance(params, dict):
            return _error(msg_id, INVALID_REQUEST, "method must be a string, params an object")
        if not is_request:
            self._notification(method, params)
            return None
        try:
            result = self._request(msg_id, method, params)
        except RpcError as exc:
            return _error(msg_id, exc.code, exc.message)
        if result is None:
            return None  # tools/call: answered by the worker
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def _notification(self, method: str, params: dict[str, Any]) -> None:
        match method:
            case "notifications/cancelled":
                with self._cancel_lock:
                    self._cancelled.add(params.get("requestId"))
            case _:
                pass  # notifications/initialized and others need nothing

    def _request(self, msg_id: Any, method: str, params: dict[str, Any]) -> Any:
        match (self.state, method):
            case (_, "ping"):
                return {}
            case (_, "initialize"):
                return self._initialize(params)
            case (State.WAITING, _):
                raise RpcError(NOT_INITIALIZED, "the server is not initialized yet")
            case (_, "tools/list"):
                structured = self.version >= STRUCTURED_SINCE
                return {"tools": [tool.listing(structured) for tool in self.tools.values()]}
            case (_, "tools/call"):
                name = params.get("name")
                arguments = params.get("arguments") or {}
                if name not in self.tools:
                    raise RpcError(INVALID_PARAMS, f"unknown tool: {name}")
                if not isinstance(arguments, dict):
                    raise RpcError(INVALID_PARAMS, "arguments must be an object")
                self._jobs.put((msg_id, name, arguments))
                return None
            case _:
                raise RpcError(METHOD_NOT_FOUND, f"method not found: {method}")

    def _initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        asked = params.get("protocolVersion")
        self.version = asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        self.state = State.INITIALIZED
        return {
            "protocolVersion": self.version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "copperfox", "version": copperfox.__version__},
            "instructions": INSTRUCTIONS,
        }

    # --- tool calls ------------------------------------------------------------------------

    def _work(self) -> None:
        while (job := self._jobs.get()) is not None:
            msg_id, name, arguments = job
            with self._cancel_lock:
                if msg_id in self._cancelled:
                    self._cancelled.discard(msg_id)
                    continue
            self._send({"jsonrpc": "2.0", "id": msg_id, "result": self.call(name, arguments)})

    def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Result of tools/call for a known tool (errors of the command are results, too)."""
        try:
            outcome = run_tool(self.tools[name], arguments, self.cwd)
        except ToolInputError as exc:
            return {"content": [{"type": "text", "text": str(exc)}], "isError": True}
        except Exception as exc:  # the server must answer, whatever broke
            return {"content": [{"type": "text", "text": f"cfx mcp: {exc!r}"}], "isError": True}
        result: dict[str, Any] = {
            "content": [{"type": "text", "text": json.dumps(outcome, ensure_ascii=False)}],
            "isError": outcome["exit_code"] not in (0, 1),
        }
        if self.version >= STRUCTURED_SINCE:
            result["structuredContent"] = outcome
        return result


def _id_of(message: Any) -> Any:
    return message.get("id") if isinstance(message, dict) else None


def _error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def main(cwd: Path | None = None) -> int:
    """Serve on this process' stdin and stdout until the client closes the input."""
    from copperfox.cli import build_parser

    server = Server(tools_from_parser(build_parser()), cwd or Path.cwd())
    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer
    sys.stdout = sys.stderr  # a stray print must not end up in the protocol stream
    server.serve(stdin, stdout)
    return 0
