# CopperFox

Open-source schematic, PCB and manufacturing toolchain that works **directly on Altium Designer files**
(SchDoc, PcbDoc, SchLib, PcbLib, PrjPcb) – no Altium installation, no login, Windows and Linux.

> Status: planning (milestone M0, feasibility). No usable code yet.

## Goals

- Keep the Altium file format as the master format: open, edit and save existing projects.
- Let automation (and Claude) apply changes directly to the files – no manual "Run Script" step.
- Generate manufacturing data (Gerber X2, NC drill, IPC-2581, pick-and-place, BOM) without Altium.
- A lean editor in Altium style: schematic edits, component placement, manual routing with
  design rules enforced while drawing, 3D view with STEP models and edge/face/hole-axis alignment.
- Generate project documentation (schematic SVG, BOM, 3D, interfaces, history).

## Command line

`cfx` (planned), e.g. `cfx schematic`, `cfx route`, `cfx fab`, `cfx docs`.

## Repository layout

| Folder | Content |
| --- | --- |
| `planning/` | ideas, requirements, decisions, roadmap, status (German) |
| `docs/` | architecture and user/developer documentation (English) |
| `src/copperfox/` | Python package (from milestone M1) |
| `tests/` | tests; Altium sample files only if freely licensed |
| `tools/` | developer helper scripts |

## License

AGPL-3.0-or-later (required by the altium-monkey dependency). The `LICENSE` file is added when the
GitHub repository is created.

Altium and Altium Designer are trademarks of Altium LLC. CopperFox is not affiliated with Altium.
