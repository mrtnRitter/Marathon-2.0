# Mission-Log Marathon 2.0

Laufendes Protokoll: Hier planen wir die Releases und halten fest, was Martin prüft.

- Ein Release ist ein kleiner, lauffähiger Schritt.
- `[ ]` offen. Umgesetzte Punkte werden gestrichen, nicht abgehakt; die Historie liegt in Git.
- Architektur & Vertrag: `docs/spec/` (Einstieg `docs/spec/index.md`); Hinweise für Co-Agenten: `AGENTS.md`
- Marathon 2.0 assimiliert alle bestehenden Tools (Searcher, Restorer, Transcoder, AQC u. a.) als eigene Module; die Tools und Marathon 1 sind nur Vorlagen, übernommen werden die Erkenntnisse, nicht der Code. Abweichende Ergebnisse sind zulässig, solange Marathon 1 produktiv läuft (Martin; Regel in `docs/spec/index.md`, 1.1)
- Abgeglichen mit dem Code: 10.12.2026

---

## Fahrplan

1. **Oberfläche aufräumen & Profile**
2. **Marathon-Nachbau:** danach Modul für Modul; Marathon bleibt Richtschnur für einen hochkomplexen Workflow
3. Danach die übrigen Releases unter „Geplant“ in ihrer Reihenfolge

Jedes Modul ist ein eigener Release. Eine erste Runde wird gebaut, Martin sieht sich jedes Modul an, Detailänderungen folgen später (Martin).

---

## Geplant

Reihenfolge = Umsetzungsreihenfolge. `Offen:` klären wir je Release Punkt für Punkt, bevor der Punkt umgesetzt wird; `Vorschlag:` ist eine Empfehlung, keine Entscheidung. Wo die Spec (`docs/spec/`) und ein offener Punkt sich widersprechen, gilt bis zur Klärung der offene Punkt.

### Release Oberfläche aufräumen & Profile

- [ ] Profile (Transcode, QC) im UI anlegen: Maske je Profilart; die TOML-Profile entfallen ohne Übernahme als Startwerte (Martin)
  - Profile liegen wie Presets auf der Seite „Module“ beim Baustein; Nutzer legen Profile an, teilen erlaubt nur die Verwendung, kein Weiterteilen (Martin)
- [ ] Allgemeines Aufräumen der Oberfläche (siehe Backlog „UI cleanup“) (Martin)

### Marathon-Nachbau – fehlende Module

Ziel: Der Ablauf des alten Marathon (`PROGRESS-MAM/Marathon`) läuft als ein Workflow in Marathon 2.0. Grundlage: README des alten Marathon. Die fehlenden Module stehen in den folgenden Abschnitten; das sind Modulsammlungen, keine Releases. Umgesetzt wird Modul für Modul, je Modul ein Release. Der Workflow ist ein Benchmark und läuft nie produktiv (Martin, F2).

| Schritt im alten Marathon | Modul in Marathon 2.0 | Stand | Release |
|---|---|---|---|
| `update-index`: Suche EditShare ∩ Veritone, neue Clips aufnehmen | Quelle „EditShare-Suche“ | fehlt | EditShare & Veritone |
| FFE-Abgleich setzt `ffe_tafel` | Liste (Abgleich) | fehlt | Bausteine |
| `ingest-master`, `ingest-proxy` über die DEFA-ID | Datei finden nach Muster | fehlt | Bausteine |
| Clip ohne Veritone-ID wartet vor dem Transcode | Weiche nach Metadaten, Warten | Weiche fehlt | Bausteine |
| Prioliste je Stufe nach Kollektion | Prioliste nach Metadaten | Erweiterung | Bausteine |
| Restore-Sammeljob nach Hauptband | Restore (ARK) | fehlt | Restore (ARK) |
| Transcode mit Proxy-Name, FFE-Tafel, neuem Master | Transcode mit Preset | Erweiterung | Transcode |
| EditShare-Feld `39d 10 Mbit Proxy Path` setzen | EditShare-Feld setzen | fehlt | EditShare & Veritone |
| `send-to-ftp`: letzte Prüfung in EditShare und Veritone | Letzte Prüfung | fehlt | EditShare & Veritone |
| FTP-Worker: Tonprüfung | QC mit Prüfplan „Ton“ | Erweiterung | QC |

- Ohne eigenes Modul: Test-Modus → eigener Workflow mit Testliste; `delete-folder` → Backlog „Arbeitsordner je Job & Cleanup-Modul“
- [ ] Berichte wie im alten Marathon: Tagesbericht (Zahlen je Stufe und Kollektion, FTP), Detailbericht je Stufe mit den Fehlern je Asset und den häufigsten QC-Kriterien, Fehlerlisten von Suche, Abgleich und Ingest
  - Entschieden F1
- [ ] Abnahme: Der Workflow „Marathon“ läuft in Dev mit allen Schritten des alten Marathon
  - Entschieden F2

#### Entscheidungen Marathon-Nachbau

Adresse: Modul – Element – Entscheidung. F = Martin, E = CodeZilla.

**Martin**

- **F1** Bericht – Ausgabe – ein Modul „Reports“ als Sammler für Assets und deren Status, dazu die Seite „Reports“; niedrige Priorität, ganz hinten
- **F2** Abnahme – Bestand – kein Bestand aus Marathon 1; der Workflow ist ein Benchmark und läuft nie produktiv; nichts darf den Stand von Marathon 1 überschreiben
- **F3** Liste – Zweck – zum Ansehen und zum Übergeben an andere Workflows oder Module (Sammeln); Beispiel: 200 Restores scheitern am fehlenden Band, genau diese Assets sammeln, Band einlegen, nur sie neu restoren; Listen erlauben weitere Sortierungen: eine große Suche, dann mehrfach filtern über Weichen in verschiedene Pfade
- **F4** Liste – FFE – als Bedingung im Wenn-Modul („Name ist Element von Liste FFE“ → Transcode mit Preset „ffe_filmtafel“); externe Dateien (z. B. Excel) liest ein Modul „Interpreter“ und speist die Werte als Bedingung ein
- **F5** Datei finden – entfällt; Vorarbeiten (vorhandene Master und Proxys) erfasst ein Modul „Fileingest“: läuft einmal mit dem Workflowstart oder manuell, bekommt keine Assets, erzeugt aber welche
- **F6** Prüfungsablage – Der Restore-Master wartet vor einer Weiche, der bestandene QC gibt sie frei, dann Löschen; alte Master sammeln = Löschen durch Verschieben ersetzen; Aufräumen von Hand oder mit einem eigenen Flow
- **F8** EditShare-Suche – Zeitpunkt – eigener Zeitplan, bei jedem Workflow-Lauf (auch nach Zeitplan) und manuell
- **F9** EditShare-Suche – wiederholte Suche – wie heute
- **F10** EditShare-Suche – unvollständige Metadaten – Suche wie heute (der Searcher ist Vorlage), sie liefert leere Felder; ein nachgeschaltetes Modul prüft die kritischen Metadaten und gibt die Assets frei
- **F11** FTP – zweiter Durchgang: Ausgabeordner als Quelle (Fileingest, manuell), QC und Kopieren; welche Clips schon auf dem FTP sind, hält eine Liste fest (auf Liste „fertig“ und Datei vorhanden → QC → Kopieren → Eintrag „auf FTP“); beliebig wiederholbar ohne Dubletten, auch aus einem anderen Workflow
- **F12** Restore (ARK) – Jobs – große Jobs lohnen sich nicht; 2 kleine Jobs, weil es 2 Laufwerke gibt

**CodeZilla**

- **E2** Metadaten – Schlüssel – `snake_case`: `clip_id`, `identifier`, `title`, `collection`, `veritone_id`, `masters`, `ffe_tafel`, `silence_expected`, `restore_master`
- **E4** Weiche – Regeln – von oben nach unten: Feld, Bedingung (gleich, beginnt mit, enthält, vorhanden, leer), optional ohne Groß-/Kleinschreibung; je Regel ein Ausgang plus „Sonst“; die erste passende Regel gilt
- **E5** Weiche – Clip ohne Veritone-ID – Weiche „`veritone_id` vorhanden“ → nein → Warten → zurück zur Weiche; die ID ergänzt die wiederholte Suche (F9)
- **E11** Prioliste – Metadatum – Einträge sind Werte eines gewählten Metadatums (z. B. `collection`); nicht aufgeführte Werte folgen nach Eingangszeit; je Modul eine Prioliste über den bestehenden Datenausgang
- **E13** Transcode – Referenzdateien – Tafel-PNG und FFE-Clips liegen in einem Ordner auf einer Freigabe, der im Preset steht; der Worker liest sie dort
- **E14** Transcode – Neuer Master – eigenes Asset über den Ausgang „Neuer Master“ mit kopierten Metadaten (wie „Original“ beim Kopieren); der Proxy läuft über „Erfolg“ und trägt den Restore-Master als `restore_master` für Löschen oder Verschieben nach dem QC
- **E15** Transcode – Proxy-Name – nach Muster; ein anderer Name oder eine zweite, nicht gemeldete Mediendatei ergibt „Fehler“ (wie alt)
- **E18** QC – Prüfplan und Stille – Prüfplan-Preset wie AQC `qc_plan`; `ffe_tafel` schaltet die FFE-Tools zu, Referenzbild aus dem Preset-Ordner; „Stille erwartet“ ist das Metadatum `silence_expected`, gesetzt über Interpreter und Wenn-Modul (Kollektion und Identifier-Präfix, alt `expected_silence`/`silent_clips`), gelesen von Transcode und QC; im Prüfplan „Ton“ gilt die Ausnahme nicht (wie AQC)
- **E20** Test-Modus – eigener Workflow mit Liste als Quelle und ohne ausliefernde Module; keine Wirkung auf die Produktion
- **E21** EditShare-Suche – Umfang – Kollektionen als Einstellung der Quelle; Kriterien und Feldzuordnung wie `core/search.py` und `core/index.py`; je neuer `clip_id` ein Asset, eine vorhandene `clip_id` (auch erledigt) ergibt kein neues Asset
- **E22** Letzte Prüfung – Kriterien wie alt (genau ein EditShare-Clip, Kollektion, Identifier, Titel und Veritone-ID wie in den Metadaten, Identifier eindeutig in der Kollektion, Barcode genau ein Veritone-Asset); Ausgänge „Bestanden“, „Nicht bestanden“, „Fehler“ (Dienst nicht erreichbar)
- **E23** EditShare-Feld setzen – Fehler – Versuchsregel, danach Ausgang „Fehler“; im Workflow „Marathon“ führt „Fehler“ über Warten zurück zum Modul (wie das alte Wiederholen je Zyklus), wiederholte Fehler stehen im Modul-Log
- **E24** Zugangsdaten – Ort und Rechte – Einstellungen → neuer Abschnitt „Anbindungen“ (EditShare, Veritone, später ARK), nur für Admins wie SMTP, nur in der Datenbank; der Worker erhält sie nur mit dem Job, speichert sie nicht und schreibt sie nie ins Log
- **E25** Restore (ARK) – Bandauswahl – im Baustein; der Kern liefert die wartenden Assets mit Metadaten und die Sammeljob-Schnittstelle
- **E26** Restore (ARK) – Datei des Assets – nach dem Restore der Clip-Ordner
- **E27** Restore (ARK) – Stopp – Stopp bricht den laufenden ARK-Auftrag ab, soweit die ARK API es erlaubt; bei Pause läuft er zu Ende wie jeder Job
- **E28** Liste – Modell – benannte Liste in der Datenbank, für alle Workflows; Einträge mit Asset-Bezug oder Schlüssel und Status; Module „Auf Liste setzen“, Liste als Quelle und Bedingung „steht auf Liste“ im Wenn-Modul; der Interpreter füllt eine Liste aus Excel, CSV oder JSON (ersetzt E6, E7)
- **E29** Wenn-Modul – Bedingungen auf Metadaten (E4), Listen (E28) und Dateisystem („Datei vorhanden“); je Regel ein Ausgang plus „Sonst“
- **E30** Restore (ARK) – Jobs – nur kleine Sammeljobs; Anzahl gleichzeitiger Jobs und Dateien je Job kommen aus dem Preset (Marathon: 2 × 50); keine Höchstzahl im Kern
- **E31** Benchmark – Schutz – Der Benchmark-Workflow schreibt nie in Felder, Dateien oder Aufträge, die Marathon 1 nutzt; schreibende Module gegen EditShare, Veritone und ARK laufen dort nur gegen Testfelder oder bleiben ausgeschaltet

### Release Bausteine für Stapelverarbeitung

Generische Bausteine für den Marathon-Nachbau.

- [ ] Wenn-Modul (Weiche) nach Metadaten, Listen und Dateisystem (z. B. `ffe_tafel`, Kollektion, Präfix des Identifiers, Veritone-ID vorhanden, steht auf Liste, Datei vorhanden)
  - Entschieden E4, E5, E29
- [ ] Baustein „Liste“: benannte Liste für alle Workflows; Assets auf eine Liste setzen, Liste als Quelle, Bedingung „steht auf Liste“ im Wenn-Modul (Martin)
  - Für den Nachbau: FFE-Liste als Bedingung, Zielordner je Kollektion, Testliste als Quelle, Liste „auf FTP“
  - Entschieden F3, F4, F11, E28; dazu Modul „Interpreter“ für externe Listen (Excel, CSV, JSON)
- [ ] Fileingest: Quelle, die einmal mit dem Workflowstart oder manuell einen Ordner einliest und Assets erzeugt (ersetzt `ingest-master` und `ingest-proxy`, F5)
- [ ] Prioliste: Reihenfolge je Modul nach Metadatum (z. B. Kollektion; ersetzt `res/priority.txt`), Metadaten je Eintrag bearbeiten
  - Entschieden E11

### Release Transcode

Vorlage: `PROGRESS-MAM/Transcoder`; Ergebnisregeln aus der README des alten Marathon („Worker-Ergebnis und Auslieferung“).

- [ ] Liest aus den Metadaten `ffe_tafel` (FFE-Tafel bzw. Referenzclips) und „Stille erwartet“ (Kollektion und Präfix des Identifiers); Name des Proxys nach Muster
  - Entschieden E13, E18
- [ ] Neuer Master (repariert oder mit FFE-Tafel), falls der Transcode einen erzeugt
  - Entschieden F6, E14

### Release QC

Vorlage: `PROGRESS-MAM/AQC`.

- [ ] Mit `ffe_tafel` prüft QC gegen das Referenzbild der FFE-Tafel
- [ ] Prüfplan „Ton“ für die Prüfung vor dem FTP: beide Kanäle, keine Stille, kein Rauschen

### Release API-Baustein

Vorlagen: `PROGRESS-MAM/ES-Search`, `TOOLBOX`, altes Marathon (`core/editshare.py`).

- [ ] Baustein „API“ mit Adaptern je System im Kern; Anbindung EditShare unter Einstellungen → „Anbindungen“ (E24)
- [ ] Preset bzw. Variante „EditShare“ mit der Aktion „Felder lesen“ (EditShare-Feld → Metadatum) oder „Felder schreiben“ (Muster → EditShare-Feld); Feldliste, Zuordnung und „Clip finden über“ im Preset
- [ ] Adapter „REST allgemein“ für fremde Systeme
- [ ] Fehler beim Schreiben: Versuchsregel, danach „Fehler“ (E23)
- Entschieden: ein Baustein „API“; je System ein Adapter im Kern (EditShare, Veritone, dazu „REST allgemein“ für fremde Systeme); die spezifische Ausprägung ist ein Preset bzw. eine Variante; ersetzt „ein Baustein je System“ (Martin, Schnitt CodeZilla)
- Entschieden: Prüfen übernimmt das nachgeschaltete Wenn-Modul (F10); die Suche ist ein eigener Quellbaustein ohne Eingang auf denselben Adaptern (CodeZilla)

### Release EditShare & Veritone

Vorlagen: `PROGRESS-MAM/ES-Search`, `TOOLBOX`, altes Marathon (`core/search.py`, `veritone.py`, `index.py`, `ftpcheck.py`, `editshare.py`).

- [ ] Quelle „EditShare-Suche“: EditShare-Suche ∩ Veritone (Barcode = Identifier in derselben Kollektion); legt je Clip ein Asset mit Metadaten an (`clip_id`, Identifier, Titel, Kollektion, `veritone_id`, Masterdateien mit Hash, Größe und Bändern) und erkennt schon erfasste Clips an der `clip_id`
  - Entschieden F8, F9, F10, E21
- [ ] Letzte Prüfung: prüft je Asset neu in EditShare und Veritone (vor dem FTP); Ausgänge „Bestanden“, „Nicht bestanden“
  - Entschieden E22; FTP-Durchgang siehe F11
- [ ] EditShare-Feld `39d 10 Mbit Proxy Path` setzen: Baustein „API“ mit Preset „EditShare – Felder schreiben“
- [ ] Veritone-Anbindung (Anbindung unter Einstellungen → „Anbindungen“, Adapter Veritone, Preset „Veritone – Felder lesen“)
- Entschieden: Die Fachlogik aus `TOOLBOX`, Searcher und `ES-ARK-API` wird als Marathon-Code nachgebaut, ohne Abhängigkeit auf diese Tools (Martin); neue Fremdpakete kommen mit Kern und Worker-Client oder als Zusatzprogramm (Entscheidung Dev & Prod: neue Abhängigkeiten = Kern-Update)

### Release Restore (ARK)

Vorlagen: `PROGRESS-MAM/ES-Restore`, `ES-ARK-API`, altes Marathon (`core/restore.py`, README „Restore-Sammeljobs“).

- [ ] Sammeljobs im Kern: Ein Modul fasst wartende Assets nach einem Schlüssel zu einem Job zusammen; Ergebnisse je Asset schon während des Jobs (alt: Teilberichte)
- Entschieden: Baustein „ARK Restorer“, aufgesetzt als universeller Restore-Baustein, der über eine API Daten von LTO herstellt; die Besonderheiten von EditShare ARK (große Jobs, Bandsperren) liegen im ARK-Teil; eine allgemeine Ableitung erst, wenn andere Restore-Systeme bekannt sind (Martin)
- [ ] Baustein „Restore (ARK)“: kleine Sammeljobs nach Hauptband, Anzahl und Größe aus dem Preset; Hauptbänder laufender Jobs sind gesperrt; ein Versuch je Asset; vollständig, wenn jede Datei restauriert und so groß wie in EditShare ist
  - Entschieden F12, E25, E26, E27, E30
- [ ] Speicherreserve, Stillstand und gesperrte Bänder regelt der Baustein wie ES-Restore heute

### Nacharbeit Worker-Client & Steuerung (später)

Aus der Abnahme des Releases Worker-Client & Steuerung.

- [ ] Downloadseite `https://<Marathon-Adresse>/download` ohne Anmeldung, mit der der Client heruntergeladen wird (nutzt `GET /api/v1/client/download`)
  - Entschieden: Die Zertifikatswarnung des Browsers auf einem Rechner ohne Stammzertifikat wird hier vorerst hingenommen; der installierte Client importiert das Stammzertifikat danach selbst
  - Offen: Inhalt der Seite (nur Schaltfläche oder zusätzlich kurze Installationsschritte) und Verhalten ohne gebautes Client-Paket -- Maraton-Logo und layout / stil von Maraton - Client Download zentral als Button in der Mitte. Begleittext, kurz: Was lädt man runter, was bringt der client dann
- [ ] Client: installation zertificat: braucht es dass auch für den firmen reverse-proxy? Wenn ja, wird cert immer mit installiert, wenn nein, soll es optional im Installer sein (Marathon arbeitet mit einem Proxy - eigenen Proxy verwenden oder Proxy von Marathon (installaliert Zertifikat)). (Martin)  - diese frage ist noch offen
- [ ] Etwas unklar, was jetz die Staus bereit, online und verfügbar darstellen - lässt sich das reduzieren? Verfügbar stellen war als grünen Punkt dar statt "ja" (Martin) - dazu gibt es einen glitch für clients, die noch nicht aktiviert wurden - "nicht aktiviert" steht zwischen den anderen Status und sieht unaufgeräumt aus
- [ ] Client Installer mit Marathon-M als Icon - beachte alle Icon-Größen (16x16 bis 256x256 oder was auch immer der Standard ist) (Martin)
- [ ] Workereinstellungen UI überarbeiten und Rangfolge der Bedingungen klären (Martin) - das geht zum UI Release
- [ ] |[ ] Tray-Icon updated sich zu langsam
- [ ] Starten, Pause und Stopp direkt über das Tray-Menü (Namen siehe Release Workflow-Steuerung)

## Backlog

### Engine und Worker

- [ ] Pfadzuordnung je Worker (Server-Worker unter Linux sieht `/mnt/...` statt `\\server\freigabe`); Linux-Betrieb als Dienst kommt mit dem Release Prod-Installer - ist das nicht schon umgesetzt? Prod-Installer haben wir ja schon.
- [ ] Erreichbare Speicherorte je Worker: Jobs nur an Worker, die die Pfade erreichen – zusammen mit der Pfadzuordnung - gleiche Frage wie oben hier - hatten wir doch schon mit  "[Worker] Pfad gelöst".
- [ ] Watchfolder-Scan in Seiten statt einer Liste in einem Stück, damit auch sehr große Ordner ohne Grenze durchlaufen (heute: Abbruch mit Fehler über 100.000 Dateien, Auflistung höchstens 45 s)
  - Entschieden: Der Worker schickt Seiten `{seq, files, done}`; der Server gleicht jede Seite sofort mit `watch_files` ab, legt stabile Dateien gleich als Asset an und bestätigt erst dann; als verschwunden gilt eine Datei nur nach vollständigem Lauf mit lückenloser Folge (Martin, Ablauf CodeZilla)
  - Entschieden: Keine Obergrenze für Dateien und kein Gesamtlimit für die Laufzeit; ein Lauf läuft, bis er fertig ist. Keine stillen Limits (Martin)
  - Entschieden: Einstellungen global in der Konfiguration; Lebenszeichen höchstens 60 s zwischen zwei Seiten, 5.000 Dateien je Seite (Martin)
  - Entschieden: Abgebrochener Lauf (Lebenszeichen fehlt, Stopp, Lücke) – übernommene Seiten bleiben gültig, nichts gilt als verschwunden, Grund im Modul-Log; Seiten werden bei Netzfehlern mit derselben `seq` erneut gesendet (CodeZilla)
  - Entschieden: Der Worker überspringt Windows-Verzeichnisverbindungen (Junctions) wie symbolische Links, damit kein Lauf endlos kreist (CodeZilla)
  - Entschieden: Ein laufender Scan verhält sich wie ein Job – Pause oder Nicht-Verfügbarkeit des Workers: läuft zu Ende; Stopp des Workers, Pause oder Stopp des Workflows: Abbruch (CodeZilla)
  - Entschieden: „neu“ zählt während des Laufs mit und gilt bis zum Ende des nächsten Laufs (CodeZilla)
  - Vorschlag: Pakete – Migration `0006` (Laufnummer an `watch_files`, Laufzustand an `worker_scan_requests`), Worker-Auflistung in Seiten, Seiten-Endpunkt mit Abgleich und Abschluss (`plan_scan` geteilt), Lebenszeichen im Engine-Takt, Doku; der bisherige Ergebnis-Endpunkt entfällt ohne Übergang

### Module

- [ ] Modulpanel mit ausklappbaren Kategorien zur Sortierung
- [ ] Watchfolder: ersetzte Datei – altes Asset beenden („Quelldatei kann nicht mehr zugeordnet werden“), neues Asset mit Hinweis auf die verlorene Vorgängerdatei
  - Offen: Welcher Status ist „beendet“ – Erledigt oder Fehlgeschlagen?
    - Martin: altes Assets ist mit Status Fehlgeschlagen beendet. Das neue Assets hat keinen Bezug auf die alte Datei, da wir ja genau diesen verlieren, daher hinfällig: "neues Asset mit Hinweis auf die verlorene Vorgängerdatei".
- [ ] Arbeitsordner je Job & Cleanup-Modul: Marschrichtung ein flacher Arbeitsordner je Job, den ein Cleanup-Modul am Ende löscht - mit ist unklar, was damit gemeint ist und es mag etwas aus der sehr frühen Entwicklung sein. Prüfe Specs und Code nach Hinweisen, was wir hiermit meinen und welches Problem wir lösen wollten.
- [ ] [ ] Mailversand - das soll ein Modul werden, lege es bitte mit zu den geplanten modulen. 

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
- [ ] Papierkorb auch für User, aber nur mit deren Elementen - Papierkorb vom Admin sieht alles; setzt Release Freigaben & Besitz voraus (Martin) - das haben wir doch auch schon umgesetzt? 

### Änderungen Martin (diesen Bereich immer im Doc belassen!)

Eingang für neue Punkte; einsortierte Punkte tragen den Vermerk „(Martin)“.

