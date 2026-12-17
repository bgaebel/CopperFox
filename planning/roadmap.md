# Roadmap

Meilensteine M0–M8 (nicht verwechseln mit den Projektphasen P0–P7 der Altium-Projekt-Vorlage).
Nach Features geordnet (F17, 14.12.2026): Jeder Meilenstein nennt die Lücken aus
`research/m0-luecken.md` (L-Nummern), die er schließt. Zeitangaben gibt es keine mehr (E12);
ein Meilenstein ist fertig, wenn sein Gate erfüllt ist. Die Lückenliste schätzt den Aufwand
nur zur Orientierung.

| Nr | Meilenstein | Features (Lücken) | Gate: erst weiter, wenn … | Status |
| --- | --- | --- | --- | --- |
| M0 | Machbarkeit | Rundlauf, Schaltplan und Routing ohne Altium schreiben, Gerber-Vergleich, STEP aus PcbLib, Viewer-Durchstich, Lückenliste | Altium öffnet alles, Netze gleich, Lückenliste bewertet | erledigt 14.12.2026: Go (E14); Linux-Prüfung später |
| M1a | Vorlage ohne DelphiScripts | Paket `src/copperfox/` mit Anpassungsschicht um altium-monkey (L14); `cfx`-Befehle und MCP-Server (L10); Schreibschutz und Git-Sicherung (L11); automatische Prüfschleife in Altium als Entwicklerwerkzeug unter `tools/`, solange das Abo läuft (L12, E23); PCB-Objekte löschen (L1); Bauteile im Schaltplan und auf der Platine verschieben, drehen, Seite wechseln (L2, L3); Text-Records (L4); Repour mit Konnektivität: Inseln, Thermals, Dead Copper, Regel-Scope, Pour zurückschreiben (L28, L30, L29, L35, E15, E17); Spiegeln der Mechanical-Lagenpaare für Bauteile unten (aus L6, E17); kleine Fehler (L13); restliche DelphiScripts portieren, Vorlage auf CopperFox umstellen (L9) | Claude führt den Ablauf der Vorlage ohne „Run Script“ aus, Selbsttest der Vorlage grün, Altium öffnet die Ergebnisse ohne Meldung und Validate ist sauber (geprüft über L12) | in Arbeit: alle sieben DelphiScripts portiert, Schreibschutz, `cfx mcp` (E25); L7 nach M2/M3 verschoben (E26); erledigt 17.12.2026: Gate mit Björns Prüfungen in Altium (F26 ganzer Ablauf der Vorlage, F25 Guss) statt über L12; L12-Werkzeug gebaut (`tools/altium_check.py`, E28), Prüfschleife pausiert (E29) |
| M1b | Update PCB und Libraries | Update PCB aus dem Schaltplan (ECO): Bauteile, Nets, Klassen, Regeln aus Parameter Sets, Rooms (L5); Update from Libraries (L6); PlaceFromNetlist vollständig: automatische Junctions, Autoposition von Designator und Comment, Blattnummern (L8) | Update PCB an einem DA08-Projekt ohne Altium; Altiums eigener Vergleich (ECO) findet danach keine Unterschiede | offen |
| M2 | Fertigung | `cfx fab`: Gerber-X2-Zip wie Altiums Export (A14, L23): Bohrdaten als Gerber, Altiums Dateinamen, Zip; Nutzen mit Innenlagen (L15); Sondertexte und Datumsformat (L18); Exposed-Pad-Öffnungen (L19); Bemaßung auf der Paste (L20); keine stillen Fehler (L21); Ausgabe-Einstellungen aus OutJob/PrjPcb (L22); Plane-Lagen im Nutzen (L16) und Mehrkanal-Designatoren (L17), weil die dritte Gate-Platine sie hat (F20, A17); Bohrsymbole für den Bohrplan selbst zuordnen statt aus `HOLESHAPEHASH` in Board6 (aus L7, E26) | Zip deckungsgleich mit Altiums Export bei 3 Platinen: EtherCATConnectBoard, DA08_CPU-Nutzen, DA08_AnalogBoard-Nutzen Rev40 (F18) | in Arbeit seit 17.12.2026 (F28) |
| M3 | DRC und Pour-Feinschliff | DRC-Kern mit Clearance, Kurzschluss, Platinenrand (L31); Fertigungs- und Bestückungsprüfer (L32); Regel-Scope vollständig (Rest von L29); Abgleich mit Altiums DRC-Bericht und Fehlerplatinen (L33); Pour wie Altium in der Wirkung, schraffierter Pour (L34, Rest von L35, A15); Luftlinien und Netzlängen selbst berechnen, für DRC, Viewer und Berichte, statt `Connections6`/`Nets6` zu lesen (aus L7, E26) | Pour und DRC wirken wie in Altium (nicht deckungsgleich, Verbesserungen erlaubt, A15), alle Fehler der Fehlerplatinen erkannt | offen |
| M4 | Viewer 2D und Editor-Kern | Viewer mit Altium-Farben und -Tasten, verknüpften Bildern, schnellem Laden (L38); Editor-Kern einmal für Schaltplan und PCB: Undo, räumlicher Index, Teil-Neuzeichnen (L37); PDF-Drucke (L46); Doku-Werkzeug `cfx docs` (A8, L45) | Björn entscheidet: Bedienung passt, weiter mit dem Editor | offen |
| M5 | Schaltplan-Editor | verschieben, drehen, Draht, Net Label, Power Port, Bauteil aus dem Index (A5), Parameter, Annotation, Kopieren/Einfügen; ERC nach der Matrix der PrjPcb (L39) | echte Korrektur an DA08 ohne Altium erledigt | offen |
| M6 | PCB-Editor | Bauteile verschieben/drehen, Bahnen 45°/90°, Vias, Lagenwechsel, Luftlinien, Online-DRC, Bemaßungen (L40, A6) | Handrouting eines Bereichs DRC-sauber ohne Altium | offen |
| M7 | 3D und Ausrichten | 3D-Ansicht mit STEP; Ausrichten an Kante, Fläche, Bohrungsachse (L42, A12); Lage ins PcbDoc; STEP-Export der bestückten Platine (L41); 3D-Kleinigkeiten (L43) | Stecker am Gehäuse-STEP ausgerichtet, Lage im PcbDoc | offen |
| M8 | Pilotprojekt | nächstes neues Projekt komplett in CopperFox | Pilot gefertigt und in Betrieb → Altium-Abo kündigen (E5) | offen |

**Nur bei Bedarf** (kein Meilenstein, A16): Linux-Prüfpaket (L44, Björn: später); Stückliste,
Pick and Place, IPC-2581, IPC-D-356, ODB++ (L24, L25, L27); Varianten (L26); weitere Regelarten (L36); Workspace
`.DsnWrk` (L47); DbLib/Vault. Starrflex und Flex bleiben im Datenmodell möglich (A16).

Reihenfolge: M1a vor allem anderen. M2 und M3 können nach M1a parallel zu M1b laufen; M4 braucht
nur M0. Konnektivität (L30) und Editor-Kern (L37) werden je einmal gebaut und von den späteren
Meilensteinen genutzt.

## M0 im Detail

- [ ] altium-monkey installieren (Windows und Linux), Version festhalten
      – Windows erledigt 14.12.2026 (2026.11.26), Linux auf später verschoben (Björn 14.12.2026)
- [x] Rundlauf mit DA08_CPU und _Beispiel: jede SchDoc, PcbDoc, SchLib, PcbLib lesen und unverändert
      schreiben; in Altium öffnen, Validate, DRC und Netzliste vergleichen
      – erledigt 14.12.2026 (`tools/roundtrip.py`, `research/m0.md`; Altium-Prüfung durch Björn
      ohne Fehler, F8)
- [x] `_Beispiel/job.txt` direkt in SchDocs schreiben, mit dem Ergebnis von `PlaceFromNetlist`
      vergleichen (`verify_sheets.py`)
      – mit _Beispiel und DA08_CPU erledigt 14.12.2026 (`tools/apply_job.py`,
      `tools/compare_sheets.py`, `research/m0.md`): Netzlisten gleich, verify_sheets OK,
      Prüfung in Altium bestanden (F9)
- [x] eine `routing_kurz.txt` direkt ins PcbDoc schreiben, Ergebnis gegen `RouteOnPcb` vergleichen
      – erledigt 14.12.2026 mit `routing_kurz.txt` und `routing_vias.txt` von DA08_CPU gegen die
      Altium-Stände aus der History (`tools/apply_routing.py`, `tools/compare_pcb.py`,
      `research/m0.md`): Bahnen byte-gleich, Vias gleich bis auf ihre GUID; Prüfung in Altium
      bestanden (F10)
- [x] Gerber und Bohrdaten mit altium-monkey für DA08_CPU erzeugen, gegen die OutJob-Ausgabe vergleichen
      – erledigt 14.12.2026 mit DA08_CPU_Panel_150 (Probe, 12.12.) und
      DA08_CPU_EtherCATConnectBoard (`tools/make_fab.py`, `tools/compare_gerber.py`,
      `research/m0.md`): Einzelplatinen innerhalb 2,5 µm gleich, Bohrungen alle gleich; Lücken
      beim Nutzen: Innenlagen der eingebetteten Platine, `.Layer_ID`, Datumsformat
- [x] STEP-Modelle aus einer PcbLib auslesen und mit OpenCascade laden; eine Kante und eine
      Bohrungsachse antippen (Mini-Test für M7)
      – erledigt 14.12.2026 (`tools/step_pick.py`, `research/m0.md`): 46 Modelle aus vier
      DA08_CPU-Libraries byte-gleich ausgelesen und mit OCP 8.0.1 geladen; Kante 46/46, Bohrungsachse
      bei allen 8 Modellen mit sichtbarer Bohrung, je Klick höchstens 4,5 ms
- [x] Lücken auflisten (Objekttypen, Regeln, Polygon Pours), je Lücke Aufwand schätzen
      – erstellt 14.12.2026 (`research/m0-luecken.md`): 47 Lücken, zusammen rund 65–135 Wochen
      Teilzeit; von Björn bewertet (F11, F13–F17): Features statt Zeit (E12), Roadmap danach
      umgebaut
- [x] PySide6-Fenster mit einem gerenderten SchDoc und PcbDoc als Durchstich (E11) – erledigt
      14.12.2026: `tools/viewer.py`, Zoom, Lagen, Klick auf Bauteil und Netz (`research/m0.md`)
- [x] Entscheidung Go/No-Go; Ergebnisse nach `research/m0.md`
      – Go (Björn 14.12.2026, E14): altium-monkey bleibt Grundlage
