# Roadmap

Meilensteine M0–M8 (nicht verwechseln mit den Projektphasen P0–P7 der Altium-Projekt-Vorlage).
Aufwand in Wochen Teilzeit, geschätzt; nur zur Orientierung (E12): Ein Meilenstein ist fertig,
wenn sein Gate erfüllt ist. Summe 34–54 Wochen plus Pilotprojekt; die Lückenliste aus M0 schätzt
rund 65–135. M2/M3 und M4 können sich überlappen.

| Nr | Meilenstein | Aufwand | Arbeit | Gate: erst weiter, wenn … | Status |
| --- | --- | --- | --- | --- | --- |
| M0 | Machbarkeit | 2–3 | Rundlauf mit Altium-Dateien, Gerber-Vergleich, STEP aus PcbLib, Lückenliste | Altium öffnet alles, Netze gleich, Lückenliste bewertet | offen |
| M1 | Direkt schreiben | 4–6 | `build_job`, `cfx platine` (Update PCB), Platzierung, Routing, Libraries direkt in Altium-Dateien; MCP-Server | Claude führt aus, Selbsttest der Vorlage grün, Altium-Validate sauber | offen |
| M2 | Fertigung | 2–4 | `cfx fab`: Gerber-X2-Paket als Zip wie Altiums Export (A14: Kupfer, Bestückungsdruck, Lötstopp, Paste, Profil, Mechaniklagen, Bohrdaten als Gerber); BOM, Bestückdaten, IPC-2581, PDF, STEP nur bei Bedarf | Zip deckungsgleich mit Altiums Export bei 3 Platinen (F18) | offen |
| M3 | Guss + DRC | 5–8 | Polygon-Guss mit Inselentfernung, DRC nach den Regeln im PcbDoc | Guss und DRC wirken wie in Altium (nicht deckungsgleich, Verbesserungen erlaubt, A15), Fehlerplatinen alle erkannt | offen |
| M4 | Viewer 2D | 3–5 | Schaltplan und PCB ansehen, Lagen, Netz hervorheben, Altium-Farben und -Tasten | Björn entscheidet: Bedienung passt, weiter mit dem Editor | offen |
| M5 | Schaltplan-Editor | 5–8 | verschieben, drehen, Draht, Label, Power Port, Bauteil aus Index, Parameter, Rückgängig | echte Korrektur an DA08 ohne Altium erledigt | offen |
| M6 | PCB-Editor | 8–12 | Bauteile verschieben/drehen, Bahnen 45°, Vias, Lagenwechsel, Luftlinien, Online-DRC | Handrouting eines Bereichs DRC-sauber ohne Altium | offen |
| M7 | 3D + Ausrichten | 5–8 | 3D-Ansicht mit STEP; Ausrichten an Kante, Fläche, Bohrungsachse; Lage ins PcbDoc | Stecker am Gehäuse-STEP ausgerichtet, Lage im PcbDoc | offen |
| M8 | Pilotprojekt | Projektdauer | nächstes neues Projekt komplett in CopperFox | Pilot gefertigt und in Betrieb → Altium-Abo kündigen | offen |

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
- [ ] eine `routing_kurz.txt` direkt ins PcbDoc schreiben, Ergebnis gegen `RouteOnPcb` vergleichen
      – erledigt 14.12.2026 mit `routing_kurz.txt` und `routing_vias.txt` von DA08_CPU gegen die
      Altium-Stände aus der History (`tools/apply_routing.py`, `tools/compare_pcb.py`,
      `research/m0.md`): Bahnen byte-gleich, Vias gleich bis auf ihre GUID; Prüfung in Altium
      offen (F10)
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
- [x] Lücken auflisten (Objekttypen, Regeln, gegossene Polygone), je Lücke Aufwand schätzen
      – erstellt 14.12.2026 (`research/m0-luecken.md`): 47 Lücken, zusammen rund 65–135 Wochen
      Teilzeit gegenüber 34–54 oben; Bewertung durch Björn offen (F11), Gate „Lückenliste
      bewertet“ erst danach
- [x] PySide6-Fenster mit einem gerenderten SchDoc und PcbDoc als Durchstich (E11) – erledigt
      14.12.2026: `tools/viewer.py`, Zoom, Lagen, Klick auf Bauteil und Netz (`research/m0.md`)
- [ ] Entscheidung Go/No-Go; Ergebnisse nach `research/m0.md`
