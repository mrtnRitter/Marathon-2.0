Geplant – Release „Server-Backup & Datei-/Ordner-Dialog“ in `docs/mission_log.md`

# Server-Backup

Fällt der Rechner von Marathon aus, wird ein neuer Rechner mit dem Installer eingerichtet (gleiche oder neuere Version), das letzte Backup eingespielt, und Marathon arbeitet mit allen Workflows, Zuständen, Assets, Einstellungen und Worker-Clients weiter. Voraussetzung ist ein fester Dienstname in `public_url` (z. B. `https://marathon.filma.de`), den die IT auf den neuen Rechner zeigen lässt. Mit dem Stammzertifikat und den Worker-Anmeldungen aus dem Backup verbinden sich die Clients ohne Neuinstallation wieder ([worker-client.md](worker-client.md)). Keine Migration.

## Inhalt

Eine Datei je Backup im Backup-Ordner: `marathon-backup-<rolle>-<YYYYMMDDTHHMMSSZ>-<auto|manual>.mbak` (Rolle `dev` oder `prod`, Zeit UTC). Entschlüsselt ist sie ein ZIP:

| Eintrag | Inhalt | Teil |
|---|---|---|
| `manifest.json` | `format = 1`, `kind = "marathon-backup"`, `version` (`app_version`), `schema` (Alembic-Revision der Datenbank), `role`, `created_at` (UTC, `YYYY-MM-DDTHH:MM:SSZ`), `trigger` (`auto` oder `manual`), `prod_root_ca` (relativer POSIX-Pfad der Datei hinter `files/prod-root.crt` im Projektordner oder `null`), `files` (nach `path` sortiert: `path`, `size`, `sha256` aller übrigen Einträge) | – |
| `db.dump` | `pg_dump -Fc` der ganzen Datenbank | Daten |
| `settings.json` | alle Zeilen der Tabelle `settings` als Objekt `{key: value}` | Einstellungen |
| `files/local.toml` | `config/marathon.local.toml` | Einstellungen |
| `files/smtp.pass` | `.data/smtp.pass` | Einstellungen |
| `files/cert/caddy/…` | `.cert/caddy/` (Stammzertifikat, Schlüssel, Zertifikate des mitgelieferten Proxys) | Einstellungen |
| `files/client/…` | `.data/client/` (`MarathonWorker.exe`, `client.json`) | Einstellungen |
| `files/signing/package_ed25519.pem` | nur Dev: `.data/signing/package_ed25519.pem` | Einstellungen |
| `files/prod-root.crt` | nur Dev: Datei aus `[prod_client] root_ca_file`, wenn gesetzt und innerhalb des Projektordners | Einstellungen |

Fehlende Quelldateien werden ausgelassen. Nicht im Backup: Programmstand (inkl. `config/marathon.toml`), `.venv`, `.tools`, das Backup-Passwort, Logdateien, `.data/update/`, Mediendateien auf den Freigaben. Nutzer, Sitzungen und Worker-Anmeldungen gehören zu den Daten, weil Besitz und Freigaben auf sie verweisen.

## Verschlüsselung

Die ganze Datei ist mit dem Backup-Passwort verschlüsselt (`marathon/backup_archive.py`, Paket `cryptography`):

- Zeile 1: `MARATHON-BACKUP 1\n`
- Zeile 2: Kopf als JSON in einer Zeile, `\n` am Ende: `format` (1), `version`, `role`, `created_at`, `trigger`, `kdf` (`{"name": "scrypt", "n": 32768, "r": 8, "p": 1, "salt": <Base64, 16 Byte>}`), `chunk_size` (1048576), `nonce_prefix` (Base64, 7 Byte). Der Kopf ist lesbar und enthält nichts Geheimes.
- Danach Blöcke: je 4 Byte Länge (Big Endian) und Geheimtext. AES-256-GCM, Schlüssel = scrypt(Passwort UTF-8, Salt, Länge 32). Nonce = `nonce_prefix` + Blocknummer (4 Byte, Big Endian, ab 0) + 1 Byte `1` beim letzten, sonst `0`. Zusatzdaten (AAD) = Bytes der Zeilen 1 und 2. Klartext je Block höchstens `chunk_size`; der letzte Block darf leer sein.
- Fehler: falsche erste Zeile oder ungültiger Kopf „Keine Marathon-Backup-Datei“; erster Block nicht entschlüsselbar „Passwort falsch oder Backup beschädigt“; späterer Block nicht entschlüsselbar oder Daten nach dem letzten Block „Backup ist beschädigt“; fehlender letzter Block „Backup ist unvollständig“.

## Einstellungen und Status

Einstellung `backup` in der Tabelle `settings`: `{"path": "", "every": null, "unit": null, "start": null, "keep": 14}`. Das Backup-Passwort liegt nur in `.data/backup.pass` (unter Linux `0600`), wie das SMTP-Passwort.

- `path`: leer oder ein absoluter Pfad, getrimmt. Beim Speichern legt der Server dort eine Testdatei `.marathon-write-test-<zufall>` an und löscht sie wieder (Zeitlimit 10 s). Fehler: „Backup-Ordner: nur absoluter Pfad, z. B. \\server\backup\marathon“, „Backup-Ordner: kein Schreibzugriff auf {path}“, „Backup-Ordner antwortet nicht: {path}“.
- `every`, `unit`, `start`: alle gesetzt oder alle `null`; Prüfung und Normalisierung wie die Zeitsteuerung der Workflows (`marathon/server/schedule.py`, gleiche Fehlertexte); `start` mit Zeitzone. Berechnung der Termine mit `next_occurrence` und der lokalen Zeitzone des Servers.
- `keep`: Ganzzahl 1–365, sonst „Aufbewahren: 1 bis 365 Backups“.
- Passwort: 12–1024 Zeichen, ohne Zeilenumbruch. Fehler: „Backup-Passwort: mindestens 12 Zeichen“, „Backup-Passwort ist zu lang (max. 1024 Zeichen)“, „Backup-Passwort darf keinen Zeilenumbruch enthalten“. Ein neues Passwort gilt für alle künftigen Backups; ältere Backups behalten ihr Passwort.

Auto-Backup ist aktiv, wenn Ordner, Passwort und Zeitplan gesetzt sind. Sonst gilt der erste fehlende Grund: „kein Backup-Ordner eingetragen“, „kein Backup-Passwort gesetzt“, „kein Zeitplan eingetragen“.

Der Zustand der Läufe liegt in `.data/backup/state.json` (`last_result`), nicht in der Datenbank und nicht im Backup.

## Backup-Lauf

`BackupRunner` in `marathon/server/backup.py` läuft als Hintergrunddienst mit dem Server. Er berechnet `next_run_at` beim Start und nach jeder Änderung der Einstellungen neu (erster Termin nach jetzt; verpasste Termine werden nicht nachgeholt), wartet bis zum Termin, auf eine Änderung, „Jetzt sichern“ oder den Stopp, und berechnet nach einem Lauf den nächsten Termin nach dem Ende des Laufs. Es läuft immer höchstens ein Backup.

1. Eigene `.part`-Dateien der Rolle im Backup-Ordner entfernen.
2. `pg_dump -Fc` nach `.data/backup/work/db.dump` (Zeitlimit 1800 s; der Arbeitsordner wird vorher geleert, danach entfernt).
3. ZIP mit allen Einträgen schreiben und dabei verschlüsseln, direkt nach `<path>/<name>.mbak.part`; danach umbenennen in `<name>.mbak`.
4. Aufbewahren: automatische Backups der eigenen Rolle (`marathon-backup-<rolle>-*-auto.mbak`) nach Namen sortieren und alle bis auf die neuesten `keep` löschen. Manuelle Backups werden nie gelöscht.
5. Ergebnis speichern: Erfolg „Backup erstellt: {datei} ({größe})“; scheitert nur Schritt 4, zusätzlich „ – alte Backups nicht gelöscht: {fehler}“; sonst „Backup fehlgeschlagen: {fehler}“ und `.part` entfernen. `last_result`: `trigger`, `ok`, `message`, `file` (oder `null`), `size` (Byte oder `null`), `started_at`, `finished_at`.

Ein Stopp bricht `pg_dump` und das Schreiben zwischen zwei Blöcken ab, entfernt `.part` und den Arbeitsordner und speichert „Backup fehlgeschlagen: abgebrochen“. `stop()` wartet höchstens 5 s. Das Backup läuft im laufenden Betrieb; Jobs laufen weiter.

## API

Alle Endpunkte nur für Admins.

- `GET /api/v1/backup`: `{ "settings": {path, every, unit, start, keep}, "password_set": bool, "auto": {"active": bool, "reason": str | null}, "next_run_at": str | null, "running": null | {"trigger", "started_at"}, "last_result": null | {…}, "restore": null | {"state": "preparing" | "restarting", "requested_at"}, "last_restore": null | {"ok", "message", "finished_at"} }`
- `PUT /api/v1/backup/settings` mit `{path, every, unit, start, keep}`: prüft alle Werte vor dem Speichern, Fehler `422` ohne Änderung; Antwort wie `GET`.
- `PUT /api/v1/backup/password` mit `{password}`: Fehler `422`; Antwort wie `GET`.
- `POST /api/v1/backup/run`: startet ein manuelles Backup; `409` „Kein Backup-Ordner eingetragen“, „Kein Backup-Passwort gesetzt“, „Ein Backup läuft bereits“, „Ein Backup wird gerade eingespielt“; sonst `202` wie `GET`.
- `POST /api/v1/backup/restore` mit `{path, password, restore_settings, restore_data, use_password}` (siehe „Einspielen“).

## Einspielen

Prüfungen von `POST /api/v1/backup/restore` in dieser Reihenfolge, ohne Änderung bei Fehlern:

1. `409` „Ein Backup wird gerade eingespielt“, „Ein Backup läuft gerade – bitte warten“, „Ein Update läuft gerade“.
2. `422` „Bitte „Einstellungen“ oder „Daten“ wählen“, wenn beide `false` sind.
3. Datei: `422` „Backup-Datei nicht lesbar: {path}“ (Zeitlimit 10 s) oder Fehler des Kopfes.
4. Rolle: `422` „Backup stammt von einem {Rolle}-Server, dieser Server ist {Rolle}“ (`Dev`, `Prod`).
5. Version: neuer als die installierte `app_version` → `422` „Backup stammt aus Version {version} – zuerst ein Update auf {version} oder neuer einspielen“.
6. Passwort über den ersten Block: `422` „Passwort falsch oder Backup beschädigt“.

Danach Antwort `202` wie `GET` mit `restore.state = "preparing"`. Im Hintergrund entschlüsselt der Server die ganze Datei nach `.data/restore/staged.part/` (ZIP-Inhalt entpackt), prüft `manifest.json` (Rolle, Version, Größen und SHA-256 aller Einträge) und benennt den Ordner in `staged/` um. Er legt dort ab:

- `apply_settings.json`: bei nur „Daten“ die aktuellen Zeilen der Tabelle `settings`; bei nur „Einstellungen“ `settings.json` aus dem Backup; bei beiden nichts (der Export enthält sie).
- `backup.pass` mit dem eingegebenen Passwort, wenn `use_password`.

Dann schreibt er `.data/restore/state.json` (`state = "restarting"`, `restore_settings`, `restore_data`, `backup_file`, `backup_version`, `backup_created_at`, `requested_by`, `requested_at`) und endet mit Exit-Code `77`. Scheitert die Vorbereitung, wird `staged.part/` entfernt und `last_restore` lautet „Einspielen fehlgeschlagen: {fehler}“. Ein Stopp bricht die Vorbereitung ab. Laufende Jobs des Server-Workers werden durch das Ende des Servers abgebrochen.

### Ausführen `python -m marathon.restore`

`run.py` startet nach Exit-Code `77` mit seinem eigenen Python `python -m marathon.restore` (nur Standardbibliothek, Zeitlimit 3600 s, Ausgabe auf der Konsole und in `.data/restore/restore.log`) und danach den Server wie bei `restart`; die Datenbank läuft weiter. Das gilt auch für `python run.py --dev`.

1. `state.json` und `staged/manifest.json` lesen, SHA-256 aller Einträge erneut prüfen.
2. Sicherung nach `.data/restore/before/` (ersetzt die vorige): Datenbank per `pg_dump -Fc` nach `db.dump`; bei „Einstellungen“ die betroffenen Dateien nach `files/` in derselben Struktur wie im Backup.
3. „Daten“: Schema `public` leeren (`psql -v ON_ERROR_STOP=1 -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"`), damit Tabellen einer neueren Version nicht stehen bleiben; dann `pg_restore --clean --if-exists` aus `staged/db.dump`. Verbindung, Passwort und Programme aus `.tools/postgres/bin` wie im Updater. Danach führt `run.py` die Migrationen aus (`marathon.server.db upgrade`) und startet den Server.
4. „Einstellungen“: Dateien aus `staged/files/` an ihre Orte; Ordner (`.cert/caddy`, `.data/client`) werden ganz ersetzt. Fehlt eine Datei im Backup, bleibt die vorhandene.
5. `staged/apply_settings.json` nach `.data/restore/apply_settings.json` und `staged/backup.pass` nach `.data/backup.pass` verschieben, falls vorhanden.
6. Erfolg: `.data/restore/result.json` mit `ok = true`, `message` „Backup vom {backup_created_at} eingespielt: {teile}“ (`Einstellungen und Daten`, `Einstellungen`, `Daten`), `finished_at`; `staged/` und `state.json` entfernen.
7. Fehler: Hat Schritt 3 begonnen, Datenbank aus `before/db.dump` wie in Schritt 3 zurückholen; hat Schritt 4 begonnen, zusätzlich die Dateien; `.data/restore/apply_settings.json` entfernen. Meldung „Einspielen fehlgeschlagen, vorheriger Stand wiederhergestellt: {fehler}“, vor Schritt 3 „Einspielen fehlgeschlagen: {fehler}“, scheitert die Wiederherstellung „Einspielen fehlgeschlagen, Wiederherstellung fehlgeschlagen: {fehler} – Sicherung unter .data/restore/before“. `staged/` und `state.json` entfernen.

### Start nach dem Einspielen

Als Erstes im Start des Servers, vor Startwerten und Proxy:

- `.data/restore/state.json` ohne neueres `result.json`: „Einspielen wurde nicht ausgeführt“ als Ergebnis, `staged/` und `state.json` entfernen.
- `.data/restore/apply_settings.json`: Inhalt der Tabelle `settings` in einer Transaktion vollständig ersetzen, dann die Datei löschen.

Nach dem Einspielen von „Daten“ gelten die Sitzungen aus dem Backup; Admins melden sich bei Bedarf mit dem Admin-Code neu an.

## Oberfläche

Einstellungen → Abschnitt „Backup“ (nur Admins, nach „Update“). Die Seite fragt den Stand alle 2 Sekunden ab, solange ein Backup oder Einspielen läuft, sonst alle 30 Sekunden.

- Status oben, immer sichtbar: „Auto-Backup aktiv“ oder „Auto-Backup aus – {Grund}“; „Letztes Backup: {zeit} – {message}“ oder „Letztes Backup: noch keins“; „Nächstes Backup: {zeit}“ oder „Nächstes Backup: –“; während eines Laufs „Backup läuft seit {zeit}“.
- „Backup-Ordner“: Textfeld und „Durchsuchen …“ (Datei-Dialog, Ordner-Modus).
- Zeitplan wie bei den Workflows (`ScheduleFields`), Schalter „Automatisch sichern“.
- „Aufbewahren“: Zahl, Hilfe „Automatische Backups; ältere werden gelöscht, manuelle bleiben“.
- Schaltfläche „Backup-Einstellungen speichern“, danach „Gespeichert“.
- „Backup-Passwort“: „gesetzt“ oder „nicht gesetzt“, „Passwort ändern“ mit „Neues Passwort“ und „Passwort wiederholen“ („Passwörter stimmen nicht überein“). Hinweis: „Bewahre das Passwort außerhalb von Marathon auf, z. B. in einem Tresor. Ohne Passwort lässt sich kein Backup einspielen. Ein neues Passwort gilt für künftige Backups; ältere behalten ihr Passwort.“
- „Jetzt sichern“: ohne Ordner oder Passwort gesperrt, Tooltip mit dem Grund.
- „Backup einspielen“: „Backup-Datei“ (Textfeld und „Durchsuchen …“, Datei-Modus, `.mbak`, Start im Backup-Ordner), Schalter „Einstellungen“ und „Daten“ (beide an), „Backup-Passwort“, Schalter „Dieses Passwort für künftige Backups verwenden“ (an, wenn noch kein Passwort gesetzt ist, sonst aus), Schaltfläche „Einspielen“. Vorher fragt der Browser: „Backup einspielen? Die gewählten Teile werden ersetzt, Marathon startet danach neu. Laufende Jobs des Server-Workers werden abgebrochen.“ Danach „Backup wird vorbereitet …“ bzw. „Backup wird eingespielt – Marathon startet neu“ und darunter „Letztes Einspielen: {message} ({zeit})“.

## Grenzen

- Nur Backups derselben Rolle; nur in dieselbe oder eine neuere Version.
- Was nach dem letzten Backup geschah, fehlt. Unterbrochene Jobs laufen nach der Versuchsregel wieder an; Dateien, die seitdem im Watchfolder angekommen sind, werden erneut erkannt.
- Kein Backup der Mediendateien, keine Benachrichtigung bei fehlgeschlagenem Backup.

## Abnahme

Prod mit festem Dienstnamen und mindestens einem Worker-Client. Backup anlegen, Prod-Rechner abschalten, neuen Rechner mit dem Installer einrichten, den Namen umstellen, Backup einspielen: Workflows, Assets, Zustände, Nutzer und Einstellungen sind da, Mailversand funktioniert, der Worker-Client arbeitet ohne Neuinstallation weiter.
