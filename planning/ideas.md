# Ideen-Eingang

Unbewertet. Beim Bewerten: in Anforderung (A), Meilenstein-Arbeit (roadmap) oder „verworfen“ mit
Grund überführen und hier abhaken.

- [ ] Ausrichten auch gegen ein Gehäuse-STEP (Stecker zur Gehäuseöffnung, Befestigungsloch zum Dom)
- [ ] Doku-Seite je Projekt: Schaltplan-SVG zoombar, Stückliste, 3D, Schnittstellendokument,
      Inbetriebnahme, Änderungsverlauf aus Git; lokal oder auf eigenem Server
- [x] MCP-Server um `cfx`, damit Claude Schritte als Werkzeuge mit strukturierten Ergebnissen aufruft
      → umgesetzt als `cfx mcp` (E25, 16.12.2026)
- [ ] Lese-Werkzeuge im MCP-Server (und als `cfx`-Befehle): Bauteile, Netze, Polygone, Lagenaufbau,
      offene Verbindungen eines PcbDoc abfragen, damit Claude vor dem Schreiben nachsehen kann
      (16.12.2026)
- [ ] Bedienung: Altium-Tastenkürzel und -Farbschema als Vorgabe, Mausbelegung (Rechte Taste ziehen = schieben)
- [ ] `tools/format_diff.py`: zwei Altium-Dateien Strom für Strom vergleichen (Format-Lücken klären)
- [ ] Übergangslösung bis M1: DelphiScripts per Altium-Kommandozeile starten, damit Claude schon jetzt
      ausführen kann (nur falls M1 sich verzögert)
- [ ] Visueller Vergleich zweier Revisionen (Schaltplan und PCB) als Bild-Diff
- [ ] `roundtrip.py --reencode` auch für SchDoc/SchLib (Records aus den Objekten statt aus den
      gespeicherten Feldern zusammensetzen), um den Schaltplan-Encoder ohne Änderung zu prüfen
- [ ] Fehler und Wünsche an altium-monkey melden (Issue auf Englisch): nach reinem Löschen bleibt
      die alte `PrimitiveGuids`-Tabelle stehen; öffentliche Löschfunktion für Bahnen/Vias fehlt;
      `add_via`-Vorgaben weichen von Altiums `eCreate_Default` ab; SchLib-Symbole mit `:` im Namen;
      Nutzen: Innenlagen der eingebetteten Platine nach Lage im Aufbau statt nach Namen zuordnen;
      `.Layer_ID` ersetzen; `.Print_Date` im Datumsformat der Ländereinstellung; PcbLib:
      Footprint-Katalog (`ComponentParamsTOC`) als ein Block wie Altium, STEP-Hüllquader nur aus
      den Solids, `identifier=""` wird zum Footprint-Namen, `add_embedded_model` ohne Drehung des
      Körpers; SchLib: Komponenten-Record neuer Symbole ohne `PartIDLocked`/`AllPinCount`,
      `CompDescr` fehlt im FileHeader bis zum nächsten Speichern (alles in `cfx` umgangen, 15.12.);
      PcbDoc: `RegionVertex` ohne x/y (Regions6-Kinder lassen sich nicht über die öffentliche
      Schnittstelle bewegen), Classes6 wird beim Speichern ganz neu kodiert, Eigenschaften
      ShapeBasedRegions6 nur über Rohbytes änderbar, keine Funktion zum Verschieben/Spiegeln
      eines platzierten Bauteils (alles in `pose.py` umgangen, 15.12.)
- [ ] Altium-History (`History\*.PcbDoc.Zip`) als Testquelle: zu jedem Skriptlauf das Vorher-/
      Nachher-Paar automatisch finden und für Regressionstests nutzen
- [ ] M7 Antippen: kleine oder verdeckte Bohrungen (Mulden, Bohrungen unter dem Gehäuse) per
      Zoom, Schnittansicht oder Auswahlliste erreichbar machen; eine Bohrung aus zwei
      Halbzylinder-Flächen als eine Achse erkennen
- [ ] Prüfung „Objekte außerhalb der Platine“ (Texte, Pads, Bahnen jenseits des Umrisses) für
      `cfx check`; Anlass: DA08_CPU-Bestückungsdruck nach dem Verkleinern der Platine
- [ ] Bauteilsuche wie Altiums Manufacturer Part Search: Altiums Suche hängt an Altium 365 und hat
      keine offene Schnittstelle; möglich wären eigene Abfragen über Octopart/Nexar, DigiKey,
      Mouser oder LCSC (jeweils mit eigenem API-Schlüssel) – Frage von Björn, 14.12.2026
- [ ] Viewer: verknüpfte Bilder (Firmenlogo im Schriftfeld) selbst laden; Mindest-Strichbreite
      1 Pixel wie Altium; Datum/Uhrzeit-Sondertexte im Schriftfeld füllen
- [ ] `normalize_libs.py` der Vorlage schreibt den Auftrag mit `errors='replace'` in Windows-1252:
      Werte mit Zeichen außerhalb dieses Zeichensatzes (z. B. „Ω“) kommen als „?“ an; besser
      UTF-8 mit Kennung oder eine Warnung (Vorlagen-Repo)
- [ ] `tools/compare_lib.py`: Option, auch GUID-Felder (Vault, UniqueID) zu vergleichen
- [ ] Regel für die Reihenfolge in mehrteiligen Symbolen, die Altiums Editor beim Öffnen zeigt,
      und für das Umordnen der Parameter im Symbol `LibRef0` (21 Fälle, `research/m1a.md`) –
      mit mehr Referenzen klären, z. B. über die Prüfschleife in Altium (F21)
- [ ] SchDoc-Lesen absichern: `Weight=` im FileHeader mit der Zahl gelesener Records
      vergleichen und bei Abweichung warnen (beschädigte Datei mit Nullen mitten im Stream wird
      heute ohne Meldung gelesen; `cfx` verliert dabei nichts, Prüfung 15.12.2026)
- [ ] Viewer: Lagenfarben aus Altiums Systemeinstellungen oder einer eigenen Farbdatei lesen statt
      fest im Code; aktive Lage nach oben holen wie in Altium
- [ ] `cfx pcb place`: Altiums Autoposition von Designator und Comment beim Drehen nachbauen
      (braucht Altiums Textmaße, L13); heute bleibt der Versatz, das Protokoll nennt die Teile
- [x] `USEDBYPRIMS` in Board6 und andere abgeleitete Daten nach `cfx pcb place` nachführen (L7)
      → nach M2/M3 verschoben, dort selbst berechnen (E26, 16.12.2026)
- [ ] Prüfschleife (F21): ein mit `cfx pcb place` gespiegeltes Bauteil mit gepaarten
      Mechanik-Lagen und einer Region in Altium öffnen und mit Altiums eigenem Spiegeln vergleichen
- [ ] `cfx pcb route` und `cfx pcb place`: warnen, wenn danach Polygone veraltet sind (neue
      Bahnen/Vias im Polygon ohne Repour), und `cfx pcb repour` vorschlagen; ein veralteter Pour
      täuscht Verbindungen vor (Erhebung pour-gnd, 16.12.2026)
- [ ] `tools/make_fab.py`: bei ungegossenen oder veralteten Polygonen mit Fehler abbrechen statt
      nur zu warnen (heute Exit 0)
- [ ] Vorlage (`gnd_flaechen.py` u. a.): Lagen nicht fest 1/2/3/32 annehmen, sondern aus dem
      Lagenaufbau lesen wie `cfx pcb pour-gnd` (Vorlagen-Repo, mit L9)
- [ ] Pour-Kern: Rundungen von Pads und Vias mit so wenigen Ecken wie Altium (ARCRESOLUTION),
      heute etwa dreimal so viele Ecken wie Altiums Pour bei gleicher Fläche
- [ ] `cfx lib create-parts`: Befehl `PINTYP|<LibRef>|<Pin>|<Elektrisch 0-7>` fehlt. Die Vorlage hat
      ihn am 16.12.2026 00:37 in `CreateLibParts.pas` ergänzt (Commit e077ab5, `build_modul.py`,
      DA08_Mainboard_Rev20 F39), nach der Portierung; `cfx` meldet die Zeile als „unknown line“
      (Exit 1, Typen nicht gesetzt). Umgangen in der Vorlage (L9, 16.12.2026): `build_modul.py`
      schreibt die Typen als `PINTYPE` in einen eigenen Auftrag für `cfx lib normalize`
      (`modul_pintyp_job.txt`, `pintyp_job.txt`). Entscheiden: so lassen oder `PINTYP` in
      `create-parts` nachziehen (dann wieder ein Auftrag)
