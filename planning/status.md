# Status

## Stand

- **Datum:** 14.12.2026
- **Meilenstein:** M0 Machbarkeit – begonnen 14.12.2026
- **Erledigt:** Projektplan, Anforderungen A1–A13, Entscheidungen E1–E11, Name CopperFox,
  Ordnerstruktur, GitHub-Repository https://github.com/bgaebel/CopperFox (privat),
  `.gitattributes`; M0: altium-monkey 2026.11.26 unter Windows installiert, Rundlauf
  `tools/roundtrip.py` mit _Beispiel und DA08_CPU (30 Dateien) byte-gleich, Netzlisten gleich;
  beim Neukodieren nur der Platinenumriss abweichend (`research/m0.md`)
- **Nächster Schritt:** Björn prüft die Rundlauf-Kopien in Altium (Validate, DRC, Netzliste;
  Pfade in `research/m0.md`); danach M0 Punkt 3: `job.txt` direkt in SchDocs schreiben
- **Blockiert durch:** nichts (Altium-Prüfung blockiert nur den Haken an Punkt 2)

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
| F8 | Öffnet Altium die Rundlauf-Kopien ohne Meldung (auch den neu kodierten Platinenumriss)? Validate, DRC und Netzliste gleich wie im Original? | Björn | offen |
