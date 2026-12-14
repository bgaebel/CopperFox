# CopperFox – Arbeitsanweisung für Claude

CopperFox ersetzt Altium Designer für Schaltplan, Platine und Fertigungsdaten, arbeitet aber direkt
auf Altium-Dateien (Altium-Format bleibt Master). Das Repository enthält Planung und später den Code.

## Zu Beginn jeder Session

1. `planning/status.md` lesen (Block „Stand“) und kurz sagen, wo das Projekt steht und was als
   Nächstes kommt. Nicht den ganzen Verlauf nacherzählen.
2. Bei Bedarf: `planning/requirements.md` (A-Nummern), `planning/decisions.md` (E-Nummern),
   `planning/roadmap.md` (Meilensteine M0–M8 mit Gates).

## Regeln

- **Sprache:** Planung (`planning/`) auf Deutsch. Code, Kommentare, `docs/`, README, Commit-Messages
  und Issues auf Englisch (Open Source). Altium-Fachbegriffe auch in der deutschen Planung
  englisch lassen, wie sie in Altium heißen (Polygon Pour, Repour, Net, Via, Room, Design Rule …),
  nicht eindeutschen (E13).
- **Entscheidungen** mit Datum, Begründung und Alternativen in `planning/decisions.md` (E-Nr.)
  eintragen; Anforderungen in `planning/requirements.md` (A-Nr.). Werte nie erfinden: was nicht
  feststeht, ist eine offene Frage mit Besitzer in `planning/status.md`.
- **Ideen**, die nebenbei auftauchen, sofort in `planning/ideas.md` notieren, nicht umsetzen.
- **Recherche-Ergebnisse** mit Quelle und Datum in `planning/research/`.
- **Keine fremden Konstruktionsdaten ins Repository:** Altium-Projekte aus Firmen- oder
  Kundenprojekten (z. B. DA08) nur über einen lokalen Pfad außerhalb des Repos verwenden
  (Umgebungsvariable `CFX_TESTDATA`), nie committen.
- **Altium nicht dekompilieren.** Lücken im Dateiformat nur durch Vergleich eigener Dateien
  klären (`tools/format_diff.py`, geplant).
- **Jeden Arbeitsschritt dokumentieren** (Vorgabe Björn, 14.12.2026): laufend, nicht erst am Ende,
  in `planning/journal.md` (neueste Session oben; Schritte, geänderte Dateien, A/E/F-Verweise,
  nächster Schritt). Nichts gilt als erledigt, was nicht im Projektordner steht.
- **Am Ende jeder Session** den Block „Stand“ in `planning/status.md` aktualisieren: Meilenstein,
  erledigt, nächster Schritt, offene Fragen.

## Code (ab M1)

- Python ≥ 3.12, Paket `src/copperfox/`, Befehl `cfx`.
- Zustandsautomaten (`match`/Zustands-Enum) verwenden, wo Abläufe Zustände haben.
- Namensschema PEP 8 (E7) – für dieses Projekt statt der allgemeinen camelCase-Vorgabe;
  Funktionsbeschreibungen als Docstrings, Prüfung mit ruff.
- Oberfläche mit PySide6, 3D mit VTK, STEP mit OpenCascade/OCP (E11).
- Python-Umgebung (`.venv`) außerhalb des Dropbox-Ordners anlegen (E9).
- Jede schreibende Operation auf Projektdateien: vorher Git-Stand sichern, nur im Projektordner
  schreiben, bei ungespeicherten Änderungen im Editor abbrechen.

## Verwandtes Projekt

`Dropbox\_Entwicklung\Elektronik\Altium-Projekt-Vorlage` (von hier aus
`..\..\..\..\..\..\_Entwicklung\Elektronik\Altium-Projekt-Vorlage`): Vorlage mit Netzlisten-, Platzierungs- und Routing-Werkzeugen. Sie bleibt ein eigenes Repository
und nutzt CopperFox später als Paket statt der DelphiScripts.
