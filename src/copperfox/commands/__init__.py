"""cfx sub-commands; each module offers ``register(subparsers)``.

A command sets ``func`` on its parser; ``func(args)`` returns the exit code. A command that
writes nothing also sets ``read_only=True`` (the MCP server marks its tool read-only).
"""

COMMANDS = ("version", "doctor", "sch", "pcb", "lib", "fab", "mcp")
