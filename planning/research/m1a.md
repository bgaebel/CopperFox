# M1a – Vorlage ohne DelphiScripts: Analyse und erste Befehle

Stand 14.12.2026. Quellen: Workflow `m1a-understand` (8 Leser, ein Kritiker; Ausgaben in
`C:\Users\bjoern.gaebel\CopperFox-work\m1a-understand\`, Zusammenfassung `digest.txt`),
eigene Läufe in `C:\Users\bjoern.gaebel\CopperFox-work\m1a-cfx\`. Keine DA08-Daten im Repo.

## Die sieben DelphiScripts der Vorlage

| Skript | Eingabe (Python-Werkzeug der Vorlage) | `cfx`-Befehl (E16) | Stand |
| --- | --- | --- | --- |
| `PlaceFromNetlist.pas` | `job.txt` (`build_job.py`) | `cfx sch apply-job` | umgesetzt |
| `RouteOnPcb.pas` | `routing_*.txt` (`route_*.py`, `schritt.py`) | `cfx pcb route` | umgesetzt |
| `PlaceOnPcb.pas` | `placement.txt` | `cfx pcb place` | offen (Kern: Bauteil verschieben, L2/L4; Flip nach BOTTOM braucht L6-Flip-Map) |
| `FraesKontur.pas` | `<Board>_fraeskontur.txt` | `cfx pcb millpath` | umgesetzt |
| `GndFlaechen.pas` | – (GND-Pour auf 4 Lagen) | `cfx pcb pour-gnd` | offen (größter Block: L1, L4, L29, L30, L35) |
| `CreateLibParts.pas` | `parts_job.txt`, `modul_job.txt` | `cfx lib create-parts` | umgesetzt (Libraries als zweiter Schreib-Ordner, E19) |
| `NormalizeLibParams.pas` | `libparams_job.txt` | `cfx lib normalize` | umgesetzt (Abweichungen E21) |

Dazu `cfx altium check` (Prüfschleife in Altium, L12), `cfx doctor` und `cfx mcp` (L10).

## Befunde der Analyse, die die Umsetzung bestimmen

1. **Logs und Dateizeiten:** Kein Werkzeug der Vorlage liest den Inhalt der Logs; `schritt.py`
   liest nur Dateizeiten („geladen“ = Log neuer als die Routing-Datei und PcbDoc nicht älter als
   das Log). `cfx` schreibt deshalb Logs auf Englisch, aber immer vor dem Altium-Dokument, und
   der Schreibschutz lässt die Dateizeiten in Schreibreihenfolge steigen.
2. **altium-monkey-Interna:** Sobald der Builder übernommen ist, bleiben Änderungen an
   Records beim Speichern erhalten (Digest-Vergleich), auch für Components6 und Polygons6.
   Löschen gibt es nur über interne Wege (L1). Alles davon liegt in `copperfox/io/pcb.py` (L14).
3. **Toleranzen je Skript verschieden:** RouteOnPcb 2000 interne Einheiten (0,2 mil),
   PlaceOnPcb-KEEPOUT und FraesKontur 100 (0,01 mil); nicht vereinheitlichen.
4. **Altium läuft im Alltag:** Der Schreibschutz lehnt ab, solange `X2.EXE` läuft;
   `--allow-altium` erlaubt es; das Dokument darf dann in Altium nicht offen sein. Ob Altium
   eine von außen geänderte offene Datei erkennt, ist ungeprüft.
5. **Noch nicht abgedeckt:** Schreiber der Vorlage selbst (`build_job.py` kopiert Leerblätter,
   `pcb_vorlagen.py` ändert Board6) laufen ohne Schreibschutz; es gibt kein `cfx undo` (nur den
   Snapshot); keine Altium-Referenz für Flip nach BOTTOM, zurückgeschriebenen Pour, ADD in
   `Parts.*` – das braucht die Prüfschleife (L12).
6. **Prüfschleife (L12):** Altium Designer Develop 26.12.2.8, `C:\Program Files\Altium\ADDevelop\X2.EXE`;
   Server-Befehle `ScriptingSystem:RunScriptFile`, `WorkspaceManager:Compile`,
   `PCB:DesignRuleCheck`, `Client:QuitFromEDAClient`. Vorgeschlagener Aufruf (ungetestet):
   `X2.EXE -RScriptingSystem:RunScriptFile(FileName=<cfx_check.pas>|ProcName=CfxCheck)`.
   Erster Versuch nur mit Björn (Anmeldung, eine Instanz, Dialoge).

## Ergebnis `cfx pcb route` (14.12.2026)

Portiert aus `tools/apply_routing.py` (M0, byte-gleich mit Altium). Neu: an Ort und Stelle
hinter dem Schreibschutz, Startprüfungen wie RouteOnPcb (Name `routing_*`, Ordner des PcbDoc,
nicht älter als das PcbDoc; `--force`), PcbDoc wird im Ordner gefunden, wenn es genau eines
gibt, `<routing>.log` daneben, leeres Netzfeld = ohne Netz ohne Fehler, unbekannte Lage → TOP
mit Fehlermeldung. Exit 0 ohne, 1 mit Zeilenfehlern, 2 bei abgelehnter Eingabe, 3 bei
Ablehnung durch den Schreibschutz.

Test gegen die History von DA08_CPU (`tests/test_pcb_route.py`, mit `CFX_TESTDATA`):
`routing_kurz.txt` auf v40 → Bahnen wie v41; `routing_vias.txt` auf v43 → Bahnen und Vias wie
v44 (Lage, Koordinaten, Breite, Durchmesser, Bohrung, Netz).

## Ergebnis `cfx sch apply-job` (14.12.2026)

Portiert aus `tools/apply_job.py` (M0, F9 bestanden). Neu: Blätter an Ort und Stelle unter dem
Namen aus der Job-Datei, `job.log` neben der Job-Datei, ein schon gefülltes Blatt wird
abgelehnt (wie in der Vorlage beschrieben würde sonst alles doppelt gesetzt; `--blank` oder
`--force`). Ein Fehler in einem Blatt verhindert das Schreiben der anderen nicht.

- **Harness-Fehler des M0-Werkzeugs behoben:** altium-monkey nimmt Type Label und Entries nur
  vor dem Einfügen des Connectors an; der Connector wird jetzt nach seinen HENTRY-Zeilen
  eingefügt (wie `FlushHarn` im Skript). DA08_CPU_Probe: vorher 32 Fehler, Connectors ohne
  Entries; jetzt 0 Fehler, Harness Connector, Entries, Types und Signal Harness gleich wie in
  Altiums Blättern (`tools/compare_sheets.py`), nachdem Schrift und Farbe der Entries
  (Systemschrift, 7354880) und die Linienbreite des Signal Harness (klein) übernommen sind.
- **DA08_CPU:** Netzliste und Objekte gleich wie mit dem M0-Werkzeug (164 Netze, 93 Bauteile).
- Nicht geändert (L8, M1b): automatische Junctions, Autoposition von Designator/Comment,
  Blattnummern; IntLib-Bauteile werden noch nicht gefunden.

## Ergebnis `cfx pcb millpath` (14.12.2026)

Ersetzt `FraesKontur.pas`, nur mit öffentlicher API von altium-monkey (`add_track`, `add_arc` auf
`PcbLayerRef.mechanical(n)`). Lage aus der `LAGE`-Zeile oder `--layer` (1..32 wie im Skript),
„schon da“ mit 100 internen Einheiten (0,01 mil) und 0,01° wie im Skript, Bahnbreite nicht
verglichen. Mechanical 17 und höher teilen sich in altium-monkey eine alte Lagen-Nummer (72);
verglichen wird deshalb über die v7-Lagen-ID. Abweichung vom Skript: Statt der Rückfrage
„auf der Lage liegen schon Objekte“ lehnt `cfx` ab, wenn die Lage andere Objekte als diese
Kontur trägt (`--force` setzt trotzdem) – vermutlich die falsche Lage.

Probe mit `fraeskontur.py` der Vorlage (Kopie von DA08_CPU, 4 Stege → 16 Bahnen, 4 Bögen auf
Mechanical 6; eingebauter Test-Umriss → 15 Bahnen, 11 Bögen auf Mechanical 20): Bahnen und
Bögen nach dem Wiederlesen exakt wie in der Textdatei, zweiter Lauf setzt nichts. Eine
Altium-Referenz gibt es nicht (kein FraesKontur-Lauf in der DA08-History); offen für die
Prüfschleife (F21).

## Ergebnis `cfx lib create-parts` (15.12.2026)

Ersetzt `CreateLibParts.pas` (`lib/create_parts.py`, Befehl in `commands/lib.py`, Regeln E19).
Vergleich Feld für Feld mit `tools/compare_lib.py` (alle öffentlichen Felder jedes Pads, jeder
Bahn, jedes Körpers, Pins, Rechtecks, Parameters …; Kopien in
`C:\Users\bjoern.gaebel\CopperFox-work\m1a-cfx\lib\`):

| Auftrag | Altium-Referenz | Ergebnis |
| --- | --- | --- |
| DA08_CPU `parts_job.txt` (neue Libraries) | `Libraries\Connectors\SWD_TC2030-CTX` (04.12.) | Footprint gleich; Symbol gleich bis auf die bekannten Punkte unten |
| AnalogBoard- und BridgeExcitation-`modul_job.txt` als ADD auf `Parts.~(2).PcbLib` | heutige `Parts.PcbLib` (13.12., 21:43) | die 9 vorhandenen Footprints unverändert; neue Footprints gleich bis auf Masken-Modus und eine Körperhöhe; Modell-Records (Drehung, DZ, Prüfsumme) und Footprint-Katalog (`ComponentParamsTOC`) gleich |
| dieselben als ADD auf `Parts.SchLib` ohne die beiden Symbole | heutige `Parts.SchLib` | übrige 9 Symbole unverändert; neue Symbole inhaltlich gleich, Komponenten-Record und `CompDescr` im FileHeader gleich |
| Probe-`modul_job.txt` (DA08_CPU_Rev20, 8 Körper) als neue Library | `Parts.~(1).PcbLib` (History) | Footprint in allen Feldern gleich, auch Umrisse, Höhen, Abstand der Körper |

Nachgebaut, weil der genaue Vergleich es zeigte (der Prototyp der Analyse rundete auf 1 µm und
sah es nicht): Pad-Vorgaben von Altium (Plane-Abstand 20 mil, Relief 20/10/10 mil,
Anschlussart 0), Bahnen mit dem kleineren Endpunkt zuerst, Designator und Comment in Dunkelblau
mit Besitzer-Teil −1, Pins mit „IsNotAccesible“, laufender `IndexInSheet` der Symbol-Objekte,
unterstrichene Schrift für Parameter, deren Wert ein Link ist (so in 68 von 80 Fällen in den
Libraries; Altium macht Links automatisch zu Hyperlinks), Linien in Strichstärke „Small“ wie
im Skript, HEIGHT mit vier Nachkommastellen.

3D-Körper: Altium bemisst einen Körper nach den Volumenkörpern (Solids) des STEP-Modells –
Umriss = achsparalleler Quader der gedrehten Solids, Abstand = tiefster, Höhe = höchster
Punkt; lose Kurven im Modell zählen nicht. Mit OpenCascade so nachgerechnet stimmen alle 19
Körper der Modul-Aufträge auf 0,0001 mil (eine Höhe 0,25 mil anders, s. u.). altium-monkey
schätzt mit den losen Kurven und kam bei den Steckern 787880614/787882014 (enthalten eine
Skizze aus 84 freien Kanten) 16 mil je Seite zu breit heraus. `io/step.py` nimmt darum
OpenCascade (Extra `step`), sonst altium-monkeys Schätzung.

Unabhängige Prüfung (Workflow `m1a-lib-review`, 15.12.2026, je Bereich ein Gegenprüfer):
15 Befunde bestätigt, 3 widerlegt, alle bestätigten behoben und mit Tests abgedeckt:
- ADD auf eine im selben Auftrag schon angelegte Library übernahm die ADD-Regel nicht (Teil
  doppelt, Block verloren); ein misslungenes Speichern ließ den Block offen.
- Nicht lesbare STEP-Dateien wurden ohne Fehler mit Höhe 0 eingebettet, eine BODY-Zeile mit
  fehlender Zahl ließ ein Modell ohne Körper zurück; jetzt Fehler und nichts eingefügt (wie
  das Skript: „STEP nicht gelesen“).
- Modell-Records ohne Drehung/DZ (Altium schreibt sie über `M.SetState`), Körper mit
  Identifier statt leer, Komponenten-Record ohne `PartIDLocked`/`AllPinCount`/Farben,
  FileHeader ohne `CompDescr`, Footprint-Katalog mit einem Längenfeld je Eintrag statt einem
  Block – alles jetzt wie Altium (`io/pcb.py`, `io/sch.py`).
- ADD auf eine abgeschnittene oder falsche Library (z. B. halb synchronisierte Dropbox-Kopie)
  ersetzte sie durch eine leere mit nur den neuen Teilen, Exit 0; jetzt Fehler, Datei bleibt.
- Dieselbe Library über zwei Schreibweisen (`\\?\`, UNC) brach „alles oder nichts“; jetzt eine
  Library, und der Schreibschutz lehnt zwei Ziele ab, die dieselbe Datei sind.
- Dateifehler beim Bereitstellen (Ordner nicht anlegbar) endeten mit Traceback; jetzt Exit 3
  mit Meldung, nichts geschrieben. `--out` mit Namen, die sich nur in Groß-/Kleinschreibung
  unterscheiden, verlor eine Library; jetzt abgelehnt.
Gegenprüfung der Behebungen (Workflow `m1a-lib-fix-verify`, drei Prüfer): 14 der 15
Befunde behoben bestätigt; S1 und S4 nur teilweise. Dazu 9 neue Befunde, alle behoben:
- Kleine Libraries mit abgeschnittenem Ende (z. B. `Handrad_Controller.PcbLib` auf 90 %) ließen
  sich lesen – altium-monkey liefert dann kürzere Ströme ohne Fehler, ein Footprint hatte 33
  statt 50 Pads. Jetzt wird jeder Strom gegen seine Länge im Verzeichnis geprüft und die Zahl
  der Footprints/Symbole gegen Katalog bzw. `CompCount`; gilt auch für SchLibs. Alle 259
  echten Libraries unter `Libraries` und DA08 gelten weiter als lesbar, alle abgeschnittenen
  Kopien von `Parts.*` und `Handrad_Controller.PcbLib` (30–99,9 %) werden abgelehnt, außer
  `Parts.SchLib` mit 124 fehlenden Bytes – dort fehlt nichts (gleiche Symbole und Records).
- Ein Block ohne LIBEND („not saved“) wirkte trotzdem: ein späteres ADD speicherte ihn mit,
  oder ein neuer Block galt als „file already exists“; ein halbes Symbol verdrängte das
  vollständige. Jetzt vergisst `cfx` den verworfenen Block; ein späteres LIB sieht die Datei
  so, wie sie zuletzt gespeichert wurde.
- Zwei gleiche Footprint-Namen in einer neuen Library verloren die ganze Library (Fehler beim
  Speichern); doppelte Symbole und Symbolnamen über 31 Zeichen erzeugten Folgefehler. Jetzt
  eine Fehlerzeile, der Rest wird gespeichert. Lange Symbolnamen kann altium-monkey nicht
  schreiben (Altium schon, über SectionKeys) – Lücke, bei Bedarf nachrüsten.
- `\\?\`- und UNC-Schreibweisen einer neuen Library in einem neuen Ordner; `--out` in einen
  nicht anlegbaren Ordner (jetzt Exit 2 statt Traceback, alle Befehle).
- Neue SchLibs mit Blattgröße 18000 wie Altium (altium-monkey: 20000); der Footprint-Katalog
  wird jetzt auch in Altiums Form gelesen (für spätere Umbenennungen).
Widerlegt: `--out` überschreibt Dateien im Kopie-Ordner (so gewollt, mit Sicherung);
relative Pfade im Auftrag (die .pas löste sie genauso auf); Identifier als Kennzeichen (wie F4,
trotzdem angeglichen).

Bekannte Rest-Abweichungen (kosmetisch, L13): versteckte Parameter ohne `IndexInSheet`/
`OwnerPartId` (altium-monkey berechnet die Felder beim Speichern selbst); bei Symbolen mit
mehreren Teilen speichert Altium die Objekte von Teil 1 zuletzt; Körperhöhe des Modells
`DA08_BridgeExcitation.step` 0,25 mil (6 µm) anders; Altium hat bei Rev40 an der
Implementierung selbst einen Datafile-Verweis ergänzt (bei Rev20 nicht – das Skript löscht
ihn); Reihenfolge der Felder im SchLib-FileHeader (`LibRef`, `PartCount`, `CompDescr` statt
`LibRef`, `CompDescr`, `PartCount`).

Masken-Modus der Pads: In der neu angelegten SWD-Library schreibt Altium Lötstopp und Paste
im Regel-Modus (1), wie `cfx`. Bei den Modul-Footprints steht heute 0: Rev20 hatte beim
Anlegen Lötstopp 0/Paste 1, danach hat Altium bei allen 140 Pads die Paste auf 0 gesetzt (ohne
Auftrag); Rev40 kam mit 0/0. Das hängt offenbar an Altium-Voreinstellungen oder Handarbeit –
offene Frage F23.

## Ergebnis `cfx lib normalize` (15.12.2026)

Ersetzt `NormalizeLibParams.pas` (`lib/normalize.py`, Befehl in `commands/lib.py`, Regeln E21).
Referenzen: `normalize_libs.py` sichert vor jedem Lauf alle SchLibs/SchDocs des Auftrags mit
Auftrag und Protokoll in `Libraries\History\Stueckliste_<Datum>\` (Blätter unter
`Blaetter\<Projekt>\`). Der Stand nach Altiums Lauf ist die Sicherung des nächsten Laufs, Altiums
eigene History (`<Projekt>\History\*.Zip`), ein Git-Stand oder die heutige Datei; 214 Paare,
von Workflow `m1a-normalize-understand` geprüft (Ablage
`C:\Users\bjoern.gaebel\CopperFox-work\m1a-normalize\refs\`). Alle zehn Aufträge laufen mit
`cfx` ohne Fehlerzeile; Vergleich je Stream und Record, UniqueID ausgenommen
(`...\m1a-normalize\cfx\run_refs.py`, `classify.py`):

| Auftrag | Inhalt (Zeilen laut `cfx\job_kinds.py`) | Ergebnis gegen Altium (gleiche Dateien) |
| --- | --- | --- |
| 02.12. 23:30 | SET/DEL in 2 Libraries | 2 von 2 |
| 02.12. 23:34 | SET/DEL in 118 Libraries, 408 Symbole (KMP allein 80) | 53 von 117, Rest s. u. |
| 03.12. 00:50 | FPLOCAL in 57 Libraries (36 gespeichert) | 31 von 36 |
| 03.12. 08:22 | CMPLOCAL in 58 Libraries, INST auf 3 Blättern (Controller mit mehrteiligem U200) | 5 von 41: die 3 Blätter; Libraries gleich bis auf spätere Altium-Speicherungen |
| 03.12. 09:07 | INST auf 1 Blatt | 1 von 1 (Altiums eigene History) |
| 03.12. 09:25, 09:33 | DES/SET auf 3 Blättern | 3 von 3; 2 von 3 (eine Junction ohne Lage, die Altium beim Speichern verwirft) |
| 07.12. 10:19 | DES/CMPLOCAL auf 4 Blättern, SET in 1 Library | Blätter ohne Referenz (Sicherung fehlt); Library nur in Model-Feldern anders |
| 07.12. 11:05 | DES/SET auf 1 Blatt | 1 von 1 |
| 15.12. 00:21 | CMPLOCAL+FPLOCAL+SET+DEL in 8 Libraries | 8 von 8 |

Zusammen 106 von 213 Dateien mit Referenz Byte für Byte gleich (UniqueID ausgenommen). In den
107 übrigen Dateien stehen 738 Symbol-Streams (alle Streams dieser Dateien, auch Symbole, die
der Auftrag nicht nennt; `cfx\classify.py`): 617 gleich; 77 nur in Model-Feldern anders, die
Altium bei späterem Speichern ergänzt hat (DatafileCount/ModelDatafileEntity0/…Kind0 nach
FPLOCAL – bei den Paaren direkt nach dem Lauf, 00:21 und 00:50→08:22, schreibt auch Altium sie
nicht –, IsCurrent in heutigen Dateien); 23 in alten Libraries mit Feldnamen in Großbuchstaben,
die Altium beim Speichern ganz neu schreibt (L13); 21 nur in der Reihenfolge der Objekte. Von
diesen 21 sind 16 mehrteilige Symbole, die der Editor beim Öffnen zeigt (23:34; Altium setzt
neue Parameter dort hinter die Objekte eines Teils), und 5 Symbole, in denen Altium die
vorhandenen Parameter vor die Grafik gezogen hat: 23:34 UJ20-C-H-G-MSMT-4B-P16-TR in
DA08_CPU_Rev10 (dort wurde es auch zum ersten Symbol im FileHeader, `LibRef0`) und 00:50 die
`LibRef0`-Symbole DSUB25, Common Cathode, Nucleo-G431KB-Arduino und noch einmal UJ20 – keines
davon nennt der Auftrag 00:50. Vermutlich ordnet Altium beim Speichern das gerade offene
Symbol neu; eine Regel lässt sich aus den Daten nicht sicher ableiten (ein Speichern von Hand
zwischen den Läufen ist nicht ausgeschlossen). `cfx` ordnet vorhandene Objekte nie um –
bekannte Abweichung, nur Reihenfolge.

Platz neuer Parameter (aus 401 Fällen abgeleitet): Im Symbol, das Altiums Editor beim Öffnen
der Library zeigt – das erste in natürlicher Sortierung (Ziffernfolgen nach Zahlenwert:
„24AA0x“ vor „24AA02“, „74LVC1G79“ vor „18650“) – hinter den letzten gewöhnlichen Parameter,
ohne Parameter direkt hinter den Komponenten-Record; in jedem anderen Symbol ans Ende vor
Designator, Comment und Model-Liste. Welches Symbol vorher per COMP gewählt war, spielt keine
Rolle. Die Regel „erster COMP-Block“ aus der Analyse traf nur bei Libraries mit einem Symbol.

Nachgebaut wie Altium: SET auf einen Parameter ohne Text schreibt `Text` vor `Name`; neuer
Parameter versteckt, Farbe 8388608, FontID 1, OwnerPartId −1, ohne Location; CMPLOCAL in
SchLibs löscht die sechs Vault-GUIDs aus dem Komponenten-Record und setzt
`SourceLibraryName`; FPLOCAL legt jedes PCB-Model neu an (Name, Beschreibung, Pin-Map, ohne
Datafile- und Vault-Felder), bei mehrteiligen Bauteilen auf Blättern nur am ersten Teil, das
die Models trägt; FileHeader `MinorVersion=9` vor dem Speichern einer SchLib. Neue Parameter
auf Blättern (SET ohne vorhandenen Parameter) kommen in keinem Referenzlauf vor: Lage des
Bauteils, versteckt, hinter dem letzten gewöhnlichen Parameter – nicht gegen Altium geprüft.

Unterwegs in der Anpassungsschicht behoben: ein neues erstes Objekt eines Symbols landete
am Ende (Reihenfolge-Patch in `io/sch.py`); ein Record ohne `IndexInSheet` (das bisher erste
Objekt), vor das etwas eingefügt wird, bekam den Schlüssel ans Ende statt hinter
`IsNotAccesible` (so schreibt Altium ihn in SchLibs und auf Blättern; nach der Korrektur ist
ISO6762DWR aus dem Lauf 23:34 gleich, der Auftrag hat 53 statt 50 gleiche Dateien). Das
betrifft auch neue Model-Records von `cfx lib create-parts` (altium-monkey baut sie aus einem
Record): `IndexInSheet=-1` steht jetzt direkt hinter `RECORD`, näher an Altium
(`RECORD=45|OwnerIndex=…|IndexInSheet=-1|…`); der Vergleich mit Altiums SWD-Library bleibt
gleich.

Auf Blättern ist der `IndexInSheet` jedes Objekts eines platzierten Bauteils seine Position
unter den Objekten des Bauteils: 11 566 Objekte auf den 28 heutigen DA08-Blättern (719
Bauteil-Records), keine Ausnahme; ohne Pins und Model-Listen (tragen den Schlüssel nie) und
Designator/Comment (−1); `cfx\index_scan.py`. Ein neuer Parameter bekommt darum seine
Position, die Objekte dahinter rücken um eins auf. Gewöhnliche Parameter stehen auf allen
Altium-Blättern vor Designator, Comment und Model-Liste, meist vor oder hinter der Grafik;
`cfx` setzt einen neuen hinter den letzten gewöhnlichen Parameter, ohne Parameter vor
Designator, Comment und Model-Liste. Wohin Altium einen später ergänzten Parameter setzt,
zeigen die Blätter nicht (kein Referenzlauf mit neuem Blatt-Parameter). Neue Parameter heißen wie im Auftrag, auch „Description“ oder „Designator“:
das Skript suchte nur unter den Parametern, Beschreibung und Designator des Bauteils bleiben
unverändert (altium-monkeys `add_parameter` hätte sie überschrieben).

## Unabhängige Prüfung `cfx lib normalize` (15.12.2026)

Workflow `m1a-normalize-review` (Treue zur .pas, Schreibsicherheit, Format gegen Altium; je ein
Gegenprüfer; Reproduktionen in `C:\Users\bjoern.gaebel\CopperFox-work\m1a-normalize\review\`).
11 Befunde, 8 bestätigt, 3 widerlegt (Doku-Lücke, schon in E21; beschädigter SchDoc-FileHeader
mit Nullen mitten im Stream: altium-monkey behält die ungelesenen Bytes, `cfx` verliert nichts –
als Idee notiert). Behoben, mit Tests:

- SET auf Blättern mit „Description“ oder „Designator“ änderte die Bauteil-Beschreibung bzw.
  den Designator statt einen Parameter anzulegen (mittel; Parameter jetzt selbst gebaut).
- Neuer Parameter auf einem Bauteil ohne Parameter: falscher `IndexInSheet`, das alte erste
  Objekt rückte nicht auf (Nummerierung nach Position, s. o.).
- `IndexInSheet` eines Records, der keinen hatte, am Ende statt hinter `IsNotAccesible`.
- Ausgabe auf eine cp1252-Konsole (Pipe) brach bei Zeichen wie „Ω“ ab, bevor etwas geschrieben
  wurde (auch das Protokoll nicht); jetzt Ersatzzeichen, für alle Befehle.
- Ein relatives `--out ..\Kopie` aus dem Auftragsordner galt fälschlich als „im Quellordner“.
- Ein Auftrag namens `*.log` wurde von seinem eigenen Protokoll überschrieben; jetzt Ablehnung
  (Exit 2), auch bei `cfx lib create-parts` und `cfx sch apply-job`.
- Reihenfolge-Abweichungen in `LibRef0`-Symbolen (s. o.): Beschreibung berichtigt.

Gegenprüfung `m1a-normalize-recheck` (Ablage `...\m1a-normalize\recheck\`): alle Korrekturen
bestätigt; neu gefunden und behoben:

- `--out` in den Ordner einer Library, die der Auftrag nennt, aber nicht ändert (normalize)
  oder überspringt (create-parts, Datei schon da), wurde angenommen – eine geänderte gleichnamige
  Library aus einem anderen Ordner hätte sie ersetzt (mittel). Jetzt zählt der Ordner jeder
  genannten Datei als Quelle.
- `cfx pcb route`/`millpath`: eine Eingabe als NTFS-Datenstrom (`routing_x.log:job`) bekam das
  Protokoll `routing_x.log` und zerstörte die Wirtsdatei; ein Name mit Punkt am Ende bekam ein
  Protokoll unter falschem Namen. Gemeinsame Eingabeprüfung für alle Befehle
  (`commands/_output.check_input`).
- Ein abgelehnter Lauf (Altium läuft, Exit 3) meldete auf der Konsole schon „saved“. Das
  Protokoll erscheint jetzt erst nach dem Schreiben (normalize, create-parts, apply-job).
- Groß-/Kleinschreibung wie `UpperCase` im Skript nur für a–z („Maße“ ≠ „MASSE“).
- Doku: Tabelle der Aufträge (Befehle je Lauf), Zählung der Symbol-Streams, Liste der
  `LibRef0`-Fälle und Begründung der Parameter-Lage auf Blättern berichtigt.

## Unabhängige Prüfung (14.12.2026)

Workflows `m1a-review` (3 Prüfer, je ein Gegenprüfer) und `m1a-recheck` (3 Prüfer);
Reproduktionen in `C:\Users\bjoern.gaebel\CopperFox-work\m1a-review\` und `...\m1a-recheck\`.
Erste Runde 20 Befunde (18 bestätigt, 2 widerlegt: Dropbox-Pfad außerhalb von Dropbox, Job ohne
DOC – beides wie im .pas), zweite Runde 13 Randfälle. Alle bestätigten Befunde sind behoben und
mit Tests abgesichert; die Schreibregeln stehen in E18. Wichtigste Punkte:

- Schreiben „alles oder nichts“ mit Rückbau; Meldung nennt Dateien, die nicht zurückgingen.
- Git-Snapshot nur für verfolgte Dateien, die sich vom HEAD unterscheiden (Blob-Vergleich),
  Rest als Kopie in `.cfx/backup/` (ignoriert sich selbst; seit 15.12. `.cfx/History/`, E20). Vorher wurde bei jedem Lauf in
  einem Git-Projekt das ganze PcbDoc als unversionierte Datei kopiert, weil die Logs
  (`*.log`, ignoriert) als nicht verfolgt galten.
- `--out` nur für eine Kopie anderswo, Alias-sicher; schreibt ebenfalls atomar.
- Unklarer Altium-Zustand (Prozessliste scheitert) = Ablehnung.
