# Status

## Stand

- **Datum:** 14.12.2026
- **Meilenstein:** M0 Machbarkeit – begonnen 14.12.2026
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
  Kante (46/46) und Bohrungsachse (8 von 8 Modellen mit sichtbarer Bohrung) an (Punkt 6 erledigt)
- **Nächster Schritt:** Björn prüft die geschriebenen PcbDocs in Altium (F10, Pfade in
  `research/m0.md`); parallel M0 Punkt 7: Lückenliste mit Aufwand je Lücke
- **Blockiert durch:** nichts (F10 blockiert nur den Haken an Punkt 4)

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
| F10 | Öffnet Altium die mit `apply_routing` geschriebenen PcbDocs (`m0-route\kurz+vias`, `m0-route\del`) ohne Meldung? Bahnen und Vias wie in History v44 bzw. v43? Berechnet Altium Luftlinien und Netzlängen beim Öffnen neu? DRC wie bei v44? | Björn | offen |
| F9 | Öffnet Altium die mit `apply_job` geschriebenen Blätter (DA08_CPU, _Beispiel) ohne Meldung? Validate wie beim Original? Wie wirken Designator/Comment-Lage und T-Abzweige ohne automatische Junction? | Björn | erledigt 14.12.2026: „Prüfung in Altium bestanden“ |
| F8 | Öffnet Altium die Rundlauf-Kopien ohne Meldung (auch den neu kodierten Platinenumriss)? Validate, DRC und Netzliste gleich wie im Original? | Björn | erledigt 14.12.2026: „Test in Windows durchgeführt! Alles ohne Fehler.“ |
