# Status

## Stand

- **Datum:** 30.12.2026
- **Meilenstein:** M1a Vorlage ohne DelphiScripts – **abgeschlossen 17.12.2026** (Gate mit Björns
  Prüfungen F25/F26, Prüfschleife F21 pausiert, E29); M0 abgeschlossen 14.12.2026 (Go, E14).
  **Nächster Meilenstein: M2 Fertigung** (Björn 17.12.2026, F28) – in Arbeit: `cfx fab` schreibt
  Altiums Gerber-X2-Satz (E30), EtherCAT ganz gleich wie Altiums Zip; Sondertexte (Datum aus
  der Ländereinstellung, `.Layer_ID`) wie Altium (E31); Nutzen-Innenlagen nach Lage im Aufbau
  (E32); AnalogBoard-Nutzen mit logischen Designatoren, Bemaßung, Lötstopp und Planes (E33)
- **Erledigt in M1a:** Analyse der sieben DelphiScripts (`research/m1a.md`, Portierpläne in
  `research/m1a-analyse.md`); Befehlsschema (E16), Umfang (E17), Schreibregeln (E18).
  Paket `src/copperfox/` mit `cfx` (`pip install -e .`, F22), Schreibschutz `guard.py` (L11:
  Snapshot in Git oder Kopie, alles oder nichts, Altium-Prüfung), Anpassungsschicht
  `io/pcb.py` (L14, Löschen von Bahnen/Vias L1), Übergabedateien `io/handoff.py`.
  Befehle: `cfx pcb route` (ersetzt RouteOnPcb.pas; gegen Altium-History gleich) und
  `cfx sch apply-job` (ersetzt PlaceFromNetlist.pas; Harness-Fehler aus M0 behoben) und
  `cfx pcb millpath` (ersetzt FraesKontur.pas). Zwei unabhängige Prüfungen, alle bestätigten
  Befunde behoben. `cfx lib create-parts` (ersetzt CreateLibParts.pas, E19; Libraries als
  zweiter Schreib-Ordner; gegen Altiums SWD-, Parts- und Rev20-Libraries gleich bis auf
  kosmetische Reste und F23; zwei Prüfrunden, alle Befunde behoben). `cfx lib normalize`
  (ersetzt NormalizeLibParams.pas, E21; alle zehn Aufträge aus `Libraries\History` ohne
  Fehlerzeile, 106 von 213 Dateien gleich wie Altium, Rest erklärt; Prüfung
  und Gegenprüfung, alle bestätigten Befunde behoben). Sicherungen jetzt in
  `.cfx/History/` (E20). `cfx pcb place` (ersetzt PlaceOnPcb.pas, E22; verschiebt, dreht und
  spiegelt Bauteile mit allen Kindern; zehn saubere Altium-Läufe aus der History gleich bis
  auf erklärte Reste; Prüfung, Gegenprüfung und Abschlussprüfung mit Mutationstests, alle
  bestätigten Befunde behoben). `cfx pcb pour-gnd` und `cfx pcb repour` (ersetzen
  GndFlaechen.pas, E24; eigener Pour-Kern mit Clearance-Regeln, Thermals, Hälsen, Inseln und
  Dead Copper; gegen Altiums Pour auf DA08_CPU, Probe, EtherCAT und BridgeExcitation höchstens
  0,27 % Flächenabweichung je Polygon, Stückzahlen bis auf einen Fall gleich; Verbindungsbericht
  im Protokoll; zwei Prüfrunden mit Mutationstests, alle bestätigten Befunde behoben, Reste in
  `research/m1a.md`). **Alle sieben DelphiScripts portiert.** MCP-Server `cfx mcp` (E25):
  ein Werkzeug je Befehl, aus dem Parser erzeugt, je Aufruf ein `cfx`-Prozess mit Schreibschutz
  und Exit-Codes wie im CLI, Ergebnis mit stdout, stderr und Logs; echter Repour auf DA08_CPU
  über den Server geprüft. `cfx doctor` (E27): prüft Umgebung und Projektordner, schreibt
  nichts. L7 nach M2/M3 verschoben (E26). **Vorlage auf `cfx` umgestellt (L9, 17.12.):**
  `tools/cfx.py`, `schritt.py --laden`, alle Werkzeuge nennen den `cfx`-Befehl, Pin-Typen von
  `build_modul.py` über `cfx lib normalize` (Lücke `PINTYP`, `ideas.md`); Selbsttest der Vorlage
  grün, mit `cfx sch apply-job` je Projekt; Probelauf an einer DA08_CPU-Kopie vom Schaltplan bis
  zur Fräskontur nur mit `cfx` ohne Fehler; in Altium ohne Meldung geöffnet, Validate sauber (F26).
  Sechs DelphiScripts entfernt (F27); nur `GndFlaechen.pas` bleibt als Rückfall für Split Planes. **F25 bestanden (17.12.):** `cfx`-Guss in
  Altium geprüft, A und C ohne Befund, B kleine Abweichung an Engstellen als bekannter Rest.
  **Werkzeug für die Prüfschleife F21 gebaut (17.12., E28):** `tools/altium_check.py` mit `ping`,
  `run` (Kopien, erzeugtes DelphiScript, Repour, Speichern, OutJob, Bericht) und `diff` (DRC-Berichte);
  18 Tests ohne Altium, noch nicht in Altium gelaufen. Letzter voller Lauf 388 Tests grün, dazu seither
  12 für `doctor` einzeln grün (mit
  `CFX_TESTDATA`; ohne werden die History-Tests übersprungen; zwei Log-Vergleiche mit
  PlaceOnPcb.pas springen aus, seit Altium-Läufe am 06.12. die Logs ersetzt haben). Einrichtung für andere
  Rechner/Instanzen: `docs/development.md`.
- **Nächster Schritt:** M2 Schritt 6 (`research/m2.md`): Ausgabe-Einstellungen auch aus
  OutJob-Dateien lesen (Rest von L22), danach Schritt 7 (Gate-Tests, AnalogBoard bisher von Hand).
  Stand 30.12.: Schritte 1–5 erledigt (E30–E33). EtherCAT 10/10, DA08_CPU-Nutzen 16/17,
  AnalogBoard-Nutzen 14/17; der Rest ist nur Altiums Bogennäherung (L48) und bei den Planes der
  Pullback-Strich außerhalb der Platine.
  F29 (Zip-Name, Ausgabeordner) offen, vorläufig `Project Outputs for <Projekt>` und `--zip NAME`.
  Linux-Prüfung auf später verschoben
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
| F21 | Erster Lauf der Prüfschleife in Altium (L12, E23; prüft auch E26 und die Hals- und Stegregel, E24). **Werkzeug gebaut 17.12.:** `tools/altium_check.py` (E28; 18 Tests ohne Altium). Ablauf mit Björn am Rechner: (1) `ping` **erledigt 17.12. 11:06:** Aufruf geht, das laufende Altium übernimmt das Skript, `done.txt` nach 3 s, kein zweiter Altium-Prozess bleibt (`research/m1a.md`). (2) Björn legt einmal ein OutJob mit Design Rules Check und Electrical Rules Check an (Ausgabe TXT). (3) `run` auf den F25-Dateien mit `--repour --save --outjob`: welche Schritte gehen, DRC-Berichte, geänderte Ströme. Wann? | Björn | pausiert 17.12.2026: Björn „wozu? CopperFox soll nicht mit Altium kooperieren, sondern eigenständig sein“, dann „Pausieren, Gate schließen“ (E29). Werkzeug und `ping` bleiben; OutJob und `run` erst, wenn ein Meilenstein den Vergleich mit Altium braucht |
| F22 | `pip install -e .` braucht setuptools aus PyPI (Download). Erlauben, damit `cfx.exe` in der venv liegt? Bis dahin `python -m copperfox` über eine `.pth`-Datei (`docs/development.md`) | Björn | erledigt 16.12.2026: ja; `pip install -e .` in der venv, `cfx.exe` läuft, `.pth`-Datei entfernt |
| F23 | Modul-Footprints in `Parts.PcbLib`: Bei DA08_CPU_Rev20 steht der Pasten-Modus aller 140 Pads seit dem 13.12. auf 0 (beim Anlegen 1), DA08_AnalogBoard/BridgeExcitation_Rev40 kamen mit Lötstopp und Paste 0. Hast du das von Hand so gesetzt (z. B. keine Paste für Modul-Pads), und soll `cfx lib create-parts` das für Modul-Aufträge selbst tun? Bis dahin schreibt `cfx` Altiums Regel-Modus wie bei neuen Libraries | Björn | erledigt 16.12.2026: nicht bewusst gesetzt. Modus 0 heißt in der Datei nicht „keine Maske/keine Paste“: Altium liest 0 wie Regel (1), Lötstopp und Paste folgen den Design Rules (altium-monkey, an Altium 26.10 gegengeprüft). Kein Unterschied in der Fertigung; `cfx` schreibt weiter 1 wie Altium bei neuen Libraries |
| F24 | Prüfung in Altium: `C:\Users\bjoern.gaebel\CopperFox-work\m1a-place\altium-check\DA08_CPU.PcbDoc` (Kopie, mit `cfx pcb place` und `check_place.txt` daneben: C203 und U300 gedreht, D300 auf 45°, C204, C207 und Y200 auf die Unterseite gespiegelt; Vergleich `DA08_CPU_vorher.PcbDoc`). Geht die Datei ohne Meldung auf, und sitzen Pads, Texte, Lagen und 3D-Modelle so, wie Altium sie beim Drehen/Spiegeln setzen würde? Neue Clearance-Verstöße durch die Lage auf der Unterseite sind zu erwarten | Björn | erledigt 16.12.2026: alles korrekt |
| F25 | Prüfung in Altium (Dateien neu erzeugt 17.12.2026 auf dem Rechner `bjoer`: `C:\Users\bjoer\CopperFox-work\m1a-pour\altium-check\`, README.txt daneben). **Geprüft von Björn 17.12.:** A (`pour-gnd`) ohne Befund, DRC ohne Clearance-, Short- und Polygon-Verstöße, Un-Routed 7 wie Altium; C (Probe) ohne Befund; B (`repour`): Altiums Repour All ändert die Top-Lage ein wenig, vor allem an schmalen Stellen (bekannte Hals- und Stegregel, E24, Klärung in F21). C218.1 ohne GND-Via ist kein Gussfehler: Zwischenstand vor Schritt 5 der Vorlage (`gnd_flaechen.py` setzt die GND-Vias der Kondensatoren); im heutigen DA08_CPU.PcbDoc angeschlossen (`research/m1a.md`). | Björn | erledigt 17.12.2026: Björn „Ja, bestanden“; die Abweichung bei B gilt als bekannter Rest (Hals- und Stegregel, Klärung in F21) |
| F26 | Prüfung in Altium (L9, M1a-Gate): `C:\Users\bjoer\CopperFox-work\m1a-vorlage\` – Ablauf der Vorlage an einer Kopie von DA08_CPU nur mit `cfx` (Schaltplan aus `job.txt`, Platzierung, Routing-Kette, GND-Guss, Repour, Fräskontur; Libraries mit `--out`). Öffnen Projekt, Blätter, PcbDoc und Libraries ohne Meldung? Validate nur mit den erwarteten Warnungen? Polygone gegossen, Fräskontur auf Mechanical 6, DRC ohne Verstöße, die nicht aus dem Routing selbst kommen? Rechnet Altium die Luftlinien beim Öffnen neu? Einzelheiten in `README.txt` dort | Björn | erledigt 17.12.2026: „ging alles ohne Meldung auf, Validate sauber“. DRC: 183 Verstöße, keiner aus der Datei (Modified Polygon, Width, Hole Size, Polygon-Clearance, Umriss je 0): 93 Room (Vorgabe-Rooms aus v40), 72 Solder Mask Sliver, 8 Bestückungsdruck, 4 Un-Routed + 1 Antenne (die offenen GND-Pads aus dem Pour-Log), 4 an J208/Montageloch (J208 in v40 gesperrt, nicht bewegt), 1 Hole To Hole zweier Vias – Platzierung und Routing der Vorlage, nicht cfx. Rest → F27 |
| F27 | Vorlage: Die `cfx`-Ergebnisse sind in Altium abgenommen (F26). Sollen die DelphiScripts (`tools/*.pas`, `Schaltplan-Generator.PrjScr`) aus der Vorlage entfernt werden oder als Rückfall bleiben? Offen aus F26 auch: ändert Altiums Repour All am Probelauf-PcbDoc sichtbar etwas (wie F25)? | Björn | erledigt 17.12.2026: Björn „keine Ahnung … brauchen wir die noch?“, dann zum Vorschlag „ja, mach so“: sechs Skripte entfernt (Vorlage, zurückholbar aus Git-Stand 124beaf), `GndFlaechen.pas` bleibt als Rückfall für Split Planes (pour-gnd legt dort keine Polygone an) und bis F25. Repour-All-Vergleich gehört zu F25 |
| F28 | M1a ist abgeschlossen (E29). Welcher Meilenstein kommt als Nächstes: M1b (Update PCB aus dem Schaltplan, Update from Libraries, PlaceFromNetlist vollständig), M2 (Gerber-X2-Zip wie Altium) oder M3 (DRC, Pour-Feinschliff)? Laut Roadmap können M2 und M3 parallel zu M1b laufen; M4 (Viewer und Editor-Kern) braucht nur M0 | Björn | erledigt 17.12.2026: „M2 Fertigung“ |
| F29 | M2: Das Gerber-X2-Zip macht Altium nicht selbst (bei EtherCAT 44 s nach den Gerber-Dateien, nicht im Status-Bericht, nur die `.gbr`-Dateien). Die Revision im Namen (`DA08_CPU_EtherCATConnectBoard_Rev10.zip`, `DA08_CPU_Panel_150_Panel_Rev11.zip`, `DA08_AnalogBoard_Panel_Rev40.zip`) steht in keinem Projektparameter. Wie entsteht das Zip bei dir, woher kommt die Revision, und wohin soll `cfx fab` schreiben (Vorschlag: wie Altium nach `Project Outputs for <Projekt>`, Zip-Name mit `--zip NAME` angeben)? | Björn | offen |
| F30 | M2: Was zeichnet Altium für `.Layer_ID` auf anderen Lagen als Top Layer? cfx nimmt die alte Lagennummer (Top 1, Mid 2…, Bottom 32); belegt ist nur Top = 1 (E31). Prüfung: in einer Kopie `.Layer_ID` auf Bottom Layer und einer Innenlage setzen, Gerber X2 ausgeben, Bild schicken. Nur nötig, wenn eine Platine es außerhalb von Top benutzt | Björn | offen, niedrig |
