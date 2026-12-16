# Prod-Installer

Ein Installer richtet Prod einmalig ohne Internet ein, unter Windows oder unter x86_64-Linux mit systemd. Dev baut ihn. Danach kommen Änderungen nur über Update-Pakete ([dev-prod.md](dev-prod.md)).

## Bau in Dev

`python build.py --prod-installer` läuft nur mit `role = "dev"` und ohne nicht committete Änderungen (Meldungen wie bei `--update-package`). Ausgabe nach `.data/packages/out/`:

- `marathon-prod-<version>-linux-x64.run` – immer
- `MarathonServer-Setup-<version>.exe` – nur unter Windows; sonst „Windows-Installer nur unter Windows, übersprungen“

Inhalt je Zielsystem, im Installer unter diesen Pfaden:

| Pfad | Inhalt |
|---|---|
| Repo-Pfade | Programmstand wie im Update-Paket: getrackte Dateien und `marathon/server/static` |
| `.build/python.tar.gz` | CPython 3.13 aus [python-build-standalone](https://github.com/astral-sh/python-build-standalone), Archiv `install_only`, Release und SHA-256 in `build.py` gepinnt |
| `.build/downloads/` | PostgreSQL- und Caddy-Archiv des Zielsystems, Dateinamen und SHA-256 wie in `build.py` |
| `.build/wheels/` | Wheels für CPython 3.13 des Zielsystems: Windows `server.txt`, `client.txt`, `client-build.txt`; Linux `server.txt` |

Node.js und `ui/node_modules` sind nicht enthalten. Windows-Installer und Tray verwenden `marathon/common/marathon.ico` (Logo aus `ui/public/favicon.svg`, 16–256 px). Die Linux-Datei hat kein Symbol.

## Update-Pakete

`--update-package` lädt die Wheels für beide Zielsysteme (CPython 3.13; Windows `server.txt`, `client.txt`, `client-build.txt`; Linux `server.txt`) in denselben Ordner `payload/wheels/`. Das Manifest nennt deshalb `python = "3.13"` und `platforms = ["linux_x86_64", "win_amd64"]`; ein Paket passt so zu beiden Prod-Arten, gleich mit welchem Python Dev läuft. Ein unter Windows gebautes Update-Paket enthält den allgemeinen Worker-Client ([dev-prod.md](dev-prod.md), „Worker-Client im Update-Paket“).

## Offline-Einrichtung `build.py --install`

- Nur mit `role = "prod"`, sonst „--install ist nur für Prod (role = "prod")“.
- Nur mit `.build/wheels/`, sonst „Wheels-Ordner fehlt: {pfad}“. Pakete ohne Internet (`PIP_NO_INDEX=1`, `PIP_FIND_LINKS=.build/wheels`). Fehlt ein Archiv in `.build/downloads/` oder stimmt seine Prüfsumme nicht, folgt „{archiv} fehlt im Installer“; es wird nichts geladen.
- Schritte: Python-Umgebung (`.venv`), PostgreSQL, Caddy, Datenordner; unter Windows zusätzlich `pystray` und `Pillow` in den Versionen aus `requirements/client.txt` nach `.tools/tray`.
- Kein Node.js, kein UI-Build, kein Worker-Client, keine Migration (die führt `run.py` bei jedem Start aus).

## Ersteinrichtung

Fragen in der Konsole, jede bis zu einer gültigen Eingabe:

1. Nur Windows: „Installationsordner [C:\Marathon]:“ – leer = Standard. Der Ordner darf fehlen oder leer sein.
2. „Öffentliche Adresse (z. B. https://marathon.firma.de):“ – Prüfung wie `[proxy] public_url`.
3. „Update-Schlüssel aus Dev (python build.py --package-key):“ – genau ein Schlüssel, Prüfung wie `[packages] trusted_keys`.
4. Zusammenfassung der drei Werte und „Installation starten? [j/N]“ – nur `j` oder `ja` (Groß-/Kleinschreibung egal) startet; alles andere endet mit „Abgebrochen, nichts geändert“.

Danach wird `config/marathon.local.toml` geschrieben:

```toml
[instance]
role = "prod"

[proxy]
public_url = "<adresse>"

[packages]
trusted_keys = ["<schlüssel>"]
```

- Bestehende Installation: „Marathon ist bereits installiert unter {ordner}. Updates über Einstellungen → Update.“ – ohne Änderung.
- Scheitert ein Schritt nach der Bestätigung, entfernt der Installer alles, was er angelegt hat (frische Installation, keine Daten) und meldet „Installation fehlgeschlagen: {fehler}“. Scheitert der Rückbau, folgt zusätzlich „Rückbau unvollständig: {fehler}“.
- Der Installer ändert keine Firewall. Freizugeben ist der Port von `public_url` (Standard 443).

## Linux

Aufruf: `sudo sh marathon-prod-<version>-linux-x64.run`.

1. Prüft root („Bitte mit sudo ausführen: sudo sh {datei}“), `uname -m` = `x86_64` („Nur für x86_64-Linux“), systemd (`/run/systemd/system`, sonst „systemd fehlt – Marathon braucht systemd“) und dass `/opt/marathon` fehlt.
2. Entpackt nach `/opt/marathon-setup.XXXXXX` und Python nach `.tools/python` darin, startet die Ersteinrichtung mit diesem Python. Der temporäre Ordner wird bei Abbruch oder Fehler entfernt.
3. Legt den Systemnutzer `marathon` an, falls er fehlt (Home `/opt/marathon`, ohne Home-Ordner, Shell `/usr/sbin/nologin`), verschiebt den Ordner nach `/opt/marathon`, setzt den Besitz `marathon:marathon` und führt `build.py --install` als `marathon` aus.
4. Schreibt `/etc/systemd/system/marathon.service` (`0644`) und `/usr/local/bin/marathon` (`0755`), dann `systemctl daemon-reload` und `systemctl enable --now marathon`.
5. Freigaben vorbereiten (Release Dateiserver-Zugang & Feinschliff, unten „Freigaben unter Linux“).
6. Wartet bis zu 120 s auf `GET http://<server.host>:<server.port>/api/v1/health` (`127.0.0.1` bei leerem Host, `0.0.0.0` oder `::`; alle 2 s, je 3 s Zeitlimit). Erfolg: „Marathon läuft: {public_url}“ und „Admin-Code: sudo marathon admin-code“. Sonst „Dienst gestartet, aber noch nicht erreichbar – sudo marathon logs“, ohne Rückbau.

Rückbau in umgekehrter Reihenfolge, nur für tatsächlich Ausgeführtes (auch bei Strg+C): Dienst deaktivieren und stoppen, Helfer und sudoers-Datei entfernen, `/mnt/marathon` entfernen, wenn der Installer es angelegt hat und es leer ist, Unit und Befehl entfernen, `systemctl daemon-reload`, `/opt/marathon` entfernen, den Nutzer `marathon` nur entfernen, wenn der Installer ihn angelegt hat.

### Freigaben unter Linux

Schritt 5 der Einrichtung, nach dem Start des Dienstes, als root ([share-credentials.md](share-credentials.md), „Linux: Einhängen“):

1. Schreibt den Helfer `/usr/local/libexec/marathon-mount` (`root:root`, `0755`) und legt `/mnt/marathon` an (`root:root`, `0755`), falls es fehlt.
2. Schreibt `/etc/sudoers.d/marathon` zuerst als temporäre Datei, prüft sie mit `visudo -cf <datei>` und benennt sie dann um (`0440`). Fehlt `visudo` oder scheitert die Prüfung, entfällt die Datei; der Hinweis am Ende nennt „sudo fehlt“. Ein Fehler beim Schreiben des Helfers oder der sudoers-Datei ist ein Installationsfehler mit Rückbau.
3. Pakete: Sind `mount.cifs` (in `PATH`, `/sbin` oder `/usr/sbin`) und `smbclient` vorhanden, entfällt der Schritt. Sonst bestimmt der Installer die Distribution aus `/etc/os-release` (`ID`, dann `ID_LIKE`):
   - `debian`, `ubuntu`: `env DEBIAN_FRONTEND=noninteractive apt-get update`, dann `env DEBIAN_FRONTEND=noninteractive apt-get install -y cifs-utils smbclient`
   - `fedora`, `rhel`, `centos`, `rocky`, `almalinux`: `dnf install -y cifs-utils samba-client`
   - `suse`, `opensuse`, `sles`: `zypper --non-interactive install cifs-utils samba-client`
   Zeitlimit je Befehl 600 s. Ein Fehler (z. B. ohne Internet) oder eine unbekannte Distribution bricht die Installation nicht ab und löst keinen Rückbau aus. Installierte Pakete werden beim Rückbau nicht entfernt.
4. Hinweis am Ende, nach der Meldung aus Schritt 6 (auch bei „Dienst gestartet, aber noch nicht erreichbar …“), nur wenn danach noch etwas fehlt: „Hinweis: {liste} fehlt – Freigaben der Dateiserver sind erst danach erreichbar. Nachinstallieren: {befehl}“. `{liste}` sind die fehlenden Paketnamen der Distribution, mit „ und “ verbunden („cifs-utils und smbclient“); `{befehl}` ist der Installationsbefehl aus Schritt 3 nur mit diesen Paketen, z. B. `sudo apt-get install cifs-utils smbclient`; bei unbekannter Distribution „mit dem Paketmanager der Distribution: cifs-utils, smbclient (bzw. samba-client)“. Fehlt nur die sudoers-Datei: „Hinweis: sudo fehlt – Freigaben der Dateiserver lassen sich erst danach einhängen. sudo installieren und die Einrichtung erneut ausführen.“
5. Nach dem Nachinstallieren ist nichts weiter einzurichten: Marathon prüft bei jedem Zugriff und braucht keinen Neustart.

### Dienst

```ini
[Unit]
Description=Marathon
Wants=network-online.target
After=network-online.target
StartLimitIntervalSec=300
StartLimitBurst=5

[Service]
Type=simple
User=marathon
Group=marathon
WorkingDirectory=/opt/marathon
ExecStart=/opt/marathon/.tools/python/bin/python3 /opt/marathon/run.py
ExecReload=/bin/kill -HUP $MAINPID
KillSignal=SIGINT
KillMode=mixed
TimeoutStopSec=180
Restart=on-failure
RestartSec=5
AmbientCapabilities=CAP_NET_BIND_SERVICE
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
```

`run.py` bleibt die Aufsicht: Neustart (75) und Update (76) laufen innerhalb des Dienstes. Ausgaben landen im Journal.

### Befehl `marathon`

Ein POSIX-Shellskript. Außer `help` brauchen alle Befehle root, sonst „Bitte mit sudo ausführen: sudo marathon {befehl}“ (Exit 1).

| Befehl | Ausführung |
|---|---|
| `status` | `systemctl status marathon` |
| `start`, `stop` | `systemctl start marathon` bzw. `systemctl stop marathon` |
| `restart` | `systemctl reload marathon` – nur der Server startet neu, die Datenbank läuft weiter |
| `logs` | `journalctl -u marathon -f` |
| `admin-code`, `test-dummy-code`, `root-ca`, `mail-test <adresse>` | `runuser -u marathon -- /opt/marathon/.tools/python/bin/python3 /opt/marathon/run.py <befehl> [adresse]` im Ordner `/opt/marathon` |
| `help` oder ohne Befehl | Übersicht (unten) |

Unbekannter Befehl: „Unbekannter Befehl: {befehl} – „marathon help“ zeigt alle Befehle“ (Exit 2). Übersicht:

```text
Befehle (mit sudo):
  status               Zustand des Dienstes anzeigen
  start                Dienst starten
  stop                 Server und Datenbank beenden
  restart              Server sauber neu starten; die Datenbank läuft weiter
  logs                 Laufende Ausgabe des Dienstes anzeigen
  admin-code           Einmal-Code für die Admin-Anmeldung ausgeben (15 Minuten gültig)
  test-dummy-code      Einmal-Code für den Test-Dummy ausgeben (15 Minuten gültig)
  root-ca              Stammzertifikat des mitgelieferten Proxys ausgeben
  mail-test <adresse>  Testmail senden
  help                 Diese Übersicht anzeigen
```

## Windows

`MarathonServer-Setup-<version>.exe` ist ein Konsolenprogramm und braucht keine Admin-Rechte.

1. Entpackt in den Installationsordner und Python nach `.tools/python`.
2. Führt `build.py --install` aus.
3. Erststart für das Stammzertifikat: `python -m marathon.prod.windows --first-start` mit dem installierten Python startet `run.serve()` im eigenen Prozess, bis `.cert/caddy/pki/authorities/local/root.crt` existiert (höchstens 120 s), und beendet es dann über das Stopp-Ereignis (höchstens 120 s). Endet der Server vorher oder wird ein Zeitlimit überschritten, gilt die Installation als gescheitert; der äußere Aufruf hat ein Zeitlimit von 300 s. Windows fragt dabei nach dem Firewall-Zugriff für Caddy; die Freigabe braucht Admin-Rechte.
4. Baut den allgemeinen Worker-Client ohne Serverdaten (`build.py --client`); der Server ergänzt seine Daten beim Download.
5. Autostart: `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`, Wert `MarathonServer` = `"<ordner>\.tools\python\pythonw.exe" "<ordner>\run.py" --tray`. Startet den Tray sofort.
6. Wartet wie unter Linux bis zu 120 s auf die Health-Antwort. Erfolg: „Marathon läuft: {public_url}“ und „Admin-Code: {ordner}\marathon.cmd admin-code“; sonst „Tray gestartet, Server noch nicht erreichbar – Log: {ordner}\.data\run.log“, ohne Rückbau. Vor dem Schließen wartet der Installer auf Enter („Enter zum Schließen“), auch nach einem Fehler oder Abbruch.

Rückbau: Autostart-Wert entfernen, laufendes PostgreSQL mit `pg_ctl stop -m fast` beenden, Installationsordner entfernen (nur wenn der Installer ihn angelegt oder leer vorgefunden hat).

### Tray `run.py --tray`

- Nur unter Windows, sonst „--tray gibt es nur unter Windows“ (Exit 2). Lädt `pystray` und `Pillow` aus `.tools/tray`.
- Eine Instanz je Benutzer (Mutex `Local\MarathonServer`). Ein zweiter Start zeigt „Marathon-Server läuft bereits“ und endet.
- Betreibt Datenbank und Server wie `python run.py`. Alle Ausgaben gehen nach `.data/run.log`; die vorige Datei wird beim Start zu `.data/run.log.1`.
- Menü: Statuszeile „Status: {zustand}“ (nicht anklickbar), „Marathon öffnen“ (Browser mit `public_url`), „Admin-Code anzeigen“, „Test-Dummy-Code anzeigen“, „Neu starten“, „Log öffnen“, „Beenden“.
- Zustand: „Startet …“ bis zur ersten erfolgreichen Antwort von `GET /api/v1/health` (alle 5 s, je 2 s Zeitlimit, an `127.0.0.1:<server.port>`), dann „Läuft“ oder „Nicht erreichbar“; nach „Beenden“ „Wird beendet …“; endet die Aufsicht von selbst „Beendet – siehe Log“.
- Codes: Ausgabe von `marathon.server.auth admin-code` bzw. `test-dummy-code` (höchstens 60 s) in einem Windows-Meldungsfenster, nie in `run.log`.
- „Neu starten“ wirkt wie `restart`. „Beenden“ wirkt wie `stop`; der Tray endet nach dem Ende von Server und Datenbank, spätestens nach 180 s (dann mit Eintrag in `run.log`).
- Menübefehle, Zustandsabfrage und Meldungsfenster blockieren weder das Menü noch das Beenden.
- Abmelden oder Herunterfahren beendet den Server ohne geordneten Stopp; PostgreSQL stellt sich beim nächsten Start selbst wieder her.

### `marathon.cmd`

Getrackte Datei im Programmstand mit genau einer Zeile: `@"%~dp0.tools\python\python.exe" "%~dp0run.py" %*`. Damit gehen `marathon.cmd admin-code`, `test-dummy-code`, `root-ca`, `mail-test <adresse>` und `--help`. Stoppen und Neustart laufen über den Tray.

## run.py ohne Terminal

- Konsolenbefehle und der Hinweis „Beenden mit „stop“, Neustart mit „restart“ und Enter“ nur, wenn die Standardeingabe ein Terminal ist.
- Unter Linux und macOS: `SIGTERM` wirkt wie Strg+C; im Serverbetrieb (ohne `--dev`) wirkt `SIGHUP` wie `restart`.

## Stammzertifikat ausgeben `run.py root-ca`

`python run.py root-ca` schreibt den Inhalt von `.cert/caddy/pki/authorities/local/root.crt` unverändert auf die Standardausgabe (Exit 0), ohne die Datenbank zu starten; so lässt er sich in eine Datei umleiten, z. B. `sudo marathon root-ca > root.crt`. Fehlt die Datei: „Fehler: Stammzertifikat fehlt ({pfad}). Zuerst Marathon einmal starten.“ auf der Fehlerausgabe, Exit 1. Mit Adresse: Aufruffehler „root-ca erwartet keine Adresse“.

## Grenzen

- Keine Pfadzuordnung je Worker, kein Deinstallieren, keine unbeaufsichtigte Installation, keine Änderung an Firewalls.
- Der allgemeine Worker-Client kommt mit dem unter Windows in Dev gebauten Update-Paket ([dev-prod.md](dev-prod.md)). Ein Linux-Prod erhält den Client mit dem ersten Update-Paket aus Windows-Dev nach der Einrichtung (höhere `app_version` nötig); der Server schreibt seine Daten beim Download hinein.

## Abnahme

- Windows: Der Installer richtet auf einem Rechner ohne Internet Prod ein; nach einer Neuanmeldung startet der Tray von selbst, und „Admin-Code anzeigen“ ermöglicht die Anmeldung.
- Linux: Der Installer richtet Prod in einer x86_64-VM ohne Internet ein. Nach einem Neustart der VM läuft der Dienst; `sudo marathon admin-code` ermöglicht die Anmeldung, `sudo marathon restart` startet nur den Server neu.
- Ein Update-Paket aus Windows-Dev lässt sich in beiden Prod-Installationen einspielen. Linux-Prod erhält damit seinen ersten Worker-Client; beim Download schreibt der Server seine Adresse und – falls vorhanden – sein Stammzertifikat hinein. Der heruntergeladene Client arbeitet für Prod.
