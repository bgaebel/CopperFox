# Journal

Laufendes Arbeitsprotokoll: was in jeder Session getan wurde, neueste Session oben.
Je Eintrag: Datum, Ort (Claude-Chat oder Claude Code), Schritte, geänderte Dateien, Verweise auf
A/E/F-Nummern, nächster Schritt. Kurz halten; Begründungen gehören nach `decisions.md`.

## 14.12.2026 – Claude Code, M0 Punkt 3 (job.txt direkt schreiben)

1. Björn hat die Rundlauf-Kopien in Altium geprüft: „Test in Windows durchgeführt! Alles ohne
   Fehler.“ → F8 erledigt, M0 Punkt 2 abgehakt (status, roadmap, research/m0.md).
2. `PlaceFromNetlist.pas`, `job.txt`/`job.log`/`netlist.yaml` von _Beispiel gelesen; DA08_CPU hat
   eine eigene `job.txt` (07.12.) passend zu seinen Blättern → zweiter, größerer Testfall.
3. `tools/apply_job.py` geschrieben (Zustandsautomat über die Job-Zeilen, Ausgabe nur nach
   `--out`, Pfade vom anderen Rechner über `\Dropbox\` abgebildet) und `tools/compare_sheets.py`
   (Netzliste, Objekte je Blatt, Record-Felder).
4. Korrekturen nach dem Vergleich: Sheet-Name/Dateiname nicht doppelt anlegen (Hierarchie war
   kaputt, Netzliste 4 statt 9 Bauteile); ENTRY gehört wie in Altium zum letzten Sheet-Symbol, auch
   mit Zeilen dazwischen; Symbolname mit `:` über `original_name`; Farben/Schrift wie Altiums
   Standardobjekte; DesignItemId und LibraryPath `*` wie Altium.
5. Ergebnis: _Beispiel und DA08_CPU 0 Fehler, Netzlisten gleich (164 Netze, 93 Bauteile),
   `verify_sheets.py` gleiches Ergebnis wie beim Altium-Original (501/501 Pins). Rest optisch
   (Autoposition, 68 Auto-Junctions, Blattnummer) → `research/m0.md`, F9 neu.
6. Geändert: `tools/apply_job.py`, `tools/compare_sheets.py` (neu), `tools/README.md`,
   `planning/research/m0.md`, `planning/roadmap.md`, `planning/status.md`, dieses Journal.
   Ausgaben in `C:\Users\bjoern.gaebel\CopperFox-work\m0-job\` (außerhalb Repo, E8).
7. Committet (Branch `m0-apply-job`, per Fast-Forward nach `main`) und `main` nach GitHub gepusht.

**Nächster Schritt:** Björn prüft die Blätter in Altium (F9); M0 Punkt 4 (`routing_kurz.txt` ins
PcbDoc).

## 14.12.2026 – Claude Code, Beginn M0

1. Projekt eingelesen (status, requirements, decisions, roadmap, journal, architecture).
   Auffällig: Änderungen der Chat-Session noch nicht committet; `LICENSE` fehlt noch.
2. Ordner der Altium-Projekt-Vorlage und DA08_CPU zur Session hinzugefügt (nur lesen, E8).
   `_Beispiel` enthält nur PrjPcb + 2 SchDoc (kein PcbDoc); DA08_CPU: PrjPcb, 4 SchDoc, 1 PcbDoc,
   keine Libraries im Projektordner.
3. venv `C:\Users\bjoern.gaebel\.venvs\copperfox` (Python 3.13.7, E9) angelegt, altium-monkey
   2026.11.26 und ruff installiert.
4. `tools/roundtrip.py` geschrieben: Rundlauf je Datei (gen1, gen2), Vergleich Ströme, Objektmodell,
   Netzliste; Option `--reencode` (PCB-Records aus dem Modell neu kodieren). Ausgabe nach
   `C:\Users\bjoern.gaebel\CopperFox-work\` (außerhalb Repo und Dropbox, E8). `CFX_TESTDATA` noch
   nicht gesetzt, Pfade direkt übergeben.
5. Läufe mit _Beispiel und DA08_CPU (30 Dateien): alles byte-gleich, Netzlisten gleich; mit
   `--reencode` nur `BoardRegions/Data` anders (erweiterte Eckpunkte angehängt). Befunde in
   `research/m0.md`; roadmap M0 Punkte 1–2 teilweise abgehakt.
6. Geändert: `tools/roundtrip.py` (neu), `tools/README.md`, `planning/research/m0.md` (neu),
   `planning/roadmap.md`, `planning/status.md` (F8 neu), `planning/ideas.md`, dieses Journal.
7. Alles committet (inkl. der offenen Änderungen aus der Chat-Session) auf Branch `m0-roundtrip`
   (dd8f596), danach per Fast-Forward nach `main` übernommen und `main` nach GitHub gepusht.

**Nächster Schritt:** Björn prüft die Kopien in Altium (Pfade in `research/m0.md`); parallel M0
Punkt 3: `_Beispiel/job.txt` direkt in SchDocs schreiben und gegen `PlaceFromNetlist` vergleichen.

## 14.12.2026 – Claude-Chat (claude.ai), Projektstart

1. Altium-Projekt-Vorlage gesichtet (README, fahrplan, tools/): Python liest Altium-Dateien selbst,
   geschrieben wird über 7 DelphiScripts in Altium.
2. Erster Plan: KiCad als Editor + eigene Kette. Verworfen, nachdem Björn festlegte: Altium-Format
   bleibt Master (A3 → E1).
3. Recherche: altium-monkey (Python, liest/schreibt Altium-Dateien, Gerber ohne Altium) als Basis
   (E2); Ergebnisse in `research/sources-2026-12-14.md`.
4. Anforderungen A1–A13 festgelegt, u. a. Hand-Routing mit Online-DRC (A6), 3D mit STEP (A11),
   Ausrichten an Kante/Fläche/Bohrungsachse (A12).
5. Name CopperFox, Befehl `cfx`, Open Source unter AGPL-3.0 (E3, E4).
6. Projektplan als Claude Doc mit Architektur- und Roadmap-Diagramm:
   https://claude.ai/artifact/3dbb9RX1opPP8L9cWYeKjc (Stand 14.12.2026, wird nicht weitergepflegt).
7. Ordnerstruktur angelegt: README, CLAUDE.md, .gitignore, `planning/`, `docs/`, `src/`, `tests/`, `tools/`.
8. Entscheidungen E7–E11: PEP 8, keine Firmendaten im Repo, Git in Dropbox mit `.venv` außerhalb,
   Repo unter eigenem Account, Oberfläche PySide6.
9. Björn hat https://github.com/bgaebel/CopperFox angelegt; `.gitattributes` um Binär-Regeln für
   Altium- und STEP-Dateien ergänzt.
10. Journal eingeführt (diese Datei); Regel in `CLAUDE.md`.

**Nächster Schritt:** Weiterarbeit in Claude Code im Ordner CopperFox, Beginn M0.
