# Oberfläche

Das Datenmodell für Freigaben und Sperren steht in [access.md](access.md), für Graphen und Aktivität in [workflows.md](workflows.md), für die Preset-Seite in [presets.md](presets.md).

## Navigation und Rollen

Die Hauptnavigation hat die Gruppen „Übersicht“ mit „Dashboard“, „Workflows“, „Module“, „Assets“ und „Reports“ sowie „System“ mit „Nutzer“, „Worker“, „Papierkorb“ und „Einstellungen“. „Nutzer“, „Papierkorb“ und „Einstellungen“ sind nur für Admins sichtbar. „Reports“ ist ausgegraut, bleibt anklickbar und öffnet eine ausgegraute Seite ohne Funktion oder Datenabfragen. Die Seite „Module“ folgt im Release „Profile & Presets“ ([presets.md](presets.md)).

Einstellungsfelder vom Typ `rows` erscheinen als Tabelle mit den Spalten der Einstellung, einer Schaltfläche zum Entfernen je Zeile und der Schaltfläche `add_label` darunter; mit `row_id: true` erhält jede neue Zeile eine zufällige `id` aus `r_` und 8 Hex-Zeichen. Ausgänge aus Einstellungen ([engine.md](engine.md)) erscheinen wie feste Ausgänge am Modul; im Überwachungsmodus steht hinter dem Label die Zahl aus `counters.outputs`, wenn vorhanden.

Admins verwalten alle Workflows, Worker, Einstellungen und Nutzer. Normale Nutzer sehen eigene und freigegebene Workflows, Assets und Reports sowie Worker nur lesend. Die Live-Verbindung übermittelt Ereignisse zu geänderten Tabellen, keine Datensätze; die Oberfläche lädt die gefilterten Daten erneut über die API. Neben dem Logo steht unter „marathon“ die Version `v{app_version}`; der Wert wird beim Build aus `marathon/common/version.py` gelesen. In Dev zeigt die linke Hauptleiste unter Logo und Name den Banner „Dev-Server“, eingeklappt „Dev“; Details stehen in [dev-prod.md](dev-prod.md).

## Rahmen

Auf allen Seiten stehen links die Hauptnavigation, oben die Hauptmenüleiste (`PageHeader`) mit den Hauptaktionen und der Stapelverarbeitung für die Auswahl, darunter bei Bedarf die Filterleiste (wie `StatusTabs` bei Assets) und dann die Haupttabelle (`DataTable` mit Mehrfachauswahl) samt Aktionen je Eintrag. Es gibt keine Drei-Punkte-Menüs. Auf „Einstellungen“, „Papierkorb“ und „Nutzer“ laufen Rückfragen und Vorgänge über ein Seitenpanel, nicht über eine Rückfrage des Browsers. Bestehende Ausnahmen mit Rückfrage des Browsers sind „In den Papierkorb verschieben“ in der Workflow-Liste und „Sperre aufheben“ (`EditLockNotice.tsx`). Das Verbindungs-Overlay hat kein rotes X. Beispiele in Tooltips, Platzhaltern, Hilfe- und Fehlertexten sind neutral: `fileserver`, `192.168.1.10`, `https://marathon.example`, `example.com` und `\\fileserver\media`.

## Workflow-Editor

Der Editor wechselt zwischen „Überwachen“ und „Bearbeiten“. Im Modus „Bearbeiten“ zeigt die Palette alle Bausteine aus `GET /api/v1/module-types`, gruppiert nach Kategorie. Ein Klick auf die Kategorie-Überschrift (mit Pfeil `chevron-down` bzw. `chevron-right`) klappt sie auf oder zu; anfangs sind alle aufgeklappt. Die zugeklappten Kategorien stehen als JSON-Liste in `localStorage` unter `marathon.palette.collapsed`. Bei einem Suchbegriff sind alle Kategorien mit Treffern aufgeklappt, ohne den gespeicherten Zustand zu ändern; Nutzer mit Workflow-Recht `view` können den Workflow ansehen, `use` erlaubt Ausführung und `edit` das Bearbeiten und Speichern.

Ist ein Modultyp im aktuellen Katalog nicht bekannt, zeigt der Editor das Icon `workflow` und die Beschreibung „Unbekannter Modultyp“.

Beim Speichern eines vorgeschlagenen Graphen ruft die Oberfläche die Auswirkungsprüfung auf. Wenn laufende Assets betroffen sind, erscheint im Seitenpanel „Änderung betrifft laufende Assets“ mit je Modul „{Name}: {n} Assets, {m} laufende Jobs werden abgebrochen“ sowie „Abbrechen“ und „Speichern“.

Workflow-Steuerung in der Workflow-Liste (Zeile und Kopfleiste für die Auswahl), in der Workflow-Ansicht und in den Workflow-Zeilen des Dashboards: eine Schaltfläche „Pause“ (Symbol `pause`) bei „aktiv“, sonst „Starten“ (Symbol `play`, auch bei „Wird pausiert“ zum Fortsetzen), daneben „Abbrechen“ (Symbol `jobs-cancel-red`, rot), aktiv bei „aktiv“, „Wird pausiert“ und „pausiert“. Betrifft das Abbrechen Assets (Summe aus `asset_counts.pending`, `in_progress` und `on_hold` über die Auswahl), öffnet sich das Seitenpanel „Workflow abbrechen?“ (bei mehreren „Workflows abbrechen?“) mit „{n} Assets werden sofort abgebrochen und müssen dem Workflow neu zugeführt werden.“ (bei 1: „1 Asset wird sofort abgebrochen und muss dem Workflow neu zugeführt werden.“) sowie „Zurück“ und „Workflow abbrechen“ bzw. „Workflows abbrechen“ (rot); ohne betroffene Assets wird sofort abgebrochen. Status-Labels bleiben „aktiv“, „Wird pausiert“, „pausiert“, „gestoppt“. Meldungen: „Workflow gestartet“, „Workflow wird pausiert“ (Antwort mit `pausing`) bzw. „Workflow pausiert“, „Workflow abgebrochen“; bei mehreren „{n} Workflows gestartet“, „{n} Workflows pausiert“, „{n} Workflows abgebrochen“. Der Asset-Status `cancelled` heißt „Abgebrochen“.

Im Modus „Überwachen“ zeigt ein reguläres Modul die Zähler „wartet“, „läuft“, „erledigt“ und „Fehler“. Das Warten-Modul zeigt dieselben Zähler; ein Asset in der Wartezeit zählt als „läuft“. Das Watchfolder-Modul zeigt „neu“ (Assets des zuletzt abgeschlossenen und des laufenden Scans) und „erfasst“; mit dem nächsten Scan wechseln die neuen zu „erfasst“. Die Asset-Zeitleiste zeigt je Asset den Ausgang aus `job_assets.output_id`. Die Asset-Liste (Workflow-Reiter „Assets“ und Seite „Assets“) hat keine Aktionen „Hinzufügen“ und „Import“; Assets kommen über Module.

Das Modul-Log hat die Reiterbezeichnung „Logs“. Es zeigt die neuesten 500 Warnungen und Fehler des Moduls einschließlich Jobs in aufsteigender Zeitreihenfolge: Zeit, Stufe, Asset-Name oder „–“, Worker-Name oder „–“ und Text. Ohne Einträge erscheint „Keine Vorkommnisse“. Die Liste nutzt die verfügbare Höhe des Seitenpanels. Einstellungen sind im Modus „Überwachen“ schreibgeschützt und ausgegraut. Verbindungslinien beginnen und enden am äußeren Rand der Kreise, auch beim Ziehen.

### Hauptmenüleiste der Workflow-Ansicht (Release Profile & Presets, Martin)

Die Workflow-Ansicht hat genau eine Hauptmenüleiste (`PageHeader`); eigene Leisten für die Reiter und für den Editor gibt es nicht. Zwei Konzepte (Martin):

- **Ansicht**, links direkt nach Breadcrumb „Workflows / {Name}“ und Titel mit Problemhinweis und Status: drei gleichartige Reiter (`Tabs`) „Überwachen“ (Symbol `activity`), „Bearbeiten“ (Symbol `rename`) und „Assets“ (Symbol `files`, mit Zähler); der aktive Reiter trägt den roten Balken der Reiter. Ohne Stufe `edit` fehlt „Bearbeiten“. Der frühere Umschalter „Überwachen“/„Bearbeiten“ entfällt.
- **Aktionen**, rechts in dieser Reihenfolge: „{n} Module · {m} Verbindungen“ und die Hinweise „ungespeichert“ und „Einstellungen prüfen: {Namen}“ (nur in „Überwachen“ und „Bearbeiten“; „Einstellungen prüfen“ nur in „Bearbeiten“), dann „Verwerfen“ und „Speichern“ (nur in „Bearbeiten“ mit gehaltener Bearbeitungssperre), ganz rechts durch einen senkrechten Trennstrich abgesetzt „Pause“ bzw. „Starten“ und „Abbrechen“ (Symbol `jobs-cancel-red`, rot) für den ganzen Workflow (ab Stufe `use`, in allen Reitern).

Adressen: „Überwachen“ und „Bearbeiten“ zeigen den Editor unter `/workflows/{id}/modules`, „Assets“ die Asset-Liste unter `/workflows/{id}/assets`. Der Modus ist Zustand der Workflow-Ansicht (Start wie bisher über `location.state.mode`, ohne Stufe `edit` immer „Überwachen“); der Editor erhält ihn von dort. Ein Doppelklick auf ein Modul in „Überwachen“ wechselt wie bisher nach „Bearbeiten“. Der Wechsel zwischen den Reitern verhält sich bei ungespeicherten Änderungen wie bisher der Moduswechsel bzw. der Reiterwechsel nach „Assets“. Der Hinweis zum lokalen Rechner und „Wird gerade bearbeitet von {name}“ bleiben Hinweiszeilen unter der Leiste. Ob ungespeicherte Änderungen vorliegen, meldet der Editor der Workflow-Ansicht direkt (`on_dirty_change`), nicht über die Anzeige. Bei einem Live-Ereignis `presets` lädt die Workflow-Ansicht den Graphen nach. Ohne ungespeicherte Änderungen ersetzt sie ihn; Auswahl und Inspektion bleiben für fortbestehende Module erhalten. Mit ungespeicherten Änderungen übernimmt sie nur die Preset-Angaben je Modul. Die Aktionsleiste zeigt in „Überwachen“ und „Bearbeiten“ „Preset geändert: {Modulnamen}“ für Module mit neuerem Preset-Stand.

### Bausteine einfügen, Linien und Zoom (Release UI-Überarbeitung 3)

- **Klick in der Palette:** Ein Klick auf einen Eintrag fügt den Baustein so ein, dass seine Mitte (Standardgröße 240 × 120) in der Mitte des sichtbaren Bereichs der Editorfläche liegt. Überdeckt er dort ein anderes Element der Fläche, rückt er um je 30 px nach rechts und unten, höchstens 20-mal; danach bleibt die letzte Lage. Ziehen und Ablegen bleibt. Der Hinweis unter der Palette lautet „Klick oder Ziehen = hinzufügen · Klick auf Modul = Einstellungen · Rahmen = auswählen · Entf = löschen“.
- **Bögen an Kreuzungen:** Kreuzt ein waagrechter gerader Abschnitt einer Verbindungslinie einen senkrechten geraden Abschnitt einer anderen, macht der waagrechte einen Bogen (Radius 6 px) nach oben über den senkrechten. Liegen Kreuzungen auf einem Abschnitt näher als 12 px beieinander, entsteht ein gemeinsamer Bogen. Kreuzungen näher als 11 px an einem Ende des waagrechten Abschnitts erhalten keinen Bogen. Die Bögen werden bei jeder Änderung der Linien neu berechnet, auch beim Ziehen. Die festen Linien zu Block „Original“ und Ausgangs-Knoten nehmen nicht teil.
- **Hinweis „React Flow“:** entfällt (`proOptions.hideAttribution`); der MIT-Lizenztext von `@xyflow/react` liegt der ausgelieferten Oberfläche unter `licenses/xyflow-react.txt` bei.
- **Zoom:** von `0.3 / 1.2 ** 2` (≈ 0,208, eine Stufe näher als bisher, Martin) bis `1.6 / 1.2 ** 3` (≈ 0,926). Dieselbe Grenze gilt für „Einpassen“.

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
- Moduldetails: Reiter „Jobs“, „Assets“ und „Worker“ zeigen zusätzlich die Spalte „Tempo“.

### Moduldetails: Breite und Zeitraum (Release UI-Überarbeitung 3)

- Das Seitenpanel der Moduldetails ist so breit, wie die Reiterzeile („Jobs“ … „Einstellungen“) samt Innenabstand es braucht, mindestens 320 px, und in allen Reitern gleich breit (Martin). Tabellen, Logs und Einstellungen verbreitern es nie, auch nicht bei langen Logzeilen oder breiten Feldern; Logzeilen brechen um, Tabellen scrollen bei Bedarf waagrecht. Ein langer Modulname im Titel wird mit „…“ gekürzt.
- In den Reitern „Jobs“, „Assets“, „Worker“ und „Logs“ steht über der Liste eine kompakte Filterleiste (`StatusTabs`, ohne Zähler) mit „Seit Start“, „Letzter Tag“, „Letzte Stunde“ und „Letzte Minute“; jeder Eintrag hat eine eigene Farbe aus `ui/src/theme/` in der Farbfolge der Filterleiste der Workflow-Liste (Martin). Die Wahl gilt je Reiter und für alle Module; sie steht in `localStorage` unter `marathon.module_activity.windows` als JSON `{"jobs", "assets", "workers", "logs"}` mit den Werten `start`, `day`, `hour`, `minute` (Standard und bei fehlenden oder ungültigen Werten `start`). Die Zähler an den Reitern zählen die gefilterten Listen. Die frühere Auswahl „Zeitraum“ im Reiter „Worker“ entfällt. Regeln des Zeitraums: [workflows.md](workflows.md).

## Freigaben und Sperren

Stufentexte: `view` „Ansicht“, `use` „Verwendung“, `edit` „Bearbeitung“, `owner` „Besitzer“. Die zentrale Prüfung `has_access(access, minimum)` dient der Freigabeprüfung.

Der Wechsel in „Bearbeiten“ erwirbt eine Bearbeitungssperre, sendet Lebenszeichen und gibt sie beim Verlassen frei. Bei `409` bleibt die Ansicht schreibgeschützt und zeigt „Wird gerade bearbeitet von {name}“. Admins erhalten die Aktion „Sperre aufheben“ mit der Rückfrage „Bearbeitungssperre von {name} aufheben? Nicht gespeicherte Änderungen gehen dort verloren.“ Wird die Sperre verloren oder schlägt ein Speichern mit diesem Konflikt fehl, wechselt die Ansicht in den schreibgeschützten Zustand und zeigt die Meldung an.

### Teilen-Dialog (Release UI-Überarbeitung 3)

Workflows (Workflow-Liste) sowie Presets und Profile (Seite „Module“, Symbol „Teilen“ in der Tabellenzeile) nutzen denselben Dialog `ShareDialog`: Seitenpanel „Teilen“ mit „Abbrechen“ und „Speichern“. Änderungen gelten erst mit „Speichern“ (`PUT …/shares`; nur bei Workflows für Admins vorher `PUT …/owner`, wenn der Besitzer geändert wurde). Ob geteilt ist, ergibt sich allein aus den Freigaben; einen Schalter „Teilen“ gibt es nicht. Der Dialog lädt keine Verlaufseinträge.

- **Stufen:** Workflow „Zur Ansicht“ (`view`, Icon `eye`), „Zur Verwendung“ (`use`, Icon `play`), „Zur Bearbeitung“ (`edit`, Icon `pencil`); Presets und Profile nur „Zur Verwendung“.
- **Besitzer:** nur bei Workflows und nur für Admins die Zeile „Besitzer“ über der Filterleiste mit „Admin“ und den Nutzern des Verzeichnisses.
- **Filterleiste** (`StatusTabs`, kompakt, mit Zählern): „Alle“ (Zahl der Nutzer in der Tabelle), dann je angebotener Stufe ihr Kurztext „Ansicht“, „Verwendung“, „Bearbeitung“ (Zahl der Nutzer mit dieser Stufe). Standard „Alle“. Einen Filter und Punkt „Verlauf“ gibt es nicht.
- **Tabelle:** fester erster Eintrag „Alle“ (unabhängig vom Filter), darunter die Nutzer mit Freigabe, gefiltert nach der gewählten Stufe; zuerst die geladenen in der Reihenfolge der API, neu hinzugefügte am Ende. Je Nutzer Anzeigename (Name, sonst E-Mail) und darunter die E-Mail. Der gewählte Besitzer erscheint nicht. Je Zeile die Icons der angebotenen Stufen (Tooltip und `aria-label` = Stufentext, gewählte Stufe hervorgehoben und `aria-pressed`) und „×“ (Icon `close`). Ein Klick auf ein Icon setzt diese Stufe. „×“ an einem Nutzer (Tooltip „Freigabe entfernen“) entfernt seine Freigabe und die Zeile. „×“ an „Alle“ (Tooltip „Alle Freigaben entfernen“, rot) entfernt die Freigabe für „Alle“ und die Freigaben aller Nutzer; die Zeile „Alle“ bleibt ohne gewählte Stufe.
- **Hinzufügen:** unter der Tabelle das Feld mit Platzhalter und `aria-label` „Name oder E-Mail hinzufügen“. Beim Tippen erscheinen bis zu 8 Vorschläge aus dem Nutzerverzeichnis, deren Anzeigename oder E-Mail den Text enthält (ohne Groß-/Kleinschreibung), ohne den Besitzer und ohne Nutzer der Tabelle; ohne Treffer „Keine Treffer“. Tab markiert den nächsten Vorschlag, Umschalt+Tab den vorigen, jeweils reihum; Enter fügt den markierten hinzu (ohne Markierung den ersten) und leert das Feld; Escape schließt nur die Vorschläge; ein Klick auf einen Vorschlag fügt ihn hinzu. Ein hinzugefügter Nutzer erhält die Stufe des gewählten Filters, bei „Alle“ die niedrigste angebotene Stufe.

## Verwaltung und Einstellungen

### Workflow- und Worker-Verwaltung

Für Worker stehen in Liste und Kopfleiste sowie auf der Seite „Worker-Einstellungen“ die Schaltflächen „Starten“ (Symbol `play`), „Keine neuen Jobs“ (Symbol `jobs-drain` = Stopp-Quadrat in Textfarbe; Martin; Aktion `stop-drain`) und „Jobs abbrechen“ (Symbol `jobs-cancel-red`, rot; Aktion `stop-now`) bereit. Bei laufenden Jobs fragt „Jobs abbrechen?“ mit „1 laufender Job wird sofort abgebrochen; das Asset kehrt zum letzten fertigen Ausgang zurück.“ bzw. „{n} laufende Jobs werden sofort abgebrochen; die Assets kehren zum letzten fertigen Ausgang zurück.“, den Schaltflächen „Zurück“ und „Jobs abbrechen“ (rot). Ohne laufende Jobs wird sofort abgebrochen; das Tray bleibt ohne Rückfrage (Martin). Statuslabels: `ready` „bereit“, `draining` „Keine neuen Jobs“, `stopping` „Wird gestoppt“, `stopped` „gestoppt“. Meldungen: „Worker gestartet“, „Worker nimmt keine neuen Jobs an“, „Jobs werden abgebrochen“; bei mehreren „{n} Worker gestartet“, „{n} Worker nehmen keine neuen Jobs an“, „Jobs werden abgebrochen“. Die Worker-Seite zeigt die Tabelle in der Reihenfolge Auswahl, Name, Status, Fähigkeiten, Jobs, Client-Version, Zuletzt gesehen. Die Status-Zelle zeigt das Abzeichen und mit 12 px Abstand die Steuerung für Admins. „Status“ ist genau ein Abzeichen, das erste zutreffende in dieser Rangfolge: „wartet auf Freigabe“ (nicht zugelassen), „Offline“ (nicht online oder keine Live-Verbindung), „gestoppt“, „Wird gestoppt“, „Keine neuen Jobs“, „nicht verfügbar“ (`ready`, aber nicht verfügbar; Tooltip `availability_reason`, sonst „nicht verfügbar“), „bereit“ (`ready` und verfügbar: Der Worker kann Jobs annehmen). Die Spalte sortiert nach dieser Rangfolge. Kacheln: „bereit“, „nicht verfügbar“, „Keine neuen Jobs“, „gestoppt“, „Offline“ und „wartet auf Freigabe“, gezählt nach dem angezeigten Status. Dieselbe Anzeige gilt auf der Seite Worker-Steuerung (`/worker-control`); dort entfällt die Zeile „Verfügbar“.

Admins bearbeiten den Worker-Namen und eine sortierbare Fähigkeitenliste mit dem Hilfetext „Weiter oben = höhere Priorität. Nicht in der Liste = übernimmt diesen Modultyp nicht.“ Die Schaltfläche „Version ausrollen“ bleibt „Noch nicht verfügbar“.

### Workflow-Liste

Die Filterleiste enthält „Alle“, „aktiv“ (aktiv oder „Wird pausiert“), „nicht aktiv“ (pausiert oder gestoppt), „geplant“ (mit Zeitplan), „mit Fehlern“ (mindestens ein fehlgeschlagenes Asset) und „geteilt“ (`shared`). Die Zähler zeigen die Treffer je Filter; ein Filterwechsel leert die Auswahl. Die Tabelle hat die Spalten in der Reihenfolge Auswahl, Name, Status, Zeitplan, Assets, Verteilung, Besitzer, Zugriff, Beschreibung. Die Status-Zelle zeigt das Abzeichen und mit 12 px Abstand die Steuerung.

### Papierkorb

Die Tabelle enthält „Name“, „Art“ („Workflow“, „Preset“, „Profil“), „Besitzer“, „Gelöscht am“, „Wird endgültig gelöscht in“ (Ablauf der Aufbewahrungsfrist; angezeigt als „heute“, „1 Tag“ oder „{n} Tagen“ nach Kalendertagen in lokaler Zeit; danach entfernt der Server den Eintrag selbst) und „Aktionen“; der Hinweis lautet „Gelöschte Einträge lassen sich 30 Tage lang wiederherstellen. Danach werden sie endgültig gelöscht.“ (Martin) Der Text des Panels „Endgültig löschen?“ nennt „mit allen Assets, Jobs und Logs“ nur bei Workflows.

Die Hauptmenüleiste enthält „Wiederherstellen“ und „Endgültig löschen“ (rot) für die Auswahl; je Eintrag stehen Symbol-Schaltflächen `restore` („Wiederherstellen“) und `delete-forever` (rot, „Endgültig löschen“) zur Verfügung. „Endgültig löschen“ öffnet das Panel „Endgültig löschen?“ mit „Abbrechen“ und „Endgültig löschen“ (rot). Bei einem Eintrag lautet der Text „„{name}“ wird endgültig gelöscht, mit allen Assets, Jobs und Logs. Das lässt sich nicht rückgängig machen.“; bei mehreren: „{n} Einträge werden endgültig gelöscht, mit allen Assets, Jobs und Logs. Das lässt sich nicht rückgängig machen.“ Erfolgsmeldungen: „„{name}“ endgültig gelöscht“ beziehungsweise „{n} Einträge endgültig gelöscht“.

### Nutzer

Die Tabelle enthält „E-Mail“, „Rolle“, „Letzte Anmeldung“, „Sitzungen“, „Status“ und „Aktionen“. Das geschützte Konto wird als „Server“ angezeigt. Die Spalte „Sitzungen“ zeigt die Anzahl und eine Schaltfläche „Details“ im Stil von „Alle abmelden“; sie klappt die Sitzungen direkt unter der Zeile des Nutzers auf und wieder zu (mehrere gleichzeitig möglich); das Panel „Sitzungen von {Name}“ entfällt (Martin). Die Hauptmenüleiste enthält „Alle abmelden“ und „Löschen“ für die Auswahl. „Löschen“ ist für das Konto „Server“ und das eigene Konto nicht verfügbar. Das Panel heißt je nach Auswahl „Konto löschen?“ oder „Konten löschen?“ und enthält „Konto {name} löschen? Workflows dieses Nutzers sind danach nur noch für Admins sichtbar.“ beziehungsweise „{n} Konten löschen? Workflows dieser Nutzer sind danach nur noch für Admins sichtbar.“, dazu „Abbrechen“ und „Löschen“ (rot). Erfolgsmeldungen: „Konto gelöscht“ beziehungsweise „{n} Konten gelöscht“.

### Einstellungen

Die Einstellungsseite zeigt nur Einstellungen. Die Hauptmenüleiste enthält „Jetzt sichern“, „Backup einspielen“, „Update einspielen“, „Server neu starten“ (wie die übrigen Schaltflächen, nicht rot; Martin) und „Speichern“; die Aktionen zum Einspielen von Backup und Update sind nur für Admins sichtbar. „Speichern“ speichert alle Abschnitte einschließlich Backup und zeigt genau eine Meldung „Gespeichert“. Dateiserver und Datei-Dialog sind in [file-dialog.md](file-dialog.md), Backup in [backup.md](backup.md) und Updates in [dev-prod.md](dev-prod.md) beschrieben.

„Server neu starten“ öffnet das Panel „Server neu starten?“ mit „Server jetzt neu starten? Laufende Jobs werden unterbrochen und neu verteilt.“, „Abbrechen“ und „Neu starten“ (rot). Während des Neustarts erscheint das Verbindungs-Overlay.

### Weitere Oberflächenregeln

**Keine Browsermeldungen (Martin):** `window.alert`, `window.confirm` und `window.prompt` werden nicht verwendet. Rückfragen und Hinweise erscheinen als Dialog der Oberfläche (gemeinsame Komponente `ConfirmDialog` auf Basis von `SlidePanel`: Titel, Text, „Abbrechen“ und Bestätigung, bei Löschen rot; Escape und „Abbrechen“ schließen). Eine neue Rückfrage beim Wechsel innerhalb der Oberfläche kommt nicht hinzu. Nur beim Schließen oder Neuladen des Browser-Tabs bleibt die Meldung des Browsers (`beforeunload`), weil sie sich technisch nicht ersetzen lässt.

In der Prioliste stehen „Bearbeiten“ und „Entfernen“ direkt in der Zeile. Auf der Worker-Seite sind Status- und Steueraktionen sowohl in Liste als auch Kopfleiste verfügbar. Freigegebene Workflows folgen denselben Ansichten und Bedienelementen wie eigene Workflows, beschränkt durch ihre Stufe.
