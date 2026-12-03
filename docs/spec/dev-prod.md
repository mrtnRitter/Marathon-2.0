Geplant – offene Punkte in `docs/mission_log.md`

# Dev- und Prod-Umgebungen, Pakete und Updates

Die Datenbankschemata werden in [database.md](database.md) festgehalten. Geplante offene Punkte stehen im [Mission-Log](../mission_log.md).

## Konfiguration

Eine optionale `config/marathon.local.toml` in `.gitignore` überschreibt Einträge in `config/marathon.toml`; Tabellen werden eine Ebene tief zusammengeführt. Fehlermeldungen nennen die Datei des verwendeten Werts.

```toml
[instance]
role = "dev"          # "dev" = Entwicklung (nur eingebauter Worker), "prod" = Betrieb

[packages]
trusted_keys = []     # Öffentliche Schlüssel (Base64, Ed25519), deren Pakete angenommen werden
```

Ungültige Werte ergeben „[instance] role in {datei} muss \"dev\" oder \"prod\" sein“ oder „[packages] trusted_keys in {datei}: ungültiger Schlüssel an Position {n}“. Standard ist `dev`; eine als Prod gedachte Installation mit falscher Rolle zeigt „Dev“ und nimmt keine Worker-Clients an.

## Installationskennung und Worker

Beim ersten Start erzeugt jede Installation `.data/instance.id` als UUID4-Hexwert; die Kennung wird nicht in der Datenbank gespeichert. `GET /api/v1/system` liefert `instance_role`. Dev zeigt unter dem Logo „Dev“ in Warnfarbe und beginnt den Browser-Titel mit „[Dev] “; Prod zeigt kein zusätzliches Kennzeichen.

`POST /worker/register` und `POST /worker/poll` liefern zusätzlich die Installationskennung. Der Client speichert sie nach der ersten erfolgreichen Anmeldung. Meldet sich danach eine andere Serverkennung, nimmt er keine Jobs an, fragt nicht weiter ab und zeigt im roten Tray „Falscher Server – Client neu installieren“; `client.log` erhält einen Eintrag. Ein Client ohne gespeicherte Kennung übernimmt die erste Kennung. Der Server-Worker prüft sie nicht.

Ein Dev-Server nimmt keine Worker-Clients an: Einschreibung und `register` durch einen Worker-Client ergeben `403` „Dev-Server nimmt keine Worker-Clients an“. `GET /api/v1/client/download` ergibt `404` „Im Dev-Server nicht verfügbar“; die Oberfläche zeigt „Client herunterladen“ nicht. Bereits eingetragene Worker bleiben sichtbar.

## Signierte Pakete

Ein Paket heißt `<kind>-<id>-<version>.mpkg` und ist ein ZIP mit `manifest.json`, `manifest.sig` und Nutzdaten unter `payload/`. Die Ed25519-Signatur wird über die exakten Bytes von `manifest.json` gebildet; `manifest.sig` enthält Base64. Das Manifest hat `format`, `kind` (`module` oder `client`), `id`, `version`, `app_version`, UTC-Zeit `created_at`, `key_id` und eine Liste `files` mit `path`, `size` und `sha256`.

Ein Modulpaket hat als `id` eine Modultyp-ID passend zu `^[a-z0-9_]{1,64}$`; die Nutzdaten stammen aus `marathon/modules/<id>/` ohne `__pycache__`. Die Version sind die ersten zwölf Hexzeichen des SHA-256 über die sortierte Liste `path:sha256`. Ein Client-Paket verwendet `id = "worker-client"` und `version = app_version` (`X.Y.Z`); es enthält `MarathonWorker.exe`, gebaut für die öffentliche Adresse und das Stammzertifikat des Zielservers.

### Pakete bauen (Dev)

- `python build.py --package-key` gibt den öffentlichen Schlüssel aus und legt beim ersten Aufruf `.data/signing/package_ed25519.pem` an.
- `python build.py --package-module <id>` schreibt ein Modulpaket nach `.data/packages/out/`.
- `python build.py --package-client --public-url <https://…> --root-cert <datei>` baut unter Windows den Client für diesen Server und schreibt das Paket nach `.data/packages/out/`.

Fehlertexte: „Baustein nicht gefunden: {id}“, „Baustein {id} ist kein Ordner“ und „Stammzertifikat nicht gefunden: {datei}“. Der private Schlüssel verlässt Dev nie.

### Pakete einspielen (Prod)

Admins spielen Pakete bewusst über Einstellungen → „Pakete“ ein. Die Liste zeigt „Art“ („Baustein“ / „Worker-Client“), „Name“, „Version“, „Aktiv“ und „Eingespielt“ (Zeit, Wer). Die Aktion „Paket einspielen“ öffnet die Dateiauswahl; für eine inaktive Version gibt es „Aktivieren“ mit Rückfrage.

`POST /api/v1/packages` ist Admins vorbehalten und akzeptiert Dateien bis 500 MB. Prüfungen erfolgen in dieser Reihenfolge und ohne Änderung bei Fehlern:

1. ZIP und `manifest.json` müssen lesbar und vollständig sein, sonst `422` „Paket ist beschädigt“.
2. Die Signatur muss zu einem Schlüssel aus `trusted_keys` gehören, sonst „Paket ist nicht von einem vertrauenswürdigen Dev-Server signiert“.
3. Dateien unter `payload/` müssen Größe und SHA-256 des Manifests erfüllen; zusätzliche Dateien, absolute Pfade, `..` und Verknüpfungen sind unzulässig. Fehler: „Paket ist beschädigt: {path}“.
4. `app_version` muss Haupt- und Nebenversion des Servers entsprechen, sonst „Paket braucht Marathon {app_version}“.
5. Ein Modulpaket muss ein gültiges `MODULE` aus `build_catalog` mit passender ID enthalten und ladbar sein, sonst „Paket passt nicht zum Baustein: {id}“ beziehungsweise „Paket lässt sich nicht laden: {fehler}“. Die Client-Version muss neuer als die aktive sein, sonst „Version {version} ist nicht neuer als {aktiv}“.

Eine schon eingespielte identische Version antwortet `200` mit `{ "changed": false }`; eine neue Version `201`. `POST /api/v1/packages/{kind}/{id}/{version}/activate` aktiviert eine vorhandene Version erneut; eine fehlende Version ergibt `404` „Paket nicht gefunden“. Ablage erfolgt unter `.data/packages/<kind>/<id>/<version>/`, zunächst in einem `.part`-Ordner und danach durch Umbenennen. Je `kind` und `id` ist genau eine Version aktiv.

## Datenbank und Ausführung

Die geplante Migration `0003_packages` ergänzt die Tabelle `packages` mit `kind` (`module` oder `client`), `package_id`, `version`, `app_version`, `key_id`, `active`, `installed_at` und `installed_by`; der zusammengesetzte Primärschlüssel ist `(kind, package_id, version)`, und je `(kind, package_id)` ist höchstens eine Version aktiv. `workers` erhält `module_versions JSONB NOT NULL DEFAULT '{}'`. Änderungen an Paketen werden über den Live-Kanal gemeldet.

Ein aktives Modulpaket ergänzt den Katalog oder ersetzt den eingebauten Baustein gleicher ID. Es wird unter einem eindeutigen Namen `marathon_packages.<id>_<version>` geladen; relative Importe funktionieren. `marathon.modules._job` und `marathon.modules._files` können verwendet werden. Ein Paket nutzt nur Python-Pakete, die Server und Client mitbringen. Nach Einspielen oder Aktivieren lädt der Server den Katalog neu und synchronisiert `module_types`; die Palette aktualisiert sich über den Live-Kanal. Der Server benötigt dafür keinen Neustart.

`GET /api/v1/worker/modules` mit Worker-Token liefert aktive Modulpakete als `{ "modules": [{"id", "version", "files": [{"path", "size", "sha256"}]}] }`; `GET /api/v1/worker/modules/{id}/{version}/files/{path}` liefert eine Datei. Worker-Client und Server-Worker gleichen beim Start und alle 60 Sekunden ab, prüfen SHA-256 und speichern zunächst in `.part`, bevor sie umbenennen. Nicht mehr aktive Versionen werden entfernt, sobald kein Job sie nutzt. Abgleich und Download laufen getrennt vom Job-Abruf, zeitbegrenzt und beim Stoppen abbrechbar.

`POST /worker/poll` sendet optional geänderte `capabilities` und `module_versions` (`{id: version}`), ohne erneute Anmeldung. Für einen Modultyp mit aktivem Paket der Version V kommen nur Worker mit `module_versions[id] == V` infrage. Laufende Jobs enden mit der Version, mit der sie begonnen haben. Neue Modultypen erscheinen in den gemeldeten Fähigkeiten; ein Admin ordnet sie wie bisher in der Rangliste ein.

Ein aktives Client-Paket ist der Download unter `/api/v1/client/download` und das Update-Angebot an Clients (`version`, `url`, `sha256`). Ohne Client-Paket gilt der bisherige Bau aus `.data/client`.

## Konsole, Grenzen und Abnahme

Die Konsole von `python run.py` soll `help` und `--help` mit allen Befehlen und je einer Zeile Erklärung unterstützen (`stop`, `restart`, `admin-code`, `test-dummy-code`, `help`). Eine unbekannte Eingabe soll „Unbekannter Befehl: {eingabe} – „help“ zeigt alle Befehle“ ausgeben.

Es gibt keinen automatischen Weg von Dev nach Prod; Admins spielen jedes Paket bewusst ein. Pakete werden nicht gelöscht, sondern durch eine andere Version ersetzt. Benötigt ein Baustein neue Python-Pakete, ist ein Kern-Update erforderlich; Fachprogramme werden weiterhin als Zusatzprogramme ausgeliefert. Linux-Betrieb und Pfadzuordnung folgen später.

Abnahmekriterien: Dev und Prod sind voneinander getrennt; Prod-Clients arbeiten nicht versehentlich für einen anderen Server. Neue oder geänderte Bausteine aus Dev laufen in Prod ohne Neustart und ohne neuen Client, laufende Jobs bleiben ungestört. Veränderte, unsignierte oder fremd signierte Pakete werden ohne Änderung abgelehnt. Ein neuer Client aus Dev verteilt sich über das Auto-Update; ein Rückfall auf eine ältere Version ist möglich.
