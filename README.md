# CopperFox

Open-source schematic, PCB and manufacturing toolchain that works **directly on Altium Designer files**
(SchDoc, PcbDoc, SchLib, PcbLib, PrjPcb) – no Altium installation, no login, Windows and Linux.

> Status: milestone M1a (replace the Altium template's DelphiScripts) is complete. All seven
> scripts are ported (commands below), the template runs on `cfx`, and `cfx mcp` offers the
> commands as MCP tools. The next milestone is not chosen yet. Setup:
> [`docs/development.md`](docs/development.md).

## Goals

- Keep the Altium file format as the master format: open, edit and save existing projects.
- Let automation (and Claude) apply changes directly to the files – no manual "Run Script" step.
- Generate manufacturing data (Gerber X2, NC drill, IPC-2581, pick-and-place, BOM) without Altium.
- A lean editor in Altium style: schematic edits, component placement, manual routing with
  design rules enforced while drawing, 3D view with STEP models and edge/face/hole-axis alignment.
- Generate project documentation (schematic SVG, BOM, 3D, interfaces, history).

## Command line

`cfx sch apply-job`, `cfx pcb route`, `cfx pcb millpath`, `cfx pcb place`, `cfx pcb pour-gnd`,
`cfx pcb repour`, `cfx lib create-parts`, `cfx lib normalize`; `cfx fab` writes the Gerber X2 file
set of a board or panel as Altium's Gerber X2 output does; `cfx doctor` checks the installation
and a project folder (more to come: `cfx docs`).

`cfx mcp` serves the same commands as tools of a Model Context Protocol server (stdio), so an
MCP client such as Claude Code can call them and get structured results (exit code, output,
logs): `claude mcp add copperfox -- <venv>\Scripts\cfx.exe mcp`.

## Repository layout

| Folder | Content |
| --- | --- |
| `planning/` | ideas, requirements, decisions, roadmap, status (German) |
| `docs/` | architecture and user/developer documentation (English) |
| `src/copperfox/` | Python package (from milestone M1) |
| `tests/` | tests; Altium sample files only if freely licensed |
| `tools/` | developer helper scripts |

## License

AGPL-3.0-or-later (required by the altium-monkey dependency), see [`LICENSE`](LICENSE).

Altium and Altium Designer are trademarks of Altium LLC. CopperFox is not affiliated with Altium.
