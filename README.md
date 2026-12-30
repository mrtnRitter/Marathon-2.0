# Marathon 2.0

<!--
README-Schema (verbindlich, Regeln in AGENTS.md, Abschnitt „README pflegen“):
- Feste Reihenfolge der ##-Abschnitte: Inhaltsverzeichnis, Überblick, Installation, Hinweise zur Verwendung, Anmeldung und Nutzer, Workflows, Worker, Module, Einstellungen, Konfiguration, HTTPS und Zertifikate, Updates, Konsolenbefehle, Entwicklung.
- Das Inhaltsverzeichnis verlinkt jede ##- und ###-Überschrift; neue oder umbenannte Überschriften dort nachtragen.
- Jeder ##- und ###-Abschnitt endet mit der Zeile „[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)“.
- Nur der heutige Stand: keine Releases, Altwerte, Migrationen, Vorgeschichte oder Begründungen.
- Keine Bezüge zur realen Umgebung (Rechner-, Personen-, Firmen- oder Kundennamen, echte Domains, Adressen, IP-Adressen); Beispiele sind ausgedacht.
- Neues in den passenden bestehenden Abschnitt einordnen; Abschnitte nicht umbauen, zusammenlegen oder neu anlegen.
-->

Workflow-Engine als Webanwendung (im Code `marathon`, Version 2.0.0).

## Inhaltsverzeichnis

- [Überblick](#überblick)
  - [Dev und Prod](#dev-und-prod)
- [Installation](#installation)
  - [Voraussetzungen](#voraussetzungen)
  - [Dev einrichten](#dev-einrichten)
  - [Dev starten](#dev-starten)
  - [Prod einrichten](#prod-einrichten)
  - [Stammzertifikat auf weiteren Rechnern](#stammzertifikat-auf-weiteren-rechnern)
  - [Ersteinrichtung](#ersteinrichtung)
  - [Mailversand einrichten](#mailversand-einrichten)
  - [Worker einrichten](#worker-einrichten)
- [Hinweise zur Verwendung](#hinweise-zur-verwendung)
- [Anmeldung und Nutzer](#anmeldung-und-nutzer)
  - [Anmeldung](#anmeldung)
  - [Nutzer und Rollen](#nutzer-und-rollen)
  - [Test-Dummy](#test-dummy)
- [Workflows](#workflows)
  - [Teilen und Besitz](#teilen-und-besitz)
  - [Workflow-Liste und Workflow-Ansicht](#workflow-liste-und-workflow-ansicht)
  - [Starten, Pausieren, Abbrechen](#starten-pausieren-abbrechen)
  - [Workflow ändern](#workflow-ändern)
  - [Workflows mit fehlerhaften Einstellungen](#workflows-mit-fehlerhaften-einstellungen)
  - [Assets](#assets)
  - [Papierkorb](#papierkorb)
- [Worker](#worker)
  - [Zuteilung](#zuteilung)
  - [Worker-Seite](#worker-seite)
  - [Freigaben und Pfadzuordnung](#freigaben-und-pfadzuordnung)
  - [Tray-Symbol](#tray-symbol)
  - [Steuerung am Rechner](#steuerung-am-rechner)
  - [Verfügbarkeitsregeln](#verfügbarkeitsregeln)
  - [Zusatzprogramme](#zusatzprogramme)
- [Module](#module)
  - [Presets und Varianten](#presets-und-varianten)
  - [Muster](#muster)
  - [Fortschritt im Modus „Überwachen“](#fortschritt-im-modus-überwachen)
  - [Watchfolder](#watchfolder)
  - [Warten](#warten)
  - [Kopieren](#kopieren)
  - [Verschieben](#verschieben)
  - [Umbenennen](#umbenennen)
  - [Metadaten setzen](#metadaten-setzen)
  - [Transcode](#transcode)
  - [Analyse](#analyse)
  - [Sammelpunkt](#sammelpunkt)
  - [Löschen](#löschen)
  - [Prioliste](#prioliste)
  - [Beispielablauf](#beispielablauf)
- [Einstellungen](#einstellungen)
  - [Einstellungsseite](#einstellungsseite)
  - [Backup](#backup)
- [Konfiguration](#konfiguration)
- [HTTPS und Zertifikate](#https-und-zertifikate)
- [Updates](#updates)
  - [Update-Paket bauen](#update-paket-bauen)
  - [Update einspielen](#update-einspielen)
  - [Worker-Client aktualisieren](#worker-client-aktualisieren)
- [Konsolenbefehle](#konsolenbefehle)
  - [Dev](#dev)
  - [Prod unter Windows](#prod-unter-windows)
  - [Prod unter Linux](#prod-unter-linux)
- [Entwicklung](#entwicklung)
  - [Live-Vorschau](#live-vorschau)
  - [Tests](#tests)
  - [Datenbank zurücksetzen](#datenbank-zurücksetzen)
  - [Projektstruktur](#projektstruktur)

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

## Überblick

- Die Oberfläche liest und speichert alle Inhalte in einer lokalen PostgreSQL-Datenbank. Alle Ansichten aktualisieren sich über einen Live-Kanal in Echtzeit; ist der Server nicht erreichbar, sperrt der Hinweis „Keine Verbindung zum Marathon-Server“ die Oberfläche, bis die Verbindung zurück ist.
- Workflows lassen sich anlegen, ändern, duplizieren, im Node-Editor bearbeiten, speichern und in den Papierkorb verschieben (siehe [Workflows](#workflows)).
- Workflows lassen sich in der Workflow-Übersicht, auf dem Dashboard und auf ihrer Detailseite starten, pausieren und stoppen sowie zeitgesteuert laufen lassen (alle X Minuten, Stunden, Tage, Wochen oder Monate).
- Assets lassen sich erneut verarbeiten, auch in einem anderen Workflow. Reports lassen sich als CSV herunterladen.
- Die Palette umfasst Watchfolder, Warten, Kopieren, Verschieben, Umbenennen, Metadaten setzen, Transcode, Analyse, Sammelpunkt, Löschen und Prioliste. Auf der Seite „Module“ verwalten Admins und Nutzer Presets und Profile je Baustein (siehe [Module](#module)).
- Gestartete Workflows verarbeiten ihre Assets: Die Engine teilt Jobs an Worker zu. Der Server bringt einen eigenen Server-Worker mit; Windows-Rechner arbeiten über den Worker-Client als weitere Worker mit (siehe [Worker](#worker)).
- Worker lassen sich starten, auf „Keine neuen Jobs“ setzen (laufende Jobs laufen zu Ende) und mit „Jobs abbrechen“ sofort stoppen; ihre Fähigkeiten stehen in einer Rangliste. Der Worker-Client wird auf der Worker-Seite heruntergeladen, installiert sich selbst und wird ohne Marathon-Anmeldung über das Tray-Symbol eingestellt.
- Im Modus „Überwachen“ zeigt der Modul-Kopf den Fortschritt und per Klick Tempo, Restzeit oder Prozent.
- Die Einstellungsseite speichert in die Datenbank (siehe [Einstellungen](#einstellungen)).
- Über den Katzenkopf unten links lässt sich ein Bug-Report mit Betreff und drei Fragen senden. Er geht per E-Mail an alle Admins und an die beim Konto „Server“ hinterlegte Adresse; Name und E-Mail-Adresse des Absenders stehen in der Mail. Voraussetzung ist ein eingerichteter Mailversand (siehe [Mailversand einrichten](#mailversand-einrichten)) und mindestens ein Empfänger; fehlt etwas davon, nennt das Formular den Grund. Schaltflächen ohne echte Funktion zeigen den Hinweis „Noch nicht verfügbar“.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Dev und Prod

- **Dev** läuft aus dem Repo mit `build.py` und `run.py`. Dort entstehen der Prod-Installer und die Update-Pakete. Nur Dev zeigt den Banner **Dev-Server**. Dev weist Worker-Clients ab; dort arbeitet nur der eingebaute Server-Worker.
- **Prod** wird mit dem in Dev gebauten Installer unter Windows oder Linux eingerichtet und über Update-Pakete aktualisiert. Worker-Clients arbeiten nur mit Prod.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

## Installation

### Voraussetzungen

- **Python 3.11.4 oder neuer**
  - Windows: Installer von https://www.python.org, dabei „Add python.exe to PATH“ aktivieren.
  - Linux: Pakete `python3` und `python3-venv`.
- Windows oder Linux, jeweils 64 Bit (x64). Prod unter Linux braucht x86_64-Linux mit systemd.
- Internetzugang **nur beim Einrichten**. Zur Laufzeit wird nichts nachgeladen.

Alles Weitere (Python-Pakete, Node.js, PostgreSQL, Caddy, UI-Bibliotheken, Schrift) installiert `build.py` lokal in den Projektordner. Es wird nichts global installiert.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Dev einrichten

Im Projektordner ausführen:

```bash
python build.py      # Windows (alternativ: py build.py)
python3 build.py     # Linux
```

`build.py` erledigt:

1. Lokale Python-Umgebung `.venv` anlegen und `requirements/server.txt` installieren.
2. Node.js (feste Version, Prüfsumme wird kontrolliert) nach `.tools/node` laden.
3. PostgreSQL 18.6 (feste Version, Prüfsumme wird kontrolliert) nach `.tools/postgres` laden.
4. Caddy 2.11.9 (feste Version, Prüfsumme wird kontrolliert) nach `.tools/caddy` laden – der mitgelieferte HTTPS-Proxy.
5. Datenbank-Ordner `.data/postgres` anlegen. Das Passwort wird zufällig erzeugt und liegt in `.data/postgres.pass`.
6. UI-Bibliotheken aus `ui/package-lock.json` nach `ui/node_modules` installieren.
7. Die Oberfläche bauen; das Ergebnis liegt in `marathon/server/static`.
8. Nur unter Windows: den Worker-Client bauen; das Ergebnis liegt in `.data/client` (siehe [Worker-Client bauen und signieren](#worker-client-bauen-und-signieren)). Unter Linux wird der Schritt übersprungen.

Bereits erledigte Schritte werden übersprungen. `build.py` erneut ausführen nach jedem `git pull` und nach Änderungen am UI-Code.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Dev starten

```bash
python run.py
```

`run.py` startet die Datenbank, bringt sie auf den neuesten Stand und startet den Server mit dem mitgelieferten HTTPS-Proxy. Beenden mit `stop` und Enter (Strg+C geht als Notfall-Abbruch); danach werden auch Proxy und Datenbank gestoppt. Neustart mit `restart` und Enter: Server beendet sich sauber und startet neu, die Datenbank läuft weiter.

1. **Öffentliche Adresse festlegen:** Marathon ist unter seiner öffentlichen Adresse erreichbar, z. B. https://workstation-07. Den Startwert liefert `[proxy] public_url` (Standard `https://localhost`, siehe [Konfiguration](#konfiguration)); danach wird sie unter **Einstellungen → Proxy & HTTPS** geändert und gilt nach einem Neustart des Servers.
2. **Stammzertifikat importieren:** Beim ersten Start einmal das Stammzertifikat importieren (Server läuft dabei weiter, in einem zweiten Fenster):

   ```bash
   python run.py --trust
   ```

   Danach den Browser neu starten.
3. **Oberfläche öffnen:** die öffentliche Adresse im Browser aufrufen. Von anderen Rechnern ist Marathon nur über HTTPS erreichbar; Port 80 ist zu, daher immer mit `https://` aufrufen.

**Rettungszugang:** Auf dem Server-Rechner selbst bleibt http://127.0.0.1:8080 direkt erreichbar, z. B. wenn eine falsche öffentliche Adresse eingetragen wurde.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Prod einrichten

Ablauf:

1. Den Prod-Installer in Dev bauen (siehe unten).
2. Prod unter Windows oder Linux einrichten. Als öffentliche Adresse den festen Dienstnamen angeben (z. B. `https://marathon.example.com`), nie den Rechnernamen: Nur so finden die Worker-Clients Prod nach einem Rechnerwechsel wieder.
3. In Dev `app_version` erhöhen, committen und das Update-Paket bauen (siehe [Update-Paket bauen](#update-paket-bauen)).
4. Das Paket in Prod einspielen (siehe [Update einspielen](#update-einspielen)).

#### Installer in Dev bauen

Führe die Schritte in Dev in dieser Reihenfolge aus:

1. `python build.py --package-key` – den ausgegebenen öffentlichen Schlüssel beim Einrichten in Prod eingeben.
2. Die Änderungen committen.
3. `python build.py --prod-installer`.

Die Dateien liegen unter `.data/packages/out/`:

- `marathon-prod-<version>-linux-x64.run` – wird immer gebaut.
- `MarathonServer-Setup-<version>.exe` – wird nur unter Windows gebaut. Auf anderen Systemen erscheint „Windows-Installer nur unter Windows, übersprungen“.

#### Windows

Starte `MarathonServer-Setup-<version>.exe` in einer Konsole. Der Installer braucht keine Admin-Rechte. Er fragt nacheinander:

1. `Installationsordner [C:\Marathon]:` – leer lassen für den Standardordner.
2. `Öffentliche Adresse (z. B. https://marathon.firma.de):`
3. `Update-Schlüssel aus Dev (python build.py --package-key):`
4. Die Werte prüfen und mit `Installation starten? [j/N]` bestätigen. Nur `j` oder `ja` (Groß-/Kleinschreibung egal) startet; sonst wird abgebrochen.

Nach der Einrichtung startet der Tray sofort und danach bei jeder Anmeldung des Windows-Benutzers. Bedienung über Tray-Menü und `marathon.cmd` siehe [Prod unter Windows](#prod-unter-windows).

Der Installer ändert keine Firewall-Regeln. Windows fragt nach einer Freigabe für Caddy; dafür sind Admin-Rechte nötig. Gib den in `public_url` verwendeten Port frei (Standard: 443).

#### Linux

Starte den Installer als root:

```bash
sudo sh marathon-prod-<version>-linux-x64.run
```

Der Installer fragt nach `Öffentliche Adresse (z. B. https://marathon.firma.de):` und `Update-Schlüssel aus Dev (python build.py --package-key):`; danach prüfst Du die Zusammenfassung und bestätigst mit `Installation starten? [j/N]`. Nur `j` oder `ja` (Groß-/Kleinschreibung egal) startet die Einrichtung.

Für Dateiserver richtet der Installer `/usr/local/libexec/marathon-mount` und `/etc/sudoers.d/marathon` ein. Er installiert bei Bedarf `cifs-utils` und `smbclient` über apt, dnf oder zypper; unter Fedora, RHEL und SUSE heißt das zweite Paket `samba-client`. Sind die Pakete etwa ohne Internet nicht verfügbar, erscheint am Ende ein Hinweis. Installiere die fehlenden Pakete anschließend nach; dann sind die Freigaben erreichbar.

Bedienung mit `sudo marathon …` siehe [Prod unter Linux](#prod-unter-linux).

Der Installer ändert keine Firewall-Regeln. Gib den in `public_url` verwendeten Port frei (Standard: 443).

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Stammzertifikat auf weiteren Rechnern

Das Stammzertifikat des mitgelieferten Proxys liegt unter `.cert/caddy/pki/authorities/local/root.crt` (entsteht beim ersten Start, gilt 10 Jahre); `root-ca` gibt es aus (`python run.py root-ca`, `marathon.cmd root-ca` bzw. `sudo marathon root-ca`). Jeder Rechner, der Marathon im Browser öffnet oder als Worker arbeitet, muss es einmal importieren:

- Server-Rechner: `python run.py --trust`.
- Rechner mit Worker-Client: übernimmt die Installation des Clients (siehe [Worker-Client installieren](#worker-client-installieren)).
- Andere Windows-Rechner: Datei kopieren, Doppelklick → „Zertifikat installieren“ → „Aktueller Benutzer“ → „Alle Zertifikate in folgendem Speicher speichern“ → „Vertrauenswürdige Stammzertifizierungsstellen“. Danach den Browser neu starten.
- Linux: nach `/usr/local/share/ca-certificates/marathon.crt` kopieren und `update-ca-certificates` ausführen.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Ersteinrichtung

1. **Admin-Code holen:** Während `python run.py` läuft, auf dem Server-Rechner `admin-code` und Enter eingeben oder `python run.py admin-code` ausführen (ohne Adresse; der Einzelbefehl startet die Datenbank bei Bedarf und stoppt sie danach wieder). In Prod: „Admin-Code anzeigen“ im Tray-Menü, `marathon.cmd admin-code` bzw. `sudo marathon admin-code`. Ausgegeben wird `Admin-Code: <code> (gültig 15 Minuten) – anmelden unter https://marathon.example/login?admin-code`; die Adresse stammt aus **Einstellungen → Proxy & HTTPS → Öffentliche Adresse**.
2. **Anmelden:** Die vollständige Adresse aus der Ausgabe öffnen und den Code dort im Feld „Admin-Code“ eingeben. Nur unter dieser Adresse erscheint das Feld; das Konto „Server“ ist auch ohne eingerichteten Mailversand erreichbar.
3. **Mailversand einrichten:** unter **Einstellungen → Mailversand** (siehe [Mailversand einrichten](#mailversand-einrichten)).
4. **Erlaubte Domains eintragen:** unter **Einstellungen → Anmeldung**. Erlaubte E-Mail-Domains starten leer und werden nur dort gepflegt.
5. **Eigenes Konto anlegen:** das eigene Konto per E-Mail registrieren und auf der Seite „Nutzer“ zum Admin machen.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Mailversand einrichten

Admins richten den Versand von Anmelde-Mails unter **Einstellungen → Mailversand** ein. Oben steht „Versandart“: „SMTP“ oder „Microsoft 365“. Die SMTP-Einstellungen bleiben beim Wechsel gespeichert.

#### SMTP

Die Felder heißen „SMTP-Server“, „Port“, „Benutzername“, „Verschlüsselung“, „Absenderadresse“, „Absendername“ und „Passwort“.

- „Verschlüsselung“ bietet „Keine“, „STARTTLS“ und „SSL/TLS“. Standard ist STARTTLS mit Port 587; SSL/TLS wird üblicherweise mit Port 465 verwendet.
- Ein leerer „SMTP-Server“ schaltet den Mailversand aus. Die SMTP-Einstellungen werden in der Datenbank gespeichert; das Passwort liegt ausschließlich in `.data/smtp.pass`, nicht im Repo. Ein leeres Passwortfeld lässt ein bereits gespeichertes Passwort unverändert.
- Mit eingetragenem Benutzernamen lässt sich nur speichern, wenn ein Passwort eingegeben oder bereits gespeichert ist. Ohne Passwort erscheint „Mailversand: Passwort fehlt für den Benutzernamen“.
- Änderungen gelten ohne Neustart. Das gesamte Senden hat ein Zeitlimit von 10 Sekunden („Zeitlimit von 10 s überschritten“).

#### Microsoft 365 mit Dienstpostfach

Versand per SMTP mit Anmeldung per Passwort:

- SMTP-Server: `smtp.office365.com`
- Port: `587`
- Benutzername: `marathon@example.com`
- Verschlüsselung: `STARTTLS`
- Absenderadresse: `marathon@example.com`
- Absendername: `Marathon`
- Passwort: Passwort des Dienstpostfachs

Voraussetzung: Für das Postfach ist „Authentifiziertes SMTP“ eingeschaltet. Microsoft schaltet die SMTP-Anmeldung mit Passwort ab Ende Januar 2027 standardmäßig ab (Admins können sie vorerst wieder einschalten); dauerhaft die Versandart „Microsoft 365“ nutzen.

#### Direct Send

Versand per SMTP an Microsoft 365 ohne Anmeldung, nur an Adressen der eigenen Domains:

- SMTP-Server: `example-com.mail.protection.outlook.com`
- Port: `25`
- Benutzername: leer
- Verschlüsselung: `STARTTLS`
- Absenderadresse: `marathon@example.com`
- Absendername: `Marathon`

Voraussetzung: Der Server erreicht Port 25 nach außen, Direct Send ist im Tenant nicht gesperrt, und die öffentliche IP-Adresse des Standorts steht im SPF-Eintrag der Domain (sonst landen die Mails im Junk-Ordner).

#### Versandart „Microsoft 365“

Anmeldung per Popup, Versand über Microsoft Graph.

Einmalig im Microsoft Entra Admin Center (Admin des Tenants):

1. **App-Registrierungen → Neue Registrierung:** Name `Marathon`, „Nur Konten in diesem Organisationsverzeichnis“, Umleitungs-URI Plattform „Web“ = die „Rückleitungsadresse“ aus Marathon (`<öffentliche Adresse>/api/v1/settings/microsoft365/callback`; „Kopieren“ darunter legt sie in die Zwischenablage).
2. **API-Berechtigungen:** Microsoft Graph → Delegierte Berechtigungen → `Mail.Send` (dazu `openid`, `email`, `offline_access`). Verlangt das Popup später eine Admin-Zustimmung, hier „Administratorzustimmung erteilen“.
3. **Übersicht:** „Verzeichnis-ID (Mandant)“ = Tenant-ID, „Anwendungs-ID (Client)“ = Client-ID.

In Marathon:

- „Versandart“ = Microsoft 365 wählen, Tenant-ID (ID oder Domain, z. B. `example.onmicrosoft.com`) und Client-ID eintragen und speichern. Unter „Zertifikat“ „Zertifikat erzeugen“ wählen, eine Laufzeit von 1, 2 oder 3 Jahren wählen, „OK“ und danach beim Zertifikat „Herunterladen“.
- Die heruntergeladene `.cer`-Datei in Entra unter **Zertifikate & Geheimnisse → Zertifikate → Zertifikat hochladen** hochladen und den Fingerabdruck mit dem in Marathon angezeigten vergleichen.
- „Mit Microsoft 365 verbinden“ verwendet die gespeicherten Einstellungen und öffnet ein Popup: mit dem Dienstpostfach (z. B. `marathon@example.com`) anmelden, MFA bestätigen, Zugriff zulassen. Danach steht dort „Verbunden als marathon@example.com“.
- Absender ist das verbundene Postfach mit seinem Anzeigenamen aus Microsoft 365. Gesendete Mails landen nicht in „Gesendete Elemente“.
- Marathon erneuert die Anmeldung selbst (5 Minuten nach dem Start, dann täglich). Ab 30 Tagen vor dem Ablauf erscheint oben für alle angemeldeten Nutzer ein Banner; nach dem Ablauf erscheint ein Fehlerhinweis.
- Zur Erneuerung erneut „Zertifikat erzeugen“ und „OK“, beim neuen Zertifikat „Herunterladen“, die `.cer`-Datei in Entra hochladen und in Marathon „Aktivieren“. Danach das alte Zertifikat in Entra löschen. Neu verbinden ist nicht nötig.
- „Löschen“ entfernt ein Zertifikat nur aus Marathon, nicht aus Entra. Ohne aktives Zertifikat funktioniert der Versand über Microsoft 365 nicht, und es erscheint kein Banner.
- Zertifikate und Anmeldung liegen nur in `.data/microsoft365.json` (im Backup enthalten), nicht im Repo. „Trennen“ entfernt die Anmeldung, die Zertifikate bleiben.
- Voraussetzung: Das Postfach hat eine Exchange-Online-Lizenz; der Server erreicht `login.microsoftonline.com` und `graph.microsoft.com` über Port 443.

#### Testmail

- „Testmail senden“ schickt mit den gespeicherten Einstellungen eine Testmail an die Adresse unter „Testmail an“. Die Adresse wird nicht gespeichert; nach dem Versand ist das Feld wieder leer.
- Per Konsole: `python run.py mail-test <adresse>`. Der Befehl startet die Datenbank bei Bedarf und stoppt sie danach wieder, wenn er sie selbst gestartet hat.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Worker einrichten

#### Server-Worker

Der Server-Worker startet mit dem Server (`[server_worker] enabled = true`, Standard) und ist ab Werk gestartet. Die Fähigkeiten des Server-Workers pflegt ein Admin auf der Worker-Seite. Neue Bausteine, die der Server-Worker ausführen kann, hängt der Katalogabgleich hinten an seine Fähigkeiten an (letzte Wahl); vom Admin entfernte Bausteine bleiben entfernt. Details siehe [Zuteilung](#zuteilung).

#### Zusatzprogramme ablegen

Fachprogramme wie ffmpeg legt ein Admin auf dem Server ab; Worker-Clients erhalten sie von dort automatisch (siehe [Zusatzprogramme](#zusatzprogramme)).

- Je Programm einen Ordner `.data/client-tools/<name>/` anlegen und die Dateien hineinlegen, z. B. `.data/client-tools/ffmpeg/bin/ffmpeg.exe`.
- Transcode braucht `ffmpeg` und `ffprobe` als Zusatzprogramm `ffmpeg` unter `.data/client-tools/ffmpeg/`.

#### Worker-Client bauen und signieren

- `python build.py --client` (nur unter Windows) baut den allgemeinen Worker-Client ohne Serverdaten nach `.data/client/MarathonWorker.exe` und veröffentlicht die Laufzeit unter `.data/client-tools/marathon-runtime/`. Serverdaten werden erst beim Download ergänzt.
- Signieren: In `config/marathon.toml` unter `[client_build] sign_command` den Signierbefehl als Liste eintragen, `{file}` steht für die Exe. Beispiel mit Azure Artifact Signing:

  ```toml
  [client_build]
  sign_command = ["signtool", "sign", "/v", "/fd", "SHA256", "/tr", "http://timestamp.acs.microsoft.com", "/td", "SHA256", "/dlib", "C:\\Tools\\Azure.CodeSigning.Dlib.dll", "/dmdf", "C:\\Tools\\metadata.json", "{file}"]
  ```

  Ist die Liste leer, bleibt die Exe unsigniert und Windows zeigt beim Start eine Warnung.
- Die Client-Pakete stehen in `requirements/client.txt` und `requirements/client-build.txt`; `build.py` installiert sie in `.build/client-venv`.
- Prod erhält den Worker-Client über ein unter Windows gebautes Update-Paket (siehe [Update-Paket bauen](#update-paket-bauen)).

#### Worker-Client installieren

Der Worker-Client macht einen Windows-Rechner zum Worker. Er ist eine einzelne Exe, läuft im Benutzerkontext mit Tray-Symbol und baut nur ausgehende Verbindungen zum Server auf. Er braucht weder einen Marathon-Nutzer noch Adminrechte. Der Server schreibt beim Download seine Adresse und sein Stammzertifikat in die Datei.

1. Die Download-Seite unter `https://<Marathon-Adresse>/download` öffnen und „Client herunterladen“ wählen; die Datei heißt `MarathonWorker-Setup.exe`.
2. Die Datei auf dem Worker-Rechner starten und die Frage „Marathon-Worker auf diesem Rechner installieren?“ bestätigen.
3. Der Client installiert sich nach `%LOCALAPPDATA%\MarathonWorker`, trägt sich in den Windows-Autostart ein, erscheint unter „Apps“ als „Marathon-Worker“, fragt bei mitgeliefertem Stammzertifikat nach dessen Import in den Zertifikatsspeicher des Benutzers und startet.
4. Beim ersten Start meldet er sich beim Server an und erscheint auf der Worker-Seite als „gestoppt“. Ein Admin wählt „Zulassen“, trägt Fähigkeiten ein und wählt „Starten“. Neue Worker-Clients starten mit leerer Fähigkeiten-Liste und bekommen erst Jobs, wenn ein Admin Fähigkeiten einträgt.

Der Client läuft je Benutzer nur einmal. Ein bereits laufender Client muss vor einer erneuten Installation oder Deinstallation über „Beenden“ im Tray-Menü geschlossen werden. Eine Neuinstallation ersetzt den vorherigen Client-Stand vollständig.

#### Worker-Client deinstallieren

Unter Windows „Apps“ → „Marathon-Worker“ → „Deinstallieren“. Das entfernt `%LOCALAPPDATA%\MarathonWorker` vollständig, einschließlich Programm, lokaler Anmeldung, Autostart-Eintrag und Eintrag unter „Apps“. Beim Deinstallieren kannst Du auch das importierte Stammzertifikat entfernen. Auf der Worker-Seite entfernt ein Admin den Worker anschließend mit „Entfernen“.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

## Hinweise zur Verwendung

- **Nur über HTTPS:** Marathon immer mit `https://` und der öffentlichen Adresse aufrufen; Port 80 ist zu. Auf dem Server-Rechner bleibt http://127.0.0.1:8080 als Rettungszugang (siehe [Dev starten](#dev-starten)).
- **Öffentliche Adresse:** in Prod immer der feste Dienstname, nie der Rechnername; für einen Rechnerwechsel muss er erhalten bleiben und auf den neuen Rechner zeigen. Änderungen unter „Proxy & HTTPS“ gelten erst nach einem Neustart des Servers (siehe [Einstellungsseite](#einstellungsseite)).
- **Dev und Worker-Clients:** Dev nimmt keine Worker-Clients an. „Dieser Rechner“ bleibt dort im Datei-Dialog sichtbar, kann aber keine Laufwerke auflisten; die lokale Erkennung und Laufwerksliste sind nur in Prod nutzbar (siehe [Dev und Prod](#dev-und-prod)).
- **Neue Worker-Clients:** melden sich „gestoppt“ und mit leerer Fähigkeiten-Liste an. Jobs bekommen sie erst nach „Zulassen“, eingetragenen Fähigkeiten und „Starten“ (siehe [Worker-Client installieren](#worker-client-installieren)).
- **Pfade:** gelten aus Sicht des Workers. Assets aus einem lokalen Watchfolder bleiben auf ihrem Rechner, bis ein Modul die Datei auf einen Netzpfad schreibt (siehe [Module](#module)).
- **Fehlerhafte Einstellungen:** Ein Workflow mit fehlenden oder ungültigen Moduleinstellungen lässt sich speichern, aber nicht starten; erkennbar am gelben Ausrufezeichen (siehe [Workflows mit fehlerhaften Einstellungen](#workflows-mit-fehlerhaften-einstellungen)).
- **Ungespeicherte Änderungen:** Solange es sie gibt, ist „Starten“ gesperrt („Erst speichern oder verwerfen“).
- **Bearbeitungssperre:** Wer bearbeitet, sperrt den Workflow für andere. Hebt ein Admin die Sperre auf, gehen die nicht gespeicherten Änderungen des Bearbeiters verloren (siehe [Teilen und Besitz](#teilen-und-besitz)).
- **Watchfolder:** übernimmt jede Datei je Pfad einmal; eine unter gleichem Namen ersetzte Datei wird nicht erneut übernommen, eine Datei zu einem gelöschten Asset dagegen schon. Ordner mit mehr als 100.000 Dateien werden nicht gescannt (siehe [Watchfolder](#watchfolder)).
- **Konten zum Testen:** Das Konto „Server“ meldet sich unter der ausgegebenen Adresse `/login?admin-code` an. Die Nutzersicht testest Du mit dem Test-Dummy unter `/login?test-dummy`, am besten in einem privaten Browserfenster (siehe [Test-Dummy](#test-dummy)).
- **Updates:** Server und Worker-Client immer gemeinsam aktualisieren (siehe [Updates](#updates)).
- **Backup-Passwort:** Das Backup enthält Passwörter und Schlüssel; ein Backup-Passwort wird dringend empfohlen (siehe [Backup](#backup)).
- **Noch ohne Funktion:** „Version ausrollen“ auf der Worker-Seite und „Bearbeiten“ im Drei-Punkte-Menü der Prioliste sind noch nicht verfügbar.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

## Anmeldung und Nutzer

### Anmeldung

Die Anmeldeseite ist immer verfügbar. Die normale Anmeldung nutzt einen sechsstelligen Code per E-Mail. „Code senden“ verschickt ihn an eine berechtigte Adresse: ein bestehendes Konto oder eine Adresse aus einer erlaubten Domain. Der Code ist 15 Minuten gültig. Hat das Konto noch keinen Namen, fragt Marathon bei der ersten Anmeldung einmal nach „Vorname Nachname“; der Name muss aus genau zwei Teilen bestehen, Bindestriche und Apostrophe sind erlaubt. Neue Konten erhalten immer die Rolle „Nutzer“. Eine Anmeldung gilt bis zu 180 Tage und verlängert sich bei Aktivität; mehrere Browser können gleichzeitig angemeldet sein.

Ist der Mailversand nicht eingerichtet, meldet erst die Auswahl von „Code senden“: „Anmeldung per E-Mail ist nicht eingerichtet. Bitte wende Dich an Deinen Administrator.“ Für das Konto „Server“ die vollständige Adresse aus `admin-code` öffnen; den Code kannst Du nur unter `/login?admin-code` eingeben. Die erste Einrichtung ist unter [Ersteinrichtung](#ersteinrichtung) beschrieben.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Nutzer und Rollen

Admins verwalten Marathon vollständig. Normale Nutzer sehen weder „Einstellungen“ noch die Seite „Nutzer“ und sehen nur eigene oder freigegebene Workflows. Sie können Worker ansehen, aber nicht steuern oder bearbeiten.

Auf der Seite „Nutzer“ kann ein Admin die Rolle „Nutzer“ oder „Admin“ anderer Konten ändern und bei bearbeitbaren Konten Name und E-Mail-Adresse bearbeiten. Geänderte E-Mail-Adressen müssen zu freigegebenen Domains gehören; beim Test-Dummy sind Name und E-Mail gesperrt, beim Konto „Server“ nur der Name. Ein Klick auf den Namen oder ein Doppelklick auf die Zeile öffnet das Konto mit Name, E-Mail-Adresse und „Verbindungen“. Die Verbindungen-Tabelle zeigt je Sitzung das Gerät und die letzte Aktivität; mehrere Sitzungen lassen sich auswählen und über „Abmelden“ beenden. Geräte erscheinen als „Browser · System“; Windows 10 und 11 lassen sich nur mit Chromium-Browsern unterscheiden.

Die Hauptmenüleiste bietet „Einladen“, „Eigenschaften“, „Sperre aufheben“, „Abmelden“ und „Löschen“. „Eigenschaften“ ist bei genau einem ausgewählten Konto verfügbar; „Sperre aufheben“ bei gesperrten Konten. „Abmelden“ beendet die Sitzungen der ausgewählten Konten.

Über „Einladen“ kannst Du bis zu 50 E-Mail-Adressen mit `;` getrennt eingeben. Nur Adressen aus freigegebenen Domains sind zulässig. Die Einladungs-Mail führt zur Anmeldeseite mit vorausgefüllter Adresse; die Einladung wird dort mit einem E-Mail-Code angenommen. Adressen mit einem bestehenden Konto werden übersprungen.

- Das geschützte Konto wird als „Server“ angezeigt und ist nicht herabstufbar oder löschbar; es erscheint nicht im Teilen-Dialog.
- Beim Konto „Server“ lässt sich eine E-Mail-Adresse hinterlegen. Sie empfängt nur Bug-Reports und ist kein Anmeldeweg; das Feld darf leer sein.
- Die eigene Admin-Rolle kann nur ein anderer Admin oder das Konto „Server“ ändern.
- Workflows eines gelöschten Nutzers haben danach keinen Nutzer-Besitzer und sind nur für Admins zugänglich.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Test-Dummy

Zum Testen der Nutzersicht: Während `python run.py` läuft, `test-dummy-code` und Enter eingeben oder `python run.py test-dummy-code` ausführen (in Prod: „Test-Dummy-Code anzeigen“ im Tray-Menü, `marathon.cmd test-dummy-code` bzw. `sudo marathon test-dummy-code`). Ausgegeben wird `Test-Dummy-Code: <code> (gültig 15 Minuten) – anmelden unter https://marathon.example/login?test-dummy`; die Adresse stammt aus **Einstellungen → Proxy & HTTPS → Öffentliche Adresse**. Den Code kannst Du nur unter dieser Adresse eingeben.

- Der Code meldet nur das Konto „Test-Dummy“ (`test-dummy@marathon.local`, Rolle „Nutzer“) an, nie das Konto „Server“. Name und E-Mail-Adresse des Kontos sind fest.
- Fehlt das Konto, legen es der Befehl bzw. die Anmeldung neu an. Es lässt sich auf der Seite „Nutzer“ wie jedes andere Konto löschen und erscheint im Teilen-Dialog.
- Zum Testen am besten ein privates Browserfenster verwenden, damit die Admin-Anmeldung erhalten bleibt.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

## Workflows

Einen bestehenden Workflow kannst Du duplizieren und ändern.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Teilen und Besitz

Workflows gehören dem Nutzer, der sie anlegt oder dupliziert. Legt ein Admin einen Workflow an, ist der Besitzer „Server“ (nur Admins). Admins haben immer vollen Zugriff. Neue Workflows sind privat.

Besitzer und Admins öffnen „Teilen“ in der Workflow-Liste. Geteilt ist ein Workflow, sobald jemand eine Stufe hat. Die Zeile „Alle“ und jeder Nutzer bekommen per Icon „Zur Ansicht“, „Zur Verwendung“ oder „Zur Bearbeitung“; „×“ entfernt die Freigabe eines Nutzers, bei „Alle“ sämtliche Freigaben. Weitere Nutzer fügst Du über „Name oder E-Mail hinzufügen“ hinzu; Vorschläge passen zum Anfang von Vorname, Nachname oder E-Mail-Adresse. Tab wechselt zwischen den Vorschlägen, Enter übernimmt. Die Filterleiste zeigt alle Nutzer oder die Nutzer je Stufe. Nur Admins wählen den „Besitzer“. Änderungen gelten mit „Speichern“. Die Liste zeigt die Spalten „Besitzer“ und „Zugriff“. Ein freigegebener Workflow gibt alle darin enthaltenen Bausteine mit frei.

| Stufe | Workflow |
|---|---|
| Ansicht | Workflow einschließlich seiner Bausteine, Assets, Logs, Status und Reports sehen; duplizieren |
| Verwendung | zusätzlich starten, pausieren, stoppen und Assets erneut verarbeiten |
| Bearbeitung | zusätzlich Metadaten, Zeitplan und Graph speichern |
| Besitzer | zusätzlich teilen, löschen und Verlauf sehen |

**Bearbeitungssperre:** „Bearbeiten“ im Editor und das Metadaten-Formular eines Workflows sperren den Workflow für andere. Diese sehen ihn nur lesbar mit „Wird gerade bearbeitet von {name}“. Ohne Lebenszeichen (z. B. geschlossener Tab) verfällt die Sperre nach `[edit_lock] ttl_s`. Admins können sie mit „Sperre aufheben“ lösen; nicht gespeicherte Änderungen des Bearbeiters gehen dann verloren.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Workflow-Liste und Workflow-Ansicht

- **Workflow-Liste:** Die Hauptmenüleiste zeigt von links „Neu“, „Öffnen“, „Eigenschaften“, „Duplizieren“, „Teilen“, „Starten“/„Pause“, „Abbrechen“ und „Löschen“. Alle Knöpfe sind immer sichtbar; was zur Auswahl nicht passt, ist gesperrt.
- **Leiste:** Die Workflow-Ansicht hat eine Leiste mit den Reitern „Überwachen“, „Bearbeiten“ und „Assets“, „Speichern“/„Verwerfen“ (beim Bearbeiten; gesperrt, solange jemand anderes den Workflow bearbeitet) sowie „Starten“/„Pause“ und „Abbrechen“. Mit ungespeicherten Änderungen ist „Starten“ gesperrt („Erst speichern oder verwerfen“). Über dem Titel steht kein Pfad.
- **Überwachen:** Die Zähler in den Modulen aktualisieren sich bei Datenänderungen live. Ein Klick auf ein Modul zeigt Jobs, Assets, Worker und Logs; je Reiter wählst Du den Zeitraum „Seit Start“, „Letzter Tag“, „Letzte Stunde“ oder „Letzte Minute“ (der Browser merkt sich die Wahl). Im Reiter „Einstellungen“ sind die Moduleinstellungen nur lesend. Der Reiter „Logs“ zeigt die neuesten 500 Warnungen und Fehler mit Zeit, Stufe, Asset, Worker und Text; ohne Einträge steht dort „Keine Vorkommnisse“. Ein Doppelklick wechselt zu „Bearbeiten“, das Modul ist markiert und seine Einstellungen sind offen.
- **Bausteine einfügen (Bearbeiten):** Ein Klick auf einen Eintrag der Palette setzt den Baustein in die Mitte der Fläche; Ziehen und Ablegen geht ebenfalls. Kreuzen sich Linien, springt die waagrechte mit einem Bogen über die senkrechte. Verbindungslinien liegen unter den Modulen; die Auswahl hebt weder Linien noch Module an.
- **Verbinden (Bearbeiten):** Verbindungen von einem Ausgang („Erfolg“, „Fehler“ …) ziehen und über dem Ziel-Modul loslassen; die Linie rastet am Eingang ein. Anfang und Ende der Linie liegen am Rand der Kreise. Ziehen am verbundenen Eingang löst die zuletzt angelegte Verbindung: auf einem anderen Eingang loslassen verbindet neu, sonst wird sie entfernt.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Starten, Pausieren, Abbrechen

- **Pausieren:** „Pause“ setzt den Workflow auf „Wird pausiert“, bis laufende Worker-Jobs und Engine-Jobs des Warten-Moduls beendet sind; dann steht er auf „pausiert“. Mit „Starten“ wird ein pausierender oder pausierter Workflow fortgesetzt. Zugewiesene, noch nicht gestartete Jobs gehen ohne Versuch zurück. Laufende Jobs laufen zu Ende; ihre Assets gehen nach den Flussregeln weiter und warten, falls vorhanden, am nächsten Modul. Ausstehende und wartende Assets bleiben stehen, der Watchfolder scannt nicht.
- **Abbrechen:** „Abbrechen“ beendet den Workflow sofort. Bei betroffenen Assets erscheint „Workflow abbrechen?“ (bei mehreren „Workflows abbrechen?“) mit „{n} Assets werden sofort abgebrochen und müssen dem Workflow neu zugeführt werden.“ (bei einem: „1 Asset wird sofort abgebrochen und muss dem Workflow neu zugeführt werden.“) sowie „Zurück“ und „Workflow abbrechen“; ohne betroffene Assets wird sofort abgebrochen. Laufende Jobs werden abgebrochen. Betroffene Assets erhalten den Status „Abgebrochen“; der Versuchszähler wird auf 0 zurückgesetzt und die Modulzähler beginnen nach dem Stopp bei 0. Erledigte und fehlgeschlagene Assets bleiben in der Asset-Liste. Watchfolder erkennen Dateien zu abgebrochenen Assets beim nächsten Start neu; andernfalls nutze „Erneut verarbeiten“.
- **Status:** „aktiv“, „Wird pausiert“, „pausiert“ oder „gestoppt“.
- **Zeitgesteuert:** Ein gestarteter zeitgesteuerter Workflow bleibt zwischen den Läufen „aktiv“. Er wartet auf den nächsten Termin, läuft dann, bis kein Asset mehr aussteht oder in Arbeit ist, und wartet wieder. In der Wartezeit entstehen keine Jobs und der Watchfolder scannt nicht. Ein Lauf endet erst, wenn jeder Watchfolder seit Laufbeginn gescannt hat und keine Datei mehr auf Stabilität wartet. Nach einer Pause läuft ein angefangener Lauf weiter.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Workflow ändern

Ein Workflow lässt sich jederzeit speichern. Betrifft die Änderung laufende Assets (z. B. gelöschtes Modul), zeigt die Workflow-Ansicht vorher eine Warnung und speichert erst nach Bestätigung. Die Warnung nennt, wie viele Assets ab dem vorherigen Modul neu verteilt, als erledigt abgeschlossen oder als fehlgeschlagen markiert werden und wie viele Jobs abgebrochen werden.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Workflows mit fehlerhaften Einstellungen

- Ein Workflow mit fehlenden oder ungültigen Moduleinstellungen lässt sich speichern. In Workflow-Übersicht, Dashboard und Workflow-Ansicht steht dann ein gelbes Ausrufezeichen; beim Überfahren zeigt es die betroffenen Module.
- Starten ist gesperrt; ein Startversuch zeigt den Hinweis, die Einstellungen zu prüfen.
- Wird ein laufender Workflow mit Fehlern gespeichert, pausiert er sich; die betroffenen Module erhalten im Log „Workflow gestoppt: Einstellungen prüfen“.
- Ein zeitgesteuerter Lauf wird übersprungen, der Workflow wartet weiter; die betroffenen Module erhalten im Log „Zeitgesteuerter Lauf übersprungen: Einstellungen prüfen“.
- Fehler im Aufbau (z. B. Verbindung zu einem Modul ohne Eingang) verhindern das Speichern.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Assets

- Asset-Liste und Asset-Detail zeigen von links („Zurück“ nur im Detail) „Ansehen“ (nur in der Liste), „Nach oben“, „Erneut verarbeiten“, „Freigeben“/„Anhalten“, „Abbrechen“ und „Entfernen“.
- **Erneut verarbeiten:** Das Asset beginnt am Anfang des Workflows, hinter Watchfolder bzw. am Modul ohne eingehende Verbindung. Assets mit Status „Abgebrochen“ lassen sich ebenfalls erneut verarbeiten. Es gibt keine Obergrenze für die Zahl der gewählten Assets.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Papierkorb

„Löschen“ verschiebt Workflows in den Papierkorb. Admins öffnen ihn unter **System → Papierkorb**:

- Spalten „Name“, „Art“, „Besitzer“, „Gelöscht am“ und „Wird endgültig gelöscht am“. „Wiederherstellen“ und „Endgültig löschen“ stehen je Eintrag in der Tabelle; beide Aktionen gibt es auch in der Hauptmenüleiste für die Mehrfachauswahl. Endgültiges Löschen wird im Seitenpanel bestätigt.
- Haltezeit 30 Tage. Danach werden Workflows mit allen Assets, Jobs und Logs endgültig gelöscht (beim Serverstart und laufend im Hintergrund).
- Ein laufender Workflow wird beim Löschen gestoppt (wie mit „Abbrechen“: laufende Jobs werden abgebrochen). Im Papierkorb ist er überall ausgeblendet, sein Name ist wieder frei, Freigaben bleiben erhalten.
- Ein wiederhergestellter Workflow bleibt gestoppt. Ist sein Name inzwischen vergeben, heißt er „<Name> (wiederhergestellt)“, bei weiteren Konflikten „(wiederhergestellt 2)“ usw.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

## Worker

Worker führen die Jobs der Workflows aus: der eingebaute Server-Worker und Windows-Rechner mit dem Worker-Client (Einrichtung siehe [Worker einrichten](#worker-einrichten)).

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Zuteilung

- **Server-Worker:** startet mit `python run.py` als eigener Prozess und meldet sich wie jeder Worker beim Server an (Worker-ID `server-worker`, Name „Server-Worker“; der Name gilt bei der ersten Anmeldung, danach auf der Worker-Seite änderbar). Er wird wie jeder Worker auf der Worker-Seite eingestellt. Stürzt er ab, startet der Server ihn neu. Ausgaben: `.data/server-worker.log`.
- **Zugang:** Jeder Worker-Client erhält bei seiner ersten Anmeldung ein eigenes Worker-Token; er ist an keinen Marathon-Nutzer gebunden. Der Server-Worker meldet sich mit dem Token aus `.data/worker.token` an; der Server legt die Datei beim ersten Bedarf an. Worker sprechen Worker-Protokoll 3; Worker mit älterem Protokoll werden mit „Protokollversion nicht unterstützt“ abgelehnt.
- **Zuteilung:** Ein Worker macht höchstens einen Job gleichzeitig. Ein Job geht an den gestarteten, zugelassenen, erreichbaren und verfügbaren Worker ohne Job, bei dem der Modultyp in seiner Fähigkeiten-Liste am weitesten oben steht; bei gleichem Rang entscheidet der Name. Beispiel: Worker A [Kopieren, Verschieben], Worker B [Verschieben, Kopieren] → Kopieren vorrangig an A, Verschieben an B; ist A belegt, kopiert B. Laufende Workflows kommen reihum dran, im Workflow das oberste Asset zuerst. Ein Job bündelt bis zu so viele Assets desselben Moduls, wie dessen „Parallele Verarbeitung“ erlaubt; der Worker bearbeitet sie gleichzeitig und meldet das Ergebnis je Asset. Worker holen ihre Jobs über eine offen gehaltene Anfrage ab.
- **Ausfälle:** Meldet sich ein Worker 30 s nicht, gilt er als offline; startet er neu oder fällt er aus, wird sein Job erneut vergeben. Nach 3 unterbrochenen Versuchen am selben Modul ist das Asset fehlgeschlagen.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Worker-Seite

- **Hauptmenüleiste:** von links „Client herunterladen“, „Starten“ bzw. „Keine neuen Jobs“, „Jobs abbrechen“, „Bearbeiten“, „Version ausrollen“, „Zulassen“ und „Entfernen“. „Starten“, „Keine neuen Jobs“ und „Jobs abbrechen“ gelten für die Auswahl und stehen auch direkt in der Zeile; „Bearbeiten“, „Version ausrollen“, „Zulassen“ und „Entfernen“ nur für Admins. Normale Nutzer sehen die Worker nur lesend; „Client herunterladen“ steht allen angemeldeten Nutzern zur Verfügung.
- **Status:** „bereit“, „Keine neuen Jobs“, „Wird gestoppt“ oder „gestoppt“; daneben „Online“ / „Offline“. Die Spalte „Verfügbar“ zeigt die Verfügbarkeit samt Grund, die Spalte „Jobs“ die laufenden Jobs. Ein neuer Worker meldet sich „gestoppt“ an und bekommt erst nach „Starten“ Jobs.
- **Bearbeiten:** Name, Fähigkeiten als sortierbare Liste – weiter oben = höhere Priorität, nicht in der Liste = übernimmt diesen Modultyp nicht; wählbar sind nur Modultypen, die der Rechner meldet – und Verfügbarkeit (siehe [Verfügbarkeitsregeln](#verfügbarkeitsregeln)).
- **Keine neuen Jobs:** Der Worker nimmt keine neuen Jobs an; laufende Jobs laufen sauber zu Ende, zugeteilte, noch nicht gestartete Jobs gehen sofort zurück. Status „Keine neuen Jobs“, ohne laufende Jobs „gestoppt“. „Starten“ während „Keine neuen Jobs“ setzt den Worker sofort wieder auf „bereit“, laufende Jobs bleiben.
- **Jobs abbrechen:** bricht alle laufenden Jobs des Workers sofort ab; unfertige Ergebnisse werden verworfen, das Asset geht zurück an den Ausgang des letzten fertigen Moduls und wird neu verteilt. Der Abbruch zählt nicht als Versuch. Bis alle Jobs abgebrochen sind, zeigt der Worker „Wird gestoppt“ und lässt sich nicht starten.
- **Zulassen und Entfernen:** Mit `[worker_client] require_admin_approval = true` (Standard) bekommt ein neuer Worker-Client erst nach „Zulassen“ Jobs. „Entfernen“ (mit Bestätigung im Seitenpanel) geht nur ohne aktive Jobs; der Server-Worker lässt sich nicht entfernen. Ein entfernter Client verwirft seine Anmeldung, zeigt das im Tray und meldet sich beim nächsten Start als neuer Worker an.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Freigaben und Pfadzuordnung

Windows-Worker erreichen Freigaben direkt. Der `server-worker` unter Linux erhält die Zugangsdaten der eingetragenen Dateiserver und ordnet `\\<adresse>\<freigabe>\…` automatisch `/mnt/marathon/<adresse>/<freigabe>/…` zu. Gespeicherte Zuordnungen auf der Worker-Seite **Worker bearbeiten → Pfadzuordnung** haben Vorrang. Ein Worker erhält nur Jobs und Scans für Freigaben, die er erreicht. Die Prüfung dauert bis zu 10 s; ihr Ergebnis gilt 5 Minuten. Eine Zuordnung lässt sich nur ändern, solange der Worker keine Jobs oder Scans hat.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Tray-Symbol

- Die Farbe zeigt den Zustand: grün = bereit und verfügbar, orange = nicht verfügbar oder wird gestoppt, grau = gestoppt oder wartet auf Freigabe, rot = keine Verbindung zum Server.
- Doppelklick oder „Worker-Einstellungen öffnen“ öffnet die Einstellungsseite dieses Workers im Browser.
- „Mit diesem Browser verbinden“ öffnet einen einmaligen Link im Standardbrowser; danach erkennt der Datei-Dialog diesen Rechner auch ohne Browser-Erlaubnis.
- „Status: …“ zeigt Zustand und Grund, z. B. „Bereit · 1 Job läuft“ oder „Wartet auf Freigabe“.
- „Beenden“ schließt den Client; laufende Jobs werden abgebrochen und neu verteilt.
- Ausgaben: `%LOCALAPPDATA%\MarathonWorker\logs\client.log`.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Steuerung am Rechner

„Worker-Einstellungen öffnen“ holt vom Server einen Einmal-Link (60 s gültig) und öffnet die Seite „Worker-Einstellungen“ für genau diesen Worker, ohne Marathon-Anmeldung. Die Seite gilt danach `[worker_client] control_session_hours` lang (Standard 12 Stunden) in diesem Browser.

- „Starten“, „Keine neuen Jobs“ und „Jobs abbrechen“ wie auf der Worker-Seite.
- Verfügbarkeit einstellen und „Speichern“.
- Fähigkeiten nur lesen; sie legt ein Admin fest.
- Solange der Worker nicht zugelassen ist, steht dort „Dieser Worker wartet auf Freigabe durch einen Administrator“.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Verfügbarkeitsregeln

Die Regeln stehen auf dem Server und werden auf der Worker-Seite (Admins) oder auf der Seite „Worker-Einstellungen“ gepflegt. Der Client prüft sie alle 5 s und meldet das Ergebnis mit der nächsten Anfrage an den Server (bis ca. 25 s später). Ohne Regeln ist der Worker immer verfügbar (Standard). Der Server-Worker ist immer verfügbar.

| Regel | Bedeutung |
|---|---|
| Zeitplan „Nur zu festen Zeiten verfügbar“ | Zeitfenster je Wochentag nach der Uhrzeit des Rechners, `HH:MM`, Ende auch `24:00`; ein Fenster über Mitternacht (z. B. `19:00`–`07:00`) läuft in den Folgetag. Fenster eines Tages dürfen sich nicht überschneiden, auch nicht über Mitternacht; höchstens 10 Fenster je Tag. |
| Programme „Nicht verfügbar, solange eines dieser Programme läuft“ | Ein Programmname je Zeile, ohne Pfad, z. B. `Resolve.exe`; Groß-/Kleinschreibung egal, `.exe` optional; höchstens 50. |
| Leerlauf „Erst bei Leerlauf starten“ | Minuten ohne Tastatur und Maus sowie Höchstwerte für CPU, RAM und GPU (Mittelwert über diese Minuten). Ohne GPU-Sensor gilt die GPU-Bedingung als erfüllt. |

Reihenfolge: zuerst der Zeitplan, dann die Programme, dann der Leerlauf. Der Leerlauf wird nur geprüft, wenn der Zeitplan es erlaubt und kein gesperrtes Programm läuft. Ist der Rechner die eingestellten Minuten ohne Eingabe und unter den Höchstwerten, wird der Worker verfügbar; danach macht ihn nur eine Tastatur- oder Mauseingabe wieder unverfügbar (die Last der eigenen Jobs zählt nicht), dann beginnt die Leerlauf-Beobachtung neu.

Wird ein Worker unverfügbar, laufen seine Jobs sauber zu Ende; zugeteilte, noch nicht gestartete Jobs gehen zurück und zählen nicht als Versuch. Neue Jobs bekommt er erst wieder, wenn er verfügbar ist.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Zusatzprogramme

Fachprogramme wie ffmpeg bezieht der Client vom Server, damit die Exe schlank bleibt. Die Worker-Client-Exe ist die Brücke und enthält keinen Baustein-Code. Die Laufzeit `marathon-runtime` wird als Zusatzprogramm über die Client-Tools verteilt und enthält das eingebettete Python sowie den Marathon-Code.

- Ablage auf dem Server: `.data/client-tools/<name>/` (siehe [Zusatzprogramme ablegen](#zusatzprogramme-ablegen)). Erlaubt sind Namen aus Kleinbuchstaben, Ziffern, `-` und `_` (bis 64 Zeichen); Dateien mit der Endung `.part` und Verknüpfungen werden ignoriert. Die Version ergibt sich aus dem Inhalt; eine geänderte Datei ist eine neue Version.
- `python build.py --client` veröffentlicht die Laufzeit unter `.data/client-tools/marathon-runtime/`. Ein Update-Paket enthält die Laufzeit, wenn es den Worker-Client enthält; im Paket liegt sie unter `client-tools/marathon-runtime/`.
- Der Client gleicht beim Start und alle 10 Minuten ab, lädt neue oder geänderte Programme nach `%LOCALAPPDATA%\MarathonWorker\tools\<name>\<version>\` und prüft jede Datei per SHA-256.
- Module finden ein Programm über `job.tool("<name>")`. Für den Server-Worker gibt `python -m marathon.worker --tools-dir <ordner>` optional den Ablageort vor.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

## Module

Die Seite „Module“ steht allen Nutzern zur Verfügung. Admins sehen alle Bausteine und verwalten alle Presets und Profile. Nutzer sehen ihre verfügbaren Varianten; eigene Presets und Profile legen sie selbst an und ändern, teilen oder löschen sie (siehe [Presets und Varianten](#presets-und-varianten)). Im Workflow-Editor steht je nutzbarem Preset ein Eintrag in der Palette. Das Standard-Preset heißt wie der Baustein. Bei der Auswahl eines Presets übernimmt das Workflow-Modul dessen Name, Beschreibung und Einstellungen. Bausteine ohne Einstellungen brauchen kein Preset. Im Workflow-Editor sehen Nutzer die Varianten, die sie verwenden dürfen; wer einen Workflow bearbeiten darf, kann sie einfügen, verbinden, einstellen und entfernen, soweit Einstellungen nicht gesperrt oder ausgeblendet sind.

Kopieren, Verschieben, Umbenennen, Transcode und Löschen führt ein Worker aus; Pfade gelten aus Sicht des Workers. Warten, Metadaten setzen und Sammelpunkt erledigt die Engine selbst. Assets aus einem lokalen Watchfolder bleiben auf ihrem Rechner: Ihre Jobs übernimmt nur dieser Rechner, bis ein Modul die Datei auf einen Netzpfad schreibt; danach verteilt Marathon wieder nach Fähigkeiten.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Presets und Varianten

Ein Preset legt die Einstellungen einer Variante fest. Admins und Besitzer können Einstellungen sperren (sichtbar, nicht änderbar) oder ausblenden (für Nutzer unsichtbar und gesperrt); auch die Preset-Auswahl lässt sich sperren. Die wirksame Regel ist im Preset-Panel rot markiert: gesperrt am Schloss, ausgeblendet am Auge.

- **Eigene Presets:** Mit „Neues Preset“ legst Du ein Preset auf Basis des ausgewählten (sonst des Standard-)Presets des Bausteins an; Du wirst Besitzer. Sperren und Ausblendungen der Basis bleiben bestehen und lassen sich nicht lösen; weitere darfst Du setzen. Admins legen ohne Basis an.
- **Im Workflow:** Unter den Moduleinstellungen stehen „Preset aktualisieren“ (überschreibt das Preset des Moduls ohne Rückfrage, nur mit Änderungsrecht) und „Neues Preset …“ (legt mit Name und Beschreibung ein neues Preset an, das das Modul danach trägt).
- **Teilen:** zur Verwendung, im selben Dialog wie bei Workflows. Mit „Weiterteilen erlaubt“ dürfen Empfänger das Preset an einzelne Nutzer weitergeben; der Besitzer sieht dort „weitergegeben von {Name}“. Nimmt der Besitzer das Weiterteilen oder eine Freigabe zurück, entfallen die davon abhängigen Weitergaben. Ein Preset, das auf einem nicht weiterteilbaren fremden Preset beruht, lässt sich nicht teilen.
- **Pflichteinstellungen:** Schloss und Auge einer Pflichteinstellung sind erst nutzbar, wenn sie einen Wert hat; bei Ausgängen müssen auch die Pflichtfelder jeder Zeile ausgefüllt sein. Leere Pflichtfelder werden im Preset nicht rot markiert, im Workflow dagegen geprüft und rot markiert.
- **Auswahl und Löschen:** Nutzer wählen im Workflow-Modul nur Varianten, die ihnen freigegeben sind; das Standard-Preset lässt sich nicht löschen. Gelöschte Presets kommen in den Papierkorb; Workflows behalten ihre Werte und lassen sich weiter speichern.
- **Neuerer Stand:** Trägt ein Modul einen älteren Stand seines Presets oder eines Profils oder ist eines davon gelöscht, steht am Modul ein Warnzeichen; die Moduleinstellungen zeigen ganz oben die Meldung, bei neuerem Stand mit „Übernehmen“. Danach trägt das Modul den neuen Stand (wirksam mit „Speichern“, „Verwerfen“ nimmt es zurück) und es erscheint „Preset „{Name}“ übernommen“ bzw. „Profil „{Name}“ übernommen“. Neu eingefügte Module und das Preset-Panel nutzen die aktuellen Profilstände ohne Meldung.
- **Profile:** Profile legst Du auf der Seite „Module“ oder in der Seitenleiste des Editors an; gelöscht werden sie auf der Seite „Module“ über die Auswahl in der Liste und „Löschen“ in der Hauptmenüleiste. Teilen und Weiterteilen gelten wie bei Presets.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Muster

Muster setzen Werte aus Metadaten und Dateipfaden in Ordner- und Dateinamen ein:

- `{schlüssel}` setzt das gleichnamige Metadatum ein; `{name}` ist der Dateiname ohne Endung, `{ext}` die Endung ohne Punkt.
- `{{` und `}}` stehen für eine wörtliche Klammer. Jede andere Klammer ist ein Syntaxfehler.
- In eingesetzten Werten werden `<>:"/\|?*` und Steuerzeichen zu `_`; der feste Text des Musters bleibt unverändert.
- Fehlt ein Wert oder ist er leer, meldet das Modul den Ausgang „Fehler“.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Fortschritt im Modus „Überwachen“

Der Modul-Kopf füllt sich entsprechend dem Fortschritt. Bei laufenden Jobs kannst Du per Klick zwischen Tempo, Restzeit und Prozent wechseln. Das Warten-Modul zeigt die Restzeit, ein laufender Watchfolder-Scan seine Laufzeit. In den Moduldetails zeigen „Jobs“, „Assets“ und „Worker“ zusätzlich das Tempo.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Watchfolder

Kategorie „Quelle“.

Überwacht einen Ordner und legt für jede neue Datei ein Asset im Workflow an (Status „Ausstehend“, aktuelles Modul = Watchfolder), sobald sich Größe und Zeitstempel eine Wartezeit lang nicht geändert haben. Gescannt wird nur, solange der Workflow gestartet ist. Ein abgebrochenes Asset wird beim nächsten Start anhand der vorhandenen Datei neu erkannt. Kein Eingang, ein Ausgang „Erfolg“.

| Einstellung | Bedeutung | Standard |
|---|---|---|
| Ordner | Netzpfad `\\server\freigabe\ordner` oder lokaler Pfad eines Rechners, z. B. `D:\Ingest`; lokale Pfade zeigen den Rechner als Chip, z. B. `[Rechner 1] D:\Ingest`. Direkt eingeben oder über den Ordner-Button wählen; ein eingetippter lokaler Pfad erscheint als `[Kein Rechner]`. | – |
| Include-Endungen | Nur diese Endungen übernehmen, z. B. `.mxf, .mov`. Leer = alle Dateien. | leer |
| Exclude-Endungen | Diese Endungen nie übernehmen. Eine Endung darf nicht in beiden Listen stehen. | leer |
| Wartezeit | So lange müssen Größe und Zeitstempel unverändert sein; zugleich Abstand der Ordnerprüfung (5–86400 s). | 60 s |
| Unterordner einbeziehen | Auch Dateien in Unterordnern übernehmen. | aus |

- Gescannt wird auf Workern. Netzpfade scannt der Server-Worker (ist er nicht bereit, ein anderer Worker mit der Fähigkeit „Watchfolder“); sein Konto braucht Lesezugriff auf die Freigabe. Lokale Pfade scannt nur der Rechner aus dem Chip; dort muss der Marathon-Client laufen und „Watchfolder“ in seinen Fähigkeiten stehen. Alle lokalen Pfade eines Workflows müssen auf demselben Rechner liegen.
- Der Datei-Dialog zeigt Ordner und Dateien. Links unter „Server“ stehen die eingetragenen Dateiserver; ein Klick öffnet `\\<Adresse>` mit den Freigaben. Ohne Eintrag erscheint „Kein Dateiserver eingetragen“; Admins können von dort zu Einstellungen → „Dateiserver“ wechseln.
- Quelle „Dieser Rechner“: Der Marathon-Client muss auf diesem Rechner laufen. Beim ersten Klick fragt Dein Browser um Erlaubnis für den Zugriff auf diesen Rechner; nach erteilter Erlaubnis erkennt der Dialog ihn bei späteren Öffnungen automatisch und zeigt seine Laufwerke und Ordner. Ist kein Client erreichbar, erscheint bei nicht verweigerter Erlaubnis ein Hinweis mit „Client herunterladen“.
- Wenn Du die Erlaubnis verweigerst, ändere sie in den Website-Einstellungen des Browsers oder nutze im Tray-Menü „Mit diesem Browser verbinden“. Admins sehen zusätzlich alle übrigen online und zugelassenen Worker. Ordner des Marathon-Servers erscheinen nie. Dev-Server nehmen keine Worker-Clients an; „Dieser Rechner“ bleibt dort im Datei-Dialog sichtbar, kann aber keine Laufwerke auflisten. Die lokale Erkennung und Laufwerksliste sind deshalb nur in Prod nutzbar.
- Ein gemapptes Laufwerk erscheint unter „Dieser Rechner“ als `Z: (\\server\freigabe)`; ein darunter gewählter Ordner wird als Netzpfad gespeichert. Ein eingetipptes `Z:\…` bleibt ein lokaler Pfad.
- **Rechnerwechsel:** Öffnest Du einen Workflow mit lokalen Pfaden an einem anderen Rechner, bieten der Workflow-Kopf und das Modul „Auf diesen Rechner (Name) umstellen“. Marathon prüft dabei, ob die Ordner dort vorhanden sind; fehlende stehen am Modul. Umstellen geht nur bei gestopptem Workflow ohne laufende Jobs und ohne ungespeicherte Änderungen. Startest Du einen gestoppten Workflow in der Workflow-Ansicht an einem anderen Rechner, fragt Marathon „Auf welchem Rechner starten?“.
- Laufwerke des Marathon-Servers werden nie angezeigt. Der Datei-Dialog zeigt Freigaben auch unter Linux über `smbclient`; die gewählten Pfade bleiben UNC-Pfade.
- Die Kopfzeile enthält „Zurück“ (`←`), „Vor“ (`→`), „Nach oben“ (`↑`) und „Aktualisieren“ (`↻`).
- Die Pfadleiste zeigt klickbare Abschnitte; der erste zeigt den Dateiserver-Namen. Mit `Strg+L`, `Alt+D` oder einem Klick auf freie Fläche lässt sich der Pfad bearbeiten. Vorschläge können mit `↓` und `↑` ausgewählt, mit `Tab` übernommen, mit `Enter` geöffnet und mit `Esc` beendet werden.
- Das Filterfeld findet Teilstrings, Endungen wie `.mp4` und Muster mit `*` und `?`.
- Die Ansichten „Liste“ und „Details“ stehen zur Verfügung; die Detailansicht ist sortierbar. Die gewählte Ansicht bleibt im Browser gespeichert.
- Im Ordner-Modus sind Dateien gedimmt. Die Übernahme wählt den markierten Unterordner oder, wenn keiner markiert ist, den geöffneten Ordner.
- Im Datei-Modus übernimmt ein Doppelklick oder „Öffnen“ die Datei; nicht passende Dateien sind gedimmt.
- Die Statuszeile zeigt die Zahl der Einträge. Bei mehr als 10.000 Einträgen erscheint ein Hinweis, dass nur die ersten 10.000 angezeigt werden.
- Jede Datei wird je Pfad einmal übernommen. Eine unter gleichem Namen ersetzte Datei wird nicht erneut übernommen. Wird ein Asset gelöscht und liegt die Datei noch im Ordner, wird sie erneut übernommen.
- Das Modul zeigt in „Überwachen“ „neu“ (Assets aus dem zuletzt abgeschlossenen Scan) und „erfasst“ (die übrigen erfassten Assets, die noch existieren).
- Der Dialog öffnet den vorgegebenen Startpfad, wenn dieser unter einem eingetragenen Dateiserver liegt; andernfalls bleibt zunächst kein Ordner geöffnet. Dieselbe Regel gilt für Pfadfelder der Module.
- Ist der Ordner nicht erreichbar, kein passender Worker bereit oder antwortet der Worker nicht innerhalb von 60 s, steht der Grund einmal im Modul-Log; nach dem nächsten erfolgreichen Scan folgt „Ordner wieder erreichbar“. Ein Ordner mit mehr als 100.000 Dateien wird nicht gescannt (Fehler im Modul-Log).
- In zeitgesteuerten Workflows scannt der Watchfolder nur während eines Laufs; Dateien, die in der Wartezeit ankommen, werden beim nächsten Lauf erfasst.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Warten

Kategorie „Steuerung“.

Hält jedes Asset eine einstellbare Zeit an und gibt es dann über „Erfolg“ weiter. Für kurze Zeitspannen gedacht. Die Wartezeit gilt je Asset und beginnt, sobald das vorherige Modul es übergibt; das Modul zeigt „läuft“, „erledigt“ und „Fehler“ und führt jede Wartezeit als Job (ohne Worker).

| Einstellung | Bedeutung | Standard |
|---|---|---|
| Dauer | Wartezeit in Sekunden (1–86400), z. B. `3600` für eine Stunde | 60 s |

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Kopieren

Kategorie „Dateien“.

Kopiert die Datei des Assets in den Zielordner. Ohne Dateiname-Muster bleibt der Originalname erhalten; mit Muster wird der erzeugte Name verwendet. Ausgänge „Erfolg“, „Original“ und „Fehler“. Ist „Original“ nicht verbunden, wird das Original als „Erledigt“ abgeschlossen.

| Einstellung | Bedeutung | Standard |
|---|---|---|
| Zielordner | Netzpfad oder lokaler Pfad eines Rechners (mit Rechner-Chip wie beim Watchfolder); Muster erlaubt | – |
| Dateiname | Muster für den ganzen Dateinamen | leer (Originalname), z. B. `{identifier}__{title}.{ext}` |
| Checksumme | `Keine`, `MD5` oder `SHA-256` | Keine |
| Namenskonflikt lösen | Ist der Name im Ziel belegt, wird `_1`, `_2` … vor der Endung angehängt | aus |
| Parallele Verarbeitung | So viele Assets bearbeitet ein Job gleichzeitig, jedes in einem eigenen Strom (1–16) | 1 |

- Ohne Checksumme gilt die Kopie als erfolgreich, sobald das Betriebssystem den Schreibvorgang bestätigt. Mit Checksumme wird die Kopie nachgelesen; stimmen die Prüfsummen nicht, wird die Kopie gelöscht und das Asset geht auf „Fehler“.
- „Erfolg“: Die Kopie wird ein neues Asset (Log „Kopie von …“) und läuft über „Erfolg“ weiter.
- „Original“: Das bisherige Asset läuft über „Original“ weiter; ist dieser Ausgang nicht verbunden, wird das Original als „Erledigt“ abgeschlossen. Das Log nennt „Kopiert nach …“.
- Ohne „Namenskonflikt lösen“ führt ein belegter Name zu „Fehler“. Vorhandene Dateien werden nie überschrieben.
- Bei Abbruch oder Fehler wird eine unvollständige Kopie entfernt.
- Enthält der Zielordner ein Muster, muss der statische Teil vor dem ersten Platzhalter existieren; fehlende Ordner darunter werden angelegt.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Verschieben

Kategorie „Dateien“.

Verschiebt die Datei des Assets in den Zielordner. Ohne Dateiname-Muster bleibt der Originalname erhalten; mit Muster wird der erzeugte Name verwendet. Ausgänge „Erfolg“ und „Fehler“; danach zeigt das Asset auf den neuen Pfad.

| Einstellung | Bedeutung | Standard |
|---|---|---|
| Zielordner | Netzpfad oder lokaler Pfad eines Rechners (mit Rechner-Chip wie beim Watchfolder); Muster erlaubt | – |
| Dateiname | Muster für den ganzen Dateinamen | leer (Originalname), z. B. `{identifier}__{title}.{ext}` |
| Parallele Verarbeitung | So viele Assets bearbeitet ein Job gleichzeitig, jedes in einem eigenen Strom (1–16) | 1 |

- Auf demselben Laufwerk bzw. derselben Freigabe verschiebt das Betriebssystem die Datei direkt.
- Liegt das Ziel auf einem anderen Laufwerk, wird die Datei kopiert und die Quelle gelöscht – ohne Checksumme. Das Log weist darauf hin.
- Ist der Name im Ziel belegt, geht das Asset auf „Fehler“.
- Enthält der Zielordner ein Muster, muss der statische Teil vor dem ersten Platzhalter existieren; fehlende Ordner darunter werden angelegt.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Umbenennen

Kategorie „Dateien“.

Setzt ein Präfix vor den Dateinamen und ein Suffix vor die Dateiendung, oder ersetzt den ganzen Dateinamen durch ein Muster. Ausgänge „Erfolg“ und „Fehler“; danach zeigt das Asset auf den neuen Namen.

| Einstellung | Bedeutung | Standard |
|---|---|---|
| Präfix | Text vor dem Dateinamen | leer |
| Suffix | Text vor der Dateiendung | leer |
| Muster | Ersetzt den ganzen Dateinamen, z. B. `{identifier}__{title}.{ext}` | leer |
| Namenskonflikt lösen | Ist der neue Name belegt, wird `_1`, `_2` … angehängt; sonst „Fehler“ | aus |

Wenn kein Muster gesetzt ist, muss Präfix oder Suffix angegeben sein. Muster und Präfix/Suffix lassen sich nicht kombinieren. Nicht erlaubt sind `/ \ : * ? " < > |` und Steuerzeichen.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Metadaten setzen

Kategorie „Daten“.

Setzt Metadaten des Assets auf feste Werte oder Muster. Trage unter „Einträge“ je einen „Schlüssel“ und „Wert“ ein. Alle Werte werden zuerst berechnet; fehlt ein Musterwert, wird nichts geschrieben und das Asset läuft über „Fehler“.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Transcode

Kategorie „Medien“.

Rechnet aus der Quelle alle Ausgänge in einem ffmpeg-Lauf. Jede erzeugte Datei läuft als neues Asset über ihren Ausgang weiter, die Quelle über „Original“. Scheitert der Lauf oder ist die Quelle nicht verarbeitbar (nicht lesbar, weder Bild noch Ton, Bildgröße oder Dauer unbekannt), läuft das Quell-Asset über „Fehler“ und die Teil-Dateien werden entfernt; eine nicht verarbeitbare Quelle wird nicht erneut versucht. Transcode wandelt die Bildrate nicht und führt kein Deinterlacing durch.

- Unter „Ausgänge“ legst Du im Workflow 1 bis 8 Ausgänge an, im Preset 0 bis 8. Die Seitenleiste zeigt je Ausgang einen Kasten: oben der Name und daneben gedimmt das Profil, darunter in Orange der gesamte Ausgangspfad (Ordner, Dateiname und Endung des Formats, Platzhalter als `<name>`); rechts Pfeile zum Verschieben und der Papierkorb. Lange Pfade werden in der Mitte gekürzt, z. B. `\\10.20.30.40\Ingest\...\Proxy\<name>_<ausgang>.mp4`; der volle Pfad steht im Tooltip. Ein Klick auf den Kasten klappt den Ausgang auf und zeigt „Name“, „Profil“ (Auswahl und Stift), „Ordner“ (mit Ordnerauswahl) und „Dateiname“; es ist immer nur ein Ausgang aufgeklappt, ein zweiter Klick klappt ihn zu. In „Ordner“ und „Dateiname“ öffnet `<` die Liste der Platzhalter. „Neues Profil“ in der Profilauswahl öffnet die Profilmaske für ein neues Profil, der Stift das gewählte Profil unter „Profil bearbeiten“ (ohne Bearbeitungsrecht nur zum Ansehen). In der Kopfzeile überschreibt „Profil aktualisieren“ das Profil ohne Rückfrage (Name bleibt); alle Verweise des Moduls tragen danach den neuen Stand. „Neues Profil …“ fragt den Namen ab und legt ein eigenes Profil an, das danach dieser Ausgang nutzt. „Zurück“ verwirft die Eingaben. Solange die Maske offen ist, ist die Hauptmenüleiste gesperrt. „Ausgang hinzufügen“ legt einen Eintrag an und klappt ihn auf; Du tippst gleich den Namen ein. „← Zurück“ blättert zurück. Ein Profil kannst Du auch auf der Seite „Module“ anlegen.
- Am Modul stehen „Original“ und „Fehler“ in der ersten Zeile, die Ausgänge darunter zu zweit; ein einzelner Ausgang in einer Zeile steht mittig. Ein Ausgang ohne Namen bleibt am Modul leer; der Workflow läuft erst, wenn jeder Ausgang einen Namen hat.
- „Ordner“ und „Dateiname“ unterstützen die Platzhalter `{name}` (Quelldateiname ohne Endung), `{profil}` (Profilname) und `{ausgang}` (Ausgangsname) sowie Metadaten. „Dateiname“ ist ein Muster ohne Endung; der Standard ist `{name}_{ausgang}`. Tippe `<`, um die Auswahl zu öffnen; Tab wählt einen Treffer, Enter fügt ihn ein. Eingesetzte Platzhalter erscheinen orange und lassen sich zum Ersetzen anklicken.
- Ist ein Dateiname bereits vergeben, ergänzt Transcode still `_1`, `_2` und so weiter; bestehende Dateien werden nicht überschrieben.
- „Encoder“ bietet „Automatisch“ und „CPU“. „Automatisch“ nutzt je Ausgang NVENC, wenn Worker und Profil es können; sonst CPU. „CPU“ erzwingt CPU. Bei einem erkannten dauerhaften NVENC-Fehler wird der gesamte Lauf einmal mit CPU wiederholt.
- `ffmpeg` und `ffprobe` werden als Zusatzprogramm `ffmpeg` benötigt. Lege die Dateien für den Server-Worker unter `.data/client-tools/ffmpeg/` ab; Worker-Clients erhalten das Zusatzprogramm von dort automatisch.

Das Transcode-Profil legt fest, was und wie gewandelt wird:

| Bereich | Einstellungen |
|---|---|
| Container | Untereinander „Format“ MP4, MOV, MXF, M4A oder WAV, „Video“ und „Audio“ (mindestens eine) und „Metadaten übernehmen“ als Checkboxen in derselben Spalte wie die übrigen Eingaben. Die Auswahlen weiter unten bieten nur Werte an, die zum Format passen (z. B. MXF: DNxHD/DNxHR und PCM in Mono). MP4, MOV und M4A werden immer mit Faststart geschrieben. |
| Video | Codec H.264, H.265, ProRes, DNxHD oder DNxHR; je nach Codec Bittiefe, Bitratenmodus, „Bitrate (Mbit/s)“, „Höchstrate (Mbit/s)“, Qualität oder ProRes-Profil, DNxHD-Klasse bzw. DNxHR-Profil. Dazu Bildgröße (Breite und Höhe), Werte „ohne Quelle“ für Quellen ohne Bild, Einpassung („Mit Balken auffüllen“, „Skalieren und beschneiden“, „Auf Bildgröße verzerren“), Scan, Farbraum und Timecode. Bildrate und Scan bieten nur Werte an, die zu Codec und DNxHD-Klasse passen (z. B. 185x: 25). Unter „Erweitert“: „Puffer (Mbit)“ („auto“ oder eine Zahl; „auto“ = 2 × Bitrate), CPU-Preset und NVENC-Preset. |
| Audio | Codec AAC oder PCM, „Bitrate (kbit/s)“ bzw. Bittiefe, Abtastrate, Spuren, Anzahl und Belegung. |

Bitraten gibst Du als Zahl ein, mit Komma oder Punkt (z. B. `10` oder `0,5`). Ändert sich eine Auswahl, passen sich abhängige Felder an; neu eingeblendete Felder erhalten ihren Standardwert. Die Maske prüft jede Eingabe sofort; „Anlegen“ und „Speichern“ sind erst frei, wenn alle Angaben gültig sind.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Analyse

Kategorie „Medien“.

Prüft die Datei des Assets nach dem Prüfplan der Variante. Wähle je Zeile ein „Prüftool“ und ein „Profil“; über „Muss scheitern“ legst Du fest, ob ein Fehlschlag erwartet wird. Die Prüfungen laufen der Reihe nach. Profile legst Du auf der Seite „Module“ an. Der Baustein hat die Ausgänge „Bestanden“, „Nicht bestanden“ und „Fehler“. Den Prüfbericht findest Du im Asset-Detail unter „Prüfberichte“.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Sammelpunkt

Kategorie „Steuerung“.

Hält das Asset an, bis alle aus ihm entstandenen Assets erledigt sind. Sind alle erledigt, läuft es über „Weiter“; ist ein entstandenes Asset fehlgeschlagen, läuft es über „Fehler“.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Löschen

Kategorie „Dateien“.

Löscht die Datei oder den Ordner des Assets oder einen Pfad aus einem Metadatum – nur unterhalb des erlaubten Bereichs. Stelle „Erlaubter Bereich“ auf einen vorhandenen Ordner. Gelöscht wird nur ein Zielpfad innerhalb dieses Ordners, nicht der Ordner selbst; Pfade außerhalb oder über Verknüpfungen werden nicht gelöscht. „Was löschen“ wählt die Datei oder den Ordner des Assets oder einen Pfad aus einem Metadatum.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Prioliste

Kategorie „Daten“.

Liste von Einträgen mit Namen, z. B. „Kollektion Nord“, „Kollektion Süd“. Die Position in der Liste ist die Priorität (Spalte „Prio“). Kein Eingang; der Ausgang „Prioliste“ wird zusätzlich zum Asset-Fluss mit dem Eingang des Moduls verbunden, das die Assets danach verarbeiten soll.

- In den Moduleinstellungen: „Eintrag hinzufügen“, Name direkt bearbeiten, Pfeile zum Hoch- und Runtersetzen.
- Drei-Punkte-Menü: „Bearbeiten“ (noch nicht verfügbar) und „Entfernen“.
- Namen sind Pflicht und eindeutig (Groß-/Kleinschreibung zählt nicht).

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Beispielablauf

Watchfolder → Transcode (3 Ausgänge) → je Ausgang Verschieben; „Original“ → Sammelpunkt → Löschen. Die Quelldatei wird erst gelöscht, wenn alle erzeugten Dateien verschoben sind.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

## Einstellungen

### Einstellungsseite

Die Seite „Einstellungen“ speichert in die Datenbank. „Speichern“ steht ganz links in der Hauptmenüleiste (danach „Backup erstellen“, „Backup einspielen“, „Update einspielen“ und „Server neu starten“) und speichert alle Einstellungsabschnitte einschließlich Backup; nach Erfolg erscheint einmal „Gespeichert“. „Speichern“ ist nur aktiv, wenn in mindestens einem Einstellungsabschnitt Änderungen vorliegen.

| Einstellung | Bedeutung | Standard |
|---|---|---|
| Dateiserver | Je Server Name, Rechnername oder IP-Adresse (z. B. `10.20.30.40`), Benutzername und Passwort; höchstens 20 Einträge. Unter Linux sind Zugangsdaten Pflicht: Marathon hängt die Freigaben ohne Eingriff ins Betriebssystem unter `/mnt/marathon/<adresse>/<freigabe>` ein. Der Datei-Dialog zeigt die Freigaben unter `\\<Adresse>`; angezeigt wird nur der Name. | aus `[folder_dialog] servers` |
| Proxy & HTTPS: Öffentliche Adresse | Adresse, unter der Marathon erreichbar ist (nur `https://`, ohne Pfad) | aus `[proxy] public_url` |
| Proxy & HTTPS: Proxy verwenden | An: Ein externer Reverse-Proxy übernimmt HTTPS; aus: mitgelieferter Proxy | aus `[proxy] builtin` (umgekehrt) |
| Proxy & HTTPS: Proxy | IP-Adressen externer Proxys, durch Komma getrennt | aus `[proxy] trusted_proxies` |
| Anmeldung: Erlaubte E-Mail-Domains | Domains für die Selbstregistrierung, exakt (Subdomains einzeln eintragen), durch Komma getrennt | leer; nur unter Einstellungen → Anmeldung gepflegt |
| Mailversand: SMTP-Server | SMTP-Rechnername oder IP-Adresse; leer = Mailversand aus | leer |
| Mailversand: Port | SMTP-Port (1–65535) | 587 |
| Mailversand: Benutzername | Anmeldename; leer = ohne Anmeldung | leer |
| Mailversand: Verschlüsselung | Keine, STARTTLS oder SSL/TLS | STARTTLS |
| Mailversand: Absenderadresse | Adresse, die als Absender verwendet wird | leer |
| Mailversand: Absendername | Anzeigename des Absenders | Marathon |
| Mailversand: Passwort | SMTP-Passwort; nur lokal gespeichert, nicht im Repo | `.data/smtp.pass` |
| Mailversand: Versandart | SMTP oder Microsoft 365 | SMTP |
| Mailversand: Tenant-ID | Microsoft-365-Tenant als ID oder Domain | leer |
| Mailversand: Client-ID | Anwendungs-ID der App-Registrierung | leer |
| Mailversand: Zertifikat | Zertifikat für die Anmeldung bei Microsoft 365 (erzeugen, herunterladen, aktivieren, löschen); nur lokal gespeichert, nicht im Repo | `.data/microsoft365.json` |
| Mailversand: Rückleitungsadresse | nur lesbar; mit „Kopieren“ in die Zwischenablage übernehmen und in der App-Registrierung als Umleitungs-URI („Web“) eintragen | aus der öffentlichen Adresse |
| Mailversand: Testmail an | Empfängeradresse für „Testmail senden“; verwendet die gespeicherten Einstellungen; wird nicht gespeichert | kein Standard |

- Einrichtung des Mailversands siehe [Mailversand einrichten](#mailversand-einrichten).
- Ist Windows bereits mit einem anderen Konto am Dateiserver angemeldet (Fehler 1219), trennt Marathon `\\server\IPC$` und meldet sich einmal neu an. Bleibt der Kontokonflikt bestehen, erscheint „Anmeldung an {server} nicht möglich: Windows ist bereits mit einem anderen Konto verbunden“.
- Änderungen unter „Proxy & HTTPS“ gelten nach einem Neustart des Servers. „Server neu starten“ in der Hauptmenüleiste öffnet ein Panel mit Auswirkungshinweis, „Abbrechen“ und „Neu starten“ (rot).

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Backup

Admins richten das Backup unter **Einstellungen → Backup** ein.

- **Backup-Ordner:** absoluten Pfad angeben, zum Beispiel `\\server\backup\marathon`. Auch unter Linux darf der Ordner ein UNC-Pfad eines eingetragenen Dateiservers sein. Den Pfad direkt eingeben oder mit „Durchsuchen …“ auswählen.
- **Zeitplan und Aufbewahren:** Zeitplan festlegen und die Zahl der aufzubewahrenden automatischen Backups wählen. Für Auto-Backups genügen Backup-Ordner und Zeitplan; ein Passwort ist optional. Ältere automatische Backups werden gelöscht; manuelle Backups bleiben erhalten.
- **Backup-Passwort:** optional. Das Backup enthält Passwörter und Schlüssel. Ein Backup-Passwort wird dringend empfohlen. Mit gesetztem Passwort wird jede Backup-Datei verschlüsselt; ohne Passwort bleibt sie unverschlüsselt. „Passwort entfernen“ öffnet ein Seitenpanel mit „Abbrechen“ und „Entfernen“ (rot).
- **Backup erstellen:** steht in der Hauptmenüleiste und erstellt ohne Pop-up ein manuelles Backup im eingestellten Ordner. Ohne Backup-Ordner ist die Aktion gesperrt und zeigt den Grund als Tooltip.

**Backup-Dateien:** Die Dateien heißen `marathon-backup-<dev|prod>-<YYYYMMDDTHHMMSSZ>-<auto|manual>.mbak`. Sie enthalten die Datenbank mit Workflows, Assets, Zuständen, Nutzern, Sitzungen und Einstellungen sowie – sofern vorhanden – die lokale Konfiguration `config/marathon.local.toml`, das SMTP-Passwort, Proxy-Zertifikate und den Worker-Client. Bei Dev kommen vorhandene Update-Signierschlüssel hinzu. Nicht enthalten sind der Programmstand, `config/marathon.toml`, `.venv`, `.tools`, das Backup-Passwort, Logdateien, `.data/update/` und Mediendateien auf Freigaben.

**Backup einspielen:**

- „Backup einspielen“ in der Hauptmenüleiste öffnet ein Seitenpanel mit dem Hinweis „Backup einspielen? Die gewählten Teile werden ersetzt, Marathon startet danach neu. Laufende Jobs des Server-Workers werden abgebrochen.“, „Backup-Datei“, „Durchsuchen …“, „Abbrechen“ und „Backup einspielen“.
- Der Datei-Dialog zeigt `.mbak`-Dateien und lässt Ordner sichtbar; er startet im Backup-Ordner, sofern dieser auf einem eingetragenen Dateiserver liegt. Auch die Backup-Datei zum Einspielen darf unter Linux ein UNC-Pfad eines eingetragenen Dateiservers sein.
- Wähle **Einstellungen** und/oder **Daten**. Für ein verschlüsseltes Backup gib das zugehörige Passwort ein; bei einem unverschlüsselten Backup ist kein Passwort nötig und das Passwortfeld erscheint nicht.
- „Abbrechen“ schließt das Panel jederzeit. Nach dem Absenden läuft das Einspielen weiter, auch wenn das Panel geschlossen wird; beim Schließen wird das Restore-Passwort geleert. Der Status erscheint unter „Backup“ in den Einstellungen.
- Vor dem Einspielen sichert Marathon den aktuellen Datenbankstand und die betroffenen Einstellungsdateien unter `.data/restore/before/`; eine dortige frühere Sicherung wird ersetzt. Das Protokoll steht in `.data/restore/restore.log`.
- Für einen Rechnerwechsel muss der feste Dienstname in `public_url` erhalten bleiben und auf den neuen Rechner zeigen.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

## Konfiguration

Datei `config/marathon.toml`; lokale Abweichungen kommen nach `config/marathon.local.toml`:

| Eintrag | Bedeutung | Standard |
|---|---|---|
| `host` | Adresse, an der der Server erreichbar ist. `0.0.0.0` macht ihn im lokalen Netz erreichbar. | `127.0.0.1` |
| `port` | Port des Servers | `8080` |
| `[database] host` | Adresse, an der die Datenbank lauscht | `127.0.0.1` |
| `[database] port` | Port der Datenbank | `5433` |
| `[database] name` | Name der Datenbank | `marathon` |
| `[database] user` | Datenbank-Benutzer; wird beim ersten `build.py` angelegt | `marathon` |
| `[engine] tick_interval_s` | Takt der Engine in Sekunden (0.05–10) | `0.5` |
| `[engine] poll_timeout_s` | So lange hält der Server die Anfrage eines Workers offen (1–60 s) | `25` |
| `[engine] worker_timeout_s` | Ohne Meldung gilt ein Worker danach als ausgefallen (10–600 s) | `30` |
| `[engine] pickup_timeout_s` | Abhol-Frist für zugeteilte Jobs (1–600 s) | `10` |
| `[engine] max_attempts` | Unterbrochene Versuche je Asset und Modul (1–10) | `3` |
| `[server_worker] enabled` | Server-Worker mit dem Server starten | `true` |
| `[folder_dialog] servers` | Dateiserver für den Datei-Dialog ab Werk: Liste aus `{ name = "…", address = "…" }`, höchstens 20. | `[]` |
| `[proxy] public_url` | Adresse, unter der Marathon erreichbar ist (nur `https://`, ohne Pfad); bestimmt Zertifikat und Port des mitgelieferten Proxys | `"https://localhost"` |
| `[proxy] builtin` | Mitgelieferten Proxy (Caddy) starten; `false` = externer Reverse-Proxy | `true` |
| `[proxy] trusted_proxies` | IP-Adressen externer Reverse-Proxys; bei `builtin = true` gilt `127.0.0.1` automatisch | `[]` |
| `[worker_client] require_admin_approval` | `true` = einen neu angemeldeten Worker-Client muss ein Admin einmal mit „Zulassen“ freigeben; `false` = sofort zugelassen | `true` |
| `[worker_client] control_session_hours` | So lange gilt die Worker-Einstellungsseite nach „Worker-Einstellungen öffnen“ (1–168 Stunden) | `12` |
| `[edit_lock] ttl_s` | Bearbeitungssperre verfällt nach so vielen Sekunden ohne Lebenszeichen (30–3600) | `120` |
| `[client_build] sign_command` | Befehl zum Signieren der Worker-Client-Exe als Liste, `{file}` = Pfad der Exe; leer = nicht signieren | `[]` |

`[folder_dialog] servers` und die `[proxy]`-Einträge sind Standardwerte: Sie gehen beim Start mit `python run.py` in die Datenbank, solange dort noch kein Wert steht. Danach gilt die Datenbank; geändert wird in den Einstellungen. `[server_worker] enabled`, `host`, `port`, `[worker_client]` und `[client_build]` gelten immer aus der Datei.

`name` und `user` erlauben nur Kleinbuchstaben, Ziffern und `_`. Den Benutzer nach dem Einrichten nicht mehr ändern, sonst die Datenbank zurücksetzen.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

## HTTPS und Zertifikate

Marathon selbst spricht nur HTTP auf `host`/`port` und liegt immer hinter einem Proxy, der HTTPS übernimmt.

- **Mitgelieferter Proxy (Standard):** Der Server startet Caddy aus `.tools/caddy` und beendet ihn mit dem Server. Caddy lauscht nur auf dem Port der öffentlichen Adresse (ab Werk 443) und stellt das Zertifikat für deren Rechnernamen aus seiner eigenen Zertifizierungsstelle aus; die Zertifikate erneuert Caddy selbst. Andere Namen oder IP-Adressen erhalten keine Verbindung. Daten in `.cert/`, Ausgaben in `.data/caddy.log`.
- **Stammzertifikat:** `.cert/caddy/pki/authorities/local/root.crt` (entsteht beim ersten Start, gilt 10 Jahre). Import siehe [Stammzertifikat auf weiteren Rechnern](#stammzertifikat-auf-weiteren-rechnern).
- **Externer Reverse-Proxy:** In den Einstellungen „Proxy verwenden“ anhaken, die IP-Adresse des Proxys unter „Proxy“ eintragen und ggf. die öffentliche Adresse anpassen; dann den Server neu starten. Läuft der Proxy auf einem anderen Rechner, in `config/marathon.toml` `host = "0.0.0.0"` setzen. Der Proxy muss `X-Forwarded-Proto` setzen, Anfragen länger als `poll_timeout_s` offen halten und den Live-Kanal ungepuffert durchreichen.
- **Umleitung:** Anfragen, die Marathon über HTTP oder einen anderen Rechnernamen erreichen, werden auf die öffentliche Adresse umgeleitet.
- **Worker** verbinden sich nur über `https://` und prüfen das Zertifikat gegen den Zertifikatsspeicher des Systems; mit `--ca-file <datei>` stattdessen nur gegen diese Datei. Die Prüfung lässt sich nicht abschalten. Der Worker-Client prüft gegen das beim Bauen eingebettete Stammzertifikat (ohne eingebettetes Zertifikat gegen den Zertifikatsspeicher des Systems). Der Server-Worker nutzt die öffentliche Adresse; mit dem mitgelieferten Proxy prüft er gegen dessen Stammzertifikat, sonst gegen den Zertifikatsspeicher des Systems.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

## Updates

Aktualisiere Server und Worker-Client immer gemeinsam. Den Gesamtablauf von Dev nach Prod zeigt [Prod einrichten](#prod-einrichten).

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Update-Paket bauen

In Dev:

1. Den Signierschlüssel bei Bedarf mit `python build.py --package-key` erzeugen und den ausgegebenen öffentlichen Schlüssel in Prod unter `[packages] trusted_keys` eintragen.
2. `app_version` prüfen: Sie steht bis zum Produktivbetrieb auf `2.0.0`; danach erhöht jede Iteration die letzte Stelle (`2.0.1`, `2.0.2`, …).
3. Die Änderungen committen; vor dem Paketbau müssen sie committet sein.
4. Das signierte Paket mit `python build.py --update-package` bauen. Es liegt danach unter `.data/packages/out/marathon-<version>.mpkg`.

Unter Windows enthält das Paket den allgemeinen Worker-Client und die Laufzeit `marathon-runtime`. Auf anderen Systemen erscheint „  Hinweis: Kein Worker-Client im Paket (nur unter Windows baubar)“. Serverdaten werden beim Download ergänzt; bestehende Clients behalten beim Update ihre gespeicherten Serverdaten.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Update einspielen

In Prod „Update einspielen“ über die Hauptmenüleiste der Einstellungen öffnen und das `.mpkg`-Paket im Panel wählen. Das Panel kann jederzeit geöffnet werden. „Abbrechen“ schließt das Panel und bricht auch einen laufenden Upload ab; ein wartendes Update lässt sich dort mit „Update abbrechen“ zurücknehmen. Marathon installiert das Update und startet danach neu.

Ein unter Windows gebautes Paket enthält den allgemeinen Worker-Client; Linux-Prod stellt ihn nach dem Einspielen mit der eigenen Serveradresse zum Download bereit.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Worker-Client aktualisieren

Nach einem eingespielten Update kann der Server eine passende, neuere Worker-Client-Version anbieten. Der Client prüft die Prüfsumme, lässt eigene Jobs auslaufen, startet neu und fällt bei fehlgeschlagenem Start auf die vorherige Version zurück. Der manuelle Knopf „Version ausrollen“ ist noch nicht verfügbar.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

## Konsolenbefehle

### Dev

| Befehl | Wirkung |
|---|---|
| `python build.py` | Alles installieren, Datenbank-Ordner anlegen, die Oberfläche und (unter Windows) den Worker-Client bauen |
| `python build.py --test` | Nur die Testumgebung einrichten und die Testbefehle ausgeben |
| `python build.py --client` | Den allgemeinen Worker-Client bauen (nur Windows); Serverdaten werden erst beim Download ergänzt |
| `python build.py --package-key` | Signierschlüssel für Update-Pakete anlegen oder anzeigen; den öffentlichen Schlüssel in Prod vertrauen |
| `python build.py --update-package` | Signiertes Update-Paket aus dem committeten Dev-Stand bauen; unter Windows mit Worker-Client und Laufzeit, sonst ohne Worker-Client |
| `python build.py --update-package --no-runtime` | Update-Paket ohne Worker-Laufzeit bauen; `--no-runtime` nur zusammen mit `--update-package` verwenden |
| `python build.py --update-finish --wheels <PFAD>` | Update offline abschließen; wird vom Updater aufgerufen |
| `python run.py` | Datenbank und Server starten |
| `python run.py --dev` | Datenbank, Server und Live-Vorschau starten |
| `python run.py --trust` | Stammzertifikat des mitgelieferten Proxys für den angemeldeten Benutzer importieren (Windows); unter Linux Pfad und Vorgehen anzeigen |
| `python run.py --tray` | Server und Datenbank mit Tray-Symbol starten (nur Windows); Log: `.data/run.log`, vorheriges Log: `.data/run.log.1` |
| `python run.py admin-code` | Admin-Code und vollständige Anmeldeadresse ausgeben; startet die Datenbank bei Bedarf und stoppt sie danach wieder, wenn dieser Befehl sie gestartet hat |
| `python run.py test-dummy-code` | Test-Dummy-Code und vollständige Anmeldeadresse ausgeben; startet die Datenbank bei Bedarf und stoppt sie danach wieder, wenn dieser Befehl sie gestartet hat |
| `python run.py mail-test <adresse>` | Testmail senden; startet die Datenbank bei Bedarf und stoppt sie danach wieder, wenn dieser Befehl sie gestartet hat |
| `python run.py root-ca` | Stammzertifikat des mitgelieferten Proxys ausgeben; startet die Datenbank nicht |
| `stop` + Enter (während `python run.py` läuft) | Server, Proxy und Datenbank beenden; Strg+C nur als Notfall-Abbruch |
| `restart` + Enter (während `python run.py` läuft) | Server sauber neu starten; die Datenbank läuft weiter |
| `admin-code` + Enter (während `python run.py` läuft) | Admin-Code und vollständige Anmeldeadresse für das Konto „Server“ ausgeben; keine Zieladresse angeben |
| `test-dummy-code` + Enter (während `python run.py` läuft) | Test-Dummy-Code und vollständige Anmeldeadresse ausgeben, Konto bei Bedarf anlegen; keine Zieladresse angeben |
| `help` + Enter (während `python run.py` läuft) | Konsolenbefehle anzeigen |
| `python build.py --help` / `python run.py --help` | Hilfe anzeigen |

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Prod unter Windows

Das Tray-Menü enthält „Marathon öffnen“, „Admin-Code anzeigen“, „Test-Dummy-Code anzeigen“, „Neu starten“, „Log öffnen“ und „Beenden“ sowie die Statuszeile „Status: {zustand}“. Stoppen und Neustarten erfolgen über das Tray-Menü.

Für Befehle wie `marathon.cmd admin-code`, `marathon.cmd test-dummy-code`, `marathon.cmd root-ca`, `marathon.cmd mail-test <adresse>` und `marathon.cmd --help` nutze `marathon.cmd` im Installationsordner. Die Code-Befehle geben den Code samt vollständiger Anmeldeadresse aus; die Adresse stammt aus **Einstellungen → Proxy & HTTPS → Öffentliche Adresse**.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Prod unter Linux

Außer `help` benötigen die Befehle root. `sudo marathon help` zeigt diese Übersicht:

```text
Befehle (mit sudo):
  status               Zustand des Dienstes anzeigen
  start                Dienst starten
  stop                 Server und Datenbank beenden
  restart              Server sauber neu starten; die Datenbank läuft weiter
  logs                 Laufende Ausgabe des Dienstes anzeigen
  admin-code           Admin-Code und vollständige Anmeldeadresse ausgeben (15 Minuten gültig)
  test-dummy-code      Test-Dummy-Code und vollständige Anmeldeadresse ausgeben (15 Minuten gültig)
  root-ca              Stammzertifikat des mitgelieferten Proxys ausgeben
  mail-test <adresse>  Testmail senden
  help                 Diese Übersicht anzeigen
```

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

## Entwicklung

Hinweise für Co-Agenten stehen in `AGENTS.md`.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Live-Vorschau

Änderungen unter `ui/src` erscheinen sofort im Browser, ohne neu zu bauen. Datenbank und Server laufen mit.

```bash
python run.py --dev
```

Oberfläche öffnen: http://127.0.0.1:5173

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Tests

Testumgebung einrichten (ohne Datenordner, UI-Build und Worker-Client); am Ende stehen die Testbefehle:

```bash
python build.py --test     # Windows
python3 build.py --test    # Linux
```

```bash
.venv\Scripts\python -m pytest -q -n auto                     # Windows, Gesamtsuite parallel
.venv/bin/python -m pytest -q -n auto                          # Linux
.tools\node\node.exe --test "ui/tests/*.test.mjs"              # Prüfregeln der Oberfläche (Windows)
.tools/node/bin/node --test "ui/tests/*.test.mjs"              # Linux
```

Die Datenbank-Tests starten eigene, temporäre PostgreSQL-Server mit den Programmen aus `.tools/postgres` und räumen sie danach wieder ab.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Datenbank zurücksetzen

Löscht alle Daten: Server beenden, Ordner `.data` löschen, `python build.py` ausführen, dann `python run.py`.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)

### Projektstruktur

```
build.py               Einrichten und Bauen
run.py                 Starten
config/marathon.toml   Server-, Datenbank-, Engine-, Server-Worker-, Dateiserver-, Proxy-, Worker-Client- und Client-Bau-Einstellungen
requirements/          Python-Abhängigkeiten (server.txt, client.txt, client-build.txt)
marathon/common/       Gemeinsame Grundlage (Version)
marathon/worker/       Worker-Laufzeit (python -m marathon.worker)
marathon/client/       Worker-Client für Windows (Tray, Installation, Verfügbarkeit, Zusatzprogramme, Update)
marathon/modules/      Module (je Ordner ein Modultyp, z. B. watchfolder/; _job.py Ausführungsvertrag, _files.py Datei-Helfer)
marathon/server/       Server; static/ enthält die gebaute Oberfläche
  engine/              Engine: Weiterleiten, Jobs, Takt, Watchfolder-Scans, Worker-Protokoll
  api/                 API-Bereiche (/api/v1)
  db/                  Datenbank: Verbindung, Migrationen, Abfragen
ui/                    Quellcode der Oberfläche
  src/app/             Rahmen, Navigation, Routen
  src/theme/           Farben, Schrift, Status-Farben (zentral)
  src/components/      Wiederverwendbare Bausteine
  src/data/            Datenschicht (Zugriff auf die API)
  src/pages/           Seiten
  src/features/        Asset-Liste, Node-Editor
tests/                 Automatische Tests
docs/mission_log.md    Planung und Fortschritt der Releases
docs/spec/             Vertrag (Architektur und Schnittstellen), Einstieg index.md
AGENTS.md              Hinweise für Co-Agenten (Setup, Tests, Konventionen)
```

Lokal erzeugte Ordner (nicht im Repo): `.venv`, `.tools`, `.build`, `.data`, `.cert`, `ui/node_modules`, `marathon/server/static`.

[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)
