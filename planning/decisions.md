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
  `cfx doctor`, `cfx mcp` (L10). (Die Prüfschleife in Altium, L12, ist seit E23 kein
  `cfx`-Befehl, sondern ein Entwicklerwerkzeug.)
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
     in `.cfx/History/<Zeit>/` (bis 15.12.2026 `.cfx/backup/`, E20); `.cfx` ignoriert sich
     selbst in Git.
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
  werden vor dem Ergänzen gesichert (Git-Snapshot oder Kopie in `<Ordner>/.cfx/History/`, E18, E20);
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

## E20 – Sicherungskopien in `.cfx/History/` statt `.cfx/backup/` (15.12.2026)

- **Entscheidung:** Der Schreibschutz legt Kopien nicht von Git verfolgter Dateien in
  `<Ordner>/.cfx/History/<Zeit>/` ab (E18, E19).
- **Grund:** Der Bibliotheks-Index der Vorlage (`build_index.py` → `libraries.yaml`) liest alle
  `*.SchLib`/`*.IntLib` unter `Libraries` und lässt nur Ordner namens `History` aus (Altiums
  Name). Eine Kopie in `.cfx/backup/` wäre als zweite Library mit denselben Bauteilen im Index
  gelandet, sobald `cfx lib create-parts` oder `cfx lib normalize` dort geschrieben hat.
- **Alternativen:** `build_index.py` um `.cfx` erweitern (Änderung im Vorlagen-Repo, und jedes
  andere Werkzeug, das Ordner durchsucht, hätte dasselbe Problem); Sicherungen außerhalb des
  Library-Ordners (schwerer zu finden, E18).

## E21 – `cfx lib normalize`: Abweichungen von NormalizeLibParams.pas (15.12.2026)

- **Entscheidung:** `cfx lib normalize` führt `libparams_job.txt` aus wie das Skript (gleiche
  Befehle, gleiche Groß-/Kleinschreibungsregeln, jedes SET/FPLOCAL-Model/CMPLOCAL/PINTYPE
  zählt als Änderung, gespeichert wird nur ein Block mit Änderungen, neue Parameter versteckt),
  weicht aber in diesen Punkten bewusst ab:
  1. Falsch platzierte oder unbekannte Zeilen (SET ohne COMP, COMP außerhalb LIB, DES/INST
     außerhalb SHEET, DEL/FPLOCAL/PINTYPE nach DES, SET mit zweitem `|`, LIB/SHEET mit einer
     Datei ohne Endung `.SchLib`/`.SchDoc`) sind Fehlerzeilen
     (Exit 1); das Skript überging sie still. Nach einem gescheiterten LIB/SHEET/COMP/DES
     bleiben die Folgezeilen still (ein Fehler je Ursache).
  2. LIBEND/SHEETEND zum falschen Block und ein Block ohne Ende werden nicht gespeichert
     (Fehler „…, not saved“); das Skript speicherte die Datei mit dem falschen Dokumenttyp bzw.
     verwarf sie still.
  3. Dieselbe Datei in mehreren Blöcken ist ein Dokument: ein späterer Block arbeitet auf dem
     zuletzt gespeicherten Stand weiter; geschrieben wird einmal am Ende (Schreibschutz E18,
     alles oder nichts).
  4. Keine Rückfalle auf das „aktuelle Dokument“ in Altium, keine Auswahl über Blockgrenzen.
  5. Neue Parameter einer SchLib stehen, wo Altium sie hinsetzt (aus 401 Referenzfällen
     abgeleitet, `research/m1a.md`): im Symbol, das der Editor beim Öffnen zeigt (das erste in
     natürlicher Sortierung, z. B. „74LVC1G79“ vor „18650“), hinter dem letzten gewöhnlichen
     Parameter, sonst am Anfang; in jedem anderen Symbol am Ende vor Designator, Comment und
     Model-Liste.
  6. FPLOCAL markiert wie das Skript jedes Model mit dem Namen des zuletzt aktuellen (sonst des
     ersten) als aktuell; bei zwei gleichnamigen Models behält Altium beide Markierungen.
  7. Ein neuer Parameter auf einem platzierten Bauteil heißt wie im Auftrag, auch „Description“
     oder „Designator“ (wie das Skript; Beschreibung und Designator des Bauteils bleiben). Er
     steht hinter dem letzten gewöhnlichen Parameter, sonst vor Designator, Comment und
     Model-Liste, mit `IndexInSheet` = Position (wie auf allen Altium-Blättern). Die Stelle ist
     eine Wahl: kein Altium-Lauf mit neuem Blatt-Parameter liegt vor.
  8. Vorhandene Objekte werden nie umgeordnet; Altium zieht beim Speichern manchmal die
     Parameter eines Symbols vor die Grafik (Symbol `LibRef0`, `research/m1a.md`).
  9. Groß-/Kleinschreibung zählt wie bei `UpperCase` im Skript nur für a–z.
  10. Der Ordner jeder Datei, die der Auftrag nennt, ist ein Quellordner für `--out` (E18.3),
      auch wenn dort nichts gespeichert wird; gilt ebenso für `cfx lib create-parts`.
- **Grund:** 1–4 machen Fehler im Auftrag sichtbar und verhindern halb geänderte Dateien, ohne
  dass sich bei den Aufträgen von `normalize_libs.py` etwas ändert (alle 10 Sicherungsordner
  laufen ohne Fehlerzeile). 5–6 halten die Dateien gleich wie Altiums Ergebnis: 106 von 213
  Dateien sind Byte für Byte gleich (UniqueID ausgenommen), in den übrigen 617 von 738
  Symbol-Streams; der Rest ist erklärt (spätere Altium-Speicherungen, alte
  Großbuchstaben-Libraries, 21 Reihenfolge-Fälle); alle Blätter mit Referenz gleich bis auf
  Altiums eigenes Aufräumen einer Junction. 7 und 9 folgen dem Skript; der `IndexInSheet` folgt
  dem, was alle Altium-Blätter zeigen. 10: sonst hätte eine gleichnamige Library aus einem
  anderen Ordner eine unveränderte Library des Auftrags ersetzt (Gegenprüfung 15.12.2026).
- **Alternativen:** das Skript exakt nachbilden, auch im Fehlerfall (Fehler blieben
  unbemerkt); neue Parameter immer ans Ende setzen (einfacher, aber jede Datei wiche von
  Altiums Ergebnis ab und ein Vergleich mit Altium wäre nicht mehr möglich).

## E22 – `cfx pcb place`: Regeln und Grenzen (15.12.2026)

- **Entscheidung:** `cfx pcb place <placement.txt> [--pcb X.PcbDoc] [--out DIR] [--force]
  [--allow-altium]` führt PLACE- und KEEPOUT-Zeilen aus wie `PlaceOnPcb.pas` (Designator wie
  angezeigt, µm relativ zum Ursprung, leere Seite behält die Seite, ohne FEST entsperrt,
  Keep-out nur, wenn keine Bahn mit denselben Enden in einer der beiden Richtungen und
  derselben Breite auf 0,01 mil genau da ist; Protokoll `<auftrag>.log` auf Englisch mit
  denselben Zeilen). Ein Bauteil wird mit allen Kindern verschoben, gedreht und gespiegelt,
  nach den Regeln, die Altiums History zeigt (`research/m1a.md`, Docstring von `pose.py`).
  Bewusst anders als das Skript:
  1. Fragen des Skripts (Auftrag nicht im Ordner des PcbDoc, älter als das PcbDoc, keine
     PLACE/KEEPOUT-Zeile) sind Abbrüche mit Exit 2; `--force` führt trotzdem aus.
  2. Fehlerhafte Zeilen (unbekannter Befehl, Zahl nicht lesbar, Designator fehlt) stehen als
     Fehlerzeile im Protokoll (Exit 1), der Rest wird ausgeführt.
  3. Ein Bauteil, dessen Kinder `cfx` nicht sicher bewegen kann (Region ohne Ecken oder mit
     unbekannten Zusatzdaten, Körper ohne die nötigen Schlüssel, …), wird nicht angefasst und
     als Fehlerzeile gemeldet. Jeder andere Fehler bricht den ganzen Lauf ab: Exit 4, weder
     PcbDoc noch Protokoll geschrieben.
  4. Designator und Comment mit Autoposition (Schlüssel NAMEAUTOPOSITION bzw.
     COMMENTAUTOPOSITION im Components6-Record) behalten ihren Versatz zum Bauteil (beim
     Spiegeln mit negiertem x); Altiums Autoposition beim Drehen wird nicht nachgebaut, das
     Protokoll nennt die Teile mit sichtbarem Text („visible designator or comment …“). Ohne
     den Schlüssel (manuell platziert) drehen sie wie Altium starr mit dem Bauteil mit
     (Nachtrag 15.12.2026, Abschlussprüfung: 162 von 162 versteckten manuellen Texten);
     fällt ihre Drehung auf 0, steht wie bei Altium 0, nicht 360 (30 von 30).
  5. Abgeleitete Daten (`USEDBYPRIMS` in Board6, Luftlinien, L7) bleiben, wie sie sind; Altium
     rechnet sie beim Öffnen neu (F10).
  6. Die eingebauten Klassen Top/Bottom Side und Inside/Outside Board Components folgen dem
     Endzustand des Laufs („Inside“: Bezugspunkt im Platinenumriss); geänderte Records wie
     Altium, unberührte Bytes bleiben.
  7. Die Models-Liste folgt der Reihenfolge von ComponentBodies6, wie `cfx` sie schreibt.
     Altium ordnet ComponentBodies6 beim Verschieben nach einer unbekannten Regel um; die
     Menge der Einträge stimmt, die Reihenfolge nicht immer. Altium liest beides (F10).
- **Grund:** Mit diesen Regeln sind alle zehn sauberen Altium-Läufe gleich bis auf Teile, die
  Altium selbst setzt oder nachrechnet (Autoposition, ein versteckter Comment, ±2 Einheiten an
  Sondertexten) oder von Hand geändert wurden; Classes6 Byte für Byte gleich. 1–3 machen
  Fehler sichtbar, ohne halb verschobene Bauteile zu hinterlassen. 4: Autoposition hängt an
  Altiums Textmaßen, die `cfx` nicht kennt (L13); der Versatz bleibt dort, wo er war.
- **Alternativen:** Fragen wie das Skript stellen (in einer Kommandozeile ohne Fenster nicht
  sinnvoll); unsichere Bauteile trotzdem bewegen (Gefahr falscher Lagen); Designatoren nach
  einer eigenen Regel neu setzen (wiche von Altium ab, ohne dass es besser wäre).

## E23 – Prüfschleife in Altium nur als Entwicklerwerkzeug (16.12.2026)

- **Entscheidung:** Die automatische Gegenprüfung in Altium (L12: geschriebene Datei in Altium
  öffnen, Validate, DRC, OutJob) wird ein Werkzeug unter `tools/` für die Entwicklung, kein
  `cfx`-Befehl. Keine Funktion von CopperFox hängt von Altium ab oder startet es. Das Werkzeug
  dient nur dazu, CopperFoxs Ergebnisse gegen Altium als Referenz zu prüfen (E5), und
  entfällt mit dem Altium-Abo.
- **Grund:** Björns Rückfrage zu F21 („CopperFox soll doch eigenständig sein“): CopperFox
  ersetzt Altium; ein `cfx`-Befehl, der Altium startet, wäre im Produkt falsch. Als
  Entwicklerwerkzeug ersetzt die Schleife aber Einzelprüfungen von Hand (F8–F10, F14, F24) und
  wird ab M2/M3 gebraucht, um DRC, Repour und Gerber über viele Platinen mit Altium zu
  vergleichen.
- **Alternativen:** `cfx altium check` wie in E16 geplant (vermischt Produkt und
  Entwicklung); streichen und weiter von Hand prüfen (bindet Björn bei jeder Prüfung, für
  M2/M3 kaum machbar).

## E24 – `cfx pcb pour-gnd` und `cfx pcb repour`: Aufbau des Repour (16.12.2026)

- **Entscheidung:**
  1. **Zwei Befehle, ein Pour-Kern.** `cfx pcb pour-gnd [PCBDOC] [--net GND] [--layers …]`
     ersetzt `GndFlaechen.pas`: Polygone `<NET>_TOP`, `<NET>_MID1` …, `<NET>_BOTTOM` löschen
     und neu anlegen, dann gießen. `cfx pcb repour [PCBDOC] [--polygon NAME …]` gießt
     bestehende Polygone neu, ohne ihre Definition zu ändern (Altiums Repour, den die Vorlage
     nach `RouteOnPcb` von Hand in Altium braucht). Beide schreiben wie die anderen Befehle
     über die Schreibregeln (E18) und `<Board>.pour.log` neben das PcbDoc (nicht `routing_*`
     und nicht `placement.log`, die `schritt.py` als Ladevermerk liest).
  2. **Lagen aus dem Lagenaufbau:** alle Signallagen (Top, innere Signallagen, Bottom), Plane-
     Lagen werden übersprungen. Auf den DA08-Platinen mit vier Lagen sind das genau die Lagen
     des Skripts; die inneren heißen `MID1`, `MID2` … in Reihenfolge des Aufbaus (auch auf
     Nutzen mit inneren Lagen 6/7, wo das Skript die falschen Lagen träfe). Fehlt das Net:
     Exit 2. Liegt auf einer Ziellage schon ein anderes Polygon desselben Net (z. B.
     `GND_L01_P000`): Exit 2, mit `--force` bleibt es stehen wie beim Skript.
  3. **Polygon-Definition wie das Skript:** derselbe Record (69 Schlüssel in Altiums
     Reihenfolge, Werte von `eCreate_Default`: Track Width 8 mil, Grid 20 mil, Arc Resolution
     0,5 mil, Neck 5 mil, Area Threshold 2500 mil², Pour Over Same Net, Remove Dead Copper),
     Umriss = Platinenumriss plus schließender Punkt. Eine Lage nach der anderen löschen und
     anlegen; POURINDEX = höchster vorhandener + 1, neue GUIDs (so in Altiums History).
  4. **Schreiben in Altiums Form:** Polygon-Records als Bytes (nicht über altium-monkeys
     Encoder, der alle Polygone umformatiert, L4); je gegossenes Stück ein Paar Region +
     ShapeBasedRegion mit Altiums Property-Text; PrimitiveGuids in Typ-Reihenfolge;
     Löschen mit allen Kindern und Umnummerieren (L1, L13, L35). Unberührte Polygone bleiben
     Byte für Byte. COPPERINVALIDATE wird beim Repour des Polygons entfernt.
  5. **Pour-Kern nach Altiums Regeln, soweit die History sie zeigt** (`research/m1a.md`):
     Abstand aus der Clearance-Regel mit der höchsten Priorität, deren Scope passt (Regel, die
     `cfx` nicht auswerten kann und vor dem Treffer steht: Abbruch statt Überspringen);
     Rundungen als umschriebene n-Ecke; Thermals nach PolygonConnect; Hälse, Inseln und Dead
     Copper nach den Polygon-Einstellungen; Pour Over Same Net (Stil 1) und ohne (Stil 2)
     getrennt. Ziel: kein Abstand kleiner als die Regel, Thermals an allen Pads und Vias des
     Net, Flächenabweichung zu Altiums eigenem Pour höchstens 0,5 % je Polygon auf den
     Referenzständen, dieselbe Zahl Stücke. Byte-gleiche Stücke sind kein Ziel (Startpunkt und
     Feinheiten der Halsregel sind unbekannt).
  6. **Abgeleitete Daten (L7)** bleiben wie bei den anderen Befehlen (E22 Punkt 5):
     Connections6, ihre GUID-Zeilen und die Netzlängen in Nets6 schreibt `cfx` nicht neu;
     Altium rechnet sie beim Öffnen. Stattdessen prüft `cfx` die Verbindungen selbst (L30)
     und schreibt sie ins Protokoll: Hauptgruppe des Net, abgetrennte Pads und Stücke (wie
     `guss_pruefen` der Vorlage). Abgetrennte Teile sind kein Fehler (Exit 0), sie sind die
     Eingabe für `gnd_flaechen.py`.
- **Grund:** Die Erhebung (Workflow `m1a-pour-understand`, `research/m1a.md`) zeigt: Das
  Schreiben ist mit wenigen Eingriffen in altium-monkey byte-genau möglich (Probe: 0 von 137
  Streams verschieden); der Prototyp trifft Altiums Pour auf drei Platinen zu 0,02–0,54 %
  der Fläche, bei gleichen Abständen. Altium selbst gießt nicht reproduzierbar genug, um
  mehr als geometrische Gleichheit zu verlangen. Ohne `repour` bliebe die Vorlage nach jedem
  `cfx pcb route` an Altium gebunden (E15).
- **Alternativen:** nur `pour-gnd` (Repour nach dem Routing weiter in Altium, verworfen
  wegen E15); feste vier Lagen wie das Skript (falsch auf Nutzen und Platinen mit zwei
  Lagen); Connections6 nachrechnen (Anzahl und Länge sind reproduzierbar, die Endpunkte der
  Luftlinien nicht; verschoben, bis Altium beim Öffnen sie nachweislich nicht neu rechnet);
  altium-monkeys eigene Polygon-Funktionen (anderes Format, rundet Koordinaten).
- **Offen (über die Prüfschleife, F21):** Wirkt Clearance_Outline/BoardOutlineClearance auf
  den Pour, wenn keine Keep-Out-Bahnen den Rand bestimmen? Welches Bit der Keepout-
  Restrictions sperrt den Pour (beobachtet: 31 sperrt, 3 nicht)? Genaue Halsregel und
  Landeregel der Thermal-Stege.
- **Nachtrag 16.12.2026 (nach zwei Prüfrunden):** Hälse werden an Sehnen geschnitten, die
  kürzer als die Halsbreite sind, auch dort, wo das Kupfer um zwei Hindernisse herum
  zusammenhängt (Einschnürung); die getrennten Stücke behalten danach mindestens die halbe
  Halsbreite Abstand. Beides ist eine `cfx`-Wahl, an Altiums Kupfer nur für Via gegen Pad
  oder Bahn geprüft. Auf Platinen mit Split Planes lehnt `cfx` das Anlegen und Löschen von
  Polygonen ab (Exit 2), bis bekannt ist, wie Altium gemischte GUID-Zeilen (0x0457/0x040A)
  zählt; Repour bestehender Polygone geht. Die Landeregel der Stege (`LANDING_FRACTION`,
  `LANDING_DEPTH`, `BLOCK_EXTENSION`) ist an fünf Ständen angepasst und bleibt bis F21/F25.
- **Nachtrag 17.12.2026:** F25 bestanden (Björn in Altium): `pour-gnd` und Probe ohne Befund,
  beim Repour kleine Abweichungen an Engstellen der Top-Lage. Sie gelten als bekannter Rest;
  Hals- und Landeregel klärt F21.

## E25 – `cfx mcp`: MCP-Server aus dem Befehlsgerüst (16.12.2026)

- **Entscheidung:**
  1. **Ein Werkzeug je `cfx`-Befehl, aus dem argparse-Parser erzeugt** (`pcb_place`,
     `pcb_pour_gnd`, `lib_normalize` … und `version`; `mcp` selbst nicht). Eigenschaften,
     Pflichtfelder, Typen (Text, Zahl, Schalter, Liste) und Beschreibungen kommen aus den
     Argumenten des Befehls; dazu bei jedem Werkzeug `cwd` (Arbeitsordner, gegen den relative
     Pfade aufgelöst werden und in dem z. B. `pour-gnd` das einzige PcbDoc sucht). Ein neuer
     Befehl ist damit ohne weiteres Zutun auch ein Werkzeug; argparse-Arten ohne Abbildung
     werden beim Start abgelehnt statt still übergangen.
  2. **Jeder Aufruf läuft als eigener Prozess** `python -m copperfox <Befehl> …`. Schreibschutz
     (E18), Protokolle und Exit-Codes sind dieselben wie auf der Kommandozeile; nichts, was ein
     Befehl ausgibt, gerät in den Protokollstrom. Das Ergebnis ist strukturiert: Befehlszeile,
     Arbeitsordner, Exit-Code und seine Bedeutung, stdout, stderr und der Text aller
     `*.log`, die der Lauf in den Ordnern der Pfad-Argumente, von `--out` und `cwd` geschrieben
     oder geändert hat. Exit 2–4 gelten als Werkzeugfehler (`isError`), Exit 1 nicht (die
     Dateien sind geschrieben, wie bei den .pas).
  3. **Aufrufe nacheinander:** Ein Arbeits-Thread führt die Aufrufe der Reihe nach aus, damit
     nie zwei Befehle dieselben Dateien schreiben; `ping` wird währenddessen beantwortet. Ein
     abgebrochener Aufruf, der noch wartet, entfällt; ein laufender wird zu Ende geführt, weil
     ein Abbruch mitten im Ersetzen die Regel „alles oder nichts“ brechen könnte.
  4. **Protokoll selbst umgesetzt** (JSON-RPC 2.0 über stdio, je Nachricht eine Zeile):
     `initialize`, `ping`, `tools/list`, `tools/call`, `notifications/cancelled`;
     Protokollversionen 2024-11-05 bis 2025-11-25, ab 2025-06-18 mit Titel, Ausgabeschema,
     Hinweisen (`readOnlyHint`, `destructiveHint`) und `structuredContent`. Ablauf als
     Zustandsautomat (wartet auf `initialize` → bereit → geschlossen).
- **Grund:** Der Server braucht von MCP nur Werkzeuge über stdio, rund 300 Zeilen ohne neue
  Abhängigkeit. Das offizielle Python-SDK (`mcp`) brächte pydantic, starlette, uvicorn, httpx
  u. a. in eine sonst schlanke, gepinnte Umgebung (E14); ein zweites, von Hand gepflegtes
  Werkzeugverzeichnis würde vom CLI abweichen. Eigene Prozesse kosten je Aufruf rund eine
  Sekunde Start, sind aber gegenüber der Laufzeit der Befehle (Laden des PcbDoc, Pour)
  unerheblich und halten Speicher und Zustand von altium-monkey zwischen Aufrufen getrennt.
- **Alternativen:** offizielles SDK mit FastMCP (weniger eigener Code, viele Abhängigkeiten;
  bleibt möglich, wenn Ressourcen, Fortschrittsmeldungen oder HTTP gebraucht werden);
  Befehle im Server-Prozess aufrufen (schneller, aber stdout der Befehle müsste umgeleitet
  werden, und ein Fehler oder Speicherrest träfe den Server); eigene Lese-Werkzeuge
  (Bauteile, Netze, Polygone abfragen) gleich mitbauen (eigene Funktion, nach `ideas.md`).

## E26 – Abgeleitete Daten (L7) aus M1a nach M2/M3 (16.12.2026)

- **Entscheidung:** `cfx` schreibt die Daten, die Altium aus den Primitiven ableitet, in M1a
  weiter nicht neu: Luftlinien (`Connections6`), Netzlängen (`Nets6`), `DrillManager`,
  `PadViaCacheLibraryLinksSection`, Bohrsymbol-Tabelle (`HOLESHAPEHASH`/`HASHKEY` in Board6),
  `UniqueIDPrimitiveInformation`, Ansicht und Zeit in Board6. L7 fällt aus dem M1a-Umfang.
  Was davon später gebraucht wird, rechnet CopperFox dort selbst aus den Primitiven, statt die
  gespeicherten Werte zu lesen: Bohrsymbole für den Bohrplan in M2, Luftlinien und
  Netzlängen für DRC, Viewer und Berichte in M3. Die Prüfschleife in Altium (F21) prüft
  zusätzlich: Datei von `cfx` in Altium öffnen und speichern, dann gleichen die abgeleiteten
  Ströme denen von Altiums eigenem Lauf.
- **Grund:** Messung 16.12.2026 (`research/m1a.md`): Gegen Altiums History unterscheiden sich
  nach `cfx pcb place` (33→34) und `cfx pcb route` (43→44) nur diese Ströme. Keines der
  Werkzeuge der Vorlage liest sie (die Vorlage rechnet Luftlinien selbst als Spannbaum), und
  altium-monkey nutzt sie für keine Ausgabe. Altium öffnet die Dateien ohne Meldung und zeigt
  Luftlinien und DRC richtig (F10, F24). Nachgerechnete Werte hätten bis M2/M3 keinen Leser.
- **Alternativen:** die einfachen Werte schon in M1a nachführen (Bohrsymbol-Tabelle,
  Netzlängen, Zahl der Luftlinien; Björn 16.12.2026: verschieben); die Ströme leeren, damit
  Altium sie sicher neu rechnet (ungeprüft, ob Altium leere Ströme ohne Meldung annimmt).

## E27 – `cfx doctor`: Prüfungen und Ausgabe (16.12.2026)

- **Entscheidung:** `cfx doctor [ORDNER] [--json]` prüft, was die Befehle brauchen, und
  schreibt nichts: Python ≥ 3.12, altium-monkey genau in der gepinnten Version (aus den
  Paket-Metadaten, L14), shapely, OpenCascade (optional, sonst Hinweis auf die Schätzung von
  altium-monkey bei STEP-Maßen), git (sonst Sicherung als Kopie), ob Altium läuft, ob die venv
  in Dropbox liegt (E9); für den Ordner (Vorgabe: der aktuelle): Git-Repository oder nicht,
  Altium-Dateien nach Endung gezählt, und ob eine davon gesperrt oder schreibgeschützt ist
  (dieselbe Prüfung wie der Schreibschutz). Jede Zeile `ok`, `note` (geht, mit weniger) oder
  `problem` (ein Befehl wird ablehnen oder scheitern); Exit 0 ohne, 1 mit Problem. Altium läuft
  = `note` (Kopien mit `--out` gehen, Schreiben an Ort und Stelle nur mit `--allow-altium`),
  nicht feststellbar = `problem` (der Schreibschutz lehnt dann ab, E18 Punkt 4).
  Befehle, die nichts schreiben, setzen `read_only=True` am Parser; der MCP-Server markiert ihr
  Werkzeug als nur lesend und deutet Exit 1 als „Probleme gefunden“.
- **Grund:** Die Vorlage (L9) und Claude über `cfx mcp` sollen vor einem Lauf sehen, ob er
  geht, statt erst an einer Ablehnung zu scheitern; der neue Rechner dieser Session zeigte, wie
  leicht eine Umgebung fehlt. Die Prüfpunkte sind genau die Bedingungen, an denen die Befehle
  heute ablehnen oder schlechter arbeiten.
- **Alternativen:** Prüfung eines Auftrags (welche Dateien er schreiben würde) gleich
  mitbauen (je Befehl verschieden, gehört eher zu einem `--dry-run`); Prüfen der
  Testdaten-Variablen `CFX_TESTDATA`/`CFX_TEMPLATE` (nur für die Entwicklung, steht in
  `docs/development.md`).

## E28 – Prüfschleife F21: `tools/altium_check.py` (17.12.2026)

- **Entscheidung:**
  1. **Aufruf:** `X2.EXE -RScriptingSystem:RunScript(ProjectName="<Lauf>\cfx_check.PrjScr"|ProcName="cfx_check.pas>CfxCheck")`,
     als ein String an `CreateProcess` (kein `cmd`, also kein `^|`). Läuft Altium schon, übernimmt
     die laufende Instanz das Skript (Community-Quellen, offiziell nicht dokumentiert; prüft der
     erste Lauf `ping`). Altium wird nur mit `--quit` und nur dann beendet, wenn das Werkzeug es
     gestartet hat (`Client:QuitFromEDAClient`).
  2. **Nur Kopien:** Jede Datei (PcbDoc oder PrjPcb mit seinen Dokumenten) wird in einen neuen
     Laufordner unter `--out` kopiert, einmal nach `work/` (öffnet Altium) und einmal nach
     `orig/` (bleibt unberührt). Absolute oder aus dem Projektordner führende Dokumentpfade
     werden abgelehnt (die Kopie würde sonst aufs Original zeigen).
  3. **Erzeugtes Skript, nur erprobte Aufrufe:** Das Werkzeug schreibt je Lauf ein DelphiScript.
     Es nutzt nur Aufrufe, die die DelphiScripts der Vorlage in diesem Altium (Develop 26.12) schon
     verwendet haben (`Client.OpenDocument/ShowDocument/CloseDocument`, `DoFileSave('')`,
     `ResetParameters/AddStringParameter/RunProcess('WorkspaceManager:OpenObject')`,
     Polygon-Iterator und `Rebuild` wie `GndFlaechen.pas`), dazu aus der Recherche
     `DM_Compile` und das OutJob-Muster `WorkspaceManager:GenerateReport` mit
     `ObjectKind=OutputBatch`, `Action=Run`. Jeder Schritt läuft in `Try..Except` und schreibt
     eine eigene Datei `steps/NN_<schritt>.txt` (`ok …` oder `error: …`), am Ende `done.txt`.
     Python listet den Ordner nur und liest erst nach `done.txt` (oder dem Timeout), damit es nie
     eine Datei hält, die Altium gerade schreibt.
  4. **DRC und Validate über ein OutJob**, das Björn einmal anlegt (Design Rules Check und
     Electrical Rules Check); ein OutJob braucht ein Projekt, also bekommt ein einzelnes PcbDoc
     ein erzeugtes `cfx_check.PrjPcb`. Ausgewertet wird der DRC-Textbericht (`*.drc`); `diff`
     vergleicht zwei Berichte je Regel und Verstoß.
  5. **E26 mitprüfen:** `--save` lässt Altium die Kopie speichern; das Werkzeug listet die
     OLE-Ströme, die sich gegenüber `orig/` geändert haben.
- **Grund:** E23 (Entwicklerwerkzeug, kein `cfx`-Befehl). Ein Lauf darf Björns Dateien nie
  ändern, auch wenn ein Skriptschritt fehlschlägt; die Schrittdateien zeigen beim ersten Lauf
  genau, welcher unerprobte Aufruf (OutJob, Compile, Speichern eines PcbDoc) geht.
- **Alternativen:** `ScriptingSystem:RunScriptFile` mit der `.pas` allein (offiziell
  dokumentiert, aber nur aus Altium heraus belegt; bleibt Rückfall, wenn `RunScript` scheitert);
  DRC über einen eigenen PCB-Prozess statt OutJob (Prozessname und Parameter nicht dokumentiert,
  der dokumentierte Befehl öffnet einen Dialog); Fernsteuerung der Oberfläche per Tastendruck
  (zerbrechlich); Skript in Björns PCB-Projekt einbauen (ändert seine Projektdatei).

## E29 – M1a-Gate geschlossen, Prüfschleife F21 pausiert (17.12.2026)

- **Entscheidung:** M1a ist abgeschlossen. Das Gate gilt mit Björns Prüfungen in Altium als
  erfüllt statt über die Prüfschleife (L12): Claude hat den Ablauf der Vorlage an einer
  DA08_CPU-Kopie nur mit `cfx` ausgeführt, der Selbsttest der Vorlage ist grün, Altium öffnet
  die Ergebnisse ohne Meldung und Validate ist sauber (F26); der Guss ist abgenommen (F25). Die
  Prüfschleife F21 wird angehalten: `tools/altium_check.py` und der erfolgreiche `ping` bleiben
  im Repository, OutJob und `run` folgen erst, wenn ein Meilenstein den Vergleich mit Altium
  braucht. Die Klärung der Hals- und Landeregel (bisher „bis F21/F25“, E24) wandert nach M3
  (Pour wie Altium in der Wirkung, L34/L35).
- **Grund:** Björn (17.12.2026): „wozu? CopperFox soll nicht mit Altium kooperieren, sondern
  eigenständig sein“, dann „Pausieren, Gate schließen“. Was das Gate prüfen soll, ist mit F25
  und F26 von Hand geprüft; „geprüft über L12“ war der geplante Weg, nicht der Zweck. Weitere
  Arbeit an der Schleife hätte für M1a nichts Neues gezeigt.
- **Alternativen:** F21 zu Ende führen (OutJob anlegen, `run` auf den F25-Dateien) und erst dann
  das Gate schließen (bindet Björn ohne neuen Befund); das Werkzeug ganz entfernen (der
  Vergleich mit Altium kann in M2/M3 wieder nützlich sein, das Werkzeug kostet liegend nichts).

## E30 – `cfx fab`: Altiums Gerber-X2-Satz auf altium-monkeys Geometrie (17.12.2026)

- **Entscheidung:** `cfx fab PCBDOC` schreibt den Gerber-X2-Satz so, wie Altiums Ausgabe
  „Gerber X2 Files“ ihn benennt und attributiert. Die Geometrie der Lagen kommt unverändert aus
  altium-monkey (`fab().to_gerbers`); `copperfox.fab` wählt die Lagen aus, benennt sie
  (`<PcbDoc>_Copper_Signal_Top.gbr` …), setzt Altiums Datei-Attribute (`%TF.FileFunction` mit
  Signal/Plane, `%TF.Part` Single/CustomerPanel, `G04 Layer_Physical_Order`, `%TF.MD5`) und
  schreibt die Bohrdaten selbst als Gerber X2 (`PTH_Drill`, `NPTH_Drill`; altium-monkey kann nur
  Excellon), aus `fab().view().holes()`. Welche Lagen, wie viele Nachkommastellen, Profil und
  Bohrdateien: aus der Gerber-X2-Ausgabe im PrjPcb (`Record=GerberX2View`, `PlotX2.Set` mit
  Altiums V7-Lagen-IDs), sonst Vorgaben (alle Kupfer-, Druck-, Lötstopp- und Pastenlagen,
  Profil, Bohrungen). Ausgabeordner vorläufig wie Altium `Project Outputs for <Projekt>` neben
  dem PrjPcb oder `--out`; vorhandene Dateien nur mit `--force` (vorher Sicherung über
  `WriteSession`); Zip nur mit `--zip NAME` (F29 offen). Fehler von altium-monkey oder Bohrungen,
  die cfx nicht schreiben kann, führen zu Exit 2 ohne Ausgabe (L21); `--force` schreibt trotzdem
  und endet mit Exit 1. Das PcbDoc wird nur gelesen.
- **Begründung:** Gemessen 17.12. (`research/m2.md`): altium-monkeys Geometrie ist bei
  EtherCAT in allen Lagen gleich wie Altiums; was fehlte, waren Namen, Attribute, Auswahl und
  Bohr-Gerber. Damit ist EtherCAT ganz gleich (10/10, gleiche Dateinamen) und die beiden Nutzen
  zeigen nur noch die bekannten Geometrie-Lücken (L15–L20). Die Einstellungen aus dem PrjPcb zu
  lesen erfüllt L22 für Gerber X2, ohne dass Altium laufen muss.
- **Alternativen:** eigener Gerber-Schreiber (verwirft die gemessene Gleichheit von
  altium-monkeys Geometrie); altium-monkeys klassische Dateien (`.GTL` …) mit Excellon behalten
  (geht bei den Fertigern auch, ist aber nicht „wie Altiums Zip“, A14/F18); Upstream-Beitrag für
  Bohr-Gerber an altium-monkey (später möglich, blockiert M2 nicht).

## E31 – Sondertexte in `cfx fab` wie Altium: Datum aus der Ländereinstellung, `.Layer_ID` (17.12.2026)

- **Entscheidung:** `cfx fab` zeichnet `.Print_Date` und `.Print_Time` zum Ausgabezeitpunkt
  `--moment` (Vorgabe: jetzt, Ortszeit) im Kurzdatums- und Zeitformat der Windows-Ländereinstellung
  des Rechners, der die Ausgabe schreibt (`GetLocaleInfoEx`), wie Altium; `--date-format` und
  `--time-format` (Windows-Schreibweise, z. B. `dd.MM.yyyy`) gehen vor. Ohne Windows gilt das
  Format von Englisch (USA), wie Altiums Referenzen bei altium-monkey. Monats- und Tagesnamen
  werden abgelehnt (Exit 2). Die Werte gehen als Parameter an altium-monkey
  (`fab(parameters=…)`); `%TF.CreationDate` trägt denselben Zeitpunkt. `.Layer_ID` ersetzt cfx
  vor dem Zeichnen im gelesenen Dokument (nur im Speicher) durch die Lagennummer des Texts
  (Altiums alte Lagennummer, Top Layer = 1); auf anderen Lagen mit Hinweis im Log, weil nur
  Top Layer gegen Altium belegt ist. Das Log nennt Datum, Uhrzeit, Format und Quelle.
- **Begründung:** Gemessen 17.12. (`research/m2.md`): Altium schreibt „12.12.2026“ (deutsche
  Ländereinstellung), altium-monkey fest „12/12/2026“; `.Layer_ID` zeichnet Altium als „1“,
  altium-monkey wörtlich. Mit beidem sind Kupfer oben beider Nutzen und die Datumsstellen gleich
  wie Altiums Zips. Die Ländereinstellung zu lesen statt ein Format fest einzubauen bildet
  Altiums Verhalten nach; `--moment` macht Ausgaben wiederholbar (Gate-Tests).
- **Alternativen:** festes deutsches Format (falsch auf anderen Rechnern, Altium richtet sich
  nach Windows); Upstream-Änderung in altium-monkey (später möglich; dessen Formatierung ist
  absichtlich die US-Form seiner Referenzen); `.Layer_ID` als Lagenposition im Aufbau (für Top
  gleich, für andere Lagen unbelegt – offen in F30).

## E32 – Nutzen: Kupferlagen der eingebetteten Platine nach Lage im Aufbau, als Anpassung in cfx (17.12.2026)

- **Entscheidung:** `cfx fab` ordnet beim Nutzen die Kupferlagen jeder eingebetteten Platine den
  Kupferlagen des Nutzens nach ihrer Lage im Aufbau zu (oben nach unten), wie Altium.
  Umsetzung als schmale Anpassung in `copperfox.fab.panel_layers`: Während `cfx fab` zeichnet,
  ersetzt ein Kontextmanager altium-monkeys Laden der Kindplatine
  (`embedded_boards._Composition._load_child`) und gibt eine Kindplatine zurück, die zwischen
  ihren Schlüsseln und denen des Nutzens übersetzt (`layer`, `panel_token`); danach ist alles wie
  vorher. Nur bei gleicher Zahl der Kupferlagen und gleicher Art (Signal/Plane) an jeder
  Stelle; sonst bleibt altium-monkeys Zuordnung, mit Hinweis im Log. Fehlen die Innereien
  (andere altium-monkey-Version), meldet cfx für Nutzen einen Fehler (Exit 2) statt still
  falscher Innenlagen. Geprüft mit altium-monkey 2026.11.26 (gepinnt).
- **Begründung:** Gemessen 17.12. (`research/m2.md`): Im DA08_CPU-Nutzen heißen die Innenlagen
  MID5/MID6, in der Platine MID1/MID2; altium-monkey ordnet nach Schlüssel zu und lässt das
  Kupfer der Innenlagen weg. Mit der Anpassung sind beide Innenlagen innerhalb 2,5 µm gleich
  wie Altiums Zip, der Nutzen 16/17. Die Änderung ist auf zwei Methoden begrenzt, durch Tests
  und den Gate-Test abgesichert und fällt weg, sobald altium-monkey selbst so zuordnet.
- **Alternativen:** Innenlagen der Kindplatine selbst ausgeben und in die Gerber-Dateien des
  Nutzens einfügen (eigener Gerber-Zusammenbau, viel mehr Code und Fehlerquellen); auf einen
  Upstream-Fix warten (blockiert M2; ein Issue an altium-monkey ist trotzdem sinnvoll, öffentlich,
  daher nur mit Björns Zustimmung); die Lagen im gelesenen Dokument umbenennen (greift tiefer in
  den Lagenaufbau ein als zwei Methoden).

## E33 – Abweichungen von Altiums Zeichnung in cfx korrigieren, gebündelt in einem Modul (30.12.2026)

- **Entscheidung:** `copperfox.fab.altium_drawing` korrigiert vier Unterschiede zwischen
  altium-monkey 2026.11.26 und Altiums Filmen: logische Designatoren bei
  `DESIGNATORDISPLAYMODE=1` (L17), leere Pad-Zeilen (L19), Bemaßungslinien auf Paste und Lötstopp
  samt Dezimalzeichen (L20), Plane-Kupfer des Nutzens über eingebetteten Platinen (L16). Wo es
  geht, wird das gelesene Dokument im Speicher geändert (nie gespeichert); nur Laden der
  Kindplatine und Bemaßung werden während des Zeichnens ersetzt, wie bei E32. Fehlen die
  Innereien, meldet cfx bei Nutzen und Bemaßungen einen Fehler (Exit 2).
- Das Dezimalzeichen kommt aus der Windows-Ländereinstellung, `--decimal-separator` überschreibt es.
- **Nicht nachgebildet:** Altiums Sehnen statt Bögen (L48) und der Pullback-Strich außerhalb der
  Platine. Beides ändert an der gefertigten Platine nichts; cfx ist bei Bögen genauer.
- **Begründung:** Messungen in `research/m2.md`, Schritt 5.
- **Alternativen:** Upstream-Fix abwarten (blockiert M2); altium-monkey forken (Pflegeaufwand).
