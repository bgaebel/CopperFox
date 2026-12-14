# tools

Developer helper scripts (not part of the package).

| Script | Purpose |
| --- | --- |
| `roundtrip.py` | M0 round trip: read every SchDoc/PcbDoc/SchLib/PcbLib of a project with altium-monkey, write it back twice, compare OLE streams, object model and the compiled netlist. `--reencode` drops cached PCB record bytes so every record is encoded from the model. Writes only to `--out`, which must lie outside the source folders. |
| `format_diff.py` (planned) | compare two Altium files stream by stream to understand format details |

Example (Windows, venv outside Dropbox):

```
%USERPROFILE%\.venvs\copperfox\Scripts\python tools\roundtrip.py <Project>.PrjPcb --out %USERPROFILE%\CopperFox-work\m0-roundtrip [--reencode]
```
