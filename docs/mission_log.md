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

Detailänderungen nach Martins Durchsicht von Transcoder 2, Runde 4, dazu die Punkte aus „Oberfläche“ und die Prüfung der Größen im ganzen UI.

**offene Fragen Codezilla**
- 

**Transcode im Workflow-Editor**

- [ ] Ein Ausgang ohne Namen hat im Modul auf der Arbeitsfläche schon dieselbe Höhe wie ein benannter Ausgang; heute ist er kaum sichtbar (Martin)
- [ ] Seitenleiste, Ausgangsliste: Ausgangsname ohne Unterstreichung bei Mouseover; mehr Abstand zwischen Ausgangsname und Profilname (Martin)
- [ ] Profil bearbeiten: „Als neues Profil speichern“ entfällt; ein Knopf je nach Name: Name schon vergeben → das vorhandene Profil wird mit den aktuellen Einstellungen überschrieben, Name neu → neues Profil mit diesem Namen und diesen Einstellungen (Martin)
  - Offen: Beschriftung der beiden Zustände, gemeinsam mit den Preset-Knöpfen (siehe dort, Martin)
  - **E32** Maßgeblich ist der Name unter den Profilen derselben Art; gehört er einem Profil ohne Änderungsrecht, ist der Knopf gesperrt mit „Name bereits vergeben: {name}“; Umbenennen eines Profils geht damit nur noch über die Seite „Module“ (CodeZilla)
- [ ] Profil bearbeiten: Der Speichern-Knopf des Profils steht in der Kopfzeile der Seitenleiste mit „Zurück“ und „Profil bearbeiten“; „Abbrechen“ entfällt, „Zurück“ bricht die Bearbeitung ab; es sind nie zwei Speichern-Knöpfe zu sehen (Martin)
  - Offen: Was passiert mit der Hauptmenüleiste (Verwerfen, Speichern, Starten, Abbrechen, Reiter), solange die Profilmaske offen ist? (Martin)
    - a) Knöpfe gesperrt und ausgegraut wie andere gesperrte Knöpfe; Reiter bleiben bedienbar
    - b) ganze Leiste gedimmt und gesperrt, einschließlich Reiter
    - c) die Seitenleiste reicht bis nach oben und überdeckt die Leiste
  - Vorschlag: b) – kein Reiterwechsel verwirft unbemerkt die Profilbearbeitung, Titel und Status des Workflows bleiben lesbar; c) verdeckt Titel und Status und ist der größte Umbau
  - entschieden: variante B
- [ ] Unten in der Seitenleiste ersetzen zwei Knöpfe „Als Preset speichern“: Preset mit den aktuellen Einstellungen überschreiben und neues Preset (Maske für Name und Beschreibung) (Martin)
  - Offen: Beschriftung, Umsetzung erst nach OK (Martin); „…“ heißt: danach öffnet sich die Maske für Name und Beschreibung; der Profil-Knopf (oben) folgt demselben Satz
    - 1) Preset: „Preset aktualisieren“ / „Neues Preset …“ · Profil: „Profil aktualisieren“ / „Neues Profil anlegen“
    - 2) Preset: „Preset überschreiben“ / „Als neues Preset …“ · Profil: „Profil überschreiben“ / „Als neues Profil anlegen“
    - 3) Preset: „Preset speichern“ / „Preset speichern unter …“ · Profil: „Profil speichern“ / „Profil anlegen“
  - Vorschlag: 1) – nah an Martins Wortwahl, „aktualisieren“ sagt, dass ein bestehender Eintrag einen neuen Stand bekommt; 3) kollidiert mit „Speichern“ in der Hauptmenüleiste, also genau der Verwechslung, die der Release beseitigt
  - **E33** Preset überschreiben ohne Rückfrage; der Knopf erscheint nur, wenn das Modul ein Preset trägt, das man ändern darf; gesperrte und ausgeblendete Einstellungen bleiben; das Modul trägt danach den neuen Stand (CodeZilla)
  - entscheiden: variante 1
  - ergänzung: bei preset ist name teil des presets und kann nur auf modulseite geändert werden - bei profil ist name teilt der einstellungen, lass uns das gleich behandeln. Den Namen eines Profils kann ich nur eingeben, wenn ich die Einstellungen als neues Profil speichere (oder auf der Modulseite). Dann ist die benennung der buttons ebenfalls gleich: Preset aktualisieren“ / „Neues Preset …“ - preset wird mit profil getauscht, wenn man in den Profileinstellungen ist. Löst das noch andere konflikte?
- [ ] Ein geändertes Preset zeigt im Workflow keinen neuen Stand an, der Workflow bleibt ohne Hinweis beim alten Stand (Martin); Soll laut `docs/spec/presets.md`: Hinweis „Preset „{Name}“ wurde geändert.“ mit „Übernehmen“ und „Preset geändert: {Modulnamen}“ in der Aktionsleiste
  - [ ] aktualisierung: doch, der hinweis existiert, aber sehr dezent. Es gibt einen Button in den Moduleinstellungen mit hinweis und übernahme
  - [ ] wir ändern das zu: am modul gibt es ein Warnzeichen (das gleiche, wie beim Workflow), in den moduleinstellungen gibt es ganz oben das gleiche warnzeichen, mit text zum update und den button für die Übernahme. die übernahme ist nur gültig, wenn der workflow gespeichert wurde, über verwerfen komme ich wieder zum alten stand (und die warnungen sind wieder da). 
  - [ ] wenn sich das profil ändert, haben wir die gleiche logik. warnung und option zur übernahme stehen zuoberst. wenn sich preset und profil geändert haben, gibs es nur ein Warnsymbol, aber zwei meldungen und jeweils die option zur übernahme
  - [ ] wenn ich auf der modulseite bin, und das profil hat sich geändert, gibt es dort keine warnung und keine option zur übernahme. dort gelten immer die aktuellen settings. die aktuellen settings gelten auch, wenn ich das modul neu in den Workflow lege, zb. Transcode1 liegt im workflow, das profil "proxy" hat sich geändert. Transcode1 bekommt die Warnung. Jetzt lege ich transcode2 in den Workflow, dieser hat schon das update angewandt und keine warnung. 

**Workflow-Editor**

- [ ] „Starten“ und „Abbrechen“ sind so groß wie „Verwerfen“ und „Speichern“ (Martin)
- [ ] Ein Workflow mit ungespeicherten Änderungen lässt sich nicht starten (Martin)
  - **E34** „Starten“ ist dann gesperrt mit dem Hinweis „Erst speichern oder verwerfen“ (CodeZilla)

**Oberfläche**

- [ ] Alle Hauptmenüleisten als HTML rendern zum Vergleich und zur Vereinheitlichung; Regel: es gibt immer einen Knopf, der orange oder rot hervorgehoben ist (Martin)
  - Stand: Die Seite „Module“ hebt „Neues Preset“ und „Neues Profil“ vorerst bewusst beide hervor (Martin)
  - Stand: HTML liegt Martin vor (21.12.2026, `.monarch/downloads/hauptmenueleisten.html`); Vereinheitlichung nach seiner Durchsicht - nein, die html bitte nochmal senden, ist nicht angekommen. 
  - Stand: ohne hervorgehobenen Knopf sind Workflow-Ansicht „Überwachen“ und „Assets“, Leiste der Asset-Liste, Asset-Detail und Seite „Worker“; Dashboard, Assets und Reports haben keine Knöpfe
  - Offen: welche Leisten welchen Knopf hervorheben (Martin)
- [ ] Größenklassen: Das ganze UI auf einheitliche Größen prüfen; nebeneinanderstehende Elemente sind gleich groß; Maße kommen aus zentralen Größenklassen (klein, mittel, groß und nötige Zwischenstufen) statt aus Einzelmaßen je Element (Martin)
- [ ] Seite „Module“, Hauptmenüleiste: „Löschen“ nicht rot, sondern normal (Martin)
- [ ] Seite „Module“: Spalte „Besitzer“ in der Tabelle „Presets“ (Martin)
  - Stand: Presets haben einen Besitzer; neue Presets legen nur Admins an (Anzeige „Admin“), Nutzer besitzen nur Presets aus Release A (`docs/spec/presets.md`)
  - **E35** Die Spalte kommt unabhängig von der Frage nach Nutzer-Presets (CodeZilla)
- [ ] Seite „Module“ für Nutzer: eigene Presets in der Übersicht sehen und bearbeiten (Martin)
  - Stand: Die Seite ist für Nutzer sichtbar, Presets nur schreibgeschützt; Anlegen, Ändern und Löschen von Presets ist nur Admins erlaubt, „Als Preset speichern“ ebenso
  - Offen: Dürfen Nutzer eigene Presets anlegen, ändern und löschen (Seite „Module“ und Preset-Knöpfe im Editor)? (Martin)
    - a) ja; Sperren, Ausblenden und Teilen bleiben bei Admins
    - b) ja, wie bei Profilen; Nutzer dürfen ihre eigenen Presets auch teilen
    - c) nein; Presets bleiben bei Admins
  - Vorschlag: a) – Nutzer arbeiten mit eigenen Vorlagen, was in den Paletten anderer erscheint, steuern weiter die Admins; Sperren und Ausblenden wirken nur gegenüber anderen Nutzern und sind bei eigenen Presets ohne Nutzen
  - entscheidung: nutzer dürfen eigene presets und profile erstellen. Ein nutzer kann nur über die optionen im preset verfügen, die für ihn min. sichtbar sind. eine für den nutzer nur sichtbare einstellung kann von ihm auch nur max. sichtbar geteilt werden. kurz: wir nehmen ein kaskariendes berechtigungsmodell, ein drittnutzer kann nicht mehr als der zweitnutzer. profile lassen sich nie zur bearbeitung teilen, immer nur zur verwendung. das gilt auch für profile, die ein nutzer anlegt. Um die sicherheit zu wahren, muss "teilen" eine eigenschaft des Presets und profils werden. als besitzer kann ich entscheiden, ob das objekt von einem nutzer, dem ich es freigegeben habe, weitergeteilt werden darf.
- [ ] Seite „Module“: Preset ebenfalls ausblendbar, falls kein Logikfehler (Martin)
  - Offen: wo ausgeblendet (Palette, Moduleinstellungen?) und ob Name und Beschreibung des Presets im Modul trotzdem verfügbar bleiben (Martin)
    - a) der Admin blendet im Preset das Feld „Preset“ aus (Auge wie bei anderen Einstellungen); für Nutzer ist es in den Moduleinstellungen unsichtbar und gesperrt; Palette, Modulname und Beschreibung bleiben
    - b) wie a), zusätzlich zeigt das Modul Name und Beschreibung des Presets nicht mehr an
  - Vorschlag: a) – die Palette braucht den Preset-Namen als Eintrag, ob ein Preset dort erscheint, regelt schon die Freigabe; Modulname und Beschreibung gehören dem Modul und bleiben lesbar
  - entscheidung: variante a) - Name, Beschreibung sichtbar, in moduleinstellungen ist "preset" mit dropdown nicht sichtbar, wenn dieser eintrag ausgeblendet ist
  - in den preset-einstellungen: wenn das schloßsymbol geschlossen ist, soll es rot sein (nicht der button, nur die linien vom icon). Sperre ich zusätzlich die Anzeige, wird das durchgestrichene Auge rot, das schloß bekommt wieder sein normales weiß - in anderen worten; die aktivierte sperrregel macht das Icon rot, das ist entweder das schloß oder das auge. 
  - transcode-modul: die einstellungen zwischen modulseite und workflow unterscheiden sich in der reihenfolge. auf dem modulseite steht encoder ganz unten, im workflow steht es mit im oberen bereich. es gilt das layout vom workflow. Bitte prüfe alle module auf konsistenz und stelle sicher, dass eine solche abweichung nicht nochmal passieren kann. Das Layout des seitenmenüs ist im workflow und auf der modulseite immer gleich. auf der modulseite kommen noch die sichtbarkeits und sperrung als option hinzu.
- dummy:
  - vor einigen iterationen hatten wir mal besprochen, dass fortschrittsanzeigen im kopfbereich des moduls zu sehen sind, mit umschaltbaren einheiten (mb/s, eta, ...). Ich habe seit dem keinen Workflow produktiv laufen lassen, daher habe ich das noch nie gesehen. Ich werde auch in den nächsten Wochen keinen Workflow produktiv schalten, sondern weiter den funktiosumfang ausbauen. Dennoch will ich diese Fortschrittsanzeige mal sehen. Erstelle mir einen Dummy, dort ist ein Workflow mit allen Modulen, die heute so einen Fortschrittsanzeige können. Die Module verarbeiten Dummy-Assets in Schleife, so dass die Anzeigen sich bewegen. wenn es möglich ist, die einheiten der anzeigen umzustellen, in dem ich dort klicke, dann bau das in den Dummy mit ein. Der Workflow muss keinen Sinn ergeben, die einheiten müssen nicht stimmen, sollten aber in einem realistischen Maß liegen. Bleibe beim Code und in der Darstellung bitte so nah am echten Marathon, wie es techn. als einzelne HTML umsetzbar ist. 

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
