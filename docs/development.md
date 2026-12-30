# Development setup

How to get a working environment on a new machine or in a new Claude session.

## Python environment

The venv lives **outside** the Dropbox folder (E9), e.g. `%USERPROFILE%\.venvs\copperfox`.

```powershell
py -3.13 -m venv "$env:USERPROFILE\.venvs\copperfox"
& "$env:USERPROFILE\.venvs\copperfox\Scripts\python.exe" -m pip install `
    altium-monkey==2026.11.26 shapely==2.1.2 ruff==0.17.7 `
    PySide6-Essentials==6.12.1 cadquery-ocp==8.0.1.1.0
```

`cadquery-ocp` pulls in `vtk` 9.6.2 and `matplotlib`. `cfx lib create-parts` uses it to size
3D bodies from the solids of a STEP model as Altium does; without it altium-monkey's estimate
is used, which counts loose curves and can come out wider. Versions as tested on 14.12.2026;
altium-monkey is pinned on purpose (its internals are wrapped in `src/copperfox/io/`, gap L14).

Install the package in editable mode (pip fetches setuptools from PyPI for the build; the
`*.egg-info` folder it leaves is ignored by git). Code changes take effect without
reinstalling:

```powershell
& "$env:USERPROFILE\.venvs\copperfox\Scripts\python.exe" -m pip install -e .
& "$env:USERPROFILE\.venvs\copperfox\Scripts\cfx.exe" version
```

`python -m copperfox …` works the same as `cfx …`.

## Test data

- `CFX_TESTDATA`: folder with the DA08 electronics projects (company data, never committed),
  e.g. `...\Dropbox\_Entwicklung\Projekte\Verstaerker\DA08\Elektronik`. Tests that replay real
  projects are skipped without it.
- `CFX_TEMPLATE` (optional): the Altium project template folder; by default it is looked up in
  the same Dropbox folder (`_Entwicklung\Elektronik\Altium-Projekt-Vorlage`).
- Scratch output goes to `%USERPROFILE%\CopperFox-work\` (outside repository and Dropbox).

## Checks

```powershell
& "$env:USERPROFILE\.venvs\copperfox\Scripts\ruff.exe" check src tests
& "$env:USERPROFILE\.venvs\copperfox\Scripts\ruff.exe" format --check src tests
& "$env:USERPROFILE\.venvs\copperfox\Scripts\python.exe" -m unittest discover -s tests
```

The `tests/test_pcb_place_*.py` modules import helpers from `test_pcb_place`, and
`test_pcb_pour_gnd` imports one from `test_pcb_pour_connectivity`, so run them through
`discover -s tests` or from inside `tests/` (`python -m unittest test_pcb_place_texts`). With
`CFX_TESTDATA` set, the full suite takes several minutes (it replays Altium History states).
OpenCascade prints `***` lines on stdout; they are noise.

## Commands so far

| Command | Replaces | Writes |
| --- | --- | --- |
| `cfx sch apply-job <job.txt> [--blank SCHDOC] [--force] [--out DIR] [--allow-altium]` | `PlaceFromNetlist.pas` | the sheets named in the job, `job.log` |
| `cfx pcb route <routing_*.txt>... [--pcb PCBDOC] [--force] [--out DIR] [--allow-altium]` | `RouteOnPcb.pas` | the PcbDoc, `<routing>.log` per file |
| `cfx pcb millpath <Board>_fraeskontur.txt [--layer N] [--pcb PCBDOC] [--force] [--out DIR] [--allow-altium]` | `FraesKontur.pas` | the PcbDoc, `<contour>.log` |
| `cfx pcb place <placement.txt or feste_teile.txt> [--pcb PCBDOC] [--force] [--out DIR] [--allow-altium]` | `PlaceOnPcb.pas` | the PcbDoc, `<job>.log` |
| `cfx pcb pour-gnd [PCBDOC] [--net GND] [--layers TOP,MID1,...] [--force] [--out DIR] [--allow-altium]` | `GndFlaechen.pas` | the PcbDoc (polygons `<NET>_TOP`, `<NET>_MID1` ..., `<NET>_BOTTOM` replaced and poured), `<Board>.pour.log` |
| `cfx pcb repour [PCBDOC] [--polygon NAME]... [--out DIR] [--allow-altium]` | Altium's Repour (by hand after `RouteOnPcb.pas`) | the PcbDoc (pour pieces of the polygons, COPPERINVALIDATE cleared), `<Board>.pour.log` |
| `cfx lib create-parts <parts_job.txt or modul_job.txt> [--lib-root DIR] [--out DIR] [--allow-altium]` | `CreateLibParts.pas` | new PcbLib/SchLib files (never over existing ones) or parts added to libraries named with `ADD`, `<job>.log` |
| `cfx lib normalize <libparams_job.txt> [--lib-root DIR] [--out DIR] [--allow-altium]` | `NormalizeLibParams.pas` | the SchLibs and SchDocs whose block changed something, `<job>.log` |
| `cfx fab <PCBDOC> [--project PRJPCB] [--out DIR] [--zip NAME] [--moment ISO] [--date-format P] [--time-format P] [--decimal-separator S] [--force]` | Altium's Gerber X2 output | nothing in the PcbDoc: `<PcbDoc>_<function>.gbr` as Altium names them (drill files as Gerber X2), optionally `NAME.zip`, `<PcbDoc>.fab.log`; default folder `Project Outputs for <project>`, existing files only with `--force` (E30) |
| `cfx doctor [FOLDER] [--json]` | – | nothing: checks Python, the pinned altium-monkey, shapely, OpenCascade, git, Altium running, the venv location and a project folder (git, Altium files, files held by another program); exit 1 if a check found a problem (E27) |
| `cfx mcp` | – | nothing itself: serves the commands above as MCP tools (see below) |

Exit codes: 0 no errors, 1 line errors (files still written, as the DelphiScripts did),
2 input refused, 3 refused by the write protection, 4 internal error (`cfx pcb place`,
`pour-gnd` and `repour`: nothing written). Writes in place go through
`copperfox.guard.WriteSession` (snapshot first: a git ref, or a copy in `.cfx/History/<time>/`
next to the file; all or nothing; decisions E18, E20); `--out` writes a
copy and is refused when it points into a source folder (the folder of the job and of every file
the job names). Every command checks its input with `commands._output.check_input` (no NTFS data
stream, no trailing dot, the log `<input>.log` must not be the input) and prints its log only
after the files are written.

## MCP server

`cfx mcp` speaks the Model Context Protocol over stdin/stdout (decision E25). Register it in an
MCP client, e.g. for Claude Code in a project that uses CopperFox:

```powershell
claude mcp add copperfox -- "$env:USERPROFILE\.venvs\copperfox\Scripts\cfx.exe" mcp
```

- Without `claude` on the PATH (desktop app only), use the CLI the app ships:
  `%APPDATA%\Claude\claude-code\<version>\<id>\claude.exe mcp add …`. The tools appear in
  sessions started after the registration.
- One tool per command, generated from the argparse parser (`copperfox.mcp.tools`):
  `pcb_place`, `pcb_route`, `pcb_millpath`, `pcb_pour_gnd`, `pcb_repour`, `sch_apply_job`,
  `lib_create_parts`, `lib_normalize`, `doctor`, `version`. A command that writes nothing sets
  `read_only=True` on its parser; its tool is then marked read-only and exit 1 reads
  "problems found". Argument names are the `dest` of the options
  (`allow_altium`, `lib_root`, `out` …); every tool also takes `cwd`, the folder the command runs
  in. A new sub-command becomes a tool by itself; an argparse action kind the mapping does not
  know makes the server refuse to start, so extend `_param` then.
- Each call runs `python -m copperfox <command>` as a child process: same write guard, logs and
  exit codes as on the command line. The result (`structuredContent` from protocol version
  2025-06-18 on, and as JSON text) holds the command line, exit code and its meaning, stdout,
  stderr and the text of every `*.log` the run wrote in the folders of its path arguments,
  `out` and `cwd`. Exit 2–4 are tool errors (`isError`), exit 1 is not.
- Calls run one after another; `ping` is answered meanwhile. A cancelled call that has not
  started is dropped, a running one is finished (all or nothing, E18).
- Protocol code: `copperfox.mcp.server` (`initialize`, `ping`, `tools/list`, `tools/call`;
  versions 2024-11-05 to 2025-11-25). Tests: `tests/test_mcp.py` (schema against argparse and
  JSON Schema, protocol, a full stdio session with a real `pcb_millpath` call).

## Where to continue

Read `planning/status.md` (block "Stand") first, then the top entry of `planning/journal.md`.
The M1a plan per DelphiScript is in `planning/research/m1a.md`; gap numbers (L…) refer to
`planning/research/m0-luecken.md`. Analysis notes of the template scripts (port plans with
line references) are in `planning/research/m1a-analyse.md`, an extract of the full analysis
digest that stays outside the repository (`%USERPROFILE%\CopperFox-work\m1a-understand\`).
All seven DelphiScripts are ported (table above). `pour-gnd` and `repour` share the pour core in
`copperfox.pcb.pour` (`engine`, `rules`, `shapes`, `connectivity`) and write through
`copperfox.io.pour_records` (decision E24); without a PCBDOC argument they take the only PcbDoc
in the current folder. They check the net's connectivity themselves and log it (main group,
isolated pads and pieces, positions in mil and mm from the board origin); Connections6 and the
net lengths are left for Altium to recalculate (L7). Board content cfx cannot write
consistently (Regions6 and ShapeBasedRegions6 that do not pair up, records that name a
polygon, authored GUID rows, ...) is refused with exit 2, nothing written. On boards with split
planes cfx repours existing polygons but neither adds nor deletes polygons (how Altium indexes
the polygon GUID rows next to the split-plane rows is not known). Open differences to Altium
(F21, E24): the spoke landing rule is fitted, not exact; cfx can place a spoke where Altium
places none (a pad Altium leaves unconnected can then be connected in cfx's file, and a piece
reached only by that spoke survives) or none where Altium places one, and the neck rule cuts
some passages slightly narrower than the neck width that Altium keeps.

Derived data (connections, net lengths, drill symbols; L7) stay as they are and move to
M2/M3 (decision E26). M1a is complete (17.12.2026, decision E29): the template runs on `cfx`
(L9) and its results were accepted in Altium by hand. The Altium check loop
(`tools/altium_check.py`, decisions E23 and E28) is built and paused.

M2 (manufacturing) is in progress, plan in `planning/research/m2.md`. `cfx fab` (package
`copperfox.fab`, decision E30) takes the layer geometry from altium-monkey's `to_gerbers`,
selects and renames the files as Altium's Gerber X2 output (`settings` reads the Gerber X2
output of the PrjPcb: plotted layers as Altium V7 layer ids, decimals, profile, drill files),
sets Altium's file attributes (`gerber_x2`) and writes the drill files as Gerber X2 itself
(`drill`). `.Print_Date`/`.Print_Time` are drawn at `--moment` in the date and time format of
the Windows regional settings, as Altium does, and `.Layer_ID` as the text's layer number
(`strings`, E31). A panel places its embedded boards' copper layers by stack position, as
Altium does (`panel_layers`, E32: an adapter around altium-monkey's child board, checked with
altium-monkey 2026.11.26). Gate check: `tests/test_fab.py` (`GateTest`, needs `CFX_TESTDATA`) compares with the
contents of Altium's zips through `tools/compare_gerber.py`. `altium_drawing`
(E33) corrects what altium-monkey draws differently from Altium: logical designators, empty pad
rows, dimensions on mask and paste films, and the panel's plane copper over its child boards.
Known remaining differences: Altium approximates arcs in regions and plane outlines by chords
(L48, up to about 11 µm), and strokes a plane's pullback beyond the board edge too.
