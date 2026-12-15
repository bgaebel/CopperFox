# Ideen-Eingang

Unbewertet. Beim Bewerten: in Anforderung (A), Meilenstein-Arbeit (roadmap) oder „verworfen“ mit
Grund überführen und hier abhaken.

- [ ] Ausrichten auch gegen ein Gehäuse-STEP (Stecker zur Gehäuseöffnung, Befestigungsloch zum Dom)
- [ ] Doku-Seite je Projekt: Schaltplan-SVG zoombar, Stückliste, 3D, Schnittstellendokument,
      Inbetriebnahme, Änderungsverlauf aus Git; lokal oder auf eigenem Server
- [ ] MCP-Server um `cfx`, damit Claude Schritte als Werkzeuge mit strukturierten Ergebnissen aufruft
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
      `CompDescr` fehlt im FileHeader bis zum nächsten Speichern (alles in `cfx` umgangen, 15.12.)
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
- [ ] Viewer: Lagenfarben aus Altiums Systemeinstellungen oder einer eigenen Farbdatei lesen statt
      fest im Code; aktive Lage nach oben holen wie in Altium
