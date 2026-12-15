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

Make the package importable without building it (no setuptools in the venv yet): put a file
`copperfox-dev.pth` into the venv's `Lib\site-packages` that holds the absolute path of this
repository's `src` folder. Then:

```powershell
& "$env:USERPROFILE\.venvs\copperfox\Scripts\python.exe" -m copperfox version
```

Alternatively `pip install -e .` (needs setuptools from PyPI) installs the `cfx` command.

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

The `tests/test_pcb_place_*.py` modules import helpers from `test_pcb_place`, so run them through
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
| `cfx lib create-parts <parts_job.txt or modul_job.txt> [--lib-root DIR] [--out DIR] [--allow-altium]` | `CreateLibParts.pas` | new PcbLib/SchLib files (never over existing ones) or parts added to libraries named with `ADD`, `<job>.log` |
| `cfx lib normalize <libparams_job.txt> [--lib-root DIR] [--out DIR] [--allow-altium]` | `NormalizeLibParams.pas` | the SchLibs and SchDocs whose block changed something, `<job>.log` |

Exit codes: 0 no errors, 1 line errors (files still written, as the DelphiScripts did),
2 input refused, 3 refused by the write protection, 4 internal error (`cfx pcb place`: nothing
written). Writes in place go through
`copperfox.guard.WriteSession` (snapshot first: a git ref, or a copy in `.cfx/History/<time>/`
next to the file; all or nothing; decisions E18, E20); `--out` writes a
copy and is refused when it points into a source folder (the folder of the job and of every file
the job names). Every command checks its input with `commands._output.check_input` (no NTFS data
stream, no trailing dot, the log `<input>.log` must not be the input) and prints its log only
after the files are written.

## Where to continue

Read `planning/status.md` (block "Stand") first, then the top entry of `planning/journal.md`.
The M1a plan per DelphiScript is in `planning/research/m1a.md`; gap numbers (L…) refer to
`planning/research/m0-luecken.md`. Analysis notes of the template scripts (port plans with
line references) are in `planning/research/m1a-analyse.md`, an extract of the full analysis
digest that stays outside the repository (`%USERPROFILE%\CopperFox-work\m1a-understand\`).
Six of the seven DelphiScripts are ported (table above); next in M1a are `cfx pcb pour-gnd`
(replaces `GndFlaechen.pas`) with Repour, derived data (L7) and `cfx mcp`, then the Altium check loop (F21) and switching
the template over to `cfx` (in a session in the template repository).
