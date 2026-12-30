
# Mission-Log Marathon 2.0

Laufendes Protokoll: Hier planen wir die Releases.

- Ein Release ist ein kleiner, lauffähiger Schritt.
- `[ ]` offen. Umgesetzte Punkte werden gestrichen, nicht abgehakt; die Historie liegt in Git.
- Architektur & Vertrag: `docs/spec/` (Einstieg `docs/spec/index.md`); Hinweise für Co-Agenten: `AGENTS.md`
- Prüfpläne für Martin stehen in `docs/approval.md`; alle neuen Prüfpläne kommen dorthin (Martin)
- Marathon 2.0 assimiliert alle bestehenden Tools (Searcher, Restorer, Transcoder, AQC u. a.) als eigene Module; die Tools und Marathon 1 sind nur Vorlagen, übernommen werden die Erkenntnisse, nicht der Code. Abweichende Ergebnisse sind zulässig, solange Marathon 1 produktiv läuft (Martin; Regel in `docs/spec/index.md`, 1.1)
- Abgeglichen mit dem Code: 24.12.2026

---

## Fahrplan
Jedes Modul ist ein eigener Release. Eine erste Runde wird gebaut, Martin sieht sich jedes Modul an, Detailänderungen folgen später (Martin).

---

## Geplant

Reihenfolge = Umsetzungsreihenfolge. `Offen:` klären wir je Release Punkt für Punkt, bevor der Punkt umgesetzt wird; `Vorschlag:` ist eine Empfehlung, keine Entscheidung. Wo die Spec (`docs/spec/`) und ein offener Punkt sich widersprechen, gilt bis zur Klärung der offene Punkt. Entscheidungen: F = Martin, E = CodeZilla.

### Anmeldung & Nutzer – Entscheidungen

- **F96** Anmeldung – Admin-Code nur unter `/login?admin-code`, Test-Dummy nur unter `/login?test-dummy`; die Konsole nennt die vollständige Adresse aus `proxy.public_url` (Martin)
- **F97** Anmeldung – „Neuen Code senden“ und „Andere Adresse“ sind normale Knöpfe statt oranger Textlinks (G4, H1) (Martin)
- **F98** Name – ein Feld „Name“ nach Schema „{Vorname} {Nachname}“, genau zwei Teile; Abfrage bei der ersten Anmeldung; Admins ändern Name und E-Mail im Konto-Panel; nur freigegebene Domains (Martin)
- **F99** Teilen – Vorschläge per Wortanfang von Vorname, Nachname oder E-Mail; Vorname vor Nachname vor E-Mail (Martin)
- **F100** Nutzer – Tabelle wie die Presets: Name bzw. Doppelklick öffnet das Konto-Panel; „Status“, „Aktionen“ und „Details“ entfallen; Leiste „Einladen“, „Eigenschaften“, „Sperre aufheben“, „Abmelden“, „Löschen“ (Martin)
- **F101** Sitzungen – parallel in mehreren Browsern erlaubt, kein automatisches Beenden; „Verbindungen“ als Tabelle mit Mehrfachauswahl und einem „Abmelden“ darunter (Martin)
- **F102** Einladen – Adressen mit „;“ getrennt, Mail mit Knopf „Einladung annehmen“ zur Anmeldeseite mit vorausgefüllter Adresse (Martin)
- **F103** Mails – HTML im Stil von Marathon, Code in eigener Zeile, keine Serveradresse in der Fußzeile (Martin)
- **E105** Gerät – „{Browser} · {System}“ aus Client Hints, sonst aus dem User-Agent; Windows 11 nur über Client Hints (Chromium) erkennbar, Comet meldet sich wie Chrome
- **E106** Sitzungen – „Zuletzt aktiv“ höchstens alle 5 Minuten aktualisiert – vorher nur bei der Verlängerung, also etwa alle 36 Tage
- **E107** Einladen – nur freigegebene Domains, kein Konto vorab, bestehende Konten übersprungen, Trenner auch „,“ und Zeilenumbruch, höchstens 50 – dieselbe Regel wie beim Bearbeiten
- **E108** Nutzer – „Eigenschaften“ statt „Details“ und „Abmelden“ statt „Alle abmelden“ – H3, wie bei Workflows
- **E109** Nutzer – Name und E-Mail von „Server“ und Test-Dummy sind fest – Systemkonten
- **E110** Nutzer – Domain nur bei geänderter E-Mail prüfen; doppelte Adresse abgelehnt
- **E111** Einladung – Link in der HTML-Fassung nur als Knopf, die Textfassung nennt ihn – Serveradresse möglichst wenig sichtbar (F103)
- **E112** Name – Abfrage, solange der Name leer ist; `PUT /auth/me` nur bei leerem Namen – sonst ändern nur Admins
- **E113** Name – Teile aus Buchstaben, innen `-` oder `'`, Leerraum normalisiert, höchstens 100 Zeichen
- **E114** Nutzer – eine geänderte E-Mail macht offene Codes der alten Adresse ungültig, Sitzungen bleiben – sonst könnte ein alter Code ein neues Konto anlegen

### Release Bug Report

- [ ] „Bug Report senden“ wird scharf geschaltet: Der Report geht per Mail an alle Admins (zentraler Mailversand); ist außer dem Konto „Server“ niemand Admin, meldet das Formular, dass kein Admin registriert ist und der Report deshalb nicht gesendet werden kann (Martin)
- [ ] Formular: Eingabefelder bekommen mehr Breite, weniger Luft zwischen Beschriftung und Feld; Vorlage sind die Presets bzw. die UI-Regeln (Martin)
- [ ] Drei größere Textfelder für die Fragen „Was wolltest Du machen?“, … „Was ist passiert?“ statt des bisherigen Textfelds (Martin)
  - Offen: Wortlaut der dritten Frage – Vorschlag: „Was hast Du erwartet?“ in der Mitte - ja, passt
- [ ] Dem Report werden Name und E-Mail-Adresse des Absenders beigefügt, damit der Admin weiß, von wem er kommt (Martin)

### Module – übergreifende Entscheidungen

- **E2** Metadaten – Schlüssel – `snake_case`: `clip_id`, `identifier`, `title`, `collection`, `veritone_id`, `masters`, `ffe_tafel`, `silence_expected`, `restore_master`
- **E24** Zugangsdaten – Ort und Rechte – Einstellungen → neuer Abschnitt „Anbindungen“ (EditShare, Veritone, später ARK), nur für Admins wie SMTP, nur in der Datenbank; der Worker erhält sie nur mit dem Job, speichert sie nicht und schreibt sie nie ins Log
- **F2** Bestand – kein Bestand aus Marathon 1; nichts darf den Stand von Marathon 1 überschreiben
- **E31** Schutz – Marathon 2.0 schreibt nie in Felder, Dateien oder Aufträge, die Marathon 1 nutzt; schreibende Module gegen EditShare, Veritone und ARK laufen bis zur Inbetriebnahme nur gegen Testfelder oder bleiben ausgeschaltet
- **F71** Teilen – Presets und Profile teilen nur Besitzer und Admins, nur „Verwendung“; Weiterteilen entfällt ohne Abwärtskompatibilität; ein Workflow geht nur an Empfänger, die alle seine Presets und Profile verwenden dürfen (Regel W); Duplizieren ab „Bearbeitung“ (Martin)
- **E72** Teilen – aus dem Standard-Preset darf jeder ableiten, dem es freigegeben ist – sonst könnten Nutzer keine Presets mehr anlegen
- **F72** Presets – ein Preset darf leere Pflichtfelder und Ausgänge ohne Profil haben; „Neues Preset anlegen“ und „Preset aktualisieren“ sperren dafür nicht (Martin)
- **F73** Editor – gelöschtes oder nicht mehr freigegebenes Preset am Modul: Auswahl aus den für den Nutzer freigegebenen Presets (keins → gesperrt mit „Preset wählen“), „Neues Preset anlegen“ mit den aktuellen Werten auf Basis des Standard-Presets, der Name des gelöschten Presets ist frei; die Einstellungen bleiben bis dahin ausgegraut (Martin)
- **F74** Teilen – Freigaben lassen sich wieder entziehen: Entzug einer Preset- oder Profilfreigabe und Besitzerwechsel wirken sofort, verletzende Workflow-Freigaben entfallen nach Rückfrage; Workflows, Presets, Profile und alle teilbaren Elemente werden gleich behandelt; ersetzt E77 (Martin)
- **F75** Editor – Knopf „Preset aktualisieren“/„Neues Preset anlegen“ im Panelkopf links von „Schließen“, „Profil bearbeiten“ ebenso mit „Zurück“ links; orange nur, wenn klickbar; Hauptmenüleiste gesperrt, solange Moduleinstellungen offen sind; H1 für Panelköpfe verfeinert (Martin)
- **F76** Editor – beim Öffnen der Einstellungen wandert das Modul einmal in die Mitte zwischen den Seitenleisten (Martin)
- **F77** Teilen – Tooltip und Meldung „Dieser Besitzer kann nicht geändert werden“ statt „Einträge von „Server“ behalten ihren Besitzer“ (Martin)
- **E79** Presets – formal ungültige Werte sperren weiter (Regel des Preset-Panels); Profile unverändert – leer ist erlaubt, falsch nicht
- **E80** Editor – bei offenen Moduleinstellungen sind „Speichern“, „Verwerfen“, „Starten“/„Pause“ und „Abbrechen“ gesperrt, die Reiter bleiben; „Überwachen“ unverändert – Schließen ist ein Klick, der Moduswechsel hat eigene Schutzregeln
- **E81** Editor (Knopf ersetzt durch F79) – neuer Knopf „Schließen“ im Panelkopf, wirkt wie ein Klick auf die freie Fläche; auf der Profilseite verwirft er den Entwurf wie „Zurück“; Titel bleibt „Profil bearbeiten“ – der Kopf braucht ein Ende rechts (H1)
- **E82** Teilen – Rückfrage als Seite im Teilen-Panel mit Vorschau über einen zurückgerollten Probelauf; Hinweis „nicht mehr freigegeben“ am Modul des Workflow-Besitzers – dieselbe Logik für Vorschau und Speichern, nur ein Seitenpanel (B1)
- **E83** Teilen – Einträge im Besitz des geschützten Kontos „Server“ gelten als Einträge von „Server“ – das Konto ist im Teilen-Dialog nicht wählbar
- **E84** Editor – Zentrieren in 300 ms ohne Zoomänderung, auch beim Modulwechsel und in „Überwachen“ – ruhiger Übergang
- **F78** Module – ein Klick auf den Namen eines Presets oder Profils wählt genau diese Zeile und öffnet sie, wie ein Doppelklick (Martin)
- **F79** Editor – „Verwerfen“ ersetzt „Schließen“ im Panelkopf; aktiv nur bei ungespeicherten Änderungen, setzt die Einstellungen auf den zuletzt gespeicherten Stand zurück; geschlossen wird per Klick in den Editor (Martin)
- **E85** Editor – ein seit dem letzten Speichern eingefügtes Modul gilt mit dem Stand beim Einfügen als gespeichert – sonst gäbe es für neue Module nichts zum Zurücksetzen
- **E86** Editor – „Verwerfen“ im Panel setzt Einstellungen, Name und Beschreibung des Moduls zurück und verwirft den Entwurf von „Presetname“/„Beschreibung“; Position, Größe, Sperre und Verbindungen bleiben, entfernte Verbindungen stellt „Verwerfen“ der Hauptmenüleiste wieder her – ein Preset-Wechsel ändert auch Name und Beschreibung; Verbindungen gehören zum Graphen, nicht zu den Einstellungen
- **E87** Editor – „Verwerfen“ auch auf „Profil bearbeiten“: setzt Profilname und Werte auf den geladenen Stand zurück und bleibt auf der Seite – derselbe Panelkopf, „Zurück“ bleibt die Navigation
- **F80** Profile – „Speichern“/„Anlegen“ auf der Seite „Module“ und „Profil aktualisieren“/„Neues Profil anlegen“ im Editor warten nicht auf die Prüfung beim Tippen; nur gemeldete Fehler sperren, der Server prüft beim Speichern (Martin)
- **F81** Editor – „Verwerfen“ in den Moduleinstellungen setzt auf den Speicherpunkt zurück: Stand nach dem letzten „Preset aktualisieren“/„Neues Preset anlegen“/„Profil aktualisieren“/„Neues Profil anlegen“, sonst der gespeicherte Workflow; „Übernehmen“ setzt keinen, Hauptmenüleiste löscht alle (Martin)
- **F82** Editor – nach „Profil aktualisieren“ bzw. „Neues Profil anlegen“ bleibt „Profil bearbeiten“ offen; zurück nur über „Zurück“ (Martin)
- **F83** Workflow-Ansicht – alle Reiter verhalten sich gleich: ungespeicherte Änderungen bleiben auch beim Wechsel nach „Assets“ erhalten, dort mit Hinweis „ungespeichert“ (Martin)
- **F84** Editor – nur ein Klick auf ein Modul wählt aus, öffnet die Einstellungen und zentriert; Ziehen eines Moduls nicht – Ziehen dient dem Layout (Martin)
- **E78** Editor – „Presetname“ und „Beschreibung“ sind ein Entwurf und ändern den Workflow nicht – der Server setzt Name und Beschreibung eines Moduls ohnehin aus dem Preset
- **E73** Teilen – Profile: Sperre von „Neues Profil …“ nur in der Oberfläche – der Server kennt die Herkunft eines Profils nicht, sichtbare Werte sind ohnehin abschreibbar
- **E74** Teilen – Mehrfach-Teilen über eine Batch-Route in einer Transaktion – keine halb gespeicherte Auswahl
- **E75** Hinweise auf neue Stände – der Server entscheidet für Workflow-Liste und Editor mit einer Regel (`POST …/notices`), der Editor blendet nur übernommene Verweise aus – zwei Umsetzungen derselben Regel waren auseinandergelaufen (Martin)
- **E76** Hinweise auf neue Stände – ein ausgeblendetes `_preset` unterdrückt den Preset-Hinweis nicht, weder in der Liste noch im Editor (Martin)
- Entschieden: Die Fachlogik aus `TOOLBOX`, Searcher und `ES-ARK-API` wird als Marathon-Code nachgebaut, ohne Abhängigkeit auf diese Tools (Martin); neue Fremdpakete kommen mit Kern und Worker-Client oder als Zusatzprogramm (Entscheidung Dev & Prod: neue Abhängigkeiten = Kern-Update)


### Release Modul „Wenn“ (Weiche)

- [ ] Weiche nach Metadaten und Dateisystem, z. B. `ffe_tafel`, Kollektion, Präfix des Identifiers, `veritone_id` vorhanden, Datei vorhanden
  - **E4** Regeln von oben nach unten: Feld, Bedingung (gleich, beginnt mit, enthält, vorhanden, leer), optional ohne Groß-/Kleinschreibung; je Regel ein Ausgang plus „Sonst“; die erste passende Regel gilt
  - **E29** Bedingungen auf Metadaten (E4), Listen (E28) und Dateisystem („Datei vorhanden“); je Regel ein Ausgang plus „Sonst“. Die Bedingung „steht auf Liste“ kommt mit dem Release Modul „Liste“ (CodeZilla)
  - **E5** Beispiel Clip ohne Veritone-ID: Weiche „`veritone_id` vorhanden“ → nein → Warten → zurück zur Weiche; die ID ergänzt die wiederholte Suche (F9)

### Release Modul „Liste“

- [ ] Benannte Liste für alle Workflows: Assets auf eine Liste setzen, Liste als Quelle, Bedingung „steht auf Liste“ im Wenn-Modul (Martin)
  - **F3** Zweck – zum Ansehen und zum Übergeben an andere Workflows oder Module (Sammeln); Beispiel: 200 Restores scheitern am fehlenden Band, genau diese Assets sammeln, Band einlegen, nur sie neu restoren; Listen erlauben weitere Sortierungen: eine große Suche, dann mehrfach filtern über Weichen in verschiedene Pfade
  - **E28** Modell – benannte Liste in der Datenbank, für alle Workflows; Einträge mit Asset-Bezug oder Schlüssel und Status; Module „Auf Liste setzen“, Liste als Quelle und Bedingung „steht auf Liste“ im Wenn-Modul; der Interpreter füllt eine Liste aus Excel, CSV oder JSON (ersetzt E6, E7)
  - **F11** FTP – zweiter Durchgang: Ausgabeordner als Quelle (Fileingest, manuell), Analyse und Kopieren; welche Clips schon auf dem FTP sind, hält eine Liste fest (auf Liste „fertig“ und Datei vorhanden → Analyse → Kopieren → Eintrag „auf FTP“); beliebig wiederholbar ohne Dubletten, auch aus einem anderen Workflow
  - **E20** Test-Modus – eigener Workflow mit Liste als Quelle und ohne ausliefernde Module; keine Wirkung auf die Produktion
  - Anwendungsfälle: FFE-Liste als Bedingung (F4), Zielordner je Kollektion, Testliste als Quelle (E20), Liste „auf FTP“ (F11)

### Release Modul „Interpreter“

- [ ] Liest externe Dateien (Excel, CSV, JSON), füllt daraus eine Liste und speist die Werte als Bedingung ins Wenn-Modul ein (Martin)
  - **F4** Beispiel FFE: „Name ist Element von Liste FFE“ → Merge mit Preset „ffe_filmtafel“ → Transcode (Release Merge); setzt `ffe_tafel` (Vorlage: FFE-Abgleich im alten Marathon)
  - **E18** (Teil) „Stille erwartet“ ist das Metadatum `silence_expected`, gesetzt über Interpreter und Wenn-Modul nach Kollektion und Identifier-Präfix (Vorlage: `expected_silence`/`silent_clips`)
  - `silence_expected` liest nur noch die Analyse, nicht Transcode (Martin)

### Release Modul „Fileingest“

- [ ] Quelle, die einmal mit dem Workflowstart oder manuell einen Ordner einliest und Assets erzeugt; sie bekommt keine Assets
  - **F5** Vorarbeiten (vorhandene Master und Proxys) erfasst der Fileingest; ersetzt „Datei finden nach Muster“ (Vorlage: `ingest-master`, `ingest-proxy` über die DEFA-ID)
  - Ausgabeordner als Quelle für einen zweiten FTP-Durchgang (F11)

### Release Prioliste nach Metadaten

Erweiterung der bestehenden Prioliste.

- [ ] Reihenfolge je Modul nach Metadatum (z. B. Kollektion; Vorlage `res/priority.txt`), Metadaten je Eintrag bearbeiten
  - **E11** Einträge sind Werte eines gewählten Metadatums (z. B. `collection`); nicht aufgeführte Werte folgen nach Eingangszeit; je Modul eine Prioliste über den bestehenden Datenausgang
- [ ] Das Modul Prioliste bekommt einen Eingang und wirkt als Filter: Alle Assets gehen hinein, werden nach der Prio neu sortiert und gehen in neuer Reihenfolge hinaus (Martin)
  - Offen: Verhältnis zu E11 (Prioliste je Modul über den Datenausgang), geklärt bei der Überarbeitung des Moduls
- [ ] „Bearbeiten“ und „Entfernen“ nur als Symbol (Martin)

### Release Analyse

Erweiterung der bestehenden Analyse. Vorlage: `PROGRESS-MAM/AQC`.

- [ ] Mit `ffe_tafel` prüft die Analyse gegen das Referenzbild der FFE-Tafel aus dem Preset-Ordner
- [ ] Prüfplan „Ton“, z. B. für die Prüfung vor dem FTP: beide Kanäle, keine Stille, kein Rauschen
  - **E18** Prüfplan-Preset wie AQC `qc_plan`; `ffe_tafel` schaltet die FFE-Tools zu, Referenzbild aus dem Preset-Ordner; im Prüfplan „Ton“ gilt die Ausnahme „Stille erwartet“ nicht (wie AQC)
- [ ] Profildialog überarbeiten (Martin)

### Release Modul „API“

Vorlagen: `PROGRESS-MAM/ES-Search`, `TOOLBOX`, altes Marathon (`core/editshare.py`, `veritone.py`).

- [ ] Baustein „API“ mit Adaptern je System im Kern: EditShare, Veritone und „REST allgemein“ für fremde Systeme; Anbindungen unter Einstellungen → „Anbindungen“ (E24)
- [ ] Preset bzw. Variante „EditShare“ mit der Aktion „Felder lesen“ (EditShare-Feld → Metadatum) oder „Felder schreiben“ (Muster → EditShare-Feld); Feldliste, Zuordnung und „Clip finden über“ im Preset
  - Anwendungsfall: EditShare-Feld `39d 10 Mbit Proxy Path` mit dem Pfad des Proxys setzen
- [ ] Preset „Veritone – Felder lesen“
- [ ] Fehler beim Schreiben: Versuchsregel, danach „Fehler“
  - **E23** Versuchsregel, danach Ausgang „Fehler“; im Workflow führt „Fehler“ über Warten zurück zum Modul (wie das alte Wiederholen je Zyklus), wiederholte Fehler stehen im Modul-Log
- Entschieden: ein Baustein „API“; je System ein Adapter im Kern (EditShare, Veritone, dazu „REST allgemein“ für fremde Systeme); die spezifische Ausprägung ist ein Preset bzw. eine Variante; ersetzt „ein Baustein je System“ (Martin, Schnitt CodeZilla)
- Entschieden: Prüfen übernimmt das nachgeschaltete Wenn-Modul (F10); die Suche ist ein eigener Quellbaustein ohne Eingang auf denselben Adaptern (CodeZilla)

### Release Quelle „EditShare-Suche“

Vorlagen: `PROGRESS-MAM/ES-Search`, Searcher, altes Marathon (`update-index`; `core/search.py`, `veritone.py`, `index.py`). Nutzt die Adapter aus dem Release Modul „API“.

- [ ] EditShare-Suche ∩ Veritone (Barcode = Identifier in derselben Kollektion); legt je Clip ein Asset mit Metadaten an (`clip_id`, Identifier, Titel, Kollektion, `veritone_id`, Masterdateien mit Hash, Größe und Bändern) und erkennt schon erfasste Clips an der `clip_id`
  - **F8** Zeitpunkt – eigener Zeitplan, bei jedem Workflow-Lauf (auch nach Zeitplan) und manuell
  - **F9** wiederholte Suche – wie heute
  - **F10** unvollständige Metadaten – Suche wie heute (der Searcher ist Vorlage), sie liefert leere Felder; ein nachgeschaltetes Wenn-Modul prüft die kritischen Metadaten und gibt die Assets frei
  - **E21** Umfang – Kollektionen als Einstellung der Quelle; Kriterien und Feldzuordnung wie `core/search.py` und `core/index.py`; je neuer `clip_id` ein Asset, eine vorhandene `clip_id` (auch erledigt) ergibt kein neues Asset

### Release Modul „Letzte Prüfung“

Vorlagen: altes Marathon (`send-to-ftp`; `core/ftpcheck.py`).

- [ ] Prüft je Asset neu in EditShare und Veritone, z. B. vor dem FTP
  - **E22** Kriterien wie alt (genau ein EditShare-Clip, Kollektion, Identifier, Titel und Veritone-ID wie in den Metadaten, Identifier eindeutig in der Kollektion, Barcode genau ein Veritone-Asset); Ausgänge „Bestanden“, „Nicht bestanden“, „Fehler“ (Dienst nicht erreichbar)
  - FTP-Durchgang siehe F11

### Release Modul „Restore (ARK)“

Vorlagen: `PROGRESS-MAM/ES-Restore`, `ES-ARK-API`, altes Marathon (`core/restore.py`, README „Restore-Sammeljobs“).

- [ ] Sammeljobs im Kern: Ein Modul fasst wartende Assets nach einem Schlüssel zu einem Job zusammen; Ergebnisse je Asset schon während des Jobs (alt: Teilberichte)
- Entschieden: Baustein „ARK Restorer“, aufgesetzt als universeller Restore-Baustein, der über eine API Daten von LTO herstellt; die Besonderheiten von EditShare ARK (große Jobs, Bandsperren) liegen im ARK-Teil; eine allgemeine Ableitung erst, wenn andere Restore-Systeme bekannt sind (Martin)
- [ ] Baustein „Restore (ARK)“: kleine Sammeljobs nach Hauptband, Anzahl und Größe aus dem Preset; Hauptbänder laufender Jobs sind gesperrt; ein Versuch je Asset; vollständig, wenn jede Datei restauriert und so groß wie in EditShare ist
  - **F12** Jobs – große Jobs lohnen sich nicht; 2 kleine Jobs, weil es 2 Laufwerke gibt
  - **E30** Jobs – nur kleine Sammeljobs; Anzahl gleichzeitiger Jobs und Dateien je Job kommen aus dem Preset (z. B. 2 × 50); keine Höchstzahl im Kern
  - **E25** Bandauswahl – im Baustein; der Kern liefert die wartenden Assets mit Metadaten und die Sammeljob-Schnittstelle
  - **E26** Datei des Assets – nach dem Restore der Clip-Ordner; aufgeräumt wird mit dem Baustein „Löschen“ (Datei oder Ordner des Assets)
  - **E27** Stopp – Stopp bricht den laufenden ARK-Auftrag ab, soweit die ARK API es erlaubt; bei Pause läuft er zu Ende wie jeder Job
- [ ] Speicherreserve, Stillstand und gesperrte Bänder regelt der Baustein wie ES-Restore heute

### Release Modul „Mail senden“

- [ ] Modul, das aus einem Workflow eine Mail versendet; nutzt den zentralen Mailversand (Martin)
  - Offen: Empfänger, Betreff und Inhalt (z. B. mit Metadaten), Versand je Asset oder gesammelt

### Release Modul „Merge“

Eigener Release, später, keine Prio (Martin). Vorlage: `PROGRESS-MAM/Transcoder` (Abschnitt „Merge und Timecode“, FFE-Regeln im Marathon-Adapter).

- [ ] Neues Modul „Merge“: macht aus mehreren Quellen einen Stream; dieser geht in Transcode als Quelle, Transcode speichert ihn als Datei (Martin)
  - Vorschlag: Merge schreibt keine Datei, sondern legt die Zusammenstellung (Segmente in Reihenfolge) am Asset ab; Transcode rendert sie in seinem einen ffmpeg-Lauf (wie `merge` im Transcoder). Segmente: Datei, Schwarzbild mit Sekunden, die Quelle selbst. Ausgänge „Erfolg“, „Abgelehnt“ (Segment fehlt, mehrdeutig oder passt nicht), „Fehler“
  - Offen: Merge allgemein (Segmente frei im Preset) oder nur FFE; Assets ohne `ffe_tafel` (durchreichen oder Weiche über das Wenn-Modul)
- [ ] FFE-Filmtafel: Merge liest `ffe_tafel` (FFE-Tafel bzw. Referenzclips); bei `true` Tafel-Clip + 1 s Schwarz + Film, der Film beginnt beim alten Start-TC (Vorlage: 9 s Tafel + 1 s Schwarz = 10 s vor dem Film); daraus entsteht im Transcode der neue Master mit FFE-Tafel
  - **E13** Referenzdateien – Tafel-PNG und FFE-Clips liegen in einem Ordner auf einer Freigabe, der im Preset steht; der Worker liest sie dort; angepasst: der Ordner steht im Merge-Preset (CodeZilla)
  - Auswahl wie Vorlage: genau der FFE-Clip mit Bildgröße und fps der Quelle; keiner oder mehrere → „Abgelehnt“; Segmente ohne Ton → Stille
  - Vorlage: `silence_expected` zusammen mit `ffe_tafel` → „Abgelehnt“ zur manuellen Prüfung; ist das Interlacing für den neuen Master unklar, „Abgelehnt“ ohne Rendern
  - **E14** eigenes Asset über den Ausgang „Neuer Master“ mit kopierten Metadaten (wie „Original“ beim Kopieren); der Proxy läuft über „Erfolg“ und trägt den Restore-Master als `restore_master` für Löschen oder Verschieben nach der Analyse
  - E14 angepasst: „Erfolg“ ist der Ausgang des jeweiligen Profils; der neue Master ist ein Ausgang mit Master-Profil statt eines festen Ausgangs „Neuer Master“ (CodeZilla)
  - **F6** Prüfungsablage – der Restore-Master wartet vor einer Weiche, die bestandene Analyse gibt sie frei, dann Löschen; alte Master sammeln = Löschen durch Verschieben ersetzen; Aufräumen von Hand oder mit einem eigenen Flow
  - Anwendungsfall: Interpreter/Wenn setzt `ffe_tafel` (F4) → Merge (Preset „ffe_filmtafel“) → Transcode (Ausgänge Proxy und Master) → Analyse mit Referenzbild (Release Analyse)

### Release Modul „Reports“

Niedrige Priorität, ganz hinten (F1).

- [ ] **F1** ein Modul „Reports“ als Sammler für Assets und deren Status, dazu die Seite „Reports“
- [ ] Berichte: Tagesbericht (Zahlen je Stufe und Kollektion, FTP), Detailbericht je Stufe mit den Fehlern je Asset und den häufigsten Analyse-Kriterien, Fehlerlisten von Suche, Abgleich und Ingest (Vorlage: Berichte des alten Marathon)

## Backlog

### Assets und Daten

- [ ] Assets hinzufügen: manuell und einfacher Listenimport
  - Über ein Modul oder die Workflow-Ansicht, nicht über die Asset-Liste des Workflows (Martin)
- [ ] Asset-Aktionen im Workflow und in der Asset-Ansicht: Nach oben, Abbrechen, Anhalten/Freigeben, Entfernen
- [ ] Aufbewahrung und Aufräumregel der Daten (blockweises Entfernen alter Historien/Logs)
  - Offen: Daten pro Workflow oder global aufheben?
  - Offen: Größenordnung (Assets je Workflow, Anzahl Worker), Aufbewahrungsdauer und konkrete Aufräumregel (was wird wann entfernt?)


### Reports

- [ ] Reports ausbauen: weitere Filter und Kennzahlen

### Worker

- [ ] Workereinstellungen: Oberfläche überarbeiten und Rangfolge der Bedingungen klären (Martin)
  - Erst nach Inbetriebnahme von Prod: Dev nimmt keine Worker-Clients an, die Einstellungen lassen sich erst dort wieder ansehen (Martin)
  - Stand: Reihenfolge Zeitplan, dann Programme, dann Leerlauf; der Leerlauf zählt nur, wenn der Zeitplan es erlaubt und kein gesperrtes Programm läuft
  - Offen: was an der Oberfläche geändert wird und ob die Rangfolge so bleibt (Martin)

### Zugang und Sicherheit

- [ ] Ausgeblendete Preset-Einstellungen: Die Graphdaten eines Workflows (`GET …/graph`) enthalten deren Werte weiterhin für alle mit Leserecht; die Oberfläche zeigt sie Nutzern nicht. Eine Bereinigung braucht auch die Prüfung der Einstellungen in der Oberfläche (fehlende Pflichtwerte) (CodeZilla, aus E67)
- [ ] Sperren in den Moduleinstellungen bei stillem Neuladen der Preset-Liste: Liefert der Preset-Stand eines noch nicht gespeicherten Moduls 404, während die Liste im Hintergrund neu lädt, kann kurz „Preset wurde gelöscht.“ erscheinen, und die Einstellungen sind frei. Der Server setzt Sperren beim Speichern durch, ausgeblendete Werte sind für Nutzer schon gefiltert (E67); `use_data` meldet das stille Neuladen nicht als laufend (CodeZilla, aus T8c)
- [ ] „Preset aktualisieren“ und „Profil aktualisieren“ senden keinen erwarteten Stand: Ändert jemand das Preset oder Profil zwischen dem Laden der Liste und dem Speichern, überschreibt der Editor diese Änderung. Abhilfe wäre ein erwarteter Stand im `PUT` mit `409` bei Abweichung (CodeZilla, aus T9c1)
- [ ] Warnzeichen am Modul für ungespeicherte Entwürfe: Nach einem Preset-Wechsel oder einer Übernahme im Editor und bei neu eingefügten Modulen fehlen bis zum Speichern die Graphdaten des Presets; das Warnzeichen am Modul erscheint dann erst nach dem Speichern, die Meldungen in den Moduleinstellungen sind vorhanden (CodeZilla, aus T9d)
- [ ] Einstellungen → Mailversand: Schließt man das Popup ohne neue Anmeldung, erscheint „Microsoft 365 verbunden“, solange schon eine Verbindung besteht; die Meldung sollte nur nach einer neuen Anmeldung kommen (CodeZilla, aus der Sachprüfung C1)
- [ ] Letzter Admin: Laut Spec zählt das Konto „Server“ nicht mit, der letzte echte Admin ist also geschützt; der Code zählt „Server“ mit, sobald es sich einmal angemeldet hat, und lässt sein Herabstufen oder Löschen zu (`user_writes.py`, `test_emergency_admin_counts_as_admin`) (CodeZilla, aus C1; bestand schon vor dem Release Anmeldung & Nutzer)
  - Offen: Schutz wie in der Spec, oder reicht der Zugang über „Server“?
- [ ] Anbindung an übergeordnetes Ökosystem (SSO / Landingpage mit Tool-Übersicht ohne zweiten Login in Marathon; nutzt `AuthProvider` und `users.external_subject` aus dem Release Zugang & Nutzer)
  - Offen: Übernimmt der übergeordnete Server nur den Login oder auch mehrere Instanzen/Mandanten?
- [ ] Geführte Ersteinrichtung: Der erste Admin hinterlegt seine E-Mail-Adresse und erhält darüber den Code; der Zugang über das Konto „Server“ per `admin-code` bleibt
  - Erst nach Klärung des Mail-Wegs (SMTP, Graph API) und nach wichtigeren Releases
- [ ] Öffentlicher Zugang aus dem Internet (HTTPS im LAN kommt mit Release HTTPS)
  - Offen: Übernimmt den Zugang von außen ein übergeordneter Server / Reverse-Proxy?
- [ ] Papierkorb auch für Nutzer, aber nur mit deren Elementen; der Papierkorb des Admins zeigt alles (Martin)
  - Stand: Seite und Schnittstelle des Papierkorbs sind nur für Admins freigegeben

### Medien

- [ ] Reparaturmodule: Ton belegen (hörbare Kanäle, Dubletten), schwarze Ränder entfernen, Deinterlacing mit Analyse; Transcode repariert nichts (Martin; Vorlage: Fixes im `PROGRESS-MAM/Transcoder`)
- [ ] Bildrate wandeln: eigenes Modul, erst bei Bedarf (Martin)

### Doku

- [ ] Versionsregel vereinheitlichen: `AGENTS.md` (2.0.0 bis zum Produktivbetrieb) widerspricht `docs/spec/dev-prod.md` und README (ab 0.1.0, je Release letzte Stelle +1) – Offen: welche gilt (Martin) -- martin: versionsregel 2.0.0 bis Prod gilt, Regel 0.1.0 war mein Fehler, bitte verwerfen

### Dateiserver

- [ ] Datei-Dialog unter Windows: Die Anmeldung an den Dateiserver liegt außerhalb des Zeitlimits von 10 s; ein hängender Server lässt den Dialog länger warten (bestand schon vor dem Release Dateiserver-Zugang & Feinschliff)
- [ ] Datei-Dialog unter Linux: Eine fehlende Freigabe meldet „nicht lesbar“ (502) statt „nicht gefunden“ (404), weil der Helfer „nicht gefunden“ und „nicht erreichbar“ nicht unterscheidet
- [ ] Linux: Ein Passwort mit Zeilenumbruch lässt sich nicht einhängen (der Helfer liest Benutzername und Passwort zeilenweise); die Prüfung der Zugangsdaten lässt Zeilenumbrüche bisher zu
- [ ] Linux-Scan: Während des ersten Einhängens (bis 45 s) sendet der Worker noch keine Lebenszeichen; der Server kann den ersten Scan abbrechen, der nächste läuft mit bestehendem Einhängepunkt
- [ ] Einstellungen → Dateiserver → Bearbeiten: „Passwort löschen“ wird ein rotes Papierkorb-Symbol hinter dem Auge-Symbol; heute ist der Knopf größer als der Text (Martin)
- [ ] Windows: Dateiserver hinzufügen, erste Anmeldung gelingt, Verbindung löschen, erneut anmelden → „Zugriff verweigert“ (Fehler 5) (Martin)
  - Vorschlag: Ursache im Log prüfen; beim Löschen die von Marathon aufgebaute Sitzung zum Server trennen und vor einer neuen Anmeldung eine verbliebene Sitzung abbauen (Windows hält die alte Anmeldung je Server)
  - Offen: welcher Weg gilt, klären wir mit dem Log (Martin)

### Änderungen Martin (diesen Bereich immer im Doc belassen!)

Eingang für neue Punkte; einsortierte Punkte tragen den Vermerk „(Martin)“.
. Nachtrag Mailversand und Useranmeldung:
    . mails von maraton bekommen keinen dunklen Hintergrund, aber der block mit der Nachricht bleibt dunkel und textfarben wie heute
    . statt marathon fügen wir oben zentriet nur das m - logo ein - vorlage ist die Seite /download
    . "gesendet von" entfällt - das ergibt sich ja aus dem Logo und inhalt
. Wenn ich Admin bin, kann ich mich nicht selbst zum User machen, das kann nur ein andere Admin oder der Serveruser. 
. Tooltip Name: wir entfernen das "z.B...." 
. anmeldungsseite: button "andere adresse" nennen wir zurück -> damit kommt man auf die verherige Seite und kann einen andere Mailadresse eingeben
. user details verbindungen: die tabelle zu breit und hat ein Scrollbalken. Lass uns die Informationen kompakter darstellen, so dass es zu keinem Scrollbalken kommt - wir können Angemeldet entfernen und "zuletzt aktiv" als  "vor x Min, Stunden, Tagen, Wochen, ..." darstellen und wir können zweizeilig arbeiten, wobei die zweite Zeile (vor x Min aktiv) dann gedimmt und etwas kleiner ist. 
. Frage zum letzten Admin: Der letzte echte Admin ist der Server und der kann nicht verändert werden. Jeder User, der zum Admin gemacht wurde, kann herabgestuft oder gelöscht werden. Es gibt keinen Konflikt. Gibt es jedoch keinen User als Admin, geht der Bug Report auch ins leere.
Wir ändern das so: der Server-User hat doch eine Mailadresse. Diese kann ich in den Nutzersettings hinterlegen. Das können nur Admins und der Serveruser selbst - der Name kann nicht geändert werden
. ist für den Serveruser keine Mail hinterlegt und gibt es keinen Admin sonst, kann ich den Bug Report nicht senden. Dort steht dann in rot, dass ein Admin als Mailempfänger hinterlegt sein muss. (formuliere es gerne um, für bessere klarheit).
. Einstellungen: wenn ich eine Mailadresse in das Feld Testmail senden eintrage und die Einstellungen speichere, dann die Adresse wieder rauslösche, kann ich nicht speichern, da Änderungen an dem Feld nicht als Änderungen an Settings erwertet werden - das feld bleibt dauerhaft befüllt - wir ändern das so: das feld gilt weiterhin nicht als geändertes Setting, aber wir speichern auch nie die Adresse, die dort eingetragen wird. Verlasse ich die Seite, wird das Feld geleert, bzw. ist leer, wenn ich wieder zurückkomme. Aktualisiere ich die Seite, passiert das gleiche. Trage ich eine Adresse ein und gehe auf Testmail senden, wird nach dem Versenden der Mail das Feld geleert. 

