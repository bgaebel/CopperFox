# tools

Developer helper scripts (not part of the package).

| Script | Purpose |
| --- | --- |
| `roundtrip.py` | M0 round trip: read every SchDoc/PcbDoc/SchLib/PcbLib of a project with altium-monkey, write it back twice, compare OLE streams, object model and the compiled netlist. `--reencode` drops cached PCB record bytes so every record is encoded from the model. Writes only to `--out`, which must lie outside the source folders. |
| `apply_job.py` | M0: execute a `job.txt` of the Altium project template (as `PlaceFromNetlist.pas` does in Altium) with altium-monkey; sheets start from `--blank` and are written only to `--out`. |
| `compare_sheets.py` | compare the sheets of two projects: compiled netlist, objects per sheet (type, position, text), differing record fields. Imports `roundtrip.py`. |
| `apply_routing.py` | M0: apply routing files of the Altium project template (TRACK, VIA, DELTRACK, DELVIA, as `RouteOnPcb.pas` does in Altium) to a PcbDoc with altium-monkey; writes only to `--out`. |
| `compare_pcb.py` | compare two PcbDocs: binary records per primitive family regardless of order, field differences, differing streams (`--base` shows which side changed them). Imports `roundtrip.py`. |
| `format_diff.py` (planned) | compare two Altium files stream by stream to understand format details |

Example (Windows, venv outside Dropbox):

```
%USERPROFILE%\.venvs\copperfox\Scripts\python tools\roundtrip.py <Project>.PrjPcb --out %USERPROFILE%\CopperFox-work\m0-roundtrip [--reencode]
%USERPROFILE%\.venvs\copperfox\Scripts\python tools\apply_job.py <Project>\job.txt --blank <Template>\vorlagen\Leerblatt_A3.SchDoc --project --out %USERPROFILE%\CopperFox-work\m0-job\<Project>
%USERPROFILE%\.venvs\copperfox\Scripts\python tools\compare_sheets.py <Project>\<Project>.PrjPcb %USERPROFILE%\CopperFox-work\m0-job\<Project>\<Project>.PrjPcb
%USERPROFILE%\.venvs\copperfox\Scripts\python tools\apply_routing.py <Project>\routing_kurz.txt --pcb <Before>.PcbDoc --out %USERPROFILE%\CopperFox-work\m0-route\kurz
%USERPROFILE%\.venvs\copperfox\Scripts\python tools\compare_pcb.py <After-by-Altium>.PcbDoc %USERPROFILE%\CopperFox-work\m0-route\kurz\<Project>.PcbDoc --base <Before>.PcbDoc
```
