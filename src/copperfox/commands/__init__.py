"""cfx sub-commands; each module offers ``register(subparsers)``.

A command sets ``func`` on its parser; ``func(args)`` returns the exit code.
"""

COMMANDS = ("version", "sch", "pcb", "lib", "mcp")
