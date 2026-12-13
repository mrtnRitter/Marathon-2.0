# Mission-Log Marathon 2.0

Laufendes Protokoll: Hier planen wir die Releases.

- Ein Release ist ein kleiner, lauffähiger Schritt.
- `[ ]` offen. Umgesetzte Punkte werden gestrichen, nicht abgehakt; die Historie liegt in Git.
- Architektur & Vertrag: `docs/spec/` (Einstieg `docs/spec/index.md`); Hinweise für Co-Agenten: `AGENTS.md`
- Prüfpläne für Martin stehen in `docs/approval.md`; alle neuen Prüfpläne kommen dorthin (Martin)
- Marathon 2.0 assimiliert alle bestehenden Tools (Searcher, Restorer, Transcoder, AQC u. a.) als eigene Module; die Tools und Marathon 1 sind nur Vorlagen, übernommen werden die Erkenntnisse, nicht der Code. Abweichende Ergebnisse sind zulässig, solange Marathon 1 produktiv läuft (Martin; Regel in `docs/spec/index.md`, 1.1)
- Abgeglichen mit dem Code: 11.12.2026

---

## Fahrplan

1. **Oberfläche aufräumen & Profile**
2. **Module:** Modul für Modul in der Reihenfolge unter „Geplant“

Jedes Modul ist ein eigener Release. Eine erste Runde wird gebaut, Martin sieht sich jedes Modul an, Detailänderungen folgen später (Martin).

---

## Geplant

Reihenfolge = Umsetzungsreihenfolge. `Offen:` klären wir je Release Punkt für Punkt, bevor der Punkt umgesetzt wird; `Vorschlag:` ist eine Empfehlung, keine Entscheidung. Wo die Spec (`docs/spec/`) und ein offener Punkt sich widersprechen, gilt bis zur Klärung der offene Punkt. Entscheidungen: F = Martin, E = CodeZilla.

### Release Oberfläche aufräumen & Profile

- [ ] Profile (Transcode, Analyse) im UI anlegen: Maske je Profilart; die TOML-Profile entfallen ohne Übernahme als Startwerte (Martin)
  - Profile liegen wie Presets auf der Seite „Module“ beim Baustein; Nutzer legen Profile an, teilen erlaubt nur die Verwendung, kein Weiterteilen (Martin)
- [ ] Workereinstellungen: Oberfläche überarbeiten und Rangfolge der Bedingungen klären (Martin)
- [ ] Allgemeines Aufräumen der Oberfläche (siehe Backlog „UI cleanup“) (Martin)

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
  - **F4** Beispiel FFE: „Name ist Element von Liste FFE“ → Transcode mit Preset „ffe_filmtafel“; setzt `ffe_tafel` (Vorlage: FFE-Abgleich im alten Marathon)
  - **E18** (Teil) „Stille erwartet“ ist das Metadatum `silence_expected`, gesetzt über Interpreter und Wenn-Modul nach Kollektion und Identifier-Präfix (Vorlage: `expected_silence`/`silent_clips`)

### Release Modul „Fileingest“

- [ ] Quelle, die einmal mit dem Workflowstart oder manuell einen Ordner einliest und Assets erzeugt; sie bekommt keine Assets
  - **F5** Vorarbeiten (vorhandene Master und Proxys) erfasst der Fileingest; ersetzt „Datei finden nach Muster“ (Vorlage: `ingest-master`, `ingest-proxy` über die DEFA-ID)
  - Ausgabeordner als Quelle für einen zweiten FTP-Durchgang (F11)

### Release Prioliste nach Metadaten

Erweiterung der bestehenden Prioliste.

- [ ] Reihenfolge je Modul nach Metadatum (z. B. Kollektion; Vorlage `res/priority.txt`), Metadaten je Eintrag bearbeiten
  - **E11** Einträge sind Werte eines gewählten Metadatums (z. B. `collection`); nicht aufgeführte Werte folgen nach Eingangszeit; je Modul eine Prioliste über den bestehenden Datenausgang

### Release Transcode

Erweiterung des bestehenden Transcode. Vorlage: `PROGRESS-MAM/Transcoder`; Ergebnisregeln aus der README des alten Marathon („Worker-Ergebnis und Auslieferung“).

- [ ] Liest aus den Metadaten `ffe_tafel` (FFE-Tafel bzw. Referenzclips) und `silence_expected`; Name des Proxys nach Muster
  - **E13** Referenzdateien – Tafel-PNG und FFE-Clips liegen in einem Ordner auf einer Freigabe, der im Preset steht; der Worker liest sie dort
  - **E15** Proxy-Name – nach Muster; ein anderer Name oder eine zweite, nicht gemeldete Mediendatei ergibt „Fehler“ (wie alt)
  - **E18** (Teil) `silence_expected` lesen Transcode und Analyse
- [ ] Neuer Master (repariert oder mit FFE-Tafel), falls der Transcode einen erzeugt
  - **E14** eigenes Asset über den Ausgang „Neuer Master“ mit kopierten Metadaten (wie „Original“ beim Kopieren); der Proxy läuft über „Erfolg“ und trägt den Restore-Master als `restore_master` für Löschen oder Verschieben nach der Analyse
  - **F6** Prüfungsablage – der Restore-Master wartet vor einer Weiche, die bestandene Analyse gibt sie frei, dann Löschen; alte Master sammeln = Löschen durch Verschieben ersetzen; Aufräumen von Hand oder mit einem eigenen Flow
- [ ] Universell: Transcode verarbeitet auch reine Audiomedien (Martin)
- [ ] Vorprüfung: Transcode arbeitet auch ohne vorgeschaltetes Prüfmodul und erkennt den Input deshalb intern selbst; ein vorgeschaltetes Modul (Analyse) ist möglich, aber nicht nötig (Martin)
  - Stand: `run` lehnt nach ffprobe ab (Ausgang „Abgelehnt“: Datei nicht lesbar, kein Videobild, Bildgröße oder Dauer unbekannt; `plan.analyse`, `Rejected`); Ton-, Rand- und Interlace-Analyse, FFE-Tafel und erwartete Stille aus Marathon 1 fehlen noch
  - Offen: Umfang der internen Prüfung, Verhalten bei reinem Audio und Aufgabenteilung mit einem vorgeschalteten Modul – genauer definiert bei der Überarbeitung des Moduls (Martin)

### Release Analyse

Erweiterung der bestehenden Analyse. Vorlage: `PROGRESS-MAM/AQC`.

- [ ] Mit `ffe_tafel` prüft die Analyse gegen das Referenzbild der FFE-Tafel aus dem Preset-Ordner
- [ ] Prüfplan „Ton“, z. B. für die Prüfung vor dem FTP: beide Kanäle, keine Stille, kein Rauschen
  - **E18** Prüfplan-Preset wie AQC `qc_plan`; `ffe_tafel` schaltet die FFE-Tools zu, Referenzbild aus dem Preset-Ordner; im Prüfplan „Ton“ gilt die Ausnahme „Stille erwartet“ nicht (wie AQC)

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

### Release Modul „Reports“

Niedrige Priorität, ganz hinten (F1).

- [ ] **F1** ein Modul „Reports“ als Sammler für Assets und deren Status, dazu die Seite „Reports“
- [ ] Berichte: Tagesbericht (Zahlen je Stufe und Kollektion, FTP), Detailbericht je Stufe mit den Fehlern je Asset und den häufigsten Analyse-Kriterien, Fehlerlisten von Suche, Abgleich und Ingest (Vorlage: Berichte des alten Marathon)

## Backlog

### Assets und Daten

- [ ] Assets hinzufügen: manuell und einfacher Listenimport
- [ ] Asset-Aktionen im Workflow und in der Asset-Ansicht: Nach oben, Abbrechen, Anhalten/Freigeben, Entfernen
- [ ] Aufbewahrung und Aufräumregel der Daten (blockweises Entfernen alter Historien/Logs)
  - Offen: Daten pro Workflow oder global aufheben?
  - Offen: Größenordnung (Assets je Workflow, Anzahl Worker), Aufbewahrungsdauer und konkrete Aufräumregel (was wird wann entfernt?)

### Oberfläche

- [ ] Warten-Modul: leere Asset-Seite bei 5.000+ Assets; nicht reproduzierbar – wartet auf Browser-Konsolenfehler und Klickweg
  - Offener Nebenbefund: Workflow-Reiter „Assets“ startet mit Filter `pending`; Assets im Warten-Modul (`in_progress`) erscheinen erst nach Filterwechsel.
- [ ] Bug-Report: echter Versand per Mail (nutzt den zentralen `[smtp]`-Dienst aus dem Release Zugang & Nutzer)
  - Empfängeradresse in Konfiguration/Einstellungen (keine Zugangsdaten im Code)
  - Server-Endpunkt zum Versenden; „Senden“ ruft ihn auf
  - Meldung bei fehlgeschlagenem Versand statt Erfolgsmeldung, Eingaben bleiben erhalten
  - Zusatzdaten anhängen: App-Version, aktuelle Seite, Browser, Zeitpunkt
  - Offen: Screenshot oder Logauszug mitschicken?
- [ ] Dashboard-Kennzahlen und Asset-Ansicht ausbauen
  - Offen: Welche weiteren Kennzahlen zeigt das Dashboard (z. B. Fehler, Durchsatz) und welche zusätzlichen Spalten/Filter braucht die Asset-Ansicht?
- [ ] Reihenfolge linkes Seitenmenü -> System: Nutzer, Worker, Einstellungen -- Einstellungen immer als letztes, auch wenn noch weitere Optionen dazukommen (Martin; heute: Worker, Einstellungen, Nutzer)
- [ ] Tooltips sollen überall keine Internas preisgeben (IP Adressen, Domain, Server) - immer neutrale Tooltips verwenden (Martin)
- [ ] UI cleanup - Details kommen noch, ich muss mir erstmal alles ansehen - offen für empfehlung zu klaren rollen der UI Elementei (Seitenleisetn, obere Leiste, Tabellen - beispiel: starten ist einmal im oberen Menüband und einmal in der Tabelle - ist oberes Menüband immer global über Mehrfachauswahl? Machen wir das nur in der Tabelle, weil in der echten Welt nicht ständig x Worker ausgeschaltet werden, sondern ab und zu mal einer) (Martin)

### Reports

- [ ] Reports ausbauen: weitere Filter und Kennzahlen

### Mailversand

- [ ] Versand über Microsoft Graph API (Microsoft 365) als weitere Methode neben SMTP; SMTP bleibt die universelle Methode
  - Offen: Details klärt Martin (App-Registrierung im Tenant, Berechtigung zum Senden, Wahl der Methode in Einstellungen → Mailversand); Einrichtung wie bei SMTP nur über die Oberfläche, Daten nur in der Datenbank

### Zugang und Sicherheit

- [ ] Anbindung an übergeordnetes Ökosystem (SSO / Landingpage mit Tool-Übersicht ohne zweiten Login in Marathon; nutzt `AuthProvider` und `users.external_subject` aus dem Release Zugang & Nutzer)
  - Offen: Übernimmt der übergeordnete Server nur den Login oder auch mehrere Instanzen/Mandanten?
- [ ] Geführte Ersteinrichtung: Der erste Admin hinterlegt seine E-Mail-Adresse und erhält darüber den Code; der Notfallzugang per `admin-code` bleibt
  - Erst nach Klärung des Mail-Wegs (SMTP, Graph API) und nach wichtigeren Releases
- [ ] Öffentlicher Zugang aus dem Internet (HTTPS im LAN kommt mit Release HTTPS)
  - Offen: Übernimmt den Zugang von außen ein übergeordneter Server / Reverse-Proxy?
- [ ] Papierkorb auch für Nutzer, aber nur mit deren Elementen; der Papierkorb des Admins zeigt alles (Martin)
  - Stand: Seite und Schnittstelle des Papierkorbs sind nur für Admins freigegeben

### Änderungen Martin (diesen Bereich immer im Doc belassen!)

Eingang für neue Punkte; einsortierte Punkte tragen den Vermerk „(Martin)“.
- download-seite für worker client - wie ist die URL
- client immernoch kein Marathon M im installer und tray
- Wenn Server offline ist, gibt es unten rechts ein rotes X - das soll komplett entfernt werden
- Reihenfolge Seitenmenü -> System: Nutzer, Worker, Papierkorb, Einstellungen
- Textfeld "Notfallzugang" überall entfernen - bei Nutzer nennen wir den Account: Server
- Worker-Steuerung Naming: Pause = laufende Jobs beenden, kein neuen Jobs annehmen -- Stopp = laufende Jobs sofort abbrechen
  - wir brauchen andere Namen dafür, besonders für Pause - Vorschlag: "Jobs beenden" und "Jobs abbrechen" - dazu andere Icons, die den Aspekt Jobs besser beschreiben
- Papierkorb mit Funktion "Endgültig löschen" bei Aktionen - "Endgültig löschen" in rot
- obere Menüleiste in allen Ansichten:
  - funktion: diese Leiste stellt hauptaktionen bereit und stabelverarbeitung (mehrer Workflows starten, teilen, etc)
  - Papierkorb: hier fehlt die Leiste komplett und die Liste mit Einträgen soll mehrfachaufwahl erlauben (gleiche liste wie bei Workflows und worker - funktionen in hauptleiste oben: wiederherstellen und endgültig löschen
- tabelle (vorlage workflows, assets):
  - diese tabelle soll bei allen seiten verwendet werden, die tabellarische ansicht haben (papierkorb, nutzer)
- ansicht workflows: obere filterliste im stil von Assets: aktiv, nicht aktive, geplant und so weiter
- reports wird deaktiviert und ausgegraut - man kann aber noch auf "Reports" klicken und ausgegraut die Seite sehen - ich weiß jetzt noch nicht, wie die Repors funktionieren sollen, es soll später aber auf jeden Fall reports geben
- sämtliche Tooltips überall sollen keine internas preisgeben (zb. 10,0,77,11 -> nein! , zb. looksfilm -> nein!)
- einstellungen: obere menüleiste ergänzen mit : server neu starten (rot), update einspielen (version steht unter marathon m links) - beide punkte entfallen damit aus der liste de einstellungen
- funktion prod-client verstehe ich nicht - bitte erklären
- backup: zwischenüberschrift "Status", einzeilig darunter: auto-backup an/aus -- letztes Backup -- nächstes Backup
- nicht UI, aber bedarf ergänzung: credentials für netzwerkshares: wo sind diese jetzt gespeichert? Müssen in den Settings hinterlegt und gelöscht, aktualisiert werden können
- ordner-dialog: abschnitt "Worker" - was beteutet das? ist im dev leer
- ui hauptelemente, die immer wieder verwendet werden: links: hauptnavigation, auf allen Seiten oben: hauptmenüleiste mit globalen optionen, auf der seite: filterleiste (zb. bei assets), um darunterstehende Tabelle zu filtern, haupttabelle mit allen einträngen und optionen pro eintrag
  - es gibt nie 3-Punkte Menüs
- einstellungen: backup-einstellungen speichern ist doppelt zu speichern in hauptmenüleiste - entfällt 
- was war der Grund für ein backup-passwort?  Können wir backups auch unsicher ohne PW erstellen?
- backup einspielen soll nach backup-datei-typ vorfiltern - welcher dateityp ist unser backup?
- trennung zwischen einstellung und vorgang: backup-plan ist eine einstellung, backup einspielen ist ein vorgang (genauso wie update und server neustart) -> kommt in die Hauptmenüleiste mit Pop-Up und option, jederzeit abzubrechen
 - Nutzer: Spalte Sitzungen mit Zahl der Sitzungen und dazu das Wort "Details" - beides zum draufklicken (als eine unsichtbare Klickbox)
 - Workflow: wenn ich auf Modul in linker seitenleiste klicke, soll es der editorfläche hinzugefügt werden - drag'n'drop geht weiterhin
 - modul prioliste bekommt eingang und ist als filter zu verstehen (gesamtmenge geht hinein, wird anhand der prio neu stortiert und geht in anderer reihenfolge raus) - zu modulüberarbeitung prioliste im Log setzen
 - wenn sich verbindungslinen im workflow kreuzen, soll die darüberliegende linie einen bogen über der darunterliegenden machen, dieses bogen muss sich allzeit dynamisch aktualisieren und mit den linien mit wandern
 - ansicht workflows: verlegen in hauptmenüleiste: überwachen - bearbeiten - module - assets - verwerfen - speichern - wir haben jetzt 3 leisten und verschenken viel vertikalen platz
 - muss "React Flow" unten rechts genannt werden?
 - mindest zoomstufe 3 schritte rauszoomen
 - workflow Überwachen: rechte seitenleiste ist zu breit - platz soll sich an hauptpunkten (Jobs ... Einstellungen) orientieren
 - workflow überwachen: wieder hauptfilterliste verwenden für "seit start", "letzte x" (tag, stunde, minute) für jobs, assets, worker, logs auf jeweiligen tabs - einstellungen gelten pro tab und können pro tab verschieden sein (logs seit start, assets letzte Minute).
 - workflow asstes: hinzufügen und import entfernen - sind ohnehin ohne funktion und ich will es lieber über ein modul lösen oder in workflow-ansicht
 - teilen menü (workflow und module)
   - checkbox "teilen" entfällt - ob geteilt ist oder nicht ergibt sich aus den verteilten Berechtigungen
   - hauptfilterleiste mit berechtigungsoptionen
   - darunter tabelle mit usern und berechtigungsoptionen als icons - pro user mit klick auf icon berechtigung anpassbar, mit x user löschen (alle berechtigungen werden entfernt)
   - fixer eintrag oben: alle mit berechtigungen und löschen (= alle user vom workflow berechtigungen entfernen)
   - darunter freitextfeld für namen oder mail von weiteren user - bei eingabe kommt dropdown liste, mit tab durch listeneinträge kreisen, enter = hinzufügen
   - analog teilen-menü für module
   - welche bedeutung hat verlauf?

 - Module und Presets.
   - der Name des Moduls gehört zum Presets (im Preset Feld "Name" = anzeigename von Modul), genauso beschreibung
   - standardpresets: hier fehlt die Sperre der Einstellungen
   - preset-auswahl ist teil der Einstellungen und kann gesperrt werden - steht als erstes im Moduleinstellungen, ausgegraut wenn unveränderbar
   - 2 Tabelle Profile für die Module, die Profile verwenden + option "Neues Profil"
     - Ergänzen für Transcode und Analyse im log zur Überarbeitung modul:
       - profildialog
        - transcode hat nicht den besprochenen Seitenarm "Original", machen wir aber jetz  eh nochmal anders:
        - ausgänge nach unten in mehreren Schichten:
          - Abgelehnt + Fehler immer als letzte schicht ganz unten
          - Original + Renditions als zweiteilung links und rechts mit andockpunkten links und rechts
            - reihenfolge wird durch renditions in modulsettings bestimmt
            - original als rendition hinzufügbar
            - umbenennung "Rendition" in "Profile"
            - live-update vom Modul, so wie man dort Profile verändert
            - pfeile und kurze aufleuchten zum verschieben der Profile hoch und runter, liveupdate im Editor (auch die verbindungslinen!)
        - analog übernehmen über alles, was rendition, kopie und original hat