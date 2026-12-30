# Journal

Laufendes Arbeitsprotokoll: was in jeder Session getan wurde, neueste Session oben.
Je Eintrag: Datum, Ort (Claude-Chat oder Claude Code), Schritte, geänderte Dateien, Verweise auf
A/E/F-Nummern, nächster Schritt. Kurz halten; Begründungen gehören nach `decisions.md`.


## 30.12.2026 – Claude Code, M2 Schritt 5: AnalogBoard (L16, L17, L19, L20, L48)

1. Björn: „Pushen, weiter“. `403ef76` und `1c57a8a` gepusht.
2. Abweichungen beim AnalogBoard-Nutzen je Lage gemessen, Ursachen geklärt (`research/m2.md`).
3. Neu `src/copperfox/fab/altium_drawing.py` (E33), Option `cfx fab --decimal-separator`,
   `.Layer_ID` jetzt auch in eingebetteten Platinen; 8 Tests in `tests/test_fab.py`.
4. Druck oben, Lötstopp oben und Paste oben gelöst, Planes im Nutzen bis auf Bogennäherung und
   den Strich außerhalb der Platine. L48 geklärt: Altium nähert Bögen mit Sehnen an, cfx
   schreibt echte Bögen; kein Handlungsbedarf.
5. Die Änderungen der Codex-Session vom 22.12. (A18, LLM-Ablauf) sind weiter nicht committet.

Nächster Schritt: M2 Schritt 6 (OutJob-Dateien lesen, Rest L22), Schritt 7 (Gate-Tests), F29.

## 17.12.2026 (Nacht) – Claude Code, M2 Schritt 4: Nutzen-Innenlagen (L15)

1. Björn: „Pushen, L15 starten“. `388104c` gepusht.
2. Ursache in altium-monkey: Zuordnung Kindplatine → Nutzen über Lagen-Schlüssel
   (`embedded_boards._Child`); Nutzen MID5/MID6, Platine MID1/MID2. AnalogBoard: gleiche
   Schlüssel (PLANE1/2), dort ist es L16.
3. `src/copperfox/fab/panel_layers.py` (neu): `stack_order`, ersetzt während des Zeichnens das
   Laden der Kindplatine durch eine mit Übersetzung nach Lage im Aufbau; `commands/fab.py`
   nutzt es, Hinweise und Fehler ins Log.
4. Vergleich: DA08_CPU-Nutzen 16/17 (Kupfer L2/L3 gleich), AnalogBoard unverändert 12/17.
5. Tests: `PanelLayersTest` (4), dabei eine Lücke gefunden und behoben (verschobene Kindlage war
   noch unter dem alten Schlüssel erreichbar). `test_fab` + `test_mcp` grün (45), Gate-Test grün,
   ruff sauber.
6. E32, `research/m2.md`, `status.md`, `docs/development.md`.
7. Volle Suite (455): 5 Fehler in `tests/test_altium_check.py`, Ursache alt: `tasklist` schreibt
   in der Konsolen-Codepage („ausgeführt“), mit `text=True` ging die Ausgabe verloren, sobald
   Altium nicht lief. Behoben in `tools/altium_check.py` und im Schreibschutz `guard.py`
   (dort wäre `cfx` bei einem Prozessnamen mit Umlaut abgestürzt); neuer Test in
   `tests/test_guard.py`. `test_guard`, `test_altium_check`, `test_doctor` grün.
8. Nächster Schritt: M2 Schritt 5, AnalogBoard (L16, L17, L19, L20) und L48.

## 17.12.2026 (spät) – Claude Code, M2 Schritt 3: Sondertexte (L18)

1. Björn: „dann weiter nach Plan“. Sondertexte der Gate-Platinen gelistet: `.Layer_ID`
   (Kupfer oben), `.print_date` (Druck oben), `.Pcb_File_Name_No_Path` (schon richtig).
2. altium-monkey gelesen: Datum fest in US-Form, Parameter gehen vor Projektparametern,
   `.Layer_ID` unbekannt. Websuche zu `.Layer_ID`: keine Altium-Doku.
3. `src/copperfox/fab/strings.py` (neu): Windows-Formate (`GetLocaleInfoEx`), Formatierer für
   Windows-Muster, `.Layer_ID` im Speicher ersetzen. `commands/fab.py`: `--moment`,
   `--date-format`, `--time-format`, Hinweis im Log; `gerber_x2.build(creation_date=…)`.
4. Vergleich mit Altiums Zeitpunkten: Kupfer oben auf beiden Nutzen gleich, Datumsstellen gleich.
   DA08_CPU-Nutzen 14/17; Rest im Druck oben = Logo N1, Altium zeichnet Regionen einige µm
   größer (neue Lücke L48). AnalogBoard 12/17 (Druck oben Rest L17).
5. Tests: `StringsTest` (5) und Befehlstests (Moment, Format, Ablehnungen) in
   `tests/test_fab.py`; Gate-Erwartung angepasst; `test_fab` + `test_mcp` grün (41),
   Gate-Test mit `CFX_TESTDATA` grün; ruff sauber.
6. E31 (`decisions.md`), L48 (`research/m0-luecken.md`), `research/m2.md`, `status.md` (F30),
   `docs/development.md`.
7. Nächster Schritt: M2 Schritt 4, Nutzen-Innenlagen (L15).

## 17.12.2026 (Abend) – Claude Code, M2: `cfx fab` schreibt Altiums Gerber-X2-Satz

1. Björn: „Ja, loslegen“ (Schritt 1–2 aus `research/m2.md`).
2. Vergleich Altium – altium-monkey: Altium schreibt Bohrdaten als Gerber (ein Flash je Loch,
   Langlöcher als Obround, Blendenfunktionen ComponentDrill / ViaDrill,NotFilled / OtherDrill
   „Pad Free-…“), `%TF.Part`, `Layer_Physical_Order`, `%TF.MD5` (ohne CR/LF nachgerechnet). Die
   Gerber-X2-Einstellungen stehen im PrjPcb (`Record=GerberX2View`, `PlotX2.Set` mit V7-IDs).
3. Paket `src/copperfox/fab/` (`settings.py`, `drill.py`, `gerber_x2.py`) und Befehl
   `cfx fab` (`commands/fab.py`), Entscheidung E30. Fehler → Exit 2 ohne Ausgabe (L21),
   vorhandene Dateien nur mit `--force`, Zip mit `--zip NAME`.
4. Ergebnis gegen Altiums Zips: EtherCAT 10/10 gleich mit Altiums Dateinamen; DA08_CPU-Nutzen
   13/17 und AnalogBoard 11/17 (nur die bekannten Geometrie-Lücken); Namen und Attribute bei
   allen drei gleich.
5. `tools/compare_gerber.py` korrigiert: Region-Konturen nach Nonzero-Regel (vorher warf
   `make_valid` bei 4.5-Rundung 98 mm² Kupfer weg), Obround-Flashes in Bohr-Gerber als
   Langlöcher (vorher ungeprüft). Tests in `tests/test_compare_gerber.py`.
6. `tests/test_fab.py` (21 Tests, davon ein Gate-Test mit `CFX_TESTDATA`: EtherCAT und
   DA08_CPU-Nutzen gegen Altiums Zip); `tests/test_mcp.py` kennt das neue Werkzeug `fab`.
   Volle Suite ohne DA08: 445 Tests, alle grün (47 übersprungen); Gate-Test mit DA08 grün.
7. Doku: README, `docs/development.md`, `tools/README.md`, `research/m2.md`, Status.

**Nächster Schritt:** Schritt 3, Sondertexte (L18); F29 bleibt offen.

## 17.12.2026 (Nachmittag) – Claude Code, M2 begonnen: Bestandsaufnahme und Arbeitsplan

1. Björn: „M2 Fertigung“ (F28). Status und Roadmap: M2 in Arbeit.
2. Bestandsaufnahme der drei Gate-Platinen mit `tools/make_fab.py` und `tools/compare_gerber.py`
   gegen den Inhalt von Altiums Zips (`%USERPROFILE%\CopperFox-work\m2-baseline\`; AnalogBoard
   aus History `~(90)` in eine Kopie gelegt): EtherCAT 10/10, DA08_CPU-Nutzen 13/17,
   AnalogBoard 11/17 gleich, wie in M0.
3. `compare_gerber.py` liest Aperture Blocks (`%AB`), sonst brach der AnalogBoard-Vergleich ab;
   `tests/test_compare_gerber.py` (3 Tests).
4. Befunde: Altiums Gerber-X2-Ausgabe kommt ohne OutJob; das Zip entsteht von Hand nach der
   Ausgabe, die Revision im Namen steht in keinem Parameter (F29). Bohrplan nicht im Zip.
5. Arbeitsplan `research/m2.md` (sieben Schritte, EtherCAT zuerst).

**Nächster Schritt:** `cfx fab` mit Altiums Dateisatz und Bohrdaten als Gerber (Schritte 1–2);
F29 klärt Zip-Name und Ausgabeordner.

## 17.12.2026 (Mittag) – Claude Code, M1a: Werkzeug für die Prüfschleife F21, M1a abgeschlossen

1. Drei Commits gepusht (F25-Dateien, F25-Ergebnis, F25 bestanden).
2. Recherche Altium-Automatisierung (Quellen in `research/m1a.md`): Aufruf
   `X2.EXE -RScriptingSystem:RunScript(...)` nur aus Community-Quellen belegt, laufende Instanz
   übernimmt; OutJob über `WorkspaceManager:GenerateReport`; kein Beleg für DRC ohne Dialog.
   Erprobte Aufrufe aus den DelphiScripts der Vorlage (Git-Stand 124beaf) zusammengetragen.
3. `tools/altium_check.py` gebaut (E28): `ping`, `run` (Kopien nach `orig/` und `work/`,
   erzeugtes DelphiScript mit einer Ergebnisdatei je Schritt, `--repour`, `--save` mit Liste
   der geänderten OLE-Ströme für E26, `--outjob` mit erzeugtem PrjPcb), `diff` für zwei
   DRC-Textberichte; Ablauf als Zustandsautomat. `tests/test_altium_check.py`: 18 Tests grün,
   ein Thread spielt Altium. Trockenlauf auf `Probe_repour.PcbDoc`, Björns DRC-Bericht vom
   17.12. geparst (188 Verstöße, alle Zeilen den Regeln zugeordnet).
4. Doku: `tools/README.md`, `docs/development.md`; Planung: E28, F21 in `status.md`,
   `research/m1a.md`.

5. Björn: „Ja, ping jetzt“. `ping` an sein laufendes Altium: Exit 0, `done.txt` nach 3 s, die
   laufende Instanz übernahm das Skript, kein zweiter Prozess blieb
   (`%USERPROFILE%\CopperFox-work\altium-check\20261217-110613\`).

6. Björn: „wozu? CopperFox soll nicht mit Altium kooperieren, sondern eigenständig sein.“
   Erklärt: CopperFox braucht Altium für keine Funktion (E23), das Werkzeug wäre nur ein
   Vergleich für die Entwicklung, und das M1a-Gate ist mit F25/F26 schon von Hand geprüft.
   Björn: „Pausieren, Gate schließen“.
7. **M1a abgeschlossen (E29).** F21 pausiert, F28 (nächster Meilenstein) neu; Roadmap, Status,
   E29, `research/m1a.md`, `docs/development.md` nachgeführt. Hals- und Landeregel aus E24
   wandern nach M3.

**Nächster Schritt:** Björn wählt den nächsten Meilenstein (F28: M1b, M2 oder M3).

## 17.12.2026 (Vormittag) – Claude Code, M1a: F25 geprüft, C218.1 geklärt

1. Björn hat F25 in Altium geprüft: A (`pour-gnd`) „alles super, keine Fehler“, C (Probe)
   ohne Befund, B (`repour`): Repour All ändert die Top-Lage ein wenig, vor allem an schmalen
   Stellen. Frage: C218.1 hängt in allen Dateien nicht am GND-Via – Routing-Fehler?
2. Björns DRC zu A ausgewertet: Clearance, Short-Circuit, Modified Polygon je 0, Un-Routed 7
   (dieselben wie bei `cfx` und Altiums 81).
3. C218.1 untersucht (Geometrie aus 80, `cfx`-Ergebnis, Altiums 81 und 86, heutiges
   DA08_CPU.PcbDoc, nur gelesen): Das Via daneben ist `#RST`; C218.1 und C217.1 sitzen auf
   einer eingeschlossenen Top-Insel ohne GND-Via, C216.1 und C219.1 ebenso. Die GND-Vias der
   Kondensatoren setzt Schritt 5 der Vorlage (`gnd_flaechen.py`) später; im heutigen Board ist
   C218.1 über Bahn und eigenes Via angeschlossen, GND ohne offene Verbindung. Kein Gussfehler.
4. Ergebnis in `research/m1a.md` (F25) und `status.md` (F25 → Rückfrage, ob B als bekannter
   Rest gilt).

5. Björn: „Ja, bestanden“. F25 in `status.md` erledigt, Nachtrag in E24, Roadmap-Status M1a
   nachgeführt (L9 und F25 erledigt, offen L12/F21).

**Nächster Schritt:** Prüfschleife F21 bauen (Werkzeug unter `tools/`, E23), ersten Lauf mit
Björn ansetzen; danach M1a-Gate.

## 17.12.2026 – Claude Code, M1a: F25-Prüfdateien neu, erster MCP-Aufruf aus Claude

1. Björn fragte, was bei F25 und F21 genau zu prüfen ist.
2. F25-Dateien auf diesem Rechner neu erzeugt (die alten liegen auf dem Rechner
   `bjoern.gaebel`): History-Stände in `%USERPROFILE%\CopperFox-work\m1a-pour\src\`, Güsse
   über die `copperfox`-MCP-Werkzeuge (`pcb_pour_gnd`, `pcb_repour`, je mit `out`) nach
   `altium-check\`, Referenzen und Ausgangsstände daneben, dazu Probe 60/61 für die Stellen
   U400.2 und U200.16. Ergebnis wie am 16.12. (pour-gnd 3/1/1/4 Stücke, 7 offene
   GND-Verbindungen wie Altium; repour GND_TOP 8 Stücke). `README.txt` mit sechs Prüfpunkten
   und den Koordinaten der drei bekannten Stellen.
3. Damit ist der erste Werkzeugaufruf aus einer Claude-Session erledigt (`research/m1a.md`).
   F25 in `status.md` auf den neuen Pfad gestellt.

**Nächster Schritt:** Björn prüft F25; Prüfschleife F21 bauen (Werkzeug unter `tools/`) und
den ersten Lauf mit Björn ansetzen.

## 17.12.2026 (Nacht) – Claude Code, M1a: Vorlage auf `cfx` umgestellt (L9)

Gearbeitet im Vorlagen-Repo (`Dropbox\_Entwicklung\Elektronik\Altium-Projekt-Vorlage`), als
Neben-Session dieser Session; CopperFox-Code unverändert.

1. Vorlage gelesen (CLAUDE.md, README, `schritt.py`, Aufrufstellen der sieben DelphiScripts);
   Selbsttest vorher grün.
2. Neu `tools/cfx.py` in der Vorlage: findet `cfx.exe` (`CFX`, venv nach E9, `PATH`), führt
   Befehle aus, erklärt Exit 1–4 (3: meist läuft Altium). Die Vorlage importiert CopperFox nicht (E16).
3. `schritt.py`: `--laden` schreibt die Stufe bzw. `routing_alles.txt` mit `cfx pcb route`,
   danach `cfx pcb repour`, wenn Polygone da sind; vor Schritt 5 `cfx pcb pour-gnd`, dann wird
   am Guss neu gerechnet. `--allow-altium` wird durchgereicht, `--cmd` legt `laden.cmd` an. Die
   Stufenerkennung über Log-Zeiten bleibt unverändert und hat auch mit `cfx` gegriffen (E16).
4. `build_job`, `build_placement`, `fraeskontur`, `build_parts`, `normalize_libs`, `build_modul`
   nennen am Ende den `cfx`-Befehl. Lücke gefunden: `CreateLibParts.pas` hat am 16.12. 00:37
   `PINTYP` dazubekommen (nach der Portierung), `cfx lib create-parts` kennt das nicht. In der
   Vorlage umgangen: `build_modul.py` schreibt die Pin-Typen als `PINTYPE` in einen eigenen
   Auftrag für `cfx lib normalize`. Notiert in `ideas.md`.
5. Selbsttest der Vorlage um die Zeile `cfx` und je Projekt um `cfx_apply_job` + `verify_cfx`
   erweitert (Blätter ohne Altium aus dem Auftrag, dann gegen die Netzliste geprüft). Grün;
   DA08_PowerSupply_Rev40 hat wie schon im Auftrag erwartete Fehler (alle auch in `verify_job`).
   Neuer Stand übernommen.
6. Probelauf an einer Kopie von DA08_CPU (`%USERPROFILE%\CopperFox-work\m1a-vorlage\`,
   PcbDoc = Altium-History 40) nur mit `cfx`: Schaltplan (501/501 Pins), Platzierung
   (65 Bauteile), Routing-Kette mit `--laden` (1045 Bahnen, 502 Vias, 0 Kurzschlüsse), Gießen,
   Schritt 5 am Guss mit Repour, Fräskontur, Libraries mit `--out`. Alle Exit-Codes 0;
   `schritt.py --zeigen`: alle Stufen erledigt. Echte Projekt- und Library-Dateien unverändert
   (geprüft). Anleitung für die Prüfung in Altium: `README.txt` dort (F26).
7. Doku der Vorlage: README (Abschnitt „CopperFox statt Altium-Skripte“), CLAUDE.md, Fahrplan,
   Layoutregeln, Changelog. DelphiScripts bleiben als Rückfall, bis F26 abgenommen ist.

Geänderte Dateien hier: `planning/journal.md`, `planning/status.md`, `planning/ideas.md`.
Vorlage: Commit 124beaf dort (Changelog 17.12.2026); fremde offene Änderungen dort (CASR15, Index) nicht mit committet.

8. F26 mit Björn: alles ohne Meldung geöffnet, Validate sauber. DRC 183 Verstöße aus dem
   Bericht neben der Kopie aufgeschlüsselt: keiner aus der Datei, alle aus Rooms (v40),
   Platzierung und Routing der Vorlage (Lötstopp-Stege, offene GND-Pads, J208 auf dem
   Montageloch schon in v40). Für die Vorlage notiert: Routing-Werkzeuge prüfen den Lötstopp
   nicht; Schritt 5 kann eine Antenne legen.

9. F27 mit Björn: sechs DelphiScripts aus der Vorlage entfernt (PlaceFromNetlist, PlaceOnPcb,
   RouteOnPcb, FraesKontur, CreateLibParts, NormalizeLibParams); `GndFlaechen.pas` bleibt im
   gekürzten `Schaltplan-Generator.PrjScr` als Rückfall für Split Planes (pour-gnd legt dort
   keine Polygone an) und bis F25. README, `schritt.py`, Changelog der Vorlage nachgezogen.

**Nächster Schritt:** F25 (Björn, cfx-Guss gegen Altium; danach auch `GndFlaechen.pas` weg,
sobald Split Planes in cfx gehen); M1a-Gate mit der Prüfschleife (F21) abschließen.

## 16.12.2026 (spät) – Claude Code, M1a: L7 verschoben, `cfx doctor`

1. L7 (abgeleitete Daten) untersucht: Dreiweg-Vergleich der Ströme (History vorher, `cfx`,
   Altium nachher) für `place` 33→34 und `route` 43→44. Altium führt zusätzlich nach:
   `Connections6`, Netzlängen in `Nets6`, `DrillManager`, `PadViaCache…`,
   `UniqueIDPrimitiveInformation`, `WideStrings6`, `Texts/Data`, in Board6 Zeit, Ansicht und
   die Bohrsymbol-Tabelle (`HOLESHAPEHASH`). Kein Werkzeug der Vorlage und nicht
   altium-monkey liest davon etwas (`research/m1a.md`).
2. Björn (16.12.): L7 verschieben. E26: Bohrsymbole nach M2, Luftlinien/Netzlängen nach M3,
   jeweils selbst berechnen; F21 prüft zusätzlich Öffnen und Speichern in Altium. Roadmap
   (M1a ohne L7, M2 und M3 ergänzt), `ideas.md`, `docs/development.md` nachgeführt.
3. `cfx doctor` gebaut (E27): `src/copperfox/doctor.py`, `commands/doctor.py`; Befehle ohne
   Schreiben setzen `read_only=True`, der MCP-Server liest das (`version`, `doctor`).
   Tests `tests/test_doctor.py` (12), `test_mcp.py` angepasst; ruff sauber, `test_doctor`,
   `test_mcp` und die schnellen Module ohne DA08-Daten grün (121). Volle Suite nicht erneut
   gelaufen (Änderungen nur additiv). Lauf auf DA08_CPU: alles `ok`, Dateien unverändert.

**Nächster Schritt:** in einer neuen Session `copperfox`-Werkzeuge aus Claude Code aufrufen
(`doctor`, `version`, `pcb_repour` mit `out`); dann Umstellung der Vorlage (L9) im
Vorlagen-Repo und Prüfschleife (F21) mit Björn.

## 16.12.2026 (abends) – Claude Code, M1a: MCP-Server `cfx mcp`

1. Stand gelesen; nächster Schritt laut Status: `cfx mcp` (L10), dann L7.
2. Neuer Rechner (Benutzer `bjoer`): venv nach `docs/development.md` angelegt
   (`%USERPROFILE%\.venvs\copperfox`, CPython 3.13.18, gepinnte Pakete, `pip install -e .`).
   DA08-Daten und Vorlage liegen über Dropbox auch hier.
3. Aufbau festgelegt (E25): ein Werkzeug je `cfx`-Befehl, aus dem argparse-Parser erzeugt,
   je Aufruf ein eigener `cfx`-Prozess, Aufrufe nacheinander in einem Arbeits-Thread,
   Protokoll (JSON-RPC über stdio) selbst umgesetzt, ohne neue Abhängigkeit.
4. Gebaut: `src/copperfox/mcp/` (`tools.py`: Schema aus argparse, Argumentliste, Lauf und
   Einsammeln der Logs; `server.py`: Zustandsautomat, `initialize`/`ping`/`tools/list`/
   `tools/call`/Abbruch), `commands/mcp.py`, `COMMANDS` um `mcp` ergänzt. Tests
   `tests/test_mcp.py` (14): Werkzeuge gegen den Parser (Hin- und Rückweg), JSON Schema mit
   `jsonschema_rs`, Protokollfehler, Abbruch eines wartenden Aufrufs, eine ganze
   stdio-Sitzung mit echtem `pcb_millpath` in eine Kopie.
5. Echter Lauf: `pcb_repour` auf DA08_CPU über den Server in einen Scratch-Ordner (143 s, Ping
   währenddessen sofort beantwortet, Log im Ergebnis, Quelle unverändert;
   `research/m1a.md`).
6. Doku: README, `docs/development.md` (Abschnitt „MCP server“, Registrierung in Claude
   Code), `ideas.md` (MCP abgehakt, neue Idee Lese-Werkzeuge), Roadmap-Zeile M1a.
7. ruff sauber; volle Suite mit `CFX_TESTDATA` auf diesem Rechner: 388 Tests grün (374 + 14),
   2 übersprungen (`test_logs_match_placeonpcb`: `placement.log` und `feste_teile.log` sind
   seit 06.12. Logs späterer Altium-Läufe). Modulweise parallel rund 20 min, am Stück rund 50 min.

8. Gepusht (`e578323`). `cfx mcp` in Claude Code eingetragen: Die Claude-CLI ist auf diesem
   Rechner nicht im PATH, die Desktop-App bringt sie mit
   (`%APPDATA%\Claude\claude-code\<Version>\<id>\claude.exe`); `claude mcp add copperfox`
   (Scope local, `~/.claude.json`), Status „Connected“.

**Nächster Schritt:** in einer neuen Session ein `copperfox`-Werkzeug aufrufen (z. B. `version`,
dann `pcb_repour` mit `out`), dann abgeleitete Daten (L7) und `cfx doctor`.

## 16.12.2026 – Claude Code, M1a: `cfx pcb pour-gnd` und `cfx pcb repour`

1. `main` gepusht (`5a0b32f`).
2. `GndFlaechen.pas` gelesen: löscht Polygone `GND_TOP/MID1/MID2/BOTTOM`, legt je Lage ein
   massives GND-Polygon über den Platinenumriss (Pour Over Same Net, Remove Dead Copper) und
   lässt Altium gießen. Portierplan (`research/m1a-analyse.md`), Lücken L1, L4, L7, L13,
   L28–L30, L34, L35 und die M0-Vorarbeit (`CopperFox-work\m0-gaps\pour\`, Prototyp
   `naive_repour.py`, 98–99 % Flächengleichheit) gesichtet.
3. Workflow `m1a-pour-understand` gestartet: Altium-Referenzpaare, Schreibweg für Polygon und
   gegossene Regionen, Design Rules für den Pour, Geometrie von Altiums Pour (Abstände,
   Thermals, Hälse, Inseln, Totkupfer), Einbindung in die Vorlage; je ein Gegenprüfer.
   Ablage `C:\Users\bjoern.gaebel\CopperFox-work\m1a-pour\`.

4. Ergebnisse ausgewertet (10 Agenten, alle Funde gegengeprüft; Ablage
   `CopperFox-work\m1a-pour\findings\`):
   - Referenzen: `GndFlaechen` lief in 6 Paaren (sauber: DA08_CPU 80→81, Probe 51→52, 80→81,
     88→89, 103→104); Altium-Repours mit stimmigem Ergebnis: DA08_CPU 85→86, 86→87, 87→88,
     89→90, Probe 60→61 u. a. COPPERINVALIDATE zeigt veraltete Pours nicht zuverlässig an.
   - Schreiben: Polygon löschen und aus der Geometrie neu schreiben gibt 0 von 137 Streams
     verschieden; nötig sind wenige Eingriffe in altium-monkey (Polygons6 als Bytes,
     PrimitiveGuids in Typ-Reihenfolge, Region+ShapeBasedRegion-Paare). Fehler in der
     GUID-Einfügung beim Prüfen gefunden.
   - Regeln: Für den Pour gilt Clearance_Polygon (5,9055 mil) gegen jedes fremde Kupfer;
     Rundungen als umschriebene n-Ecke; Rand durch die Keep-Out-Bahnen der Vorlage; Thermals
     genau nach PolygonConnect.
   - Geometrie: verbesserter Prototyp trifft Altium auf DA08_CPU zu 0,10–0,22 % der Fläche
     (M0: bis 3,3 %), Probe und EtherCATModul 0,02–0,54 %.
   - Kette: Altiums Luftlinien-Zahl nach dem Pour lässt sich nachzählen; ein veralteter Pour
     täuscht Verbindungen vor; `make_fab.py` meldet ungegossene Polygone nicht als Fehler.
5. Aufbau festgelegt: E24 (`cfx pcb pour-gnd` und `cfx pcb repour`, ein Pour-Kern, Lagen aus
   dem Lagenaufbau, Record wie das Skript, Connections6 bleibt, eigene Verbindungsprüfung im
   Protokoll).
6. Bau-Workflow `m1a-pour-build` gestartet: Pour-Kern (Formen, Regeln, Geometrie),
   Schreibweg (Polygon und Stücke, Löschen), Verbindungsprüfung parallel; dann Befehle und
   Vergleich mit den Altium-Referenzen; dann unabhängige Prüfung und Korrektur.
7. Bau-Workflow fertig (8 Agenten). Neu: `src/copperfox/pcb/pour/` (shapes, rules, engine,
   connectivity), `src/copperfox/io/pour_records.py`, `src/copperfox/pcb/pour_gnd.py`,
   Befehle in `commands/pcb.py`, Erweiterung `io/pcb.py`, sechs Testmodule
   `tests/test_pcb_pour_*.py`, `docs/development.md`. Ergebnis nach der Korrekturrunde:
   - pour-gnd auf DA08_CPU 80 gegen Altiums 81: Polygons6 Byte für Byte gleich, Stücke
     3/1/1/4 wie Altium, Flächenabweichung 0,05–0,10 %, 7 offene GND-Verbindungen wie Altium.
   - repour 85 gegen 86: 0,06–0,18 %, GND_TOP ein Stück mehr (8/7); Probe 60 gegen 61:
     0,07–0,27 %, Stücke gleich. Kein Abstandsverstoß, kein fehlender Thermal-Steg.
   - Die Prüfer fanden 21 Punkte, 20 bestätigt; u. a. Hälse ließen 2–3 IU Spalt zwischen
     Stücken stehen (die Vorlage `guss_pruefen` zählte dadurch 6 statt 9 offene GND-Pads),
     neue Stücke verschoben freie Regionen samt DRC-Verweisen, `repour` goss Polygone im
     Shelved-Zustand. Behoben bis auf: Abstand zum Platinenrand ohne BoardOutlineClearance
     (F21), Insel-Reihenfolge bei BridgeExcitation 19 (1,77 %), Stegsetzung an langen
     Fine-Pitch-Pads (das Zusatzstück auf GND_TOP).
8. Selbst nachgeprüft: ruff sauber; in neuen Dateien nur Pfade unter `CFX_TESTDATA`, keine
   DA08-Daten. Altium-Prüfdateien mit dem korrigierten Code neu erzeugt
   (`CopperFox-work\m1a-pour\altium-check\`, alte Stände in `regen\old\`). Volle Testsuite
   gestartet. Zweite unabhängige Prüfrunde `m1a-pour-review2` gestartet: eigener
   Abnahmeprüfer ohne CopperFox-Code, Code-Review, Mutationstests, Vorlage `guss_pruefen`;
   je ein Gegenprüfer, dann Korrektur und Schlusslauf.

9. Zweite Prüfrunde (Workflow `m1a-pour-review2`, zehn Agenten): unabhängiger Abnahmeprüfer
   ohne `cfx`-Code auf fünf Paaren, Code-Prüfung, 104 Mutanten, Vorlagenvergleich, je mit
   Gegenprüfer. Bestätigt und behoben (mit Tests): Repour aller Polygone verlor den Namen des
   im selben Lauf gegossenen Kupfers (`InNamedPolygon`-Regeln griffen nicht), Einschnürung um
   zwei Hindernisse wurde nicht geschnitten (neu `_pinches`, `_pinch_cut`, `_separate_at`),
   Ablehnungen wegen Platineninhalt jetzt Exit 2 (`SaveRefusal`), Einzahl im Protokoll,
   Positionen in mil und mm, Anlegen/Löschen von Polygonen auf Platinen mit Split Planes
   abgelehnt, 35 überlebende Mutanten jetzt erkannt. Widerlegt: Halsschnitt-Ursache bei
   EtherCAT (Wirkung echt, Ursache anders; mit der Einschnürung behoben), Protokollzeile zu
   Connections6 (F10 hat das bestätigt). Offen (F21/F25): Landeregel der Stege (C218.1,
   U400.2), Halsregel (U200.16). Ergebnis in `research/m1a.md`, Nachtrag zu E24.
10. Selbst nachgeprüft und ergänzt: `guard.py` nennt bei laufendem Altium jetzt
    `--allow-altium` (Befund T2); DA08-Padname in zwei Docstrings durch `U1.5` ersetzt;
    ruff sauber; volle Suite 374 Tests grün; Prüfdateien in
    `CopperFox-work\m1a-pour\altium-check\` neu erzeugt, README.txt auf neue Zahlen
    (pour-gnd 0,034–0,087 %, repour 0,047–0,161 %; kein Stückabstand unter 1 mil).
11. Status (Stand 16.12., alle sieben DelphiScripts portiert, F25 neu), README, `docs/development.md`
    nachgeführt. Commit „M1a: cfx pcb pour-gnd and cfx pcb repour replace GndFlaechen.pas“,
    nach `main` übernommen und gepusht.

**Nächster Schritt:** MCP-Server `cfx mcp`, dann abgeleitete Daten (L7).

## 16.12.2026 – Claude Code, M1a: Antworten F22–F24

1. Björns Antworten: F24 alles korrekt (mit `cfx pcb place` gedrehte und gespiegelte DA08_CPU
   öffnet in Altium richtig); F22 ja; F23 nicht bewusst gesetzt, Rückfrage nach der Bedeutung.
2. F22: `pip install -e .` in der venv (setuptools aus PyPI für den Build), `cfx.exe version`
   läuft aus jedem Ordner; die `.pth`-Datei aus der venv entfernt. `docs/development.md` und
   `src/README.md` angepasst.
3. F23 geklärt: Masken-Modus 0 der Modul-Pads heißt nicht „keine Maske/keine Paste“. Altium
   liest 0 wie Regel (1); Lötstopp und Paste folgen den Design Rules (altium-monkey,
   `fab/view/resolved_inputs.py`, an Altium 26.10 gegengeprüft). Kein Handlungsbedarf, `cfx`
   schreibt weiter 1 wie Altium bei neuen Libraries.
4. F21: Björn fragt, warum CopperFox Altium starten soll. Erklärt: nur ein Prüfwerkzeug für
   die Entwicklung (E5), keine Funktion von CopperFox hängt an Altium.
5. Björn entscheidet: als Prüfwerkzeug behalten. Eingetragen als E23 (Werkzeug unter `tools/`,
   kein `cfx`-Befehl); E16, Roadmap M1a, `research/m1a.md` und F21 angepasst. Für F21 offen:
   nur der Termin für den ersten Lauf.

**Nächster Schritt:** `cfx pcb pour-gnd` mit Repour (ersetzt `GndFlaechen.pas`).

## 15.12.2026 – Claude Code, M1a: `cfx pcb place`

1. `PlaceOnPcb.pas` und den Portierplan (`research/m1a-analyse.md`) gelesen. Aufträge in DA08:
   `DA08_CPU` (`placement.txt`, `feste_teile.txt`) und `DA08_CPU_Probe` (dazu `placement_e88.txt`,
   `placement_lauf.txt`), Altiums History mit über 100 PcbDoc-Ständen. Workflow
   `m1a-place-understand` gestartet: Referenzpaare vor/nach den Läufen, altium-monkeys
   Bauteil-Strukturen, Altiums Regeln beim Verschieben/Drehen/Spiegeln, Fälle mit Wechsel auf
   die Unterseite (Ablage `CopperFox-work\m1a-place\`).

2. Ergebnis der Analyse (`CopperFox-work\m1a-place\plan.md`, vier Berichte): 16 PlaceOnPcb-Läufe
   den History-Ständen zugeordnet, 12 davon sauber (P1–P16 in `research/m1a.md`), darunter
   **zwei echte Spiegelungen auf die Unterseite** (DA08_CPU ~(5)→~(6), Probe ~(4)→~(5)); die
   L12-Notiz „keine Referenz für BOTTOM“ war falsch. Regeln für Punkte, Winkel, Texte, Körper,
   Klassen und Models aus den Daten; altium-monkey speichert alles über den Builder, mit
   wenigen privaten Haken.
3. Gebaut: `src/copperfox/pcb/pose.py` (Bauteil verschieben/drehen/spiegeln mit allen Kindern,
   eingebaute Klassen Top/Bottom Side und Inside/Outside Board, Models-Liste),
   `src/copperfox/pcb/place.py` (PLACE/KEEPOUT, Protokoll), `cfx pcb place` in
   `commands/pcb.py`, `tests/test_pcb_place.py` (13 Tests, davon 5 Altium-Läufe aus der History).
   Beim Abgleich mit Altium korrigiert: Körperumriss wird beim Spiegeln ganz umgedreht (ein
   geschlossener bleibt geschlossen), TEXTUREROTATION dreht nur mit (nicht gespiegelt).
4. Abgleich aller 12 sauberen Läufe (`m1a-place\cfx\check_pairs.py`, `summary_v1.txt`): Lage,
   Drehung, Seite und Sperre aller Bauteile gleich; Pads, Bahnen, Bögen und Körper gleich (bei
   gedrehten Teilen ±2 Einheiten erlaubt); Pads6/Tracks6/Arcs6 auch beim Spiegeln Byte für Byte
   gleich bis auf die Reihenfolge. Rest: Altium setzt sichtbare Designatoren gedrehter Teile neu
   und rechnet Textbreiten nach (Ankerpunkt gleich), schreibt bei 1 Körper `TEXTURECENTER
   0.0001mil`, sortiert Datensätze um. 102 Tests grün, ruff ohne Befund. Unabhängige Prüfung
   (Workflow `m1a-place-review`) gestartet.
5. Prüfbefunde (`m1a-place-review`, alle bestätigt) behoben in `pose.py`, `place.py`,
   `commands/pcb.py`: Regions6-Ecken über Rohwerte; Regionen behalten beim Spiegeln ihre
   Reihenfolge (belegt durch Altiums Spiegeln von Hand des Logos N1, DA08_PowerSupply
   ~(21)→~(22): ShapeBasedRegions6 exakt gleich); Lagen-Byte 72 für Mechanical 17+; `V7_LAYER`
   von Regionen im Rohtext; Klassen aus dem Endzustand in Bauteil-Reihenfolge, unberührte
   Records mit ihren Bytes (P1/P13/P14 Classes6 Byte für Byte gleich); `check()` vor jeder
   Änderung, sonst Exit 4 ohne Schreiben. Docstring trennt Geprüftes von Angenommenem.
6. Tests verschärft (`tests/test_pcb_place.py`, 21 Tests): Testbauteil mit Text, Region mit
   Loch, Fill, Via, Extrusions- und Model-Körper; Spiegel- und Drehregeln mit von Hand
   gerechneten Werten; P7 und P14 dazu, Toleranz 0, Classes6 und Models-Liste gegen Altium;
   Spiegeln gepaarter Mechanik-Lagen auf DA08_CPU und zurück; N1 gegen Altium (Regions6 als
   Umriss, höchstens 3 Einheiten); Protokoll gegen `placement.log`/`feste_teile.log`. 110
   Tests grün. Paarvergleich neu (`m1a-place\cfx\summary_v2.txt`): Klassen jetzt überall
   gleich. Doku: `research/m1a.md` (Abschnitt `cfx pcb place`), E22, Korrektur in
   `m1a-analyse.md`, Lückenliste (L2 geschlossen, L4/L6/L12), `ideas.md`, README,
   `src/README.md`, `docs/development.md`. Gegenprüfung (Workflow `m1a-place-recheck`) gestartet.
7. Gegenprüfung (`m1a-place-recheck`): 19 Befunde, alle bestätigt (8 im Code, 13 Testlücken).
   Ohne neue Regel behoben in `pose.py`: Klassen-Record nach der Änderung neu gelesen (zweiter
   Lauf in einer Sitzung machte den ersten rückgängig), ROTZ und Model-Schlüssel auf 3 Stellen
   (doppelte Models-Einträge), Löcher von Körpern bewegt, Seitenfelder und Werte je Lage von
   Vias beim Spiegeln getauscht (angenommen, kein Altium-Beleg). Für die übrigen vier Workflow
   `m1a-place-rules` (je Regel ein Ableiter und ein Skeptiker, alle History-Stände; Ablage
   `CopperFox-work\m1a-place\rules\`).
8. Regeln eingebaut (alle vier vom Skeptiker bestätigt): Null-Winkel (Texte, Fills,
   TEXTUREROTATION 360; ROTZ 0 unten, 360 oben; Pads und Components6 0; 1330/1330),
   Bogenwinkel (Anfang [0, 360), Ende (0, 360], runde Region-Ecken (0, 360], ungekürzt
   gerechnet; 1916/1928, Rest neu angelegte Teile), Fill-Ecken über die abgerundete Mitte
   (106/109), Models-Liste nach erster Verwendung in ComponentBodies6 (493/493 Stände; Altium
   ordnet ComponentBodies6 selbst um, darum nur die Menge vergleichbar, E22 Punkt 7).
   Tests: `geometry()` vergleicht jetzt jedes Feld, das `place` setzt (Fills, Vias, beide
   Regionen- und Körper-Arten, v7-Kennungen, Winkel ohne Modulo); Mechanik-Paare prüfen jede
   Lage gegen ihr Paar und Altiums Lagen-Byte; Models-Liste als Menge gegen Altium und als
   Reihenfolge gegen die Regel. 117 Tests grün, ruff ohne Befund; Paarvergleich
   (`summary_v3.txt`) nur noch mit den erklärten Resten. Abschlussprüfung (Workflow
   `m1a-place-final`: Mutationstests, Nachspielen aller History-Läufe) gestartet. Doku:
   `research/m1a.md`, E22 Punkt 7, Docstring von `pose.py`.

9. Abschlussprüfung (`m1a-place-final`): Mutationslauf (238 Mutanten, 82 überlebt) und
   Nachspielen aller Posenänderungen der DA08-History (149 Paare). Bestätigt:
   - **Fehler:** Designator und Comment ohne NAMEAUTOPOSITION/COMMENTAUTOPOSITION (manuell
     platziert) dreht Altium starr mit dem Bauteil (162 von 162 versteckten Texten); `cfx`
     hielt sie am Versatz fest. Behoben in `pose.py` (`_autopositioned`, `_move_texts`),
     Protokollzeile in `place.py` angepasst, E22 Punkt 4 und `research/m1a.md` berichtigt.
   - Docstring behauptete zu viel (runde Region-Ecken ohne Spiegeln): ins „Assumed“ verschoben.
     Vollkreis-Ecken behalten jetzt ihre Winkel wie volle Bögen (Annahme).
   - 33 Testlücken (überlebende Mutanten), zwei Befunde widerlegt (±2-Ausreißer an
     `.Designator`-Sondertexten, Vollkreis-Ecken nicht falsch). Fixture-Tests angepasst,
     28 Place-Tests grün.
10. Workflow `m1a-place-tests` gestartet: fünf Testdateien (`test_pcb_place_models`, `_angles`,
    `_flip`, `_checks`, `_texts`), je mit Skeptiker, danach voller Mutationslauf.
11. Ergebnis `m1a-place-tests`: 244 Mutanten, 235 erkannt, die 9 übrigen gleichwertig (je mit
    Probe belegt). Zwei neue Befunde, beide behoben:
    - Manuelle Designatoren/Comments, deren Drehung auf 0 fällt, schreibt Altium als 0, nicht
      360 (30 von 30); `pose.py` `_move_texts` schreibt jetzt 0 für sie, 360 nur für freie
      Texte. Test in `test_pcb_place_angles.py` (Unterseite, Annahme) angepasst.
    - Zwei `Placer.apply` auf einer Sitzung: der zweite verglich die Klassen mit dem Anfang des
      ersten. `Placement.finish` setzt den Anfang jetzt zurück. (Nur Python-Schnittstelle.)
    Beide vorher als `expectedFailure` markierten Tests laufen jetzt normal. 199 Tests grün,
    ruff ohne Befund, Paarvergleich (`summary_v4.txt`) unverändert nur mit den erklärten Resten.
    Doku: `research/m1a.md` (Abschnitt „Abschlussprüfung“, Tabelle der Skripte), E22 Punkt 4,
    `docs/development.md` (Testhinweise, „Where to continue“), Docstring von `pose.py`.
12. Committet als „M1a: cfx pcb place replaces PlaceOnPcb.pas“ (Branch `m1a-pcb-place`, nach
    `main` übernommen) und nach GitHub gepusht.

**Nächster Schritt:** `cfx pcb pour-gnd` mit Repour (ersetzt `GndFlaechen.pas`; L1, L4,
L28–L30, L35), dann L7 und `cfx mcp`; F21, F24 mit Björn.

## 15.12.2026 – Claude Code, M1a: `cfx lib normalize`

1. `NormalizeLibParams.pas` erneut ganz gelesen. Referenzen: `normalize_libs.py` sichert vor
   jedem Lauf die betroffenen SchLibs/SchDocs mit Auftrag und Protokoll in
   `Libraries\History\Stueckliste_*` (10 Ordner, 02.–15.12.); der Stand nach Altiums Lauf
   steckt in der nächsten Sicherung, in Altiums eigener History oder in der heutigen Datei.
   Workflow `m1a-normalize-understand` gestartet (Referenzpaare vorher/nachher prüfen,
   Umsetzung jedes Befehls mit altium-monkey, genaues Verhalten der .pas).
2. Sicherungen des Schreibschutzes von `.cfx/backup/` nach `.cfx/History/` verlegt (E20): der
   Bibliotheks-Index der Vorlage hätte Kopien in `Libraries\…\.cfx\backup` als doppelte
   Libraries gelesen. `guard.py`, Hilfetext, drei Tests, E18/E19 nachgeführt.
3. `cfx lib normalize` gebaut (`lib/normalize.py`, `commands/lib.py`): Zustandsautomat je
   Zeile, Dokumente bleiben über Blöcke hinweg offen, Ausgabe als Bytes über den
   Schreibschutz. Reihenfolge-Patches für altium-monkey in `io/sch.py` (Records wie Altium;
   behoben: ein neues erstes Objekt landete am Ende).
4. Gegen alle zehn Sicherungsordner gelaufen (Kopien in `CopperFox-work\m1a-normalize\cfx\`):
   keine Fehlerzeile; Platz neuer Parameter aus 401 Fällen abgeleitet (Symbol, das der Editor
   beim Öffnen zeigt = erstes in natürlicher Sortierung → hinter die Parameter, sonst ans
   Ende); FPLOCAL markiert alle Models des gewählten Namens. Ergebnis: 616 von 743 geänderten
   Symbolen Byte für Byte gleich, Rest erklärt; alle Blätter gleich bis auf Altiums eigenes
   Aufräumen einer Junction. Abweichungen von der .pas in E21, Ergebnisse in
   `research/m1a.md`, drei Ideen in `ideas.md`.
5. 13 neue Tests (`test_lib_normalize.py`: alle Befehle, Platz neuer Parameter, Fehlerzeilen,
   abgebrochene Blöcke, `--out`/`--lib-root`/Altium; Vergleich mit Altium für Blätter 09:25,
   INST 09:07 und vier Libraries 00:50 über `CFX_TESTDATA`), zusammen 78 grün, ruff sauber.
   Unabhängige Prüfung als Workflow `m1a-normalize-review` gestartet.
6. Prüfung ausgewertet: 11 Befunde, 8 bestätigt, alle behoben (Liste in `research/m1a.md`):
   SET „Description“/„Designator“ auf Blättern (Parameter jetzt selbst gebaut), Position und
   `IndexInSheet` neuer Blatt-Parameter (= Position, auf 11 566 Altium-Objekten geprüft),
   `IndexInSheet` eines Records ohne den Schlüssel (`io/sch.py`), cp1252-Konsole (`cli.py`,
   alle Befehle), relatives `--out ..\x` (`_output.py`), Auftrag `*.log` (normalize,
   create-parts, apply-job). Beschreibung der 21 Reihenfolge-Fälle berichtigt (auch
   `LibRef0`-Symbole), E21 um Punkte 7–8 ergänzt, zwei Ideen. 6 neue Tests, zusammen 84 grün,
   ruff sauber; Referenzläufe: 23:34 jetzt 53 statt 50 Dateien gleich, sonst unverändert.
   Gegenprüfung der Korrekturen als Workflow `m1a-normalize-recheck` gestartet.
7. Gegenprüfung: alle Korrekturen bestätigt, 10 neue Befunde, 9 bestätigt, behoben: `--out` in
   den Ordner einer genannten, aber unveränderten Library (normalize, create-parts; jetzt
   `sources`), Datenstrom-/Punkt-Namen bei `pcb route`/`millpath` (gemeinsames
   `check_input` für alle Befehle), „saved“ auf der Konsole vor einem abgelehnten Schreiben
   (Protokoll jetzt nach dem Schreiben), Groß-/Kleinschreibung nur a–z wie `UpperCase`
   (E21.9–10). Doku berichtigt: Befehle je Auftrag (`job_kinds.py`), Zählung 106 von 213
   Dateien / 617 von 738 Streams (die früheren „616 von 743 geänderten Symbolen“ zählten alle
   Streams nicht gleicher Dateien), fünf `LibRef0`-Fälle, IndexInSheet-Zählung mit Skript
   (`index_scan.py`), Begründung der Blatt-Parameter-Lage. 5 neue Tests, zusammen 89 grün.

8. Committet auf Branch `m1a-lib-normalize`, per Fast-Forward nach `main` übernommen, Branch
   gelöscht; nach GitHub gepusht (mit `cfx lib create-parts`).

**Nächster Schritt:** `cfx pcb place` (ersetzt PlaceOnPcb.pas).

## 15.12.2026 – Claude Code, M1a: `cfx lib create-parts`

1. `cfx lib create-parts` (`lib/create_parts.py`, `commands/lib.py`, `io/sch.py`) ersetzt
   `CreateLibParts.pas`: neue PcbLib/SchLib oder `ADD` in vorhandene, Pads, Bahnen, Punkte,
   3D-Körper (STEP eingebettet), Symbole mit Parametern, Modell, Rechtecken, Linien, Pins,
   Textlage. Schreibregeln E19 (Libraries als zweiter Schreib-Ordner, `--lib-root`, nie über
   vorhandene Dateien, Sicherung in `.cfx/backup/`). Der Schreibschutz legt neue Ordner an und
   entfernt sie bei Abbruch; Dropbox-Pfade anderer Rechner (`C:\Users\bjoer\Dropbox`)
   werden auf den eigenen Dropbox-Ordner umgesetzt (`io/handoff.map_dropbox_path`, auch für
   `cfx sch apply-job`).
2. Vergleichswerkzeug `tools/compare_lib.py` (Feld für Feld, gleiche Objekte zuerst gepaart).
   Mit Altium verglichen: SWD-Libraries aus dem DA08_CPU-`parts_job.txt` (gleich bis auf
   bekannte L13-Punkte), die beiden Rev40-`modul_job.txt` als ADD auf die History-Fassung
   `Parts.~(2).PcbLib` bzw. `Parts.SchLib` ohne die beiden Symbole (vorhandene Teile
   unverändert, neue gleich bis auf Masken-Modus, eine Körperhöhe und die Objekt-Reihenfolge
   bei Mehrteilern). Nachgebaut: Altiums Pad-Vorgaben, Bahnen mit kleinerem Endpunkt zuerst,
   Farben und Besitzer von Designator/Comment, Pins „IsNotAccesible“, laufender IndexInSheet,
   unterstrichene Schrift für Link-Parameter. Ergebnisse in `research/m1a.md`; neue Frage
   F23 (Masken-Modus der Modul-Pads).
3. 7 neue Tests (`test_lib_create_parts.py`, mit STEP-Würfel aus OpenCascade und
   SWD-Vergleich gegen Altium über `CFX_TESTDATA`), zusammen 54 grün, ruff sauber.
   Unabhängige Prüfung als Workflow `m1a-lib-review` gestartet (Treue zur .pas,
   Schreibsicherheit, Ausgabe gegen Altium; je ein Gegenprüfer).
4. Prüfung ausgewertet: 15 Befunde bestätigt, 3 widerlegt; alle bestätigten behoben
   (`lib/create_parts.py`, neu `io/step.py` für Körper nach den Solids mit OpenCascade,
   `io/pcb.py` Katalog-Format und PcbLib-Prüfung, `io/sch.py` Komponenten-Record,
   `guard.py` gleiche Datei unter zwei Schreibweisen und Dateifehler → Exit 3,
   `commands/_output.py` Namen ohne Groß-/Kleinschreibung). Erneuter Vergleich mit Altium:
   Rev40-ADDs, SWD und Probe-Rev20 jetzt auch in Umrissen, Modell-Records, Katalog, FileHeader
   und Komponenten-Record gleich. 7 neue Tests, zusammen 61 grün. Gegenprüfung der
   Behebungen als Workflow `m1a-lib-fix-verify` gestartet. Ergebnisse in `research/m1a.md`,
   Upstream-Punkte in `ideas.md`.
5. Gegenprüfung ausgewertet: 14 behoben, S1/S4 teilweise, 9 neue Befunde – alle behoben
   (abgeschnittene Ströme und Teilezahl prüfen, verworfene Blöcke vergessen, Duplikate und
   lange Symbolnamen ohne Folgefehler, Aliase neuer Ordner in `guard.same_file`, `--out`-Ordner
   nicht anlegbar → Exit 2, SchLib-Blatt 18000, Katalog in Altiums Form lesen). Alle 259
   echten Libraries weiter lesbar; Rev40-ADD gegen Altium unverändert. 65 Tests grün.
   `docs/development.md`: warum OpenCascade für `create-parts` zählt. Committet als
   `m1a-lib-create-parts`.

**Nächster Schritt:** `cfx lib normalize` (ersetzt `NormalizeLibParams.pas`, schreibt auch in
SchDocs), dann `cfx pcb place`.

## 14.12.2026 – Claude Code, M1a begonnen: Paket-Gerüst und Schreibschutz

1. Analyse als Workflow `m1a-understand` gestartet: DelphiScripts der Vorlage (was sie tun,
   welche Eingabe, was altium-monkey davon kann), Altium per Kommandozeile für die Prüfschleife
   (L12), Bearbeitungs-Prototypen aus der Lückenprüfung, Ablauf und Selbsttest der Vorlage;
   ein Kritiker prüft die Ergebnisse gegen. Ausgaben nur in `CopperFox-work\m1a-understand\`.
2. Paket-Gerüst: `pyproject.toml` (altium-monkey auf 2026.11.26 festgenagelt, L14; Befehl `cfx`),
   `src/copperfox/` mit `cli.py` (Unterbefehle aus `copperfox.commands`), `cfx version`.
   Ohne Build-Backend in der venv vorerst als Entwicklungspfad (`copperfox-dev.pth` in der venv,
   Aufruf `python -m copperfox`); `pip install -e .` bräuchte einen Download (setuptools).
3. Schreibschutz `src/copperfox/guard.py` (L11): Ziele nur im Projektordner, gesperrte Dateien
   und laufendes Altium werden abgelehnt (abschaltbar), Sicherung vorher als Git-Snapshot unter
   `refs/cfx/snapshots/` (Branch, Index, Arbeitsbaum unberührt) oder als Kopie in
   `.cfx/backup/`, Schreiben über Temp-Dateien erst am Ende. Zustände als Enum. 8 Tests
   (`tests/test_guard.py`, unittest) grün, ruff sauber.
4. Analyse ausgewertet (`research/m1a.md`): Befehlsschema `cfx sch|pcb|lib|altium …` (E16),
   Reihenfolge Fundament → `cfx pcb route` → Prüfschleife → übrige Skripte; L29, L35 und die
   Mech-Lagenpaare aus L6 kommen nach M1a (E17, `roadmap.md`).
5. Schreibschutz erweitert: zweiter Schreib-Ordner (Libraries), Dateizeiten steigen in
   Schreibreihenfolge (Log nie neuer als das danach geschriebene PcbDoc, sonst meldet
   `schritt.py` „geladen, nicht gespeichert“), `write_text` mit Windows-Zeilenenden.
6. Anpassungsschicht: `io/handoff.py` (Übergabedateien: UTF-8 oder cp1252, `#`, Log-Pfad),
   `io/pcb.py` (`PcbSession`: einziger Ort mit altium-monkey-Interna – Builder, Löschen mit
   PrimitiveGuids-Zeile, Korrektur der GUID-Tabelle nach reinem Löschen, Via-Vorgaben).
7. `cfx pcb route` (`pcb/route.py`, `commands/pcb.py`) ersetzt `RouteOnPcb.pas`: schreibt das
   PcbDoc an Ort und Stelle hinter dem Schreibschutz, `<routing>.log` daneben vor dem PcbDoc,
   Startprüfungen wie das Skript (Name, Ordner, Alter; `--force`), `--out` für eine Kopie,
   `--allow-altium`; leeres Netz = ohne Netz ohne Fehler. Gegen History v40→v41 und v43→v44
   von DA08_CPU: Bahnen und Vias gleich wie Altium.
8. `cfx sch apply-job` (`sch/apply_job.py`, `commands/sch.py`) ersetzt `PlaceFromNetlist.pas`:
   Blätter an Ort und Stelle, `job.log` neben der Job-Datei, gefüllte Blätter werden abgelehnt
   (doppelte Bauteile; `--blank`/`--force`). Harness-Fehler des M0-Werkzeugs behoben (Connector
   erst nach seinen HENTRY-Zeilen einfügen): DA08_CPU_Probe 0 statt 32 Fehler, Harness-Objekte
   gleich wie Altiums Blätter; Schrift/Farbe der Harness Entries und Linienbreite übernommen.
   DA08_CPU: Netzliste gleich wie mit dem M0-Werkzeug (F9).
9. Tests: 24 (`test_guard`, `test_pcb_route`, `test_sch_apply_job`), davon 3 mit
   `CFX_TESTDATA` gegen DA08-Daten; alle grün, ruff sauber. Unabhängige Prüfung als Workflow
   `m1a-review` gestartet (Ausgaben nur in `CopperFox-work\m1a-review\`).
10. Prüfergebnis: 20 Befunde, 18 bestätigt, 2 widerlegt. Behoben (E18): Schreiben „alles oder
    nichts“ mit Rückbau; Git-Snapshot nur für verfolgte Dateien, Rest als Kopie in `.cfx`
    (ignoriert sich selbst; vorher landete jede PcbDoc-Fassung im Repo); Blob-Vergleich statt
    `git status`; unklarer Altium-Zustand = Ablehnung; `--out` im Quellordner abgelehnt;
    Name `routing_*.txt` streng; UTF-16 und Binärdateien erkannt; unbekannte Routing-Zeilen
    als Fehler; `--force` mit Routing-Datei aus anderem Ordner schreibt das Log dort; unlesbare
    Blätter/PcbDocs ohne Absturz; gefülltes Blatt an allen platzierten Objekten erkannt (nicht
    nur Bauteile); Harness-Type mit Systemschrift und Farbe. Tests jetzt 36, alle grün.
    Zweite Prüfung `m1a-recheck` gestartet (Korrekturen und neue Fehler).
11. Zweite Prüfung: Korrekturen halten bis auf Randfälle, die behoben sind: `--out` als Alias
    des Quellordners (`\\?\`, UNC, Kurzname, Junction) wird über die Dateiidentität erkannt;
    `--out` schreibt jetzt ebenfalls über den Schreibschutz (alles oder nichts, gleiche Namen
    abgelehnt); Dateien mit `--skip-worktree`/`--assume-unchanged` werden kopiert, wenn der
    Git-Snapshot sie nicht enthält; misslingt der Rückbau, nennt die Meldung die betroffenen
    Dateien; gesperrte Temp-Dateien bringen den Abbruch nicht mehr zum Absturz; der
    Sicherungsordner ignoriert sich selbst (`.cfx/backup/.gitignore`); UTF-16 mit kaputtem BOM
    und NUL-Bytes werden abgelehnt; Log, das die Eingabe ersetzen würde, abgelehnt; `--out` in
    den Ordner eines abgelehnten Blatts abgelehnt. 43 Tests grün.
12. Übergabe für andere Instanzen: `docs/development.md` (venv, Pakete, `.pth`, Testdaten,
    Prüfbefehle, Befehle), README auf M1a, `.cfx/` in `.gitignore`, Portierpläne der
    Analyse in `research/m1a-analyse.md`; Status mit F21 (Prüfschleife mit Björn) und F22
    (`pip install -e .`). Auf Björns Wunsch committet (Branch `m1a-route-job`, nach `main`
    übernommen, am 15.12.2026 gepusht).

13. `cfx pcb millpath` (`pcb/millpath.py`) ersetzt `FraesKontur.pas`: Bahnen und Bögen auf
    Mechanical 1..32, „schon da“ wie im Skript, Vergleich über v7-Lagen-ID (Mech 17+ teilen
    sich die alte Nummer), Lage mit fremden Objekten nur mit `--force`. Probe mit zwei
    Konturen aus `fraeskontur.py` (DA08_CPU-Kopie, Test-Umriss auf Mech 20): exakt, zweiter
    Lauf setzt nichts. 4 neue Tests (`test_pcb_millpath.py`), zusammen 47 grün.
    Committet (Branch `m1a-millpath`, nach `main` übernommen); am 15.12.2026 auf Björns
    Wunsch zusammen mit dem vorigen M1a-Commit nach GitHub gepusht.

**Nächster Schritt:** Libraries-Befehle (`cfx lib create-parts`/`normalize`), `cfx pcb place`,
Repour; Prüfschleife in Altium (L12, F21) nur zusammen mit Björn.

## 14.12.2026 – Claude Code, M0 abgeschlossen (Go), Roadmap nach Features

1. Björns Antworten: F10 bestanden, F15 Repour schon in M1 (E15), F17 Roadmap umbauen, F19 Go
   (E14). Wunsch: Altium-Begriffe englisch statt „Guss“/„gießen“ (E13, Regel in `CLAUDE.md`).
2. Planung auf englische Fachbegriffe umgestellt (Polygon Pour, Repour) in `decisions.md`,
   `requirements.md`, `roadmap.md`, `status.md`, `research/m0.md`, `research/m0-luecken.md`;
   das Journal bleibt als Protokoll unverändert.
3. Roadmap neu: Features je Meilenstein mit L-Nummern, ohne Zeitspalte; M1 geteilt in M1a
   „Vorlage ohne DelphiScripts“ (mit Repour und Konnektivität, L28/L30) und M1b „Update PCB und
   Libraries“; M3 nur noch DRC und Pour-Feinschliff; PDF und `cfx docs` in M4, ERC in M5,
   STEP-Export in M7; Bedarfsposten gesammelt. M0-Checkliste geschlossen (Linux später).
4. F18: Auswertung der DA08-Projekte als Workflow `m2-gate-board` gestartet (je Kandidat ein
   Agent: Merkmale, passender PcbDoc-Stand, Probelauf `make_fab` gegen Altiums Zip; Ausgaben nur
   in `C:\Users\bjoern.gaebel\CopperFox-work\m0-f18\`).

5. F18 ausgewertet (9 Agenten): gewählt DA08_AnalogBoard-Nutzen Rev40 (Platine aus History
   ~(90)); Probelauf 11/17 gleich, Abweichungen alle schon als Lücken bekannt (L16–L20).
   Ersatz DA08_BridgeExcitation. Widerspruch Plane-Lagen zu A16 als F20 an Björn; L16/L17 in
   M2 übernommen (`research/m0.md`, `roadmap.md`, `status.md`).

6. F20: Björn „Ja, Planes in M2“ → A17; L16 bleibt in M2, AnalogBoard bleibt Gate-Platine.
7. Committet (Branch `m0-close`, per Fast-Forward nach `main`) und `main` nach GitHub gepusht.

**Nächster Schritt:** M1a beginnen.

## 14.12.2026 – Claude Code, Björns Rückmeldungen zu M0 (F11–F16, Viewer)

1. Björns Antworten eingetragen: F14 bestanden; F11 Zeit egal, Features zählen (E12); F12
   Gerber-X2-Zip wie Altium (A14); F13 Guss/DRC wie Altium in der Wirkung, Verbesserungen
   erwünscht (A15); F16 Starrflex/Flex möglich, Varianten/DbLib/Vault/Plane vorerst nicht (A16);
   Linux später; `CFX_TESTDATA` gesetzt (Benutzervariable, DA08-Elektronik-Ordner). Neu offen:
   F17 (Roadmap nach Features), F18 (Gate-Platinen M2), F19 (Go/No-Go); F15 erklärt, Antwort
   offen; F10 weiter offen.
2. Viewer nach Björns Test korrigiert (`tools/viewer.py`): Blatt füllt die Ansicht (Einpassen ohne
   grauen Arbeitsbereich), Schaltplan-Texte um die Oberlänge nach unten (QtSvg ignoriert
   `dominant-baseline`), Mausrad zoomt am Mauszeiger (eigene Rechnung statt Qt-Anker, Szene
   gepolstert). `--screenshots` prüft Zoom und Verschieben mit echten Mausrad-Ereignissen:
   höchstens 1 Pixel Abweichung.
3. Gegenprüfung als Workflow `viewer-verify` (zwei Agenten): Darstellung gleich Altium (Texte im
   Mittel +1,8 mil); eigentlicher Grund für „Blatt zu klein“ gefunden: Einpassen vor dem Anzeigen
   (57 % Maßstab). Behoben samt veraltetem Zoom-Anker, fehlender Zoom-Grenze, Verschieben mit
   Bruchteil-Pixeln, Abbruch bei Texten mit Einheiten, Stauchung 0,06 %. Selbsttest um diese
   Fälle erweitert; Gegenprobe mit wieder eingebauten Fehlern: alle erkannt.
4. Altiums Zip `DA08_CPU_Panel_150_Panel_Rev11.zip` gesichtet: 17 Gerber-X2-Dateien, Abgleich mit
   Punkt 5 in `research/m0.md`; L23 wird für M2 Pflicht.
5. `LICENSE` angelegt (AGPL-3.0, wortgleich aus altium-monkeys Paket, MD5 eb1e6478…; E4),
   README verweist darauf.
6. Geändert: `tools/viewer.py`, `LICENSE`, `README.md`, `planning/status.md`,
   `planning/requirements.md`, `planning/decisions.md`, `planning/roadmap.md`,
   `planning/research/m0.md`, `planning/research/m0-luecken.md`, `planning/ideas.md`, dieses
   Journal.

7. Sieben gemergte M0-Branches gelöscht (Björn, Punkt 14).
8. Committet (Branch `m0-feedback`, per Fast-Forward nach `main`) und `main` nach GitHub gepusht.

**Nächster Schritt:** Björn testet den Viewer erneut; F10, F15, F17, F18, F19.

## 14.12.2026 – Claude Code, M0 Punkt 8 (PySide6-Durchstich)

1. Render-Wege aus der Lückenprüfung (`m0-gaps\view3d`) übernommen: Schaltplan → SVG/Paint-IR
   0,15–1,8 s je Blatt, gleich mit Altiums Vorschau; PcbDoc → SVG je Lage mit Metadaten
   (Netz, Objekt) 0,3–2,2 s; Lagenfarben fehlen im PcbDoc.
2. PySide6 fehlt in der venv. Für den Durchstich reicht `PySide6-Essentials` 6.12.1 (QtWidgets,
   QtSvg; LGPL-3.0) mit `shiboken6`, zusammen rund 83 MB. Installation erst nach Björns Freigabe.
3. Nach Freigabe installiert: `PySide6-Essentials` 6.12.1 mit `shiboken6` (Qt 6.12.1).
4. `tools/viewer.py` gebaut: Schaltplan aus der Paint-IR als SVG (`QSvgRenderer`), Klick über die
   Paint-IR-Gruppen mit Aufstieg zum Besitzer (Pin → Bauteil); Platine aus dem Board-SVG mit
   Metadaten, ein Qt-Objekt je Pad/Bahn/Via/Text/Guss, Lagenliste, Netz-Hervorhebung.
5. Getestet mit DA08_CPU (`--screenshots`, echte Mausklicks über QTest): Klick auf einen Pin
   wählt D100, Klick auf der Platine hebt Netz PA11 hervor. Behoben: Platinenfläche verdeckte
   alle Lagen; Schaltplan-Szene in Pixeln statt mil (Auswahlrahmen am falschen Ort); Paint-IR
   wurde doppelt gebaut. Zeiten in `research/m0.md`.
6. Beobachtung: 14 freie Texte auf dem Bestückungsdruck liegen außerhalb der DA08_CPU-Platine;
   laut History wurde die Platine zwischen 03.11. und 04.12.2026 von 90 × 90 auf 60 × 60 mm
   verkleinert, die Texte blieben stehen.
7. Nachgeführt: `planning/research/m0.md` (Umgebung, Abschnitt Punkt 8), `planning/roadmap.md`
   (Punkt 8 erledigt), `planning/status.md`, `planning/ideas.md`, `tools/README.md`, dieses
   Journal. Neu: `tools/viewer.py` (ruff ohne Befund).
8. Committet (Branch `m0-viewer`, per Fast-Forward nach `main`) und `main` nach GitHub gepusht.

**Nächster Schritt:** Björn bewertet die Lückenliste (F11–F16) und prüft F10/F14 in Altium;
danach M0 Punkt 9 (Go/No-Go). Linux-Installation (Punkt 1) noch offen.

## 14.12.2026 – Claude Code, M0 Punkt 7 (Lückenliste)

1. Anforderungen, Roadmap, Entscheidungen und den Aufbau von altium-monkey (348 Module, u. a.
   `fab/`, `altium_pcb_rule*`, `altium_record_pcb__polygon`) gesichtet.
2. Workflow gestartet (`m0-gap-list`): je Bereich ein Agent, der altium-monkey liest und an den
   echten Dateien nur lesend prüft (Schaltplan, PCB-Objekte, Regeln/DRC, Polygon-Guss,
   Fertigung, Viewer/3D, Projekt/Libraries/Linux), je Bereich ein Gegenprüfer, zum Schluss eine
   Vollständigkeitsprüfung gegen A1–A13 und M1–M8. Ausgaben nur in
   `C:\Users\bjoern.gaebel\CopperFox-work\m0-gaps\`.
3. Ergebnis: 124 Einzelbefunde, keiner ganz widerlegt, viele abgeschwächt; Vollständigkeitsprüfung
   ergänzte 13 Lücken (u. a. Vorlage-Port, Routing-Werkzeug, Ausrichte-Löser, MCP, Doku-Werkzeug)
   und schlug Zusammenlegungen vor. Alles in `m0-gaps\result.json`.
4. Zusammengelegt zu 47 Lücken nach Meilenstein in `planning/research/m0-luecken.md`: rund
   65–135 Wochen Teilzeit, Roadmap rechnet 34–54. Vorschläge für die Roadmap dort; Fragen F11–F16
   in `status.md`.
5. Korrektur in `research/m0.md` (Rundlauf Befund 2): Text-Records wie `Polygons6` wurden beim
   Neukodieren nicht geprüft, Änderungen daran gehen beim Speichern verloren (L4).
6. Geändert: `planning/research/m0-luecken.md` (neu), `planning/research/m0.md`,
   `planning/roadmap.md`, `planning/status.md`, dieses Journal.
7. Committet (Branch `m0-gap-list`, per Fast-Forward nach `main`) und `main` nach GitHub gepusht.

**Nächster Schritt:** Björn bewertet die Lückenliste (F11–F16) und prüft F10/F14 in Altium;
M0 Punkt 8 (PySide6-Durchstich).

## 14.12.2026 – Claude Code, M0 Punkt 6 (STEP aus PcbLib)

1. 3D-Modelle der zwölf DA08_CPU-PcbLibs (in `Dropbox\_Entwicklung\Elektronik\Libraries`)
   aufgelistet: zehn davon enthalten eingebettete STEP-Modelle.
2. Aus `DA08_CPU_Rev10`, `Molex`, `629722000214` (USB-C) und `STM32H723ZGT6` alle 46 Modelle mit
   altium-monkey (`extract_embedded_models`) nach
   `C:\Users\bjoern.gaebel\CopperFox-work\m0-step\` geschrieben: alle beginnen mit
   `ISO-10303-21`, Altiums Prüfsumme (über die entpackten Bytes, als vorzeichenbehaftete 32 Bit
   gespeichert) stimmt bei 46/46.
3. Für das Laden fehlt OpenCascade: `cadquery-ocp` 8.0.1.1.0 (Apache-2.0) braucht `vtk` 9.6.2,
   zusammen rund 140 MB Download. Installation erst nach Björns Freigabe.
4. Nach Freigabe installiert (`cadquery-ocp` 8.0.1.1.0, `vtk` 9.6.2, `matplotlib` 3.11.2 und
   kleine Abhängigkeiten). Alle 46 Modelle mit OCP geladen (je höchstens 1,7 s).
5. `tools/step_pick.py` geschrieben: Netz je Fläche in VTK, Klick → Dreieck → B-Rep-Fläche →
   Bohrungsachse bzw. nächste Kante. Über alle 46 Modelle: Kante 46/46, Bohrungsachse 8/8
   sichtbare; 35 Modelle ohne Bohrung, 3 mit verdeckter oder winziger Bohrung.
6. Geändert: `tools/step_pick.py` (neu), `tools/README.md`, `planning/research/m0.md`,
   `planning/roadmap.md`, `planning/status.md`, `planning/ideas.md`, dieses Journal.
7. Committet (Branch `m0-step-pick`, per Fast-Forward nach `main`) und `main` nach GitHub
   gepusht.

**Nächster Schritt:** F10 (Björn); M0 Punkt 7 (Lückenliste).

## 14.12.2026 – Claude Code, M0 Punkt 5 (Gerber und Bohrdaten)

1. DA08_CPU hat keine Altium-Fertigungsdaten; Referenzen gesucht: `DA08_CPU_Probe` (Nutzen
   2 × 2 mit eingebetteter DA08_CPU, Ausgabe 12.12. 23:46) und `DA08_CPU_EtherCATConnectBoard`
   (Einzelplatine, Ausgabe in derselben Minute wie das Speichern). Kopien nur in
   `C:\Users\bjoern.gaebel\CopperFox-work\m0-fab\` (E8).
2. altium-monkey `fab().to_gerbers()` / `to_nc_drill()` erprobt; `tools/make_fab.py` dafür.
3. `tools/compare_gerber.py` geschrieben (eigener Gerber-/Excellon-Leser auf shapely, kein neues
   Paket; Lagen über X2-Dateifunktion gepaart); Selbsttest mit eingebauten Fehlern.
4. Ergebnis: EtherCAT-Platine 10/10 Lagen gleich, Bohrungen 186/186 und 18/18; Nutzen 13/17
   gleich, Bohrungen 1808/1808 und 66/66. Abweichungen erklärt: Innenlagen der eingebetteten
   Platine fehlen (Lagennamen verschieden; Gegenprobe mit der Einzelplatine an den vier Plätzen
   gleich), `.Layer_ID` nicht ersetzt, Datum im US-Format.
5. Geändert: `tools/make_fab.py`, `tools/compare_gerber.py` (neu), `tools/README.md`,
   `planning/research/m0.md`, `planning/roadmap.md`, `planning/status.md`, `planning/ideas.md`,
   dieses Journal.
6. Committet (Branch `m0-make-fab`, per Fast-Forward nach `main`) und `main` nach GitHub
   gepusht.

**Nächster Schritt:** F10 (Björn); M0 Punkt 6 (STEP aus PcbLib mit OpenCascade).

## 14.12.2026 – Claude Code, M0 Punkt 4 (Routing direkt ins PcbDoc)

1. `RouteOnPcb.pas` und `routing_kurz.txt`/`.log` von DA08_CPU gelesen.
2. Altium-Referenz gefunden: History-Zips des PcbDoc enthalten den jeweils ersetzten Stand;
   v40/v41 umrahmen den `routing_kurz`-Lauf (117 Bahnen), v43/v44 den `routing_vias`-Lauf
   (48 Bahnen, 39 Vias). Routing-Dateien mit DA08-Git (131cae7, 2eebaaf) abgeglichen. Kopien nur
   in `C:\Users\bjoern.gaebel\CopperFox-work\m0-route\` (E8).
3. `tools/apply_routing.py` geschrieben (wie RouteOnPcb: Löschzeilen zuerst, 0,2 mil Toleranz,
   Bahn mit kleinerem Ende zuerst wie Altium, Via-Vorgaben aus Altiums Vias) und
   `tools/compare_pcb.py` (Primitive je Familie, Felder, Ströme).
4. Korrekturen nach dem Vergleich: Via-Vorgaben (Lötstopp nach Regel, Thermal, Plane-Abstand);
   Workaround für altium-monkey-Fehler beim Speichern nach reinem Löschen (GUID-Tabelle).
5. Ergebnis: Bahnen byte-gleich mit Altium, Vias gleich bis auf ihre GUID, Kette kurz+vias gleich
   v44, Löschtest exakt v43. Offen: abgeleitete Daten → F10 neu.
6. Geändert: `tools/apply_routing.py`, `tools/compare_pcb.py` (neu), `tools/README.md`,
   `planning/research/m0.md`, `planning/roadmap.md`, `planning/status.md`, `planning/ideas.md`,
   dieses Journal.
7. Committet (Branch `m0-apply-routing`, per Fast-Forward nach `main`) und `main` nach GitHub
   gepusht.

**Nächster Schritt:** Björn prüft die PcbDocs in Altium (F10); M0 Punkt 5 (Gerber/Bohrdaten).

## 14.12.2026 – Claude Code, Abschluss M0 Punkt 3

1. Björn hat die mit `apply_job` geschriebenen Blätter in Altium geprüft: „Prüfung in Altium
   bestanden“ → F9 erledigt, M0 Punkt 3 abgehakt (status, roadmap, research/m0.md).

**Nächster Schritt:** M0 Punkt 4 (`routing_kurz.txt` direkt ins PcbDoc).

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
