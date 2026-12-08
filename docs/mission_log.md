# Mission-Log Marathon 2.0

Laufendes Protokoll: Hier planen wir die Releases und halten fest, was Martin prüft.

- Ein Release ist ein kleiner, lauffähiger Schritt.
- `[ ]` offen. Umgesetzte Punkte werden gestrichen, nicht abgehakt; die Historie liegt in Git.
- Architektur & Vertrag: `docs/spec/` (Einstieg `docs/spec/index.md`); Hinweise für Co-Agenten: `AGENTS.md`
- Abgleich mit dem Code: Stand Lokale Watchfolder & Rechnerwechsel umgesetzt, 08.12.2026

---

## Fahrplan

1. **Marathon-Nachbau:** Bausteine für Stapelverarbeitung → Transcode → QC → EditShare & Veritone → Restore (ARK)
2. Danach die übrigen Releases unter „Geplant“ in ihrer Reihenfolge

Der Prüfplan läuft nebenher; kein Punkt darin hält einen Release auf.

---

## Prüfplan Martin

Logik, Rechte, Zählregeln und Schnittstellen sichern die automatischen Tests. Hier steht nur, was kein Test zeigen kann: Bedienung, Darstellung, Verständlichkeit und Verhalten auf echten Windows-Rechnern. Es gibt keine Klickfolgen. Sieh Dir den Bereich an, wie Du ihn im Alltag nutzen würdest; was anders ist als erwartet, kommt unter „Änderungen Martin“.

- [ ] **P1 Echtbetrieb auf Windows** – *Muss vor dem Prod-Betrieb, passt zur Abnahme von Dev & Prod*
  - Server und mindestens ein Worker-Client auf getrennten Rechnern, ein langer Kopierjob. Den Worker-Client im Task-Manager beenden, später den Server neu starten.
  - Erwartet: Es geht nichts verloren. Das Asset läuft weiter oder steht nach drei Abbrüchen am selben Modul mit Log auf *Fehlgeschlagen*. Der Server läuft weiter.
- [ ] **P6 Prod bauen** – *Muss vor dem Prod-Betrieb, vor P4 und P5*
  - Ablauf siehe README, „Prod einrichten“ → „Ablauf“.
- [ ] **P4 Dev & Prod und Update** – *Muss vor dem Prod-Betrieb, zusammen mit P1*
  - Prod mit dem Prod-Installer einrichten (P5); den Schlüssel aus `python build.py --package-key` (Dev) gibst Du bei der Einrichtung an.
  - Erwartet: Nur Dev zeigt den roten Banner. Ein Prod-Client, der per hosts-Eintrag auf Dev zeigt, arbeitet nicht und nach Rücknahme wieder für Prod.
  - In Dev einmalig `[prod_client]` in `config/marathon.local.toml` eintragen: `public_url` von Prod und das Stammzertifikat aus `sudo marathon root-ca` bzw. `marathon.cmd root-ca` als `root_ca_file`.
  - In Dev `app_version` erhöhen, committen, `python build.py --update-package`; in Prod unter Einstellungen → „Update“ einspielen, während ein Worker-Client einen langen Kopierjob bearbeitet. Erwartet: Der Job läuft durch, Prod startet neu, die Clients aktualisieren sich nach dem Ende ihrer Jobs.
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
- [ ] **P8 Klären: Wie finden die Worker-Clients den neuen Server?** – *vor P7* (Martin)
  - Frage: Wie finden die Worker einen Server, der umzieht oder nach einem Ausfall neu aufgesetzt wird?
  - Stand heute: fester Dienstname in `public_url`, den die IT auf den neuen Rechner zeigen lässt; Stammzertifikat und Worker-Anmeldungen kommen mit dem Backup zurück (`docs/spec/backup.md`). Ein Weg ohne festen Dienstnamen ist nicht vorgesehen.
- [ ] **P9 Klären: Backup (`.mbak`) und Datenbank-Export (ZIP)** – *Kann, jederzeit* (Martin)
  - Frage: Das Backup ist eine `.mbak`, der Datenbank-Export ein ZIP – wie hängt das zusammen?
  - Stand heute: Die `.mbak` ist das ganze Backup, mit dem Backup-Passwort verschlüsselt; entschlüsselt ist sie ein ZIP mit Manifest, Einstellungsdateien und `db.dump`. `db.dump` ist der Datenbank-Export, ein unverschlüsseltes ZIP. Allein nutzt Marathon den Export nur lokal: für die Sicherung vor einem Update und vor dem Einspielen.
- [ ] **P10 Datei- und Ordner-Dialog** – *Kann, jederzeit*
  - Einstellungen → „Dateiserver“: einen Dateiserver eintragen. Danach den Dialog über „Durchsuchen …“ im Abschnitt „Backup“ und über den Ordnerknopf eines Watchfolder-Moduls öffnen; einen Ordner mit mehr als 5.000 Einträgen öffnen.
  - Erwartet: Links stehen die Dateiserver mit ihrem Namen, keine Laufwerke des Servers. „Liste“ und „Details“ scrollen flüssig.
  - Worauf achten: Fühlen sich Pfadleiste (Strg+L, Vorschläge), Filter, ←/→/↑/↻ wie im Windows Explorer an? Sind gedimmte Einträge verständlich?
- [ ] **P11 „Dieser Rechner“ im Datei-Dialog** – *Kann, in Prod mit installiertem Worker-Client*
  - In Chrome oder Edge an einem Rechner mit laufendem Client den Datei-Dialog öffnen und auf „Dieser Rechner“ klicken; die Browser-Abfrage einmal erlauben, einmal ablehnen. An einem Rechner ohne Client dasselbe; zuletzt im Tray „Mit diesem Browser verbinden“.
  - Erwartet: Mit Client erscheinen die Laufwerke dieses Rechners, beim nächsten Öffnen ohne Klick erkannt. Ohne Client der Hinweis mit „Client herunterladen“. Nach Ablehnung der Hinweis zur Browser-Einstellung; nach dem Tray-Link geht es trotzdem. Als Admin stehen unter „Worker“ die übrigen Rechner.
  - Worauf achten: Sind Browser-Abfrage und Hinweise verständlich? Wie lange dauert das Öffnen eines Ordners?
- [ ] **P12 Pause, Stopp und Ausgang „Original“** – *Kann, jederzeit*
  - Einen Workflow mit Watchfolder, Warten und Kopieren laufen lassen; einmal „Pause“, später „Starten“; dann „Stopp“ mit offenen Assets. Bei einem Worker „Pause“ und „Stopp“ ausprobieren, auch im Tray.
  - Erwartet: Bei Pause laufen Jobs und Wartezeiten zu Ende, danach „pausiert“; „Starten“ setzt fort. Stopp fragt mit der Zahl der Assets nach, danach sind sie *Abgebrochen*, die Zähler stehen auf 0, die Dateien im Watchfolder kommen beim nächsten Start neu.
  - Worauf achten: Sind Knöpfe, Rückfrage (rotes „Stoppen“) und Status in Workflow-Liste, Workflow-Ansicht, Dashboard und Worker-Seite verständlich? Sitzt das Stopp-Symbol mittig?
- [ ] **P13 Lokale Watchfolder und Rechnerwechsel** – *Kann, in Prod mit zwei Windows-Rechnern mit Worker-Client*
  - Beide Clients haben die Fähigkeit „Watchfolder“ und „Datei kopieren“. An Rechner 1 einen Workflow mit Watchfolder auf „Dieser Rechner“ (z. B. `D:\Ingest`) und Kopieren auf eine Netzwerkfreigabe anlegen, starten und Dateien ablegen. Stoppen, an Rechner 2 öffnen und „Auf diesen Rechner umstellen“; einmal mit einem Ordner, der dort fehlt. Wieder an Rechner 1 über „Starten“ den Startdialog nutzen. Zuletzt unter „Dieser Rechner“ ein gemapptes Laufwerk als Ziel wählen und den Client eines Rechners beenden.
  - Erwartet: Der Chip zeigt den Rechnernamen. Der gewählte Rechner findet die Dateien, „neu“ und „erfasst“ zählen mit, das Kopieren läuft auf demselben Rechner. Nach dem Umstellen gehören die Pfade zu Rechner 2; ein fehlender Ordner steht am Modul mit Zugang zum Dialog, und der Startdialog startet dann nicht. Das gemappte Laufwerk erscheint als `Z: (\\server\freigabe)`, das Ziel wird ein Netzwerkpfad ohne Chip. Ohne laufenden Client nennt das Modul den Grund.
  - Worauf achten: Sind Banner, Hinweise am Modul und Startdialog verständlich? Ist jederzeit klar, auf welchem Rechner ein Workflow läuft?
- [ ] **P2 Freigaben & Besitz aus Sicht einer zweiten Person** – *Kann, jederzeit*
  - Test-Dummy (`test-dummy-code`) im privaten Browserfenster. Teile als Admin einen Workflow in verschiedenen Stufen und sieh Dir an, was der Test-Dummy sieht: Workflows, Palette, Asset-Detail, Bearbeitungssperre, Besitzer; unter „Presets“ sieht er nur seine eigenen.
  - Worauf achten: Ist der Teilen-Dialog verständlich? Sind die Sperrhinweise klar?
- [ ] **P3 Presets-Seite** – *Kann, jederzeit*
  - Seitenleiste → „Presets“ (unter „Workflows“): Liste, „Neues Preset“.
  - Worauf achten: Passt die Seite in Aufbau und Wortwahl zur Seite „Workflows“?

---

## Geplant

Reihenfolge = Umsetzungsreihenfolge. `Offen:` klären wir je Release Punkt für Punkt, bevor der Punkt umgesetzt wird; `Vorschlag:` ist eine Empfehlung, keine Entscheidung. Wo die Spec (`docs/spec/`) und ein offener Punkt sich widersprechen, gilt bis zur Klärung der offene Punkt.

### Marathon-Nachbau – fehlende Module

Ziel: Der Ablauf des alten Marathon (`PROGRESS-MAM/Marathon`) läuft als ein Workflow in Marathon 2.0. Grundlage: README des alten Marathon. Vorhanden sind Watchfolder, Kopieren (mit Prüfsumme), Verschieben, Umbenennen, Warten und Prioliste. Die fehlenden Module stehen in den folgenden Releases.

| Schritt im alten Marathon | Modul in Marathon 2.0 | Stand | Release |
|---|---|---|---|
| `update-index`: Suche EditShare ∩ Veritone, neue Clips aufnehmen | Quelle „EditShare-Suche“ | fehlt | EditShare & Veritone |
| FFE-Abgleich setzt `ffe_tafel` | Liste (Abgleich) | fehlt | Bausteine |
| `ingest-master`, `ingest-proxy` über die DEFA-ID | Datei finden nach Muster | fehlt | Bausteine |
| Clip ohne Veritone-ID wartet vor dem Transcode | Weiche nach Metadaten, Warten | Weiche fehlt | Bausteine |
| Prioliste je Stufe nach Kollektion | Prioliste nach Metadaten | Erweiterung | Bausteine |
| Restore-Sammeljob nach Hauptband | Restore (ARK) | fehlt | Restore (ARK) |
| Transcode mit Proxy-Name, FFE-Tafel, neuem Master | Transcode mit Preset | fehlt | Transcode |
| Neuer Master nach `master_dir` oder in die Prüfungsablage | Verschieben mit Zielordner nach Muster | Erweiterung | Bausteine |
| QC des Proxys | QC mit Prüfplan als Preset | fehlt | QC |
| Proxy in den Zielordner der Kollektion ausliefern | Verschieben mit Zielordner nach Muster | Erweiterung | Bausteine |
| Restore-Master nach der Auslieferung löschen | Löschen | fehlt | Bausteine |
| EditShare-Feld `39d 10 Mbit Proxy Path` setzen | EditShare-Feld setzen | fehlt | EditShare & Veritone |
| `send-to-ftp`: letzte Prüfung in EditShare und Veritone | Letzte Prüfung | fehlt | EditShare & Veritone |
| FTP-Worker: Tonprüfung | QC mit Prüfplan „Ton“ | fehlt | QC |
| Kopie nach `ftp_dir`, Größe prüfen | Kopieren | vorhanden | – |
| Proxy im Zielordner umbenennen in `<Identifier>__<Titel>.mp4` | Umbenennen nach Muster | Erweiterung | Bausteine |

- Ohne eigenes Modul: `retry-<stufe>` → „Assets erneut verarbeiten“; Test-Modus → eigener Workflow mit Testliste; `delete-folder` → Backlog „Arbeitsordner je Job & Cleanup-Modul“
- [ ] Berichte wie im alten Marathon: Tagesbericht (Zahlen je Stufe und Kollektion, FTP), Detailbericht je Stufe mit den Fehlern je Asset und den häufigsten QC-Kriterien, Fehlerlisten von Suche, Abgleich und Ingest
  - Frage F1
- [ ] Abnahme: Der Workflow „Marathon“ läuft in Dev mit allen Schritten der Tabelle
  - Frage F2

#### Offene Fragen Marathon-Nachbau

Adresse: Modul – Element – Frage. Martin entscheidet Verhalten und Umstände der echten Anwendung (F); technische Fragen entscheidet CodeZilla (E). Eine beantwortete Frage wandert als „Entschieden:“ an ihren Punkt und wird hier gestrichen. Vor dem Release Bausteine nötig: F3, F4, F5, F6.

**Für Martin**

- [ ] **F1** Bericht – Ausgabe – Tagesbericht, Detailberichte je Stufe und Fehlerlisten: in der Seite „Reports“ ansehen (mit Export), oder schreibt ein Baustein „Bericht“ sie wie heute täglich als Datei bzw. per Mail? Wer liest sie im Alltag? *Vorschlag:* Seite „Reports“ mit Export; Versand per Mail später mit dem Modul „Mailversand“ – vor der Abnahme 
  - [ ] -- es soll tatsächlich ein Module Reports geben, dieses ist als Sammler für Assets und deren Status zu verstehen. Stell das Modul und die Seite "Reports" hinten an, es hat eine niedrige Prio.
- [ ] **F2** Abnahme – Bestand – Laufenden Bestand aus dem alten Marathon übernehmen (Stufe, Historie, Ingest-Einträge) oder mit einer neuen Suche starten? Bei neuer Suche laufen schon ausgelieferte Clips erneut an, sofern „Datei finden“ ihren Proxy im Zielordner nicht vorab erkennt. *Vorschlag:* neue Suche; vor Restore und Transcode prüft „Datei finden“ vorhandene Proxys und Master – *vor der Abnahme* 
  - [ ] -- alten Bestand nicht übernehmen - wir bauen den Workflow als Benchmark nach, er wird produktiv nie laufen (er läuft ja schon als Marathon 1, außerdem besteht die Gefahr, den aktulle Stand durch überschreiben kaputt zu machen - das riskiere ich auf gar keinen Fall!
- [ ] **F3** Liste – Ausgang „Liste“ – Wofür brauchst Du Assets auf einer Liste konkret: zum Ansehen und Exportieren (z. B. Fehlerliste), als Quelle eines anderen Workflows (z. B. Testliste) oder zum Sammeln, bis sie gemeinsam weiterlaufen? *Vorschlag:* Ansehen/Export und Quelle jetzt; Sammeln kommt mit den Sammeljobs (Release Restore) – *Bausteine*
  - [ ] -- zum Ansehen und Übergeben in anderen Workflow oder neue Workflow-Module (das entspräche dann eher dm Sammeln). Beispiel: Restore klappt in 200 Fällen nicht, weil das Band fehlt - dann will ich diese Asstes sammeln, das Band einlegen und neu restoren lassen - ich will nicht alle fehlgeschlagenen Assets neu laufen lassen, sondern nur exakt diese - Listen sollen außerdem weiter Sortierungen erlauben - 1x große Suche, dann mehrfache Filterungen mit Weichen in verschiedene Pfade des Flows.
- [ ] **F4** Liste – Pflege – Wer pflegt FFE-Liste, Zielordner je Kollektion und Testliste: weiter als Datei auf einer Freigabe (die FFE-Liste kommt z. B. von außen), oder in Marathon in der Oberfläche wie die Prioliste? *Vorschlag:* Datei (CSV oder JSON) auf einer Freigabe; das Modul liest sie bei jeder Änderung neu – *Bausteine*  
  - [ ] -- Die Übersetznug der FFE Filmliste und den Jobs dazu in Marathon 2 wäre eine if-Condition: Suche X, if x.assets.name ist element von liste.ffe, dann transcode mit preset "ffe_filmtafel". Die Liste würde hier also als Bedingung im if-Modul leben. 
Als externe Datei braucht es ein Modul Interpreter,
der zb. aus einer Excel Metadaten ziehen kann (asset.name) und diese Metadaten als Bedingung in ein if-Modul einspeist.
Den Weg über den Interpreter finde ich sauberer und passender zu unserer Gesamtphilosophy.
- [ ] **F5** Datei finden – Auslösung – Heute laufen `ingest-master` und `ingest-proxy` nur auf Befehl. Soll das Modul automatisch prüfen, sobald ein Asset es erreicht (ein später abgelegter Master kommt dann zu spät, das Asset ist schon im Restore), oder warten die Assets dort, bis Du „Jetzt prüfen“ klickst? – *Bausteine*
  - [ ] -- Datei finden würde man mit Marathon 2.0 mit einem Watchfolder abdecken. Bei Ingest-master und Ingest-Proxy ging es darum,
bereits gemachte Vorarbeiten mit in die zentrale Json zu überführen, um doppelte Restores oder Transcodes zu vermeiden.
Neben der Suchabfrage als Quelle würde ich also zwei Watchfolders haben, deren Assets ebenfalls registriert werden würden. 
Die Watchfolders müssen allerdings nur einmal laufen - somit kann man auch ein eigenen extra Modul "Fileingest" machen,
das im Workflow eben genau einmal mit Workflowstart oder manuell läuft, keine Asstes bekommt, aber welche erzeugt.
Auch hier fände ich ein Extra-Moduel den besseren Weg. 
- [ ] **F6** Verschieben – Prüfungsablage (`keep_old_master`) – Brauchst Du `manuelle Überprüfung/<Clipname>/alt` und `…/neu` weiter? Wenn ja: reicht es, die Ablage im Workflow per Weiche zu nutzen und nach dem Vergleich von Hand aufzuräumen, oder soll Marathon wie heute beim Ausschalten automatisch `neu` nach `master_dir` verschieben und `alt` löschen? – *Bausteine*
  - [ ] --Ich würde es mit Marathon so bauen, dass der restored Master vor einer Weiche stoppt. Der bestandene QC stellt die Weiche auf Go.
Der restorde Master erreicht dann das Modul löschen. Nur wenn QC bestanden ist, kann gelöscht werden - so wie heute bei Marathon 1.
Würde ich den alten Master nochmal sehen wollen, würde ich das Löschmodul deaktivieren, bzw.
mit einem Verschieben austauschen, um die Master sammeln zu können. Brauch ich diese Prüfung nicht mehr, bau ich den Löschen weg.
Die gesammelten Master kann ich dann von Hand löschen, oder mit einem weiteren Flow, der im Sammelpfad einfach alles löscht.
- [ ] **F7** Presets – Änderung – Wirkt ein geändertes oder überschriebenes Preset sofort auf alle Module, die es nutzen, auch in laufenden Workflows (Verweis), oder übernimmt ein Modul beim Auswählen eine Kopie, die sich danach nicht mehr ändert? *Vorschlag:* Verweis; maßgeblich ist der Stand beim Erstellen des Jobs – *Transcode
  - [ ] -- Wir behandeln Änderungen an Presets wie Änderungen an den Modulen, also keine automatische Übernahme, dafür mit Hinweis im Workflow.
- [ ] **F8** EditShare-Suche – Zeitpunkt – Sucht die Quelle nach dem Zeitplan des Workflows, auf Knopfdruck oder beides (alt: nur `update-index` auf Befehl)? *Vorschlag:* beides – *EditShare & Veritone*
  - [ ] -- Die Suche bekommt einen eigenen Zeitplan, bei Workflows Lauf (das gilt auch, wenn der Workflow nach Zeitplan gestartet wird) und Manuell.
- [ ] **F9** EditShare-Suche – wiederholte Suche – Wie heute: fehlende Felder (z. B. Veritone-ID) ergänzen, vorhandene Werte behalten und Abweichungen nur melden, nicht mehr gefundene Clips anhalten (*Angehalten*, „Nicht mehr im Index“; bereite Clips nur melden) und wiedergefundene erst nach „Erneut verarbeiten“ freigeben? – *EditShare & Veritone* -- ok
- [ ] **F10** EditShare-Suche – unvollständige Metadaten – Wie heute: Clips mit fehlenden oder widersprüchlichen Metadaten oder Dateiangaben (Identifier mehrfach, Titel fehlt, Barcode mehrfach bei Veritone) werden kein Asset und stehen in der Fehlerliste der Suche? – *EditShare & Veritone*
  - [ ] --Nicht ganz aber vielleicht doch. Entscheidend ist, wie die Suche funktioniert. Suche ich nach Asset x und brauche als Return x.name, x.veriton_id
und so weiter - ist die Suche dann gültig, wenn dort Werte fehlen? Der Searcher liefert in solchen Fällen einfach leere Felder, was auch richtig ist,
denn das Asset wurde ja gefunden. Ich denke, um das Suchmodul nicht zu überladen und um besser sehen zu können, welche Metadaten fehlen,
sollte die Suche funktionieren wie heute (der Searcher ist die Vorlage!). Für den Marathon-Workflow hätte ich ein nachgeschaltetes Modul,
das auf das Vorhandensein der kritischen Metadaten prüft und als Weiche zur Freigabe der Assets funktioniert. 
Ich denke, so ist es auch heute im Code? Wir suchen, dann gibt es ein if-else-Block und nach dessen Prüfung entscheidet, ob das Assets in der Json
oder in der Fehlerliste steht?
- [ ] **F11** Letzte Prüfung – Auslösung – Heute gibt `send-to-ftp` nur auf Befehl frei. Soll die Letzte Prüfung (und damit der FTP-Versand) automatisch nach der Auslieferung laufen, oder warten die Assets davor, bis Du „Freigeben“ klickst? – *EditShare & Veritone*
  - [ ] -- -- das würde ich mit Marathon 2 anders lösen: ich hätte jetzt 10k Clips in der finalen Ablage und mein Manager sagt: schick die jetzt an den FTP,
aber nur Clips, die auch wirklich Ton haben (zuvor haben wir stumme Clips mit verarbeitet. 
Ich würde also den Ausgabeordner als neue Quelle nehmen zusammen mit einem QC und Kopieren.
Was fehlt ist der Abgleich, welche Clips schon auf dem FTP sind. Bei Marathon 1 schreiben wir den Status in die Json.
Ich müsste also bei Marathon 2 im gleichen Workflow bleiben, den Ausgabeordner aber nochmal als Quelle nehmen können (Fileingest, manuell gestartet),
oder mit einem zweiten Workflow den Status der Assets im ersten verändern können. 
Ich denke, das betrifft auch den Punkt Liste. Man könnte mit dem Listenmodul sagen: sammle alle Assets, die fertig sind, das ist der Input für 
eine if, welche da sagt: asset auf der Liste und Assets im Filepath (dafür braucht man ein Modul, dass im Dateisystem nachsehen kann) müssen beide True sein,
dann darf das Asset weiterverarbeitet werden, geht also an einen QC und der Erfolgsausgang geht zu einem kopieren + Eintrag in der Liste, dass dieses Asset auf dem FTP ist.
Diesen Abschnitt kann man beliebig oft wiederholen, ohne dupletten zu erzeugen und wenn das listentool workflow übergreifend ist, ginge es eben auch aus einem anderen Workflow heraus.
Ich bin für Vorschläge offen
- [ ] **F12** Restore (ARK) – gleichzeitige Jobs – Wie viele Restore-Aufträge verträgt ARK real gleichzeitig (Bandlaufwerke), und liefen ein großer und ein kleiner Job heute gleichzeitig über dieselbe ARK-Anbindung? Davon hängt ab, ob der Kern eine Höchstzahl je Modul braucht oder die Zahl der Worker mit der Fähigkeit reicht – *Restore (ARK)
  - [ ] --beim Ark haben sich die großen Jobs nicht gewährt. Ich arbeite gerade mit 2 kleinen Jobs, da wir 2 Laufwerke haben.

Weitere Anmerkungen: 

. zu den Modulen wird es viele Detailänderungen geben, daher: lass eine erste Runde bauen, ich schau mir jedes Modul an, wir passen bauen Änderungen später ein
. wenn ich über das ARK nachdenke, oder auch die Suche, möchte ich gern doch wieder die Möglichkeit haben, ein Modul gegen Veränderung zu sperren, andere
Teile des Workflows aber für den User frei lassen - wir hatte den Modulbuilder verworfen, da er keinen Mehrwert brachte. Als leichter Version des Freigabe-Systems,
das wir dort verwenden wollten, schlage ich vor: es gibt doch wieder die Ansicht "Module" in der Seitenleiste. Der Admin sieht immer alle Modulle mit allen
Einstellungen und kann dort Einstellungen sperren oder freigeben. Für das ARK könnten wir dort sehr spezielle Voreinstellungen treffen (2 kleine Jobs a 50 files,
max_queue=2, Timeout= 60, Space_üprig lassen ...), die der normale User nicht sehen braucht und nicht verändern braucht. 
Diese Einstellungen können wir aber auch über ein Template zusammenfassen (das wäre sinnvoll, weil ich bei einem anderen Restore-Job zb. 300 Titel pro Restore
eingestellt habe, da es sich um viele kleine Dateien handelte, nicht wie bei Marathon - es gibt also keinen pauschalen Wert). 
Dann könnte der Nutze wiederrum das Template gemäß seines Anwendungsfalls einstellen (einzelne Datein, Bulk big, bulk small, ...).
Auch hier offen für Vorschläge und gerne erstmal was bauen, wir ändern später

Top-Prio hat alles, was für diesen Workflow nötig ist:

Ich habe einen Ordner auf einem NAS mit Master-Clips.
Diese sollen zu Proxys mit mehreren verschiedenen MBit/s gerechnet werden (min. 3 Presets: 1.5 VRB, 5, 10).
Ggf. braucht es eine Vorprüfung und abschließenden QC.
Gerechnete Proxys sollen zu einem bestimmmten Pfad verschoben werden und dieses Ablagepfad soll in der Editshare Datenbank in einem bestimmten 
Metadatenfeld hinterlegt werden. 
Ggf. soll nach Erfolg dieser Prozedur der Master gelöscht werden. 

Vielleicht wäre es sinnvoll, die Gedanken zum Marathon-Workflow im Hinterkopf zu behalten und als Richtschnur zu nehmen, aber uns erstmal auf 
genau diesen Workflow konzentrieren.
Später erzängen wir Modul für Module, was es für den Marathon-Workflow noch brauchen würde


**Entschieden (CodeZilla)**

- **E1** Erneut verarbeiten – Startpunkt – startet am Modul, an dem das Asset endete; ersetzt `retry-<stufe>`; Auswahl über Filter nach Modul und Status in der Asset-Ansicht
- **E2** Metadaten – Schlüssel – `snake_case`: `clip_id`, `identifier`, `title`, `collection`, `veritone_id`, `masters`, `ffe_tafel`, `silence_expected`, `restore_master`; jede Änderung durch ein Modul steht mit altem und neuem Wert in der Historie
- **E3** Muster – Syntax – `{schlüssel}` aus den Metadaten, dazu `{name}` und `{ext}` der Datei des Assets; fehlt ein Wert oder ist er leer, Ausgang „Fehler“ mit dem Schlüssel im Log; ein Muster-Helfer für alle Module
- **E4** Weiche – Regeln – von oben nach unten: Feld, Bedingung (gleich, beginnt mit, enthält, vorhanden, leer), optional ohne Groß-/Kleinschreibung; je Regel ein Ausgang plus „Sonst“; die erste passende Regel gilt
- **E5** Weiche – Clip ohne Veritone-ID – Weiche „`veritone_id` vorhanden“ → nein → Warten → zurück zur Weiche; die ID ergänzt die wiederholte Suche (F9)
- **E6** Liste – Abgrenzung – Daten-Baustein mit Schlüsselspalte: Nachschlagen setzt Metadaten (Ausgänge „Treffer“, „Kein Treffer“, „Mehrdeutig“) oder dient als Quelle (je Zeile ein Asset); Sammeljobs sind Teil der Job-Vergabe im Kern (Release Restore); „Assets hinzufügen: Listenimport“ = Liste als Quelle; CSV-Testdaten entstehen in den Tests (`*.csv` ist ignoriert)
- **E7** Liste – FFE-Abgleich – wenn das Asset das Modul erreicht (steht vor Transcode und QC; maßgeblich ist der Wert beim Erstellen des Jobs wie alt); Treffer genau über `defa_id` = Identifier und `title` = Titel inklusive Groß-/Kleinschreibung; „Mehrdeutig“ und „Kein Treffer“ setzen `ffe_tafel = false`, das Asset läuft weiter; Einträge ohne Asset zeigt das Modul als Fehlerliste; eine ungültige Liste hält das Modul mit Meldung an, ohne Metadaten zu ändern
- **E8** Datei finden – Abgleich – Ordner und Muster mit `*` (z. B. `{identifier}__*`), ohne Groß-/Kleinschreibung, nur direkt im Ordner; übersprungen werden Unterordner, Systemdateien, leere Dateien und `.tmp`, `.part`, `.partial`, `.json`, `.txt`, `.log`; „Mehrdeutig“ auch, wenn zwei Assets im Workflow denselben Wert haben; die gefundene Datei wird Datei des Assets und bleibt liegen (Ingest-Master werden nie verschoben)
- **E9** Muster – Zielordner und Namen – unzulässige Zeichen `<>:"/\|?*` und Steuerzeichen in eingesetzten Werten werden `_`; fehlende Zielordner nach Muster werden angelegt; vorhandene Ziele werden nie überschrieben (Ausgang „Fehler“, außer „Namenskonflikt lösen“)
- **E10** Löschen – Grenze – löscht Datei oder Ordner des Assets bzw. einen Pfad aus einem Metadatum nur unterhalb eines Pflichtordners „Erlaubter Bereich“; außerhalb Ausgang „Fehler“; Verknüpfungen und Junctions werden nicht verfolgt
- **E11** Prioliste – Metadatum – Einträge sind Werte eines gewählten Metadatums (z. B. `collection`); nicht aufgeführte Werte folgen nach Eingangszeit; je Modul eine Prioliste über den bestehenden Datenausgang
- **E12** Transcode, QC – Ausgänge ohne Verbindung – „Abgelehnt“ und „Nicht bestanden“ beenden das Asset ohne Verbindung als *Fehlgeschlagen* mit Grund (Kennzeichen am Ausgang im Deskriptor, Regel in der Engine); kein weiterer Versuch, nur „Erneut verarbeiten“
- **E13** Transcode – Referenzdateien – Tafel-PNG und FFE-Clips liegen in einem Ordner auf einer Freigabe, der im Preset steht; der Worker liest sie dort
- **E14** Transcode – Neuer Master – eigenes Asset über den Ausgang „Neuer Master“ mit kopierten Metadaten (wie „Original“ beim Kopieren); der Proxy läuft über „Erfolg“ und trägt den Restore-Master als `restore_master` für Löschen oder Verschieben nach dem QC
- **E15** Transcode – Proxy-Name – nach Muster; ein anderer Name oder eine zweite, nicht gemeldete Mediendatei ergibt „Fehler“ (wie alt)
- **E16** Transcode – Zusatzprogramm – `ffmpeg`/`ffprobe` über `job.tool()`; das Modul nutzt NVENC, wenn der Worker es kann, sonst die CPU-Variante des Presets
- **E17** Presets – Bezug und Rechte – ein Preset gehört genau einem Baustein (`module_type_id` und Einstellungen); ändern und überschreiben dürfen Besitzer und Admins, andere speichern als neues Preset
- **E18** QC – Prüfplan und Stille – Prüfplan-Preset wie AQC `qc_plan`; `ffe_tafel` schaltet die FFE-Tools zu, Referenzbild aus dem Preset-Ordner; „Stille erwartet“ ist das Metadatum `silence_expected`, gesetzt über eine Liste (Kollektion und Identifier-Präfix, alt `expected_silence`/`silent_clips`), gelesen von Transcode und QC; im Prüfplan „Ton“ gilt die Ausnahme nicht (wie AQC)
- **E19** QC – Prüfbericht – am Job-Ergebnis gespeichert, im Asset-Detail als Tabelle Kriterium – Soll – Ist; Grundlage des Detailberichts QC
- **E20** Test-Modus – eigener Workflow mit Liste als Quelle und ohne ausliefernde Module; keine Wirkung auf die Produktion
- **E21** EditShare-Suche – Umfang – Kollektionen als Einstellung der Quelle; Kriterien und Feldzuordnung wie `core/search.py` und `core/index.py`; je neuer `clip_id` ein Asset, eine vorhandene `clip_id` (auch erledigt) ergibt kein neues Asset
- **E22** Letzte Prüfung – Kriterien wie alt (genau ein EditShare-Clip, Kollektion, Identifier, Titel und Veritone-ID wie in den Metadaten, Identifier eindeutig in der Kollektion, Barcode genau ein Veritone-Asset); Ausgänge „Bestanden“, „Nicht bestanden“, „Fehler“ (Dienst nicht erreichbar)
- **E23** EditShare-Feld setzen – Fehler – Versuchsregel, danach Ausgang „Fehler“; im Workflow „Marathon“ führt „Fehler“ über Warten zurück zum Modul (wie das alte Wiederholen je Zyklus), wiederholte Fehler stehen im Modul-Log
- **E24** Zugangsdaten – Ort und Rechte – Einstellungen → neuer Abschnitt „Anbindungen“ (EditShare, Veritone, später ARK), nur für Admins wie SMTP, nur in der Datenbank; der Worker erhält sie nur mit dem Job, speichert sie nicht und schreibt sie nie ins Log
- **E25** Restore (ARK) – Bandauswahl – im Baustein; der Kern liefert die wartenden Assets mit Metadaten und die Sammeljob-Schnittstelle
- **E26** Restore (ARK) – Datei des Assets – nach dem Restore der Clip-Ordner
- **E27** Restore (ARK) – Stopp – Stopp bricht den laufenden ARK-Auftrag ab, soweit `ES-ARK-API` es erlaubt; bei Pause läuft er zu Ende wie jeder Job

### Release Bausteine für Stapelverarbeitung

Generische Bausteine und Kern-Voraussetzungen für den Marathon-Nachbau; Voraussetzung für die Fachmodule.

- [ ] Module lesen und setzen Asset-Metadaten (vorhandene Spalte `assets.metadata`, kein neues Datenmodell)
- [ ] Metadaten setzen: feste Werte oder Muster aus anderen Metadaten
- [ ] Weiche nach Metadaten (z. B. `ffe_tafel`, Kollektion, Präfix des Identifiers, Veritone-ID vorhanden)
- [ ] Baustein „Liste“ / „Suche“ für CSV- oder JSON-Listen mit Schlüssel: Ausgang ist die gefilterte Liste; eine Liste kann auch Ausgang sein, die Assets stehen dann darauf und werden gesammelt oder laufen als neuer Input in ein anderes Modul (Martin)
  - Für den Nachbau: FFE-Liste (genau ein Treffer über `defa_id` und Titel setzt `ffe_tafel`, mehrere Treffer → Fehlerliste), Zielordner je Kollektion, Testliste als Quelle
  - Fragen F3, F4; entschieden E6, E7
- [ ] Datei finden nach Muster: sucht in einem Ordner die Datei zu einem Asset (z. B. `{identifier}__*`, ohne Groß-/Kleinschreibung) und macht sie zur Datei des Assets; Ausgänge „Gefunden“, „Nicht gefunden“, „Mehrdeutig“ (ersetzt `ingest-master` und `ingest-proxy`)
  - Frage F5; entschieden E8
- [ ] Muster aus Metadaten für Namen und Zielordner in Umbenennen, Kopieren und Verschieben (z. B. `{veritone_id}_{clip_id}_10Mbit.mp4`, `{identifier}__{title}.mp4`, Zielordner je Kollektion, Prüfungsablage `manuelle Überprüfung/<Clipname>/alt` und `…/neu`); unzulässige Zeichen `<>:"/\|?*` werden `_`
- [ ] Löschen: Datei des Assets oder ein Pfad aus den Metadaten (z. B. Restore-Master nach der Auslieferung)
  - Entschieden E10
- [ ] Prioliste: Reihenfolge je Modul nach Metadatum (z. B. Kollektion; ersetzt `res/priority.txt`), Metadaten je Eintrag bearbeiten
  - Entschieden E11

### Release Transcode

Quelle: `PROGRESS-MAM/Transcoder`; Ergebnisregeln aus der README des alten Marathon („Worker-Ergebnis und Auslieferung“).

- [ ] Baustein „Transcode“ mit Preset (z. B. „Proxy 10 Mbit“); Ausgänge „Erfolg“, „Abgelehnt“ (z. B. nicht kompatibler Master, unsichere Analyse; kein weiterer Versuch) und „Fehler“
  - Entschieden E12
- [ ] Liest aus den Metadaten `ffe_tafel` (FFE-Tafel bzw. Referenzclips) und „Stille erwartet“ (Kollektion und Präfix des Identifiers); Name des Proxys nach Muster
  - Entschieden E13, E18
- [ ] Neuer Master (repariert oder mit FFE-Tafel), falls der Transcode einen erzeugt
  - Frage F6; entschieden E14
- [ ] Presets ausbauen: bestehende verändern, Bezug zum Baustein; ein Modul, das mit Preset arbeitet, bietet in den Moduleinstellungen „als Preset speichern“ (neues Preset, bestehendes überschreiben); Gerüst: `docs/spec/presets.md` (Martin)
  - Frage F7; entschieden E17
- [ ] Erstes Modul mit Zusatzprogramm: Abgleich der Zusatzprogramme auf einem echten Client und `job.tool("<name>")` prüfen; GPU oder CPU je Worker regelt das Modul; für den Server-Worker über die Fähigkeiten-Rangliste als letzte Wahl

### Release QC

Quelle: `PROGRESS-MAM/AQC`.

- [ ] Baustein „QC“ mit Prüfplan als Preset (Prüftools wie `stream_specs`, `digital_silence`, `reference_frame`, `audible_sound`, `sound_quality`); Ausgänge „Bestanden“, „Nicht bestanden“ und „Fehler“; „Nicht bestanden“ ohne Verbindung wie „Abgelehnt“ beim Transcode
- [ ] Mit `ffe_tafel` prüft QC gegen das Referenzbild der FFE-Tafel
- [ ] Prüfbericht je Asset (Soll und Ist je Abweichung) im Asset-Detail; Grundlage für den Detailbericht QC
- [ ] Prüfplan „Ton“ für die Prüfung vor dem FTP: beide Kanäle, keine Stille, kein Rauschen
- [ ] Für den Server-Worker über die Fähigkeiten-Rangliste als letzte Wahl

### Release EditShare & Veritone

Quellen: `PROGRESS-MAM/ES-Search`, `TOOLBOX`, altes Marathon (`core/search.py`, `veritone.py`, `index.py`, `ftpcheck.py`, `editshare.py`).

- [ ] Quelle „EditShare-Suche“: EditShare-Suche ∩ Veritone (Barcode = Identifier in derselben Kollektion); legt je Clip ein Asset mit Metadaten an (`clip_id`, Identifier, Titel, Kollektion, `veritone_id`, Masterdateien mit Hash, Größe und Bändern) und erkennt schon erfasste Clips an der `clip_id`
  - Fragen F8, F9, F10; entschieden E21
- [ ] Letzte Prüfung: prüft je Asset neu in EditShare und Veritone (vor dem FTP); Ausgänge „Bestanden“, „Nicht bestanden“
  - Frage F11; entschieden E22
- [ ] EditShare-Feld setzen: Feld und Wert nach Muster (z. B. `39d 10 Mbit Proxy Path` = UNC-Pfad des Proxys)
  - Entschieden E23
- [ ] Zugangsdaten für EditShare und Veritone (später ARK): nur in der Datenbank, Eingabe nur über die Oberfläche wie bei SMTP
  - Entschieden E24
- [ ] Fachbibliotheken (`TOOLBOX`, Anbindung EditShare, Veritone, ARK) kommen mit Kern und Worker-Client (Entscheidung Dev & Prod: neue Abhängigkeiten = Kern-Update)

### Release Restore (ARK)

Quellen: `PROGRESS-MAM/ES-Restore`, `ES-ARK-API`, altes Marathon (`core/restore.py`, README „Restore-Sammeljobs“).

- [ ] Sammeljobs im Kern: Ein Modul fasst wartende Assets nach einem Schlüssel zu einem Job zusammen; Ergebnisse je Asset schon während des Jobs (alt: Teilberichte)
- [ ] Baustein „Restore (ARK)“: Sammeljob nach Hauptband – große Jobs nach Prioliste, kleine Jobs bis zu einer Höchstzahl Clips, Hauptbänder laufender Jobs sind gesperrt; ein Versuch je Asset; vollständig, wenn jede Datei restauriert und so groß wie in EditShare ist
  - Entschieden E25, E26
  - Frage F12
- [ ] Speicherreserve, Stillstand und gesperrte Bänder regelt der Baustein wie ES-Restore heute

### Nacharbeit Worker-Client & Steuerung (später)

Aus der Abnahme des Releases Worker-Client & Steuerung.

- [ ] Downloadseite `https://<Marathon-Adresse>/download` ohne Anmeldung, mit der der Client heruntergeladen wird (nutzt `GET /api/v1/client/download`)
  - Entschieden: Die Zertifikatswarnung des Browsers auf einem Rechner ohne Stammzertifikat wird hier vorerst hingenommen; der installierte Client importiert das Stammzertifikat danach selbst
  - Offen: Inhalt der Seite (nur Schaltfläche oder zusätzlich kurze Installationsschritte) und Verhalten ohne gebautes Client-Paket
- [ ] Client: installation zertificat: braucht es dass auch für den firmen reverse-proxy? Wenn ja, wird cert immer mit installiert, wenn nein, soll es optional im Installer sein (Marathon arbeitet mit einem Proxy - eigenen Proxy verwenden oder Proxy von Marathon (installaliert Zertifikat)). (Martin)
- [ ] Etwas unklar, was jetz die Staus bereit, online und verfügbar darstellen - lässt sich das reduzieren? Verfügbar stellen war als grünen Punkt dar statt "ja" (Martin)
- [ ] Client Installer mit Marathon-M als Icon - beachte alle Icon-Größen (16x16 bis 256x256 oder was auch immer der Standard ist) (Martin)
- [ ] Workereinstellungen UI überarbeiten und Rangfolge der Bedingungen klären (Martin)
  - [ ] Tray-Icon updated sich zu langsam
  - [ ] Starten, Pause und Stopp direkt über das Tray-Menü (Namen siehe Release Workflow-Steuerung)

## Backlog

### Engine und Worker

- [ ] Pfadzuordnung je Worker (Server-Worker unter Linux sieht `/mnt/...` statt `\\server\freigabe`); Linux-Betrieb als Dienst kommt mit dem Release Prod-Installer
- [ ] Erreichbare Speicherorte je Worker: Jobs nur an Worker, die die Pfade erreichen – zusammen mit der Pfadzuordnung
- [ ] Synthetisches Testprogramm für den Server: Martin beendet parallel von Hand den Worker, um das Verhalten zu prüfen (Martin; ergänzt P1)
- [ ] Watchfolder-Scan in Seiten statt einer Liste in einem Stück, damit auch sehr große Ordner ohne Grenze durchlaufen (heute: Abbruch mit Fehler über 100.000 Dateien, Auflistung höchstens 45 s)
  - Entschieden: Der Worker schickt Seiten `{seq, files, done}`; der Server gleicht jede Seite sofort mit `watch_files` ab, legt stabile Dateien gleich als Asset an und bestätigt erst dann; als verschwunden gilt eine Datei nur nach vollständigem Lauf mit lückenloser Folge (Martin, Ablauf CodeZilla)
  - Entschieden: Keine Obergrenze für Dateien und kein Gesamtlimit für die Laufzeit; ein Lauf läuft, bis er fertig ist. Keine stillen Limits (Martin)
  - Entschieden: Einstellungen global in der Konfiguration; Lebenszeichen höchstens 60 s zwischen zwei Seiten, 5.000 Dateien je Seite (Martin)
  - Entschieden: Abgebrochener Lauf (Lebenszeichen fehlt, Stopp, Lücke) – übernommene Seiten bleiben gültig, nichts gilt als verschwunden, Grund im Modul-Log; Seiten werden bei Netzfehlern mit derselben `seq` erneut gesendet (CodeZilla)
  - Entschieden: Der Worker überspringt Windows-Verzeichnisverbindungen (Junctions) wie symbolische Links, damit kein Lauf endlos kreist (CodeZilla)
  - Entschieden: Ein laufender Scan verhält sich wie ein Job – Pause oder Nicht-Verfügbarkeit des Workers: läuft zu Ende; Stopp des Workers, Pause oder Stopp des Workflows: Abbruch (CodeZilla)
  - Entschieden: „neu“ zählt während des Laufs mit und gilt bis zum Ende des nächsten Laufs (CodeZilla)
  - Vorschlag: Pakete – Migration `0006` (Laufnummer an `watch_files`, Laufzustand an `worker_scan_requests`), Worker-Auflistung in Seiten, Seiten-Endpunkt mit Abgleich und Abschluss (`plan_scan` geteilt), Lebenszeichen im Engine-Takt, Doku; der bisherige Ergebnis-Endpunkt entfällt ohne Übergang

### Module

- [ ] Modulpanel mit ausklappbaren Kategorien zur Sortierung
- [ ] Watchfolder: ersetzte Datei – altes Asset beenden („Quelldatei kann nicht mehr zugeordnet werden“), neues Asset mit Hinweis auf die verlorene Vorgängerdatei
  - Offen: Welcher Status ist „beendet“ – Erledigt oder Fehlgeschlagen?
- [ ] Arbeitsordner je Job & Cleanup-Modul: Marschrichtung ein flacher Arbeitsordner je Job, den ein Cleanup-Modul am Ende löscht
- Geplante Module (Marathon-Nachbau siehe „Geplant“):
  - [ ] Mailversand

### Assets und Daten

- [ ] Assets hinzufügen: manuell und einfacher Listenimport
- [ ] Asset-Aktionen im Workflow und in der Asset-Ansicht: Nach oben, Abbrechen, Anhalten/Freigeben, Entfernen
- [ ] Aufbewahrung und Aufräumregel der Daten (blockweises Entfernen alter Historien/Logs)
  - Offen: Daten pro Workflow oder global aufheben?
  - Offen: Größenordnung (Assets je Workflow, Anzahl Worker), Aufbewahrungsdauer und konkrete Aufräumregel (was wird wann entfernt?)

### Oberfläche

- [ ] Warten-Modul: leere Asset-Seite bei 5.000+ Assets; nicht reproduzierbar – wartet auf Browser-Konsolenfehler und Klickweg
  - Offener Nebenbefund: Workflow-Reiter „Assets“ startet mit Filter `pending`; Assets im Warten-Modul (`in_progress`) erscheinen erst nach Filterwechsel.
- [ ] Bug-Report: echter Versand per Mail (nutzt den zentralen `[smtp]`-Dienst aus dem Release Zugang & Nutzer)
  - Empfängeradresse in Konfiguration/Einstellungen (keine Zugangsdaten im Code)
  - Server-Endpunkt zum Versenden; „Senden“ ruft ihn auf
  - Meldung bei fehlgeschlagenem Versand statt Erfolgsmeldung, Eingaben bleiben erhalten
  - Zusatzdaten anhängen: App-Version, aktuelle Seite, Browser, Zeitpunkt
  - Offen: Screenshot oder Logauszug mitschicken?
- [ ] Dashboard-Kennzahlen und Asset-Ansicht ausbauen
  - Offen: Welche weiteren Kennzahlen zeigt das Dashboard (z. B. Fehler, Durchsatz) und welche zusätzlichen Spalten/Filter braucht die Asset-Ansicht?
- [ ] Reihenfolge linkes Seitenmenü -> System: Nutzer, Worker, Einstellungen -- Einstellungen immer als letztes, auch wenn noch weitere Optionen dazukommen (Martin; heute: Worker, Einstellungen, Nutzer)
- [ ] Tooltips sollen überall keine Internas preisgeben (IP Adressen, Domain, Server) - immer neutrale Tooltips verwenden (Martin)
- [ ] UI cleanup - Details kommen noch, ich muss mir erstmal alles ansehen - offen für empfehlung zu klaren rollen der UI Elementei (Seitenleisetn, obere Leiste, Tabellen - beispiel: starten ist einmal im oberen Menüband und einmal in der Tabelle - ist oberes Menüband immer global über Mehrfachauswahl? Machen wir das nur in der Tabelle, weil in der echten Welt nicht ständig x Worker ausgeschaltet werden, sondern ab und zu mal einer) (Martin)

### Reports

- [ ] Reports ausbauen: weitere Filter und Kennzahlen

### Mailversand

- [ ] Versand über Microsoft Graph API (Microsoft 365) als weitere Methode neben SMTP; SMTP bleibt die universelle Methode
  - Offen: Details klärt Martin (App-Registrierung im Tenant, Berechtigung zum Senden, Wahl der Methode in Einstellungen → Mailversand); Einrichtung wie bei SMTP nur über die Oberfläche, Daten nur in der Datenbank

### Zugang und Sicherheit

- [ ] Anbindung an übergeordnetes Ökosystem (SSO / Landingpage mit Tool-Übersicht ohne zweiten Login in Marathon; nutzt `AuthProvider` und `users.external_subject` aus dem Release Zugang & Nutzer)
  - Offen: Übernimmt der übergeordnete Server nur den Login oder auch mehrere Instanzen/Mandanten?
- [ ] Geführte Ersteinrichtung: Der erste Admin hinterlegt seine E-Mail-Adresse und erhält darüber den Code; der Notfallzugang per `admin-code` bleibt
  - Erst nach Klärung des Mail-Wegs (SMTP, Graph API) und nach wichtigeren Releases
- [ ] Öffentlicher Zugang aus dem Internet (HTTPS im LAN kommt mit Release HTTPS)
  - Offen: Übernimmt den Zugang von außen ein übergeordneter Server / Reverse-Proxy?
- [ ] Papierkorb auch für User, aber nur mit deren Elementen - Papierkorb vom Admin sieht alles; setzt Release Freigaben & Besitz voraus (Martin)

### Änderungen Martin (diesen Bereich immer im Doc belassen!)

Eingang für neue Punkte; einsortierte Punkte tragen den Vermerk „(Martin)“.
