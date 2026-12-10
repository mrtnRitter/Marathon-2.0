# Konfiguration

Der Server lädt `config/marathon.toml` über `load_server_config()` in `marathon/server/config.py`. Der Server-Host und -Port haben die Startwerte `127.0.0.1` und `8080`. Die Datenbank-Startwerte sind `host = "127.0.0.1"`, `port = 5433`, `name = "marathon"` und `user = "marathon"`.

```toml
host = "127.0.0.1"
port = 8080

[database]
host = "127.0.0.1"
port = 5433
name = "marathon"
user = "marathon"

[engine]
tick_interval_s = 0.5
poll_timeout_s = 25
worker_timeout_s = 30
pickup_timeout_s = 10
max_attempts = 3
scan_page_files = 5000
scan_heartbeat_timeout_s = 60

[server_worker]
enabled = true

[folder_dialog]
servers = []

[worker_client]
require_admin_approval = true
control_session_hours = 12

[client_build]
sign_command = []

[proxy]
public_url = "https://localhost"
builtin = true
trusted_proxies = []

[edit_lock]
ttl_s = 120

[instance]
role = "dev"

[packages]
trusted_keys = []

[prod_client]
public_url = ""
root_ca_file = ""
```

## Dev und Prod

Die optionale `config/marathon.local.toml` liegt neben `config/marathon.toml` und überlagert deren Werte. `[instance].role` ist standardmäßig `dev`; `[packages].trusted_keys` ist standardmäßig eine leere Liste öffentlicher Ed25519-Schlüssel. Prod-spezifische Werte gehören ausschließlich in die lokale Datei, weil ein Update `config/marathon.toml` ersetzt. Details stehen in [dev-prod.md](dev-prod.md).

`[prod_client]` gilt nur in Dev und steht in dessen `config/marathon.local.toml`: Adresse und Stammzertifikat von Prod für den Worker-Client im Update-Paket ([dev-prod.md](dev-prod.md), „Worker-Client für Prod“). `public_url` ist leer (Standard, kein Client im Paket) oder eine Adresse wie `[proxy] public_url` (gleiche Prüfung und Normalisierung, Leerraum außen wird entfernt); Fehler „[prod_client] public_url in {datei}: {fehler}“ mit dem Prüftext von `[proxy] public_url`. `root_ca_file` ist ein Text, Standard leer, getrimmt übernommen; sonst „[prod_client] root_ca_file in {datei} muss ein Text sein“. Existenz und Inhalt der Datei prüft erst `build.py --update-package`. `ServerConfig` erhält als letztes Feld `prod_client: ProdClientConfig` (`public_url: str = ""`, `root_ca_file: str = ""`).

## Engine und Server-Worker

`tick_interval_s` ist die Engine-Taktzeit in Sekunden (0,05–10); `poll_timeout_s` hält eine Worker-Anfrage höchstens 1–60 Sekunden offen; `worker_timeout_s` bestimmt nach 10–600 Sekunden ohne Meldung den Ausfall; `pickup_timeout_s` ist die Abholfrist für zugeteilte Jobs (1–600); `max_attempts` ist die Höchstzahl unterbrochener Versuche je Asset und Modul (Ganzzahl 1–10).

Der Server-Worker startet standardmäßig mit dem Server. `[server_worker] skills` entfällt ab Release B (ein vorhandener Eintrag wird ignoriert); die Fähigkeiten pflegt die Worker-Seite. Bausteine, die der Server-Worker ausführen kann (`execution = "worker"` sowie `watchfolder`), die `sync_module_types()` neu in `module_types` einträgt, hängt dieselbe Transaktion hinten an seine Skills an (letzte Wahl), sofern sie fehlen; vom Admin entfernte bleiben entfernt. `config/marathon.toml` enthält nur Werte, die vor der Datenbank gebraucht werden oder nicht über die Oberfläche änderbar sein sollen; Startwerte für Oberflächeneinstellungen gelten nur bis zum ersten Speichern. `folder_dialog.servers` ist eine Liste von Dateiservern `{ name = "…", address = "…" }`; Prüfung, Übernahme des bisherigen `server_address` und Einstellung in der Datenbank stehen in [file-dialog.md](file-dialog.md).

Zahlen akzeptieren `int` oder `float`, aber kein `bool`; `max_attempts` verlangt eine Ganzzahl. Ungültige Werte führen zu `ConfigError` mit Abschnitt und Schlüssel. Unbekannte Schlüssel werden ignoriert. `host` bleibt reine Serverkonfiguration und ist nicht über die Oberfläche änderbar.

## Worker-Client und Client-Bau

`worker_client.require_admin_approval` ist ein boolescher Datei-Wert und standardmäßig `true`. `worker_client.control_session_hours` ist eine Ganzzahl von 1 bis 168, Standard 12. Diese Werte stammen immer aus der Datei. `client_build.sign_command` ist standardmäßig leer; andernfalls ist es eine Liste nichtleerer Texte und mindestens ein Element muss `{file}` enthalten. Der Platzhalter wird beim Client-Bau durch den Pfad der ausführbaren Datei ersetzt.

## Proxy und HTTPS

Proxy-Einstellungen stehen in `[proxy]`: `public_url` muss eine HTTPS-Adresse ohne Pfad sein; standardmäßig `https://localhost`. Hostnamen werden kleingeschrieben, Port 443 wird weggelassen. `builtin` ist standardmäßig `true`. `trusted_proxies` ist eine Liste von IPv4- oder IPv6-Adressen; Leerraum und Duplikate werden entfernt, die Reihenfolge bleibt erhalten. Wenn `builtin = false`, muss die Liste mindestens eine Adresse enthalten. Die Einzelheiten zu Einstellungen und Weiterleitung stehen in [https.md](https.md).

Die Werte `proxy.public_url`, `proxy.builtin` und `proxy.trusted_proxies` werden als Startwerte in `settings` angelegt, falls sie fehlen. Danach gelten die Datenbankwerte. Der Server liest sie beim Start; Änderungen werden nach einem Neustart wirksam. `GET` und `PUT /api/v1/settings` lesen beziehungsweise speichern die normalisierten Werte. `PUT` prüft alle übermittelten Werte vor dem Speichern; Fehler ergeben `422`, ohne eine Änderung zu speichern. Das Objekt enthält `folder_dialog.servers` und `proxy.public_url`, `proxy.builtin` sowie `proxy.trusted_proxies`. Prüffehler lauten „Öffentliche Adresse: nur https://-Adresse ohne Pfad, z. B. https://laptop-martin-r“, „Proxy-Adressen: nur IP-Adressen, z. B. 10.0.77.20“ und bei deaktiviertem mitgeliefertem Proxy ohne Adresse „Proxy-Adressen: mindestens eine Adresse eintragen, wenn der mitgelieferte Proxy aus ist“.

Die Oberfläche zeigt den Abschnitt „Proxy & HTTPS“ nach „Dateiserver“: „Öffentliche Adresse“ mit Platzhalter `https://laptop-martin-r` und Hilfe „Adresse, unter der Marathon erreichbar ist (nur https://, ohne Pfad)“; den Schalter „Proxy verwenden“ (aus = mitgelieferter Proxy, an = externer Proxy); sowie „Proxy“ mit Platzhalter `0.0.0.0` für kommagetrennte IP-Adressen externer Proxys, bearbeitbar nur bei externem Proxy. Der Hinweis lautet „Änderungen in diesem Abschnitt gelten nach einem Neustart des Servers.“

## Anmeldung und Mail

`[auth]` und `[smtp]` sind keine TOML-Abschnitte; solche Einträge werden nicht zur Laufzeitkonfiguration geladen. Sitzungen sind auf 180 Tage, Einmalcodes auf 15 Minuten festgelegt. `auth.allowed_domains` und `smtp` werden in den Einstellungen verwaltet. Domains werden getrimmt, mit `casefold()` normalisiert, auf gültige Syntax geprüft und ohne Duplikate in Eingabereihenfolge übernommen; ein führendes `@` wird entfernt. Ungültige Einträge werden abgewiesen.

Der Standard für Mail ist leerer Host, Port 587, leerer Benutzername und Absender, `starttls` sowie Absendername `Marathon`. Der SMTP-Port muss 1–65535 sein; `encryption` ist `none`, `starttls` oder `tls`; eine Absenderadresse muss gültig sein und ist erforderlich, wenn ein Host gesetzt ist. Mailversand gilt als eingerichtet, wenn Host und Absenderadresse gesetzt sind. Das Passwort wird ausschließlich in `.data/smtp.pass` gespeichert (Dateirechte `0600` unter Linux). Zugangsdaten gehören nicht in `marathon.toml` oder den Code.

## Bearbeitungssperre

`edit_lock.ttl_s` ist eine Ganzzahl von 30 bis 3600 Sekunden, Standard 120. Das Lebenszeichenintervall beträgt `max(5, ttl_s // 4)` Sekunden. Die Sperren gelten für Workflows; Details stehen in [access.md](access.md).

## Watchfolder-Scan

`[engine] scan_page_files` (1–50.000, Standard 5.000) ist die Zahl der Dateien je Seite eines Watchfolder-Scans; `[engine] scan_heartbeat_timeout_s` (10–600, Standard 60) die längste Zeit ohne Seite oder Lebenszeichen, bevor der Server den Scan abbricht ([local-watchfolder.md](local-watchfolder.md), „Scan in Seiten“). Kommentare in `config/marathon.toml`: „Dateien je Seite eines Watchfolder-Scans (1–50000)“ und „Ohne Seite oder Lebenszeichen bricht ein Watchfolder-Scan danach ab (10–600)“. Fehler wie bei den übrigen `[engine]`-Werten.
