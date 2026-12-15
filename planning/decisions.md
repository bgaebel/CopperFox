# Entscheidungen

Neueste unten. Überholte Entscheidungen bleiben stehen und bekommen „ersetzt durch E…“.

## E1 – Altium-Format bleibt Master, kein KiCad als Editor (14.12.2026)

- **Entscheidung:** CopperFox liest und schreibt Altium-Dateien direkt.
- **Grund:** A3. KiCad liest Altium-Dateien, schreibt sie aber nicht; Altprojekte wären nach einer
  Umwandlung nicht mehr im Original weiterzuführen.
- **Alternativen:** KiCad als Editor mit einmaliger Umwandlung (4–6 Monate, verworfen wegen A3);
  Altium behalten (verworfen wegen Kosten); kompletter Klon inkl. Dateiformat (unnötig, siehe E2).
- **Folge:** KiCad höchstens als unabhängige Gegenprobe (Import), nachdem Altium gekündigt ist.

## E2 – altium-monkey als Basis für das Dateiformat, vorläufig (14.12.2026; bestätigt durch E14)

- **Entscheidung:** Die Python-Bibliothek altium-monkey wird Grundlage der Ein-/Ausgabeschicht;
  endgültig erst nach dem Rundlauf-Test in M0.
- **Grund:** liest/schreibt SchDoc, SchLib, PcbDoc, PcbLib, PrjPcb, OutJob und erzeugt Gerber,
  Bohrdaten, IPC-2581, PnP, BOM ohne Altium; Python wie die Vorlage.
- **Risiken:** ein Maintainer, AGPL, Linux nur begrenzt geprüft.
- **Ausweichen:** AltiumSharp 2.0 (C#, lesen/schreiben/rendern aller vier Dateitypen).

## E3 – Name CopperFox, Befehl `cfx` (14.12.2026)

- **Grund:** englisch (Open Source), kurz, keine EDA-Software dieses Namens gefunden.
- **Ausgeschlossen:** Namen mit „Altium“ oder „Protel“ (fremde Marken).
- **Offen:** Verfügbarkeit auf GitHub, PyPI, Domain (F1).

## E4 – Open Source unter AGPL-3.0-or-later (14.12.2026)

- **Grund:** A13; altium-monkey steht unter AGPL-3.0, damit ist die Lizenz praktisch vorgegeben.

## E5 – Altium-Abo bis zum Pilot behalten (14.12.2026)

- **Grund:** Altium ist die Referenz, gegen die geschriebene Dateien, DRC, Pour und Gerber geprüft
  werden, und das Mittel, Lücken im Dateiformat durch Dateivergleich zu klären.
- **Kündigung:** erst wenn das Pilotprojekt (M8) gefertigt und in Betrieb ist.

## E6 – Kein Reverse Engineering von Altium (14.12.2026)

- **Entscheidung:** kein Ghidra o. Ä.; Format-Lücken nur durch Vergleich eigener Dateien.
- **Grund:** Altium-EULA untersagt Reverse Engineering; die Formate sind über vorhandene
  Bibliotheken und Dateivergleiche zugänglich (§ 69e UrhG greift nur, wenn nicht anders zugänglich).

## E7 – Namensschema PEP 8 (14.12.2026)

- **Entscheidung:** Python-Code nach PEP 8 (snake_case für Funktionen und Variablen, CapWords für
  Klassen), Funktionsbeschreibungen als Docstrings.
- **Grund:** Standard für Python-Open-Source; Mitwirkende und Werkzeuge (ruff) erwarten ihn.
- **Alternative:** camelCase (Björns allgemeine Code-Vorgabe) – bewusst nicht für dieses Projekt.

## E8 – Keine Firmendaten im Repository (14.12.2026)

- **Entscheidung:** Altium-Projekte aus Firmen- oder Kundenarbeit (z. B. DA08) werden nie committet.
  Tests finden sie über die Umgebungsvariable `CFX_TESTDATA`; im Repo nur eigene, frei lizenzierte
  Minimalbeispiele.

## E9 – Git im Dropbox-Ordner, `.venv` außerhalb (14.12.2026)

- **Entscheidung:** Repository bleibt im Dropbox-Ordner; nie auf zwei Rechnern gleichzeitig
  committen. Die Python-Umgebung liegt außerhalb von Dropbox.

## E10 – GitHub-Repository unter Björns eigenem Account (14.12.2026)

- **Entscheidung:** zunächst privat, öffentlich sobald M0 etwas Vorzeigbares liefert.

## E11 – Oberfläche mit PySide6 / Qt (14.12.2026)

- **Entscheidung:** Viewer, Editor und 3D-Ansicht als Desktop-App mit PySide6; 3D mit VTK,
  STEP-Geometrie mit OpenCascade (OCP).
- **Grund:** alles in Python, direkte Nutzung von altium-monkey und OpenCascade, Windows und Linux.
- **Alternative:** Web-Oberfläche (Tauri + TypeScript) – zwei Sprachen, 3D/STEP aufwendiger.

## E12 – Roadmap ohne Zeitvorgabe, gesteuert über Features (14.12.2026)

- **Entscheidung:** Die Wochenangaben der Roadmap sind nur Orientierung; ein Meilenstein ist
  fertig, wenn sein Gate erfüllt ist, nicht nach Ablauf einer Zeit. Die Lückenliste
  (`research/m0-luecken.md`) dient als Feature-Liste, nicht als Terminplan.
- **Grund:** Björn, 14.12.2026: „Die Roadmap ist mir in der Zeitangabe egal … es dauert, wie lange
  es dauert. Wichtig sind eher die Features.“ Die Schätzung der Lückenliste (rund 65–135 Wochen
  gegenüber 34–54) ist damit kein Grund für ein No-Go.
- **Alternative:** Roadmap neu schätzen und Umfang kürzen, bis die Zeit passt – verworfen.

## E13 – Altium-Fachbegriffe englisch (14.12.2026)

- **Entscheidung:** Fachbegriffe bleiben auch in der deutschen Planung so, wie Altium sie nennt:
  Polygon Pour, Repour, Net, Via, Room, Design Rule usw. Keine Eindeutschungen wie „Guss“ oder
  „gießen“.
- **Grund:** Björn (14.12.2026): Das Projekt wird Open Source, und die deutschen Wörter „klingen
  einfach nur schrecklich“. Englische Begriffe passen zu Altium, zum Code und zur Doku.
- **Alternativen:** deutsche Fachbegriffe (verworfen).

## E14 – Go: altium-monkey bleibt Grundlage (14.12.2026)

- **Entscheidung:** M0 ist bestanden (Go). altium-monkey wird endgültig die Lese- und
  Schreibschicht; E2 gilt damit nicht mehr als vorläufig.
- **Grund:** In allen M0-Tests war das Dateiformat kein Hindernis: Rundlauf byte-gleich,
  geschriebene Schaltpläne, Routing und Testdateien öffnet Altium ohne Meldung (F8, F9, F10,
  F14), Gerber innerhalb 2,5 µm gleich, STEP byte-gleich. Was fehlt, sind Funktionen
  (Lückenliste `research/m0-luecken.md`), keine Formatkenntnis.
- **Alternativen:** AltiumSharp 2.0 (C#, bleibt Ausweichlösung) oder eine eigene Schicht – beides
  würde das schon Funktionierende neu bauen.
- **Folge:** Version festhalten und eine dünne Anpassungsschicht in `src/copperfox/` bauen (L14),
  damit ein späterer Wechsel nur diese Schicht betrifft; Lücken als Upstream-Issues melden.

## E15 – Repour schon in M1 (14.12.2026)

- **Entscheidung:** CopperFox macht den Repour selbst, schon in M1 (F15). Nach schreibenden
  Schritten werden betroffene Polygon Pours neu berechnet, statt nur zu warnen.
- **Grund:** Björn (14.12.2026): „CopperFox soll das können.“ `GndFlaechen.pas` der Vorlage macht
  heute schon einen Repour; ohne ihn bleibt die Vorlage an Altium gebunden (L9).
- **Alternativen:** nur warnen und den Repour Altium überlassen (verworfen).
- **Folge:** Repour (L28) und Konnektivität (L30) wandern von M3 nach M1a; M3 behält DRC und den
  Feinschliff des Pours (L34–L36).

## E16 – cfx-Befehle für die Übergaben der Vorlage (14.12.2026)

- **Entscheidung:** Je DelphiScript der Vorlage ein Befehl mit derselben Eingabedatei:
  `cfx sch apply-job` (PlaceFromNetlist), `cfx pcb place` (PlaceOnPcb), `cfx pcb route`
  (RouteOnPcb), `cfx pcb pour-gnd` (GndFlaechen), `cfx pcb millpath` (FraesKontur),
  `cfx lib create-parts` (CreateLibParts), `cfx lib normalize` (NormalizeLibParams); dazu
  `cfx altium check` (L12), `cfx doctor`, `cfx mcp` (L10).
  Die Befehle schreiben standardmäßig direkt in die Projektdatei (über den Schreibschutz,
  `guard.py`), `--out DIR` schreibt eine Kopie. Das Protokoll `<eingabe>.log` liegt wie bei den
  .pas neben der Eingabe, auf Englisch, und wird vor der Altium-Datei geschrieben, damit
  `schritt.py` die Stufe als geladen und gespeichert erkennt (Dateizeiten). Exit-Code 0 ohne
  Fehler, 1 bei Zeilenfehlern, 3 wenn der Schreibschutz ablehnt.
- **Grund:** Analyse `m1a-understand` (14.12.2026): Die Vorlage liest Protokolle nur über die
  Dateizeit, nie den Text; so bleibt die Vorlage bis auf den Aufruf unverändert. Die Vorlage
  ruft `cfx` als Programm auf (eigene venv, E9) und importiert CopperFox nicht.
- **Alternativen:** deutsche Protokolltexte wie in den .pas (unnötig, kein Werkzeug liest sie);
  Kopie als Standard wie in M0 (passt nicht zum Ablauf der Vorlage, die in place arbeitet).
- **Folge:** Der Schreibschutz bekommt eine zweite erlaubte Wurzel für den Libraries-Ordner
  (`--lib-root`), eine feste Schreibreihenfolge (Protokoll vor PcbDoc) und `--allow-altium`.

## E17 – M1a-Umfang erweitert (14.12.2026)

- **Entscheidung:** M1a enthält zusätzlich L29 (Regel-Scope, z. B. `InLayerClass` für die
  Abstände am Platinenrand), L35 (Pour zurückschreiben, veralteten Pour erkennen) und aus L6
  die Spiegel-Tabelle der Mechanical-Lagenpaare (Bauteil auf die Unterseite legen).
- **Grund:** Ohne sie lassen sich `GndFlaechen.pas` (Repour, E15) und `PlaceOnPcb.pas`
  (Bauteile unten) nicht ersetzen; das M1a-Gate wäre sonst nicht erreichbar.
- **Alternativen:** schwächeres Gate ohne Pour und ohne Unterseite (verworfen, E15).


## E18 – Schreibregeln der cfx-Befehle (14.12.2026)

- **Entscheidung:**
  1. Schreiben an Ort und Stelle ist „alles oder nichts“: Scheitert das Einsetzen einer Datei,
     bekommen die schon ersetzten ihren alten Inhalt zurück (Exit 3).
  2. Sicherung je Datei: von Git verfolgte Dateien als Snapshot-Ref (nichts, wenn sie dem
     HEAD gleichen; Vergleich über den Blob, nicht über `git status`), alle anderen als Kopie
     in `.cfx/backup/<Zeit>/`; `.cfx` ignoriert sich selbst in Git.
  3. `--out` ist nur für eine Kopie anderswo: ein Ordner gleich dem oder innerhalb des
     Quellordners wird abgelehnt (Exit 2).
  4. Kann nicht festgestellt werden, ob Altium läuft, wird abgelehnt wie bei laufendem Altium.
  5. Ein Blatt bzw. PcbDoc wird auch mit Zeilenfehlern geschrieben (wie die .pas); abgelehnt
     werden nur unlesbare, schon gefüllte oder nicht gespeicherte Blätter. Exit-Codes: 0 ohne
     Fehler, 1 Zeilenfehler, 2 abgelehnte Eingabe, 3 Schreibschutz.
- **Grund:** Unabhängige Prüfung `m1a-review` (14.12.2026): ein halb ersetzter Stand (neues
  Log, altes PcbDoc) bringt `schritt.py` auf eine falsche Stufe; Kopien jeder PcbDoc-Fassung
  im Git-Projekt landeten sonst bei jedem Lauf als unversionierte Dateien im Repo; `--out` auf
  den Projektordner umging den Schreibschutz.
- **Alternativen:** ein Blatt mit Zeilenfehlern nicht schreiben (strenger, aber anders als die
  .pas; die Vorlage verlässt sich auf `job.log` mit allen Fehlern auf einmal); Sicherungen
  außerhalb des Projekts (z. B. im Benutzerprofil; schwerer zu finden).

## E19 – Schreiben in Libraries mit `cfx lib create-parts` (15.12.2026)

- **Entscheidung:** Der Auftrag (`parts_job.txt`, `modul_job.txt`) bestimmt die Zieldateien;
  erlaubt sind nur Dateien mit der Endung der LIB-Zeile (`.PcbLib`, `.SchLib`). Eine neue
  Library wird wie im Skript nie über eine vorhandene Datei geschrieben („skipped, file already
  exists“), `ADD` braucht eine vorhandene Datei und überspringt Namen, die es schon gibt
  (Groß-/Kleinschreibung egal). Erlaubte Schreib-Ordner sind die Ordner der Libraries; mit
  `--lib-root DIR` wird alles außerhalb von `DIR` abgelehnt (Exit 2). Vorhandene Libraries
  werden vor dem Ergänzen gesichert (Git-Snapshot oder Kopie in `<Ordner>/.cfx/backup/`, E18);
  neue Ordner legt der Schreibschutz an und entfernt sie bei Abbruch wieder. Das Protokoll
  `<auftrag>.log` liegt neben dem Auftrag und wird zuerst geschrieben.
- **Grund:** So bleibt die Vorlage bis auf den Aufruf gleich (`build_parts.py`/`build_modul.py`
  schreiben die Pfade in den Auftrag); ein fehlerhafter Auftrag kann höchstens neue
  Library-Dateien anlegen oder ausdrücklich mit `ADD` genannte ergänzen, nie andere Dateien
  überschreiben. Der Libraries-Ordner ist kein Git-Repository, darum die Kopie.
- **Alternativen:** `--lib-root` Pflicht (sicherer, aber jeder Aufruf der Vorlage müsste den
  Ordner kennen); Libraries-Wurzel aus `config/libraries.yaml` der Vorlage lesen (koppelt
  CopperFox an eine Vorlagen-Datei); Sicherung im `History`-Ordner der Libraries wie
  `normalize_libs.py` (Altium-Format der Zip-Dateien müsste nachgebaut werden).

