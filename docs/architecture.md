# Architecture (draft)

CopperFox keeps Altium files as the master format. Everything reads and writes them through one
I/O layer; the CLI, the MCP server and the editor sit on top of the same core.

```
 Claude (via cfx CLI / MCP)        User (CopperFox editor, Altium-style)
              \                              /
               +---------- core -----------+
               | checks, generators, placement, routing chain,
               | DRC, polygon pour, fab output
               +------------+--------------+
                            |
               I/O layer: Altium files (altium-monkey), STEP (OpenCascade)
                            |
        SchDoc / PcbDoc / PrjPcb / SchLib / PcbLib / STEP  (master)
```

## Planned package layout (from M1)

```
src/copperfox/
  io/        Altium read/write; the only place that touches altium-monkey internals (L14)
  model/     neutral in-memory model: sheets, parts, nets, board, layers, rules
  sch/       schematic generation and editing operations
  pcb/       board update from schematic, placement and routing writers
  drc/       design rule check (batch and online while drawing)
  pour/      polygon pour with clearance and island removal
  fab/       Gerber, drill, IPC-2581, pick-and-place, BOM, PDF
  step3d/    STEP loading, exact edges/faces/hole axes, alignment constraints
  docs/      project documentation site generator
  cli.py, commands/   `cfx` command and its sub-commands
  guard.py   write protection for project files (snapshot, project folder only, Altium check)
  mcp/       MCP server exposing cfx commands
  gui/       editor (viewer, schematic, PCB, 3D) – PySide6 (Qt), VTK for 3D
```

Open decisions are tracked in `planning/status.md`.
