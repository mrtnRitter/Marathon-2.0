# Datenbank

Der geltende Schema-Stand entsteht aus den Alembic-Migrationen `marathon/server/db/migrations/versions/0001_initial.py` und `0002_presets.py`. Die Basis kann nicht zurückgenommen werden. Alle Datumsangaben sind `TIMESTAMPTZ`, sofern nicht anders angegeben. `PK`, `FK`, `UQ` und `CHECK` bezeichnen Primär-, Fremd- und Eindeutigkeitsbedingungen sowie Prüfbedingungen.

## Tabellen

| Tabelle | Spalten, Schlüssel und Bedingungen | Live-Kanal |
|---|---|---|
| `auth_codes` | `id TEXT PK`, `email TEXT`, `code_hash TEXT`, `expires_at`, `consumed_at NULL`, `created_at DEFAULT now()`; Index `(email, created_at)` | nein |
| `auth_failures` | `id BIGSERIAL PK`, `email TEXT`, `failed_at DEFAULT now()`; Index `(email, failed_at)` | nein |
| `auth_locks` | `email TEXT PK`, `locked_until` | nein |
| `module_types` | `id TEXT PK`, `name`, `category`, `icon`, `description DEFAULT ''`, `has_input BOOLEAN`, `outputs JSONB DEFAULT []`, `settings JSONB DEFAULT []`, `sort_order INTEGER DEFAULT 0`, `execution TEXT DEFAULT 'none'`; `execution` ist `worker`, `engine` oder `none` | ja |
| `settings` | `key TEXT PK`, `value JSONB`, `updated_at DEFAULT now()` | nein |
| `users` | `id TEXT PK`, `email TEXT UQ`, `display_name DEFAULT ''`, `role` (`user` oder `admin`), `external_subject TEXT NULL UQ`, `created_at DEFAULT now()`, `last_login_at NULL` | ja |
| `workers` | `id TEXT PK`, `name`, `status` (`ready`, `draining`, `stopping`, `stopped`), `ip_address NULL`, `capabilities JSONB DEFAULT []`, `client_version DEFAULT ''`, `last_seen NULL`, `created_at DEFAULT now()`, `skills JSONB DEFAULT []`, `online DEFAULT false`, `token_hash TEXT NULL UQ`, `approved DEFAULT true`, `availability_config JSONB DEFAULT {}`, `availability_revision DEFAULT 0`, `client_available DEFAULT true`, `availability_reason DEFAULT ''` | ja |
| `edit_locks` | `object_type`, `object_id`, `user_id FK users ON DELETE CASCADE`, `token_hash`, `expires_at`, `created_at DEFAULT now()`; PK `(object_type, object_id)`; `object_type = 'workflow'` | nein |
| `object_events` | `id BIGINT IDENTITY PK`, `object_type`, `object_id`, `ts DEFAULT now()`, `actor_user_id NULL FK users ON DELETE SET NULL`, `actor_name`, `text`; Index `(object_type, object_id, ts)` | nein |
| `object_shares` | `object_type`, `object_id`, `user_id NULL FK users ON DELETE CASCADE`, `access` (`view`, `use`, `edit`), `updated_at DEFAULT now()`; `object_type = 'workflow'`; eindeutiger Index auf `(object_type, object_id, COALESCE(user_id, ''))`, Index `(user_id)` | ja |
| `sessions` | `id TEXT PK`, `user_id FK users ON DELETE CASCADE`, `token_hash UQ`, `expires_at`, `last_seen_at DEFAULT now()`, `user_agent DEFAULT ''`, `created_at DEFAULT now()`; Index `(user_id)` | nein |
| `worker_control_sessions` | `id TEXT PK`, `worker_id FK workers ON DELETE CASCADE`, `token_hash UQ`, `expires_at`, `created_at DEFAULT now()`; Index `(worker_id)` | nein |
| `worker_ephemeral_tokens` | `token_hash TEXT PK`, `worker_id FK workers ON DELETE CASCADE`, `purpose` (`control_link` oder `presence`), `expires_at`, `consumed_at NULL`, `created_at DEFAULT now()`; Index `(worker_id, expires_at)` | nein |
| `workflows` | `id TEXT PK`, `name`, `description DEFAULT ''`, `active DEFAULT false`, `current_version DEFAULT 1`, `created_at DEFAULT now()`, `updated_at DEFAULT now()`, `schedule_every NULL`, `schedule_unit NULL`, `schedule_start NULL`, `next_run_at NULL`, `pausing DEFAULT false`, `last_assigned_at NULL`, `schedule_waiting DEFAULT false`, `run_started_at NULL`, `owner_user_id NULL FK users ON DELETE SET NULL`, `deleted_at NULL`; Zeitplanfelder müssen gemeinsam gesetzt sein; `schedule_every >= 1`; Einheiten `minutes`, `hours`, `days`, `weeks`, `months`; Indexe auf `next_run_at` und `owner_user_id` | ja |
| `assets` | `id TEXT PK`, `workflow_id FK workflows ON DELETE CASCADE`, `name`, `status` (`pending`, `in_progress`, `done`, `failed`, `on_hold`), `current_module_id NULL`, `step_status NULL` (`waiting` oder `running`), `list_position DEFAULT 0`, `metadata JSONB DEFAULT {}`, `created_at DEFAULT now()`, `updated_at DEFAULT now()`, `from_module_id NULL`, `from_output_id NULL`, `attempts DEFAULT 0 CHECK >= 0`, `wait_until NULL`; Indexe auf `(workflow_id, current_module_id)` und `(workflow_id, status)` | ja |
| `jobs` | `id TEXT PK`, `workflow_id FK workflows ON DELETE CASCADE`, `module_id`, `status` (`open`, `assigned`, `running`, `cancelling`, `succeeded`, `failed`, `cancelled`, `interrupted`), `worker_id NULL FK workers ON DELETE SET NULL`, `attempt DEFAULT 1`, `progress DEFAULT 0 CHECK 0–100`, `output_id NULL`, `created_at DEFAULT now()`, `started_at NULL`, `finished_at NULL`, `type_id DEFAULT ''`, `version NULL`, `settings JSONB DEFAULT {}`, `pickup_deadline NULL`, `error NULL`; Indexe auf `status`, `(worker_id, status)`, `(workflow_id, module_id)` | ja |
| `watch_modules` | `workflow_id FK workflows ON DELETE CASCADE`, `module_id`, `next_scan_at`, `last_error NULL`, `last_scan_at NULL`; PK `(workflow_id, module_id)`; Index `next_scan_at` | nein |
| `workflow_versions` | `workflow_id FK workflows ON DELETE CASCADE`, `version`, `created_at DEFAULT now()`; PK `(workflow_id, version)` | ja |
| `asset_history` | `id BIGINT IDENTITY PK`, `asset_id FK assets ON DELETE CASCADE`, `ts DEFAULT now()`, `kind` (`success`, `error`, `info`), `text`, `module_id NULL`; Index `(asset_id, ts)` | ja |
| `job_assets` | `job_id FK jobs ON DELETE CASCADE`, `asset_id FK assets ON DELETE CASCADE`, `output_id NULL`, `outcome NULL` (`result`, `error`, `cancelled`, `interrupted`), `finished_at NULL`, `error NULL`; PK `(job_id, asset_id)`; Index `asset_id` | ja |
| `log_lines` | `id BIGINT IDENTITY PK`, `workflow_id FK workflows ON DELETE CASCADE`, `module_id NULL`, `job_id NULL FK jobs ON DELETE CASCADE`, `ts DEFAULT now()`, `level` (`debug`, `info`, `warn`, `error`), `text`, `asset_id NULL`; Indexe auf `asset_id`, `job_id`, `(workflow_id, module_id, ts)` | ja |
| `watch_files` | `workflow_id`, `module_id`, `path`, `size`, `mtime_ns`, `stable_since`, `asset_id NULL FK assets ON DELETE SET NULL`, `missing_since NULL`; PK `(workflow_id, module_id, path)`; FK `(workflow_id, module_id)` zu `watch_modules` mit `ON DELETE CASCADE`; Index `asset_id` | nein |
| `workflow_modules` | `workflow_id`, `version`, `id`, `type_id FK module_types`, `name`, `position_x`, `position_y`, `settings JSONB DEFAULT {}`, `locked DEFAULT false`, `description DEFAULT ''`; PK `(workflow_id, version, id)`; FK zu `workflow_versions` mit `ON DELETE CASCADE` | ja |
| `workflow_connections` | `workflow_id`, `version`, `source_module_id`, `source_output_id`, `target_module_id`; PK `(workflow_id, version, source_module_id, source_output_id)`; beide Modul-FKs referenzieren `workflow_modules` derselben Version und löschen kaskadierend | ja |
| `presets` | `id TEXT PK`, `name`, `description DEFAULT ''`, `owner_user_id NULL FK users ON DELETE SET NULL`, `created_at DEFAULT now()`, `updated_at DEFAULT now()` | ja |

## Live-Kanal

`0001_initial.py` legt für `module_types`, `workflows`, `workflow_versions`, `workflow_modules`, `workflow_connections`, `workers`, `assets`, `jobs`, `job_assets`, `asset_history`, `log_lines`, `users` und `object_shares` je zwei Trigger an. Der Schreib-Trigger läuft nach `INSERT` oder `DELETE`; der Update-Trigger läuft nach `UPDATE` nur, wenn `OLD.* IS DISTINCT FROM NEW.*`. Beide rufen `marathon_notify_change()` auf, die `pg_notify('marathon_changes', TG_TABLE_NAME)` sendet. `auth_locks` und alle übrigen Basistabellen haben keine Live-Trigger.

`0002_presets.py` legt für `presets` dieselben beiden Trigger an. Für keine der übrigen Tabellen aus `0001_initial.py` oder `0002_presets.py` werden Live-Trigger angelegt.

## Grundregeln und Seed

Aktive Jobs haben die Zustände `assigned`, `running` oder `cancelling`. Ein Asset hat höchstens einen aktiven Job. Der Dateipfad stammt aus `metadata.path`, andernfalls aus `metadata.source_path`; Änderungen schreiben nach `metadata.path`.

`seed_defaults()` in `marathon/server/db/seed.py` legt fehlende Einstellungen mit `ON CONFLICT DO NOTHING` an: `folder_dialog.server_address`, `proxy.public_url`, `proxy.builtin` und `proxy.trusted_proxies`. Ebenso legt es bei Bedarf `server-worker` mit Name „Server-Worker“, Zustand `ready`, `online = false`, Skills aus `config.server_worker.skills`, leeren Fähigkeiten und leerer Client-Version an.
