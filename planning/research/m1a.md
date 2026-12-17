# M1a – Vorlage ohne DelphiScripts: Analyse und erste Befehle

Stand 14.12.2026. Quellen: Workflow `m1a-understand` (8 Leser, ein Kritiker; Ausgaben in
`C:\Users\bjoern.gaebel\CopperFox-work\m1a-understand\`, Zusammenfassung `digest.txt`),
eigene Läufe in `C:\Users\bjoern.gaebel\CopperFox-work\m1a-cfx\`. Keine DA08-Daten im Repo.

## Die sieben DelphiScripts der Vorlage

| Skript | Eingabe (Python-Werkzeug der Vorlage) | `cfx`-Befehl (E16) | Stand |
| --- | --- | --- | --- |
| `PlaceFromNetlist.pas` | `job.txt` (`build_job.py`) | `cfx sch apply-job` | umgesetzt |
| `RouteOnPcb.pas` | `routing_*.txt` (`route_*.py`, `schritt.py`) | `cfx pcb route` | umgesetzt |
| `PlaceOnPcb.pas` | `placement.txt` | `cfx pcb place` | umgesetzt (Regeln E22) |
| `FraesKontur.pas` | `<Board>_fraeskontur.txt` | `cfx pcb millpath` | umgesetzt |
| `GndFlaechen.pas` | – (GND-Pour auf 4 Lagen) | `cfx pcb pour-gnd` | offen (größter Block: L1, L4, L29, L30, L35) |
| `CreateLibParts.pas` | `parts_job.txt`, `modul_job.txt` | `cfx lib create-parts` | umgesetzt (Libraries als zweiter Schreib-Ordner, E19) |
| `NormalizeLibParams.pas` | `libparams_job.txt` | `cfx lib normalize` | umgesetzt (Abweichungen E21) |

Dazu `cfx doctor` und `cfx mcp` (L10); die Prüfschleife in Altium (L12) wird ein
Entwicklerwerkzeug unter `tools/`, kein `cfx`-Befehl (E23).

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

## Ergebnis `cfx pcb place` (15.12.2026)

Ersetzt `PlaceOnPcb.pas` (`pcb/place.py` für PLACE/KEEPOUT und Protokoll, `pcb/pose.py` für das
Verschieben, Drehen und Spiegeln eines Bauteils mit allen Kindern, Befehl in
`commands/pcb.py`, Regeln E22). Schließt L2 und für `Components6`/`Classes6` den Teil von L4,
den `place` braucht. Referenzen: 16 PlaceOnPcb-Läufe den Ständen in Altiums History
zugeordnet (Workflow `m1a-place-understand`, Ablage
`C:\Users\bjoern.gaebel\CopperFox-work\m1a-place\ref-pairs\pairs.tsv`); die Aufträge stehen im
Git von DA08_CPU, die Protokolle nicht. Vergleich je Bauteil und Kind-Familie
(`...\m1a-place\cfx\check_pairs.py`, Stand nach den Korrekturen `summary_v2.txt`):

| Paar | Stände | Auftrag | Inhalt | Ergebnis gegen Altium |
| --- | --- | --- | --- | --- |
| P1 | DA08_CPU ~(5)→~(6) | `7dfc00a:feste_teile.txt` | 7 Bauteile auf die Unterseite, gedreht, gesperrt | gleich; Altium setzt sichtbare Designatoren gedrehter Teile neu und ändert 4 Texte unbewegter Teile |
| P4 | ~(12)→~(13) | `6aaf5b7:placement.txt` | 85 Zeilen, 4 Keep-out-Bahnen | gleich bis auf D301 (von Hand nachgeschoben) |
| P5 | ~(13)→~(14) | `c87dee3:placement.txt` | Keep-outs schon da | Altium setzte 2 doppelte Keep-outs (alte Prüfung nur in einer Richtung), `cfx` keine |
| P6 | ~(14)→~(15) | `984543c:placement.txt` | 84 bewegt, 42 gedreht | gleich bis auf ±2 Einheiten an einem `.Designator`-Sondertext |
| P7 | ~(24)→~(25) | `1d5fb7f:feste_teile.txt` | gesperrte Teile unten verschoben | gleich, Protokoll 9/9 Zeilen gleich |
| P8 | ~(25)→~(26) | `cc0e048:placement.txt` | 68 bewegt | gleich bis auf einen versteckten Comment, den Altium neu berechnet |
| P10–P12 | ~(31)→~(34) | `2d31e23`, `a944c04`, `0d11820` | Sperren, Entsperren ohne FEST, 19 bewegt | gleich; P12 Protokoll 70/70 Zeilen gleich |
| P13 | Probe ~(4)→~(5) | `1d5fb7f:feste_teile.txt` | 7 Bauteile von außerhalb der Platine auf die Unterseite | gleich, Classes6 Byte für Byte |
| P14 | Probe ~(5)→~(6) | `0d11820:placement.txt` | 64 bewegt | gleich bis auf ±2 Einheiten an einem Sondertext; Classes6 Byte für Byte |
| P16 | Probe ~(72)→~(73) | `placement.txt` der Probe | 15 bewegt | gleich, Protokoll 84/84 Zeilen gleich |

P2, P3, P9 und P15 mischen einen Lauf mit Änderungen von Hand und taugen nicht als Referenz.
„Gleich“ heißt: Lage, Drehung, Seite und Sperre jedes Bauteils, alle Pads, Bahnen, Bögen,
Fills, freien Texte (Ankerpunkt), Körper und Regionen, die Keep-out-Bahnen, die eingebauten
Klassen und die Liste der eingebetteten Models. Bei gedrehten Teilen setzt Altium sichtbare
Designatoren und Comments mit Autoposition selbst neu; `cfx` lässt bei Autoposition den Versatz
zum Bauteil und meldet sichtbare Texte im Protokoll (Zeile „visible designator or comment …“).
Manuell platzierte Designatoren und Comments (ohne Schlüssel NAMEAUTOPOSITION bzw.
COMMENTAUTOPOSITION) dreht Altium starr mit dem Bauteil; das tut `cfx` seit der
Abschlussprüfung auch (siehe unten). Sieben der Läufe stehen als
Regressionstest in `tests/test_pcb_place.py` (Toleranz 0; Classes6 Byte für Byte).

Regeln, die die Daten zeigen (Einzelheiten im Docstring von `pose.py`):

- Punkt: zurück in Footprint-Lage, dann neue Lage (auf der Unterseite y gespiegelt, dann
  gegen den Uhrzeigersinn gedreht, dann verschoben). Pad-Winkel a' = θa + s_a·s_b(a − θb).
  Bahnen stehen mit dem kleineren Endpunkt zuerst. Bögen tauschen beim Spiegeln Anfang und
  Ende.
- Freie Texte auf der Unterseite: 180 + θ − lokaler Winkel, Spiegel-Merker wechselt.
  Designator und Comment mit Autoposition behalten ihren Versatz, beim Spiegeln mit
  negiertem x; manuell platzierte drehen starr mit wie freie Texte.
- Körper: Umriss beim Spiegeln umgedreht (ein geschlossener bleibt geschlossen),
  `MODEL.3D.ROTZ` lokal = z − s_b·θb, `TEXTUREROTATION` dreht mit, `BODYPROJECTION` wechselt.
- Regionen (Regions6 und ShapeBasedRegions6) behalten beim Spiegeln die Reihenfolge ihrer
  Ecken; Bogendaten bleiben an ihrer Ecke, Anfang und Ende getauscht. Belegt durch Altiums
  Spiegeln von Hand des Logos N1 (DA08_PowerSupply ~(21)→~(22)): ShapeBasedRegions6 aller 6
  Regionen exakt gleich, Regions6 höchstens 2,2 Einheiten daneben (Altium zerlegt diese Kopie
  beim Speichern neu in Strecken, zwei Regionen haben dadurch 1–2 Ecken mehr oder weniger).
  Die erste Fassung hatte Regionen wie Körper umgedreht – falsch.
- Mechanik-Lagen: gepaarte Lagen (DA08_CPU 7↔23, 8↔21, 9↔20, 16↔24, 11↔10, 17↔18) über die
  v7-Kennung; das alte Lagen-Byte ist 56 + n für Mechanical 1–16 und 72 für alle ab 17 (alle
  259 Altium-Objekte auf Mechanical 17+ haben 72).
- Klassen Top/Bottom Side und Inside/Outside Board Components: Altium listet die Mitglieder
  in der Reihenfolge der Bauteile und schreibt die Schlüssel an ihrer alten Stelle neu (vor
  `SELECTED=`, wenn die Klasse leer war), ohne `MEMBERCOUNT` zu ergänzen; unberührte Records
  behalten ihre Bytes, jeder Record endet mit NUL. „Inside“ heißt: Bezugspunkt im
  Platinenumriss.
- Models-Liste: ein Eintrag je (Model, ROTX, ROTY, ROTZ mit 3 Stellen, DZ) eines eingebetteten
  Model-Körpers, in der Reihenfolge der ersten Verwendung in ComponentBodies6; nicht mehr
  benutzte Einträge fallen weg (493 von 493 DA08-Ständen). Altium ordnet ComponentBodies6
  beim Verschieben aber selbst um (in 54 von 124 Paaren, auch bei reinen Verschiebungen),
  nach einer Regel, die die History nicht zeigt; darum stimmt nach einem Lauf die Menge der
  Einträge, die Reihenfolge nicht immer.
- Eine gedrehte Richtung, die auf 0 fällt: Pads, Components6 und manuell platzierte
  Designatoren und Comments schreiben 0 (30 von 30 auf Drehungen oben); freie Texte,
  Fills und `TEXTUREROTATION` 360; `MODEL.3D.ROTZ` 0, wenn das Teil unten endet, sonst 360
  (1330 von 1330 Fällen; nach einem Wechsel auf die Unterseite und bei Drehungen unten ist
  360 für Texte, Fills und `TEXTUREROTATION` nur aus den gespeicherten Ständen geschlossen).
- Bögen: Anfang in [0, 360), Ende in (0, 360]; runde Ecken von Regionen beide in (0, 360];
  gerechnet aus dem gespeicherten Wert ohne vorheriges Kürzen (ein gespeichertes 360 wirkt
  wie 0); 1916 von 1928 Fällen Bit für Bit, die 12 übrigen sind Teile, die Altium neu angelegt
  hat.
- Fills: Altium verschiebt die auf eine ganze Einheit abgerundete Mitte und beide Ecken um
  denselben Betrag, eine halbe Einheit bleibt auf der +x/+y-Seite (106 von 109 Fällen; die
  drei übrigen sind neu angelegte oder in mehreren Schritten gespeicherte Teile).

Nicht gegen Altium geprüft, weil kein Altium-Stand es zeigt (im Docstring als „Assumed“
markiert): Vias in Footprints (beim Spiegeln wechseln Lagen, Tenting, Testpunkt-Merker,
Masken-Erweiterung und Werte je Lage die Seite wie bei Pads), Löcher und runde Ecken in
Körperumrissen, gepaarte Mechanik-Lagen beim Spiegeln echter Altium-Teile, unterschiedliche
Lagenaufbauten oben und unten, Winkel außer Vielfachen von 90°, Teilbögen und Fills an
gespiegelten Teilen, `TEXTUREROTATION` beim Spiegeln.

Nicht nachgebaut: Altiums Autoposition von Designator und Comment (Idee in `ideas.md`),
`USEDBYPRIMS` in Board6 und andere abgeleitete Daten (L7), das Neuordnen der Records beim
Speichern (nur Reihenfolge).

### Unabhängige Prüfung `cfx pcb place` (15.12.2026)

Workflow `m1a-place-review` (8 Agenten: Regeln gegen Altium, Schreibsicherheit, Treue zur
.pas, Tests; je ein Gegenprüfer; Ablage `C:\Users\bjoern.gaebel\CopperFox-work\m1a-place\review\`).
Alle gemeldeten Befunde bestätigt und behoben:

- Ein Bauteil mit Regions6-Kindern brach ab (altium-monkeys `RegionVertex` hat kein x/y);
  jetzt über die Rohwerte.
- Regionen wurden beim Spiegeln umgedreht, Bogendaten landeten an der falschen Ecke; jetzt wie
  Altium (s. o.).
- Mechanical 17+ bekam ein falsches Lagen-Byte.
- ShapeBasedRegions6 speicherte das neue `V7_LAYER` nicht, Regions6 schrieb den Eigenschaftstext
  neu; jetzt wird nur der eine Schlüssel im Rohtext ersetzt.
- Klassen: Reihenfolge der Mitglieder falsch, unberührte Records neu kodiert, Spiegeln und
  Zurückspiegeln in einem Lauf ließ ein Teil in beiden Klassen; jetzt aus dem Endzustand,
  in Bauteil-Reihenfolge, nur geänderte Records neu.
- Ein abgelehntes Teil (fehlender Schlüssel) war schon halb verschoben; jetzt prüft
  `check()` vorher alles. Jeder andere Fehler bricht ab: Exit 4, nichts geschrieben.
- Tests zu schwach (Fills, Vias, Regionen, Texte, Körper fehlten im Testbauteil; Klassen nur
  als Menge verglichen): Testbauteil mit allen Kind-Arten, Winkel von Hand gerechnet,
  zusätzliche Läufe P7 und P14, Classes6 Byte für Byte, Spiegeln gepaarter Mechanik-Lagen auf
  DA08_CPU und zurück, N1-Spiegeln gegen Altium, Protokoll gegen `placement.log` und
  `feste_teile.log` (übersprungen, sobald ein neuer Altium-Lauf diese Dateien ersetzt).

### Gegenprüfung `cfx pcb place` (15.12.2026)

Workflow `m1a-place-recheck` (Regeln gegen 76 History-Paare, Schreibsicherheit, Mutationstests
der Tests; je ein Gegenprüfer; Ablage `C:\Users\bjoern.gaebel\CopperFox-work\m1a-place\recheck\`).
19 Befunde, alle bestätigt. Im Code: doppelte Model-Einträge durch ungerundetes ROTZ;
`MODEL.3D.ROTZ` 360 statt 0 auf der Unterseite; Löcher in Körpern blieben stehen; Bogen-Ende 0
statt 360; Seitenfelder von Vias wechselten beim Spiegeln nicht; ein Fill 1 Einheit daneben;
zwei Klassen-Änderungen in einer Sitzung, die zweite machte die erste rückgängig. In den
Tests: 13 Lücken (u. a. Shape-based-Körper nie verglichen, Mechanik-Paare nicht wirklich
geprüft, Winkel nur modulo 360, Fills/Vias/Regionen und v7-Kennungen nicht verglichen,
Groß-/Kleinschreibung und Keep-out-Toleranz ungetestet); 20 überlebende Mutanten. Die vier
Regeln, die dafür fehlten (0/360, Bogenwinkel, Fill-Rundung, Reihenfolge der Models-Liste),
hat Workflow `m1a-place-rules` aus allen History-Ständen abgeleitet und je ein Skeptiker
unabhängig bestätigt (Ablage `...\m1a-place\rules\`). Dabei aufgefallen: einige
History-Stände sind Zip-Dateien ohne Endung `.Zip` (z. B. DA08_CPU ~(5), ~(9), 48 Stände des
Mainboards); `tests/test_pcb_place.py` liest sie bereits richtig.

Alle Befunde behoben; die Tests vergleichen jetzt jedes Feld, das `place` setzt, ohne
Toleranz und ohne Modulo gegen Altium. 117 Tests grün.

### Abschlussprüfung `cfx pcb place` (15.12.2026)

Workflow `m1a-place-final` (Regeln gegen alle Posenänderungen der DA08-History, 149 Paare,
2911 Bauteile; Mutationstests) und danach `m1a-place-tests` (fünf Testdateien mit je einem
Skeptiker, dann voller Mutationslauf; Ablage `C:\Users\bjoern.gaebel\CopperFox-work\m1a-place\final\`
und `...\m1a-place\tests\`). Gefunden und behoben:

- **Manuell platzierte Designatoren und Comments** (ohne NAMEAUTOPOSITION bzw.
  COMMENTAUTOPOSITION) dreht Altium starr mit dem Bauteil (162 von 162 versteckten Texten,
  z. B. Mainboard ~(28)→~(29) R225–R227, PowerSupply ~(13)→~(14) C203); `cfx` hielt sie am
  Versatz fest. Fällt ihre Drehung auf 0, schreibt Altium 0, nicht 360 wie bei freien Texten
  (30 von 30 auf Drehungen oben; freie Texte derselben Drehungen 107 von 107 mit 360). Beim
  Nachspielen aller Paare bleiben danach für versteckte manuelle Texte nur zwei Bauteile
  übrig, deren Autoposition-Schlüssel zwischen den Ständen von Hand geändert wurde
  (Binder R100, BridgeExcitation2 FB1).
- **Zwei Läufe auf einer Sitzung** (nur über die Python-Schnittstelle, `cfx` ruft einmal
  auf): der zweite verglich die Klassen mit dem Anfang des ersten Laufs; ein Bauteil, das
  zurück nach oben ging, blieb in „Bottom Side Components“. Jetzt beginnt jeder Lauf beim
  Stand, den der vorige geschrieben hat.
- Docstring von `pose.py` behauptete zu viel (runde Region-Ecken ohne Spiegeln): unter
  „Assumed“ verschoben; Vollkreis-Ecken behalten ihre Winkel wie volle Bögen (Annahme).

Widerlegt: ±2-Ausreißer an `.Designator`-Sondertexten (Altium-Rest, kein `cfx`-Fehler),
Vollkreis-Ecken falsch gedreht (kein Fall in den Daten).

Mutationstests: 244 Mutanten, 235 von den Tests erkannt. Die 9 übrigen ändern bei keiner
Eingabe, die Altium schreibt, das Ergebnis (je mit Probe belegt, z. B. ROTZ mit 3 statt 6
Stellen im Schlüssel der Models-Liste: kein DA08-Stand hat mehr als 3 Stellen; das frühe
Zurückkehren von `rebuild_models` liefert auf 57 Platinen dieselben Bytes). Neue Tests in
`tests/test_pcb_place_models.py`, `_angles.py`, `_flip.py`, `_checks.py` und `_texts.py`
(History-Regression Mainboard ~(28)→~(29) und PowerSupply ~(13)→~(14), Models-Liste gegen
Altium, Klassen über zwei Läufe, Rundung genau halber Einheiten).

Annahmen ohne Altium-Beleg, in den Tests als solche markiert: Nullform manueller Texte auf
der Unterseite (0 wie oben), Spiegeln manueller Texte (wie freie Texte), Autoposition-Wert 0
gilt als manuell.

## Ergebnis `cfx pcb pour-gnd` und `cfx pcb repour` (16.12.2026)

Ersetzt `GndFlaechen.pas` (E24). Code: `src/copperfox/pcb/pour/` (Geometrie `shapes.py`,
Regeln `rules.py`, Pour-Kern `engine.py`, Verbindungen `connectivity.py`),
`io/pour_records.py` (Records), `pcb/pour_gnd.py` (Befehle). 175 Tests in sechs Modulen
`tests/test_pcb_pour_*.py`; Gesamtsuite 374 Tests grün.

**Gegen Altium** (xor-Fläche in % von Altiums Kupfer, Stücke cfx/Altium):

| Lauf | Ergebnis |
|---|---|
| DA08_CPU 80 → `pour-gnd` gegen 81 | TOP 0,087 % 3/3, MID1 0,077 % 1/1, MID2 0,073 % 1/1, BOTTOM 0,034 % 4/4; Polygons6 Byte für Byte wie 81; 7 offene GND-Verbindungen wie Altium |
| DA08_CPU 85 → `repour` gegen 86 | TOP 0,161 % 8/7, MID1 0,100 % 5/5, MID2 0,086 % 4/4, BOTTOM 0,047 % 8/8; 211 Via-Stellen ohne Thermal → 0 |
| DA08_CPU_Probe 60 → `repour` gegen 61 | höchstens 0,273 %, Stückzahlen gleich |
| EtherCATModul, BridgeExcitation | 0,007–0,27 %; BridgeExcitation AGND_L01 jetzt 11/11 Stücke |

Auf allen Ständen: kein Abstand unter der Regel (kleinster 5,9054 mil bei 5,9055 mil Regel,
Rundung auf 1 IU, Altiums eigenes Kupfer zeigt dasselbe), kein Kupfer außerhalb der Platine,
keine zwei Stücke eines Polygons näher als 1 mil, zweimal `repour` hintereinander ergibt
dieselben Stücke. Nur Polygons6, PrimitiveGuids, Regions6 und ShapeBasedRegions6 ändern sich.
Die Vorlage (`gnd_flaechen.py`, nur lesend auf Kopien) kommt auf 80 + `pour-gnd` zum selben
Urteil wie auf Altiums 81: dieselben 9 abgetrennten Pads, 4 Flächen, 7 offenen Verbindungen,
`routing_gnd.txt` Byte für Byte gleich.

**Zwei Prüfrunden** (Workflows `m1a-pour-build` mit drei Prüfern, `m1a-pour-review2` mit
unabhängigem Abnahmeprüfer ohne `cfx`-Code, Code-Prüfung, 104 Mutanten, Vorlagenvergleich;
je Gegenprüfer). Behoben, je mit Test: Haarspalte an Halsschnitten (0,0002 mil), Einschnürung
um zwei Hindernisse, dünne Reste, Kupfer außerhalb der Platine, Fangen auf 1 IU,
DRC-Verweise beim Umnummerieren, Split-Plane-Verschiebung, Hatched-Polygone im Repour,
Regeln mit `InNamedPolygon` beim Repour aller Polygone (Kupfer aus demselben Lauf ohne
Namen), Ablehnungen als Exit 2 statt 4, Einzahl im Protokoll, Positionen in mil und mm.
Mutationstests: nach der Nachbesserung werden alle 35 vorher überlebenden Mutanten erkannt,
die meisten auch ohne `CFX_TESTDATA`.

**Bekannte Reste (offen, F21/F25):**
- Landeregel der Thermal-Stege: `cfx` setzt an einzelnen Pads und Vias einen Steg mehr als
  Altium. DA08_CPU C218.1 (GND_TOP): dadurch bleibt im Repour ein Stück von 3020 mil²
  (8 statt 7 Stücke). Probe U400.2: `cfx` verbindet ein Pad, das Altium offen lässt. Der Test
  begrenzt die Zahl solcher Stellen auf den heutigen Stand.
- Halsregel: Altium lässt bei Probe U200.16 einen Durchgang von 4,906 mil bei 5 mil
  Halsbreite stehen, `cfx` schneidet ihn (6279 mil² fehlen, das Pad bleibt verbunden).
- Ohne BoardOutlineClearance-Regel lässt `cfx` am Platinenrand keinen Abstand (G3).
- Etwa dreimal so viele Ecken wie Altium (Bögen feiner aufgelöst; Idee in `ideas.md`).
- `guard.is_locked` meldet schreibgeschützte Dateien als „in einem anderen Programm offen“.
- Reihenfolge der neuen Stücke in Regions6: `cfx` setzt sie an die Stelle der alten
  (Altium tat das bei 85 → 86, bei Probe 60 → 61 nicht).

Prüfdateien für Björn: `C:\Users\bjoern.gaebel\CopperFox-work\m1a-pour\altium-check\`
(README.txt mit sechs Prüfpunkten, F25).

**Ergebnis F25 (Björn in Altium, 17.12.2026; Dateien neu erzeugt auf dem Rechner `bjoer`,
`C:\Users\bjoer\CopperFox-work\m1a-pour\altium-check\`):**
- A (`cfx pcb pour-gnd`, History 80): ohne Befund. Björns DRC: Clearance, Short-Circuit und
  Modified Polygon je 0; Un-Routed 7, dieselben GND-Verbindungen, die `cfx` meldet und die
  Altiums 81 auch hat. Übrige Verstöße (Mask Sliver 76, Silk 8, Net Antennae 4, Rooms 93)
  haben mit dem Guss nichts zu tun.
- B (`cfx pcb repour`, History 85): Repour All in Altium ändert die Top-Lage ein wenig, vor
  allem an schmalen Stellen. Das sind die bekannten Reste der Hals- und Stegregel (oben, E24);
  Altiums Ergebnis wurde nicht gespeichert, also noch nicht vermessen.
- C (Probe, History 60): ohne Befund.
- C218.1 ohne Anschluss an ein GND-Via (Björn: „Routing-Fehler?“): kein Fehler des Gusses.
  In den Prüfständen 80/81 und 85/86 hat C218.1 kein GND-Via; das Via daneben
  (40,386/14,478 mm) ist `#RST`. Das Pad sitzt mit C217.1 auf einer Top-Insel von 5,6 mm², die
  `#RST`-, `VREF+`- und `VDDA`-Bahnen einschließen; Altium und `cfx` lassen sie gleich stehen.
  C216.1 und C219.1 haben ebenso kein GND-Via. Die Vorlage setzt die GND-Vias der Kondensatoren
  erst in Schritt 5 (`tools/gnd_flaechen.py`, „zuerst die GND-Pads der Kondensatoren“, seit
  06.12.). Im heutigen `DA08_CPU.PcbDoc` (nach History 91) hat C218.1 eine GND-Bahn zu einem
  eigenen Via bei 41,825/15,725 mm, C216.1, C217.1 und C219.1 haben Vias, und GND hat keine
  offene Verbindung (88 GND-Vias statt 13). Die Prüfstände sind also Zwischenstände vor
  diesem Schritt.
- Björn 17.12.: „Ja, bestanden“. F25 erledigt; die Abweichung bei B ist ein bekannter Rest
  (Klärung in F21).

## Prüfschleife F21: Werkzeug (17.12.2026)

Quellen (gelesen 17.12.2026): Altium-Doku „Running Scripts“
(https://www.altium.com/documentation/altium-designer/scripting/running-scripts:
`ScriptingSystem:RunScriptFile` mit `FileName|ProcName`, `RunScript` mit
`ProjectName|ProcName`; Kommandozeile nicht dokumentiert) und DRC-Seite
(https://altium.com/documentation/altium-designer/pcb-cmd-designrulecheckdesignrulecheck-ad?version=17:
Bericht `Design Rule Check - <Board>.drc/.html` im Output Path, Befehl öffnet den Dialog).
Community: pcb2step_converter (https://github.com/IlyhaKirillov/pcb2step_converter:
`X2.EXE -RScriptingSystem:RunScript(ProjectName="…PrjScr"|ProcName="unit.pas>Proc")`, laufende
Instanz übernimmt, `Client:QuitFromEDAClient`, OutJob ohne Projekt erzeugt 0 Dateien,
Schrägstriche in Pfaden ebenso), Altium-CI-Artikel
(https://resources.altium.com/p/continuous-integration-implementation-using-altium-designer)
und inmys-Wiki (https://wiki.inmys.ru/doku.php?id=wiki%3Aaltium%3Aoutput_job_cli%3Astart):
OutJob mit `WorkspaceManager:GenerateReport`, `ObjectKind=OutputBatch`, `Action=Run`, Projekt
vorher mit `WorkspaceManager:OpenObject`, `DM_Compile`. Kein Beleg gefunden für einen
DRC-Prozess ohne Dialog und für das Auslesen der Validate-Meldungen per Skript.

Ergebnis: `tools/altium_check.py` (E28) mit `ping`, `run` und `diff`. Trockenlauf auf
`Probe_repour.PcbDoc`: Laufordner mit `orig/`, `work/`, Skript und Skriptprojekt, das Skript
nennt nur die Arbeitskopie. 18 Tests ohne Altium (ein Thread spielt Altium: Schrittdateien,
DRC-Bericht, gespeicherte Kopie, Timeout). Noch nicht in Altium gelaufen; Björns DRC-Bericht
vom 17.12. (`Design Rule Check - DA08_CPU_pour-gnd.drc`) liest der Parser: 188 Verstöße, Un-Routed 7.

**Erster Lauf `ping` (17.12.2026 11:06, Altium Develop 26.12 lief schon, PID 19756):** Der Aufruf
`X2.EXE -RScriptingSystem:RunScript(ProjectName="…\cfx_check.PrjScr"|ProcName="cfx_check.pas>CfxCheck")`
als ein String an `CreateProcess` geht. Die laufende Instanz hat das Skript übernommen; der
zweite X2.EXE-Prozess hat sich wieder beendet. Start-Datei und `done.txt` um 11:06:16, drei
Sekunden nach dem Aufruf; keine Verzögerung wie in der Community beschrieben (dort etwa 11 s mit
global registriertem Skriptprojekt). Ob Altium das Skriptprojekt danach im Projects-Panel
offen hält, ist noch zu sehen (Björn).

Danach angehalten (E29): Das M1a-Gate gilt mit F25/F26; OutJob und `run` folgen erst, wenn ein
Meilenstein den Vergleich mit Altium braucht.

## Abgeleitete Daten (L7, 16.12.2026)

Dreiweg-Vergleich der OLE-Ströme: History-Stand vorher, Ergebnis von `cfx`, Altiums Stand
nachher (Skript im Scratch-Ordner der Session, nicht im Repo).

- `cfx pcb place`, DA08_CPU 33→34 (`0d11820:placement.txt`): Altium ändert zusätzlich, `cfx`
  nicht: `Nets6` (Netzlängen), `PadViaCacheLibraryLinksSection`,
  `UniqueIDPrimitiveInformation`, `WideStrings6`, `PrimitiveGuids` (nur Reihenfolge, s. o.),
  `LayerKindMapping`, `FileHeaderSix`; in Board6 nur Zeit und Ansicht (`TIME`, `VP.*`).
  Die übrigen Unterschiede (Pads, Texte, Körper, Models) sind die bekannten Reste aus E22.
- `cfx pcb route`, DA08_CPU 43→44 (`2eebaaf:routing_vias.txt`): dazu `Connections6`
  (Luftlinien), `DrillManager`, `Texts/Data`, in Board6 die Bohrsymbol-Tabelle
  (`HOLESHAPEHASH` 5→6, `HASHKEY#n`/`HASHVALUE#n`: je Lochform ein Symbol für den Bohrplan).
- Leser: Kein Werkzeug der Vorlage liest diese Ströme oder Schlüssel (Suche über `tools/*.py`
  der Vorlage, Stand `e077ab5`; Luftlinien rechnet sie selbst). altium-monkey liest
  `HOLESHAPEHASH` nur in eine Eigenschaft, die keine Ausgabe nutzt; `DrillManager`,
  `PadViaCache` und `Connections6` liest es nicht.
- Folge: E26 (L7 aus M1a; Bohrsymbole in M2, Luftlinien/Netzlängen in M3 selbst berechnen).

## Ergebnis `cfx mcp` (16.12.2026)

Aufbau nach E25: Werkzeuge aus dem argparse-Parser, je Aufruf ein `cfx`-Prozess, eigenes
stdio-Protokoll ohne neue Abhängigkeit (`src/copperfox/mcp/`).

- Neun Werkzeuge (`version`, `sch_apply_job`, `pcb_route`, `pcb_millpath`, `pcb_place`,
  `pcb_pour_gnd`, `pcb_repour`, `lib_create_parts`, `lib_normalize`). Für jedes Werkzeug
  ergibt eine Beispiel-Belegung aller Argumente (Texte mit führendem „-“) über
  `argv` und den echten Parser wieder dieselben Werte; Eingabe- und Ausgabeschema sind gültiges
  JSON Schema (`jsonschema_rs`, kommt mit altium-monkey), Fehlbelegungen lehnen Schema und
  `argv` gleich ab.
- Echter Lauf über stdio (Treiber wie ein Client, Protokoll 2025-11-25): `pcb_repour` auf
  DA08_CPU mit `out` in einen Scratch-Ordner, 143 s; `ping` während des Laufs sofort
  beantwortet; Ergebnis Exit 0, stdout und `DA08_CPU.pour.log` aus dem Kopie-Ordner im
  Ergebnis; Quellordner unverändert (Zeitstempel, keine neue Datei).
- In Claude Code eingetragen (16.12.2026, mit dem `claude.exe` der Desktop-App, Scope local):
  `claude mcp get copperfox` meldet „Connected“. Ein Werkzeugaufruf aus einer Claude-Session
  steht noch aus (die Werkzeuge erscheinen erst in einer neuen Session).
- Erster Aufruf aus einer Claude-Session (17.12.2026): `pcb_pour_gnd` und zweimal `pcb_repour`
  mit `out` (F25-Dateien), Exit 0, Protokolle im Ergebnis; Zahlen wie in der Prüfrunde vom 16.12.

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
