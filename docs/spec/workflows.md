# Workflow-, Graph-, Asset- und Report-API

Das Datenbankschema steht in [database.md](database.md); Zugriffsregeln und Sperren in [access.md](access.md).

## Workflowzustand und Listen

`GET /api/v1/workflows` liefert sichtbare Workflows; Dashboard, Assetlisten und Reports filtern nach denselben Workflow-Rechten. `GET /api/v1/workflows/{id}` liefert einen sichtbaren Workflow, sonst `404` „Workflow nicht gefunden“. Workflow-Einträge enthalten die Liste `issues` mit den Namen der Module, deren Einstellungen ungültig sind, sowie `shared` (`true`, wenn mindestens eine Freigabe an Nutzer oder „Alle“ besteht; der Besitz zählt nicht als Freigabe). Außerdem enthalten sie `notices`: je Hinweis `{"module": Modulname, "kind": "preset" | "profile", "id": str, "name": Name des Presets bzw. Profils}` für die Module der aktuellen Version (ohne Duplikate je Modul, Art und ID; sortiert nach Modul wie `issues`, dann Preset vor Profil, dann Name), für die der Editor einen Hinweis auf einen neuen Stand zeigt ([presets.md](presets.md), „Hinweise auf neue Stände“): Das Modul trägt einen älteren Stand seines Presets oder eines Profils, oder das Preset bzw. Profil ist gelöscht. Die Regel ist dieselbe wie für `POST /api/v1/workflows/{id}/notices` (ein gemeinsamer Server-Baustein, E75). Für Nicht-Admins entfallen Profilhinweise zu Einstellungen, die im Preset-Stand des Moduls ausgeblendet sind (`hidden_keys`); ein ausgeblendetes `_preset` unterdrückt den Preset-Hinweis nicht (E76, Martin). Ein Preset gilt als gelöscht, wenn es fehlt, im Papierkorb liegt oder der Stand des Moduls fehlt; unbekannte Profile ergeben keinen Hinweis. `notices` verhindern den Start nicht (Martin).

`POST /api/v1/workflows` erstellt einen Workflow (`201`) aus `{name, description, schedule?}`; `schedule` enthält `every`, `unit` und `start`. Ein Nutzer wird Besitzer, ein Admin legt einen nur für Admins zugänglichen Workflow an. `POST /api/v1/workflows/{id}/duplicate` dupliziert einen Workflow (`201`) für Nutzer mit mindestens `edit`, die alle Presets und Profile des Workflows verwenden dürfen (Regel W, [presets.md](presets.md); sonst `422` „Nicht für alle Empfänger freigegeben: …“); die Kopie gehört dem ausführenden Nutzer, bei Admins ist sie nur für Admins zugänglich.

`PUT /api/v1/workflows/{id}` ändert Metadaten und Zeitplan und benötigt `edit` sowie `X-Edit-Lock`. `DELETE /api/v1/workflows/{id}` benötigt `owner`, verschiebt den Workflow in den Papierkorb und antwortet `204`. `DELETE /api/v1/trash/{object_type}/{object_id}` (nur Admins) löscht einen Workflow oder ein Preset im Papierkorb endgültig, mit demselben Umfang wie die Bereinigung nach 30 Tagen; die Antwort ist `200` `{ "id", "name" }`. Ein anderer Typ, ein fehlendes Objekt oder ein Objekt außerhalb des Papierkorbs ergibt `404` „Nicht mehr im Papierkorb“.

`PUT /api/v1/workflows/{id}/active` nimmt `{ "active": bool }` an und benötigt mindestens `use`: `true` startet oder setzt fort, `false` pausiert. `POST /api/v1/workflows/{id}/stop` stoppt sofort, benötigt mindestens `use` und liefert den Workflow; ein unbekannter Workflow ergibt `404` „Workflow nicht gefunden“. Zustände und Wirkung stehen in [engine.md](engine.md) unter „Worker und Workflow“. Workflow-Einträge enthalten `active`, `pausing`, `paused` und `asset_counts` je Asset-Status einschließlich `cancelled`.

## Graph

`GET /api/v1/workflows/{id}/graph` liefert die aktuelle Workflow-Version. Jedes Modul ist ein Modultyp aus `module_types` und enthält `id`, `type_id`, `name`, `description`, `position` (`x`, `y`), `settings`, `locked` und `counters`. Die Zähler sind `waiting`, `running`, `done`, `failed`, `discovered` und `new` (Watchfolder: Assets des letzten Scans, `discovered` ohne diese; siehe [local-watchfolder.md](local-watchfolder.md)). `done` zählt Ergebnisse mit `outcome = 'result'`, deren `output_id IS NULL OR output_id <> 'error'`. Ist `workflows.counters_since` gesetzt (nach einem Stopp), zählen `done` nur Ergebnisse mit `job_assets.finished_at >= counters_since`, `failed` nur Assets mit `updated_at >= counters_since` und `discovered` nur Einträge, deren Asset `created_at >= counters_since` hat; `waiting` und `running` sind Ist-Zustände.

Jede Verbindung enthält `source_module_id`, `source_output_id` und `target_module_id`; ihre `id` ist `{workflow_id}-{source_module_id}-{source_output_id}`. Die Graphantwort enthält außerdem `workflow_id`, `version`, `modules` und `connections`.

`PUT /api/v1/workflows/{id}/graph` nimmt `{base_version, modules, connections}` an. Ein Modul enthält `id`, `type_id`, `name`, optional `description` und `settings`, `position` sowie `locked`. Die Verbindung enthält Quellmodul, Ausgangs-ID und Zielmodul. Speichern benötigt `edit` und eine gültige Bearbeitungssperre. Eine veraltete `base_version` ergibt `409` „Workflow wurde zwischenzeitlich geändert. Bitte neu laden.“ Ein unbekannter Modultyp ergibt `422` „Unbekannter Modultyp: {type_id}“.

`GET /api/v1/module-types` liefert alle Modultypen. Beim Speichern werden Verbindungen gegen Typ, Eingänge und Ausgänge validiert. Nach erfolgreichem Speichern werden Module, die nicht mehr im Graphen vorkommen, aus der laufenden Bearbeitung entfernt.

`POST /api/v1/workflows/{id}/graph/impact` nimmt den vorgeschlagenen Graphen an und liefert `{ "removed_modules": [{"id", "name", "assets", "jobs"}], "assets": n, "jobs": n }`; enthalten sind entfernte Module mit laufenden Assets. Unbekannte Workflows ergeben `404`; die Berechtigung `edit` ist erforderlich.

`POST /api/v1/workflows/{id}/notices` nimmt `{"modules": [{"id": str, "type_id": str, "settings": object}]}` (1–500 Module, IDs eindeutig, sonst `422`) und liefert `{"modules": {Modul-ID: [Hinweis, …]}}` mit einem Eintrag je angefragtem Modul; ein Hinweis ist `{"kind": "preset" | "profile", "id": str, "name": str, "current_revision": int | null, "deleted": bool}` (`current_revision` ist bei `deleted` `null`, `name` ist leer bei fehlendem Preset). Reihenfolge je Modul: Preset zuerst, dann Profile in der Reihenfolge ihres ersten Vorkommens in den Einstellungen (Schema-Reihenfolge); je Modul, Art und ID ein Hinweis. Die Regel ist dieselbe wie für `notices` der Workflow-Liste, angewandt auf die übergebenen Einstellungen statt auf die gespeicherte Version; unbekannte Bausteine ergeben eine leere Liste. Unbekannte Workflows ergeben `404`; die Berechtigung `view` genügt. Die Route schreibt nichts.

## Aktivität, Assets und erneute Verarbeitung

`GET /api/v1/workflows/{id}/modules/{module_id}/activity` liefert `{jobs, assets, workers, logs}` für das Modul. Jeder Teil hat ein eigenes Zeitfenster: `jobs_window`, `assets_window`, `workers_window`, `logs_window` (je `start|day|hour|minute`); fehlt einer, gilt `window` (Standard `start`). Fensterbeginn: `start` = `workflows.counters_since` (ohne: kein Beginn, alles zählt), `day` 24 h, `hour` 60 min, `minute` 60 s vor jetzt.

- **Assets** (Fenster `assets_window`): Assets mit `current_module_id` = Modul; `done` und `failed` nur mit `updated_at >=` Fensterbeginn, alle übrigen immer.
- **Jobs** (Fenster `jobs_window`): Jobs dieses Moduls zu den Assets nach der Asset-Regel in diesem Fenster; beendete Jobs (`succeeded`, `failed`, `cancelled`, `interrupted`) nur mit `COALESCE(job.finished_at, job.created_at) >=` Fensterbeginn, alle übrigen immer.
- **Worker** (Fenster `workers_window`): die Worker der Jobs, die die Job-Regel in diesem Fenster ergibt; `avg_rate` im selben Fenster ([progress.md](progress.md)).
- **Logs** (Fenster `logs_window`): die neuesten 500 Warnungen und Fehler mit `ts >=` Fensterbeginn, in Zeitreihenfolge aufsteigend; Felder: Zeit, Stufe, Asset (Name oder –), Worker (Name oder –) und Text. Ohne solche Einträge zeigt die Oberfläche „Keine Vorkommnisse“.

`GET /api/v1/assets` akzeptiert optional `workflow_id` und `status` (`pending`, `in_progress`, `done`, `failed`, `on_hold`, `cancelled`) und liefert nur Assets zugänglicher Workflows. `GET /api/v1/assets/{id}` liefert die Asset-Details einschließlich Metadaten, Zeitstrahl und Logs. Die Zeitleiste verwendet je Ergebnis die `output_id` aus `job_assets`.

`POST /api/v1/assets/reprocess` nimmt Asset-IDs und optional `target_workflow_id` an. Nutzer benötigen mindestens `use` sowohl für die Quell- als auch für die Ziel-Workflows. Die erneute Verarbeitung setzt `from_module_id`, `from_output_id`, `wait_until` auf `NULL` und `attempts` auf `0`; eine feste Obergrenze für die Anzahl der Assets gibt es nicht. Assets mit `cancelled` lassen sich wie erledigte erneut verarbeiten.

## Reports

`GET /api/v1/reports/job-status` liefert `{start, end, rows, totals}` für `start` und `end` mit Zeitzone sowie optional `workflow_id`. Jede Zeile enthält `workflow_id`, `workflow_name`, `counts` und `total`; `counts` umfasst `open`, `assigned`, `running`, `cancelling`, `succeeded`, `failed`, `cancelled` und `interrupted`. `totals` enthält aggregierte `counts` und `total`. Der Zeitbereich ist am Anfang eingeschlossen und am Ende ausgeschlossen. `end` muss nach `start` liegen; andernfalls `422` „Ende muss nach dem Start liegen“. Eine Zeitangabe ohne Zeitzone ergibt `422` „Zeitangabe ohne Zeitzone“. Ein nicht zugänglicher Workflow ergibt `404` „Workflow nicht gefunden“.

`GET /api/v1/reports/job-status.csv` liefert denselben Bericht als CSV-Anhang. Die CSV verwendet Semikolon als Trennzeichen und enthält Workflow, Gesamt, offen, läuft, erfolgreich, fehlgeschlagen, abgebrochen und Prozent erfolgreich; Zeilen beginnen bei Bedarf mit einem Apostroph, damit Tabellenprogramme sie nicht als Formeln ausführen.

## Ausgabe und Zählung

Ein unbekannter oder nicht zugänglicher Workflow bleibt in Listen, Dashboard, Assets und Reports unsichtbar. Ein Zähler `done` schließt Fehlerausgänge aus; Ergebnisse ohne Ausgangs-ID zählen als erledigt. Fehlerhafte Moduleinstellungen erscheinen in `issues` nur als Modulnamen.

## Geplant für Release Analyse: Asset-Aufbewahrung

„Asset-Aufbewahrung“ in den Workflow-Eigenschaften: je Workflow eine Frist in ganzen Tagen oder „Unbegrenzt“. Standard ist „Unbegrenzt“ (keine automatische Löschung ohne bewusst gesetzte Frist). Die Einstellung betrifft Marathon-Datensätze, nie Mediendateien. Die Aktivitäts-Zeitfenster bleiben unverändert und filtern weiterhin nur die Ansicht.

- Die Frist beginnt beim Eintritt in einen Endzustand (`done`, `failed`, `cancelled`), nicht beim Anlegen oder Ändern von Metadaten. Bei Wiederaufnahme ist das Asset nicht löschbar; bei erneutem Abschluss beginnt die Frist neu. Wartende, laufende und angehaltene Assets sowie Assets mit noch nicht endgültig beendeten Jobs bleiben erhalten.
- Abgelaufene Asset-Datensätze samt Messwerten und zugehöriger Asset-Historie begrenzt und in kleinen Blöcken serverseitig bereinigen. Vor dem Löschen den Zustand erneut prüfen. Geteilte Job-Daten anderer Assets und die allgemeine Log-Aufbewahrung bleiben unberührt. Eine Verkürzung der Frist muss vor dem Speichern ausdrücklich auf die mögliche endgültige Löschung bereits abgeschlossener Einträge hinweisen.
- Quellerkennung und Asset-Datensatz entkoppeln: Unveränderte Dateien im Watchfolder dürfen nach der Bereinigung nicht wieder als neue Assets erscheinen. Die Wiedererkennung einer tatsächlich geänderten Datei und die vorhandenen Stopp-Regeln dürfen sich dadurch nicht ändern.
- Abnahme: Zwei Workflows mit verschiedenen Fristen; vor der Frist bleibt das abgeschlossene Asset sichtbar, danach greift nur die eigene Workflow-Frist. „Unbegrenzt“, laufende Assets, verbundene aktive Jobs, Mediendateien und die Wiedererkennung im Watchfolder bleiben unverändert.
