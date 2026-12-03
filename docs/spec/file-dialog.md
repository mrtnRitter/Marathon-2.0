Geplant – offene Punkte in `docs/mission_log.md`

# Datei- und Ordner-Dialog

Der Dialog arbeitet mit dem lokalen Rechnervertrag aus [local-watchfolder.md](local-watchfolder.md). Das Datenbankschema ist in [database.md](database.md) verlinkt.

## Bedienung

Der vorhandene `ui/src/components/FolderDialog.tsx` wird zu einer wiederverwendbaren `FileBrowserDialog` ausgebaut. Es gibt keine externe File-Manager-Bibliothek und keine Favoritenspalte links.

Props: `mode: "folder" | "file"`, `accept_extensions?: string[]` und `allow_local_worker?: boolean` (Standard `true`). Die Rückgabe ist `{ scope: "network" | "local", worker_id: string | null, path: string }`.

Die Quellenleiste steht oben. „Server“ zeigt Freigaben von `\\<server_address>` beziehungsweise Serverpfade. „Dieser Rechner“ zeigt den lokal erkannten Worker; ohne Client erscheinen eine klare Meldung und ein Download-Link. Admins können optional ein Dropdown für beliebige Online-Worker erhalten.

Die Navigation bietet „Zurück“ (`←`), „Vor“ (`→`) mit clientseitigem Verlauf, „Nach oben“ (`↑`) und „Aktualisieren“ (`↻`). Die Pfadleiste zeigt standardmäßig klickbare Breadcrumbs. Ein Klick auf freien Raum oder `Strg+L` beziehungsweise `Alt+D` wechselt in den Editiermodus. Vorschläge erscheinen nach 150 ms Debounce aus dem clientseitigen Cache des jeweiligen Elternpfads: `↓` und `↑` markieren, `Tab` übernimmt zum Weitertippen, `Enter` öffnet und `Esc` schließt.

Das Filterfeld rechts filtert clientseitig ohne Verzögerung nach case-insensitivem Teilstring, Endung wie `.mp4` oder den Wildcards `*` und `?`.

Ansichten werden in `localStorage` ausgewählt:

- **Liste:** mehrspaltig vertikal fließend wie die Windows-Ansicht „Liste“, mit Icon und Name sowie horizontalem Scrollen.
- **Details:** sortierbare Tabelle mit „Name“, „Änderungsdatum“, „Typ“ und „Größe“; Ordner stehen vor Dateien.
- **Icons:** `lucide-react`-Icons nach Ordner, Video, Audio, Bild, Dokument/Text/CSV/JSON, Archiv und allgemeiner Datei.

Im Ordner-Modus sind Dateien sichtbar, aber gedimmt und nicht wählbar; die Aktion heißt „Diesen Ordner wählen“. Im Datei-Modus wählt Doppelklick oder „Öffnen“ die Datei aus. Bei mindestens 5.000 Einträgen werden „Details“ und „Liste“ virtualisiert. Eine Statuszeile zeigt die Gesamt- und gefilterte Anzahl sowie gegebenenfalls einen Kappungshinweis.

## API und Remote-Auflistung

`GET /api/v1/fs/entries` erweitert oder ersetzt `GET /api/v1/fs/dirs`; der alte Pfad kann als kompatibler Alias bleiben. Query-Parameter sind `source=server|worker`, `worker_id` (Pflicht bei `source=worker`), `path` (optional; leer bedeutet Laufwerke/Wurzeln beziehungsweise `\\<server_address>`) und `include_files=true|false` (Standard `true`). Die Antwort enthält `source`, `worker_id`, `path`, `parent`, `breadcrumbs`, `entries` (`name`, `path`, `is_dir`, `size`, `modified_at`, `ext`), `total_count` und `truncated`.

Es werden höchstens 10.000 Einträge aufgelistet; Metadaten stammen aus `os.scandir` und `entry.stat(follow_symlinks=False)`. `source=worker` ist nur mit gültigem `X-Marathon-Worker-Presence`-Ticket oder `marathon_local_worker`-Cookie für genau diese `worker_id` oder für einen Admin erlaubt.

Bei `source=worker` prüft der Server Berechtigung und Online-Status; andernfalls antwortet er mit `503`. Er legt eine kurzlebige Anfrage `{request_id, path, include_files}` mit zehn Sekunden Zeitlimit an, weckt den offenen Long-Poll des Workers, erhält das `scandir`-Ergebnis über `POST /api/v1/worker/fs-result` und liefert es an den Browser zurück. Der Worker baut dafür ausschließlich ausgehende Verbindungen zum Server auf.

## Abnahmekriterium

Der Dialog unterstützt „Server“ und „Dieser Rechner“, „Liste“ und „Details“, Breadcrumbs mit Autocomplete, Verlauf über `←`, `→`, `↑` und `↻`, ein Filterfeld und flüssiges Scrollen bei mehr als 5.000 Einträgen.
