# Oberfläche

Das Datenmodell für Freigaben und Sperren steht in [access.md](access.md), für Graphen und Aktivität in [workflows.md](workflows.md), für die Preset-Seite in [presets.md](presets.md).

## Navigation und Rollen

Die Hauptnavigation hat die Gruppen „Übersicht“ mit „Dashboard“, „Workflows“, „Module“, „Assets“ und „Reports“ sowie „System“ mit „Nutzer“, „Worker“, „Papierkorb“ und „Einstellungen“. „Nutzer“, „Papierkorb“ und „Einstellungen“ sind nur für Admins sichtbar. „Reports“ ist ausgegraut, bleibt anklickbar und öffnet eine ausgegraute Seite ohne Funktion oder Datenabfragen. Die Seite „Module“ folgt im Release „Profile & Presets“ ([presets.md](presets.md)).

Einstellungsfelder vom Typ `rows` erscheinen als Tabelle mit den Spalten der Einstellung, einer Schaltfläche zum Entfernen je Zeile und der Schaltfläche `add_label` darunter; mit `row_id: true` erhält jede neue Zeile eine zufällige `id` aus `r_` und 8 Hex-Zeichen. Ausgänge aus Einstellungen ([engine.md](engine.md)) erscheinen wie feste Ausgänge am Modul; im Überwachungsmodus steht hinter dem Label die Zahl aus `counters.outputs`, wenn vorhanden.

Admins verwalten alle Workflows, Worker, Einstellungen und Nutzer. Normale Nutzer sehen eigene und freigegebene Workflows, Assets und Reports sowie Worker nur lesend. Die Live-Verbindung übermittelt Ereignisse zu geänderten Tabellen, keine Datensätze; die Oberfläche lädt die gefilterten Daten erneut über die API. Neben dem Logo steht unter „marathon“ die Version `v{app_version}`; der Wert wird beim Build aus `marathon/common/version.py` gelesen. In Dev zeigt die linke Hauptleiste unter Logo und Name den Banner „Dev-Server“, eingeklappt „Dev“; Details stehen in [dev-prod.md](dev-prod.md).

## Rahmen

Auf allen Seiten stehen links die Hauptnavigation, oben die Hauptmenüleiste (`PageHeader`) mit den Hauptaktionen und der Stapelverarbeitung für die Auswahl, darunter bei Bedarf die Filterleiste (wie `StatusTabs` bei Assets) und dann die Haupttabelle (`DataTable` mit Mehrfachauswahl) samt Aktionen je Eintrag. Es gibt keine Drei-Punkte-Menüs. Auf „Einstellungen“, „Papierkorb“ und „Nutzer“ laufen Rückfragen und Vorgänge über ein Seitenpanel, nicht über eine Rückfrage des Browsers. Bestehende Ausnahmen mit Rückfrage des Browsers sind „In den Papierkorb verschieben“ in der Workflow-Liste und „Sperre aufheben“ (`EditLockNotice.tsx`). Das Verbindungs-Overlay hat kein rotes X. Beispiele in Tooltips, Platzhaltern, Hilfe- und Fehlertexten sind neutral: `fileserver`, `192.168.1.10`, `https://marathon.example`, `example.com` und `\\fileserver\media`.

## Workflow-Editor

Der Editor wechselt zwischen „Überwachen“ und „Bearbeiten“. Im Modus „Bearbeiten“ zeigt die Palette alle Bausteine aus `GET /api/v1/module-types`, gruppiert nach Kategorie. Ein Klick auf die Kategorie-Überschrift (mit Pfeil `chevron-down` bzw. `chevron-right`) klappt sie auf oder zu; anfangs sind alle aufgeklappt. Die zugeklappten Kategorien stehen als JSON-Liste in `localStorage` unter `marathon.palette.collapsed`. Bei einem Suchbegriff sind alle Kategorien mit Treffern aufgeklappt, ohne den gespeicherten Zustand zu ändern; Nutzer mit Workflow-Recht `view` können den Workflow ansehen, `use` erlaubt Ausführung und `edit` das Bearbeiten und Speichern. Ein Teilen-Dialog wird ausschließlich für Workflows angeboten.

Ist ein Modultyp im aktuellen Katalog nicht bekannt, zeigt der Editor das Icon `workflow` und die Beschreibung „Unbekannter Modultyp“.

Beim Speichern eines vorgeschlagenen Graphen ruft die Oberfläche die Auswirkungsprüfung auf. Wenn laufende Assets betroffen sind, erscheint im Seitenpanel „Änderung betrifft laufende Assets“ mit je Modul „{Name}: {n} Assets, {m} laufende Jobs werden abgebrochen“ sowie „Abbrechen“ und „Speichern“.

Workflow-Steuerung in der Workflow-Liste (Zeile und Kopfleiste für die Auswahl), in der Workflow-Ansicht und in den Workflow-Zeilen des Dashboards: eine Schaltfläche „Pause“ (Symbol `pause`) bei „aktiv“, sonst „Starten“ (Symbol `play`, auch bei „Wird pausiert“ zum Fortsetzen), daneben „Stopp“ (Symbol `stop-red`, rot und mittig), aktiv bei „aktiv“, „Wird pausiert“ und „pausiert“. Betrifft der Stopp Assets (Summe aus `asset_counts.pending`, `in_progress` und `on_hold` über die Auswahl), öffnet sich das Seitenpanel „Workflow stoppen?“ (bei mehreren „Workflows stoppen?“) mit „{n} Assets werden sofort abgebrochen und müssen dem Workflow neu zugeführt werden.“ (bei 1: „1 Asset wird sofort abgebrochen und muss dem Workflow neu zugeführt werden.“) sowie „Abbrechen“ und „Stoppen“ (rot); ohne betroffene Assets wird sofort gestoppt. Status: „aktiv“, „Wird pausiert“, „pausiert“, „gestoppt“. Meldungen: „Workflow gestartet“, „Workflow wird pausiert“ (Antwort mit `pausing`) bzw. „Workflow pausiert“, „Workflow gestoppt“; bei mehreren „{n} Workflows gestartet“, „{n} Workflows pausiert“, „{n} Workflows gestoppt“. Der Asset-Status `cancelled` heißt „Abgebrochen“.

Im Modus „Überwachen“ zeigt ein reguläres Modul die Zähler „wartet“, „läuft“, „erledigt“ und „Fehler“. Das Warten-Modul zeigt dieselben Zähler; ein Asset in der Wartezeit zählt als „läuft“. Das Watchfolder-Modul zeigt „neu“ (Assets des zuletzt abgeschlossenen und des laufenden Scans) und „erfasst“; mit dem nächsten Scan wechseln die neuen zu „erfasst“. Die Asset-Zeitleiste zeigt je Asset den Ausgang aus `job_assets.output_id`.

Das Modul-Log hat die Reiterbezeichnung „Logs“. Es zeigt die neuesten 500 Warnungen und Fehler des Moduls einschließlich Jobs in aufsteigender Zeitreihenfolge: Zeit, Stufe, Asset-Name oder „–“, Worker-Name oder „–“ und Text. Ohne Einträge erscheint „Keine Vorkommnisse“. Die Liste nutzt die verfügbare Höhe des Seitenpanels. Einstellungen sind im Modus „Überwachen“ schreibgeschützt und ausgegraut. Verbindungslinien beginnen und enden am äußeren Rand der Kreise, auch beim Ziehen.

### Darstellung: Block „Original“ und Ausgangs-Knoten (Release B, B2)

Reine Darstellung: Engine, Graph, Ausgangs-IDs und Verbindungen bleiben unverändert.

- **Block „Original“:** Ein Modul mit dem Ausgang `original` (Kopieren, Transcode) zeigt diesen Ausgang nicht am Modul, sondern an einem kleineren Block „Original“ rechts neben dem Modul. Eine feste, nicht löschbare Linie führt von der Mitte der rechten Modulkante zum Block; der Block trägt rechts den Ausgang `original` mit seinem Zähler.
- **Ausgangs-Knoten:** Hat ein Modul mehr als einen Ausgang aus Einstellungen (`outputs_from`), stehen diese an einem Knoten mit dem Label der Einstellung (z. B. „Renditions“), fest mit dem Modul verbunden; je Ausgang eine Zeile mit Label, Zähler und Anschluss. Bei genau einem steht er wie bisher am Modul. Wechselt die Zahl von 1 auf 2, hängt die bestehende Verbindung am selben Ausgang nun am Knoten (gleiche Ausgangs-ID).
- Feste Ausgänge außer `original` (z. B. „Abgelehnt“, „Fehler“) bleiben am Modul.
- Block und Knoten haben kein eigenes Panel; ein Klick wählt das Modul. Beide lassen sich im Modus „Bearbeiten“ verschieben und folgen dem Modul; ihre Lage relativ zum Modul steht im reservierten Schlüssel `_layout = {"original": {"x", "y"}, "outputs": {"x", "y"}}` der Moduleinstellungen (fehlt er: „Original“ rechts oberhalb, Knoten rechts unterhalb der Modulmitte, ohne Überlappung). `_layout` zählt nicht als Änderung der Einstellungen (Presets, „Übernehmen“).

### Fortschritt im Modul (Release B, B3)

Im Modus „Überwachen“ lädt der Editor einmal je Sekunde `GET …/progress` ([progress.md](progress.md)), solange die Seite sichtbar ist.

- Der Kopfbereich des Moduls (Icon, Name, Art) wird von links nach Anteil `done` gefüllt, im Blau der aktiven Verarbeitung, stark gedämpft im Hintergrund; ohne `done` keine Füllung.
- Rechts im Kopfbereich eine kleine Zahl im ausgegrauten Grau der Oberfläche: bei Jobs umschaltbar per Klick zwischen Tempo („{v} MB/s“ mit einer Nachkommastelle, „{v} fps“ ganzzahlig, „{v}x“ mit einer Nachkommastelle), Restzeit („ETA m:ss“, ab einer Stunde „ETA h:mm:ss“) und Prozent („{n} %“); Wahl je Modul im Browser gespeichert. Warten: Restzeit „{n} s“ bzw. „m:ss“. Scan: Laufzeit „{n} s“. Ohne Wert keine Zahl.
- Moduldetails: Reiter „Jobs“, „Assets“ und „Worker“ zeigen zusätzlich die Spalte „Tempo“; bei „Worker“ mit der Auswahl „Seit Start“, „Tag“, „Stunde“, „Minute“ (Standard „Seit Start“).

## Freigaben und Sperren

Stufentexte: `view` „Ansicht“, `use` „Verwendung“, `edit` „Bearbeitung“, `owner` „Besitzer“. Die zentrale Prüfung `has_access(access, minimum)` dient der Freigabeprüfung.

Der Workflow-Teilen-Dialog hat den Titel „Teilen“. Admins können unter „Besitzer“ „Admin“ oder einen Nutzer auswählen. Der Schalter „Teilen“ aus schaltet alle Freigaben ab; eingeschaltet werden „Alle“ und einzelne Nutzer angeboten. Die Nutzerliste hat den Filter „Nach E-Mail filtern“ und die Stufen „–“, „Zur Ansicht“, „Zur Verwendung“ und „Zur Bearbeitung“. Der Abschnitt „Verlauf“ zeigt Zeit, Wer und Text; leer erscheint „Keine Einträge“.

Der Wechsel in „Bearbeiten“ erwirbt eine Bearbeitungssperre, sendet Lebenszeichen und gibt sie beim Verlassen frei. Bei `409` bleibt die Ansicht schreibgeschützt und zeigt „Wird gerade bearbeitet von {name}“. Admins erhalten die Aktion „Sperre aufheben“ mit der Rückfrage „Bearbeitungssperre von {name} aufheben? Nicht gespeicherte Änderungen gehen dort verloren.“ Wird die Sperre verloren oder schlägt ein Speichern mit diesem Konflikt fehl, wechselt die Ansicht in den schreibgeschützten Zustand und zeigt die Meldung an.

## Verwaltung und Einstellungen

### Workflow- und Worker-Verwaltung

Für Worker stehen in Liste und Kopfleiste sowie auf der Seite „Worker-Einstellungen“ die Schaltflächen „Starten“ (Symbol `play`), „Keine neuen Jobs“ (Symbol `jobs-drain`; Drain über `stop-drain`) und „Jobs abbrechen“ (rotes Symbol `jobs-cancel-red`; sofortiger Stopp über `stop-now`, ohne Rückfrage) bereit. Statuslabels: `ready` „bereit“, `draining` „Keine neuen Jobs“, `stopping` „Wird gestoppt“, `stopped` „gestoppt“. Meldungen: „Worker gestartet“, „Worker nimmt keine neuen Jobs an“, „Jobs werden abgebrochen“; bei mehreren „{n} Worker gestartet“, „{n} Worker nehmen keine neuen Jobs an“, „Jobs werden abgebrochen“. Die Worker-Seite zeigt Status, Fähigkeiten, Jobs, Client-Version und „Zuletzt gesehen“. „Status“ ist genau ein Abzeichen, das erste zutreffende in dieser Rangfolge: „wartet auf Freigabe“ (nicht zugelassen), „Offline“ (nicht online oder keine Live-Verbindung), „gestoppt“, „Wird gestoppt“, „Keine neuen Jobs“, „nicht verfügbar“ (`ready`, aber nicht verfügbar; Tooltip `availability_reason`, sonst „nicht verfügbar“), „bereit“ (`ready` und verfügbar: Der Worker kann Jobs annehmen). Die Spalte sortiert nach dieser Rangfolge. Kacheln: „bereit“, „nicht verfügbar“, „Keine neuen Jobs“, „gestoppt“, „Offline“ und „wartet auf Freigabe“, gezählt nach dem angezeigten Status. Dieselbe Anzeige gilt auf der Seite Worker-Steuerung (`/worker-control`); dort entfällt die Zeile „Verfügbar“.

Admins bearbeiten den Worker-Namen und eine sortierbare Fähigkeitenliste mit dem Hilfetext „Weiter oben = höhere Priorität. Nicht in der Liste = übernimmt diesen Modultyp nicht.“ Die Schaltfläche „Version ausrollen“ bleibt „Noch nicht verfügbar“.

### Workflow-Liste

Die Filterleiste enthält „Alle“, „aktiv“ (aktiv oder „Wird pausiert“), „nicht aktiv“ (pausiert oder gestoppt), „geplant“ (mit Zeitplan), „mit Fehlern“ (mindestens ein fehlgeschlagenes Asset) und „geteilt“ (`shared`). Die Zähler zeigen die Treffer je Filter; ein Filterwechsel leert die Auswahl.

### Papierkorb

Die Hauptmenüleiste enthält „Wiederherstellen“ und „Endgültig löschen“ (rot) für die Auswahl; je Eintrag stehen dieselben Aktionen zur Verfügung. „Endgültig löschen“ öffnet das Panel „Endgültig löschen?“ mit „Abbrechen“ und „Endgültig löschen“ (rot). Bei einem Eintrag lautet der Text „„{name}“ wird endgültig gelöscht, mit allen Assets, Jobs und Logs. Das lässt sich nicht rückgängig machen.“; bei mehreren: „{n} Einträge werden endgültig gelöscht, mit allen Assets, Jobs und Logs. Das lässt sich nicht rückgängig machen.“ Erfolgsmeldungen: „„{name}“ endgültig gelöscht“ beziehungsweise „{n} Einträge endgültig gelöscht“.

### Nutzer

Die Tabelle enthält „E-Mail“, „Rolle“, „Letzte Anmeldung“, „Sitzungen“, „Status“ und „Aktionen“. Das geschützte Konto wird als „Server“ angezeigt. „{n} Details“ ist eine gemeinsame Klickfläche und öffnet das Panel „Sitzungen von {Name}“. Die Hauptmenüleiste enthält „Alle abmelden“ und „Löschen“ für die Auswahl. „Löschen“ ist für das Konto „Server“ und das eigene Konto nicht verfügbar. Das Panel heißt je nach Auswahl „Konto löschen?“ oder „Konten löschen?“ und enthält „Konto {name} löschen? Workflows dieses Nutzers sind danach nur noch für Admins sichtbar.“ beziehungsweise „{n} Konten löschen? Workflows dieser Nutzer sind danach nur noch für Admins sichtbar.“, dazu „Abbrechen“ und „Löschen“ (rot). Erfolgsmeldungen: „Konto gelöscht“ beziehungsweise „{n} Konten gelöscht“.

### Einstellungen

Die Einstellungsseite zeigt nur Einstellungen. Die Hauptmenüleiste enthält „Jetzt sichern“, „Backup einspielen“, „Update einspielen“, „Server neu starten“ (rot) und „Speichern“; die Aktionen zum Einspielen von Backup und Update sind nur für Admins sichtbar. „Speichern“ speichert alle Abschnitte einschließlich Backup und zeigt genau eine Meldung „Gespeichert“. Dateiserver und Datei-Dialog sind in [file-dialog.md](file-dialog.md), Backup in [backup.md](backup.md) und Updates in [dev-prod.md](dev-prod.md) beschrieben.

„Server neu starten“ öffnet das Panel „Server neu starten?“ mit „Server jetzt neu starten? Laufende Jobs werden unterbrochen und neu verteilt.“, „Abbrechen“ und „Neu starten“ (rot). Während des Neustarts erscheint das Verbindungs-Overlay.

### Weitere Oberflächenregeln

In der Prioliste stehen „Bearbeiten“ und „Entfernen“ direkt in der Zeile. Auf der Worker-Seite sind Status- und Steueraktionen sowohl in Liste als auch Kopfleiste verfügbar. Freigegebene Workflows folgen denselben Ansichten und Bedienelementen wie eigene Workflows, beschränkt durch ihre Stufe.
