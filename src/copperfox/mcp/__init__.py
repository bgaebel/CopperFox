"""``cfx mcp``: a Model Context Protocol server that offers the cfx commands as tools.

``tools`` derives one tool per cfx command from the argparse parser and runs it as a child
``cfx`` process; ``server`` speaks the protocol (JSON-RPC over stdio). See decision E25.
"""
