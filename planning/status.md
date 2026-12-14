# Status

## Stand

- **Datum:** 14.12.2026
- **Meilenstein:** M0 Machbarkeit – begonnen 14.12.2026
- **Erledigt:** Projektplan, Anforderungen A1–A13, Entscheidungen E1–E11, Name CopperFox,
  Ordnerstruktur, GitHub-Repository https://github.com/bgaebel/CopperFox (privat),
  `.gitattributes`; M0: altium-monkey 2026.11.26 unter Windows installiert, Rundlauf
  `tools/roundtrip.py` mit _Beispiel und DA08_CPU (30 Dateien) byte-gleich, in Altium ohne Fehler
  (Punkt 2 erledigt); Punkt 3: `tools/apply_job.py` schreibt die `job.txt` von _Beispiel und
  DA08_CPU ohne Altium, Netzlisten gleich, `verify_sheets.py` OK; Abweichungen nur optisch
  (Autoposition der Texte, automatische Junctions, Blattnummer; `research/m0.md`)
- **Nächster Schritt:** Björn prüft die mit `apply_job` geschriebenen Blätter in Altium (F9, Pfade
  in `research/m0.md`); parallel M0 Punkt 4: `routing_kurz.txt` direkt ins PcbDoc schreiben
- **Blockiert durch:** nichts (F9 blockiert nur den Haken an Punkt 3)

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
| F9 | Öffnet Altium die mit `apply_job` geschriebenen Blätter (DA08_CPU, _Beispiel) ohne Meldung? Validate wie beim Original? Wie wirken Designator/Comment-Lage und T-Abzweige ohne automatische Junction? | Björn | offen |
| F8 | Öffnet Altium die Rundlauf-Kopien ohne Meldung (auch den neu kodierten Platinenumriss)? Validate, DRC und Netzliste gleich wie im Original? | Björn | erledigt 14.12.2026: „Test in Windows durchgeführt! Alles ohne Fehler.“ |
