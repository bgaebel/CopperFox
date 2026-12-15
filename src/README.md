# src

Python package `copperfox` (from milestone M1a). Planned layout: `docs/architecture.md`.

| Module | Purpose |
| --- | --- |
| `cli.py`, `__main__.py` | the `cfx` command; sub-commands live in `commands/` |
| `commands/` | `cfx version`, `cfx sch apply-job`, `cfx pcb route`, `cfx pcb millpath`, `cfx pcb place`, `cfx lib create-parts`, `cfx lib normalize`; `_output.py`: `--out` checks and copy writes |
| `guard.py` | write protection for project files: snapshot first (git ref or copy), only inside the project folder, refuse locked files and a running Altium, write through temp files, file times rise in write order |
| `io/` | file access; every use of altium-monkey internals lives here (`io/pcb.py`: `PcbSession`; `io/sch.py`: fonts, record order as Altium writes it), plus the template's hand-off files and Dropbox path mapping (`io/handoff.py`) |
| `sch/apply_job.py` | execute a template `job.txt` (replaces `PlaceFromNetlist.pas`) |
| `pcb/route.py` | apply template routing files (replaces `RouteOnPcb.pas`) |
| `pcb/millpath.py` | place a milling contour on a mechanical layer (replaces `FraesKontur.pas`) |
| `pcb/place.py`, `pcb/pose.py` | place, turn, flip and lock components with all their children, keep-out tracks (replaces `PlaceOnPcb.pas`); `pose.py` holds the placement rules checked against Altium |
| `lib/create_parts.py` | create footprints and symbols from a parts/modul job (replaces `CreateLibParts.pas`) |
| `lib/normalize.py` | set/delete parameters, detach parts and footprint models from the vault, set pin types in SchLibs and placed parts (replaces `NormalizeLibParams.pas`) |

Run without installing (development): the venv holds a `.pth` file that points to this folder,
so `python -m copperfox …` works. Tests: `python -m unittest discover -s tests`.
