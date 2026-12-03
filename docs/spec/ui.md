# Oberfläche

Das Datenmodell für Freigaben und Sperren steht in [access.md](access.md), für Graphen und Aktivität in [workflows.md](workflows.md), für die Preset-Seite in [presets.md](presets.md).

## Navigation und Rollen

Die Seitenleiste enthält keinen Eintrag „Module“. „Presets“ steht direkt nach „Workflows“. Normale Nutzer sehen weder „Einstellungen“ noch „Nutzer“; Admins sehen beide Bereiche.

Admins verwalten alle Workflows, Worker, Einstellungen und Nutzer. Normale Nutzer sehen eigene und freigegebene Workflows, Assets und Reports sowie Worker nur lesend. Die Live-Verbindung übermittelt Ereignisse zu geänderten Tabellen, keine Datensätze; die Oberfläche lädt die gefilterten Daten erneut über die API. In Dev zeigt die linke Hauptleiste unter Logo und Name den Banner „Dev-Server“, eingeklappt „Dev“; Details stehen in [dev-prod.md](dev-prod.md).

## Workflow-Editor

Der Editor wechselt zwischen „Überwachen“ und „Bearbeiten“. Im Modus „Bearbeiten“ zeigt die Palette alle Bausteine aus `GET /api/v1/module-types`; Nutzer mit Workflow-Recht `view` können den Workflow ansehen, `use` erlaubt Ausführung und `edit` das Bearbeiten und Speichern. Ein Teilen-Dialog wird ausschließlich für Workflows angeboten.

Ist ein Modultyp im aktuellen Katalog nicht bekannt, zeigt der Editor das Icon `workflow` und die Beschreibung „Unbekannter Modultyp“.

Beim Speichern eines vorgeschlagenen Graphen ruft die Oberfläche die Auswirkungsprüfung auf. Wenn laufende Assets betroffen sind, erscheint im Seitenpanel „Änderung betrifft laufende Assets“ mit je Modul „{Name}: {n} Assets, {m} laufende Jobs werden abgebrochen“ sowie „Abbrechen“ und „Speichern“.

Der Workflow-Status „Wird gestoppt“ sperrt Start- und Stopp-Schaltflächen; nach mehr als einer Sekunde wird „Workflow wird gerade gestoppt“ angezeigt. Die API-Fehlermeldung beim Start während des Stoppens lautet ebenfalls „Workflow wird gerade gestoppt“.

Im Modus „Überwachen“ zeigt ein reguläres Modul die Zähler „wartet“, „läuft“, „erledigt“ und „Fehler“. Das Warten-Modul zeigt „läuft“, „erledigt“ und „Fehler“; das Watchfolder-Modul zeigt „neu“ und „wartet“. „Neu“ umfasst Funde des laufenden Scans; nach dessen Abschluss wechseln sie zu „erfasst“. Die Asset-Zeitleiste zeigt je Asset den Ausgang aus `job_assets.output_id`.

Das Modul-Log hat die Reiterbezeichnung „Logs“. Es zeigt die neuesten 500 Warnungen und Fehler des Moduls einschließlich Jobs in aufsteigender Zeitreihenfolge: Zeit, Stufe, Asset-Name oder „–“, Worker-Name oder „–“ und Text. Ohne Einträge erscheint „Keine Vorkommnisse“. Die Liste nutzt die verfügbare Höhe des Seitenpanels. Einstellungen sind im Modus „Überwachen“ schreibgeschützt und ausgegraut. Verbindungslinien beginnen und enden am äußeren Rand der Kreise, auch beim Ziehen.

## Freigaben und Sperren

Stufentexte: `view` „Ansicht“, `use` „Verwendung“, `edit` „Bearbeitung“, `owner` „Besitzer“. Die zentrale Prüfung `has_access(access, minimum)` dient der Freigabeprüfung.

Der Workflow-Teilen-Dialog hat den Titel „Teilen“. Admins können unter „Besitzer“ „Admin“ oder einen Nutzer auswählen. Der Schalter „Teilen“ aus schaltet alle Freigaben ab; eingeschaltet werden „Alle“ und einzelne Nutzer angeboten. Die Nutzerliste hat den Filter „Nach E-Mail filtern“ und die Stufen „–“, „Zur Ansicht“, „Zur Verwendung“ und „Zur Bearbeitung“. Der Abschnitt „Verlauf“ zeigt Zeit, Wer und Text; leer erscheint „Keine Einträge“.

Der Wechsel in „Bearbeiten“ erwirbt eine Bearbeitungssperre, sendet Lebenszeichen und gibt sie beim Verlassen frei. Bei `409` bleibt die Ansicht schreibgeschützt und zeigt „Wird gerade bearbeitet von {name}“. Admins erhalten die Aktion „Sperre aufheben“ mit der Rückfrage „Bearbeitungssperre von {name} aufheben? Nicht gespeicherte Änderungen gehen dort verloren.“ Wird die Sperre verloren oder schlägt ein Speichern mit diesem Konflikt fehl, wechselt die Ansicht in den schreibgeschützten Zustand und zeigt die Meldung an.

## Verwaltung und Einstellungen

### Workflow- und Worker-Verwaltung

Beim Deaktivieren eines Workflows werden aktive Jobs sauber beendet; die Oberfläche zeigt „Wird gestoppt“ und sperrt Start- und Stoppschaltflächen während dieses Zustands. Für Worker stehen Starten und Stoppen in Liste und Kopfleiste bereit. Die Worker-Seite zeigt Status, Verbindung, Fähigkeiten, Jobs, Client-Version und „Zuletzt gesehen“ sowie Kacheln „bereit“, „Wird gestoppt“, „gestoppt“ und „offline“.

Admins bearbeiten den Worker-Namen und eine sortierbare Fähigkeitenliste mit dem Hilfetext „Weiter oben = höhere Priorität. Nicht in der Liste = übernimmt diesen Modultyp nicht.“ Die Schaltfläche „Version ausrollen“ bleibt „Noch nicht verfügbar“.

### Einstellungen

Die Einstellungsseite zeigt nur echte Einstellungen. Im Abschnitt „Ordner-Dialog“ befindet sich das Feld „Server-Adresse“; nach dem Speichern erscheint „Gespeichert“. Der einfache Ordner-Dialog schaltet zwischen „Laufwerke“ und „Server“ (`\\<Server-Adresse>`) um und bleibt bei einem Pfad mit `\\` auf „Server“. Fehlt die Adresse, zeigt er „Keine Server-Adresse eingestellt (Einstellungen)“. Der erweiterte Datei-Dialog ist in [file-dialog.md](file-dialog.md) beschrieben.

In den Einstellungen kann ein Admin den Server über „Server neu starten“ neu starten. Vorher erscheint „Server jetzt neu starten? Laufende Jobs werden unterbrochen und neu verteilt.“ Während des Neustarts wird das Verbindungs-Overlay angezeigt. Nach „Server“ steht Admins außerdem der Abschnitt „Update“ zum Einspielen eines Pakets und Abbrechen eines wartenden Updates zur Verfügung (siehe [dev-prod.md](dev-prod.md)).

### Weitere Oberflächenregeln

Die Prioliste enthält das Menü „Bearbeiten“. Auf der Worker-Seite sind Status- und Steueraktionen sowohl in Liste als auch Kopfleiste verfügbar. Freigegebene Workflows folgen denselben Ansichten und Bedienelementen wie eigene Workflows, beschränkt durch ihre Stufe.
