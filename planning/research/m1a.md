# M1a – Vorlage ohne DelphiScripts: Analyse und erste Befehle

Stand 14.12.2026. Quellen: Workflow `m1a-understand` (8 Leser, ein Kritiker; Ausgaben in
`C:\Users\bjoern.gaebel\CopperFox-work\m1a-understand\`, Zusammenfassung `digest.txt`),
eigene Läufe in `C:\Users\bjoern.gaebel\CopperFox-work\m1a-cfx\`. Keine DA08-Daten im Repo.

## Die sieben DelphiScripts der Vorlage

| Skript | Eingabe (Python-Werkzeug der Vorlage) | `cfx`-Befehl (E16) | Stand |
| --- | --- | --- | --- |
| `PlaceFromNetlist.pas` | `job.txt` (`build_job.py`) | `cfx sch apply-job` | umgesetzt |
| `RouteOnPcb.pas` | `routing_*.txt` (`route_*.py`, `schritt.py`) | `cfx pcb route` | umgesetzt |
| `PlaceOnPcb.pas` | `placement.txt` | `cfx pcb place` | offen (Kern: Bauteil verschieben, L2/L4; Flip nach BOTTOM braucht L6-Flip-Map) |
| `FraesKontur.pas` | `<Board>_fraeskontur.txt` | `cfx pcb millpath` | umgesetzt |
| `GndFlaechen.pas` | – (GND-Pour auf 4 Lagen) | `cfx pcb pour-gnd` | offen (größter Block: L1, L4, L29, L30, L35) |
| `CreateLibParts.pas` | `parts_job.txt`, `modul_job.txt` | `cfx lib create-parts` | offen (zweiter Schreib-Ordner Libraries) |
| `NormalizeLibParams.pas` | `libparams_job.txt` | `cfx lib normalize` | offen |

Dazu `cfx altium check` (Prüfschleife in Altium, L12), `cfx doctor` und `cfx mcp` (L10).

## Befunde der Analyse, die die Umsetzung bestimmen

1. **Logs und Dateizeiten:** Kein Werkzeug der Vorlage liest den Inhalt der Logs; `schritt.py`
   liest nur Dateizeiten („geladen“ = Log neuer als die Routing-Datei und PcbDoc nicht älter als
   das Log). `cfx` schreibt deshalb Logs auf Englisch, aber immer vor dem Altium-Dokument, und
   der Schreibschutz lässt die Dateizeiten in Schreibreihenfolge steigen.
2. **altium-monkey-Interna:** Sobald der Builder übernommen ist, bleiben Änderungen an
   Records beim Speichern erhalten (Digest-Vergleich), auch für Components6 und Polygons6.
   Löschen gibt es nur über interne Wege (L1). Alles davon liegt in `copperfox/io/pcb.py` (L14).
3. **Toleranzen je Skript verschieden:** RouteOnPcb 2000 interne Einheiten (0,2 mil),
   PlaceOnPcb-KEEPOUT und FraesKontur 100 (0,01 mil); nicht vereinheitlichen.
4. **Altium läuft im Alltag:** Der Schreibschutz lehnt ab, solange `X2.EXE` läuft;
   `--allow-altium` erlaubt es; das Dokument darf dann in Altium nicht offen sein. Ob Altium
   eine von außen geänderte offene Datei erkennt, ist ungeprüft.
5. **Noch nicht abgedeckt:** Schreiber der Vorlage selbst (`build_job.py` kopiert Leerblätter,
   `pcb_vorlagen.py` ändert Board6) laufen ohne Schreibschutz; es gibt kein `cfx undo` (nur den
   Snapshot); keine Altium-Referenz für Flip nach BOTTOM, zurückgeschriebenen Pour, ADD in
   `Parts.*` – das braucht die Prüfschleife (L12).
6. **Prüfschleife (L12):** Altium Designer Develop 26.12.2.8, `C:\Program Files\Altium\ADDevelop\X2.EXE`;
   Server-Befehle `ScriptingSystem:RunScriptFile`, `WorkspaceManager:Compile`,
   `PCB:DesignRuleCheck`, `Client:QuitFromEDAClient`. Vorgeschlagener Aufruf (ungetestet):
   `X2.EXE -RScriptingSystem:RunScriptFile(FileName=<cfx_check.pas>|ProcName=CfxCheck)`.
   Erster Versuch nur mit Björn (Anmeldung, eine Instanz, Dialoge).

## Ergebnis `cfx pcb route` (14.12.2026)

Portiert aus `tools/apply_routing.py` (M0, byte-gleich mit Altium). Neu: an Ort und Stelle
hinter dem Schreibschutz, Startprüfungen wie RouteOnPcb (Name `routing_*`, Ordner des PcbDoc,
nicht älter als das PcbDoc; `--force`), PcbDoc wird im Ordner gefunden, wenn es genau eines
gibt, `<routing>.log` daneben, leeres Netzfeld = ohne Netz ohne Fehler, unbekannte Lage → TOP
mit Fehlermeldung. Exit 0 ohne, 1 mit Zeilenfehlern, 2 bei abgelehnter Eingabe, 3 bei
Ablehnung durch den Schreibschutz.

Test gegen die History von DA08_CPU (`tests/test_pcb_route.py`, mit `CFX_TESTDATA`):
`routing_kurz.txt` auf v40 → Bahnen wie v41; `routing_vias.txt` auf v43 → Bahnen und Vias wie
v44 (Lage, Koordinaten, Breite, Durchmesser, Bohrung, Netz).

## Ergebnis `cfx sch apply-job` (14.12.2026)

Portiert aus `tools/apply_job.py` (M0, F9 bestanden). Neu: Blätter an Ort und Stelle unter dem
Namen aus der Job-Datei, `job.log` neben der Job-Datei, ein schon gefülltes Blatt wird
abgelehnt (wie in der Vorlage beschrieben würde sonst alles doppelt gesetzt; `--blank` oder
`--force`). Ein Fehler in einem Blatt verhindert das Schreiben der anderen nicht.

- **Harness-Fehler des M0-Werkzeugs behoben:** altium-monkey nimmt Type Label und Entries nur
  vor dem Einfügen des Connectors an; der Connector wird jetzt nach seinen HENTRY-Zeilen
  eingefügt (wie `FlushHarn` im Skript). DA08_CPU_Probe: vorher 32 Fehler, Connectors ohne
  Entries; jetzt 0 Fehler, Harness Connector, Entries, Types und Signal Harness gleich wie in
  Altiums Blättern (`tools/compare_sheets.py`), nachdem Schrift und Farbe der Entries
  (Systemschrift, 7354880) und die Linienbreite des Signal Harness (klein) übernommen sind.
- **DA08_CPU:** Netzliste und Objekte gleich wie mit dem M0-Werkzeug (164 Netze, 93 Bauteile).
- Nicht geändert (L8, M1b): automatische Junctions, Autoposition von Designator/Comment,
  Blattnummern; IntLib-Bauteile werden noch nicht gefunden.

## Ergebnis `cfx pcb millpath` (14.12.2026)

Ersetzt `FraesKontur.pas`, nur mit öffentlicher API von altium-monkey (`add_track`, `add_arc` auf
`PcbLayerRef.mechanical(n)`). Lage aus der `LAGE`-Zeile oder `--layer` (1..32 wie im Skript),
„schon da“ mit 100 internen Einheiten (0,01 mil) und 0,01° wie im Skript, Bahnbreite nicht
verglichen. Mechanical 17 und höher teilen sich in altium-monkey eine alte Lagen-Nummer (72);
verglichen wird deshalb über die v7-Lagen-ID. Abweichung vom Skript: Statt der Rückfrage
„auf der Lage liegen schon Objekte“ lehnt `cfx` ab, wenn die Lage andere Objekte als diese
Kontur trägt (`--force` setzt trotzdem) – vermutlich die falsche Lage.

Probe mit `fraeskontur.py` der Vorlage (Kopie von DA08_CPU, 4 Stege → 16 Bahnen, 4 Bögen auf
Mechanical 6; eingebauter Test-Umriss → 15 Bahnen, 11 Bögen auf Mechanical 20): Bahnen und
Bögen nach dem Wiederlesen exakt wie in der Textdatei, zweiter Lauf setzt nichts. Eine
Altium-Referenz gibt es nicht (kein FraesKontur-Lauf in der DA08-History); offen für die
Prüfschleife (F21).

## Unabhängige Prüfung (14.12.2026)

Workflows `m1a-review` (3 Prüfer, je ein Gegenprüfer) und `m1a-recheck` (3 Prüfer);
Reproduktionen in `C:\Users\bjoern.gaebel\CopperFox-work\m1a-review\` und `...\m1a-recheck\`.
Erste Runde 20 Befunde (18 bestätigt, 2 widerlegt: Dropbox-Pfad außerhalb von Dropbox, Job ohne
DOC – beides wie im .pas), zweite Runde 13 Randfälle. Alle bestätigten Befunde sind behoben und
mit Tests abgesichert; die Schreibregeln stehen in E18. Wichtigste Punkte:

- Schreiben „alles oder nichts“ mit Rückbau; Meldung nennt Dateien, die nicht zurückgingen.
- Git-Snapshot nur für verfolgte Dateien, die sich vom HEAD unterscheiden (Blob-Vergleich),
  Rest als Kopie in `.cfx/backup/` (ignoriert sich selbst). Vorher wurde bei jedem Lauf in
  einem Git-Projekt das ganze PcbDoc als unversionierte Datei kopiert, weil die Logs
  (`*.log`, ignoriert) als nicht verfolgt galten.
- `--out` nur für eine Kopie anderswo, Alias-sicher; schreibt ebenfalls atomar.
- Unklarer Altium-Zustand (Prozessliste scheitert) = Ablehnung.
