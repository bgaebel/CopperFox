# tools

Developer helper scripts (not part of the package). `apply_job.py` and `apply_routing.py` are the
M0 prototypes; use `cfx sch apply-job` and `cfx pcb route` instead (they write in place behind
the write protection, or with `--out` into a copy).

| Script | Purpose |
| --- | --- |
| `roundtrip.py` | M0 round trip: read every SchDoc/PcbDoc/SchLib/PcbLib of a project with altium-monkey, write it back twice, compare OLE streams, object model and the compiled netlist. `--reencode` drops cached PCB record bytes so every record is encoded from the model. Writes only to `--out`, which must lie outside the source folders. |
| `apply_job.py` | M0: execute a `job.txt` of the Altium project template (as `PlaceFromNetlist.pas` does in Altium) with altium-monkey; sheets start from `--blank` and are written only to `--out`. |
| `compare_sheets.py` | compare the sheets of two projects: compiled netlist, objects per sheet (type, position, text), differing record fields. Imports `roundtrip.py`. |
| `apply_routing.py` | M0: apply routing files of the Altium project template (TRACK, VIA, DELTRACK, DELVIA, as `RouteOnPcb.pas` does in Altium) to a PcbDoc with altium-monkey; writes only to `--out`. |
| `compare_pcb.py` | compare two PcbDocs: binary records per primitive family regardless of order, field differences, differing streams (`--base` shows which side changed them). Imports `roundtrip.py`. |
| `make_fab.py` | M0: write Gerber (classic Altium extensions with X2 attributes) and Excellon drill files of a PcbDoc with altium-monkey; `--moment` sets `.Print_Date`. Writes only to `--out`. |
| `compare_lib.py` | compare footprints or symbols of two PcbLibs/SchLibs field by field (every public scalar field of every primitive; ids and record indices left out). Used for `cfx lib create-parts` against Altium-written libraries. |
| `compare_gerber.py` | compare two folders of Gerber/Excellon output geometrically (shapely): layers paired by X2 file function, symmetric difference beyond a tolerance, drill hits one by one. Region contours fill by the nonzero rule (cut-in contours that cross after rounding), slots flashed as obrounds in Gerber drill files count as slot hits. |
| `step_pick.py` | M0: load STEP models with OpenCascade (OCP), render them off screen with VTK and tap a hole axis and an edge: pixel → triangle → B-rep face → axis or nearest edge. Writes PNGs to `--out`. |
| `viewer.py` | M0: PySide6 window for a PrjPcb (read only): schematic sheets from altium-monkey's paint IR as SVG, click selects the component; PCB from the board SVG as one Qt item per object with layer list and net highlight. `--screenshots DIR` saves PNGs, clicks with real mouse events, checks fit on start/resize and wheel zoom/pan (anchor, limits, fractional positions) and prints timings. |
| `altium_check.py` | F21 check loop (L12, E23, E28): copies PcbDocs or a PrjPcb into a run folder under `--out` and has Altium open the copies through a generated DelphiScript (`X2.EXE -RScriptingSystem:RunScript(...)`; a running Altium takes the script over). Optional repour (`--repour`), save (`--save`, lists the OLE streams Altium changed, E26) and an OutJob (`--outjob`, DRC/ERC; a PcbDoc gets a generated PrjPcb). One result file per step, `report.md` and `result.json`. `ping` only checks the command line; `diff A.drc B.drc` compares two DRC text reports. Originals are never opened by Altium. |
| `format_diff.py` (planned) | compare two Altium files stream by stream to understand format details |

Example (Windows, venv outside Dropbox):

```
%USERPROFILE%\.venvs\copperfox\Scripts\python tools\roundtrip.py <Project>.PrjPcb --out %USERPROFILE%\CopperFox-work\m0-roundtrip [--reencode]
%USERPROFILE%\.venvs\copperfox\Scripts\python tools\apply_job.py <Project>\job.txt --blank <Template>\vorlagen\Leerblatt_A3.SchDoc --project --out %USERPROFILE%\CopperFox-work\m0-job\<Project>
%USERPROFILE%\.venvs\copperfox\Scripts\python tools\compare_sheets.py <Project>\<Project>.PrjPcb %USERPROFILE%\CopperFox-work\m0-job\<Project>\<Project>.PrjPcb
%USERPROFILE%\.venvs\copperfox\Scripts\python tools\apply_routing.py <Project>\routing_kurz.txt --pcb <Before>.PcbDoc --out %USERPROFILE%\CopperFox-work\m0-route\kurz
%USERPROFILE%\.venvs\copperfox\Scripts\python tools\compare_pcb.py <After-by-Altium>.PcbDoc %USERPROFILE%\CopperFox-work\m0-route\kurz\<Project>.PcbDoc --base <Before>.PcbDoc
%USERPROFILE%\.venvs\copperfox\Scripts\python tools\make_fab.py <Board>.PcbDoc --out %USERPROFILE%\CopperFox-work\m0-fab\<Board>\cfx --moment 2026-12-12T23:46:00
%USERPROFILE%\.venvs\copperfox\Scripts\python tools\compare_gerber.py <Altium output folder> %USERPROFILE%\CopperFox-work\m0-fab\<Board>\cfx --report compare.md
%USERPROFILE%\.venvs\copperfox\Scripts\python tools\step_pick.py <model>.step [...] --out %USERPROFILE%\CopperFox-work\m0-step\pick
%USERPROFILE%\.venvs\copperfox\Scripts\python tools\altium_check.py ping --out %USERPROFILE%\CopperFox-work\altium-check
%USERPROFILE%\.venvs\copperfox\Scripts\python tools\altium_check.py run <Board>.PcbDoc --out %USERPROFILE%\CopperFox-work\altium-check --repour --save --outjob <Check>.OutJob
%USERPROFILE%\.venvs\copperfox\Scripts\python tools\altium_check.py diff <cfx>.drc <reference>.drc
%USERPROFILE%\.venvs\copperfox\Scripts\python tools\viewer.py <Project>.PrjPcb [--screenshots %USERPROFILE%\CopperFox-work\m0-viewer]
```

`viewer.py` needs `PySide6-Essentials`. `step_pick.py` needs `cadquery-ocp` (OpenCascade) and `vtk` in the venv; the STEP files can be written from a PcbLib with altium-monkey's `AltiumPcbLib.extract_embedded_models()`.
