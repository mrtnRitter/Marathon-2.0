# Zugangsdaten für Dateiserver

Release Profile & Presets (Martin: Eingabe im UI, Speicherung in der Datenbank). Bisher speichert Marathon keine Zugangsdaten für Freigaben: Server und Worker greifen mit dem Windows-Konto zu, unter dem sie laufen; Linux über eingehängte Freigaben ([path-mapping.md](path-mapping.md)).

## Grundsätze

- Zugangsdaten gehören zu einem eingetragenen **Dateiserver** (`folder_dialog.servers`, [file-dialog.md](file-dialog.md)), nicht zu einer einzelnen Freigabe: Windows erlaubt je Server und Anmeldesitzung nur ein Konto (Fehler 1219).
- Ein UNC-Pfad `\\host\…` gehört zu dem Dateiserver, dessen `address` ohne Groß-/Kleinschreibung gleich `host` ist. Andere Namen desselben Rechners (FQDN, IP) gelten als anderer Server.
- Windows (Server-Prozess, Server-Worker, Worker-Client): Anmeldung am Dateiserver (unten „Verwendung“). Linux (nur Server-Prozess und Server-Worker eines Linux-Servers): Marathon hängt die Freigaben selbst ein (unten „Linux: Einhängen“, Release Dateiserver-Zugang & Feinschliff); unter Linux sind Zugangsdaten dafür Pflicht. Andere Linux-Worker gibt es nicht; für sie bliebe die Pfadzuordnung von Hand ([path-mapping.md](path-mapping.md)).
- Passwörter liegen nur in der Datenbank (Tabelle `settings`, Schlüssel `folder_dialog.credentials`, `{address_key: {"username", "password"}}`, `address_key` = `casefold()` der Adresse), nie in `marathon.toml`, Logs, Fehlermeldungen, Live-Ereignissen, Exporten an Nutzer oder Antworten der Einstellungs-API. Backup und Datenbank-Export enthalten sie wie die übrigen Einstellungen.

## Einstellungen

- `GET /api/v1/settings` liefert je Dateiserver zusätzlich `username` (Text, leer = keine Zugangsdaten) und `has_password` (bool), nie das Passwort.
- `PUT /api/v1/settings` nimmt je Dateiserver optional `username` und `password` an: `password` fehlt oder `null` = unverändert; `""` = löschen. Leerer `username` löscht beide. Fällt ein Dateiserver weg, entfallen seine Zugangsdaten.
- Prüfung: `username` getrimmt, höchstens 256 Zeichen, Form `name`, `DOMÄNE\name` oder `name@domäne` („Dateiserver {name}: Benutzername ungültig“); `password` höchstens 256 Zeichen („Dateiserver {name}: Passwort zu lang“); Passwort ohne Benutzername: „Dateiserver {name}: Benutzername fehlt“.
- Oberfläche, Abschnitt „Dateiserver“: Tabelle „Name“, „Adresse“, „Status“ („bereit“ grün, „nicht erreichbar“ rot mit Grund als Tooltip, „wird geprüft“ grau), „Aktionen“ („Bearbeiten“, „Entfernen“) und Schaltfläche „Dateiserver hinzufügen“. Alle Dateiserver werden beim Laden und nach Änderungen im Hintergrund geprüft. Das Seitenpanel „Dateiserver hinzufügen“ bzw. „Dateiserver bearbeiten“ enthält „Name“, „Adresse“ (Platzhalter „IP oder Rechnername“), „Benutzername“ und „Passwort“ (Augen-Symbol, Platzhalter „gespeichert“, Schaltfläche „Passwort löschen“). 800 ms nach der letzten Eingabe startet die Prüfung; angezeigt wird „Erreichbar · {detail}“ (grün, Haken) bzw. „Nicht erreichbar · {detail}“ (rot, ×). „Speichern“ speichert unabhängig vom Prüfergebnis sofort. „Entfernen“ fragt „Dateiserver entfernen?“ und speichert sofort. Hilfetext: „Server, deren Freigaben der Datei-Dialog zeigt. Im Dialog erscheint nur der Name. Unter Linux braucht Marathon die Zugangsdaten, um die Freigaben einzuhängen.“

- `POST /api/v1/settings/file-servers/check` (Admins) mit `{address, username, password, stored_address}` → `{reachable, detail}`; speichert nichts. Unter Windows erfolgen Anmeldung und Auflisten der Freigaben („1 Freigabe“ bzw. „{n} Freigaben“); bei `password: null` gilt das gespeicherte Passwort nur, wenn `address` und `stored_address` übereinstimmen. Unter Linux mit Benutzername: Auflisten über `list_shares` (unten) mit demselben Text; fehlt `smbclient`, TCP-Prüfung mit „Netzwerk erreichbar · smbclient fehlt“. Unter Linux ohne Benutzername und auf anderen Systemen wird eine TCP-Verbindung zu Port 445 geprüft („Netzwerk erreichbar“). Fehler liefern `reachable: false` mit dem Grund, sonst „Rechner antwortet nicht“. Zeitlimit: 10 s; ungültige Adresse: `422` „Adresse ungültig“.

## Verwendung

- Server (Windows): `GET /api/v1/fs/entries` meldet sich vor dem Auflisten an, wenn für den Dateiserver Zugangsdaten bestehen.
- Worker-Protokoll 3, optional: In `poll` erhalten `jobs[]`, `fs[]` und `scan[]` das Feld `credentials: [{"server", "username", "password"}]` mit genau den Dateiservern der hinausgehenden UNC-Pfade dieses Eintrags (Asset-Pfade, Pfad-Einstellungen, Ordner- bzw. Scan-Pfad), an Worker mit Plattform `Windows` und an den Worker `server-worker` mit Plattform `Linux`. Für diesen enthält jeder Eintrag zusätzlich `shares: [<freigabe>, …]`: die Freigabenamen (zweiter Bestandteil der UNC-Pfade) dieses Servers in der Schreibweise der Pfade, ohne Doppel bei genau gleicher Schreibweise, in der Reihenfolge des ersten Auftretens; je Schreibweise des Servers ein eigener Eintrag (siehe „Server-Worker (Linux)“). Alte Clients ignorieren die Felder.
- Anmeldung (Brücke bzw. Server-Prozess, `marathon/common/share_login.py`): `ensure_login(server, username, password, timeout_s=30) -> None` verbindet `\\server\IPC$` über `WNetAddConnection2W` mit `CONNECT_TEMPORARY`, in einem eigenen Thread mit Zeitlimit. Ein Erfolg wird je Prozess für `(server, username, Prüfsumme des Passworts)` gemerkt; dieselbe Anmeldung erfolgt nicht erneut. Fehler:
  - 1219 (Windows ist mit diesem Server bereits unter einem anderen Konto verbunden): Marathon trennt einmal die Verbindung `\\server\IPC$` mit `WNetCancelConnection2W("\\\\server\\IPC$", 0, FALSE)` (Ergebnis ohne Bedeutung) und meldet sich erneut an, im selben Hilfsthread und innerhalb desselben Zeitlimits. Ergebnis 0: Erfolg, wird gemerkt. Wieder 1219: `ShareLoginFailed` mit `error_number = 1219` und dem Text „Anmeldung an {server} nicht möglich: Windows ist bereits mit einem anderen Konto verbunden“; nichts wird gemerkt. 1326/86 beim zweiten Versuch: wie unten. Laufwerksbuchstaben und andere Freigaben trennt Marathon nie. Die bisherige Warnung „bereits mit anderem Konto verbunden“ entfällt.
  - 1326 / 86 (falsches Konto oder Passwort): Job-Asset `error` „Anmeldung an {server} fehlgeschlagen: Benutzername oder Passwort falsch“ ohne weiteren Versuch; Ordner-Anfrage: Fehlerart `denied`.
  - Zeitlimit oder andere Fehler: `RetryableError` „Anmeldung an {server} nicht möglich: {Fehlernummer}“; Ordner- und Scan-Anfragen mit ihren bisherigen Fehlerarten.
  - Ein Stopp während der Anmeldung gibt die Wartestelle sofort frei; der Thread endet von selbst.
- Die Brücke meldet sich an, bevor sie den Modul-Host eines Assets startet, eine Ordner-Anfrage beantwortet oder einen Scan beginnt; Modul-Hosts erben die Anmeldesitzung. Die Zugangsdaten werden nicht gespeichert, nicht an den Modul-Host übergeben und nicht geloggt.
- Nach einer Änderung der Zugangsdaten verwirft der Server die Erreichbarkeitsergebnisse aller Worker für die Freigaben dieses Dateiservers.

## Abnahmekriterien

- Ein Windows-Worker unter einem Konto ohne Rechte erreicht `\\srv\media` nach Eintrag der Zugangsdaten und verarbeitet den Job; das Passwort steht in keinem Log und in keiner API-Antwort.
- Falsches Passwort: Das Asset endet mit „Anmeldung an srv fehlgeschlagen: Benutzername oder Passwort falsch“.
- Linux-Worker außer `server-worker` erhalten keine Zugangsdaten.
- Windows: Besteht zu `srv` bereits eine Verbindung mit anderem Konto, meldet sich Marathon nach dem Trennen von `\\srv\IPC$` mit den eingetragenen Zugangsdaten an; gelingt es nicht, endet die Prüfung mit „Anmeldung an srv nicht möglich: Windows ist bereits mit einem anderen Konto verbunden“ statt mit einem stillen Erfolg.
- Linux-Server: Nach Eintrag von `srv` mit Zugangsdaten zeigt der Datei-Dialog die Freigaben von `srv`, ein Backup nach `\\srv\backup` gelingt, und der Server-Worker verarbeitet einen Job auf `\\srv\media\…`, ohne dass jemand im Betriebssystem einhängt oder eine Pfadzuordnung einträgt.

## Linux: Einhängen

Release Dateiserver-Zugang & Feinschliff (Martin: nur über die Oberfläche, ohne Eingriff ins Betriebssystem). Gilt für den Server-Prozess und den Worker `server-worker` eines Linux-Servers; beide laufen als Nutzer `marathon` auf demselben Rechner und nutzen dieselben Einhängepunkte.

### Helfer (root)

- Datei `/usr/local/libexec/marathon-mount`, POSIX-`sh`, Besitz `root:root`, Rechte `0755`; schreibt nur der Installer ([prod-installer.md](prod-installer.md)), sie liegt nie unter `/opt/marathon` (dort darf `marathon` schreiben). Updates ändern sie nicht.
- `/etc/sudoers.d/marathon` (`root:root`, `0440`): genau `marathon ALL=(root) NOPASSWD: /usr/local/libexec/marathon-mount`.
- Der Helfer setzt `PATH=/usr/sbin:/usr/bin:/sbin:/bin` und `umask 077`, wertet keine Umgebungsvariablen aus und gibt nie Zugangsdaten aus.
- Gesamtlaufzeit begrenzt: Ohne erstes Argument `--inner` startet der Helfer sich selbst als `timeout -k 5 45 /bin/sh <helfer> --inner <argumente>` (stdin wird durchgereicht) und gibt dessen Exit-Code zurück; 124 oder 137 → Exit 6. So endet er auch, wenn eine Dateisystemprüfung an einem hängenden Server blockiert. Marathon kann Prozesse von root nicht selbst beenden; diese Grenze ist deshalb verbindlich.
- Aufrufe:
  - `marathon-mount mount <adresse> <freigabe>`; stdin: Zeile 1 Benutzername, Zeile 2 Passwort.
  - `marathon-mount umount <adresse>`; hängt alle Einhängepunkte unter `/mnt/marathon/<adresse>/` mit `timeout -k 2 10 umount -l` aus und entfernt leere Ordner darunter; ein Zeitlimit überspringt den Einhängepunkt; Exit 0 auch ohne Einhängepunkt.
- Prüfung vor jeder Aktion, sonst Exit 2: `<adresse>` passt auf `^[A-Za-z0-9._-]{1,253}$`; `<freigabe>` hat 1–240 Byte, enthält kein `/`, kein `\`, kein Steuerzeichen und ist nicht `.` oder `..`; Benutzername nicht leer; Benutzername und Passwort je höchstens 1024 Byte; Benutzername und Domäne ohne `,`; genau diese Argumente.
- Benutzername `DOMÄNE\name` → `username=name`, `domain=DOMÄNE`; `name@domäne` → `username=name`, `domain=domäne`; sonst nur `username`.
- `mount`: Ziel `/mnt/marathon/<adresse>/<freigabe>`. Ist es bereits eingehängt (`timeout -k 2 5 mountpoint -q`), Exit 0 ohne weitere Aktion; ein Zeitlimit dieser Prüfung ergibt Exit 6. Fehlt `mount.cifs`, Exit 3. Sonst Ordner anlegen (`/mnt/marathon` und darunter `root:root`, `0755`) und `PASSWD=<passwort> timeout -k 5 25 mount -t cifs //<adresse>/<freigabe> <ziel> -o username=<name>[,domain=<domäne>],uid=marathon,gid=marathon,file_mode=0660,dir_mode=0770,nosuid,nodev,noexec` ausführen. Das Passwort geht nur über die Umgebungsvariable `PASSWD` an `mount.cifs` (nur für root lesbar), nie als Argument und nie in eine Datei; es gibt keine Zugangsdatei.
- Exit-Codes: 0 Erfolg; 2 ungültige Eingabe; 3 `mount.cifs` fehlt; 4 Anmeldung abgelehnt (`mount error(13)`); 5 Server oder Freigabe nicht gefunden bzw. nicht erreichbar (`mount error(2)`, `(6)`, `(112)`, `(113)`, `(115)`); 6 Zeitlimit (`timeout` liefert 124); 7 sonst. Exit 1 kommt nur von `sudo` (z. B. fehlende sudoers-Regel). Auf stderr höchstens eine Zeile ohne Zugangsdaten.

### Marathon-Seite (`marathon/common/share_mount.py`)

- `mount_root = Path("/mnt/marathon")`, `helper_path = Path("/usr/local/libexec/marathon-mount")`.
- `local_share_path(server: str, share: str) -> Path` = `mount_root / server / share` (Schreibweise wie übergeben).
- `ensure_mount(server, share, username, password, timeout_s=30, stop=None) -> Path`: Ist der Einhängepunkt laut `/proc/self/mountinfo` bereits eingehängt (ohne Zugriff auf den Einhängepunkt selbst, der bei einem hängenden Server blockieren könnte), sofortige Rückgabe. Sonst `sudo -n <helper_path> mount <server> <share>` mit stdin `"{username}\n{password}\n"`; Wartestelle mit Zeitlimit und Stopp. Regeln für jeden gestarteten Prozess (Helfer und `smbclient`, eigene Prozessgruppe):
  - Stopp wird geprüft: beim Aufruf der Funktion, in jedem Durchlauf der Warteschleife und nach dem Ende des Prozesses vor der Auswertung des Exit-Codes. Gesetzt → `ShareLoginFailed(server, 995)`. Endet der Prozess erst nach der Frist → 1460.
  - Bei Stopp oder Zeitlimit erhält die Prozessgruppe `SIGTERM` (`sudo` reicht es an den Helfer weiter), nach 1 s `SIGKILL`; Fehler wie „kein Prozess“ oder „keine Berechtigung“ (Prozesse von root) werden ignoriert; Abholen höchstens 5 s ab Abbruch. Die Schonfrist von 1 s gilt auch, wenn der direkte Kindprozess früher endet.
  - Nach jedem Prozessende erhält die Prozessgruppe zusätzlich `SIGKILL` (Fehler werden ignoriert), damit kein eigener Kindprozess übrig bleibt.
  - Maßgeblich für „rechtzeitig“ ist das Ende des direkten Prozesses (`poll()`), nicht das Ende der Ausgabe. In jedem Durchlauf wird zuerst `poll()` geprüft, dann die Frist; ein Ende, das bei dieser Prüfung schon feststeht, gilt als rechtzeitig. Danach wird die restliche Ausgabe höchstens 5 s lang in Schritten von höchstens 0,05 s abgeholt, mit Stopp-Prüfung in jedem Schritt (Stopp → sofort 995). Ist die Ausgabe nach 5 s nicht vollständig (ein Prozess von root hält die Pipe), → 1460.
  - Prozesse von root begrenzt der Helfer selbst (Gesamtlaufzeit oben); das ist keine Aufgabe von `share_mount.py`.
  - Ergebnisse ohne Wartestelle (bereits eingehängt, Helfer oder `smbclient` fehlt, nicht Linux, ungültige Kodierung) entstehen ohne weitere Stopp-Prüfung; nur die Prüfung beim Aufruf gilt. Ergebnis:
  - 0 → Pfad; 4 → `ShareLoginDenied(server)`;
  - 3 → `ShareMountUnavailable(server, "cifs-utils fehlt")`; Helfer-Datei fehlt, `sudo` fehlt oder Exit 1 → `ShareMountUnavailable(server, "Einhängen nicht eingerichtet")`;
  - Zeitlimit oder 6 → `ShareLoginFailed(server, 1460)`; Stopp → `ShareLoginFailed(server, 995)`; 5 → `ShareLoginFailed(server, 53)`; 2 → `ShareLoginFailed(server, 87)`; sonst `ShareLoginFailed(server, <exit-code>)`.
- `ShareMountUnavailable(ShareLoginFailed)`: `error_number = 50`, Text „Einhängen nicht möglich: {grund}“.
- `release_mounts(server, timeout_s=30) -> None`: `sudo -n <helper_path> umount <server>`; Fehler nur als Warnung im Log (ohne Zugangsdaten), nie als Ausnahme.
- `list_shares(server, username, password, timeout_s=10, stop=None) -> list[str]`: `smbclient -L //<server> -g -A <datei>` mit einer temporären Datei (`0600`, Inhalt `username = …`, `password = …`, ggf. `domain = …`, Aufteilung wie beim Helfer), die in jedem Fall gelöscht wird. Ergebnis: Namen der Zeilen `Disk|<name>|…` ohne Namen mit `$` am Ende, nach `casefold()` sortiert. `smbclient` fehlt → `ShareMountUnavailable(server, "smbclient fehlt")`; Ausgabe mit `NT_STATUS_LOGON_FAILURE` oder `NT_STATUS_ACCESS_DENIED` → `ShareLoginDenied(server)`; Zeitlimit → `ShareLoginFailed(server, 1460)`; Stopp → `ShareLoginFailed(server, 995)`; sonst Exit ≠ 0 → `ShareLoginFailed(server, 53)`.
- Alle Funktionen sind nur unter Linux wirksam; auf anderen Systemen löst `ensure_mount` bzw. `list_shares` `ShareMountUnavailable(server, "nur unter Linux")` aus und `release_mounts` tut nichts.

### Server-Prozess (`marathon/server/share_access.py`)

- `server_share_path(engine, path: str, timeout_s=30, stop=None) -> str`: Pfade ohne UNC-Form unverändert.
  - Windows: Für einen eingetragenen Dateiserver mit Zugangsdaten zuerst `ensure_login`; Rückgabe unverändert.
  - Linux: UNC eines nicht eingetragenen Servers → `ShareMountUnavailable(server, "Dateiserver nicht eingetragen")`; ohne Zugangsdaten → `ShareMountUnavailable(server, "Zugangsdaten fehlen")`; sonst `ensure_mount` und Rückgabe `local_share_path(…)` + Rest des Pfads mit `/`.
- Nutzer: Datei-Dialog (`GET /api/v1/fs/entries`, [file-dialog.md](file-dialog.md)), Prüfung „Dateiserver“ (oben), Backup-Ordner, Backup schreiben und Backup einspielen ([backup.md](backup.md)). Pfade in Datenbank, Antworten und Oberfläche bleiben UNC.
- Ändern sich die Zugangsdaten eines Dateiservers oder fällt er weg, ruft der Server unter Linux in einem eigenen Thread `release_server_mounts(<adresse>)` auf: `release_mounts` für die eingetragene Adresse und für jede andere Schreibweise `<x>`, die laut `/proc/self/mountinfo` als `/mnt/marathon/<x>/…` eingehängt ist (`<x>.casefold()` = Adresse in `casefold()`). Die Antwort von `PUT /api/v1/settings` wartet nicht darauf. Der nächste Zugriff hängt mit den neuen Daten ein.

### Server-Worker (Linux)

- Pfadzuordnung automatisch ([path-mapping.md](path-mapping.md), „Automatische Zuordnung“): `\\<adresse>\<freigabe>\…` → `/mnt/marathon/<adresse>/<freigabe>/…`.
- `credentials[]` für diesen Worker: ein Eintrag je Schreibweise des Servers in den UNC-Pfaden (`server` wie im Pfad geschrieben, Zugangsdaten über `casefold()`), `shares` in der Schreibweise der Pfade, genau dedupliziert, in der Reihenfolge des ersten Auftretens. So stimmen Einhängepunkt und automatische Zuordnung überein; Linux unterscheidet Groß- und Kleinschreibung. Andere Worker erhalten weiterhin einen Eintrag je eingetragenem Server ohne `shares`.
- Vor Job, Ordner-Anfrage und Scan hängt die Brücke jede Freigabe aus `credentials[].shares` mit `ensure_mount` ein (anstelle von `ensure_login`); Fehler wie unter Windows: `ShareLoginDenied` → Fehler ohne weiteren Versuch, `ShareLoginFailed` (auch `ShareMountUnavailable`) → `RetryableError` bzw. bisherige Fehlerarten. Die Zugangsdaten werden nicht gespeichert, nicht an den Modul-Host übergeben und nicht geloggt.
