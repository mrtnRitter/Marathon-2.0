Umgesetzt – Prüfung durch Martin: P4 in `docs/mission_log.md`

# Dev- und Prod-Umgebungen und Updates

Dev (Martins Rechner, `https://laptop-martin-r`) und Prod laufen parallel auf getrennten Rechnern. Dev arbeitet nur mit dem eingebauten Server-Worker. Jede Änderung kommt als signiertes Update-Paket aus Dev und wird in Prod bewusst eingespielt; Bausteine, Worker-Client und Kern teilen sich diesen einen Weg. Es gibt keine Datenbank-Migration für diesen Bereich.

## Konfiguration

Eine optionale `config/marathon.local.toml` neben `config/marathon.toml` (in `.gitignore`) überschreibt deren Einträge: Werte der obersten Ebene werden ersetzt, Tabellen eine Ebene tief Schlüssel für Schlüssel zusammengeführt. Fehlermeldungen nennen die Datei, aus der der verwendete Wert stammt. Ungültiges TOML in der lokalen Datei ergibt „{datei} ist kein gültiges TOML: {fehler}“; eine fehlende lokale Datei ist kein Fehler. Werte nur für Prod stehen ausschließlich in `config/marathon.local.toml`, denn ein Update ersetzt `config/marathon.toml`.

```toml
[instance]
role = "dev"          # "dev" = Entwicklung (nur Server-Worker), "prod" = Betrieb

[packages]
trusted_keys = []     # Öffentliche Ed25519-Schlüssel (Base64, 32 Byte) der Dev-Server, deren Pakete Prod annimmt
```

- Standard ist `role = "dev"`; Prod setzt `role = "prod"` in `config/marathon.local.toml`.
- Fehler: „[instance] role in {datei} muss "dev" oder "prod" sein“, „[packages] trusted_keys in {datei} muss eine Liste sein“ und „[packages] trusted_keys in {datei}: ungültiger Schlüssel an Position {n}“ (`n` ab 1; gültig ist Base64, das genau 32 Byte ergibt). Schlüssel werden getrimmt und stabil ohne Doppelte übernommen.
- `ServerConfig` erhält `instance: InstanceConfig` (`role: str = "dev"`) und `packages: PackagesConfig` (`trusted_keys: tuple[str, ...] = ()`).

## Kennzeichnung von Dev

`GET /api/v1/health` liefert zusätzlich `instance_role` (`"dev"` oder `"prod"`). Die Oberfläche ist in Dev und Prod gleich, auch „Client herunterladen“. Nur Dev zeigt in der linken Hauptleiste direkt unter Logo und Name einen kleinen roten Banner „Dev-Server“, eingeklappt „Dev“. Prod zeigt kein Kennzeichen; ohne Antwort von `/health` erscheint kein Banner.

## Worker-Clients in Dev

Im Dev-Server ergeben `POST /api/v1/worker/enroll` sowie jede Worker-Anfrage, die nicht mit dem Token des Server-Workers kommt, `403` „Dev-Server nimmt keine Worker-Clients an“. Die Prüfung erfolgt vor dem Token-Abgleich, damit ein Prod-Client seine Anmeldung behält. Der Server-Worker ist nicht betroffen; bereits eingetragene Worker bleiben sichtbar.

Der Client nimmt dann keine Jobs an und versucht es mit seinem bisherigen Rhythmus weiter. Bei jeder solchen Abweisung zeigt das Tray „Anmeldung beim Server fehlgeschlagen: {detail}“ (Hinweis für 30 Sekunden, durch die Wiederholungen dauerhaft sichtbar). Gespeicherte Anmeldedaten bleiben erhalten.

## Update-Pakete

Ein Paket heißt `marathon-<version>.mpkg` und ist ein ZIP mit `manifest.json`, `manifest.sig` und den Nutzdaten unter `payload/`. Die Ed25519-Signatur wird über die exakten Bytes von `manifest.json` gebildet; `manifest.sig` enthält sie als Base64 (ASCII).

Manifest:

| Feld | Inhalt |
|---|---|
| `format` | `1` |
| `kind` | `"core"` |
| `version` | `app_version` aus `marathon/common/version.py` (`X.Y.Z`) |
| `created_at` | UTC, `YYYY-MM-DDTHH:MM:SSZ` |
| `commit` | Git-Commit (40 Hexzeichen) |
| `key_id` | erste 16 Hexzeichen des SHA-256 über die 32 Byte des öffentlichen Schlüssels |
| `python` | Python der Wheels im Paket: `"3.13"` (`package_python` in `marathon/packaging.py`) |
| `platforms` | nach Namen sortierte Liste der Plattformen, für die das Paket Wheels enthält: `["linux_x86_64", "win_amd64"]` (`package_platforms`); Plattformname wie `sysconfig.get_platform()` mit `-` und `.` durch `_` ersetzt |
| `files` | nach `path` sortierte Liste aus `path`, `size`, `sha256` (Pfade relativ zu `payload/`) |

Nutzdaten: `payload/app/<repo-pfad>` enthält alle von Git verfolgten Dateien des Commits und die gebaute Oberfläche unter `marathon/server/static/`; `payload/wheels/<datei>.whl` enthält die Wheels für CPython 3.13 beider Zielsysteme (Windows: `requirements/server.txt`, `client.txt`, `client-build.txt`; Linux: `server.txt`). Mit dem Worker-Client enthält das Paket ab Release B die Laufzeit `payload/client-tools/marathon-runtime/` ([runtime.md](runtime.md)). Optional enthält das Paket den Worker-Client für Prod als `payload/client/MarathonWorker.exe` und `payload/client/client.json` (siehe „Worker-Client für Prod“). Pfade beginnen mit `app/`, `wheels/`, `client/` oder `client-tools/marathon-runtime/`, sind relativ, nutzen `/` und enthalten weder `..`, leere Abschnitte noch `\`; Wheels liegen direkt unter `wheels/`; unter `client/` sind nur genau diese beiden Namen zulässig, und das Paket enthält entweder beide oder keinen. `client-tools/marathon-runtime/` ist nur zusammen mit `client/` zulässig und enthält dann `runtime.json`. Übergang von Release A: Ein laufender Server aus Release A lehnt `client-tools/` ab; das erste Paket auf Release B baut `build.py --update-package --no-runtime` ohne Laufzeit (Ausgabe „  Hinweis: Keine Laufzeit im Paket (--no-runtime)“). `--update-finish` meldet bei einem Paket mit Worker-Client ohne Laufzeit „  Hinweis: Keine Laufzeit im Paket; Worker-Clients erhalten sie mit dem nächsten Update“ und lässt eine vorhandene Laufzeit unverändert.

### Paket bauen (Dev)

- `python build.py --package-key` legt beim ersten Aufruf `.data/signing/package_ed25519.pem` an (PKCS8-PEM ohne Passwort, unter Linux `0600`) und gibt „Öffentlicher Schlüssel: {base64}“ sowie „In Prod unter [packages] trusted_keys in config/marathon.local.toml eintragen“ aus.
- `python build.py --update-package` baut ein Paket nach `.data/packages/out/marathon-<version>.mpkg`, Ausgabe „Update-Paket: {pfad}“. Ablauf: Prüfung auf unveränderte verfolgte Dateien, Prüfung von `[prod_client]`, Oberfläche bauen, Wheels per `pip download --only-binary=:all:` laden, Worker-Client für Prod bauen (falls eingerichtet), Paket bauen und signieren.
- Fehler: „Update-Pakete werden nur im Dev-Server gebaut“ (Rolle `prod`), „Nicht committete Änderungen – zuerst committen“, „Paket für Version {version} existiert bereits – app_version erhöhen“.
- Der private Schlüssel verlässt Dev nie und liegt nie in einem Paket.

### Worker-Client für Prod

Den Worker-Client für Prod baut Dev; er kommt mit dem Update-Paket. Prod baut ihn nur noch bei der Windows-Ersteinrichtung und als Rückfall unter Windows (unten). Adresse und Stammzertifikat von Prod stehen einmalig in der `config/marathon.local.toml` von Dev ([config.md](config.md)):

```toml
[prod_client]
public_url = "https://marathon.firma.de"   # öffentliche Adresse von Prod; leer = kein Client im Paket
root_ca_file = ".data/prod-root.crt"       # Stammzertifikat des mitgelieferten Proxys von Prod; leer = Prod nutzt einen eigenen Proxy
```

- In Dev pflegen Admins diese Werte in der Oberfläche (Einstellungen, Abschnitt „Prod-Client“, unten); die Oberfläche schreibt nur den Abschnitt `[prod_client]` von `config/marathon.local.toml`.
- Das Stammzertifikat gibt Prod mit `sudo marathon root-ca` (Linux) bzw. `marathon.cmd root-ca` (Windows) aus ([prod-installer.md](prod-installer.md)). Ein relativer `root_ca_file` gilt ab dem Projektordner.
- Mit gesetztem `public_url` prüft `--update-package` direkt nach der Git-Prüfung, vor Oberfläche und Wheels: nur unter Windows, sonst „Worker-Client für Prod lässt sich nur unter Windows bauen – [prod_client] public_url leeren oder unter Windows bauen“; ein gesetzter `root_ca_file` muss existieren („Stammzertifikat für Prod fehlt: {pfad} – in Prod mit marathon root-ca ausgeben“) und ein PEM-Zertifikat enthalten („Stammzertifikat für Prod ist ungültig: {pfad}“).
- Nach den Wheels baut `build.py` den Client wie `--client` (eingebettet: `public_url`, Inhalt von `root_ca_file` oder leer, Client-Version; Signatur nach `[client_build] sign_command`), Arbeitsordner `.build/prod-client/`, und legt `MarathonWorker.exe` und `client.json` in `.build/update/client/` ab; beide kommen nach `payload/client/`. Ausgabe „  Worker-Client für {public_url} im Paket“. Der eigene Client von Dev unter `.data/client/` bleibt unberührt.
- Ohne `public_url`: „  Hinweis: Kein Worker-Client im Paket ([prod_client] public_url leer)“; das Paket enthält dann kein `client/`.
- `client.json`: `version` (`app_version` aus `marathon/common/version.py`), `sha256` der Exe, `server_url` und `root_ca_sha256` (SHA-256 der DER-Bytes des eingebetteten Stammzertifikats als Hex in Kleinbuchstaben; leerer Text ohne Zertifikat).

`build.py --update-finish` in Prod liest den Client aus dem Ordner `client` neben dem Wheels-Ordner (`staged/client/`) und übernimmt ihn nach `.data/client/`, wenn alle Prüfungen bestehen:

1. `client.json` ist ein Objekt, `version`, `sha256`, `server_url` und `root_ca_sha256` sind Texte und `sha256` passt zur Exe – sonst Fehler „Worker-Client im Update-Paket ist beschädigt“ (das Update schlägt fehl und wird zurückgerollt).
2. `server_url` passt zur öffentlichen Adresse von Prod (ohne `/` am Ende, Groß-/Kleinschreibung egal) – sonst „  Hinweis: Worker-Client im Paket ist für {server_url}, dieser Server ist {public_url} – nicht übernommen“.
3. Nur mit mitgeliefertem Proxy: Das eigene Stammzertifikat `.cert/caddy/pki/authorities/local/root.crt` existiert („  Hinweis: Stammzertifikat dieses Servers fehlt – Worker-Client nicht übernommen“), und `root_ca_sha256` passt zu ihm („  Hinweis: Worker-Client im Paket hat ein anderes Stammzertifikat als dieser Server – nicht übernommen“).

Adresse und Proxy-Art liest `build.py` wie beim Client-Bau (Datenbank, sonst `config/marathon.toml`). Übernahme: erst die Exe, dann `client.json`, jeweils über eine temporäre Datei und Umbenennen; Ausgabe „  Worker-Client {version} aus dem Update-Paket übernommen“. Ohne übernommenen Client baut Windows-Prod ihn wie bisher selbst; Linux-Prod behält den vorhandenen: „  Kein passender Worker-Client im Update-Paket, vorhandener bleibt“.

#### Abschnitt „Prod-Client“ (nur Dev)

- `GET /api/v1/prod-client` und `PUT /api/v1/prod-client` (Admins) mit `{"public_url": str, "root_ca_file": str}`. In Prod `409` „Nur im Dev-Server verfügbar“. GET liest die Werte bei jedem Aufruf neu aus der Konfiguration (`load_server_config`); PUT antwortet wie GET mit den gespeicherten Werten.
- PUT prüft vor jeder Änderung: Body mit genau diesen beiden Texten, sonst `422` „Ungültige Angaben“; `public_url` leer oder gültig wie `[proxy] public_url` (normalisiert), sonst `422` mit dem Prüftext; `root_ca_file` getrimmt; ist er gesetzt, muss die Datei existieren (relativ ab Projektordner), sonst `422` „Stammzertifikat für Prod fehlt: {pfad} – in Prod mit marathon root-ca ausgeben“.
- Schreiben: In `config/marathon.local.toml` wird nur der Block `[prod_client]` ersetzt (von seiner Kopfzeile bis vor die nächste Tabellen-Kopfzeile) oder am Ende angefügt; alle anderen Zeilen bleiben unverändert. Fehlt die Datei, entsteht sie mit nur diesem Block. Werte als TOML-Texte mit Escapes. Vor dem Ersetzen muss der neue Inhalt gültiges TOML sein; geschrieben wird atomar (temporäre Datei, dann ersetzen). Danach müssen die geladenen Werte genau den neuen entsprechen, sonst stellt der Server die vorherige Datei wieder her (fehlte sie, wird die neue entfernt). Scheitert ein Schritt, `500` „Konfiguration konnte nicht gespeichert werden“, und die Datei ist unverändert.
- Oberfläche: Abschnitt „Prod-Client“ unter Einstellungen nach „Update“, nur für Admins und nur, wenn `/health` `instance_role = "dev"` meldet. Felder „Prod-Adresse“ (Platzhalter `https://marathon.firma.de`, Hilfe „Leer: kein Worker-Client im Update-Paket“), Schalter „Prod nutzt den mitgelieferten Proxy“ (an, wenn `root_ca_file` gesetzt ist) und, nur wenn an, „Stammzertifikat von Prod“ (Pfad, Hilfe „Ausgabe von „marathon root-ca“ in Prod“). Ist der Schalter aus, wird `root_ca_file = ""` gespeichert. Schaltfläche „Speichern“, danach „Gespeichert“; Fehler des Servers stehen am Abschnitt. Hinweis unter dem Abschnitt: „Gilt für das nächste Update-Paket.“

### Paket einspielen (Prod)

Einstellungen → Abschnitt „Update“ (nur Admins, nach „Server“): „Installierte Version {version}“, Schaltfläche „Update einspielen“ mit Dateiauswahl für `.mpkg`. Vor dem Hochladen fragt der Browser: „Update einspielen? Marathon startet danach neu. Laufende Jobs des Server-Workers laufen vorher zu Ende; Worker-Clients arbeiten weiter.“ Während ein Update ansteht, zeigt der Abschnitt „Update {version} wartet auf laufende Jobs des Server-Workers“ mit „Update abbrechen“ beziehungsweise „Update {version} wird installiert – Marathon startet neu“; die Seite fragt dann alle 2 Sekunden den Stand ab. Das letzte Ergebnis steht als „Letztes Update: {message} ({zeit})“ darunter.

`POST /api/v1/update` (nur Admins) nimmt das Paket als Rohdaten (`application/octet-stream`) bis 500 MB an, sonst `413` „Paket ist größer als 500 MB“. Prüfungen in dieser Reihenfolge, ohne Änderung bei Fehlern:

1. Rolle `dev`: `409` „Im Dev-Server werden keine Updates eingespielt“. Steht bereits ein Update an: `409` „Ein Update läuft bereits“.
2. ZIP und `manifest.json` lesbar und vollständig, `format == 1`, `kind == "core"`: sonst `422` „Paket ist beschädigt“.
3. Signatur passt zu einem Schlüssel aus `trusted_keys`: sonst `422` „Paket ist nicht von einem vertrauenswürdigen Dev-Server signiert“.
4. Jede Datei unter `payload/` erfüllt Größe und SHA-256 des Manifests; zusätzliche oder fehlende Einträge, unzulässige Pfade, doppelte Namen und Verknüpfungen: `422` „Paket ist beschädigt: {path}“.
5. `python` entspricht dem Python des Servers und dessen Plattform steht in `platforms`: sonst `422` „Paket passt nicht zu diesem Server: Python {python} / {platform}“ (Werte des Servers).
6. `version` ist neuer als die installierte `app_version`: sonst `422` „Version {version} ist nicht neuer als {installiert}“.

Danach werden Manifest und Nutzdaten nach `.data/update/staged.part/` entpackt (`manifest.json`, `app/`, `wheels/`, falls enthalten `client/` und `client-tools/marathon-runtime/`) und in `.data/update/staged/` umbenannt. `.data/update/state.json` erhält `version`, `state = "waiting"`, `requested_by`, `requested_at` und `server_worker_status` (Status des Server-Workers vorher oder `null`). Ein vorhandener, nicht gestoppter Server-Worker wird auf `draining` gesetzt. Antwort `202` mit dem Stand wie bei `GET`.

- `GET /api/v1/update` (nur Admins): `{ "installed_version", "pending": null | {"version", "state": "waiting" | "installing", "requested_at"}, "last_result": null | {"version", "ok", "message", "finished_at"} }`.
- `DELETE /api/v1/update` (nur Admins): nur im Zustand `waiting`; entfernt `staged/` und `state.json` und setzt den Server-Worker auf `server_worker_status` zurück, Antwort wie bei `GET`. Sonst `409` „Kein Update wartet“ beziehungsweise „Update wird bereits installiert“.
- Ein Wartedienst prüft jede Sekunde: Hat der Server-Worker keine Jobs in `assigned`, `running` oder `cancelling` (oder gibt es ihn nicht), wird `state = "installing"` gespeichert und der Server endet mit Exit-Code `76`. Der Wartedienst stoppt mit dem Server; nach einem Neustart setzt er ein wartendes Update fort.
- Startet der Server mit `state = "installing"` und gibt es kein noch nicht ausgewertetes `result.json` derselben Version (`applied` fehlt), wurde das Update nicht ausgeführt: Ergebnis „Update auf {version} wurde nicht installiert“, `staged/` und `state.json` werden entfernt und der Server-Worker zurückgesetzt. Gibt es ein solches `result.json`, gilt es; `staged/` und `state.json` werden nur entfernt.

### Installieren (Prod)

`run.py` startet nach Exit-Code `76` mit seinem eigenen Python `python -m marathon.updater` (Sicherheitsgrenze 7200 s oberhalb der eigenen Zeitlimits des Updaters: Datenbank-Export und -Import je 900 s, `build.py --update-finish` 1500 s; Ausgabe auf der Konsole und in `.data/update/update.log`) und danach den Server wie bei `restart` neu; die Datenbank läuft weiter. Eine Eingabe `stop` während des Updates wirkt erst danach. Der Updater verwendet nur die Standardbibliothek; läuft `run.py` mit dem Python aus `.venv`, bricht er mit „run.py mit System-Python starten“ ab.

Geschützt bleiben `.data`, `.venv`, `.tools`, `.cert`, `.build`, `.git`, `.monarch`, `ui/node_modules` und `config/marathon.local.toml`. Alles andere im Projektordner ist Programmstand.

1. Manifest und SHA-256 aller Dateien in `staged/` erneut prüfen.
2. Sicherung nach `.data/update/backup/` (ersetzt die vorige): Programmstand nach `program/`, Kopie von `.venv` nach `venv/`, Datenbank per `.venv`-Python `-m marathon.server.db export` nach `db.dump` ([database.md](database.md), „Export und Import“).
3. Programmstand ersetzen: alle nicht geschützten Einträge entfernen, `staged/app/` hineinkopieren.
4. Mit dem neuen Stand `python build.py --update-finish --wheels <staged/wheels>` ausführen: Pakete ohne Internet (`PIP_NO_INDEX=1`, `PIP_FIND_LINKS`), Datenbank-Migrationen, Worker-Client übernehmen (siehe „Worker-Client für Prod“).
5. Erfolg: `.data/update/result.json` mit `version`, `ok = true`, `message` „Update auf {version} installiert“, `finished_at` und `server_worker_status`; `staged/` und `state.json` werden entfernt.
6. Fehler: Scheitert die Sicherung, bleibt alles unverändert (keine Wiederherstellung). Hat Schritt 3 begonnen, wird der Programmstand aus der Sicherung zurückgeholt; hat Schritt 4 begonnen, zusätzlich `.venv` und danach die Datenbank (`.venv`-Python `-m marathon.server.db import db.dump`). Ergebnis `ok = false`, `message` „Update auf {version} fehlgeschlagen, Version {alt} wiederhergestellt: {fehler}“ beziehungsweise vor Schritt 3 „Update auf {version} fehlgeschlagen: {fehler}“; scheitert die Wiederherstellung selbst: „Update auf {version} fehlgeschlagen, Wiederherstellung von Version {alt} fehlgeschlagen: {fehler} – Sicherung unter .data/update/backup“. `staged/` und `state.json` werden entfernt. Lässt sich `result.json` nicht schreiben, bleibt `state.json` stehen (der Server meldet beim Start „wurde nicht installiert“ und setzt den Server-Worker zurück) und der Updater endet mit Exit-Code 1.

Beim nächsten Start setzt der Server den Server-Worker einmalig auf `server_worker_status` aus `result.json` zurück und vermerkt das dort (`"applied": true`). Änderungen an `run.py` wirken erst beim nächsten Start von `run.py`; der Updater weist dann mit „run.py wurde aktualisiert – bei Gelegenheit neu starten“ darauf hin.

## Worker während des Updates

- Worker-Clients arbeiten weiter. Ergebnisse meldet die Worker-Laufzeit bei fehlender Verbindung oder Serverfehlern (`5xx`) ohne Zeitlimit erneut, bis sie gestoppt wird; `2xx`, `403` und `404` beenden wie bisher sofort, für andere Antworten bleibt die bisherige Frist von 120 Sekunden.
- Schonfrist nach jedem Serverstart: Ein Worker gilt erst als ausgefallen, wenn `max(last_seen, Startzeit der Engine)` älter als `worker_timeout_s` ist.
- Client-Update: Die Antwort auf `POST /worker/poll` enthält `client_update` (`version`, `url = "/api/v1/client/download"`, `sha256`), wenn `.data/client/client.json` zur öffentlichen Adresse passt und `version` von der gespeicherten `client_version` des Workers abweicht; nie für den Server-Worker. Der Client installiert das Update nach dem Ende seiner Jobs (siehe [worker-client.md](worker-client.md)).

## Konsole

Die Konsole von `python run.py` versteht `help` (alle Befehle mit je einer Zeile Erklärung: `stop`, `restart`, `admin-code`, `test-dummy-code`, `help`); `python run.py --help` zeigt die Startoptionen. Eine unbekannte Eingabe ergibt „Unbekannter Befehl: {eingabe} – „help“ zeigt alle Befehle“; eine leere Zeile wird ignoriert.

## Grenzen

- Kein Einspielen einzelner Bausteine im laufenden Betrieb; Bausteine kommen mit dem Update.
- PostgreSQL, Caddy, Node.js und Python selbst werden nicht über Pakete aktualisiert, sondern über `build.py`.
- Kein manuelles Zurück auf eine ältere Version; nur der automatische Rückfall bei einem fehlgeschlagenen Update. Fehler werden mit einem neuen Paket behoben.
- Ersteinrichtung und Linux-Betrieb: [prod-installer.md](prod-installer.md). Die Pfadzuordnung je Worker folgt später.

## Abnahme

Dev und Prod laufen parallel; nur Dev zeigt den Banner. Ein Worker-Client arbeitet nie für Dev. Veränderte, unsignierte oder fremd signierte Pakete werden ohne Änderung abgelehnt. Ein Update aus Dev läuft in Prod durch, während ein Worker-Client einen langen Kopierjob bearbeitet; der Job wird übernommen, und die Clients aktualisieren sich danach selbst. Ein fehlgeschlagenes Update stellt den vorherigen Stand vollständig wieder her.
