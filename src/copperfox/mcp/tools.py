"""MCP tools derived from the cfx command line, and running them as child processes.

Every leaf command of ``cfx`` (``cfx pcb place``, ``cfx lib normalize`` …) becomes one tool. Its
input schema is read from the argparse parser, so the tools follow the command line without a
second description. A call is turned back into an argument list and runs as ``python -m
copperfox …`` in its own process: the write guard, the logs and the exit codes stay exactly
those of the command line, and nothing a command prints can reach the protocol stream.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

HIDDEN = {("mcp",)}
"""Commands that are not offered as tools (the server itself)."""

TEXT_LIMIT = 60_000
"""Characters of stdout, stderr or one log kept in a result; longer text keeps head and tail."""

OUTCOMES = {
    0: "ok",
    1: "line problems: files written, the log lists the lines",
    2: "input refused, nothing written",
    3: "refused by the write guard, nothing written",
    4: "internal error, nothing written",
}
"""Meaning of the exit codes shared by the cfx commands that write (E16, E18)."""

READ_ONLY_OUTCOMES = {0: "ok", 1: "problems found, see the output", 2: "input refused"}
"""Meaning of the exit codes of commands that write nothing (``cfx doctor``)."""

CWD_PROPERTY = {
    "type": "string",
    "description": "Folder the command runs in: relative paths are resolved against it, and "
    "commands that look for a default file (the only PcbDoc of a folder) look there. Default: "
    "the folder the MCP server was started in.",
}

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "command": {"type": "string", "description": "the command line that ran"},
        "cwd": {"type": "string"},
        "exit_code": {"type": "integer"},
        "outcome": {"type": "string"},
        "stdout": {"type": "string"},
        "stderr": {"type": "string"},
        "logs": {
            "type": "array",
            "description": "log files the command wrote or changed",
            "items": {
                "type": "object",
                "properties": {"path": {"type": "string"}, "text": {"type": "string"}},
                "required": ["path", "text"],
            },
        },
    },
    "required": ["command", "cwd", "exit_code", "outcome", "stdout", "stderr", "logs"],
}


class ToolInputError(Exception):
    """Arguments of a tool call that do not fit the tool's input schema."""


@dataclass(frozen=True)
class Param:
    """One argument of a cfx command, as a property of the tool's input schema."""

    name: str
    flag: str | None  # None for a positional argument
    kind: str  # "string", "integer" or "boolean"
    many: bool = False  # an array: nargs "+"/"*" or action "append"
    required: bool = False
    path: bool = False
    help: str = ""
    choices: tuple[Any, ...] | None = None
    default: Any = None

    def schema(self) -> dict[str, Any]:
        """JSON schema of the property."""
        item: dict[str, Any] = {"type": self.kind}
        if self.choices:
            item["enum"] = list(self.choices)
        if self.many:
            prop: dict[str, Any] = {"type": "array", "items": item}
            if self.required:
                prop["minItems"] = 1
        else:
            prop = item
        if self.help:
            prop["description"] = self.help
        if self.default is not None and self.kind != "boolean":
            prop["default"] = self.default
        return prop


@dataclass(frozen=True)
class Tool:
    """One cfx command offered as an MCP tool."""

    name: str
    words: tuple[str, ...]  # the sub-command words, e.g. ("pcb", "place")
    summary: str
    description: str
    params: tuple[Param, ...] = field(default=())
    writes: bool = True  # False for commands that set read_only=True on their parser

    @property
    def title(self) -> str:
        """Human-readable title: the command line it runs."""
        return "cfx " + " ".join(self.words)

    def input_schema(self) -> dict[str, Any]:
        """JSON schema of the call's arguments."""
        properties = {p.name: p.schema() for p in self.params}
        properties["cwd"] = CWD_PROPERTY
        schema: dict[str, Any] = {
            "type": "object",
            "properties": properties,
            "additionalProperties": False,
        }
        required = [p.name for p in self.params if p.required]
        if required:
            schema["required"] = required
        return schema

    def read_only(self) -> bool:
        """True for commands that write nothing (``read_only=True`` on their parser)."""
        return not self.writes

    def outcome(self, code: int) -> str:
        """Meaning of an exit code of this command."""
        table = READ_ONLY_OUTCOMES if self.read_only() else OUTCOMES
        return table.get(code, "failed")

    def listing(self, structured: bool) -> dict[str, Any]:
        """The tool as tools/list shows it; ``structured`` adds title and output schema."""
        entry: dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema(),
        }
        if structured:
            entry["title"] = self.title
            entry["outputSchema"] = OUTPUT_SCHEMA
            entry["annotations"] = {
                "title": self.title,
                "readOnlyHint": self.read_only(),
                "destructiveHint": not self.read_only(),
                "idempotentHint": self.read_only(),
                "openWorldHint": False,
            }
        return entry

    def argv(self, arguments: dict[str, Any]) -> list[str]:
        """The cfx argument list for a call; raises ToolInputError on arguments that do not fit."""
        known = {p.name: p for p in self.params}
        unknown = sorted(set(arguments) - set(known) - {"cwd"})
        if unknown:
            raise ToolInputError(f"unknown argument(s): {', '.join(unknown)}")
        options: list[str] = []
        positionals: list[str] = []
        for param in self.params:
            value = arguments.get(param.name)
            if value is None:
                if param.required:
                    raise ToolInputError(f"missing argument: {param.name}")
                continue
            values = _values(param, value)
            if param.kind == "boolean":
                if values[0]:
                    options.append(param.flag or "")
            elif param.flag is None:
                positionals.extend(values)
            else:  # "--flag=value": a value that starts with "-" stays a value
                options.extend(f"{param.flag}={item}" for item in values)
        # "--" keeps a positional that starts with "-" from being read as an option
        return [*self.words, *options, *(["--", *positionals] if positionals else [])]


def _values(param: Param, value: Any) -> list[Any]:
    """The value(s) of one argument as strings (booleans stay booleans), checked against kind."""
    if param.many:
        if not isinstance(value, list):
            raise ToolInputError(f"{param.name} must be an array")
        if param.required and not value:
            raise ToolInputError(f"{param.name} needs at least one item")
        items = value
    else:
        items = [value]
    out: list[Any] = []
    for item in items:
        match param.kind:
            case "boolean":
                if not isinstance(item, bool):
                    raise ToolInputError(f"{param.name} must be true or false")
                out.append(item)
                continue
            case "integer":
                if isinstance(item, bool) or not isinstance(item, int):
                    raise ToolInputError(f"{param.name} must be an integer")
            case _:
                if not isinstance(item, str):
                    raise ToolInputError(f"{param.name} must be a string")
        if param.choices and item not in param.choices:
            raise ToolInputError(f"{param.name} must be one of {list(param.choices)}")
        out.append(str(item))
    return out


def _param(action: argparse.Action) -> Param | None:
    """The tool property of one argparse action; None for help and similar."""
    if isinstance(action, argparse._HelpAction | argparse._VersionAction):
        return None
    flag = None
    if action.option_strings:
        longs = [s for s in action.option_strings if s.startswith("--")]
        flag = (longs or action.option_strings)[0]
    if isinstance(action, argparse._StoreTrueAction):
        return Param(action.dest, flag, "boolean", help=action.help or "")
    if type(action) not in (argparse._StoreAction, argparse._AppendAction):
        raise ValueError(f"{flag or action.dest}: {type(action).__name__} has no tool mapping")
    many = isinstance(action, argparse._AppendAction) or action.nargs in ("+", "*")
    kind = "integer" if action.type is int else "string"
    required = bool(action.required) if flag else action.nargs not in ("?", "*")
    default = action.default if action.default is not argparse.SUPPRESS else None
    return Param(
        name=action.dest,
        flag=flag,
        kind=kind,
        many=many,
        required=required,
        path=action.type is Path,
        help=action.help or "",
        choices=tuple(action.choices) if action.choices else None,
        default=default,
    )


def _subparsers(parser: argparse.ArgumentParser) -> argparse._SubParsersAction | None:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action
    return None


def tools_from_parser(parser: argparse.ArgumentParser) -> list[Tool]:
    """One tool per leaf command of the cfx parser, in the order of the command line."""
    tools: list[Tool] = []

    def walk(current: argparse.ArgumentParser, words: tuple[str, ...], summary: str) -> None:
        sub = _subparsers(current)
        if sub is None:
            if words in HIDDEN or current.get_default("func") is None:
                return
            params = tuple(p for p in map(_param, current._actions) if p is not None)
            if any(p.name == "cwd" for p in params):
                raise ValueError(f"cfx {' '.join(words)}: an argument named cwd clashes")
            text = summary or ""
            if current.description and current.description != summary:
                text = f"{text}\n\n{current.description}" if text else current.description
            writes = not current.get_default("read_only")
            if writes:
                text += (
                    f"\n\nRuns `cfx {' '.join(words)}`. Exit codes: 0 ok, 1 line problems "
                    "(written), 2 input refused, 3 refused by the write guard, 4 internal error "
                    "(nothing written)."
                )
            else:
                text += f"\n\nRuns `cfx {' '.join(words)}`; writes nothing."
            name = "_".join(words).replace("-", "_")
            tools.append(Tool(name, words, summary, text, params, writes))
            return
        helps = {a.dest: a.help or "" for a in sub._choices_actions}
        for name, child in sub.choices.items():
            walk(child, (*words, name), helps.get(name, ""))

    walk(parser, (), "")
    names = [t.name for t in tools]
    if len(set(names)) != len(names):
        raise ValueError(f"two cfx commands map to the same tool name: {names}")
    return tools


def _clip(text: str, limit: int = TEXT_LIMIT) -> str:
    """Text up to ``limit`` characters; a longer one keeps its head and tail."""
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n[… {len(text) - 2 * half} characters left out …]\n{text[-half:]}"


def _log_folders(tool: Tool, arguments: dict[str, Any], cwd: Path) -> set[Path]:
    """Folders where the command may write its logs: cwd and those of every path argument."""
    folders = {cwd}
    for param in tool.params:
        value = arguments.get(param.name)
        if not param.path or value is None:
            continue
        for item in value if isinstance(value, list) else [value]:
            path = cwd / item
            folders.add(path.parent)
            if param.name == "out" or path.is_dir():
                folders.add(path)
    return folders


def _log_state(folders: set[Path]) -> dict[Path, tuple[int, int]]:
    state: dict[Path, tuple[int, int]] = {}
    for folder in folders:
        try:
            logs = list(folder.glob("*.log"))
        except OSError:
            continue
        for log in logs:
            try:
                info = log.stat()
            except OSError:
                continue
            state[log.resolve()] = (info.st_mtime_ns, info.st_size)
    return state


def run_tool(tool: Tool, arguments: dict[str, Any], default_cwd: Path) -> dict[str, Any]:
    """Run the tool's cfx command in a child process and collect what it reported.

    Returns the structured result (see OUTPUT_SCHEMA). Raises ToolInputError on arguments that do
    not fit the schema or a working folder that does not exist.
    """
    cwd_value = arguments.get("cwd")
    if cwd_value is not None and not isinstance(cwd_value, str):
        raise ToolInputError("cwd must be a string")
    cwd = (default_cwd / cwd_value) if cwd_value else default_cwd
    if not cwd.is_dir():
        raise ToolInputError(f"cwd is not a folder: {cwd}")
    cwd = cwd.resolve()
    argv = tool.argv(arguments)
    folders = _log_folders(tool, arguments, cwd)
    before = _log_state(folders)
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    done = subprocess.run(
        [sys.executable, "-m", "copperfox", *argv],
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        creationflags=flags,
        check=False,
    )
    after = _log_state(folders)
    logs = []
    for path in sorted(p for p, state in after.items() if before.get(p) != state):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            text = f"(cannot read: {exc})"
        logs.append({"path": str(path), "text": _clip(text)})
    code = done.returncode
    return {
        "command": subprocess.list2cmdline(["cfx", *argv]),
        "cwd": str(cwd),
        "exit_code": code,
        "outcome": tool.outcome(code),
        "stdout": _clip(done.stdout.decode("utf-8", errors="replace")),
        "stderr": _clip(done.stderr.decode("utf-8", errors="replace")),
        "logs": logs,
    }
