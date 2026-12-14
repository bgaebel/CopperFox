# Anforderungen

Festgelegt von Björn. Jede Zeile nennt das Datum; Änderungen als neue Zeile mit Verweis.

| Nr | Datum | Anforderung | Folge |
| --- | --- | --- | --- |
| A1 | 14.12.2026 | Kernaufgaben: Schaltplan, Platine, Fertigungsdaten; alles andere aus Altium entfällt | Funktionsumfang klein halten |
| A2 | 14.12.2026 | Kein Login; läuft auf Windows und Linux | Python-Kern, plattformunabhängige Oberfläche |
| A3 | 14.12.2026 | Vollständige Kompatibilität: Altium-Format bleibt Master; alte und neue Projekte als SchDoc/PcbDoc öffnen, ändern, speichern | eigene Lese-/Schreibschicht auf Altium-Dateien, kein KiCad als Editor (E1) |
| A4 | 14.12.2026 | Claude führt Änderungen selbst aus, ohne „Run Script“ durch Björn | direktes Schreiben, Prüfungen ohne GUI |
| A5 | 14.12.2026 | Schaltplan von Hand korrigieren, Bauteile aus den bekannten Libraries setzen | Schaltplan-Editor mit Bauteilauswahl aus dem Index |
| A6 | 14.12.2026 | Hand-Routing: Bahnen ziehen, Vias setzen, Design-Regeln dabei einhalten | Online-DRC beim Zeichnen; kein Push-and-Shove |
| A7 | 14.12.2026 | Optik und Bedienung möglichst nah an Altium; Urteil über KiCad offen, da unbekannt | eigener Editor im Altium-Stil; Ausbau nach dem Viewer (M4) entscheiden |
| A8 | 14.12.2026 | Gutes Dokumentationswerkzeug für die Hardware | Doku-Seite je Projekt (`cfx docs`) |
| A9 | 14.12.2026 | Altium-Projekt-Vorlage, ihre Skripte und Lernschleife bleiben nutzbar | Vorlage nutzt CopperFox als Paket statt DelphiScripts |
| A10 | 14.12.2026 | Bauteile im Schaltplan und auf der Platine von Hand verschieben und drehen | Teil von M5 und M6 |
| A11 | 14.12.2026 | 3D-Ansicht der Platine mit STEP-Modellen | OpenCascade + VTK (M7) |
| A12 | 14.12.2026 | In 3D ausrichten wie in SolidWorks: Kante oder Fläche an Bauteil A wählen, Bauteil B bündig, fluchtend, mit Abstand oder konzentrisch (Mittelpunkt/Achse einer Bohrung) daran setzen | Ausrichte-Werkzeug auf exakter STEP-Geometrie, Bewegung in der Platinenebene (M7) |
| A13 | 14.12.2026 | Open Source, Name CopperFox | AGPL-3.0, Befehl `cfx`, Code und Doku auf Englisch (E3, E4) |
| A14 | 14.12.2026 | Fertigungsdaten wie heute aus Altium: Gerber X2 als fertiges Zip; alles, was in Altiums Zip steht (Kupfer je Lage, Bestückungsdruck, Lötstopp, Paste oben/unten, Profil, PCB-Outline, Panel-Outline, V-Cut, Route Tool Path, Bohrdaten PTH/NPTH als Gerber) | M2-Gate auf dieses Zip ausrichten (L15, L18, L23); BOM, Bestückdaten, IPC-2581, ODB++ nur bei Bedarf (F12) |
| A15 | 14.12.2026 | Polygon Pour und DRC müssen nicht deckungsgleich mit Altium sein, sich aber so anfühlen; Verbesserungen sind erwünscht | M3-Gate: gleiche Wirkung statt gleicher Bytes; Details klären, wenn die Grundstruktur steht (F13) |
| A16 | 14.12.2026 | Starrflex und Flex sind möglich; Varianten, DbLib/Vault-Bauteile und Plane-Lagen vorerst nicht | L26, L16 und DbLib/Vault zurückstellen; Starrflex-Datenmodell im Blick behalten (F16) |
| A17 | 14.12.2026 | Plane-Lagen (negativ, mit Split Planes) gehören doch dazu, schon in die Fertigungsdaten (ändert A16 für Plane-Lagen; Björn auf F20) | L16 in M2; DA08_AnalogBoard-Nutzen als dritte Gate-Platine |
