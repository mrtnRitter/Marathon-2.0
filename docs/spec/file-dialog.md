Umgesetzt – Release „Server-Backup & Datei-/Ordner-Dialog“, 06.12.2026; Quelle „Dieser Rechner“ umgesetzt am 07.12.2026

# Datei- und Ordner-Dialog

Ein einheitlicher Dialog `ui/src/components/FileBrowserDialog.tsx` ersetzt `FolderDialog.tsx` und dient dem Backup und allen Feldern mit Datei- oder Ordnerauswahl (Einstellungstyp `path` in `FormField`). Keine externe File-Manager-Bibliothek, keine Favoritenspalte.

## Schnittstelle

Props: `open`, `mode: "folder" | "file"`, `initial_path?: string`, `accept_extensions?: string[]` (z. B. `[".mbak"]`, ohne Groß-/Kleinschreibung), `title?: string`, `on_select`, `on_close()`. `on_select(path: string, worker?: {worker_id: string, worker_name: string})`: `worker` nur bei Auswahl aus einer lokalen Quelle, sonst fehlt es.

## Dateiserver

Die Seitenleiste links zeigt unter der Überschrift „Server“ die eingetragenen Dateiserver mit ihrem Namen; ein Klick öffnet `\\<adresse>` mit den Freigaben. Laufwerke des Marathon-Servers erscheinen nie, auch nicht für Admins. Tooltips zeigen nur den Namen. Ohne Eintrag steht dort „Kein Dateiserver eingetragen“, für Admins mit Link zu Einstellungen → „Dateiserver“.

Einstellung `folder_dialog.servers` in der Tabelle `settings`: Liste von `{name, address}`, höchstens 20 Einträge, Reihenfolge wie eingegeben. `name` getrimmt, 1–64 Zeichen, eindeutig ohne Groß-/Kleinschreibung; `address` getrimmt, Rechnername oder IP-Adresse wie bisher (`^[A-Za-z0-9._-]{1,253}$`). Fehler: „Dateiserver: Name fehlt“, „Dateiserver: Name zu lang (max. 64 Zeichen)“, „Dateiserver: Name doppelt: {name}“, „Dateiserver {name}: nur Rechnername oder IP-Adresse, z. B. 10.0.77.11“, „Dateiserver: höchstens 20 Einträge“.

- Startwert in `config/marathon.toml`: `[folder_dialog] servers = []` mit Einträgen `{ name = "…", address = "…" }`; gleiche Prüfung, Fehler mit Datei wie bei den übrigen Werten. Ist `servers` leer und das bisherige `server_address` gesetzt, gilt `[{name = address, address}]`.
- `seed_defaults()` legt `folder_dialog.servers` an, falls es fehlt: aus der bisherigen Datenbank-Einstellung `folder_dialog.server_address`, wenn diese nicht leer ist (`[{name: address, address}]`), sonst aus der TOML. `folder_dialog.server_address` wird danach nicht mehr verwendet.
- `GET` und `PUT /api/v1/settings` enthalten `folder_dialog: {servers: [...]}` statt `server_address`.
- Einstellungen: Abschnitt „Dateiserver“ statt „Ordner-Dialog“ mit je einer Zeile „Name“ und „Adresse“, „Entfernen“ und „Dateiserver hinzufügen“. Hilfe: „Server, deren Freigaben der Datei-Dialog zeigt. Im Dialog erscheint nur der Name.“

## API

`GET /api/v1/fs/entries?path=<pfad>&include_files=true|false` (alle angemeldeten Nutzer, Standard `include_files=true`) ersetzt `GET /api/v1/fs/dirs`; der alte Pfad entfällt.

- `path` ist `\\<adresse>` (Freigaben) oder ein Pfad darunter. `<adresse>` muss ohne Groß-/Kleinschreibung einem eingetragenen Dateiserver entsprechen, sonst `422` „Nur Freigaben der eingetragenen Dateiserver“. Unter Linux listet der Server Freigaben mit `list_shares` und Ordner über den Einhängepunkt (`server_share_path`, [share-credentials.md](share-credentials.md)); ohne Zugangsdaten für den Dateiserver `403` „Kein Zugriff auf {path}“, fehlt `cifs-utils` oder `smbclient` bzw. ist das Einhängen nicht eingerichtet `502` „Freigaben nicht lesbar: {path}“ bzw. „Ordner nicht lesbar: {path}“. Auf anderen Systemen: `422` „Freigaben lassen sich nur auf einem Windows- oder Linux-Server anzeigen“. Die Pfade der Antwort bleiben UNC.
- Antwort: `path`, `parent` (`\\<adresse>` für eine Freigabe, `null` für `\\<adresse>`), `entries` (`name`, `path`, `is_dir`, `size` (Byte oder `null`), `modified_at` (UTC ISO oder `null`), `ext` (kleingeschrieben mit Punkt oder `""`)), `total_count`, `truncated`. Freigaben sind Ordner ohne Größe und Datum.
- Ordner vor Dateien, sonst nach Namen ohne Groß-/Kleinschreibung; höchstens 10.000 Einträge, `total_count` zählt alle. Metadaten aus `os.scandir` und `entry.stat(follow_symlinks=False)`; nicht lesbare Einträge werden übersprungen.
- Zeitlimit 10 s und Fehler wie bisher: `504` „Ordner antwortet nicht: {path}“ bzw. „Rechner antwortet nicht: {path}“, `404` „Ordner nicht gefunden: {path}“ bzw. „Rechner nicht gefunden: {path}“, `403` „Kein Zugriff auf {path}“, `502` „Ordner nicht lesbar: {path}“ bzw. „Freigaben nicht lesbar: {path}“.

## Bedienung

- Kopfzeile: „Zurück“ (`←`), „Vor“ (`→`) mit Verlauf im Dialog, „Nach oben“ (`↑`), „Aktualisieren“ (`↻`).
- Pfadleiste: klickbare Abschnitte; der erste zeigt den Namen des Dateiservers statt `\\<adresse>`. Ein Klick auf freien Raum, `Strg+L` oder `Alt+D` wechselt in den Editiermodus mit dem echten Pfad. Vorschläge nach 150 ms aus dem zwischengespeicherten Inhalt des Elternordners: `↓`/`↑` markieren, `Tab` übernimmt, `Enter` öffnet, `Esc` beendet den Editiermodus.
- Filterfeld rechts, ohne Verzögerung und ohne Groß-/Kleinschreibung: Teilstring, Endung wie `.mp4` oder Muster mit `*` und `?`.
- Ansichten, gespeichert in `localStorage` (`marathon.file_dialog.view`): „Liste“ (mehrspaltig, senkrecht fließend, waagrecht scrollend, Icon und Name) und „Details“ (sortierbar: „Name“, „Änderungsdatum“, „Typ“, „Größe“; Ordner zuerst).
- Icons aus `lucide-react` nach Gruppe: Ordner, Video, Audio, Bild, Dokument (Text, CSV, JSON, PDF, Office), Archiv, sonstige Datei.
- Beide Ansichten sind mit `@tanstack/react-virtual` virtualisiert.
- Ordner-Modus: Dateien sichtbar, aber gedimmt und nicht wählbar. „Diesen Ordner wählen“ übernimmt den markierten Unterordner, sonst den geöffneten Ordner; in `\\<adresse>` ohne Markierung gesperrt.
- Datei-Modus: Doppelklick oder „Öffnen“ übernimmt die Datei; Dateien außerhalb von `accept_extensions` sind ausgeblendet, Ordner bleiben sichtbar; Zähler zählen nur sichtbare Einträge.
- Statuszeile: „{n} Einträge“ bzw. „{m} von {n} Einträgen“; bei Kappung zusätzlich „Nur die ersten 10.000 Einträge angezeigt“. Fehler der API erscheinen in der Liste.
- Der Dialog öffnet `initial_path`, wenn er unter einem eingetragenen Dateiserver liegt, sonst ohne geöffneten Ordner.

## Quelle „Dieser Rechner“

Erkennung, Meldungen und API: [local-watchfolder.md](local-watchfolder.md) („Rechner im Browser erkennen“, „Ordner auf Workern auflisten“).

- Seitenleiste: über „Server“ die Überschrift „Dieser Rechner“ mit einem Eintrag; vor der Erkennung heißt er „Dieser Rechner“, danach trägt er den Worker-Namen. Ein Klick erkennt den Rechner, falls nötig, und öffnet dessen Laufwerke. Ist die Erlaubnis bereits erteilt oder ein Tray-Cookie gesetzt, ist der Rechner beim Öffnen des Dialogs schon erkannt.
- Admins sehen zusätzlich die Überschrift „Worker“ mit allen Workern, die `online` und zugelassen sind, ohne `server-worker` und ohne den erkannten Rechner, nach Namen ohne Groß-/Kleinschreibung (`GET /api/v1/workers`). Die Überschrift erscheint nur, wenn mindestens ein Worker gelistet ist. Ein Klick öffnet deren Laufwerke.
- Meldungen (kein Client, Erlaubnis verweigert, keine Antwort, API-Fehler) erscheinen in der Liste, mit den dort genannten Schaltflächen; „Erneut versuchen“ wiederholt Erkennung bzw. Auflistung.
- Pfadleiste: erster Abschnitt ist der Worker-Name (Laufwerksübersicht), danach `C:` und die Ordner. Der Editiermodus zeigt den echten Pfad; ein eingegebener `X:\…`-Pfad bleibt in dieser Quelle, ein `\\…`-Pfad wechselt zum Dateiserver. Vorschläge wie bei den Dateiservern.
- Ordner-Modus: in der Laufwerksübersicht ohne Markierung gesperrt. Verlauf, `↑` und `↻` wie bei den Dateiservern; während der Auflistung zeigt die Liste einen Ladezustand.
- `on_select` erhält bei lokaler Quelle zusätzlich `{worker_id, worker_name}`.
- Laufwerke des Marathon-Servers (`server-worker`) erscheinen weiterhin nie.

## Abnahme

Der Dialog zeigt die eingetragenen Dateiserver mit Namen, „Liste“ und „Details“, Pfadleiste mit Vorschlägen, Verlauf über `←`, `→`, `↑` und `↻` und ein Filterfeld, und er scrollt bei mehr als 5.000 Einträgen flüssig. Laufwerke des Marathon-Servers sind nicht zu sehen.

Quelle „Dieser Rechner“: Ein Nutzer mit laufendem Client sieht nach einem Klick auf „Dieser Rechner“ die Laufwerke seines Rechners und wählt dort Ordner und Dateien; ohne Client erscheint die Meldung mit „Client herunterladen“. Fremde Rechner sind nur für Admins sichtbar.
