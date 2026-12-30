
Prüfplan Martin

Logik, Rechte, Zählregeln und Schnittstellen sichern die automatischen Tests. Hier steht nur, was kein Test zeigen kann: Bedienung, Darstellung, Verständlichkeit und Verhalten auf echten Windows-Rechnern. Es gibt keine Klickfolgen. Sieh Dir den Bereich an, wie Du ihn im Alltag nutzen würdest; was anders ist als erwartet, kommt unter „Änderungen Martin“.

- [ ] **Release Bug Report & Nachtrag Anmeldung**
  - Bug-Report als Test-Dummy und als Admin senden; danach ohne Empfänger (kein Admin außer „Server“, dort keine Adresse) das Formular öffnen. Beim Konto „Server“ eine Adresse hinterlegen und wieder leeren. Bug-Report-, Anmelde-, Einladungs- und Testmail in Outlook (Desktop und Web) und auf dem Handy ansehen, hell und dunkel.
  - Worauf achten: Ist das Logo überall zu sehen, sitzt es mittig und wirkt die Karte ohne dunkle Fläche dahinter? Ist der Bug-Report in der Mail gut lesbar? Sind die drei Textfelder groß genug und ist der rote Hinweis verständlich? Passen lange Geräteangaben unter „Verbindungen“ ohne Scrollbalken? Ist das Feld „Testmail an“ immer leer, auch mit Autofill des Browsers?

- [ ] **Anmeldung & Nutzer**
  - Mit neuem Konto anmelden (Namensabfrage), mit bestehendem Konto anmelden; `admin-code` und `test-dummy-code` in der Konsole ausgeben und die angezeigte Adresse öffnen; auf der Seite „Nutzer“ ein Konto öffnen, Name und E-Mail ändern, einzelne Verbindungen abmelden; jemanden einladen. Anmelde-, Einladungs- und Testmail in Outlook (Desktop und Web) und auf dem Handy ansehen, auch im dunklen Modus.
  - Worauf achten: Wirkt die Anmeldeseite stimmig zu den übrigen Seiten? Ist in den Mails klar, dass sie von Marathon kommen? Lässt sich der Code bequem kopieren? Sind die Geräteangaben verständlich (Comet, Edge, Firefox, Windows 10/11)?

- [ ] **Feinschliff Mailversand & Checkboxen**
  - Einstellungen → Mailversand mit SMTP und mit Microsoft 365 ansehen; „Rückleitungsadresse“ kopieren und in ein Textfeld einfügen; eine Testmail senden. Danach „Automatisch sichern“, „Proxy verwenden“, „Zeitgesteuert starten“ in den Workflow-Eigenschaften, Ein/Aus-Einstellungen in Moduleinstellungen und Presets sowie „Backup einspielen“ mit verschlüsseltem Backup ansehen.
  - Worauf achten: Wirken die Abstände unter Mailversand gleichmäßig? Ist klar, dass die Rückleitungsadresse nicht bearbeitbar ist? Sitzen alle Checkboxen sauber auf Höhe ihrer Beschriftung?

- [ ] **Mailversand Microsoft 365 mit Zertifikat** – *Prüfung im echten Tenant; in der Entwicklung nicht durchgeführt*
  - App-Registrierung laut README anlegen (ohne Client-Secret), unter Einstellungen → Mailversand „Microsoft 365“ wählen, Tenant-ID und Client-ID speichern, ein Zertifikat mit 1 Jahr Laufzeit erzeugen, herunterladen und in Entra unter „Zertifikate & Geheimnisse“ → „Zertifikate“ hochladen, „Mit Microsoft 365 verbinden“ mit `marathon@looks.film` und MFA; danach Testmail an eine interne und eine externe Adresse, Anmeldecode anfordern, Server neu starten und erneut eine Testmail senden. Dann erneut „Zertifikat erzeugen“ → „OK“, das neue Zertifikat herunterladen, in Entra hochladen, „Aktivieren“, Testmail; das alte Zertifikat in Entra löschen, Testmail. Zum Schluss ein weiteres Zertifikat erzeugen und wieder „Löschen“. Zum Schluss „Trennen“ und Versandart zurück auf SMTP.
  - Erwartet: Der Fingerabdruck in Marathon stimmt mit dem in Entra überein. Das Popup schließt sich nach der Zustimmung, „Verbunden als marathon@looks.film“ und „Microsoft 365 verbunden“ erscheinen. Die Mails kommen mit dem Anzeigenamen des Postfachs an und fehlen in „Gesendete Elemente“. Nach Neustart und nach „Aktivieren“ wird ohne neue Anmeldung gesendet. Nach „Trennen“ steht „Nicht verbunden“; mit SMTP funktioniert der Versand wie vorher.
  - Worauf achten: Ist die Einrichtung mit README und den Feldnamen ohne Hilfe machbar? Ist die Meldung verständlich, wenn das Zertifikat in Entra fehlt („Client-ID oder Zertifikat ungültig“)? Wirkt die Zertifikatliste aufgeräumt, auch in einem schmalen Fenster (Knöpfe in der Zeile darunter)?

- [ ] **Hinweis zum Zertifikat** – *Sichtprüfung erst mit einem Zertifikat, das in höchstens 30 Tagen abläuft*
  - Banner als Admin und als Nutzer auf mehreren Seiten ansehen, auch mit offenem Seitenpanel und Dialog.
  - Worauf achten: Ist das Banner deutlich, aber nicht zu hoch? Verdeckt es nichts und bleibt es über Panels und Dialogen sichtbar? Sind beide Texte verständlich?

- [ ] **Speichern nur mit Änderungen (B5)**
  - Einstellungen, Moduleinstellungen, Profile, Presets und die übrigen Stellen mit „Speichern“ oder „… aktualisieren“ öffnen: ohne Änderung gesperrt; nach einer Änderung aktiv; Änderung zurückgenommen wieder gesperrt; nach dem Speichern gesperrt.

- [ ] **Nacharbeiten Look&Feel 4**
  - „Profil aktualisieren“ und „Neues Profil anlegen“: Die Seite bleibt offen, danach sind Knopf und „Verwerfen“ gesperrt; „Zurück“ führt zu den Moduleinstellungen.
  - Auf „Assets“ ist vom Editor nichts zu sehen, auch mit ungespeicherten Änderungen.
  - Editor: Ein Klick auf ein Modul zentriert; ein Modul ziehen verschiebt es nur, ohne Auswahl und Zentrieren.
  - Workflow ändern, nach „Assets“ wechseln: „ungespeichert“ steht in der Leiste, zurück in „Bearbeiten“ ist die Änderung da und lässt sich speichern; Ansicht und Auswahl sind unverändert.

- [ ] **Nacharbeiten Look&Feel 3**
  - Profil auf der Seite „Module“ und in „Profil bearbeiten“ ändern: „Speichern“ bzw. „Profil aktualisieren“ ist sofort klickbar; ein falscher Wert zeigt seinen Fehler am Feld.
  - Moduleinstellungen: Preset ändern, „Preset aktualisieren“, danach ist „Verwerfen“ gesperrt; weiter ändern und „Verwerfen“ führt auf den Stand nach „Preset aktualisieren“ zurück. Dasselbe mit „Profil aktualisieren“.
  - Danach „Verwerfen“ in der Hauptmenüleiste: Das Modul trägt wieder den alten Stand und zeigt den Hinweis mit „Übernehmen“.

- [ ] **Nacharbeiten Transcode & Look&Feel**
  - Als Test-Dummy: Preset am Modul löschen bzw. die Freigabe entziehen lassen; Hinweis, Preset-Auswahl und „Neues Preset anlegen“ mit gleichem Namen prüfen.
  - Als Admin eine Preset-Freigabe entziehen bzw. den Besitzer wechseln, wenn der Empfänger einen Workflow damit geteilt bekommen hat: Ist die Rückfrage „Freigaben entziehen?“ verständlich?
  - Seite „Module“: Ein Klick auf den Namen eines Presets oder Profils wählt genau diese Zeile und öffnet sie.
  - Moduleinstellungen und „Profil bearbeiten“: „Verwerfen“ ist nur bei ungespeicherten Änderungen aktiv und setzt auf den gespeicherten Stand zurück; geschlossen wird per Klick in den Editor.


- [ ] **Release Dateiserver-Zugang & Feinschliff** – *Prüfung auf echten Systemen; in der Entwicklung nicht durchgeführt*
  - [ ] Windows-Server: Windows mit einem anderen Konto am Server verbinden (1219), Dateiserver-Zugang in Marathon prüfen; erneute Anmeldung und gegebenenfalls die Meldung zum Kontokonflikt prüfen.
  - [ ] Linux-Server: Dateiserver mit Adresse, Benutzername und Passwort eintragen; die Prüfung zeigt Freigaben, der Datei-Dialog Freigaben und Ordner.
  - [ ] Backup nach `\\srv\backup` erstellen und von dort einspielen.
  - [ ] P21: Einen Linux-Server-Worker-Job auf `\\srv\media\…` ohne manuelle Pfadzuordnung ausführen, auch mit abweichender Groß-/Kleinschreibung des Servernamens; den Vorrang einer gespeicherten Zuordnung prüfen.
  - [ ] Zugangsdaten ändern; beim nächsten Zugriff werden die neuen Daten verwendet.
  - [ ] Installer auf Debian/Ubuntu und Fedora prüfen, einmal ohne Internet: Hinweis auf fehlende Pakete und nachträgliche Installation prüfen.
  - [ ] Im Installer mit Strg+C abbrechen und den Rückbau prüfen.
  - [ ] Editor: Linien liegen unter Modulen, Umhängen funktioniert und die Auswahl hebt nichts an.
  - [ ] Build unter Windows mit gesperrtem Ordner wiederholen und die Wiederholung prüfen.
  - Bekannte Grenzen: Eine fehlende Freigabe meldet „nicht lesbar“ statt „nicht gefunden“. Die Windows-Anmeldung im Datei-Dialog liegt außerhalb der 10-s-Frist (Backlog).

- [ ] **Feinschliff Module**
  - Teilen: eigene Presets und Profile teilen nur zur „Verwendung“; als Test-Dummy lassen sich geteilte Einträge weder teilen noch als Basis für ein neues Preset nutzen (Standard-Presets schon). Als Admin im Teilen-Dialog den Besitzer wechseln; bei Einträgen von „Server“ ist das Feld gesperrt. Mehrere Einträge gemeinsam teilen und „Unterschiedlich“ ansehen.
  - Regel W: einen Workflow mit einem nicht freigegebenen Preset teilen, duplizieren oder ein solches Preset in einen geteilten Workflow einfügen – die Meldung nennt das Preset; ist die Meldung verständlich?

- [ ] **Release Profile & Presets**
  - Profile: Auf der Seite „Module“ bei „Transcode“ und den Analyse-Bausteinen die Tabelle „Profile“ mit „Neues Profil“ nutzen; als Test-Dummy ein eigenes Profil anlegen und „Zur Verwendung“ teilen. Ein Profil ändern, im Workflow „Übernehmen“ wählen; ein Profil löschen, der Workflow läuft weiter. Bestehende Workflows mit den alten Profilen zeigen „Profil fehlt“, bis ein Profil gewählt ist.

- [ ] **Release UI-Überarbeitung 1: System & Worker-Client**
  - Auf der Worker-Seite und in den Worker-Einstellungen die Knöpfe und Symbole prüfen; in Workflows bleiben „Pause“ und „Stopp“ unverändert.
  - Das Update-Paket aus Windows-Dev enthält den allgemeinen Client ohne Serverdaten. Ein bereits installierter Client behält beim Update seine gespeicherten Serverdaten.
  - Auf Linux-Prod über die Download-Seite einen Client laden und prüfen, dass er mit Adresse und gegebenenfalls Stammzertifikat dieses Servers arbeitet.
  - Ohne Backup-Ordner ist „Jetzt sichern“ gesperrt; mit eingetragenem Ordner lässt sich auch ohne Passwort sichern. Das unverschlüsselte Backup nach Auswahl und beim Verlassen des Dateifelds prüfen; „Einspielen“ bleibt bis zur erfolgreichen Prüfung gesperrt, Passwortfelder bleiben ausgeblendet und „Unverschlüsseltes Backup – kein Passwort nötig“ erscheint.
  - Ein verschlüsseltes Backup einspielen und prüfen, dass Passwortfelder angezeigt werden. Passwort setzen und über „Passwort entfernen“ mit der Rückfrage „Backup-Passwort entfernen? Künftige Backups werden unverschlüsselt gespeichert.“ wieder entfernen.


- [ ] **P1 Echtbetrieb auf Windows** – *Muss vor dem Prod-Betrieb, passt zur Abnahme von Dev & Prod*
  - Server und mindestens ein Worker-Client auf getrennten Rechnern, ein langer Kopierjob. Den Worker-Client im Task-Manager beenden, später den Server neu starten.
  - Erwartet: Es geht nichts verloren. Das Asset läuft weiter oder steht nach drei Abbrüchen am selben Modul mit Log auf *Fehlgeschlagen*. Der Server läuft weiter.
- [ ] **P6 Prod bauen** – *Muss vor dem Prod-Betrieb, vor P4 und P5*
  - Ablauf siehe README, „Prod einrichten“ → „Ablauf“.
- [ ] **P4 Dev & Prod und Update** – *Muss vor dem Prod-Betrieb, zusammen mit P1*
  - Prod mit dem Prod-Installer einrichten (P5); den Schlüssel aus `python build.py --package-key` (Dev) gibst Du bei der Einrichtung an.
  - In Dev `app_version` erhöhen, committen, `python build.py --update-package`; in Prod unter Einstellungen → „Update“ einspielen, während ein Worker-Client einen langen Kopierjob bearbeitet. Erwartet: Der Job läuft durch, Prod startet neu, der Client nutzt danach weiterhin seine gespeicherten Serverdaten.
  - In Linux-Prod nach dem Update über die Download-Seite einen Worker-Client laden und prüfen, dass er für diesen Server arbeitet.
  - Worauf achten: Sind Download und Update verständlich? Bleiben laufende Jobs und gespeicherte Serverdaten erhalten?
- [ ] **P5 Prod-Installer** – *Muss vor dem Prod-Betrieb, zusammen mit P4*
  - In Dev committen und `python build.py --prod-installer` ausführen; Ergebnis unter `.data/packages/out/`.
  - Windows: `MarathonServer-Setup-<version>.exe` auf einem Rechner ohne Internet ausführen. Nach einer Neuanmeldung startet der Tray; ausprobieren: „Admin-Code anzeigen“, „Neu starten“, „Log öffnen“, „Beenden“ und `marathon.cmd admin-code`. Die Firewall-Abfrage für Caddy braucht einmal Admin-Rechte.
  - Linux: `sudo sh marathon-prod-<version>-linux-x64.run` in einer x86_64-VM mit systemd ohne Internet. Nach einem Neustart der VM läuft der Dienst; ausprobieren: `sudo marathon admin-code`, `sudo marathon restart`, `sudo marathon logs`.
  - Ein Update-Paket aus Dev in beiden Installationen einspielen. Danach in Linux-Prod auf der Worker-Seite „Client herunterladen“, den Client auf einem Windows-Rechner installieren; er arbeitet für Linux-Prod.
  - Worauf achten: Sind Fragen und Meldungen verständlich? Passen Exe- und Tray-Symbol?
- [ ] **P7 Backup komplett einmal durchspielen** – *Muss vor dem Prod-Betrieb* (Martin)
  - Prod mit festem Dienstnamen, mindestens einem Worker-Client und einem Workflow mit Assets. Backup anlegen, Prod-Rechner abschalten, einen neuen Rechner mit dem Prod-Installer einrichten, den Dienstnamen auf ihn umstellen, das Backup einspielen.
  - Erwartet: Workflows, Assets, Zustände, Nutzer und Einstellungen sind da, der Mailversand funktioniert, der Worker-Client arbeitet ohne Neuinstallation weiter.
  - Worauf achten: Sind Fragen und Meldungen beim Sichern und Einspielen verständlich?
- [ ] **P11 „Dieser Rechner“ im Datei-Dialog** – *Kann, in Prod mit installiertem Worker-Client*
  - In Chrome oder Edge an einem Rechner mit laufendem Client den Datei-Dialog öffnen und auf „Dieser Rechner“ klicken; die Browser-Abfrage einmal erlauben, einmal ablehnen. An einem Rechner ohne Client dasselbe; zuletzt im Tray „Mit diesem Browser verbinden“.
  - Erwartet: Mit Client erscheinen die Laufwerke dieses Rechners, beim nächsten Öffnen ohne Klick erkannt. Ohne Client der Hinweis mit „Client herunterladen“. Nach Ablehnung der Hinweis zur Browser-Einstellung; nach dem Tray-Link geht es trotzdem. Als Admin stehen unter „Worker“ die übrigen Rechner.
  - Worauf achten: Sind Browser-Abfrage und Hinweise verständlich? Wie lange dauert das Öffnen eines Ordners?
- [ ] **P12 Pause, Stopp und Ausgang „Original“** – *Kann, jederzeit*
  - Einen Workflow mit Watchfolder, Warten und Kopieren laufen lassen; einmal „Pause“, später „Starten“; dann „Stopp“ mit offenen Assets. Bei einem Worker „Keine neuen Jobs“ und „Jobs abbrechen“ ausprobieren, auch im Tray.
  - Erwartet: Bei Pause laufen Jobs und Wartezeiten zu Ende, danach „pausiert“; „Starten“ setzt fort. Stopp fragt mit der Zahl der Assets nach, danach sind sie *Abgebrochen*, die Zähler stehen auf 0, die Dateien im Watchfolder kommen beim nächsten Start neu.
  - Worauf achten: Sind Knöpfe, Rückfrage (rotes „Stoppen“) und Status in Workflow-Liste, Workflow-Ansicht, Dashboard und Worker-Seite verständlich? Sitzt das Stopp-Symbol mittig?
- [ ] **P13 Lokale Watchfolder und Rechnerwechsel** – *Kann, in Prod mit zwei Windows-Rechnern mit Worker-Client*
  - Beide Clients haben die Fähigkeit „Watchfolder“ und „Kopieren“. An Rechner 1 einen Workflow mit Watchfolder auf „Dieser Rechner“ (z. B. `D:\Ingest`) und Kopieren auf eine Netzwerkfreigabe anlegen, starten und Dateien ablegen. Stoppen, an Rechner 2 öffnen und „Auf diesen Rechner umstellen“; einmal mit einem Ordner, der dort fehlt. Wieder an Rechner 1 über „Starten“ den Startdialog nutzen. Zuletzt unter „Dieser Rechner“ ein gemapptes Laufwerk als Ziel wählen und den Client eines Rechners beenden.
  - Erwartet: Der Chip zeigt den Rechnernamen. Der gewählte Rechner findet die Dateien, „neu“ und „erfasst“ zählen mit, das Kopieren läuft auf demselben Rechner. Nach dem Umstellen gehören die Pfade zu Rechner 2; ein fehlender Ordner steht am Modul mit Zugang zum Dialog, und der Startdialog startet dann nicht. Das gemappte Laufwerk erscheint als `Z: (\\server\freigabe)`, das Ziel wird ein Netzwerkpfad ohne Chip. Ohne laufenden Client nennt das Modul den Grund.
  - Worauf achten: Sind Banner, Hinweise am Modul und Startdialog verständlich? Ist jederzeit klar, auf welchem Rechner ein Workflow läuft?
- [ ] **P14 Transcode auf einem echten Rechner** – *Muss vor dem Betrieb des Prio-Workflows*
  - ffmpeg und ffprobe nach `.data/client-tools/ffmpeg/` legen (README, „Transcode“). Einen Workflow Watchfolder → Transcode (3 Renditions) → je Rendition Verschieben, „Original“ → Sammelpunkt → Löschen mit echten Mastern laufen lassen: einmal auf dem Server-Worker, einmal auf einem Worker-Client mit NVIDIA-Karte und einmal mit Encoder „CPU“. Dem Worker vorher auf der Worker-Seite die Fähigkeiten „Transcode“ und „Löschen“ geben.
  - Erwartet: Je Master drei MP4 (10, 5, 1.5 Mbit VBR) im Zielordner, der Master ist danach gelöscht. Mit NVIDIA-Karte steht „NVENC“ im Log, sonst „CPU“. Ein beschädigter Master landet ohne Verbindung an „Abgelehnt“ als *Fehlgeschlagen* mit Grund.
  - Worauf achten: Passen Bild (1920×1080, Balken), Ton (Stereo-Downmix) und Bitraten? Passe das Transcode-Profil auf der Seite „Module“ an.
- [ ] **P15 Seite „Module“, Varianten und Presets** – *Kann, jederzeit*
  - Als Admin unter „Module“ ein Preset „Transcode Proxy“ anlegen, eine Einstellung sperren, eine ausblenden und es mit dem Test-Dummy teilen. Als Test-Dummy die Variante aus der Palette ziehen, eine freie Einstellung ändern und speichern. Danach als Admin das Preset ändern, im Workflow „Übernehmen“ wählen, das Preset löschen und den Workflow erneut speichern.
  - Erwartet: Der Test-Dummy sieht „Transcode Proxy“ und „Transcode“ in der Palette, die gesperrte Einstellung ausgegraut, die ausgeblendete nicht. Ein gelöschtes Preset liegt im Papierkorb; der Workflow behält die Werte und zeigt den Hinweis.
  - Worauf achten: Sind Schloss, Auge, Teilen-Dialog („Zur Verwendung“) und die Hinweise verständlich? Passen Lage und Wortwahl der Seite „Module“? Lassen sich die Kategorien der Palette gut auf- und zuklappen?
- [ ] **P2 Freigaben & Besitz aus Sicht einer zweiten Person** – *Kann, jederzeit*
  - Test-Dummy (`test-dummy-code`) im privaten Browserfenster. Teile als Admin einen Workflow in verschiedenen Stufen und sieh Dir an, was der Test-Dummy sieht: Workflows, Palette, Asset-Detail, Bearbeitungssperre, Besitzer; unter „Module“ sieht er nur seine eigenen.
  - Worauf achten: Ist der Teilen-Dialog verständlich? Sind die Sperrhinweise klar?
- [ ] **P21 Linux-Worker und Pfadzuordnung** – *Prüfung im Release Dateiserver-Zugang & Feinschliff*
  - Auf einem Linux-Server einen Workflow mit Watchfolder und Kopieren auf einer eingetragenen Dateiserver-Freigabe ausführen, ohne eine Pfadzuordnung einzutragen. Anschließend eine gespeicherte Zuordnung für diese Freigabe prüfen.
  - Erwartet: Der `server-worker` erhält automatisch `\\<adresse>\<freigabe>\…` → `/mnt/marathon/<adresse>/<freigabe>/…`; eine gespeicherte Zuordnung für die Freigabe hat Vorrang. Oberfläche und Log zeigen weiterhin UNC-Pfade.
  - Worauf achten: Ist der Abschnitt „Pfadzuordnung“ ohne Erklärung verständlich?

## Release Transcoder

3. [ ] Mit echtem ffmpeg DNxHD-Klassen anhand je einer Quelle mit 25p, 29,97p und 50i/25 prüfen; auch eine nicht passende Bildrate wählen. **Erwartet:** Passende Klassen erzeugen eine Datei mit passender Bildrate; bei einer unpassenden Klasse erscheint „DNxHD … passt nicht zur Bildrate der Quelle …“ und das Asset läuft über „Fehler“.
9. [ ] Einen Lauf mit zwei Ausgängen und passenden Profilen starten. **Erwartet:** Beide Dateien entstehen in einem Lauf; die neuen Assets tragen die Metadaten `ausgang` und `profil`.
10. [ ] Eine Zieldatei vor dem Lauf bereits anlegen. **Erwartet:** Die vorhandene Datei bleibt unverändert; die neue erhält vor der Endung `_1`.
11. [ ] Einen Lauf während der Verarbeitung stoppen. **Erwartet:** Keine Teil-Dateien und keine vom gestoppten Lauf veröffentlichten Zieldateien bleiben übrig; zuvor vorhandene Dateien bleiben erhalten.
12. [ ] Eine Quelle ohne Ton mit einem Profil mit Audio verarbeiten. **Erwartet:** Die Ausgabedatei enthält die im Profil eingestellten stillen Spuren.
13. [ ] Eine Interlaced-Quelle mit progressivem Profil und eine progressive Quelle mit Interlaced-Profil verarbeiten. **Erwartet:** Im ersten Fall bleiben Halbbilder eingebrannt; im zweiten entsteht PsF.
14. [ ] Einen Ausgangsordner auf einem anderen Rechner wählen und den Workflow dort bzw. von einem anderen Rechner aus prüfen. **Erwartet:** Der Rechnerbezug bleibt erhalten; die Prüfung benennt das Feld „Ausgänge 1: Ordner“.
1. [ ] Eine Nicht-Mediendatei (z. B. `.txt`) durch Transcode schicken. **Erwartet:** Das Asset läuft sofort über „Fehler“ mit „Nicht verarbeitbar: Datei nicht lesbar: …“; es gibt keinen Ausgang „Abgelehnt“ mehr.
6. [ ] Lauf mit Bitrate `0,5`, Puffer `auto` und Audio `320`. **Erwartet:** Datei mit ca. 0,5 Mbit/s Video und 320 kbit/s Ton; MP4 mit Faststart.

