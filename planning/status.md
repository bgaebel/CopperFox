# Status

## Stand

- **Datum:** 14.12.2026
- **Meilenstein:** M0 Machbarkeit – abgeschlossen 14.12.2026 mit Go (E14); nächster: M1a
- **Erledigt:** Projektplan, Anforderungen A1–A13, Entscheidungen E1–E11, Name CopperFox,
  Ordnerstruktur, GitHub-Repository https://github.com/bgaebel/CopperFox (privat),
  `.gitattributes`; M0: altium-monkey 2026.11.26 unter Windows installiert, Rundlauf
  `tools/roundtrip.py` mit _Beispiel und DA08_CPU (30 Dateien) byte-gleich, in Altium ohne Fehler
  (Punkt 2 erledigt); Punkt 3: `tools/apply_job.py` schreibt die `job.txt` von _Beispiel und
  DA08_CPU ohne Altium, Netzlisten gleich, `verify_sheets.py` OK, Prüfung in Altium bestanden
  (Punkt 3 erledigt); Abweichungen nur optisch (Autoposition der Texte, automatische Junctions,
  Blattnummer; `research/m0.md`); Punkt 4: `tools/apply_routing.py` legt `routing_kurz.txt`
  und `routing_vias.txt` von DA08_CPU ohne Altium, gegen die Altium-Stände aus der History
  verglichen (`tools/compare_pcb.py`): Bahnen byte-gleich, Vias gleich bis auf ihre GUID, Löschen
  geprüft; offen sind nur abgeleitete Daten (Luftlinien, Netzlängen, Bohr-/Via-Cache);
  Punkt 5: `tools/make_fab.py` und `tools/compare_gerber.py` – Gerber und Bohrdaten aus
  altium-monkey gegen Altiums Ausgabe (EtherCATConnectBoard, DA08_CPU-Nutzen aus `DA08_CPU_Probe`):
  Einzelplatinen auf allen Lagen innerhalb 2,5 µm gleich, alle Bohrungen gleich; beim Nutzen
  fehlen die Innenlagen der eingebetteten Platine, dazu `.Layer_ID` und Datumsformat (Punkt 5
  erledigt); Punkt 6: `cadquery-ocp` 8.0.1.1.0 und `vtk` 9.6.2 installiert, 46 STEP-Modelle
  aus vier DA08_CPU-Libraries byte-gleich ausgelesen und geladen, `tools/step_pick.py` tippt
  Kante (46/46) und Bohrungsachse (8 von 8 Modellen mit sichtbarer Bohrung) an (Punkt 6 erledigt);
  Punkt 7: Lückenliste `research/m0-luecken.md` (47 Lücken, aus 124 gegengeprüften Einzelbefunden):
  Dateiformat kein Hindernis, aber altium-monkey ist kein Bearbeitungs- und Rechenkern (Löschen,
  Verschieben, Update PCB, Repour, DRC, Konnektivität, Undo fehlen); rund 65–135 Wochen statt
  34–54 laut Roadmap (Punkt 7 erstellt, Bewertung F11); Punkt 8: `PySide6-Essentials` 6.12.1
  installiert, `tools/viewer.py` zeigt die vier DA08_CPU-Blätter und das PcbDoc mit Zoom,
  Lagenliste, Klick auf Bauteil (Schaltplan) und Netz-Hervorhebung (Platine); Blatt 0,2–2,7 s,
  Platine rund 2,9 s bis zur Anzeige, Neuzeichnen unter 0,1 s (Punkt 8 erledigt); nach Björns
  Test: Blatt füllt die Ansicht, Schaltplan-Texte an der richtigen Höhe, Mausrad zoomt genau am
  Mauszeiger; F11–F14 und F16 beantwortet (A14–A16, E12), `LICENSE` (AGPL-3.0, E4) angelegt;
  F10 bestanden, Go (F19, E14), Repour schon in M1 (F15, E15), Roadmap nach Features umgebaut
  mit M1a/M1b (F17), Altium-Fachbegriffe englisch (E13); M2-Gate-Platinen gewählt (F18):
  EtherCATConnectBoard, DA08_CPU-Nutzen, DA08_AnalogBoard-Nutzen Rev40; Plane-Lagen in M2 (F20, A17)
- **Nächster Schritt:** M1a beginnen: Paket `src/copperfox/` mit Anpassungsschicht um altium-monkey, `cfx`-Gerüst und
  automatische Prüfschleife in Altium (L14, L10, L12). Linux-Prüfung auf später verschoben
- **Blockiert durch:** nichts

## Offene Fragen

| Nr | Frage | Besitzer | Status |
| --- | --- | --- | --- |
| F1 | GitHub: wo liegt das Repository? | Björn | erledigt: github.com/bgaebel/CopperFox (E10); Name auf PyPI vor erster Veröffentlichung prüfen |
| F2 | Namensschema im Code | Björn | entschieden: PEP 8 (E7) |
| F3 | Oberflächen-Technik | Björn | entschieden: PySide6 (E11) |
| F4 | (gestrichen: Frage beruhte auf einer falschen Annahme über Beteiligte) | – | gestrichen |
| F5 | Altium-Abo: Laufzeit, Kündigungsfrist | Björn | irrelevant für den Plan, kein Termin daraus |
| F6 | Testdaten im Repository | Björn | entschieden: keine Firmendaten (E8) |
| F7 | Git im Dropbox-Ordner, `.venv` | Björn | entschieden (E9) |
| F11 | Lückenliste bewerten (`research/m0-luecken.md`): Die Lücken ergeben rund 65–135 Wochen Teilzeit gegenüber 34–54 in der Roadmap. Roadmap neu schätzen? Vorschläge: M1 in M1a/M1b teilen, M2 auf Gerber/Bohr/PnP/BOM schärfen, M3 anheben oder begrenzen. Grundlage für Go/No-Go (M0 Punkt 9) | Björn | erledigt 14.12.2026: „Die Zeitangabe ist mir egal, es dauert wie lange es dauert; wichtig sind die Features“ (E12). Umbau der Roadmap nach Features → F17 |
| F12 | Welche Ausgaben verlangen Fertiger und Bestücker: Excellon mit klassischen Endungen oder Altiums Gerber-X2-Paket? IPC-2581, ODB++, IPC-D-356, welches Pick-and-Place-Format? Welche drei Platinen gelten für das M2-Gate? | Björn | erledigt 14.12.2026: fast nur Gerber X2 als fertiges Zip; „alles, was im Zip steht, brauche ich“ (A14, 17 Dateien, `research/m0.md`). Gate-Platinen → F18 |
| F13 | Umfang des M3-Gates: DRC nur für Björns Regelsatz (rund 15 Arten) oder alle Regeln? Repour gleich Altium heißt gleiche Topologie und Fläche oder deckungsgleich auf 2,5 µm? Darf der DRC Altiums gespeicherten Pour verwenden? | Björn | erledigt 14.12.2026: Der Pour muss nicht exakt wie Altium aussehen, sich aber so anfühlen; Verbesserungen erwünscht; Details, wenn die Grundstruktur steht (A15) |
| F14 | Öffnet Altium die Testdateien der Lückenprüfung ohne Meldung? `C:\Users\bjoern.gaebel\CopperFox-work\m0-gaps\sch\out\e2_move\DA08_CPU.PrjPcb` und `e3_rot` (R306 verschoben/gedreht), `C:\Users\bjoern.gaebel\CopperFox-work\m0-gaps\view3d\moved_U300b.PcbDoc` (U300 verschoben), `C:\Users\bjoern.gaebel\CopperFox-work\m0-gaps\rules\out\DA08_CPU_rules.PcbDoc` (Regel angehängt), `C:\Users\bjoern.gaebel\CopperFox-work\m0-gaps\pour\out\necks_forced.PcbDoc` (Polygon-Record neu geschrieben), `C:\Users\bjoern.gaebel\CopperFox-work\m0-gaps\project\prj_out\DA08_CPU__DA08_CPU.PrjPcb`, `C:\Users\bjoern.gaebel\CopperFox-work\m0-gaps\project\lib_out\*` (neu angelegte Libraries) | Björn | erledigt 14.12.2026: „alles passed“ |
| F15 | Repour in M1: Soll CopperFox schon in M1 selbst einen Repour machen (`GndFlaechen.pas` der Vorlage macht einen Repour), oder nach schreibenden Schritten nur warnen und den Repour Altium überlassen? | Björn | erledigt 14.12.2026: CopperFox macht den Repour selbst, schon in M1 (E15); Begriffe englisch (E13) |
| F16 | Kommen in künftigen Projekten Varianten, DbLib/Vault-Bauteile, Starrflex oder Plane-Lagen vor? Sonst werden die Lücken dazu zurückgestellt | Björn | erledigt 14.12.2026: Starrflex und Flex nicht ausgeschlossen; Varianten, DbLib/Vault und Plane-Lagen vorerst nicht (A16). Altium Part Search → `ideas.md` |
| F17 | Roadmap nach Features umbauen? Vorschläge 1–8 aus `research/m0-luecken.md` (M1 in M1a „Vorlage ohne DelphiScripts“ und M1b „Update PCB und Libraries“ teilen, ERC aus M1 nehmen, M2 auf das Gerber-X2-Zip schärfen, Konnektivität und Editor-Kern einmal bauen, Doku-Werkzeug einplanen, Altium-Prüfschleife früh), Wochenangaben nur zur Orientierung | Björn | erledigt 14.12.2026: „ja, von mir aus“ – Roadmap umgebaut (M1a/M1b, Features je Meilenstein mit L-Nummern) |
| F18 | Welche drei Platinen gelten für das M2-Gate (Gerber-X2-Zip deckungsgleich mit Altium)? Vorschlag: EtherCATConnectBoard (2 Lagen), DA08_CPU-Nutzen aus `DA08_CPU_Probe` (4 Lagen, Nutzen) und eine weitere, für die ein Altium-Zip vorliegt | Björn | erledigt 14.12.2026: drittens DA08_AnalogBoard-Nutzen Rev40 (Planes, Mehrkanal, Umriss mit Bögen/Ausschnitten, 0,4 mm QFN; `research/m0.md`); Ersatz DA08_BridgeExcitation |
| F19 | Go/No-Go für M0 (Punkt 9): mit altium-monkey als Lese- und Schreibschicht weiterbauen (Go) oder Grundlage wechseln (No-Go: AltiumSharp oder eigene Schicht)? Grundlage: Punkte 2–8 in `research/m0.md`, Lückenliste | Björn | erledigt 14.12.2026: Go (E14) |
| F10 | Öffnet Altium die mit `apply_routing` geschriebenen PcbDocs (`m0-route\kurz+vias`, `m0-route\del`) ohne Meldung? Bahnen und Vias wie in History v44 bzw. v43? Berechnet Altium Luftlinien und Netzlängen beim Öffnen neu? DRC wie bei v44? | Björn | erledigt 14.12.2026: „passed“ |
| F9 | Öffnet Altium die mit `apply_job` geschriebenen Blätter (DA08_CPU, _Beispiel) ohne Meldung? Validate wie beim Original? Wie wirken Designator/Comment-Lage und T-Abzweige ohne automatische Junction? | Björn | erledigt 14.12.2026: „Prüfung in Altium bestanden“ |
| F8 | Öffnet Altium die Rundlauf-Kopien ohne Meldung (auch den neu kodierten Platinenumriss)? Validate, DRC und Netzliste gleich wie im Original? | Björn | erledigt 14.12.2026: „Test in Windows durchgeführt! Alles ohne Fehler.“ |
| F20 | Plane-Lagen: In F16 „vorerst nicht“ – aber DA08_AnalogBoard und DA08_PowerSupply haben negative Plane-Lagen, und sie stehen in deren Gerber-Zip. Gelten Plane-Lagen damit doch für M2 (Gate-Platine AnalogBoard), oder bleibt es bei „vorerst nicht“ (dann BridgeExcitation als dritte Gate-Platine)? | Björn | erledigt 14.12.2026: „Ja, Planes in M2“ (A17); AnalogBoard bleibt Gate-Platine |
