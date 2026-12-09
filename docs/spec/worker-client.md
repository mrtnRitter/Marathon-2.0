# Worker-Client

Ab Release B ist der Client nur die Brücke; Bausteine, Bibliotheken und Python kommen als Zusatzprogramm `marathon-runtime` vom Server ([runtime.md](runtime.md)).

Der Windows-Worker-Client läuft im Benutzerkontext, nicht als Windows-Dienst. Je Benutzer ist nur eine Instanz aktiv. Die Dateien `__main__.py`, `app.py`, `api.py`, `local_state.py`, `sensors.py`, `tray.py`, `availability.py`, `tools.py`, `starter.py`, `update.py` und `installer.py` liegen in `marathon/client/`; der Client verwendet die Laufzeit in `marathon/worker/runtime.py`. Die gepinnten Laufzeitpakete stehen in `requirements/client.txt` (`pystray`, `Pillow`, `psutil`, `truststore`), PyInstaller in `requirements/client-build.txt`. Eingaben liest `GetLastInputInfo`; die GPU-Messung ist best effort und ohne GPU-Sensor wird die GPU-Bedingung als erfüllt gewertet.

## Bau und Installation

`python build.py --client` baut eine einzelne ausführbare Datei ohne Konsolenfenster unter `.data/client/MarathonWorker.exe` und schreibt daneben `.data/client/client.json` mit `version`, `sha256`, `server_url` und `root_ca_sha256`. Eingebettet werden die öffentliche Server-Adresse, das Stammzertifikat des mitgelieferten Proxys und die Client-Version.

Zertifikatsprüfung: Der Client vertraut dem Zertifikatsspeicher des Systems und zusätzlich dem eingebetteten Stammzertifikat (`ssl.create_default_context()`, danach `load_verify_locations(cadata=…)`); ohne eingebettetes Zertifikat nur dem Systemspeicher. Zertifikats- und Namensprüfung bleiben immer eingeschaltet; ein ungültiges eingebettetes Zertifikat ist wie bisher ein Fehler. So arbeitet ein Client nach einem Rechnerwechsel mit eingespieltem Backup ([backup.md](backup.md)) und nach dem Wechsel auf einen externen Proxy mit Firmenzertifikat aus dem Systemspeicher ohne Neuinstallation weiter; Voraussetzung ist eine unveränderte öffentliche Adresse. Client-Version ist `app_version` aus `marathon/common/version.py`; sie steht auch als Datei- und Produktversion in der Exe. Den Client für Prod baut Dev und liefert ihn mit dem Update-Paket ([dev-prod.md](dev-prod.md), „Worker-Client für Prod“). `[client_build] sign_command` steuert die Signatur; ein leerer Wert lässt den Client unsigniert und erzeugt einen Hinweis.

Beim ersten Start außerhalb von `%LOCALAPPDATA%\MarathonWorker` fragt der Installer nach und kopiert Client und versionierte Laufzeit dorthin. Er richtet Autostart und einen Eintrag unter „Apps“ ein und importiert das Zertifikat des mitgelieferten Proxys. Deinstallation erfolgt über `--uninstall`; sie entfernt Anmeldung und Dateien, nicht das installierte Zertifikat. Installation oder Deinstallation werden abgelehnt, solange der Client läuft.

Der Download-Endpunkt `GET /api/v1/client/download` ist ohne Anmeldung erreichbar und liefert das Paket als `MarathonWorker-Setup.exe`. Fehlt das Paket, folgt `404` „Worker-Client fehlt. Er kommt mit dem nächsten Update-Paket aus Dev (dort [prod_client] einrichten).“; wurde es für eine andere öffentliche Adresse gebaut, folgt `409` „Worker-Client passt nicht zur Server-Adresse. In Dev [prod_client] public_url anpassen und ein neues Update-Paket einspielen.“ `GET /api/v1/client` liefert die Paketangaben für die Schaltfläche „Client herunterladen“ auf der Worker-Seite, mit denselben Texten in `detail`.

## Registrierung und Client-Betrieb

Fehlt `%LOCALAPPDATA%\MarathonWorker\worker.json` oder gehört die Datei zu einer anderen `server_url`, meldet sich der Client über `POST /api/v1/worker/enroll` an. Gesendet werden Rechnername, Plattform und Client-Version. Wiederholungen erfolgen nach 1, 2, 5, 10, 30 und 60 Sekunden. Der Server gibt eine stabile `worker_id`, ein einmalig ausgegebenes `worker_token` und `approved` zurück; in der Datenbank steht nur der Token-Hash. Bei `require_admin_approval = true` wartet der neue Worker auf Zulassung. Der Client speichert Serveradresse, Worker-ID und Token lokal in `worker.json`.

Der Tray bietet **Worker-Einstellungen öffnen**, eine Statuszeile **Status: <Zustand + Grund>** (Zustände u. a. „Bereit“, „Wird pausiert“ bei `draining`, „Wird gestoppt“ bei `stopping`, „Gestoppt“) und **Beenden**. Tooltip und Statuszeile zeigen keine Serveradresse. Menübefehl und Hinweise blockieren das Tray nicht; ein Hinweis bleibt 30 Sekunden sichtbar. Beenden stoppt die Laufzeit spätestens nach 15 Sekunden. Bei einer Dev-Abweisung zeigt das Tray **Anmeldung beim Server fehlgeschlagen: {detail}**; die Wiederholungen halten den Hinweis sichtbar, gespeicherte Anmeldedaten bleiben erhalten.

Zusatzprogramme werden beim Start und danach alle zehn Minuten abgeglichen. Der Client prüft Dateien mit SHA-256 und legt sie unter `%LOCALAPPDATA%\MarathonWorker\tools\<name>\<version>\` ab. Module greifen über `ModuleJob.tool(name)` darauf zu; für den Server-Worker steht `--tools-dir` zur Verfügung.

Der Client kann ein `client_update`-Angebot entgegennehmen, Prüfsummen prüfen, laufende Jobs auslaufen lassen und sich für den Neustart mit Code 10 beenden. Der Starter bestätigt den Start der neuen Laufzeit nach erfolgreicher Anmeldung; bei Fehlschlag verwendet er die vorherige Version. Nach einem Server-Update bietet der Server eine passende, neuere Client-Version über `client_update` an (siehe [dev-prod.md](dev-prod.md)).

## Lokale Worker-Steuerung ohne Marathon-Login

Der Client fordert mit `POST /api/v1/worker/control-link` einen einmaligen Link mit 60 Sekunden Gültigkeit an. Der Link wird über `POST /api/v1/worker-control/exchange` gegen eine Worker-Steuerungs-Session getauscht; Vorabrufe verbrauchen ihn nicht. Die Session ist an genau einen Worker gebunden und gilt `worker_client.control_session_hours` Stunden.

Das Cookie `marathon_worker_control` ist `HttpOnly`, `Secure` und `SameSite=Lax`. Die Session darf ausschließlich den eigenen Worker lesen, starten, pausieren (Drain) oder stoppen (sofort) und dessen Verfügbarkeitsregeln ändern. Die Oberfläche fragt den Status alle fünf Sekunden ab; Fähigkeiten sind nur lesbar. Ein nicht zugelassener Worker zeigt „Dieser Worker wartet auf Freigabe durch einen Administrator“.

## Abnahmekriterium

Nutzerkonten und Worker sind vollständig entkoppelt: Eine Person vor einem Worker kann diesen über das Tray-Icon im Browser steuern (Starten, Pause, Stopp, Positiv-Verfügbarkeit) – ganz ohne Marathon-Nutzerkonto und ohne Zugriff auf fremde Worker. Die Link- und Session-Schnittstelle ist in [worker.md](worker.md) beschrieben.
