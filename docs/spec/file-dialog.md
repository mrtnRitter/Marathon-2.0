Geplant – Release „Server-Backup & Datei-/Ordner-Dialog“ in `docs/mission_log.md`; Quelle „Dieser Rechner“ folgt mit dem Release Lokale Watchfolder & Rechnerwechsel

# Datei- und Ordner-Dialog

Ein einheitlicher Dialog `ui/src/components/FileBrowserDialog.tsx` ersetzt `FolderDialog.tsx` und dient dem Backup und allen Feldern mit Datei- oder Ordnerauswahl (Einstellungstyp `path` in `FormField`). Keine externe File-Manager-Bibliothek, keine Favoritenspalte.

## Schnittstelle

Props: `open`, `mode: "folder" | "file"`, `initial_path?: string`, `accept_extensions?: string[]` (z. B. `[".mbak"]`, ohne Groß-/Kleinschreibung), `title?: string`, `on_select(path: string)`, `on_close()`. Die Rückgabe ist nur der Pfad. Kommen lokale Laufwerke dazu, erhält `on_select` ein zweites, optionales Argument für den Rechner.

## Dateiserver

Die Seitenleiste links zeigt unter der Überschrift „Server“ die eingetragenen Dateiserver mit ihrem Namen; ein Klick öffnet `\\<adresse>` mit den Freigaben. Laufwerke des Marathon-Servers erscheinen nie, auch nicht für Admins. Tooltips zeigen nur den Namen. Ohne Eintrag steht dort „Kein Dateiserver eingetragen“, für Admins mit Link zu Einstellungen → „Dateiserver“.

Einstellung `folder_dialog.servers` in der Tabelle `settings`: Liste von `{name, address}`, höchstens 20 Einträge, Reihenfolge wie eingegeben. `name` getrimmt, 1–64 Zeichen, eindeutig ohne Groß-/Kleinschreibung; `address` getrimmt, Rechnername oder IP-Adresse wie bisher (`^[A-Za-z0-9._-]{1,253}$`). Fehler: „Dateiserver: Name fehlt“, „Dateiserver: Name zu lang (max. 64 Zeichen)“, „Dateiserver: Name doppelt: {name}“, „Dateiserver {name}: nur Rechnername oder IP-Adresse, z. B. 10.0.77.11“, „Dateiserver: höchstens 20 Einträge“.

- Startwert in `config/marathon.toml`: `[folder_dialog] servers = []` mit Einträgen `{ name = "…", address = "…" }`; gleiche Prüfung, Fehler mit Datei wie bei den übrigen Werten. Ist `servers` leer und das bisherige `server_address` gesetzt, gilt `[{name = address, address}]`.
- `seed_defaults()` legt `folder_dialog.servers` an, falls es fehlt: aus der bisherigen Datenbank-Einstellung `folder_dialog.server_address`, wenn diese nicht leer ist (`[{name: address, address}]`), sonst aus der TOML. `folder_dialog.server_address` wird danach nicht mehr verwendet.
- `GET` und `PUT /api/v1/settings` enthalten `folder_dialog: {servers: [...]}` statt `server_address`.
- Einstellungen: Abschnitt „Dateiserver“ statt „Ordner-Dialog“ mit je einer Zeile „Name“ und „Adresse“, „Entfernen“ und „Dateiserver hinzufügen“. Hilfe: „Server, deren Freigaben der Datei-Dialog zeigt. Im Dialog erscheint nur der Name.“

## API

`GET /api/v1/fs/entries?path=<pfad>&include_files=true|false` (alle angemeldeten Nutzer, Standard `include_files=true`) ersetzt `GET /api/v1/fs/dirs`; der alte Pfad entfällt.

- `path` ist `\\<adresse>` (Freigaben) oder ein Pfad darunter. `<adresse>` muss ohne Groß-/Kleinschreibung einem eingetragenen Dateiserver entsprechen, sonst `422` „Nur Freigaben der eingetragenen Dateiserver“. Auf einem Server, der nicht unter Windows läuft: `422` „Freigaben lassen sich nur auf einem Windows-Server anzeigen“.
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
- Datei-Modus: Doppelklick oder „Öffnen“ übernimmt die Datei; Dateien außerhalb von `accept_extensions` sind gedimmt und nicht wählbar.
- Statuszeile: „{n} Einträge“ bzw. „{m} von {n} Einträgen“; bei Kappung zusätzlich „Nur die ersten 10.000 Einträge angezeigt“. Fehler der API erscheinen in der Liste.
- Der Dialog öffnet `initial_path`, wenn er unter einem eingetragenen Dateiserver liegt, sonst ohne geöffneten Ordner.

## Abnahme

Der Dialog zeigt die eingetragenen Dateiserver mit Namen, „Liste“ und „Details“, Pfadleiste mit Vorschlägen, Verlauf über `←`, `→`, `↑` und `↻` und ein Filterfeld, und er scrollt bei mehr als 5.000 Einträgen flüssig. Laufwerke des Marathon-Servers sind nicht zu sehen.
