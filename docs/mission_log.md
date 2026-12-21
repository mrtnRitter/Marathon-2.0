# Mission-Log Marathon 2.0

Laufendes Protokoll: Hier planen wir die Releases.

- Ein Release ist ein kleiner, lauffähiger Schritt.
- `[ ]` offen. Umgesetzte Punkte werden gestrichen, nicht abgehakt; die Historie liegt in Git.
- Architektur & Vertrag: `docs/spec/` (Einstieg `docs/spec/index.md`); Hinweise für Co-Agenten: `AGENTS.md`
- Prüfpläne für Martin stehen in `docs/approval.md`; alle neuen Prüfpläne kommen dorthin (Martin)
- Marathon 2.0 assimiliert alle bestehenden Tools (Searcher, Restorer, Transcoder, AQC u. a.) als eigene Module; die Tools und Marathon 1 sind nur Vorlagen, übernommen werden die Erkenntnisse, nicht der Code. Abweichende Ergebnisse sind zulässig, solange Marathon 1 produktiv läuft (Martin; Regel in `docs/spec/index.md`, 1.1)
- Abgeglichen mit dem Code: 18.12.2026

---

## Fahrplan

1. **Profile & Presets** – umgesetzt, Abnahme über `docs/approval.md`
2. **Module:** Modul für Modul in der Reihenfolge unter „Geplant“
   - **Transcoder** – umgesetzt, Abnahme über `docs/approval.md` (Prüfplan „Release Transcoder“)
   - **Transcoder 2** (Detailänderungen nach Martins Durchsicht) – umgesetzt, Spec `docs/spec/transcoder-2.md`, Abnahme über `docs/approval.md` (Prüfplan „Release Transcoder 2“)
   - **Transcoder 2, Runde 2** (Profilmaske, Ausgangsliste, keine Abwärtskompatibilität) – umgesetzt, Spec `docs/spec/transcoder-2.md` Abschnitt 8, Abnahme über `docs/approval.md` (Prüfplan „Release Transcoder 2 – Runde 2“)
   - **Transcoder 2, Runde 3** (Ausgangszellen, Checkboxen, Ausgangsliste mit Profilauswahl und Pfad) – umgesetzt, Spec `docs/spec/transcoder-2.md` Abschnitt 9, Abnahme über `docs/approval.md` (Prüfplan „Release Transcoder 2 – Runde 3“)
   - **Transcoder 2, Runde 4** (aufklappbare Ausgänge, Seitenleiste aller Module, „Als neues Profil speichern“, Ausgänge am Modul) – umgesetzt, Spec `docs/spec/transcoder-2.md` Abschnitt 10, Abnahme über `docs/approval.md` (Prüfplan „Release Transcoder 2 – Runde 4“)

Jedes Modul ist ein eigener Release. Eine erste Runde wird gebaut, Martin sieht sich jedes Modul an, Detailänderungen folgen später (Martin).

---

## Geplant

Reihenfolge = Umsetzungsreihenfolge. `Offen:` klären wir je Release Punkt für Punkt, bevor der Punkt umgesetzt wird; `Vorschlag:` ist eine Empfehlung, keine Entscheidung. Wo die Spec (`docs/spec/`) und ein offener Punkt sich widersprechen, gilt bis zur Klärung der offene Punkt. Entscheidungen: F = Martin, E = CodeZilla.


### Release Transcode – Feinschliff & Oberfläche

Detailänderungen nach Martins Durchsicht von Transcoder 2, Runde 4, dazu die Punkte aus „Oberfläche“, Nutzer-Presets mit kaskadierenden Rechten und die Prüfung der Größen im ganzen UI. Reihenfolge der Abschnitte = Umsetzungsreihenfolge: erst Rechte und Vertrag, dann Seite „Module“, Seitenleiste, Editor, zuletzt die Oberfläche als Ganzes.

**Offene Fragen CodeZilla**

- **C1** Weiterteilen über abgeleitete Presets: Nutzer B leitet aus Presets von A ein eigenes Preset ab (F17); es erbt Sperren und ausgeblendete Werte von A. Darf B das abgeleitete Preset teilen, wenn A das Weiterteilen nicht erlaubt hat (F18)?
  - a) nein: Das abgeleitete Preset erbt das Verbot; sonst ließe sich das Verbot durch Ableiten umgehen
  - b) ja: Das abgeleitete Preset gehört B; nur Sperren und Ausblenden bleiben erhalten
  - Vorschlag: a) – sonst ist F18 mit einem Klick auf „Neues Preset …“ ausgehebelt, und ausgeblendete Werte von A landen bei Dritten - ja, absolut! Vorschlag a setzen wir um.

**1. Rechte: Presets und Profile für Nutzer**

- [ ] Nutzer legen eigene Presets an, ändern und löschen sie; Profile wie bisher (Martin)
  - Stand: Anlegen, Ändern, Löschen, Sperren, Ausblenden und Teilen von Presets ist heute nur Admins erlaubt, „Als Preset speichern“ ebenso (`docs/spec/presets.md`); Profile legt jeder Nutzer an, ändern dürfen Besitzer und Admins (`docs/spec/profiles.md`)
  - **F17** Kaskadierendes Berechtigungsmodell: Ein Nutzer verfügt im Preset nur über die Optionen, die für ihn mindestens sichtbar sind; eine für ihn nur sichtbare (gesperrte) Einstellung kann er höchstens sichtbar weitergeben; ein Drittnutzer kann nie mehr als der Zweitnutzer (Martin)
  - **F18** „Weiterteilen“ ist eine Eigenschaft von Preset und Profil: Der Besitzer entscheidet, ob Empfänger einer Freigabe das Objekt weiterteilen dürfen. Profile werden nie zur Bearbeitung geteilt, immer nur zur Verwendung, auch von Nutzern angelegte (Martin)
  - **E36** Ein neues Nutzer-Preset entsteht immer aus einem für ihn sichtbaren Preset und erbt dessen Sperren und ausgeblendete Einstellungen; er kann weitere sperren oder ausblenden, aber keine geerbte lösen. Im Editor ist die Basis das Preset des Moduls, auf der Seite „Module“ das gewählte bzw. das Standard-Preset des Bausteins; ohne sichtbares Preset kein Anlegen (CodeZilla)
  - **E37** „Weiterteilen erlaubt“ ist ein Schalter am Objekt, Standard aus, nur Besitzer und Admins setzen ihn; Weitergaben gelten nur zur Verwendung; nimmt der Besitzer eine Freigabe zurück oder schaltet das Weiterteilen aus, entfallen auch die Weitergaben daraus (CodeZilla)
  - **E38** Admins sehen und ändern weiterhin alle Presets und Profile; Standard-Presets ändern nur Admins (CodeZilla)
- [ ] Seite „Module“ für Nutzer: eigene Presets in der Übersicht sehen und bearbeiten; das Preset-Panel steht Besitzern offen, nicht nur Admins (Martin)
  - Stand: Die Seite ist für Nutzer sichtbar, Presets nur schreibgeschützt
- [ ] Seite „Module“: Spalte „Besitzer“ in der Tabelle „Presets“ (Martin)
  - Stand: Presets haben einen Besitzer; neue Presets legen heute nur Admins an (Anzeige „Admin“)
  - **E35** Die Spalte kommt unabhängig von den Nutzer-Presets (CodeZilla)

**2. Seite „Module“ und Preset-Panel**

- [ ] Hauptmenüleiste: „Löschen“ nicht rot, sondern normal (Martin)
- [ ] Preset ebenfalls ausblendbar (Martin)
  - **F19** Der Admin blendet im Preset das Feld „Preset“ aus (Auge wie bei anderen Einstellungen); für Nutzer ist „Preset“ mit der Auswahl in den Moduleinstellungen dann nicht sichtbar; Palette, Modulname und Beschreibung bleiben sichtbar (Martin, Variante a)
- [ ] Sperrsymbole im Preset-Panel: Die aktive Sperrregel färbt nur die Linien ihres Symbols rot, nicht den Knopf: geschlossenes Schloss rot; ist zusätzlich ausgeblendet, wird das durchgestrichene Auge rot und das Schloss wieder normal weiß (Martin)
- [ ] Gleiches Layout von Seitenleiste im Workflow und Preset-Panel auf der Seite „Module“; maßgeblich ist das Layout im Workflow, auf der Seite „Module“ kommen nur Sichtbarkeit und Sperre dazu (Martin)
  - Stand: Bei Transcode steht „Encoder“ auf der Seite „Module“ ganz unten, im Workflow oben
  - Alle Module auf gleiche Reihenfolge prüfen; eine solche Abweichung darf nicht mehr entstehen (Martin)
  - **E39** Beide Ansichten nutzen dieselbe Komponente für Reihenfolge und Gruppierung der Einstellungen; ein Test prüft für jeden Baustein, dass Seitenleiste und Preset-Panel dieselbe Reihenfolge zeigen (CodeZilla)

**3. Transcode im Workflow-Editor: Modul und Seitenleiste**

- [ ] Ein Ausgang ohne Namen hat im Modul auf der Arbeitsfläche schon dieselbe Höhe wie ein benannter Ausgang; heute ist er kaum sichtbar (Martin)
- [ ] Ausgangsliste: Ausgangsname ohne Unterstreichung bei Mouseover; mehr Abstand zwischen Ausgangsname und Profilname (Martin)
- [ ] Preset- und Profil-Knöpfe nach einem Schema; „Als Preset speichern“ und „Als neues Profil speichern“ entfallen (Martin)
  - **F14** Beschriftung: „Preset aktualisieren“ / „Neues Preset …“; in den Profileinstellungen „Profil aktualisieren“ / „Neues Profil …“; „…“ heißt: danach öffnet sich die Maske für den Namen (Preset: Name und Beschreibung) (Martin, Variante 1)
  - **F15** Namen gleich behandeln: Der Name gehört bei Preset und Profil zum Objekt, nicht zu den Einstellungen. Er wird nur in der Maske von „Neues … …“ eingegeben oder auf der Seite „Module“ geändert; die Profilmaske im Editor hat kein Namensfeld mehr (Martin)
  - „… aktualisieren“ überschreibt das Preset des Moduls bzw. das Profil des Ausgangs mit den aktuellen Einstellungen; „Neues … …“ legt ein neues Objekt an (Martin)
  - Antwort CodeZilla auf „Löst das noch andere Konflikte?“: ja. Der Namensvergleich aus dem früheren E32 entfällt, weil „aktualisieren“ immer das zugeordnete Objekt trifft und nicht ein gleichnamiges. Wer kein Änderungsrecht hat, sieht nur „Neues … …“ und erhält eine eigene Kopie. „Neues Profil“ für einen Ausgang ohne Profil braucht keinen Sonderweg: erst Einstellungen, dann Name. Einen neuen Konflikt sehe ich nicht; Namenskonflikte meldet die Maske wie bisher
  - **E32** Nach „Neues Preset …“ trägt das Modul das neue Preset, nach „Neues Profil …“ trägt der Ausgang das neue Profil (CodeZilla; ersetzt den früheren Namensvergleich)
  - **E33** „Preset aktualisieren“ ohne Rückfrage; nur sichtbar, wenn das Modul ein Preset trägt, das man ändern darf; gesperrte und ausgeblendete Einstellungen bleiben; das Modul trägt danach den neuen Stand; „Profil aktualisieren“ entsprechend (CodeZilla)
- [ ] Profil bearbeiten: Die Knöpfe des Profils stehen in der Kopfzeile der Seitenleiste mit „Zurück“ und „Profil bearbeiten“; „Abbrechen“ entfällt, „Zurück“ bricht die Bearbeitung ab; es sind nie zwei Speichern-Knöpfe zu sehen (Martin)
  - **F13** Solange die Profilmaske offen ist, ist die ganze Hauptmenüleiste gedimmt und gesperrt, einschließlich Reiter (Martin, Variante b)
  - **E40** In der Kopfzeile stehen beide Profil-Knöpfe aus F14 (CodeZilla)
- [ ] Hinweise auf neue Stände von Preset und Profil (Martin)
  - Stand: Der Hinweis „Preset „{Name}“ wurde geändert.“ mit „Übernehmen“ existiert in den Moduleinstellungen, ist aber kaum zu sehen (Martin)
  - **F16** Am Modul steht ein Warnzeichen (wie am Workflow); in den Moduleinstellungen steht ganz oben dasselbe Warnzeichen mit Text zum neuen Stand und dem Knopf zur Übernahme. Ein neuer Profilstand folgt derselben Logik. Haben sich Preset und Profil geändert, gibt es ein Warnzeichen, aber zwei Meldungen mit je eigener Übernahme. Die Übernahme gilt erst mit dem Speichern des Workflows; „Verwerfen“ stellt den alten Stand mit den Warnungen wieder her (Martin)
  - F16 (Fortsetzung): Auf der Seite „Module“ gibt es keine Warnung und keine Übernahme, dort gelten immer die aktuellen Stände; ein neu in den Workflow gelegtes Modul trägt ebenfalls die aktuellen Stände (Beispiel: Transcode1 hat die Warnung zum Profil „Proxy“, das danach eingefügte Transcode2 nicht) (Martin)
  - **E41** Warnzeichen auch in „Überwachen“; „Übernehmen“ nur in „Bearbeiten“, weil die Übernahme ein Speichern braucht (CodeZilla)
  - **E42** Das Warnzeichen am Modul ist das bestehende Symbol neben dem Modulnamen; liegen zusätzlich Ordnerhinweise vor, bleibt es ein Symbol und der Tooltip nennt alle Meldungen (CodeZilla)
- seite workflows: wenn ich einen workflow öffne, steht in hauptmenüleiste oben der pfad workflows / tests - das ist der einzige ort, an dem das vorkommt und es hat insgesamt keinen sinn - auch ohne diesen Pfad, sieht man gut, wo man ist. Diesen Pfad entfernen. 
Ansicht überwachen, wenn ich auf transcode modul klicke, -> Einstellungen: hier stimmt die reihenfolge der settings auch nicht (encoder steht unten), und die ausgänge sind alle ausgeklappt. Die ausgänge sollten dort nur eingeklappt dargestellt werden und ich auch nicht ausklappen lassen

. ist das profil im preset gesperrt, sind alle einträge ausgegraut, außer Name. Das Namensfeld soll dann genauso ausgegraut sein, wie die anderen einträge - andere einträge (pfad, dateiname) sind ebenfalls nicht ausgegraut, obwohl diese einstellungen gesperrt sind (sie lassen sich nicht editieren - die sperre greift also). Bitte prüfe global, dass wir diese regel befolgen: gesperrte elemente sind ausgegraut, sowohl texte (sofern diese nicht schon grau sind), als auch texte in eingabefeldern. Das gilt immer. Programmiere es regel ein, setze diese Werte nicht für alle elemente einzeln (denn das führt zu diesem Fehler), sondern lass sie die regel befolgen.

**4. Workflow-Editor: Hauptmenüleiste**

- [ ] „Starten“ und „Abbrechen“ sind so groß wie „Verwerfen“ und „Speichern“ (Martin)
- [ ] Ein Workflow mit ungespeicherten Änderungen lässt sich nicht starten (Martin)
  - **E34** „Starten“ ist dann gesperrt mit dem Hinweis „Erst speichern oder verwerfen“ (CodeZilla)

**5. Oberfläche gesamt**

- [ ] Alle Hauptmenüleisten vereinheitlichen; Regel: es gibt immer einen Knopf, der orange oder rot hervorgehoben ist (Martin)
  - Stand: Die Seite „Module“ hebt „Neues Preset“ und „Neues Profil“ vorerst bewusst beide hervor (Martin)
  - Stand: HTML mit allen Hauptmenüleisten erneut geliefert (21.12.2026, `.monarch/downloads/hauptmenueleisten.html`)
  - Stand: ohne hervorgehobenen Knopf sind Workflow-Ansicht „Überwachen“ und „Assets“, Leiste der Asset-Liste, Asset-Detail und Seite „Worker“; Dashboard, Assets und Reports haben keine Knöpfe
  - Offen: welche Leisten welchen Knopf hervorheben (Martin, nach Durchsicht der HTML)
    - entscheidung dazu: 
      - 8. module: löschen ist nicht hervergehoben, sondern wie das löschen bei einem gewählten workflow, neues preset + neues profil bleibt in doppell-hervorhebung
      - 14 nutzer: nicht die obere leiste, aber einträge in tabelle: alle abmelden und löschen als icons (so wie bei papierkorb)
      - 3 workflows: löschen geht ganz nach rechts, teilen kommt zwischen duplizieren und starten/pause
      - 18 Einstellungen: jetzt sichern nennen wir um in "Backup erstellen" (sonst fehlt die Abgrenzung zu "Speichern"). Speichern geht an die erste Position nach links. Wir haben eine orangene hervorhebung nie rechts, dafür ist löschen oder abbrechen immer rechts. Rechts also mit "beenden" assoziiert, links mit "erschaffen". 
      - 12 abbrechen hat das falsche symbol - nimm das rote x wie sonst auch, außerdem wechseln freigeben und abbrechen die positionen (playbutton haben wir sonst überall links, x rechts).
      - 15: wir sortieren um: von links nach rechts: client herunterladen, starten, jobs abbrechen, bearbeinen, version ausrollen, zulassen, entfernen
        - client herunterladen ist eigentlich hervorgehoben (orange schrift), aber wir ändern den button auf normal. 
    - analysiere die Hauptmenüleisten inklusive dieser Änderungen: kannst du weiter globale Regeln ableiten, die nicht einheitlich befolgt werden? 
- Hauptleiste links (workflows, module, etc): Über Abmelden steht "Server", vermutlich mein angemeldeter name. Dieser text soll dort entfallen. 

- [ ] Größenklassen: Das ganze UI auf einheitliche Größen prüfen; nebeneinanderstehende Elemente sind gleich groß; Maße kommen aus zentralen Größenklassen (klein, mittel, groß und nötige Zwischenstufen) statt aus Einzelmaßen je Element (Martin)
- [ ] Analyse zeigt in Palette und Modul ein Fragezeichen: Ihr Symbol `shield-check` fehlt in `ui/src/components/Icon.tsx` (CodeZilla, gefunden beim Dummy)

**6. Dummy Fortschrittsanzeigen**

- [ ] Einzelne HTML mit einem Workflow aus allen Modulen, die heute Fortschritt melden; Dummy-Assets laufen in Schleife, die Anzeige im Modulkopf wechselt per Klick die Einheit; Werte in realistischem Maß; Code und Darstellung so nah am echten Marathon wie als einzelne HTML möglich (Martin)
  - Stand: geliefert (21.12.2026, `.monarch/downloads/fortschrittsanzeigen.html`) mit Watchfolder (Scan-Sekunden), Transcode (fps, ETA, %), Kopieren und Verschieben (MB/s, %), Analyse (x, %) und Warten (Restzeit); Feedback von Martin folgt im Log
- feedback:
  - das am ausgang ein Zähler steht ist sicherlich ein Fehler? Falls nicht: das soll so nicht sein. Die Ausgänge haben nur namen, die Zähler stehen in der Tabelle in der Modulmitte
  - die Fortschrittsanzeigen gefallen mir sehr gut! Nur die Änderung: der Text mit den Einheiten (MB/s, ETA, ...) wird etwas tiefer gesetzt und kleiner. wir können ihn einfach auf die Zeile vom Modultyp rechtsbündig setzen, gleich schriftgröße und grau verwenden, zum rechten modulrand hin den platz so wie jetzt beibehalten. 

### Module – übergreifende Entscheidungen

- **E2** Metadaten – Schlüssel – `snake_case`: `clip_id`, `identifier`, `title`, `collection`, `veritone_id`, `masters`, `ffe_tafel`, `silence_expected`, `restore_master`
- **E24** Zugangsdaten – Ort und Rechte – Einstellungen → neuer Abschnitt „Anbindungen“ (EditShare, Veritone, später ARK), nur für Admins wie SMTP, nur in der Datenbank; der Worker erhält sie nur mit dem Job, speichert sie nicht und schreibt sie nie ins Log
- **F2** Bestand – kein Bestand aus Marathon 1; nichts darf den Stand von Marathon 1 überschreiben
- **E31** Schutz – Marathon 2.0 schreibt nie in Felder, Dateien oder Aufträge, die Marathon 1 nutzt; schreibende Module gegen EditShare, Veritone und ARK laufen bis zur Inbetriebnahme nur gegen Testfelder oder bleiben ausgeschaltet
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

### Mailversand

- [ ] Versand über Microsoft Graph API (Microsoft 365) als weitere Methode neben SMTP; SMTP bleibt die universelle Methode
  - Offen: Details klärt Martin (App-Registrierung im Tenant, Berechtigung zum Senden, Wahl der Methode in Einstellungen → Mailversand); Einrichtung wie bei SMTP nur über die Oberfläche, Daten nur in der Datenbank

### Zugang und Sicherheit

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
