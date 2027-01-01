# AGENTS.md – Marathon 2.0

Leitfaden für Co-Agenten. Vertrag: Einstieg `docs/spec/index.md`. Fahrplan: `docs/mission_log.md`. Prüfpläne für Martin: `docs/approval.md`. Nutzung: `README.md`. Alle vier Dokumente pflegt der Hauptagent; ändere sie nur, wenn Dein Briefing es verlangt. Laufender Release: Vertrag `docs/spec.md`, Fahrplan `docs/mission.md`, Pakete und Entscheidungen `.agent/tasks.md`. `docs/spec/index.md` bleibt der Einstieg in den bestehenden Vertrag; `docs/mission_log.md` ist der weitere Produktfahrplan und Backlog.

## Zweck

Workflow-Engine als Webanwendung: Ein FastAPI-Server mit PostgreSQL verteilt Jobs an Worker; die Oberfläche ist React/Vite. Prod läuft unter Windows oder unter Linux mit systemd. Worker sind der eingebaute Server-Worker und Windows-Rechner mit dem Worker-Client.

## Vorlagen

Alte Tools und Marathon 1 (z. B. Transcoder, AQC, Searcher, Restorer, `TOOLBOX`, `ES-ARK-API`) sind nur Vorlagen: Erkenntnisse übernehmen, als eigenen Marathon-Code neu bauen. Nie ihren Code einbinden, importieren oder als Abhängigkeit eintragen; abweichende Ergebnisse sind zulässig. Regel: `docs/spec/index.md`, Abschnitt 1.1.

## Setup

```bash
python3 build.py --test
```

Richtet `.venv` mit Server- und Testpaketen, Node.js, PostgreSQL, Caddy und `ui/node_modules` ein (Internet nur dabei). Ohne Datenordner, UI-Build und Worker-Client. Am Ende stehen die Testbefehle. Bereits erledigte Schritte werden übersprungen.

## Tests

Jeder Befehl läuft unter 170 s.

```bash
.venv/bin/python -m pytest -q -n auto -p no:cacheprovider               # Gesamtsuite, parallel
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_<bereich>.py  # einzelne Datei
.tools/node/bin/node --test "ui/tests/*.test.mjs"                          # Prüfregeln der Oberfläche
.tools/node/bin/node ui/node_modules/typescript/bin/tsc -p ui/tsconfig.json  # Typecheck der Oberfläche
```

- Die Gesamtsuite dauert länger als 170 s; Co-Agenten führen sie deshalb in Gruppen aus (z. B. `tests/test_[a]*.py`, `tests/test_[b-d]*.py` …).
- Die Datenbank-Tests starten eigene PostgreSQL-Server aus `.tools/postgres`; `tests/conftest.py` migriert je Sitzung eine Vorlage-Datenbank und legt je Test eine Kopie an (`CREATE DATABASE … TEMPLATE …`).
- `-p no:cacheprovider` hält Test-Caches aus dem Repo.
- Ein neuer Test nur je Vertragspunkt oder behobenem Fehler. Jeder Bericht nennt die Änderung der Testzahl (`Tests ±n`).
- `BASELINE` (Lauf am unveränderten Stand, erwartet FAIL) gilt nur für Fehlerkorrekturen, nicht für neue Funktionen.

## Basisstand für Diffs

Basis ist der HEAD laut `SNAPSHOT.md` des angehängten Repo-Snapshots.

## Konventionen

- 'app_version' steht auf 2.0.0 und bleibt dort, bis Marathon produktiv ist; danach erhöht jede Iteration die letzte Stelle.
- Python-Dateien in Abschnitten `IMPORTS`, `CONFIG`, `FUNC`, `MAIN`, `EXEC` (nur die nötigen; `EXCEPTIONS` und `STATIC` bei Bedarf).
- `snake_case` für Variablen, Funktionen und Methoden, auch in TypeScript; Bezeichner englisch.
- Texte für Nutzer deutsch, mit „Du“, und wörtlich wie in `docs/spec/`.
- Typannotationen an öffentlichen Schnittstellen; Docstrings für öffentliche Funktionen von Modulen; private Funktionen mit `_`.
- Kommentare nur, wo nötig: kurz, englisch.
- Zeilenenden LF (`.gitattributes`: `* text=auto eol=lf`).
- Kein Umbau nebenbei: Große Dateien nicht ungefragt aufteilen, nichts außerhalb von `FILES` ändern.
- Oberfläche: `docs/spec/ui-rules.md` ist verbindlich (G = gestalterisch, B = bedienerisch, H = Hauptmenüleisten). Maße, Farben und Deckkraft nur aus `ui/src/theme/tokens.css`, Knöpfe nur über `ui/src/components/Button.tsx`, keine Unterstreichung, Inline-Styles nur für Laufzeitwerte.

## README pflegen

Gilt für jede Änderung an `README.md`, auch durch den `doc`-Agenten. Das Grundschema steht zusätzlich als Kommentar oben in der README.

- Feste `##`-Abschnitte in dieser Reihenfolge: Inhaltsverzeichnis, Überblick, Installation, Hinweise zur Verwendung, Anmeldung und Nutzer, Workflows, Worker, Module, Einstellungen, Konfiguration, HTTPS und Zertifikate, Updates, Konsolenbefehle, Entwicklung. Abschnitte nicht umbenennen, verschieben, zusammenlegen, aufteilen oder neu anlegen, außer das Briefing verlangt es ausdrücklich.
- Neues in den fachlich passenden bestehenden `###`-Abschnitt einordnen; einen neuen `###`-Abschnitt nur, wenn keiner passt und das Briefing ihn erlaubt.
- Das Inhaltsverzeichnis verlinkt jede `##`- und `###`-Überschrift im GitHub-Ankerstil (Kleinbuchstaben, Leerzeichen → `-`, Satzzeichen entfernt, Umlaute bleiben). Neue oder umbenannte Überschriften dort nachtragen.
- Jeder `##`- und `###`-Abschnitt endet mit der Zeile `[↑ Inhaltsverzeichnis](#inhaltsverzeichnis)`; `####`-Abschnitte nicht.
- Nur der heutige Stand: keine Release-Bezeichnungen, Altwerte, Migrations- oder Übergangshinweise, Vorgeschichte oder Begründungen („…, weil … entschieden wurde“). Entfallenes ersatzlos streichen, nicht als entfallen markieren.
- Keine Bezüge zur realen Umgebung: keine echten Rechner-, Personen-, Firmen- oder Kundennamen, Domains, Mailadressen, IP-Adressen oder identifizierenden Pfade. Beispiele sind ausgedacht (z. B. `example.com`, `10.20.30.40`, `workstation-07`); feste Programmpfade wie `.cert/caddy/pki/authorities/local/root.crt` und nötige öffentliche Dienstadressen (z. B. von Microsoft) bleiben.
- „Installation“ enthält alle Schritte, um Server und Worker zum Laufen zu bringen. „Hinweise zur Verwendung“ enthält nur kurze Punkte mit Link zum Detailabschnitt.
- Bestehende Formulierungen nur ändern, wenn sich das Verhalten ändert; nichts nebenbei umformulieren.

## Ordnerkarte

```
build.py                    Einrichten/Bauen; `--install` richtet Prod offline ein, `--prod-installer` baut den Prod-Installer, `--update-package` legt unter Windows den allgemeinen Worker-Client bei (sonst Hinweis ohne Client)
run.py                       Starten (Konsole: stop, restart, help; Einzelbefehle: admin-code, test-dummy-code, root-ca, mail-test); `--tray` startet den Tray unter Windows; Exit-Code 77 startet das Einspielen eines Backups
config/marathon.toml        Konfiguration
requirements/               server.txt, client.txt, client-build.txt, test.txt
marathon/common/            Version (app_name, app_version)
marathon/common/client_tag.py Worker-Client beim Download mit Serverdaten kennzeichnen
marathon/common/path_ref.py Pfadobjekt `{location, worker_id, path}`
marathon/common/marathon.ico Symbol für Prod-Installer und Tray
marathon/common/local_bridge.py Port und Origin-Vergleich
marathon/common/folder_scan.py Watchfolder-Ordner in begrenzten Seiten scannen
marathon/common/worker_paths.py Netzwerkfreigaben und workerbezogene Pfadzuordnungen
marathon/common/share_login.py Windows-Anmeldung an Dateiservern
marathon/common/share_mount.py Linux: Freigaben einhängen, aushängen und auflisten
marathon/prod/                setup.py, linux.py, windows.py, tray.py, bundle.py
marathon/prod/mount_helper.py Helfer-Skript und sudoers-Text
marathon.cmd                  Windows-Befehle für Marathon
marathon/packaging.py       Update-Pakete (Signatur und Prüfung)
marathon/updater.py         Updater (nur Standardbibliothek)
marathon/backup_archive.py  Backup-Datei `.mbak` (Verschlüsselung, Lesen, Schreiben)
marathon/restore.py         Backup einspielen (nur Standardbibliothek; python -m marathon.restore)
marathon/modules/           Bausteine (je Ordner ein Modultyp; _job.py Ausführungsvertrag, _files.py Datei-Helfer)
marathon/modules/_pattern.py  Muster-Helfer für Dateinamen, Pfade und Metadaten
marathon/modules/set_metadata/ Metadaten setzen
marathon/modules/analyse/    Analyse; plan.py, media.py
marathon/modules/transcode/   Transcode; plan.py
marathon/modules/collect/     Sammelpunkt in der Engine
marathon/modules/delete/ Baustein Löschen
marathon/worker/            Worker-Laufzeit (python -m marathon.worker)
marathon/worker/fs_listing.py Ordner und Laufwerke auf dem Worker auflisten
marathon/client/            Worker-Client für Windows (Tray, Installation, Verfügbarkeit, Zusatzprogramme, Update)
marathon/client/bridge.py Loopback-Bridge 127.0.0.1:47125
marathon/server/            Server: app.py, config.py, live.py, scheduler.py, worker_supervisor.py, updates.py
marathon/server/microsoft365.py Microsoft-365-Anmeldung (OAuth mit PKCE, Zertifikat und Client-Assertion, Token, `.data/microsoft365.json`)
marathon/server/microsoft365_keeper.py Erneuerung der Microsoft-365-Anmeldung im Hintergrund
marathon/server/share_access.py UNC-Pfade für den Server-Prozess, Aushängen bei geänderten Zugangsdaten
marathon/server/local_worker.py Presence-Token, Tray-Link und Browser-Sitzung als Nachweis des lokalen Rechners
marathon/server/api/local_worker.py /local-worker, /local-worker/exchange, /worker/presence-token, /worker/local-link
  api/workers.py Worker-Verwaltung, Plattform, Freigabeprüfung und Pfadzuordnungen
marathon/server/api/microsoft365.py /settings/mail und /settings/microsoft365 (Einstellungen, Verbinden, Rückleitung, Trennen)
  api/worker.py Worker-Protokoll, Job-Ergebnisse und seitenweise Watchfolder-Scans
marathon/server/api/local_fs.py /local-worker/entries
marathon/server/api/workflow_bind.py `/workflows/{id}/bind-local-worker`
marathon/server/db/worker_fs_requests.py Ordner-Anfragen an Worker
marathon/server/db/worker_scan_requests.py Scan-Anfragen an Worker
  backup_settings.py        Backup-Einstellungen, Backup-Passwort
  backup.py                 Backup-Lauf, BackupRunner
  restore_prepare.py        Einspielen vorbereiten, Start nach dem Einspielen
  api/                      Router unter /api/v1 (Registrierung in api/__init__.py); api/update.py = Updates, api/backup.py = Backup und Einspielen
marathon/server/api/profiles.py Profile-API unter /api/v1
marathon/server/db/profile_writes.py Profile und Profilstände schreiben
marathon/server/db/migrations/versions/0011_profiles.py Profile und Profilstände
  auth/                     Anmeldung, Codes, Sitzungen
marathon/server/auth/names.py Namensregel für Nutzerkonten
marathon/server/auth/devices.py Gerätetext einer Sitzung
marathon/server/mail_templates.py HTML- und Textfassung der Mails
marathon/server/mail_logo.png Logo der Mails (Inline-Anhang)
marathon/server/api/bug_report.py /bug-reports und /bug-reports/status
  db/                       Abfragen und Schreibzugriffe; object_access.py = Freigaben, edit_locks.py = Sperren; dump.py = Datenbank-Export/-Import (python -m marathon.server.db export|import)
  db/share_checks.py       Freigabeprüfungen je Worker und Gültigkeitsdauer
  db/worker_path_mappings.py Gespeicherte Pfadzuordnungen je Worker
  db/migrations/env.py     Alembic-Umgebung
  db/migrations/versions/0001_initial.py Grundschema
  db/migrations/versions/0002_presets.py Presets
  db/migrations/versions/0003_local_worker.py Lokaler Worker
  db/migrations/versions/0004_workflow_control.py Workflow-Steuerung
  db/migrations/versions/0005_local_paths.py Lokale Pfade
  db/migrations/versions/0006_release_a.py Release A
  db/migrations/versions/0007_release_b.py Release B
  db/migrations/versions/0008_watch_scan_pages.py Seiten für Watchfolder-Scans
  db/migrations/versions/0009_worker_paths.py Plattformen, Pfadzuordnungen und Freigabestatus
  db/migrations/versions/0010_module_names.py Modulkennungen umbenennen
marathon/server/db/migrations/versions/0015_session_devices.py Gerätedaten für Sitzungen
  engine/                   Weiterleiten (flow), Jobs, Takt (tick), Worker-Protokoll
marathon/server/engine/watch_scan.py Watchfolder-Scans als Nebenanfrage an Worker
marathon/server/engine/share_reach.py Freigabezugriff je Worker für Jobs und Scans
marathon/server/engine/path_translation.py Plattformbezogene Pfadzuordnungen anwenden
ui/src/                     app/ (Rahmen, navigation.ts, routes.tsx), components/, data/ (api.ts, types.ts, live.ts),
ui/src/theme/tokens.css Tokens für Maße, Farben und Zustände
ui/src/components/Button.tsx Knopf-Komponente (G4)
ui/src/components/CertificateBanner.tsx Banner zum Zertifikat
ui/src/lib/button.ts Klassen der Knopf-Komponente
ui/src/components/RowsField.tsx Zeilenfeld für Moduleinstellungen
ui/src/components/ConfirmDialog.tsx Bestätigungsdialog für Rückfragen
ui/src/lib/local_worker.ts und ui/src/data/local_worker.ts Erkennung im Browser
ui/src/data/notices.ts Hinweis-Speicher für `/notices`
ui/src/lib/microsoft365.ts Status und Popup-Beobachtung
ui/src/lib/certificate_banner.ts Bannertext
ui/src/lib/users.ts         Anzeigename und Löschregeln der Nutzerseite
ui/src/lib/user_names.ts    Namensregel und Namensabfrage
ui/src/lib/user_panel.ts    Kontoeigenschaften und Sitzungen
ui/src/lib/invitations.ts  Einladungen
ui/src/lib/bug_report.ts   Fragen und Sendebedingung des Bug-Reports
ui/src/components/BugReportPanel.tsx Formular „Bug-Report“
ui/src/lib/client_hints.ts Client Hints für Gerätedaten
ui/src/lib/login_mode.ts   Auswahl des Anmeldemodus
ui/src/lib/workflow_filter.ts Filterleiste der Workflow-Liste
ui/src/lib/settings_changes.ts Änderungsvergleich für B5 bei Einstellungen
ui/src/lib/workflow_form_changes.ts Änderungsvergleich für B5 bei Workflow-Formularen
ui/src/lib/worker_form_changes.ts Änderungsvergleich für B5 bei Worker-Formularen
ui/src/lib/path_ref.ts       Pfadobjekt in der Oberfläche
ui/src/lib/module_outputs.ts Dynamische Ausgänge aus Moduleinstellungen
ui/src/lib/local_hints.ts    Rechner-Hinweise und Startwahl
ui/src/lib/worker_path_mappings.ts Pfadzuordnungen von Netzwerkfreigaben bearbeiten
ui/src/pages/WorkerPresencePage.tsx /worker-presence
ui/src/pages/ModulesPage.tsx Adminseite für bausteinbezogene Presets und Profile
ui/src/features/profiles/ProfilePanel.tsx Profile anlegen und bearbeiten
ui/src/features/users/UserPanel.tsx Nutzerkonten und Verbindungen verwalten
ui/src/features/users/InvitePanel.tsx Nutzer einladen
ui/src/lib/profiles.ts Profilbezüge und Profilregeln
ui/src/lib/file_server_credentials.ts Dateiserver-Zugangsdaten verwalten
ui/src/lib/file_servers.ts         Dateiserverstatus und -änderungen
ui/src/lib/module_filters.ts       Filter für Presets und Profile
ui/src/lib/trash.ts Papierkorb-Logik
                            lib/ (reine Logik; Tests unter ui/tests), pages/, features/, theme/
ui/src/features/workflow-editor/ModuleSettingsPanel.tsx Preset im Workflow-Modul speichern
ui/src/features/workflow-editor/edge_bridges.ts Bögen an Linienkreuzungen (Geometrie, Registry)
ui/src/features/workflow-editor/graph_changes.ts Änderungsvergleich für B5 im Workflow-Graphen
ui/src/features/workflow-editor/BridgedEdge.tsx Verbindungslinie mit Bögen
ui/src/lib/canvas_placement.ts Einfügelage beim Klick in der Palette
ui/src/components/ShareDialog.tsx Teilen-Dialog für Workflows und Presets
ui/public/licenses/          Lizenztexte, die mit der Oberfläche ausgeliefert werden
ui/src/features/settings/   Abschnitte der Einstellungen
ui/src/features/settings/Microsoft365Fields.tsx Felder „Microsoft 365“ unter Mailversand
ui/src/features/settings/FileServerPanel.tsx Dateiserver hinzufügen, bearbeiten und prüfen
ui/src/features/settings/use_backup.ts Backup-Status, Polling und Aktionen
ui/src/features/settings/RestorePanel.tsx Panel „Backup einspielen“
ui/src/features/settings/UpdatePanel.tsx Panel „Update einspielen“
tests/                      pytest; conftest.py, auth_helpers.py, records.py
docs/                       spec/ (Vertrag; Einstieg index.md), mission_log.md (Fahrplan), approval.md (Prüfpläne für Martin; alle neuen Prüfpläne kommen dorthin)
docs/spec/ui-rules.md UI-Regelwerk (G, B, H)
```

## Testkarte

| Bereich | Testdateien |
|---|---|
| Einrichten, Bauen, Starten | `test_build_*.py`, `test_run*.py`, `tests/test_build_runtime_retry.py` |
| Dev/Prod und Updates | `test_packaging.py`, `test_updater.py`, `test_api_update.py`, `test_update_waiter.py`, `test_dev_role.py`, `test_build_update_package.py`, `test_update_e2e.py` |
| Prod-Installer | `test_prod_mount_helper.py`, `test_prod_bundle.py`, `test_prod_linux.py`, `test_prod_setup.py`, `test_prod_tray.py`, `test_prod_windows.py`, `test_build_install.py`, `test_run_service.py` |
| Dateiserver-Zugangsdaten | `tests/test_share_mount.py`, `tests/test_share_access.py`, `tests/test_settings_release_mounts.py`, `tests/test_api_fs.py`, `tests/test_share_login.py`, `tests/test_api_file_server_check.py`, `ui/tests/file_server_credentials.test.mjs`, `ui/tests/file_servers.test.mjs` |
| Konfiguration, Einstellungen, Mail, Proxy | `test_server_config.py`, `test_settings_validation.py`, `test_api_settings.py`, `test_api_smtp_settings.py`, `test_mail.py`, `test_proxy.py`, `test_app_proxy.py`, `test_microsoft365.py`, `test_microsoft365_keeper.py`, `test_mail_settings.py`, `test_api_microsoft365.py`, `test_mail_templates.py`, `test_api_bug_report.py`, `ui/tests/bug_report.test.mjs`, `ui/tests/microsoft365.test.mjs`, `ui/tests/certificate_banner.test.mjs`, `ui/tests/notices.test.mjs` |
| Datenbank, Migrationen, Live-Kanal | `test_db_migrations.py`, `test_migration_0004.py`, `test_migration_0005.py`, `test_migration_0006.py`, `test_migration_0007.py`, `test_migration_0008.py`, `test_migration_0009.py`, `test_migration_0010.py`, `test_migration_0011.py`, `test_migration_0012.py`, `test_migration_0015.py`, `test_db_detail_progress.py`, `test_db_seed.py`, `test_db_dump.py`, `test_live.py`, `test_live_notify.py` |
| Zugang, Nutzer | `test_api_auth.py`, `test_api_admin_code.py`, `test_auth_*.py`, `test_auth_names.py`, `test_api_invitations.py`, `test_api_users.py` |
| Freigaben, Besitz, Sperren | `test_share_checks.py`, `test_share_reach.py`, `test_object_access.py`, `test_api_object_access.py`, `test_api_access.py`, `test_api_workflow_access.py`, `test_edit_locks.py`, `test_read_access.py` |
| Profile | `tests/test_api_profiles.py`, `tests/test_profile_writes.py`, `ui/tests/profiles.test.mjs`, `ui/tests/module_filters.test.mjs` |
| Workflows, Assets, Reports | `test_api_workflows.py`, `test_api_activity_progress.py`, `test_api_workflow_progress.py`, `test_api_workflow_graph.py`, `test_api_workflow_schedule.py`, `test_api_read.py`, `test_api_detail.py`, `test_api_assets.py`, `test_api_events.py`, `test_api_report.py`, `test_api_presets.py`, `test_api_graph_presets.py`, `test_presets_schema.py`, `test_report_csv.py`, `test_workflow_issues.py`, `test_workflow_engine_control.py`, `test_workflow_pause.py`, `test_workflow_stop.py`, `test_api_workflow_stop.py`, `test_history_module_id.py` |
| Papierkorb | `test_api_trash.py`, `test_trash_*.py`, `ui/tests/trash.test.mjs` |
| Engine, Zeitsteuerung | `test_engine_*.py`, `test_engine_result_metadata.py`, `test_engine_dynamic_outputs.py`, `test_engine_instant.py`, `test_engine_collect.py`, `test_app_engine_lifespan.py`, `test_schedule*.py`, `test_scheduler.py` |
| Bausteine, Watchfolder, Release A | `test_module_*.py`, `test_module_pattern.py`, `test_module_set_metadata.py`, `test_module_transcode.py`, `test_module_transcode_plan.py`, `test_module_delete.py`, `test_watchfolder_*.py`, `test_watch_writes.py`, `test_release_a_e2e.py` |
| Bausteine, Pfade | `test_path_ref.py`, `test_path_translation.py`, `test_worker_paths.py` |
| Watchfolder-Scans | `test_common_folder_scan.py`, `test_local_watchfolder_e2e.py`, `test_engine_watch_scan.py`, `test_worker_scan_requests.py`, `test_worker_scan_store.py`, `test_api_worker_scan.py` |
| Worker-Protokoll, Worker-Laufzeit, Worker-Seite | `test_api_worker_control_token.py`, `test_api_worker_path_mappings.py`, `test_api_worker.py`, `test_api_worker_polling.py`, `test_api_worker_results.py`, `test_worker_*.py`, `test_worker_metadata.py`, `test_api_workers.py`, `test_availability_rules.py` |
| Worker-Client | `test_client_*.py` (einschließlich `test_client_tag.py`), `test_api_client.py`, `test_client_bridge.py`, `test_client_presence.py` |
| Backup, Einspielen | `tests/test_backup_share_access.py`, `test_backup_archive.py`, `test_backup_settings.py`, `test_backup_service.py`, `test_backup_e2e.py`, `test_api_backup.py`, `test_restore_prepare.py`, `test_api_restore.py`, `test_restore.py`, `test_run_restore.py` |
| Datei-Dialog und lokaler Rechner | `test_api_fs.py`, `test_api_local_fs.py`, `test_api_local_worker.py`, `test_api_worker_fs.py`, `test_worker_fs_requests.py`, `test_local_worker_e2e.py`, `test_api_restart.py` |
| Lokaler Rechner | `test_api_workflow_bind.py`, `test_workflow_local_paths.py`, `test_engine_locality.py` |
| Oberfläche | `ui/tests/user_names.test.mjs`, `ui/tests/user_panel.test.mjs`, `ui/tests/invitations.test.mjs`, `ui/tests/client_hints.test.mjs`, `ui/tests/login_mode.test.mjs`, `ui/tests/users.test.mjs`, `ui/tests/users_page_actions.test.mjs`, `ui/tests/edge_layers.test.mjs`, `ui/tests/*.test.mjs`, `ui/tests/worker_path_mappings.test.mjs`, `ui/tests/module_outputs.test.mjs`, `ui/tests/path_ref.test.mjs`, `ui/tests/local_hints.test.mjs`, `ui/tests/local_worker.test.mjs`, `ui/tests/workflow_control.test.mjs`, `ui/tests/workflow_view.test.mjs`, `ui/tests/edge_bridges.test.mjs`, `ui/tests/canvas_placement.test.mjs`, `ui/tests/settings_changes.test.mjs`, `ui/tests/workflow_form_changes.test.mjs`, `ui/tests/worker_form_changes.test.mjs`, `ui/tests/graph_changes.test.mjs` (Logik aus `ui/src/lib` und `ui/src/features`) |

## Grenzen

- Keine echten Zugangsdaten in Code, Tests oder Ausgaben; keine Zugriffe nach außen außer den Downloads von `build.py --test`.
- `build.py` und `marathon/updater.py` dürfen nichts aus `.venv` importieren.
- Nie gegen Produktivsysteme testen; `.data/`, `.cert/` und `config/marathon.toml` nicht für Tests verändern.
- Windows-Teile (Tray, Registry, PyInstaller) und systemd-Teile laufen in Tests nur mit Ersatzobjekten.
- `marathon/prod/setup.py`, `linux.py`, `windows.py` und `bundle.py` importieren nur die Standardbibliothek, `marathon.server.config` (selbst nur Standardbibliothek) und `marathon.prod.*`, nichts aus `.venv`.
- Änderungen an `ui/package.json` und `ui/package-lock.json` werden nicht über monarch geliefert; Martin nimmt sie lokal mit npm vor.
- Dateien vollständig unter ihrem Repo-Pfad liefern, LF, keine Suffix-Kopien, nie `.pyc` oder Caches.
