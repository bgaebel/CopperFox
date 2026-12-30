# M0 Punkt 7: Lückenliste (14.12.2026)

Was CopperFox braucht (A1–A13, Gates M1–M8), altium-monkey 2026.11.26 aber nicht oder nur
teilweise liefert, mit Aufwand je Lücke.

## Methode

- Workflow `m0-gap-list` (Claude Code, 14.12.2026): sieben Bereiche (Schaltplan, PCB-Objekte,
  Regeln/DRC, Polygon Pour, Fertigung, Viewer/3D, Projekt/Libraries/Linux). Je Bereich ein Agent, der
  den Quelltext von altium-monkey liest und an den echten Dateien (DA08, Vorlage, Libraries) nur
  lesend prüft; je Bereich ein Gegenprüfer, der jede Lücke zu widerlegen versucht und Aufwand und
  Schwere korrigiert; zum Schluss eine Vollständigkeitsprüfung gegen A1–A13, M1–M8 und diese
  Datei. 15 Agenten, rund 1060 Werkzeugaufrufe.
- Ergebnis: 124 Einträge, keiner ganz widerlegt, viele abgeschwächt („teilweise“). Unten
  zusammengelegt, wo mehrere Bereiche dieselbe Arbeit gemeldet haben.
- Belege (Skripte, Messungen, Testdateien): `C:\Users\bjoern.gaebel\CopperFox-work\m0-gaps\`
  (`result.json` mit allen Einträgen, Belegen und Begründungen; je Bereich ein Ordner). Keine
  DA08-Daten im Repository (E8).
- **Aufwand** in Wochen Teilzeit wie in `roadmap.md`, geschätzt: was CopperFox selbst bauen oder
  reparieren muss. Nur die Lücke, ohne Bedienoberfläche. Bereiche gegengeprüft, aber Schätzung
  bleibt Schätzung; die Summen sind die Summe der Spannen (obere Summe ist pessimistisch).
- **Schwere:** Blocker = ohne sie ist ein Gate nicht zu bestehen; groß = viel Handarbeit oder
  Anforderung nur teilweise erfüllt; klein = Optik oder selten.

## Kurzfazit

1. **Das Dateiformat ist kein Hindernis.** Lesen, unverändert Schreiben, Anlegen neuer Objekte
   und Bibliotheken, Gerber/Bohrdaten und STEP-Auslesen funktionieren (Punkte 2–6). Alle 602
   SchDoc/PcbDoc-Dateien unter `_Entwicklung` sind OLE-Dateien, die altium-monkey liest.
2. **altium-monkey ist eine Datei- und Ausgabeschicht, kein Bearbeitungs- und Rechenkern.** Es
   fehlen: Objekte löschen und verschieben (sauber, mit allen Tabellen), Update PCB (ECO),
   Update from Libraries, Repour, DRC, Konnektivität/Luftlinien, ERC, Undo und ein
   editortauglicher Objektkern. Änderungen an Bauteilen, Netzen, Klassen und Polygonen gehen beim
   Speichern sogar **still verloren** (L4).
3. **Die Roadmap ist zu knapp.** Die Lücken ergeben zusammen rund **65–135 Wochen** Teilzeit,
   ohne Bedienoberfläche; `roadmap.md` rechnet 34–54 Wochen für M0–M7. Am stärksten unterschätzt
   sind M1 (4–6 geplant, Lücken 20–40) und M3 (5–8 geplant, Lücken 12–25).
4. Für die **Go/No-Go-Entscheidung** (Punkt 9) heißt das: technisch machbar, aber deutlich
   größer als geplant. Die Entscheidung braucht Björns Bewertung von Umfang und Reihenfolge
   (F11).

## Lücken nach Meilenstein

Spalte „Herkunft“: Kennungen der Einzelbefunde in `result.json` (`sch-`, `pcb-`, `rules-`,
`pour-`, `fab-`, `view3d-`, `project-`, `crit-` = Vollständigkeitsprüfung).

### M1 Direkt schreiben (Roadmap 4–6 Wochen)

| Nr | Lücke | Schwere | Wochen | Herkunft |
| --- | --- | --- | --- | --- |
| L1 | PCB-Objekte löschen (Bahn, Via, Bogen, Pad, Fläche, Region, Bauteil, Netz, Polygon; PcbLib-Footprints) mit allen Index-Tabellen (`PrimitiveGuids`, `UniqueIDPrimitiveInformation`); keine öffentliche Funktion, eigene Umgehung aus Punkt 4 nur für Bahnen/Vias | Blocker | 2–4 | pcb-1, pcb-2, pcb-16, pcb-17, crit-2, project-3 |
| L2 | Bauteil auf der Platine verschieben, drehen, auf die Unterseite legen, sperren – samt Pads, Texten, Body; keine Funktion | Blocker | 1,5–3 | pcb-3, view3d-1, project-3, pcb-15 |
| L3 | Bauteil im Schaltplan verschieben, drehen, spiegeln (Pins und Grafik mitführen); nur `location` setzen macht die Datei still inkonsistent. Prototyp liegt vor (`m0-gaps\sch\edit_ops.py`, Rücksprung byte-gleich) | Blocker | 1–2 | sch-1 |
| L4 | Text-Records (`Components6`, `Nets6`, `Classes6`, `Polygons6`): Änderungen gehen beim Speichern still verloren oder brauchen private Merker | groß | 0,5–1 | pcb-4, pour-5, project-18 |
| L5 | Update PCB aus dem Schaltplan (ECO): Bauteile, Netze, Verknüpfung über UniqueID, Netz-/Bauteilklassen, Regeln aus Parameter Sets, Rooms; Klassen- und Regel-Schreib-API | Blocker | 5–9 | pcb-8, project-1, project-2, project-12, project-17, rules-9, rules-10, pcb-5, crit-9 |
| L6 | Update from Libraries (Symbole und Footprints) und Auflösung über die Libraries; Mechaniklagen beim Platzieren nach Nummer statt Lagenart | groß | 3–6 | sch-9, pcb-9, project-4, pcb-6 |
| L7 | Abgeleitete Daten nach Änderungen veraltet (`Connections6`, Netzlängen, DrillManager, PadViaCache, gespeicherte DRC-Verstöße); Schwere hing an F10; Altium öffnet die Dateien ohne Meldung (F10 bestanden), also vor allem Anzeige und Berichte | groß | 0,5–2 | pcb-11, rules-12 |
| L8 | PlaceFromNetlist vollständig nachbilden: automatische Junctions (Regel an 47 Blättern bestätigt), Designator/Comment-Autoposition (Schaltplan und PCB), Blattnummern | groß | 2–4 | sch-2, sch-3, sch-10, pcb-7, project-16 |
| L9 | Restliche DelphiScripts der Vorlage portieren (u. a. `GndFlaechen.pas`, das einen Repour macht) und Vorlage auf CopperFox umstellen | Blocker | 1,5–3 | crit-1 |
| L10 | MCP-Server und `cfx`-Befehlsgerüst | groß | 0,5–1 | crit-8 |
| L11 | Schreibschutz: offenes Dokument in Altium/Editor erkennen, Git-Stand vorher sichern (CLAUDE.md-Regel) | groß | 0,5–1 | crit-3 |
| L12 | Automatische Gegenprüfung in Altium (öffnen, Validate, DRC, OutJob per Skript) als Regressionsschleife – entlastet Björn von Einzelprüfungen wie F8–F10 | groß | 0,5–1 | crit-4 |
| L13 | Kleine Fehler: Schaltplan-Records neu erzeugter Objekte unvollständig, `add_via`-Vorgaben, PrjPcb-Schreiben sortiert Abschnitte um | klein | 0,5–1,5 | sch-12, pcb-12, project-8 |
| L14 | Wartungs-, Lizenz- und API-Risiko altium-monkey (ein Maintainer, Alpha, interne Felder genutzt): Version festhalten, Anpassungsschicht, Upstream-Issues | groß | 1–2 | project-11 |
| | **Summe M1** | | **20–40** | |

### M2 Fertigung (Roadmap 2–4 Wochen)

| Nr | Lücke | Schwere | Wochen | Herkunft |
| --- | --- | --- | --- | --- |
| L15 | Nutzen: Innenlagen der eingebetteten Platine nach Lage im Aufbau statt nach Namen zuordnen (Punkt 5) | Blocker | 0,5–1,5 | fab-1 |
| L16 | **Erledigt 30.12.2026 (E33).** Nutzen mit Plane-Lagen: Pullback und Split-Linien fehlen im Negativfilm; Plane-Film nicht gegen Altium geprüft; `compare_gerber.py` liest keine `%AB`-Blöcke | groß | 1,5–4 | fab-2, pour-9, fab-16 |
| L17 | **Erledigt 30.12.2026 (E33).** Logische Designatoren (Mehrkanal) in der Ausgabe ignoriert | groß | 0,3–1 | fab-3 |
| L18 | Sondertexte und Ländereinstellung: `.Layer_ID`, Datum und Dezimalzeichen wie Altium | klein | 0,3–0,8 | fab-4, fab-10 |
| L19 | **Erledigt 30.12.2026 (E33).** Lötstoppöffnung zweier Exposed Pads fehlt (AnalogBoard; Referenz passt evtl. nicht zum Stand) | groß | 0,5–1,5 | fab-12 |
| L20 | **Erledigt 30.12.2026 (E33).** Bemaßung auf der Pastenlage des Nutzens fehlt | klein | 0,3–0,8 | fab-11 |
| L48 | **Geklärt 30.12.2026, keine Änderung: Altium nähert Bögen mit Sehnen an, cfx schreibt echte Bögen.** Logo-Flächen (Regionen) im Bestückungsdruck: Altium zeichnet sie an den Kanten einige µm größer (DA08_CPU-Nutzen, Bauteil N1, 364 Stellen, zusammen 0,49 mm²; gefunden 17.12.2026) | klein | 0,1–0,3 | M2 Schritt 3 |
| L21 | Stille Fehler: Ausgabe meldet „written“ trotz Board-Fehlern, leere Pick-and-Place ohne Meldung, fremde OLE-Datei als leere Platine | groß | 0,2–0,4 | fab-18, fab-15, crit-12 |
| L22 | OutJob-/PrjPcb-Ausgabeeinstellungen in Fab-Optionen übersetzen (OutJob läuft sonst nur mit Altium) | groß | 1–2 | fab-6 |
| L23 | Altiums Gerber-X2-Paket nachbilden (Bohrdaten als Gerber, Namen `<stem>_<Funktion>.gbr`, Zip, X2-Funktion des Bohrplans) – nur falls der Fertiger es verlangt (F12) | klein | 0,6–1,7 | fab-5, fab-19 |
| L24 | Stückliste wie Altiums BOM (gruppiert, Spalten, Excel), ActiveBOM | groß | 0,5–1,5 | fab-9 |
| L25 | Pick and Place: nur Altiums neues Format, gegen Altium-Ausgabe ungeprüft | klein | 0,3–1 | fab-15 |
| L26 | Varianten: lesen vorhanden, Bauteil-Variationen nicht schreibbar, an echten Daten ungeprüft | klein | 1–2 | fab-17, project-13 |
| L27 | Weitere Formate, nur bei Bedarf (F12): IPC-2581 vorhanden, aber ungeprüft (0,2–0,5); IPC-D-356 (0,8–1,5); Testpunkt-Bericht (0,2–0,4); ODB++ (4–8) | klein | 0,2–10,4 | crit-10, fab-14, crit-11, fab-13 |
| | **Summe M2** (Gate-Kern L15–L21: 3,5–10) | | **7–29** | |

PDF-Drucke (fab-7, 1,5–3) und STEP-Export der bestückten Platine (L41) sind in M2 geplant,
passen aber besser zu M4/M5 (gleiche Zeichenschicht) bzw. M7 (gleicher Platinenkörper); sie
stehen unten bei „Übergreifend“ und M7.

### M3 Pour und DRC (Roadmap 5–8 Wochen)

| Nr | Lücke | Schwere | Wochen | Herkunft |
| --- | --- | --- | --- | --- |
| L28 | Repour: altium-monkey macht keinen Repour (nur Definition lesen und gespeichertes Ergebnis ausgeben); Inseln, Hälse, Thermals, Abstände nach Regeln | Blocker | 2–4 | pour-1 |
| L29 | Regel-Scope auswerten: `InLayerClass` fehlt, Objektpaare für Pour und DRC; nicht auswertbare Regeln werden still übersprungen | Blocker | 0,5–1 | rules-3, pour-3 |
| L30 | Konnektivität über Kupfer inkl. Pour: Luftlinien, Un-Routed Net, `Connections6`, Totkupfer, verhungerte Thermals (heute nur private Hilfsfunktion; Prototyp trifft Altiums Zählung) | Blocker | 2–4 | pcb-10, view3d-6, rules-4, pour-11 |
| L31 | DRC-Kern (Objektmodell, räumlicher Index, Befundliste) und Prüfer für Clearance, Kurzschluss, Platinenrand | Blocker | 2–4 | rules-1, rules-2 |
| L32 | Fertigungs- und Bestückungsprüfer mit Altium-Semantik (Bohrungen, Lötstopp, Silk, Abstände Bauteile …) | Blocker | 2–4 | rules-5 |
| L33 | Abgleich mit Altium: DRC-Bericht und gespeicherte Verstöße lesen, eigener Bericht für Claude, Fehlerplatinen fürs Gate, `RULESETTOCHECK`, Regelwerte, Keepouts in der FabView | groß | 1,7–3,4 | rules-6, rules-11, rules-17, rules-7, rules-13, rules-15 |
| L34 | Pour gegen Altium kalibrieren (Bögen mit 0,5 mil angenähert, Relief-Löcher als Sechsecke): Toleranz hängt an F13 | klein | 0,5–2 | pour-2, rules-16 |
| L35 | Pour zurückschreiben, veralteten Pour erkennen und Repour auslösen, schraffierter Pour, Cutout-Bögen | groß | 1,4–3 | pour-4, pour-7, pour-8, pour-6 |
| L36 | Weitere Regelarten ohne Prüfer (nicht in Björns DRC-Satz), nur bei Bedarf | klein | 1–3 | rules-14 |
| | **Summe M3** (ohne L36: 12–25) | | **13–28** | |

### M4–M6 Viewer und Editoren (Roadmap 3–5, 5–8, 8–12 Wochen)

| Nr | Lücke | Schwere | Wochen | Herkunft |
| --- | --- | --- | --- | --- |
| L37 | Editor-Kern für Schaltplan und PCB: Undo als Befehlsliste (Rücksprung byte-gleich nachgewiesen), räumlicher Index, Änderungsmeldung, Szene mit Teil-Neuzeichnen (heute nur Vollbild-SVG/Paint-IR; Kopie des Dokuments 0,6 s, Speichern 2 s) | Blocker | 4–7 | sch-5, pcb-13, view3d-2 |
| L38 | Viewer M4: Qt-Ausgabe der Paint-IR, Trefferprüfung/Bounds, Altium-Lagenfarben, verknüpfte Bilder, Ladezeit großer Blätter | klein | 1,5–3,7 | view3d-3, view3d-4, view3d-10, view3d-11, crit-13 |
| L39 | Schaltplan-Editor M5: einzelne Objekte neu zeichnen; Drähte ziehen/teilen/zusammenfassen mit Verbindung; ERC/Validate nach der Matrix der PrjPcb; Annotation; Kopieren/Einfügen; Sheet Entries abgleichen; Bauteil-Index (A5); DbLib/Vault (nur bei Bedarf) | Blocker (ERC, Drähte) | 8–17 | sch-11, view3d-5, sch-4, sch-6, project-7, sch-7, project-6, sch-8, sch-13, project-5, project-14, sch-14 |
| L40 | PCB-Editor M6: Routing-Werkzeug (45°/90°, Lagenwechsel mit Via, Fangen, Netz übernehmen, Schleifen entfernen), Online-DRC, Pour-Laufzeit, Bemaßungen | Blocker | 5–10,5 | crit-5, rules-8, pour-10, pcb-14 |
| | **Summe M4–M6** | | **18–38** | |

### M7 3D und Ausrichten (Roadmap 5–8 Wochen)

| Nr | Lücke | Schwere | Wochen | Herkunft |
| --- | --- | --- | --- | --- |
| L41 | STEP-Export der bestückten Platine mit Platinenkörper (Umriss, Aufbaudicke, Bohrungen) und optional Kupfer/Lötstopp/Druck | groß | 2–4 | fab-8, view3d-7, view3d-9, view3d-12 |
| L42 | Ausrichte-Löser für A12 (bündig, fluchtend, Abstand, konzentrisch) mit Gehäuse-STEP als Bezug; Bauteillage zurückschreiben über L2 | Blocker | 1,5–3 | crit-6 |
| L43 | 3D-Kleinigkeiten: Pose als Transformationsmatrix, Body-Kopien im Nutzen, extrudierte/Zylinder-/Kugel-Bodies als Volumen | klein | 0,3–0,9 | view3d-8, view3d-13, view3d-15 |
| | **Summe M7** | | **4–8** | |

### Übergreifend

| Nr | Lücke | Schwere | Wochen | Herkunft |
| --- | --- | --- | --- | --- |
| L44 | Linux-Prüfpaket: Pfade mit abweichender Groß-/Kleinschreibung werden still ausgelassen, Schriften (Arial/Times), ICU, Binärdatei von `wn-geometer`, Wheels | klein | 0,8–2 | project-9, project-10, view3d-14 |
| L45 | Doku-Werkzeug `cfx docs` (A8) – hat in der Roadmap keinen Meilenstein | groß | 1,5–3 | crit-7 |
| L46 | PDF-Drucke für Schaltplan und PCB | groß | 1,5–3 | fab-7 |
| L47 | Workspace (`.DsnWrk`) lesen | klein | 0,1–0,3 | project-15 |
| | **Summe übergreifend** | | **4–8** | |

**Gesamt:** M1 20–40, M2 7–29 (Kern 3,5–10), M3 13–28, M4–M6 18–38, M7 4–8, übergreifend 4–8
→ **67–152 Wochen**; ohne Bedarfs-Posten (L27 außer IPC-2581-Prüfung, L36, L26, DbLib/Vault)
etwa **65–135 Wochen**. Dazu kommt die Bedienoberfläche von M4–M7.

## Nachgewiesen vorhanden (keine Lücke)

- Rundlauf aller vier Dateitypen, `job.txt` in SchDocs, Routing in PcbDocs, Gerber/Bohrdaten,
  STEP-Auslesen (Punkte 2–6).
- Neue Libraries anlegen: `PcbLibBuilder` (Footprint, Pads, Bahn, eingebettetes STEP mit
  Drehung, Component Body) und `AltiumSchLib` (Symbol, Pins, Footprint-Verknüpfung) – gespeichert
  und wieder gelesen; Prüfung in Altium offen (F14).
- Neues PcbDoc mit Umriss, Lagenaufbau, Mechaniklagen; Nutzen anlegen
  (`add_embedded_board_array`).
- Mehrkanal-Übersetzung: DA08_AnalogBoard mit 285 Designatoren gleich mit dem PcbDoc.
- Netz hervorheben von der Datenseite (`get_net_primitives`, `sources_for_net`), IPC-2581-Ausgabe,
  Varianten lesen, Starrflex-Datenmodell (Substacks, Bend Lines; ohne Testplatine).
- Schaltplan-Objekte aus dem Objektzustand neu kodiert: 889/981 Objekte gleich, die übrigen
  betreffen nur neu erzeugte Objekte (L13); geänderte Objekte behalten ihren Roh-Record.
- Alte Altium-Dateien 2017–2019 lesbar; ASCII- und Protel-Binärformate lehnt altium-monkey ab
  (kommen bei Björn nicht vor).

## Kandidaten für Upstream-Issues (altium-monkey)

L1 (Löschen samt Tabellen), L2/L3 (Bauteile umsetzen), L4 (Text-Records), L8 (Auto-Junctions,
Autoposition), L13, L15, L18, L21 (stille Fehler), L29 (`InLayerClass`), dazu die Punkte aus
`ideas.md`. Ein Issue spart nur Aufwand, wenn der Maintainer es übernimmt (L14).

## Vorschläge für die Roadmap (Entscheidung Björn, F11)

1. **M1 teilen:** M1a „Vorlage ohne DelphiScripts“ (L1–L4, L9–L13; etwa 8–15 Wochen) und M1b
   „Update PCB und Libraries“ (L5–L8; etwa 10–20 Wochen). Autopositionen und Update from
   Libraries können später kommen.
2. **ERC** (in L39) nicht in M1: das M1-Gate prüft mit Altiums Validate. ERC ohne Altium wird erst
   für das M5-Gate und vor M8 nötig.
3. **M2 schärfen** auf Gerber, Bohrdaten, Pick and Place, BOM (etwa 5–10 Wochen); PDF zu M4/M5,
   STEP-Export zu M7; weitere Formate nur nach F12.
4. **M3** auf 12–25 Wochen anheben oder den Umfang begrenzen (F13): DRC nur auf Björns
   Regelsatz (rund 15 Arten aus seinen DRC-Berichten); DRC auf Altiums gespeichertem Pour statt
   eigenem Repour wäre eine Entscheidung (E-Nr.).
5. **Konnektivität (L30) und Editor-Kern (L37) einmal bauen** und in M3, M4, M5, M6 nutzen; ohne
   sie wird M6 deutlich teurer.
6. **Repour früher:** `GndFlaechen.pas` der Vorlage macht schon in M1 einen Repour (L9 braucht L28) –
   oder CopperFox warnt in M1 nur und überlässt den Repour Altium (F15).
7. **A8 Doku-Werkzeug** (L45) einem Meilenstein zuordnen, z. B. nach M4.
8. **Altium-Prüfschleife (L12) früh in M1**, solange das Abo läuft (E5).

## Antworten Björn (14.12.2026)

- **Zeit (F11, E12):** Die Wochen sind nur Orientierung; es zählen die Features. Die Liste bleibt
  als Feature-Liste; die Vorschläge oben zum Umbau der Roadmap sind als F17 offen.
- **Fertigung (F12, A14):** Gerber X2 als Zip wie Altiums Export (17 Dateien, `research/m0.md`).
  L23 wird Pflicht für M2; L24, L25, L27 nur bei Bedarf. Gate-Platinen: F18.
- **Pour und DRC (F13, A15):** nicht deckungsgleich, aber wie Altium in der Wirkung;
  Verbesserungen erwünscht. L28–L36 bleiben, das Gate wird nach Wirkung statt Byte-Gleichheit
  formuliert.
- **Umfang (F16, A16):** Starrflex und Flex möglich (Datenmodell vorhanden, Testplatine fehlt);
  Varianten (L26) und DbLib/Vault zurückgestellt; Plane-Lagen im Nutzen (L16) zuerst auch, dann doch in M2 (F20, A17).
- **F14:** alle Testdateien in Altium ohne Befund – Bauteile im Schaltplan verschieben/drehen,
  Bauteil auf der Platine verschieben, Regel anhängen, Polygon-Record neu schreiben, PrjPcb und
  neue Libraries schreiben funktionieren als Datei. Die Lücken L1–L4 bleiben (fehlende
  öffentliche Funktionen, private Flags), aber das Format ist auch dort kein Hindernis.
- **Stand M1a, 15.12.2026 (`cfx pcb place`, E22):** L2 geschlossen – Bauteile verschieben,
  drehen, spiegeln, sperren mit allen Kindern, gegen zehn Altium-Läufe gleich
  (`research/m1a.md`). L4 für `Components6` und `Classes6` gelöst (nur die Felder, die
  `place` ändert; Classes6 Byte für Byte wie Altium); `Nets6`/`Polygons6` bleiben für M1a
  (Repour). L6: das Spiegeln gepaarter Mechanik-Lagen über die v7-Kennung ist gebaut (Byte 72
  für Mechanical 17+), Update from Libraries bleibt. L12: für das Spiegeln auf die Unterseite
  nicht mehr nötig (zwei Spiegelungen in Altiums History). Altiums Autoposition von
  Designator/Comment (Teil von L8) für die Platine nicht nachgebaut.

## Offene Fragen aus der Lückenliste

In `status.md` als F11–F16 übernommen. Weitere Detailfragen (z. B. Regel der Autoposition,
Silk-to-Mask-Befunde, J204–J208-Body nach Seitenwechsel, Flex-Testplatine, Farbschema) stehen
je Bereich in `result.json` unter `open_questions`.
