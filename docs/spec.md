# Marathon 2.0 – Architektur & verbindlicher Systemvertrag

Zentrale, widerspruchsfreie Spezifikation für Marathon 2.0. Begleitendes Release- und Backlog-Protokoll: `docs/mission_log.md`.

Bezeichner im Code englisch (`snake_case`), Texte für Nutzer deutsch und wörtlich wie hier.

- **Teil 1** hält die entschiedenen Architektur-Grundsätze fest.
- **Teil 2** beschreibt den **bereits umgesetzten** Systemvertrag für Kern, Engine und Worker-Steuerung (Stand Migration `0009`, Worker-Protokoll 2; Abnahme offen).
- **Teil 2a** beschreibt den Vertrag für den Release *HTTPS* (keine Migration, Worker-Protokoll unverändert).
- **Teil 3** beschreibt den **geplanten** Vertrag für die Releases *Zugang & Nutzer*, *Worker-Client & Steuerung*, *Datei- und Ordner-Dialog* und *Lokale Watchfolder & Rechnerwechsel* (Zugang & Nutzer: Migration `0010_users`, Worker-Protokoll unverändert; Worker-Client & Steuerung: Migration `0011_worker_client`, Worker-Protokoll 3, umgesetzt; übrige Releases: eigene Migrationen, noch nicht umgesetzt). Offene Punkte und Entscheidungen je Release stehen in `docs/mission_log.md` und gehen bis zur Klärung vor; nach der Klärung werden sie hier eingearbeitet. Der vorgelagerte Release *HTTPS* steht in Teil 2a. Migration und Protokollnummer je Release werden bei der Klärung festgelegt. Wo Teil 3 Punkte aus Teil 2 erweitert oder ablöst, ist das markiert und gilt ab Umsetzung von Teil 3.
- **Teil 4** beschreibt den ersten Wurf des Releases *Modul-Builder* (Migration `0012_macros`, Worker-Protokoll unverändert; umgesetzt). **Abgelöst:** Martin hat am 03.12.2026 den Rückbau entschieden; Teil 4 beschreibt den Code nur noch bis zum Release *Modul-Builder zurückbauen* (`docs/mission_log.md`).
- **Teil 5** beschreibt den Vertrag für den Release *Freigaben & Besitz* (Migration `0013_access`, Worker-Protokoll unverändert; umgesetzt). Er löst alle früheren Rechte-Regeln für Workflows und Module ab. Mit dem Rückbau des Modul-Builders entfallen seine Modul-Teile; ein freigegebener Workflow gibt dann alle seine Module mit frei.
- **Teil 6** beschreibt den Vertrag für den Release *Presets – Gerüst* (Migration `0002_presets`, Worker-Protokoll unverändert; umgesetzt, Abnahme offen).
- **Teil 7** beschreibt den geplanten Vertrag für den Release *Dev & Prod – Umgebungen und Updates* (Migration `0003_packages`, nach dem Rückbau des Modul-Builders `0004_packages`; Worker-Protokoll 3 mit optionalen Feldern).
- Die Migrationen `0001`–`0014` sind seit dem Housekeeping in der Basis `0001` zusammengefasst; neue Migrationen bauen darauf auf.

---

# Teil 1: Architektur & Grundsätze

## 1.1 Ziel, Rahmen & Leitplanken

- **Workflow-Engine als Webanwendung** im lokalen Netz, optional später öffentlich erreichbar.
- **Ein Server** liefert die Weboberfläche aus, steuert die Workflows und hält die PostgreSQL-Datenbank.
- **Worker-Rechner** führen einen kleinen installierten Worker-Client aus, der ausschließlich ausgehende Verbindungen zum Server aufbaut.
- **Node-Editor im Browser** (React Flow / xyflow) mit Bedienung und Oberfläche nach Vorbild FileFlows.
- **Eigener, schlanker Kern** ohne Übernahme von Altcode; interne Bezeichnung „m2“, im Code `marathon`, Startversion **2.0.0**.
- **Betriebssystem:** Start auf Windows 11 (Server und Worker), später Linux; der Code ist von Anfang an plattformunabhängig.
- **Leitprinzip Entkopplung (Nutzer vs. Worker):** Nutzerkonten (`users`) und Worker-Rechner (`workers`) sind streng voneinander getrennt. Nutzer erhalten Zugriff auf Workflows über ihren Account; Worker authentifizieren sich als eigenständige Geräte über ihr individuelles Worker-Token (Details in Teil 3).

**Leitplanken für Skalierbarkeit und Wartbarkeit**

- **Kein fachlicher Zustand im Server-RAM:** Alle fachlichen Zustände stehen in PostgreSQL (mehrere Server-Prozesse parallel möglich). Transiente Kanal-/Long-Poll-Mechanismen halten keinen fachlichen Dauerzustand.
- **Versionierte Schnittstellen:** Server, Worker-Client und Oberfläche sprechen nur über klar definierte, versionierte APIs (`/api/v1/…`, Worker-Protokollversion).
- **Schemaänderungen nur über Migrationen** (`marathon/server/db/migrations/versions/`).
- **Erweiterbarer Modulkatalog:** Neue Modultypen kommen unter `marathon/modules/` ohne Änderung am Engine-Kern dazu.
- **Konfiguration statt Hardcoding:** Einstellungen liegen in `config/marathon.toml` (bzw. in der Tabelle `settings` mit Config-Startwerten), Zugangsdaten niemals im Code oder in `marathon.toml`.

## 1.2 Kernidee & Begriffe

> Es gibt eine **Liste von Assets**. Die Assets durchlaufen einen **Workflow** aus **Modulen**.
> Damit ein Asset ein Modul durchläuft, erzeugt der Server einen **Job**. **Worker** holen sich Jobs ab, verarbeiten sie und melden Fortschritt, Logs und Ergebnis.
> Mit jedem Ergebnis ändert sich der **Status** des Assets auf der Liste, bis es das Ende des Workflows erreicht.

- **Der Server entscheidet, der Worker führt aus:** Der Worker kennt keinen Workflow, nur seinen Job.
- **Abholen statt Zuschieben:** Worker bauen ausschließlich ausgehende Verbindungen zum Server auf.
- **Asset-Neutralität:** Für den Kern ist ein Asset ein Listeneintrag mit Kennung, Name und frei belegbaren Metadaten; erst die Module interpretieren den Inhalt.

| Begriff | Bedeutung |
|---|---|
| **Workflow** | Versionierte Definition aus Modulen und ihren Verbindungen. Jeder Workflow hat genau eine Asset-Liste. |
| **Modultyp** | Baustein aus dem Katalog (`marathon/modules/`). Beschreibt Eingang, Ausgänge, Einstellungen und Ausführungsart (`worker`, `engine`, `none`). |
| **Modul** | Ein im Workflow platzierter Modultyp mit eigenen Einstellungen. |
| **Ausgang** | Benannter Ausgang eines Moduls (typischerweise *Erfolg* und *Fehler*). Verbindungen führen vom Ausgang zum nächsten Modul. |
| **Asset** | Eintrag auf der Liste eines Workflows mit Gesamtstatus, Schrittstatus, Position (aktuelles Modul), Metadaten und Historie. |
| **Job** | Arbeitsauftrag: ein Modul für ein oder mehrere Assets. Hat Versuche, Fortschritt und ein Ergebnis je Asset. |
| **Worker** | Rechner mit Worker-Laufzeit/-Client. Hat gemeldete Fähigkeiten (`capabilities`), konfigurierte Fähigkeiten-Rangliste (`skills`), Status, Verbindungsstatus und Client-Version. |
| **Historie** | Unveränderliche, angehängte Protokolleinträge zu Statuswechseln, Fehler- und Erfolgsmeldungen. |

## 1.3 Datenhaltung, Oberfläche, Installation & Auto-Update

- **Datenhaltung:** Eine **PostgreSQL**-Datenbank für alles. Der aktuelle Zustand wird direkt gespeichert; jede Zustandsänderung schreibt in derselben Transaktion die Historie/Logs mit.
- **Oberfläche (Vorbild FileFlows):**
  - Nur **Dark Theme** (vorerst kein helles Theme), zentrale Farben und Statusfarben (`ui/src/theme/`).
  - Durchgängige Monospace-Schrift (**JetBrains Mono**, OFL), lokal ausgeliefert.
  - Feste Seitenleiste (**Dashboard**, **Workflows**, **Assets**, **Worker**, **Einstellungen** – Sichtbarkeit ab Teil 3 rollenabhängig). Innerhalb eines Workflows Reiter **Module** (*Überwachen* / *Bearbeiten*) und **Assets**; Asset-Detail mit Kopfdaten, Metadaten, Zeitstrahl und Logs.
- **Installation & Abhängigkeiten:** Alles lokal im Projektordner über `build.py` (`.venv`, gepinnte Requirements `requirements/server.txt`, `requirements/client.txt` und `requirements/client-build.txt`, lokales PostgreSQL unter `.tools/postgres`, lokales Node.js unter `.tools/node` nur zum Bauen, gebaute Oberfläche unter `marathon/server/static`). Zur Laufzeit wird nichts aus dem Internet nachgeladen.
- **Architektur-Vorgabe Auto-Update (für späteren Rollout im Backlog):**
  - Aufbau des Worker-Clients aus einem kleinen, selten geänderten **Starter** und der austauschbaren **Client-Laufzeit**.
  - Rollout geht vom Server aus (Freigabe für alle oder ausgewählte Worker); Client erfährt per Lebenszeichen von neuen Versionen, lädt das Paket, prüft die Prüfsumme, lässt laufende Jobs auslaufen (Drain), tauscht die Laufzeit, startet neu und meldet die neue Version.
  - **Rückfall:** Startet die neue Version nicht sauber, kehrt der Starter zur vorherigen Version zurück und meldet den Fehler.
  - Server und Client tragen dieselbe Versionsnummer (Start `2.0.0`); Module sollen perspektivisch über denselben Weg verteilt werden.

**Referenzen (Vorbild & Bausteine):** FileFlows Webconsole-Dokumentation (Dashboard, Files, Flows, Flow-Editor, Agents, Updates), React Flow (`xyflow/xyflow`, MIT).

---

# Teil 2: Aktueller Systemvertrag – Kern, Engine & Worker-Steuerung (umgesetzt, Migration `0009`, Protokoll 2)

Widerspruchsfreie Zusammenfassung des aktuell umgesetzten Standes (Engine + Live-Kanal + Zeitplan-Wartemodus + Worker-Steuerung).

## 2.1 Konfiguration `config/marathon.toml`

Lader: `load_server_config()` in `marathon/server/config.py`. Enthält `host`, `port`, `[database]` sowie:

```toml
[engine]
tick_interval_s = 0.5   # Takt der Engine in Sekunden (0.05–10)
poll_timeout_s = 25     # So lange hält der Server die Anfrage eines Workers offen (1–60)
worker_timeout_s = 30   # Ohne Meldung gilt ein Worker danach als ausgefallen (10–600)
pickup_timeout_s = 10   # Abhol-Frist für zugeteilte Jobs (1–600)
max_attempts = 3        # Unterbrochene Versuche je Asset und Modul (1–10)

[server_worker]
enabled = true                                      # Server-Worker mit dem Server starten
skills = ["copy_file", "move_file", "rename_file"]  # Fähigkeiten ab Werk, oben = höchste Prio; danach gilt die Worker-Seite

[folder_dialog]
server_address = ""     # Standard für die Server-Adresse im Ordner-Dialog (Rechnername oder IP, z. B. 10.0.77.11); danach gilt der Wert aus der Oberfläche
```

```python
@dataclass(frozen=True)
class EngineConfig:
    tick_interval_s: float = 0.5
    poll_timeout_s: float = 25.0
    worker_timeout_s: float = 30.0
    pickup_timeout_s: float = 10.0
    max_attempts: int = 3

@dataclass(frozen=True)
class ServerWorkerConfig:
    enabled: bool = True
    skills: tuple[str, ...] = ("copy_file", "move_file", "rename_file")

@dataclass(frozen=True)
class FolderDialogConfig:
    server_address: str = ""

# ServerConfig enthält zusätzlich:
#   engine: EngineConfig = field(default_factory=EngineConfig)
#   server_worker: ServerWorkerConfig = field(default_factory=ServerWorkerConfig)
#   folder_dialog: FolderDialogConfig = field(default_factory=FolderDialogConfig)
```

Validierung:
- Zahlen: `int` oder `float`, nie `bool`; `max_attempts` nur `int`.
- Unbekannte Schlüssel (u. a. früheres `last_choice` oder `[server_worker] max_parallel`) werden ignoriert. `host` bleibt rein in der Konfiguration und ist nicht in der Oberfläche änderbar.
- `server_address`: Text, leer oder `^[A-Za-z0-9._-]{1,253}$`; sonst `ConfigError` „[folder_dialog] server_address in {datei} muss ein Rechnername oder eine IP-Adresse sein“.
- `skills`: Liste von Texten, je `^[a-z0-9_]{1,64}$`, ohne Doppelte; sonst `ConfigError` „[server_worker] skills in {datei} muss eine Liste von Modultyp-IDs ohne Doppelte sein“.
- Übrige Fehler: `ConfigError` mit Abschnitt und Schlüssel, z. B. `[engine] poll_timeout_s in <datei> muss eine Zahl zwischen 1 und 60 sein`.

## 2.2 Datenbank (Stand Migration `0009`) & Seed

Aktueller Schema-Stand nach Migrationen `0001`–`0009` (`0005_engine.py`, `0006_live_notify.py`, `0007_schedule_waiting.py`, `0008_worker_release.py`, `0009_worker_cleanup.py`):

| Tabelle | Wesentliche Spalten & Constraints |
|---|---|
| `module_types` | `execution TEXT NOT NULL DEFAULT 'none'` (`CHECK execution IN ('worker','engine','none')`) |
| `workflows` | `pausing BOOLEAN NOT NULL DEFAULT false`, `last_assigned_at TIMESTAMPTZ NULL`, Zeitplan-Felder |
| `assets` | `from_module_id TEXT NULL`, `from_output_id TEXT NULL`, `attempts INTEGER NOT NULL DEFAULT 0` (`CHECK >= 0`), `wait_until TIMESTAMPTZ NULL` *(Erweiterung um `locality_worker_id` in Teil 3)* |
| `jobs` | `type_id TEXT NOT NULL DEFAULT ''`, `version INTEGER NULL`, `settings JSONB NOT NULL DEFAULT '{}'`, `pickup_deadline TIMESTAMPTZ NULL`, `error TEXT NULL`; `ck_jobs_status`: `status IN ('open','assigned','running','cancelling','succeeded','failed','cancelled','interrupted')`; Index `ix_jobs_status` |
| `job_assets` | `output_id TEXT NULL`, `outcome TEXT NULL` (`CHECK outcome IS NULL OR outcome IN ('result','error','cancelled','interrupted')`), `finished_at TIMESTAMPTZ NULL`, `error TEXT NULL` |
| `workers` | `skills JSONB NOT NULL DEFAULT '[]'`, `online BOOLEAN NOT NULL DEFAULT false`, `ck_workers_status`: `status IN ('ready','stopping','stopped')` (frühere Spalten `priorities`, `max_parallel`, `client_slots` sind mit `0009` entfernt; *Erweiterung um `draining`, `token_hash`, `approved`, `availability_config` usw. in Teil 3*) |
| `log_lines` | `asset_id TEXT NULL` (ohne Fremdschlüssel, damit Logs das Löschen eines Assets überleben), Index `ix_log_lines_asset_id` |
| `settings` | `key TEXT PRIMARY KEY`, `value JSONB NOT NULL`, `updated_at TIMESTAMPTZ NOT NULL DEFAULT now()` |

**Grundregeln:**
- Aktive Jobs: `active_job_statuses = ("assigned", "running", "cancelling")`. Ein Asset hat höchstens einen aktiven Job.
- Dateipfad eines Assets: `metadata["path"]`, sonst `metadata["source_path"]`; geändert wird immer `metadata["path"]`.

**Standardwerte (`marathon/server/db/seed.py`):**

```python
def seed_defaults(connection: Connection, config: ServerConfig) -> None
```

Aufruf in `python -m marathon.server.db upgrade` nach `upgrade_database()` in eigener Transaktion (also bei jedem `run.py`-Start). Schreibt nur fehlende Werte (`ON CONFLICT DO NOTHING`):
- `settings`: `folder_dialog.server_address` = `config.folder_dialog.server_address` (JSON-Text).
- `workers`: Zeile `server-worker`, Name „Server-Worker“, `status 'ready'`, `online false`, `skills` = `config.server_worker.skills`, `capabilities '[]'`, `client_version ''`.

## 2.3 Modulkatalog

- Optionaler Schlüssel im Deskriptor `MODULE["execution"]`: `"worker"` (läuft als Job auf einem Worker), `"engine"` (erledigt die Engine), `"none"` (wird nicht ausgeführt). Standard `"none"`; anderer Wert → `CatalogError`. `build_catalog()` gibt den Schlüssel immer mit aus; `sync_module_types()` schreibt ihn in `module_types.execution`.
- Ausgänge mit `"data": True` sind keine Asset-Wege (Prioliste `list`). Die Engine folgt ihnen nie und zählt sie nicht als eingehende Verbindung.
- Aktuelle Werte: `wait` → `engine`; `copy_file`, `move_file`, `rename_file` → `worker`; `watchfolder`, `priolist` → `none` *(in Teil 3 wechselt `watchfolder` auf `worker`)*. Prioliste-Ausgang `list` hat `"data": True`.
- `wait`: Wartezeit `settings["wait_s"]` (Standard 60).
- `copy_file` und `move_file`: Einstellung `{"key": "parallel", "label": "Parallele Verarbeitung", "type": "number", "default": 1, "min": 1, "max": 16, "help": "So viele Assets bearbeitet ein Job gleichzeitig, jedes in einem eigenen Strom"}`; `validate_settings`: ganze Zahl (kein bool) 1–16, sonst „Ganze Zahl von 1 bis 16“.

## 2.4 Zustände und Übergänge

### Asset

| `status` | `current_module_id` | `step_status` | Bedeutung |
|---|---|---|---|
| `pending` | Quellmodul oder NULL | NULL | wartet auf Eintritt in den Workflow |
| `in_progress` | Modul | `waiting` | steht an einem Modul, kein aktiver Job |
| `in_progress` | Modul | `running` | genau ein aktiver Job (Worker-Job oder Engine-Job `wait`) |
| `done` | letztes Modul | NULL | Erledigt |
| `failed` | Modul, an dem es endete | NULL | Fehlgeschlagen |
| `on_hold` | – | – | Engine fasst es nicht an |

Die Engine bewegt Assets nur in Workflows mit `active AND NOT pausing`. Ergebnisse laufender Jobs werden immer ausgewertet.

### Job

| Von | Ereignis | Nach | Asset |
|---|---|---|---|
| – | Zuteilung | `assigned` (Worker, `pickup_deadline`) | `running` |
| `assigned` | Worker meldet Start | `running` (`started_at`) | – |
| `assigned` | Abhol-Frist abgelaufen, Worker offline oder neu angemeldet | `cancelled`, Fehler „Nicht abgeholt“ | `waiting` am selben Modul, Versuche unverändert |
| `assigned` | Pausieren / Modul entfernt / Worker gestoppt | `cancelled` | zurück (`return_asset`) |
| `running` | Ergebnis | `succeeded` (`output_id`) | über den gemeldeten Ausgang weiter |
| `running` | Fehler im Modul | `failed` (`error`) | über Ausgang `error`, ohne diesen Ausgang Fehlgeschlagen |
| `running` | Pausieren / Modul entfernt / Worker gestoppt | `cancelling` | bleibt `running` |
| `running`, `cancelling` | Worker antwortet nicht, neu angemeldet oder meldet ungefragt Abbruch | `interrupted` | Unterbrechungsregel |
| `cancelling` | Ergebnis oder Fehler | `succeeded` / `failed` | wie bei `running` (fertiges Ergebnis wird übernommen) |
| `cancelling` | Abbruch bestätigt | `cancelled` | zurück (`return_asset`) |
| Endzustand | jede Meldung | unverändert | – (Log „Spätes Ergebnis verworfen“) |

**Unterbrechungsregel:** `attempts + 1`; Historie (error) „Versuch {n} an „{modul}“ unterbrochen: {grund}“. Ist `attempts >= max_attempts`: Fehlgeschlagen mit „Nach {n} unterbrochenen Versuchen fehlgeschlagen“, sonst `return_asset`.

### Worker (Stand Protokoll 2; Erweiterung um `draining` und Verfügbarkeit in Teil 3)

`status`: `ready` („bereit“), `stopping` („Wird gestoppt“), `stopped` („gestoppt“, rot). Davon getrennt `online` (`bool`, Anzeige „online“ / „offline“).

| Ereignis | Wirkung |
|---|---|
| erste Anmeldung | `status 'stopped'` (Worker-ID `server-worker`: `'ready'`), `skills` = gemeldete `capabilities` in gemeldeter Reihenfolge, `online true` |
| erneute Anmeldung | `capabilities`, `client_version`, `ip_address`, `last_seen`, `online true`; `status`, `name`, `skills` bleiben; aktive Jobs: `assigned` → `drop_unstarted_job`, sonst `interrupt_job("Worker neu gestartet")` |
| Anfrage (Long-Poll) | `last_seen`, `online true` |
| Engine: `COALESCE(last_seen, created_at) < now - worker_timeout_s` | aktive Jobs wie bei Ausfall (`assigned` → `drop_unstarted_job`, sonst `interrupt_job("Worker antwortet nicht")`); `online false`; `status` bleibt |
| `POST /workers/{id}/start` | `stopped` → `ready`; `ready` bleibt; `stopping` → 409 „Worker wird gerade gestoppt“ |
| `POST /workers/{id}/stop` | `ready` → `stopping`; jeder aktive Job → `cancel_job(reason="Worker gestoppt")`; kein aktiver Job → sofort `stopped`; `stopped`/`stopping` bleiben |
| Engine-Takt | `stopping` ohne aktiven Job → `stopped` |

Stoppen zählt nicht als Versuch: bestätigter Abbruch → `return_asset`. Ein fertiges Ergebnis während `cancelling` wird übernommen; unfertige Kopien entfernen die Module selbst.

### Workflow

| Zustand | `active` | `pausing` |
|---|---|---|
| Läuft | true | false |
| Wird pausiert | false | true |
| Pausiert | false | false |

Start während *Wird pausiert* → 409 „Workflow wird gerade pausiert“. *Wird pausiert* endet, sobald der Workflow keine aktiven Jobs mehr hat.

## 2.5 Engine-Funktionen & Engine-Takt

Alle Funktionen laufen in der Transaktion des Aufrufers. Sperrreihenfolge: `workflows` → `jobs` → `assets` → `workers` (`SELECT … FOR UPDATE`).

### `marathon/server/engine/flow.py`

```python
@dataclass(frozen=True)
class GraphModule:
    id: str
    name: str
    type_id: str
    settings: dict[str, Any]
    execution: str              # worker | engine | none
    has_input: bool
    outputs: tuple[str, ...]    # Ausgangs-IDs ohne data-Ausgänge

@dataclass(frozen=True)
class Graph:
    workflow_id: str
    version: int
    modules: dict[str, GraphModule]
    routes: dict[tuple[str, str], str]   # (source_module_id, output_id) -> target_module_id, ohne data-Ausgänge

def load_graph(connection, workflow_id: str) -> Graph | None
def asset_file_path(metadata: Mapping[str, Any]) -> str | None
def fail_asset(connection, asset_id: str, message: str) -> None
def route_asset(connection, asset_id: str, graph: Graph, from_module_id: str, output_id: str, keep_attempts: bool = False) -> None
def return_asset(connection, asset_id: str, graph: Graph) -> None
def enter_asset(connection, asset_id: str, graph: Graph) -> None
```

- `fail_asset`: `status='failed'`, `step_status=NULL`, `wait_until=NULL`; Historie (error) `message`; Log-Zeile (error, `job_id` NULL, mit `asset_id`) am `current_module_id`.
- `route_asset`: Fehlt `from_module_id` im Graphen → `fail_asset("Modul nicht mehr im Workflow")`. Gibt es ein Ziel: `current_module_id=Ziel`, `step_status='waiting'`, `status='in_progress'`, `from_module_id`, `from_output_id=output_id`, `wait_until=NULL`, `attempts=0` (außer `keep_attempts`). Kein Ziel: `current_module_id=from_module_id`, `step_status=NULL`, `wait_until=NULL`; bei `output_id == "error"` Fehlgeschlagen mit Historie (error) „Fehlgeschlagen an „{modulname}““, sonst `done` mit Historie (success) „Workflow abgeschlossen“.
- `return_asset`: Ohne `from_module_id`: steht das Asset an einem Modul des Graphen → `waiting` dort (`wait_until=NULL`, Versuche bleiben); sonst `fail_asset("Modul nicht mehr im Workflow")`. Mit `from_module_id`: `route_asset(from_module_id, from_output_id, keep_attempts=(Ziel == current_module_id))`.
- `enter_asset` (nur `pending`): `status='in_progress'`, dann
  1. `current_module_id` ist ein Modul ohne Eingang im Graphen → `route_asset(current_module_id, "success")`;
  2. `current_module_id` gesetzt, aber nicht im Graphen → `fail_asset("Modul nicht mehr im Workflow")`;
  3. `current_module_id` ist ein Modul mit Eingang → `waiting` dort;
  4. NULL: Quellmodule = Module ohne Eingang mit Ausgang `success`. Genau eins → `route_asset(quelle, "success")`. Keins: Module mit Eingang ohne eingehende Route; genau eins → `waiting` dort (`from_module_id` NULL). Sonst `fail_asset("Startpunkt nicht eindeutig")`.

### `marathon/server/engine/jobs.py` (Jobs mit einem oder mehreren Assets & Warten als Engine-Job)

```python
active_job_statuses = ("assigned", "running", "cancelling")

class JobNotFound(LookupError): ...
class JobWorkerMismatch(Exception): ...

def create_batch_job(connection, asset_ids: Sequence[str], graph: Graph, worker_id: str, now: datetime, pickup_timeout_s: float) -> str
def create_job(connection, asset_id: str, graph: Graph, worker_id: str, now: datetime, pickup_timeout_s: float) -> str  # = create_batch_job([asset_id], ...)
def create_engine_job(connection, asset_id: str, graph: Graph, now: datetime) -> str
def apply_asset_result(connection, job_id: str, asset_id: str, worker_id: str | None, result: Mapping[str, Any], now: datetime, max_attempts: int) -> bool
def apply_job_result(connection, job_id: str, worker_id: str | None, result: Mapping[str, Any], now: datetime, max_attempts: int) -> bool
def start_job(connection, job_id: str, worker_id: str, now: datetime) -> bool
def interrupt_job(connection, job_id: str, reason: str, now: datetime, max_attempts: int) -> None
def cancel_job(connection, job_id: str, reason: str, now: datetime) -> None
def drop_unstarted_job(connection, job_id: str, now: datetime) -> None
def request_pause(connection, workflow_id: str, now: datetime) -> bool
def remove_missing_modules(connection, workflow_id: str, now: datetime) -> None
def graph_impact(connection, workflow_id: str, module_ids: Iterable[str]) -> dict[str, Any]
```

- `create_batch_job`: alle Assets `in_progress`/`waiting` am selben Modul des Graphen, keines mit aktivem Job, mindestens eins (sonst `ValueError`). Job `job-<12 hex>`, `status='assigned'`, `pickup_deadline = now + pickup_timeout_s`, `type_id`, `version=graph.version`, `settings`, `attempt` = größtes `attempts` der Assets + 1, `created_at = now`; je Asset eine Zeile in `job_assets`, Asset `step_status='running'`, Log (info, mit `asset_id`) „Zugeteilt an {workername}“.
- `start_job`: `assigned` und passender Worker → `running`, `started_at=now`, `True`; sonst `False`. Unbekannt → `JobNotFound`.
- `apply_asset_result`: Schlüssel von `result`: `outcome` (`result` | `error` | `cancelled`), `output` (`str | None`), `log` (`list[str]`), `asset_path` (`str | None`), `spawned` (`list[{path, output, log}]`), `error` (`str | None`).
  - Job unbekannt oder Asset nicht im Job → `JobNotFound`; `worker_id` ≠ Worker des Jobs → `JobWorkerMismatch`.
  - Job im Endzustand oder `job_assets.outcome` dieses Assets schon gesetzt → Log (warn, `asset_id`) „Spätes Ergebnis verworfen“, `False`. `assigned` zählt wie `running`.
  - Asset steht nicht `running` am Modul des Jobs → nur `job_assets` abschließen, Log (warn) „Asset passt nicht zum Job“.
  - `cancelled`: bei Job `cancelling` → `outcome 'cancelled'`, `return_asset`; sonst Unterbrechungsregel für dieses Asset mit Grund „Worker beendet“, `outcome 'interrupted'`.
  - `error`: `outcome 'error'`, `job_assets.error`; Historie und Log (error) mit Fehlertext; hat das Modul den Ausgang `error` → `route_asset(..., "error")`, sonst `fail_asset(fehlertext)`.
  - `result`: ungültiger Ausgang → wie `error` mit „Ungültiger Ausgang: {output}“. Sonst `outcome 'result'`, `job_assets.output_id`. Jede Log-Zeile → `log_lines` (info; error bei Ausgang `error`, mit `asset_id`) und Historie. `asset_path` → `metadata["path"]`. Jedes `spawned`: neues Asset (`as-<12 hex>`, Name = Dateiname, `metadata={"path": path}`, `status='in_progress'`, `current_module_id` = Modul des Jobs, `list_position` am Ende), Historie (info) aus `spawned.log`, dann `route_asset(modul, spawned.output)`. Original: `output` None → `done` mit Historie (success) „Erledigt an „{modulname}““, sonst `route_asset(modul, output)`.
  - Immer `job_assets.finished_at = now`, danach Log (info bzw. error, `asset_id`) „Ergebnis: {label}“ (`label` = Beschriftung des Ausgangs aus `module_types.outputs`, „Erledigt“ bei `output` None, „Abgebrochen“ bei `cancelled`, „Fehler“ bei `error`). Rückgabe `True`.
  - Job-Abschluss: Hat jedes Asset ein `outcome`, endet der Job: `cancelled` (wenn `cancelling` und mind. ein Asset `cancelled`), sonst `interrupted` (wenn mind. ein Asset `interrupted`), sonst `failed` (`error` = erster Fehlertext, wenn mind. ein Asset `error`), sonst `succeeded`. `output_id` = gemeinsamer Ausgang aller Assets, sonst NULL; `progress=100`; `finished_at=now`. Solange Assets offen sind: `progress` = gerundeter Anteil abgeschlossener Assets in %.
- `apply_job_result`: wendet dasselbe Ergebnis in `asset_id`-Reihenfolge auf jedes offene Asset des Jobs an; Endzustand → Log (warn) „Spätes Ergebnis verworfen“, `False`.
- `interrupt_job`: alle offenen Assets → `outcome 'interrupted'` + Unterbrechungsregel + Log (warn).
- `drop_unstarted_job`: nur `assigned` → `cancelled`, `error="Nicht abgeholt"`, `finished_at`, alle Assets `outcome 'cancelled'` und `waiting` am selben Modul.
- `cancel_job`: `assigned` → alle `cancelled` + `return_asset`; `running` → `cancelling`. Engine-Job (`worker_id` NULL): sofort `cancelled`, alle offenen Assets `outcome 'cancelled'`, `return_asset` (setzt `wait_until` NULL).
- `request_pause`: Workflow fehlt → `False`. `active=false`, `scheduled_active=false`, `pausing=true`; jeder aktive Job → `cancel_job(reason="Workflow pausiert")`; Assets mit `wait_until` → `return_asset`; kein aktiver Job übrig → `pausing=false`. `True`.
- `remove_missing_modules` (nach jedem Speichern): `in_progress`-Assets, deren `current_module_id` im neuen Graphen fehlt: mit aktivem Job → `cancel_job(reason="Modul aus dem Workflow entfernt")`, ohne → `return_asset`.
- `graph_impact`: `{"removed_modules": [{"id", "name", "assets", "jobs"}], "assets": n, "jobs": n}` – nur entfernte Module mit `in_progress`-Assets.
- **Warten als Engine-Job (`create_engine_job`):** Asset `waiting` an Modul `wait` → Job `running`, `worker_id` NULL, `started_at=now`, `attempt = attempts + 1`, `type_id='wait'`, `version`, `settings`; Zeile in `job_assets`; Asset `step_status='running'`, `wait_until = now + wait_s` (Standard 60); Log (info, `asset_id`) „Wartezeit gestartet: {wait_s:g} s“. Bei `wait_until <= now`: `apply_asset_result(..., worker_id=None, result={"outcome": "result", "output": "success", "log": ["Wartezeit abgelaufen"]})`.

### Engine-Takt `marathon/server/engine/tick.py`

```python
def run_engine_tick(engine: Engine, now: datetime, config: EngineConfig) -> dict[str, int]
class EngineRunner:  # start(), stop(timeout_s=5.0) -> bool, Thread "marathon-engine"
    def __init__(self, engine_provider: Callable[[], Engine], config: EngineConfig, clock: Callable[[], datetime] = _utc_now) -> None
```

Jeder Schritt in eigener Transaktion mit `lock_timeout 5s`, `statement_timeout 10s` und `pg_try_advisory_xact_lock(hashtext('marathon.engine'))` (nicht erhalten → Schritt überspringen). Ausnahme in einem Schritt: Warnung im Logger `marathon.engine`, nächster Schritt läuft. Reihenfolge:

1. **Ausfälle:** aktive Jobs, deren Worker `COALESCE(last_seen, created_at) < now - worker_timeout_s`: `assigned` → `drop_unstarted_job`, sonst `interrupt_job(reason="Worker antwortet nicht")`; solche Worker → `online false` (`status` bleibt).
2. **Abhol-Frist:** `assigned` mit `pickup_deadline < now` → `drop_unstarted_job`.
3. **Pausieren abschließen:** `pausing=false` für Workflows ohne aktive Jobs.
4. **Worker-Stopp abschließen:** `stopping` ohne aktiven Job → `stopped` *(in Teil 3 analog für `draining` → `stopped`)*.
5. **Assets bewegen** (nur `active AND NOT pausing`, je Workflow max. 500 Assets je Art, nach `list_position, id`): `pending` → `enter_asset`; `waiting` an `wait` → `create_engine_job`; `waiting` an anderem Modul mit `execution != 'worker'` → `fail_asset("Modul kann nicht ausgeführt werden: {type_id}")`; Modul fehlt → `fail_asset("Modul nicht mehr im Workflow")`; `running` mit `wait_until <= now` → Engine-Job abschließen.
6. **Zuteilen:**
   - Ein Worker hat höchstens **einen** aktiven Job. Kandidaten: `status = 'ready' AND online` und kein aktiver Job *(in Teil 3 zusätzlich `approved AND client_available` sowie Sticky-Locality-Filter)*.
   - Angebot = `skills`, gefiltert auf `capabilities`, in Reihenfolge von `skills`. Rang für Modultyp T = Position im Angebot (0 = oben); nicht enthalten = kein Kandidat.
   - Fairness: Durchgänge über laufende Workflows nach `last_assigned_at NULLS FIRST, id`, je Durchgang höchstens ein neuer Job je Workflow. Im Workflow das erste `waiting`-Asset (nach `list_position, id`, max. 200 geprüft) an einem Worker-Modul mit passendem Kandidaten. Bester Kandidat = kleinster `(Rang, Name, ID)`.
   - Losgröße = Moduleinstellung `parallel` (1–16), sonst 1; bündelt weitere `waiting`-Assets desselben Moduls in Listenreihenfolge. Assets ohne Dateipfad → `fail_asset("Asset hat keine Datei")`.
   - Danach `last_assigned_at = now + k µs` (k zählt je Zuteilung im Takt hoch). Ende, wenn ein Durchgang nichts zuteilt.

## 2.6 Worker-Schnittstelle (Protokoll 2), Worker-Laufzeit & Server-Worker-Aufsicht

### Worker-Schnittstelle (`/api/v1/worker/…`, Protokoll 2; Erweiterung auf Protokoll 3 in Teil 3)

- Auth: `Authorization: Bearer <token>`, sonst 401 „Worker-Token ungültig“. Token in `.data/worker.token` (`marathon/server/worker_auth.py`: `load_or_create_token`, Vergleich mit `secrets.compare_digest`; Server-Worker erhält ihn über `MARATHON_WORKER_TOKEN`). *Ab Teil 3: individuelle Worker-Tokens je Rechner.*
- `create_app(..., engine_config: EngineConfig | None = None, worker_token: str | None = None)`.

| Endpunkt | Eingabe | Antwort |
|---|---|---|
| `POST /worker/register` | `worker_id` (`^[A-Za-z0-9_-]{1,64}$`), `name`, `client_version`, `capabilities: list[str]`, `protocol: 2` (unbekannte Felder wie `max_parallel` ignoriert) | `{"worker_id", "status", "protocol": 2, "poll_timeout_s"}`; `protocol != 2` → 409 „Protokollversion nicht unterstützt“ |
| `POST /worker/poll` | `worker_id`, `running: list[str]` | `{"jobs": [{"job_id", "type_id", "settings", "assets": [{"id", "name", "path"}, …]}], "cancel": [...]}` (Assets nach `id`) |
| `POST /worker/jobs/{job_id}/start` | `worker_id` | 200 `{"ok": true}`; 409 „Job nicht mehr gültig“; 404 |
| `POST /worker/jobs/{job_id}/progress` | `worker_id`, `progress: 0–100`, `log: list[str] = []` | `{"cancel": bool}` (`true` bei `cancelling` oder Endzustand) |
| `POST /worker/jobs/{job_id}/assets/{asset_id}/result` | `worker_id`, Ergebnis wie `apply_asset_result` | `{"accepted": bool}`; 404 „Job nicht gefunden“ (auch Asset nicht im Job); 403 „Job gehört einem anderen Worker“ |
| `POST /worker/jobs/{job_id}/result` | `worker_id`, Ergebnis wie `apply_job_result` | `{"accepted": bool}`; 404; 403 |

- **Long-Poll:** Unbekannter Worker → 404 „Worker unbekannt“. `last_seen` sofort und danach höchstens alle 5 s; `online true`. Sofortige Antwort bei nicht leerem `jobs`/`cancel`, sonst Prüfung alle 0,5 s bis `poll_timeout_s` oder Verbindungsende (`async`, DB via `run_in_threadpool`).
- **Server-Stopp:** `app.state.shutdown_event` (`threading.Event`) wird bei Uvicorn-Shutdown gesetzt; offene Long-Polls antworten innerhalb von 0,5 s mit `{"jobs": [], "cancel": []}` ohne Ausnahme/Traceback.

### Worker-Laufzeit (`marathon/worker/`)

```bash
python -m marathon.worker --server URL --worker-id ID --name NAME [--exit-on-stdin-eof]
```

- `--server`: Basis-URL (Laufzeit hängt `/api/v1` an). `MARATHON_WORKER_TOKEN` fehlt → stderr „MARATHON_WORKER_TOKEN fehlt“, Exit 2.
- `capabilities` = IDs aller Katalogeinträge mit `execution == "worker"`; `client_version` = `app_version`; `protocol` = 2.
- Nur Standardbibliothek (`urllib.request`, `json`, `threading`). Timeouts: 10 s je Anfrage, Long-Poll `poll_timeout_s + 10` s.
- Ablauf: Anmelden (Backoff 1, 2, 5, 10, 10 … s) → Poll-Schleife. Netzfehler/5xx: Backoff ohne neue Anmeldung. 404 „Worker unbekannt“ → neu anmelden. 401 → „Worker-Token ungültig“, Exit 3.
- Höchstens ein Job gleichzeitig. Nach `start` (200) läuft je Asset ein eigener Thread mit `catalog_module(type_id).run(ModuleJob(asset_path, settings, stop))` und gemeinsamem `threading.Event`. Ergebnis je Asset an `/worker/jobs/{job_id}/assets/{asset_id}/result` (Retry alle 2 s bis Erfolg, 403/404 oder 120 s; beim Beenden max. 1 Versuch). `ModuleResult` → `result`, `JobStopped` → `cancelled`, andere Ausnahme → `error`, unbekannter Modultyp → „Modultyp unbekannt: {type_id}“.
- Beenden (SIGINT, SIGTERM, stdin-EOF bei `--exit-on-stdin-eof`): Event setzen, max. 10 s auf alle Asset-Threads warten, Exit 0.

### Server-Worker-Aufsicht (`marathon/server/worker_supervisor.py`)

```python
def server_url(host: str, port: int) -> str          # 0.0.0.0, ::, "" -> 127.0.0.1
def server_worker_command(url: str, config: ServerWorkerConfig) -> list[str]
class WorkerSupervisor:
    def __init__(self, command: list[str], env: Mapping[str, str], cwd: Path, log_file: Path,
                 backoff_s: Sequence[float] = (1, 2, 5, 10, 30), stable_s: float = 60.0,
                 graceful_timeout_s: float = 10.0, kill_timeout_s: float = 5.0) -> None
    def start(self) -> None
    def stop(self) -> bool
```

- Kommando: `[sys.executable, "-m", "marathon.worker", "--server", url, "--worker-id", "server-worker", "--name", "Server-Worker", "--exit-on-stdin-eof"]`.
- Kindprozess mit `stdin=PIPE`, Ausgabe angehängt an `.data/server-worker.log`; POSIX `start_new_session=True`, Windows `CREATE_NEW_PROCESS_GROUP`.
- Ungeplantes Ende: Warnung im Logger `marathon.supervisor`, Neustart nach Backoff; nach `stable_s` stabiler Laufzeit Neustart der Folge. `stop()`: stdin schließen → `graceful_timeout_s` warten → `terminate` → `kill_timeout_s` → `kill`.

## 2.7 Verwaltung, Einstellungen & Oberfläche (aktueller Stand)

- **Workflows:**
  - `PUT /workflows/{id}/active` mit `active=false` → `request_pause`; Antwort enthält `pausing`. `active=true` während `pausing` → 409 „Workflow wird gerade pausiert“.
  - `save_graph`: nach Speichern `remove_missing_modules`; Pausieren wegen fehlerhafter Einstellungen über `request_pause`.
  - `POST /workflows/{id}/graph/impact` → `graph_impact` für die Modul-IDs der Eingabe (404 bei unbekanntem Workflow). Bei `assets > 0` Bestätigung im Seitenpanel „Änderung betrifft laufende Assets“ mit je Modul „{Name}: {n} Assets, {m} laufende Jobs werden abgebrochen“, Schaltflächen „Abbrechen“ und „Speichern“.
  - `reprocess_assets`: setzt `from_module_id`, `from_output_id`, `wait_until` auf NULL, `attempts` auf 0; keine Obergrenze für die Anzahl der Assets.
- **Worker-Verwaltung:**
  - `PUT /workers/{id}` mit `{"name": str, "skills": list[str]}`: `name` 1–100 Zeichen nach `strip()` („Name fehlt“, „Name ist zu lang (max. 100 Zeichen)“); jede Fähigkeit `^[a-z0-9_]{1,64}$` („Ungültiger Modultyp: {id}“), ohne Doppelte („Fähigkeit doppelt: {id}“), in `capabilities` des Workers („Fähigkeit wird vom Rechner nicht gemeldet: {id}“) → sonst 422; 404 „Worker nicht gefunden“.
  - `POST /workers/{id}/start`, `POST /workers/{id}/stop` *(in Teil 3 zusätzlich `/stop-now` und Trennung Drain vs. Sofort-Stopp)*.
  - Worker-Datensatz: `id`, `name`, `status`, `online`, `capabilities`, `skills`, `running_jobs`, `client_version`, `last_seen` (`COALESCE(last_seen, created_at)`), `ip_address`.
- **Einstellungen (`GET/PUT /api/v1/settings`):**
  - Form: `{"folder_dialog": {"server_address": str}}` (fehlt der Datensatz: `""`). Validierung: leer oder `^[A-Za-z0-9._-]{1,253}$`, sonst 422 „Server-Adresse: nur Rechnername oder IP-Adresse, z. B. 10.0.77.11“. Upsert mit `updated_at`.
  - Einstellungsseite zeigt nur echte Einstellungen (Abschnitt „Ordner-Dialog“, Feld „Server-Adresse“, Meldung „Gespeichert“). *(Erweiterung um `auth.allowed_domains` in Teil 3, §3.3.)*
  - Ordner-Dialog: Umschalter „Laufwerke“ | „Server“ (`\\<Server-Adresse>`, aktiv solange Pfad mit `\\` beginnt; ohne Adresse: „Keine Server-Adresse eingestellt (Einstellungen)“). *(Ausbau zum `FileBrowserDialog` in Teil 3.)*
- **Oberfläche & Überwachen:**
  - Job-Status: `assigned` „zugeteilt“, `running` „läuft“, `cancelling` „wird abgebrochen“, `interrupted` „unterbrochen“.
  - *Wird pausiert*: Status-Badge „Wird pausiert“, Play/Pause-Buttons gesperrt; bei Dauer > 1 s Hinweis „Workflow wird gerade pausiert“.
  - Zähler „erledigt“ je Modul = Anzahl `job_assets` von Jobs dieses Moduls mit `outcome 'result'` und `output_id IS DISTINCT FROM 'error'`. Warten-Modul zeigt aktuell „läuft“, „erledigt“, „Fehler“ *(Spalte „wartet“ kommt in Teil 3 zurück)*.
  - Modul-Log (Reiter „Logs“): neueste 500 Einträge des Moduls (inkl. Jobs) außer Stufe Info, also nur Warnungen und Fehler, aufsteigend nach Zeit: Zeit, Stufe, Asset (Name oder –), Worker (Name oder –), Text. Ohne solche Einträge: „Keine Vorkommnisse“. Die Liste ist so hoch wie das Seitenpanel. *(Release Zugang & Nutzer)*
  - Asset-Zeitleiste: Ausgang je Asset aus `job_assets.output_id`.
  - Prioliste: Menüpunkt „Bearbeiten“. Überwachen → Einstellungen: Werte ausgegraut (nur lesen). Verbindungslinien beginnen/enden am äußeren Rand der Kreise, auch beim Ziehen.
  - Worker-Seite: Starten/Stoppen in Liste und Kopfleiste, Status/Verbindung/Fähigkeiten/Jobs/Client-Version/Zuletzt gesehen, Kacheln (bereit, Wird gestoppt, gestoppt, offline), Bearbeiten (Name + sortierbare Fähigkeiten-Liste mit Hilfetext „Weiter oben = höhere Priorität. Nicht in der Liste = übernimmt diesen Modultyp nicht.“), „Version ausrollen“ weiterhin „Noch nicht verfügbar“.

---

# Teil 2a: Release HTTPS (keine Migration, Protokoll unverändert)

Marathon ist nur über `https://` erreichbar. Marathon selbst spricht nur HTTP und liegt immer hinter einem Proxy: ab Werk der mitgelieferte Caddy, wahlweise ein externer Reverse-Proxy. Marathon enthält keinen eigenen TLS-Code.

## 2a.1 Aufbau

- **Marathon** lauscht auf `host`/`port` aus `config/marathon.toml` (ab Werk `127.0.0.1:8080`), nur HTTP. Für einen externen Proxy auf einem anderen Rechner wird `host` auf eine Netzwerkadresse gesetzt.
- **Mitgelieferter Proxy:** Caddy `2.11.9` in `.tools/caddy` (`caddy.exe` unter Windows, sonst `caddy`), eingerichtet von `build.py` mit fester Prüfsumme. Der Server startet ihn beim Start als Kindprozess und überwacht ihn wie den Server-Worker (Neustart mit Wartezeit 1, 2, 5, 10, 30 s; Ausgaben `.data/caddy.log`); beim Beenden des Servers wird er beendet.
  - Konfiguration `.cert/Caddyfile`, bei jedem Serverstart aus den Einstellungen neu geschrieben; Daten (CA, Zertifikate) in `.cert/caddy`.
  - Lauscht nur auf dem TCP-Port aus `public_url` (ab Werk 443) mit HTTP/1.1 und HTTP/2; kein Port 80, kein HTTP/3, keine Admin-Schnittstelle, keine automatische Installation des Stammzertifikats.
  - Zertifikat für den Rechnernamen aus `public_url` aus Caddys interner CA (`tls internal`); Caddy erneuert es selbstständig. Andere Rechnernamen erhalten kein Zertifikat (Verbindungsfehler statt Umleitung).
  - Leitet an `127.0.0.1:<port>` weiter (bei `host` `0.0.0.0`/`::`/leer) bzw. an `host:port`, ohne Pufferung (Live-Kanal, Long-Poll).
- **Externer Reverse-Proxy:** mitgelieferter Proxy aus; der externe Proxy terminiert TLS, setzt `X-Forwarded-Proto` (und optional `X-Forwarded-Host`, `X-Forwarded-For`) und leitet an Marathon weiter. Er muss Anfragen länger als `poll_timeout_s` offen halten und den Live-Kanal ungepuffert durchreichen.

Caddyfile (Werte in spitzen Klammern; Port-Zeile mit dem Port aus `public_url`):

```text
{
	admin off
	skip_install_trust
	auto_https disable_redirects
	storage file_system {
		root "<.cert/caddy als absoluter Pfad mit />"
	}
	https_port <port>
	servers {
		protocols h1 h2
	}
}

<public_url> {
	tls internal
	reverse_proxy <upstream> {
		flush_interval -1
	}
}
```

## 2a.2 Konfiguration und Einstellungen

```toml
[proxy]
public_url = "https://laptop-martin-r"  # Adresse, unter der Marathon erreichbar ist (nur https://, ohne Pfad)
builtin = true                          # Mitgelieferten Proxy (Caddy) starten; false = externer Reverse-Proxy
trusted_proxies = []                    # IP-Adressen externer Reverse-Proxys; bei builtin = true gilt 127.0.0.1 automatisch
```

- Standardwerte ohne Abschnitt: `public_url = "https://localhost"`, `builtin = true`, `trusted_proxies = []`.
- **Startwerte:** Beim Start (`python -m marathon.server.db upgrade`) werden die Schlüssel `proxy.public_url`, `proxy.builtin` und `proxy.trusted_proxies` in `settings` angelegt, sofern noch kein Eintrag existiert; danach gilt die Datenbank.
- **Wirksamkeit:** Der Server liest die drei Werte beim Start; Änderungen gelten nach einem Neustart des Servers.
- **Prüfregeln** (gleich für toml und Einstellungen):
  - `public_url`: Schema `https`, Rechnername aus `A–Z a–z 0–9 . -` (1–253 Zeichen), optional Port 1–65535, ohne Benutzer, Pfad (außer einem abschließenden `/`), Query oder Fragment. Gespeichert wird `https://<rechnername in Kleinbuchstaben>[:<port>]`, Port 443 entfällt. Fehler: „Öffentliche Adresse: nur https://-Adresse ohne Pfad, z. B. https://laptop-martin-r“
  - `trusted_proxies`: Liste von IPv4-/IPv6-Adressen (ohne Netzmasken), Leerraum entfernt, Duplikate entfernt (Reihenfolge bleibt). Fehler: „Proxy-Adressen: nur IP-Adressen, z. B. 10.0.77.20“
  - `builtin = false` mit leerer `trusted_proxies`: „Proxy-Adressen: mindestens eine Adresse eintragen, wenn der mitgelieferte Proxy aus ist“
  - toml-Fehler als `ConfigError` mit Präfix `[proxy] <schlüssel> in <datei>: `; `builtin` kein Wahrheitswert: „[proxy] builtin in <datei> muss true oder false sein“; Abschnitt keine Tabelle: „[proxy] in <datei> muss eine Tabelle sein“.
- **API** `GET/PUT /api/v1/settings`: `{ "folder_dialog": { "server_address": "" }, "proxy": { "public_url": "https://laptop-martin-r", "builtin": true, "trusted_proxies": [] } }`. `PUT` verlangt beide Abschnitte, prüft alle Werte vor dem Speichern und antwortet mit den gespeicherten (normalisierten) Werten; Prüffehler `422` mit `detail` = Fehlertext, nichts wird gespeichert. Ohne Eintrag liefert `GET` die Standardwerte.
- **Oberfläche** (Einstellungen, Abschnitt „Proxy & HTTPS“ nach „Ordner-Dialog“):
  - „Öffentliche Adresse“ (Platzhalter `https://laptop-martin-r`; Hilfe „Adresse, unter der Marathon erreichbar ist (nur https://, ohne Pfad)“)
  - Schalter „Proxy verwenden“ ohne Hilfetext: aus = mitgelieferter Proxy (Caddy), an = externer Reverse-Proxy; zeigt den umgekehrten Wert von `builtin`
  - „Proxy“ ohne Hilfetext: IP-Adressen externer Proxys, durch Komma getrennt (Platzhalter `0.0.0.0`); nur bei eingeschaltetem Schalter bearbeitbar
  - Hinweis „Änderungen in diesem Abschnitt gelten nach einem Neustart des Servers.“

## 2a.3 Weiterleitungsangaben und Umleitung

Gilt für jede HTTP-Anfrage an Marathon, sobald der Server seine Proxy-Einstellungen geladen hat:

1. **Vertrauenswürdige Absender:** `trusted_proxies`, bei `builtin = true` zusätzlich `127.0.0.1` und `::1`.
2. **Absender vertrauenswürdig und `X-Forwarded-Proto` vorhanden:** Schema = erster Wert von `X-Forwarded-Proto`; Rechnername = erster Wert von `X-Forwarded-Host`, sonst `Host`; Client-Adresse = erster gültiger Wert von `X-Forwarded-For`. Marathon übernimmt diese Werte für die Anfrage.
3. **Absender ist Loopback (`127.0.0.1`, `::1`) ohne `X-Forwarded-Proto`:** unverändert durchlassen (lokaler Direktzugriff auf dem Server-Rechner, z. B. Live-Vorschau und Rettungszugang `http://127.0.0.1:8080`).
4. **Sonst:** Schema und `Host` der Anfrage selbst; Weiterleitungsangaben werden ignoriert.
5. Weichen Schema oder Rechnername (Kleinbuchstaben, `:443` entfällt) von `public_url` ab: `308` mit `Location: <public_url><pfad>[?<query>]`.

## 2a.4 Worker

- `python -m marathon.worker --server <url>` akzeptiert nur `https://`-Adressen; sonst Exit-Code 2 mit „Server-Adresse muss mit https:// beginnen“.
- `--ca-file <pfad>` (optional): Das Server-Zertifikat wird ausschließlich gegen diese Datei geprüft. Ohne `--ca-file` gilt der Zertifikatsspeicher des Systems (Paket `truststore`). Fehlt oder ist die Datei ungültig: Exit-Code 2 mit „Ungültige Worker-Konfiguration: CA-Datei nicht lesbar: <pfad>“. Zertifikats- und Namensprüfung sind nie abschaltbar.
- **Server-Worker:** `--server <public_url>`, bei `builtin = true` zusätzlich `--ca-file .cert/caddy/pki/authorities/local/root.crt`. Bis Caddy das Stammzertifikat angelegt hat, endet der Server-Worker mit Exit-Code 2 und wird von der Aufsicht neu gestartet.

## 2a.5 Vertrauen und Einrichtung

- Stammzertifikat des mitgelieferten Proxys: `.cert/caddy/pki/authorities/local/root.crt` (entsteht beim ersten Start).
- `python run.py --trust` importiert es auf dem Server-Rechner: unter Windows mit `certutil -user -addstore Root <datei>` in den Zertifikatsspeicher des angemeldeten Benutzers (ohne Adminrechte, Windows fragt einmal nach); unter Linux nennt der Befehl Pfad und Vorgehen. Fehlt die Datei: „Stammzertifikat fehlt (<pfad>). Zuerst python run.py einmal starten.“
- Weitere Rechner (Browser und Worker) importieren die Datei einmal von Hand in „Vertrauenswürdige Stammzertifizierungsstellen“ des Benutzers. Ab Release *Worker-Client & Steuerung* übernimmt der Installer den Import.
- `build.py`, Schritt „Caddy 2.11.9 (.tools/caddy)“ nach PostgreSQL: `https://github.com/caddyserver/caddy/releases/download/v2.11.9/caddy_2.11.9_<paket>`; SHA-256 `windows_amd64.zip` = `ad93112d335ee687100c4c9f11bced16ca590377976b7fe7883882b9e797e472`, `linux_amd64.tar.gz` = `5b8cb7faf8726a2028ad96a66e54e6e81e8f361bc6175e5d22bbd997cc5177fb`.
- `.cert/` ist in `.gitignore`.

## 2a.6 Folgen für Teil 3

- `public_url` steht in `[proxy]`, nicht in den Anmeldeeinstellungen, und kommt aus den Einstellungen.
- Session-Cookies sind immer `Secure`; diese Einstellung ist fest.

---

# Teil 3: Geplante Releases – Infrastruktur (geplant)

Verbindlicher Architektur- und Umsetzungsvertrag (v2: User und Worker strikt getrennt) für die Releases *Zugang & Nutzer*, *Worker-Client & Steuerung*, *Datei- und Ordner-Dialog* und *Lokale Watchfolder & Rechnerwechsel*. Wo dieser Teil Regeln aus Teil 2 erweitert oder ersetzt, gilt mit Umsetzung des jeweiligen Releases Teil 3. Offene Punkte und Entscheidungen je Release stehen in `docs/mission_log.md` und gehen bis zur Klärung vor; nach der Klärung werden sie hier eingearbeitet. Der vorgelagerte Release *HTTPS* steht in Teil 2a. Migration und Protokollnummer je Release werden bei der Klärung festgelegt.

## 3.1 Konfiguration `config/marathon.toml` und Geheimnisse

```toml
[worker_client]
require_admin_approval = true          # true = neue Worker müssen vor dem ersten Job einmalig vom Admin zugelassen werden
control_session_hours = 12             # Gültigkeit der lokalen Worker-Steuerungs-Session im Browser (1–168)
# local_bridge_port = 47291            # erst Release Lokale Watchfolder & Rechnerwechsel: Loopback-Port (127.0.0.1) zur Rechner-Erkennung im Browser

[client_build]
sign_command = []                      # Signierbefehl für die Worker-Client-Exe als Argumentliste, {file} = Pfad der Exe; leer = unsigniert
```

`[worker_client]` und `[client_build]` gelten immer aus der Datei (keine Datenbankwerte).

`config/marathon.toml` enthält keine Abschnitte `[auth]` oder `[smtp]`; ältere Abschnitte werden ignoriert.

Regeln:
- **Keine Zugangsdaten in `marathon.toml` oder im Code:** Das SMTP-Passwort wird ausschließlich in `.data/smtp.pass` (Dateirechte `0600` unter Linux) gespeichert.
- **Validierung unter Einstellungen:**
  - `allowed_domains` werden getrimmt, mit `casefold()` normalisiert, auf gültige Syntax geprüft und ohne Doppelte übernommen (Reihenfolge bleibt); ungültige Einträge werden abgewiesen. Bei `allowed_domains` wird ein führendes `@` entfernt.
  - Sitzungsdauer und Code-Gültigkeit sind fest auf 180 Tage beziehungsweise 15 Minuten gesetzt. `smtp.port` muss zwischen 1 und 65535 liegen; `smtp.encryption` ist `none`, `starttls` oder `tls`; `smtp.from_address` ist leer oder eine gültige Adresse. Ist `host` gesetzt, muss auch `from_address` gesetzt sein. `[worker_client]`: `control_session_hours` (1–168); ab Release Lokale Watchfolder `local_bridge_port` (1024–65535). `[client_build] sign_command` ist eine Liste von Zeichenketten.
- **Mailversand eingerichtet** heißt: `smtp.host` und `smtp.from_address` sind gesetzt.
- **Datenbankwerte:**
  - `settings.auth.allowed_domains` startet leer und wird nur unter Einstellungen → Anmeldung geändert.
  - `settings.smtp` enthält die gespeicherten Mailversand-Einstellungen; solange kein Eintrag gespeichert ist, gelten die Standardwerte (leerer Host, Port 587, leerer Benutzername und Absender, STARTTLS, Absendername „Marathon“).

## 3.2 Datenbank

Ausschließlich ergänzende Migrationen mit vollständigem Downgrade.

### Migration `0010_users.py` (Release Zugang & Nutzer, auf Basis von `0009_worker_cleanup.py`)

| Tabelle | Spalten & Constraints |
|---|---|
| `users` | `id TEXT PRIMARY KEY`, `email TEXT NOT NULL UNIQUE`, `display_name TEXT NOT NULL DEFAULT ''`, `role TEXT NOT NULL CHECK (role IN ('user','admin'))`, `external_subject TEXT NULL UNIQUE`, `created_at TIMESTAMPTZ NOT NULL DEFAULT now()`, `last_login_at TIMESTAMPTZ NULL` |
| `auth_codes` | `id TEXT PRIMARY KEY`, `email TEXT NOT NULL`, `code_hash TEXT NOT NULL`, `expires_at TIMESTAMPTZ NOT NULL`, `consumed_at TIMESTAMPTZ NULL`, `created_at TIMESTAMPTZ NOT NULL DEFAULT now()` · Index `(email, created_at)` |
| `auth_failures` | `id BIGSERIAL PRIMARY KEY`, `email TEXT NOT NULL`, `failed_at TIMESTAMPTZ NOT NULL DEFAULT now()` · Index `(email, failed_at)` |
| `auth_locks` | `email TEXT PRIMARY KEY`, `locked_until TIMESTAMPTZ NOT NULL` |
| `sessions` | `id TEXT PRIMARY KEY`, `user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE`, `token_hash TEXT NOT NULL UNIQUE`, `expires_at TIMESTAMPTZ NOT NULL`, `last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now()`, `user_agent TEXT NOT NULL DEFAULT ''`, `created_at TIMESTAMPTZ NOT NULL DEFAULT now()` · Index `(user_id)` |
| `workflow_shares` | `workflow_id TEXT NOT NULL REFERENCES workflows(id) ON DELETE CASCADE`, `user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE`, `access TEXT NOT NULL CHECK (access IN ('view','run','edit'))`, `updated_at TIMESTAMPTZ NOT NULL DEFAULT now()`, `PRIMARY KEY (workflow_id, user_id)` |
| `workflows` (Erweiterung) | `owner_user_id TEXT NULL REFERENCES users(id) ON DELETE SET NULL` · Index `(owner_user_id)` |

Die neuen Tabellen erhalten dieselben Live-Kanal-Trigger wie die bestehenden Tabellen (Migration `0006`), außer `auth_codes`, `auth_failures` und `sessions`.

### Migration `0011_worker_client.py` (Release Worker-Client & Steuerung, umgesetzt; auf Basis von `0010_users.py`)

| Tabelle | Spalten & Constraints |
|---|---|
| `worker_ephemeral_tokens` | `token_hash TEXT PRIMARY KEY`, `worker_id TEXT NOT NULL REFERENCES workers(id) ON DELETE CASCADE`, `purpose TEXT NOT NULL CHECK (purpose IN ('control_link','presence'))`, `expires_at TIMESTAMPTZ NOT NULL`, `consumed_at TIMESTAMPTZ NULL`, `created_at TIMESTAMPTZ NOT NULL DEFAULT now()` · Index `(worker_id, expires_at)` |
| `worker_control_sessions` | `id TEXT PRIMARY KEY`, `worker_id TEXT NOT NULL REFERENCES workers(id) ON DELETE CASCADE`, `token_hash TEXT NOT NULL UNIQUE`, `expires_at TIMESTAMPTZ NOT NULL`, `created_at TIMESTAMPTZ NOT NULL DEFAULT now()` · Index `(worker_id)` |
| `workers` (Erweiterung) | `token_hash TEXT NULL UNIQUE`; `approved BOOLEAN NOT NULL DEFAULT true` (bestehende Worker bleiben zugelassen; `enroll` setzt den Wert nach `require_admin_approval`); `availability_config JSONB NOT NULL DEFAULT '{}'`; `availability_revision INTEGER NOT NULL DEFAULT 0` (+1 je Regeländerung); `client_available BOOLEAN NOT NULL DEFAULT true`; `availability_reason TEXT NOT NULL DEFAULT ''`; `ck_workers_status` erweitert auf `('ready','draining','stopping','stopped')` |

Downgrade entfernt Tabellen und Spalten wieder; `draining` wird dabei zu `stopping`.

*(Bewusst **kein** `owner_user_id` auf `workers` – Worker gehören Rechnern, nicht Nutzerkonten.)*

### Migration des Releases Lokale Watchfolder & Rechnerwechsel (Nummer bei Klärung)

| Tabelle | Spalten & Constraints |
|---|---|
| `assets` (Erweiterung) | `locality_worker_id TEXT NULL REFERENCES workers(id) ON DELETE SET NULL` · Index `(locality_worker_id)` |

## 3.3 Zugang, Authentifizierung & Berechtigungen

### Auth-Schnittstelle (Andockstelle fürs spätere Ökosystem)

- `marathon/server/auth/provider.py` definiert die Schnittstelle `AuthProvider` (`resolve_session`, `start_login`, `complete_login`).
- Standard-Implementierung: `EmailCodeProvider` (Anmeldung per Einmalcode, ohne Link).
- Durch `users.external_subject` und normalisierte `users.email` kann später ein OIDC- oder Reverse-Proxy-Header-Provider eingehängt werden, ohne `users` oder `workflow_shares` umzubauen.

### Mailversand (`marathon/server/mail.py`)

- SMTP über die Python-Standardbibliothek (`smtplib`, `email.message`), keine neue Abhängigkeit; Zeitlimit 10 s für den gesamten Versand (Verbindung, Verschlüsselung, Anmeldung, Senden); bei Überschreitung „Zeitlimit von 10 s überschritten“.
- SMTP-Einstellungen werden in `settings` unter dem Schlüssel `smtp` gespeichert; danach gelten die Datenbankwerte. Ein leerer `host` bedeutet, dass der Mailversand nicht eingerichtet ist. Einstellungsänderungen gelten ohne Neustart.
- Nur Admins dürfen `GET /api/v1/settings/smtp` und `PUT /api/v1/settings/smtp` verwenden. GET und erfolgreiche PUT antworten mit `{host, port, username, encryption, from_address, from_name, password_set}`; das Passwort selbst wird nie zurückgegeben. `encryption` ist `"none"`, `"starttls"` oder `"tls"`. Gespeicherte Altwerte ohne `encryption` werden aus `use_tls` übernommen: `true` → `starttls`, `false` → `none`.
- PUT akzeptiert `{host, port, username, encryption, from_address, from_name, password}`. `password: null` lässt das gespeicherte Passwort unverändert; ein nichtleeres Passwort wird atomar nach `.data/smtp.pass` geschrieben (Dateirechte `0600` unter Linux). Die UI sendet bei leerem Passwortfeld `null`. Das Passwort wird nur in `.data/smtp.pass` gespeichert. Ein gesetztes SMTP-Passwort wird nur verwendet, wenn `username` gesetzt ist.
- SMTP-Validierungsfehler antworten mit `422` und exakt einem dieser Texte: „Mailversand: Server nur als Rechnername oder IP-Adresse, z. B. smtp.office365.com“, „Mailversand: Port muss zwischen 1 und 65535 liegen“, „Mailversand: Absenderadresse fehlt“, „Mailversand: Absenderadresse ungültig“, „Mailversand: Absendername ist zu lang (max. 100 Zeichen)“, „Mailversand: Passwort darf keinen Zeilenumbruch enthalten“ oder „Mailversand: Passwort ist zu lang (max. 1024 Zeichen)“; zusätzlich „Mailversand: Verschlüsselung muss none, starttls oder tls sein“ und „Mailversand: Passwort fehlt für den Benutzernamen“.
- Passwort und Code erscheinen nie in Logs oder Fehlermeldungen. Fehlt das Passwort bei gesetztem `username`: Fehler „SMTP-Passwort fehlt (Einstellungen → Mailversand)“.
- Die Oberfläche bietet „SMTP-Server“, „Port“, „Benutzername“, „Verschlüsselung“ (Keine / STARTTLS / SSL/TLS), „Absenderadresse“, „Absendername“ und „Passwort“. Standardwerte: Port 587, STARTTLS und Absendername Marathon; SSL/TLS üblicherweise Port 465. Mit Benutzername kann nur gespeichert werden, wenn ein Passwort eingegeben oder bereits gespeichert ist.
- `POST /api/v1/settings/smtp/test` (nur Admin) akzeptiert `{address}` und verwendet die gespeicherten Einstellungen. Erfolg `200` „Testmail an <adresse> gesendet“; ungültige Adresse `422` „Bitte eine gültige E-Mail-Adresse eingeben“; Mailversand nicht eingerichtet `409` „Mailversand ist nicht eingerichtet (Einstellungen → Mailversand)“; Versandfehler `502` „Testmail nicht gesendet: <Grund>“. Die Oberfläche zeigt „Testmail an“, „Testmail senden“ und „Verwendet die gespeicherten Einstellungen“.
- Prüfbefehl `python run.py mail-test <adresse>`: sendet Betreff „Marathon: Testmail“, Text „Der Mailversand von Marathon funktioniert.“; Erfolg „Testmail an <adresse> gesendet“ (Exit-Code 0), sonst „Fehler: Testmail nicht gesendet: <Grund>“ (Exit-Code 1). Als Einzelbefehl startet er die Datenbank bei Bedarf und stoppt sie wieder, wenn er sie selbst gestartet hat. Ohne eingerichteten Mailversand: „Fehler: Mailversand ist nicht eingerichtet (Einstellungen → Mailversand)“.
- Anmelde-Mail: Betreff „<code> ist Dein Marathon-Code“, Text „Dein Anmeldecode für Marathon: <code>\n\nDer Code gilt <code_ttl_minutes> Minuten. Falls Du keine Anmeldung angefordert hast, ignoriere diese E-Mail.“

### Anmeldung per Einmalcode

Grundsatz: Antworten verraten nie, ob ein Konto existiert oder eine Domain freigegeben ist.

Öffentliche Routen: `GET /health`, `POST /api/v1/auth/request-code`, `POST /api/v1/auth/confirm`, `POST /api/v1/auth/admin-code` und `POST /api/v1/auth/logout`.

1. Die Anmeldeseite ist immer verfügbar. Ist der Mailversand nicht eingerichtet, meldet erst „Code senden“: „Anmeldung per E-Mail ist nicht eingerichtet. Bitte wende Dich an Deinen Administrator.“
2. **`POST /api/v1/auth/request-code`** mit `{ "email": "…" }`:
   - Mailversand nicht eingerichtet → `503` mit dem Text aus Schritt 1.
   - E-Mail trimmen & `casefold()`; ungültige Syntax → `422` „Bitte eine gültige E-Mail-Adresse eingeben“.
   - Adresse gesperrt (`auth_locks.locked_until > now()`) → `429` „Zu viele falsche Codes. Die Anmeldung für diese Adresse ist vorübergehend gesperrt.“
   - Mehr als 5 Einträge in `auth_codes` für diese Adresse in den letzten 15 Minuten → `429` „Zu viele Anfragen. Bitte in ein paar Minuten erneut versuchen.“
   - Berechtigt ist die Adresse, wenn ein Konto existiert, die Domain **exakt** in `settings['auth.allowed_domains']` steht (Subdomains werden einzeln eingetragen).
   - Ältere, unverbrauchte Codes der Adresse werden ungültig (`consumed_at = now()`). Neuer 6-stelliger Zifferncode (`secrets.randbelow`), gespeichert nur als SHA-256 von `<email>:<code>` in `auth_codes`, gültig 15 Minuten. Für nicht berechtigte Adressen wird ebenfalls ein Eintrag angelegt, aber keine Mail gesendet (gleiches Verhalten bei Rate-Limit und Antwortzeit).
   - Die Mail geht im Hintergrund raus (begrenzter Thread-Pool, Zeitlimit 10 s); die Antwort wartet nie auf den Versand. Fehler landen nur im Server-Log.
   - Antwort immer `200` `{ "detail": "Falls die Adresse für Marathon freigegeben ist, ist eine E-Mail mit Code unterwegs. Keine E-Mail erhalten? Adresse prüfen oder an den Administrator wenden." }`.
3. **`POST /api/v1/auth/confirm`** mit `{ "email": "…", "code": "123456" }`:
   - Adresse gesperrt → `429` wie oben.
   - Verbraucht den passenden Eintrag atomar (`UPDATE auth_codes SET consumed_at = now() WHERE email = … AND code_hash = … AND consumed_at IS NULL AND expires_at > now()`).
   - Kein Treffer → Eintrag in `auth_failures`; liegen damit für die Adresse in den letzten 24 Stunden 3 Fehlversuche vor, wird sie für 24 Stunden gesperrt (`auth_locks.locked_until = now() + 24 h`, ihre `auth_failures` werden gelöscht) und die Antwort ist `429` wie oben; sonst `400` „Code ungültig oder abgelaufen“. Fehlversuche zählen für jede Adresse gleich, auch ohne Konto.
   - Treffer: Existiert kein `users`-Eintrag, wird er jetzt angelegt (`role = 'user'`); `last_login_at = now()`; `auth_failures` der Adresse werden gelöscht.
   - Erstellt Session in `sessions` (Token `secrets.token_urlsafe(32)`, gespeichert als SHA-256), setzt Cookie `marathon_session` (`HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure`, `Max-Age = 180 * 86400`); Antwort wie `GET /api/v1/auth/me`.
4. **Sliding Expiration:** Bei authentifizierten Anfragen wird `sessions.expires_at` auf `now() + 180 Tage` verlängert und das Cookie aufgefrischt, sobald weniger als 80 % der Laufzeit übrig sind; `last_seen_at` wird dabei mit aktualisiert.
5. **`POST /api/v1/auth/logout`** antwortet immer mit `204` und entfernt das Cookie, auch ohne gültige Session. **`GET /api/v1/auth/me`** → `{ "id", "email", "display_name", "role" }`, ohne gültige Session `401`.

### Zugriffsschutz der API

- Ohne gültige Session antworten alle Routen unter `/api/v1` mit `401` „Nicht angemeldet“, außer `GET /health`, `POST /auth/request-code`, `POST /auth/confirm`, `POST /auth/admin-code`, `POST /auth/logout` und der Worker-Schnittstelle `/worker/…` (Worker-Token). Der Live-Kanal `GET /events` verlangt ebenfalls eine Session.
- Admin-Routen antworten normalen Nutzern mit `403` „Nur für Admins“.
- Unbekannte API-Pfade unter `/api/` verlangen ebenfalls eine gültige Session.
- Die Oberfläche (statische Dateien) ist ohne Anmeldung erreichbar; sie leitet bei `401` auf `/login` um.

### Notfallzugang

- Der feste Notfallzugang funktioniert immer, unabhängig vom Mailversand und davon, ob weitere Admins existieren.
- **Lokaler CLI-Notfallzugang (ohne SMTP):**
  - Während `python run.py` läuft, in dessen Konsole `admin-code` und Enter eingeben. Alternativ `python run.py admin-code` ohne laufenden Server ausführen; eine Adresse wird nicht erwartet.
  - Mit Adresse: in der Konsole „Fehler: admin-code erwartet keine Adresse“, der Einzelbefehl bricht mit „admin-code erwartet keine Adresse“ ab (Exit-Code 2).
  - Der Einzelbefehl startet die Datenbank bei Bedarf selbst, führt bei eigenem Datenbankstart das Upgrade aus und stoppt die Datenbank danach wieder; eine bereits laufende Datenbank lässt er weiterlaufen.
  - Der Code hebt eine Sperre des Notfallkontos auf und gibt ausschließlich lokal aus: „Admin-Code: <code> (gültig 15 Minuten) – auf der Anmeldeseite unter „Mit Admin-Code anmelden“ eingeben“.
- Auf der Anmeldeseite führt „Mit Admin-Code anmelden“ zum Feld „Admin-Code“ und zur Schaltfläche „Anmelden“; „Zurück zur Anmeldung per E-Mail“ führt zurück. `POST /api/v1/auth/admin-code` akzeptiert `{ "code": "…" }`.
- Das feste Konto hat `id = "emergency"`, leere E-Mail-Adresse, Anzeigename „Notfallzugang“ und Rolle `admin`. 3 falsche Codes innerhalb von 24 Stunden sperren das Notfallkonto für 24 Stunden.
- Erste Einrichtung: per Admin-Code anmelden, Mailversand und erlaubte E-Mail-Domains einrichten, das eigene Konto per E-Mail registrieren und auf der Seite „Nutzer“ zum Admin machen.

### Nutzerverwaltung (nur Admins, Seite „Nutzer“)

- `GET /api/v1/users` → Liste `{ id, email, display_name, role, protected, created_at, last_login_at, session_count, locked_until }` (`locked_until` nur bei aktiver Sperre, sonst `null`).
  `protected` ist beim Notfallkonto `true`.
- `PUT /api/v1/users/{id}` mit `{ "role": "user" | "admin" }`.
  Das Notfallkonto kann nicht herabgestuft werden (`409` „Notfallzugang kann nicht geändert oder gelöscht werden“); der letzte echte Admin kann nicht herabgestuft werden (`409` „Der letzte Admin kann nicht herabgestuft oder gelöscht werden“).
- `DELETE /api/v1/users/{id}`: löscht Konto und Sessions; Workflows des Nutzers sind danach ohne Eigentümer (nur für Admins sichtbar). Nicht möglich für den eigenen Account (`409` „Du kannst Dein eigenes Konto nicht löschen“), das Notfallkonto (`409` „Notfallzugang kann nicht geändert oder gelöscht werden“) und den letzten echten Admin (`409` „Der letzte Admin kann nicht herabgestuft oder gelöscht werden“). Mit freigegebener Domain kann sich die Adresse neu registrieren (neues, leeres Konto). Ein Deaktivieren gibt es nicht. Das Notfallkonto zählt nicht als letzter Admin und erscheint nicht im Teilen-Dialog.
- `GET /api/v1/users/{id}/sessions` → `{ id, user_agent, created_at, last_seen_at, expires_at, current }`; `DELETE /api/v1/users/{id}/sessions/{session_id}` und `DELETE /api/v1/users/{id}/sessions` (alle) widerrufen Sessions. Nur Admins widerrufen Sessions; Nutzer melden sich selbst nur ab.
  Das gilt auch beim Notfallkonto.
- `DELETE /api/v1/users/{id}/lock` hebt eine Sperre wegen falscher Codes auf.
  Auch beim Notfallkonto.
- `GET /api/v1/users/directory` (jeder angemeldete Nutzer) → `{ id, email, display_name }` aller Nutzer außer dem Notfallkonto, für den Teilen-Dialog.

### Erlaubte E-Mail-Domains (Einstellungen)

- `GET /api/v1/settings` ist für alle angemeldeten Nutzer lesbar; `PUT /api/v1/settings` ist Admins vorbehalten und verlangt alle Abschnitte. Die Antwort enthält `"auth": { "allowed_domains": ["looks.film"] }`.
- Prüfregel: Einträge getrimmt, `casefold()`, führendes `@` entfernt, Doppelte entfernt (Reihenfolge bleibt), jede Domain mit mindestens einem Punkt aus Labels `a–z 0–9 -` (1–63 Zeichen, nicht mit `-` beginnend oder endend), insgesamt höchstens 253 Zeichen. Fehler `422` „E-Mail-Domains: nur Domains ohne Adresse, z. B. looks.film“.
- Vergleich exakt: `looks.film` erlaubt `max@looks.film`, nicht `max@berlin.looks.film`.
- Die Liste gilt nur für neue Konten; bestehende Konten melden sich weiter an.
- Oberfläche: Abschnitt „Anmeldung“, Feld „Erlaubte E-Mail-Domains“ (durch Komma getrennt, Platzhalter `z. B. looks.film`).

### Workflow-Freigaben (`workflow_shares`)

*Abgelöst durch Teil 5 (Freigaben & Besitz).*

- Module sind bis zum Release Modul-Builder immer für alle Nutzer freigegeben; Modulsperren je Nutzer gibt es nicht.
- Jeder Nutzer legt Workflows an; der Ersteller wird Eigentümer (`owner_user_id`). Duplizieren setzt voraus, dass der Nutzer den Workflow sehen darf; Eigentümer der Kopie ist der Nutzer.
- Stufen je `(workflow_id, user_id)`:
  - Kein Eintrag = **privat** (kein Zugriff).
  - `view` = **Teilen zur Ansicht**: Workflow, Module, Assets, Logs und Status ansehen; kein Bearbeiten, Speichern, Starten, Stoppen, Zeitplan ändern oder erneutes Verarbeiten.
  - `run` = **Teilen zur Ausführung**: zusätzlich Starten, Stoppen und Assets erneut verarbeiten; kein Bearbeiten, Speichern oder Zeitplan ändern.
  - `edit` = **Teilen zur Bearbeitung und Ausführung**: zusätzlich Bearbeiten, Speichern und Zeitplan.
- Eigentümer hat implizit `edit` und darf zusätzlich löschen und teilen. Admins haben immer Vollzugriff, sehen auch Workflows ohne Eigentümer und setzen Eigentümer.
- Wirksame Stufe je Workflow `access`: `admin` | `owner` | `edit` | `run` | `view`; Workflows ohne Zugriff erscheinen nirgends (Listen, Dashboard, Assets, Reports) und antworten mit `404` „Workflow nicht gefunden“. Unzureichende Stufe → `403` „Keine Berechtigung für diesen Workflow“. Erneut verarbeiten in einen anderen Workflow verlangt dort ebenfalls mindestens `run`.
- `GET /api/v1/workflows/{id}/shares` liefert je Freigabe `user_id`, `access`, `email` und `display_name`. `PUT /api/v1/workflows/{id}/shares` mit `{ "shares": [{ "user_id": "…", "access": "view" | "run" | "edit" }] }` ersetzt alle Freigaben; nur Eigentümer und Admins dürfen teilen, der Eigentümer selbst steht nicht in der Liste.
- `PUT /api/v1/workflows/{id}/shares` antwortet mit `422` und „Unbekannter Nutzer: <id>“, „Der Eigentümer kann nicht freigegeben werden“ oder „Nutzer doppelt: <id>“, wenn Nutzer fehlen, der Eigentümer eingetragen oder ein Nutzer doppelt aufgeführt wird.
- `PUT /api/v1/workflows/{id}/owner` mit `{ "user_id": "…" }` (nur Admins); eine Freigabe für den neuen Eigentümer wird entfernt. Duplizieren übernimmt keine Freigaben. `POST /api/v1/workflows/{id}/graph/impact` verlangt die Stufe `edit`.
- Workflow-Datensätze enthalten `owner` (`{ id, email, display_name }` oder `null`) und `access`.

### Rollen-Abgrenzung in Oberfläche, API & Live-Kanal

- **Admin (eingeloggt):** Voller Zugriff auf alle Workflows, alle Worker (inkl. Server-Worker, Zulassung und Fähigkeiten-Rangliste), Servereinstellungen (`/settings`), Nutzerverwaltung (`/users`) und Server-Neustart.
- **Normaler Nutzer (eingeloggt):**
  - Menü ohne „Einstellungen“ und „Nutzer“; die Admin-Routen liefern `403`.
  - Sieht in Workflows, Dashboard, Assets und Reports ausschließlich eigene und für ihn freigegebene Workflows.
  - Sieht alle Worker nur lesend (keine Steuerung, kein Bearbeiten); `PUT /api/v1/workers/{id}`, `POST /api/v1/workers/{id}/start` und `POST /api/v1/workers/{id}/stop` sind Admins vorbehalten.
  - Ordner-Dialog und Modul-Palette stehen ihm zur Verfügung.
- **Live-Kanal:** Ereignisse enthalten nur die Namen geänderter Tabellen, keine Inhalte; die Oberfläche lädt daraufhin über die API, die nach Rechten filtert.
- **Person vor einem Worker OHNE Marathon-Login** *(Release Worker-Client & Steuerung)*:
  - Öffnet per Doppelklick / Rechtsklick im Tray-Icon die dedizierte Steuerungsansicht `/worker-control` (abgesichert über das lokale `marathon_worker_control`-Cookie für genau diese `worker_id`).
  - Darf dort ausschließlich **diesen einen Worker** starten, stoppen (sanft), sofort stoppen und dessen Verfügbarkeitsregeln pflegen; sieht keine Workflows, keine Assets, keine Nutzer, keine Servereinstellungen und keine fremden Worker.
  - Sitzt ein eingeloggter Nutzer vor einem Rechner mit laufendem Worker-Client, kann er genau diesen lokalen Worker im Browser steuern und für lokale Workflows aktivieren.

### Server-Neustart (nur Admins)

- Konsole von `python run.py` (auch `--dev`): `restart` und Enter beendet den Server sauber und startet ihn neu; Datenbank und Live-Vorschau laufen weiter. Ausgabe „Server wird neu gestartet …“.
- `POST /api/v1/server/restart` → `202` `{ "detail": "Server wird neu gestartet" }`; ohne registrierte Neustart-Möglichkeit (z. B. bei einem Start ohne `run.py`) antwortet der Endpunkt mit `503` „Neustart nicht verfügbar“. Der Neustart wird erst nach dem Senden der `202`-Antwort angestoßen; der Server beendet sich sauber mit Exit-Code `75`, `run.py` startet ihn daraufhin neu. Jeder andere Exit-Code beendet `run.py` wie bisher.
- Einstellungen: Schaltfläche „Server neu starten“ mit Bestätigung „Server jetzt neu starten? Laufende Jobs werden unterbrochen und neu verteilt.“; während des Neustarts zeigt die Oberfläche das Verbindungs-Overlay.

## 3.4 Worker-Client (Windows-Tray), Entkopplung & Verfügbarkeitsregeln

### Client-Aufbau, Registrierung & Systemtray (umgesetzt)

- **Paket:** `marathon/client/` (Einstieg `__main__.py`, Verdrahtung `app.py`, Server-Zugriff `api.py`, lokale Dateien `local_state.py`, Sensoren `sensors.py`, Tray `tray.py`, Verfügbarkeit `availability.py`, Zusatzprogramme `tools.py`, Starter `starter.py`, Update `update.py`, Installation `installer.py`) nutzt die Laufzeit `marathon/worker/runtime.py`. Gepinnte Pakete: `requirements/client.txt` (`pystray`, `Pillow`, `psutil`, `truststore`) und `requirements/client-build.txt` (`pyinstaller`). Eingaben über `GetLastInputInfo` (`ctypes`); GPU best-effort, ohne Sensor gilt die GPU-Bedingung als erfüllt.
- **Laufzeitkontext:** Benutzerkontext mit Autostart über `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`, **nicht** als Windows-Dienst. Je Benutzer läuft nur eine Instanz (Mutex `Local\MarathonWorkerClient`).
- **Eine Exe, selbstinstallierend, ohne Adminrechte:** `python build.py --client` baut mit PyInstaller (onefile, ohne Konsole, Versionsinfo) `.data/client/MarathonWorker.exe` und schreibt `.data/client/client.json` (`version`, `sha256`, `server_url`). In die Exe eingebettet: `server_url` (öffentliche Adresse aus der Datenbank über `python -m marathon.server.db proxy-info`; läuft der Server nicht, Startwert aus `config/marathon.toml`), Stammzertifikat des mitgelieferten Proxys und `client_version`. Signiert wird über `[client_build] sign_command`; leer = unsigniert mit Hinweis. Die Signatur deckt die eingebetteten Werte ab.
- **Installation:** Start der heruntergeladenen Exe außerhalb von `%LOCALAPPDATA%\MarathonWorker` fragt nach und kopiert sie dorthin (Starter `MarathonWorker.exe` plus versionierte Laufzeit), trägt Autostart und einen Eintrag unter „Apps“ (`HKCU\…\Uninstall\MarathonWorker`, Deinstallation über `--uninstall`) ein, importiert das Stammzertifikat per `certutil -user -addstore Root` und startet. Die Deinstallation entfernt Einträge, Anmeldung und Dateien (verzögertes Löschen, Pfad per Umgebungsvariable an `cmd`); das Stammzertifikat bleibt. Läuft der Client, lehnen Installation und Deinstallation mit Hinweis ab.
- **Geräte-Registrierung ohne Nutzerkonto (`POST /api/v1/worker/enroll`):**
  1. Fehlt `%LOCALAPPDATA%\MarathonWorker\worker.json` oder gehört sie zu einer anderen `server_url`, sendet der Client `{ "hostname", "platform", "client_version" }` (Wiederholung mit 1, 2, 5, 10, 30, 60 s Abstand).
  2. Der Server erzeugt eine stabile `worker_id` und ein `worker_token` (`secrets.token_urlsafe(32)`), speichert nur `token_hash` (SHA-256), setzt `status = 'stopped'`, eine leere Fähigkeiten-Liste sowie `approved = not config.worker_client.require_admin_approval` und gibt `{ "worker_id", "worker_token", "approved" }` genau einmal zurück.
  3. Der Client speichert `server_url`, `worker_id` und `worker_token` in `worker.json`.
  4. **Worker-Authentifizierung (`marathon/server/worker_auth.py`):** Jede Anfrage unter `/api/v1/worker/…` prüft `Authorization: Bearer <token>` gegen `workers.token_hash` und bindet den Request an diese eine `worker_id`; der `server-worker` behält sein lokales Token aus `.data/worker.token`. Ein abgelehntes Token (Worker entfernt) beendet die Laufzeit mit Code 3: Der Client löscht `worker.json`, zeigt dauerhaft „Worker wurde entfernt. Beim nächsten Start meldet sich dieser Rechner neu an.“ und meldet sich beim nächsten Start neu an.
- **TLS:** Der Client prüft gegen das eingebettete Stammzertifikat, ohne eingebettetes Zertifikat gegen den Zertifikatsspeicher des Systems (`truststore`).
- **Tray ohne eigenes Einstellungs-UI:** Menü *Worker-Einstellungen öffnen* (auch Doppelklick), *Status: <Zustand + Grund>* (Infozeile), *Beenden*. Tooltip und Statuszeile nennen keine Server-Adressen. Menübefehle laufen in eigenen Threads und blockieren das Tray nicht. Hinweise der App stehen 30 s in der Statuszeile. *Beenden* stoppt die Laufzeit (höchstens 15 s, übrige Hintergrundarbeit je höchstens 2 s). *Diesen Rechner im Browser verknüpfen* folgt mit der Rechner-Erkennung im Browser.
- **Download aus Marathon:** `GET /api/v1/client/download` (ohne Anmeldung) liefert `.data/client/MarathonWorker.exe` als `MarathonWorker-Setup.exe`; fehlt das Paket → `404`, wurde es für eine andere als die aktuelle öffentliche Adresse gebaut → `409`. `GET /api/v1/client` liefert die Paketangaben für die Schaltfläche „Client herunterladen“ auf der Worker-Seite (für alle angemeldeten Nutzer sichtbar).
- **Zusatzprogramme:** Der Server bietet Ordner unter `.data/client-tools/<name>/` (Name `[a-z0-9][a-z0-9_-]{0,63}`, ohne Verknüpfungen und `.part`-Dateien) über `GET /api/v1/worker/tools` (Manifest mit `name`, `version` = Inhalts-Hash, `files` mit `path`, `size`, `sha256`) und einen Datei-Download unter `/api/v1/worker/tools/…` an. Der Client gleicht beim Start und alle 10 Minuten ab, legt nach `%LOCALAPPDATA%\MarathonWorker\tools\<name>\<version>\` ab und prüft jede Datei per SHA-256, auch vorhandene. Module erhalten den Pfad über `ModuleJob.tool(name)`; der Server-Worker optional über `--tools-dir`.
- **Auto-Update (Client-Seite):** Ein Angebot `client_update` in der Poll-Antwort lädt der Client, prüft die Prüfsumme, nimmt keine neuen Jobs an, wartet auf das Ende laufender Jobs und beendet sich mit Code 10; der Starter startet die neue Version. Diese bestätigt ihren Start nach der ersten erfolgreichen Anmeldung, sonst fällt der Starter auf die vorherige Version zurück. Der Server bietet noch keine Versionen an (Rollout im Backlog).

### Lokale Worker-Steuerung ohne Marathon-Login (`/worker-control`, umgesetzt)

1. Client sendet `POST /api/v1/worker/control-link` (authentifiziert mit `worker_token`).
2. Server legt einen Eintrag in `worker_ephemeral_tokens` (`purpose = 'control_link'`, TTL 60 s) an und liefert `{ "url": "<public_url>/worker-control?token=<einmal_token>" }`.
3. Die Seite `/worker-control` (außerhalb der Nutzer-Anmeldung) löst den Token per Bestätigungs-`POST /api/v1/worker-control/exchange` ein (Vorabrufe verbrauchen ihn nicht) und entfernt ihn aus der Adresszeile. Der Server konsumiert ihn atomar, legt eine `worker_control_sessions`-Zeile an (TTL `control_session_hours`) und setzt das `HttpOnly; SameSite=Lax`-Cookie `marathon_worker_control`.
4. Über diese Session sind **ausschließlich** Lesen, Steuern und Verfügbarkeitsregeln dieser einen `worker_id` erlaubt (`GET /api/v1/worker-control/self`, `PUT /api/v1/worker-control/self/availability`, `POST /api/v1/worker-control/self/{start|stop-drain|stop-now}`). Fähigkeiten nur lesend über `skill_names`. Die Seite fragt alle 5 s neu ab (kein eigener Live-Kanal). Ist `approved == false`, zeigt sie *„Dieser Worker wartet auf Freigabe durch einen Administrator“*.

### Lokale Rechner-Erkennung im Browser (Loopback-Bridge + Fallback)

1. **Loopback-Endpunkt im Tray-Client (`127.0.0.1:<local_bridge_port>`):**
   - Bindet strikt auf `127.0.0.1` (aus dem Netzwerk physisch nicht erreichbar).
   - Prüft bei jedem Request den `Origin`-Header exakt gegen `server_url` (Schema + Host + Port); abweichende oder fehlende Origins erhalten `403` ohne CORS-Header. Für die gültige Origin werden `Access-Control-Allow-Origin: <origin>` und `Access-Control-Allow-Private-Network: true` gesetzt.
   - `GET http://127.0.0.1:<port>/presence`:
     - Der Client hält ein kurzlebiges `presence_token` (TTL 5 Min., bezogen über `POST /api/v1/worker/presence-token` mit seinem `worker_token`, rechtzeitig erneuert).
     - Antwortet ausschließlich mit `{ "worker_id": "…", "worker_name": "…", "online": true, "status": "…", "presence_token": "…" }`.
     - Gibt **niemals** `worker_token` und **niemals** lokale Dateien direkt aus.
2. **Sicherheitsnachweis am Server:**
   - Sendet der Browser das `presence_token` im Header `X-Marathon-Worker-Presence` (zusammen mit einer gültigen User-Session `marathon_session`), verifiziert der Server den Hash gegen `worker_ephemeral_tokens` (`purpose = 'presence'`, nicht abgelaufen).
   - Nur damit darf ein normaler Nutzer diesen Worker als lokalen Ziel-Worker in einem Workflow aktivieren und im Datei-Dialog (`source=worker`) dessen lokale Laufwerke browsen. Fremde Workstations im Netz bleiben unzugänglich.
3. **Fallback (falls Browser Loopback blockiert):**
   - Über Tray → *„Diesen Rechner im Browser verknüpfen“* öffnet der Client `<public_url>/worker-presence?token=<einmal_token>`, der ein rein browser-lokales `HttpOnly`-Cookie `marathon_local_worker` für genau diese `worker_id` setzt (unabhängig vom User-Account, gebunden an die lokale Browser-Instanz).

### Steuerbefehle & Zustände (`ready`, `draining`, `stopping`, `stopped`, umgesetzt)

Admin-Endpunkte unter `/api/v1/workers/{id}`: `start`, `stop-drain`, `stop-now`, `approve`, `availability` (Regeln) und `DELETE` (Entfernen); `/stop` entfällt. Bedientexte „Starten“ (Play), „Stoppen“ (Stop-Symbol weiß), „Sofort-Aus“ (Stop-Symbol rot), „Zulassen“, „Entfernen“.

| Aktion | Zielzustand | Verhalten |
|---|---|---|
| **Starten** | `ready` | Worker darf Jobs annehmen (sofern `approved = true`, `online = true` und `client_available = true`). Während `draining` sofort zurück auf `ready`, laufende Jobs bleiben. |
| **Stoppen** (Drain, „Wird gestoppt“) | `draining` | Keine neuen Jobs; zugeteilte, nicht gestartete Jobs gehen sofort zurück (kein Versuch). Laufende Jobs laufen sauber zu Ende. Bei `running_jobs == 0` wechselt der Server auf `stopped`. |
| **Sofort-Aus** („Wird sofort gestoppt“) | `stopping` | Laufende Jobs werden über das Abbruchsignal abgebrochen; Assets gehen zurück auf den letzten fertigen Ausgang (zählt nicht als Versuch). Nach Abbruch → `stopped`. |
| **Zulassen** | – | `approved = true`. |
| **Entfernen** | – | Nur ohne aktive Jobs; `server-worker` nicht entfernbar. Löscht den Worker samt Einmal-Tokens und Steuerungs-Sessions. |

### Verfügbarkeitsregeln als Positivliste (`availability_config`) & Protokoll 3

Alle Einstellungen werden zentral in Marathon gepflegt (Seite `/worker-control` und Worker-Seite für Admins) und beantworten die Frage: **„Wann ist der Worker verfügbar?“** Prüfung und Normalisierung in `marathon/common/availability.py`; jede Änderung erhöht `availability_revision`.

```json
{
  "schedule": {
    "enabled": true,
    "days": {
      "mon": [{"start": "19:00", "end": "07:00"}],
      "tue": [{"start": "19:00", "end": "07:00"}],
      "wed": [{"start": "19:00", "end": "07:00"}],
      "thu": [{"start": "19:00", "end": "07:00"}],
      "fri": [{"start": "19:00", "end": "24:00"}],
      "sat": [{"start": "00:00", "end": "24:00"}],
      "sun": [{"start": "00:00", "end": "24:00"}]
    }
  },
  "idle": {
    "enabled": true,
    "minutes": 15,
    "max_cpu_percent": 25,
    "max_ram_percent": 75,
    "max_gpu_percent": 20
  },
  "blocked_processes": ["Resolve.exe", "Adobe Premiere Pro.exe"]
}
```

Prüfregeln:
- Leere Regel `{}` = immer verfügbar (Standard). Es gilt die Uhrzeit des Rechners (kein `timezone`, kein `mode`).
- Zeitfenster `HH:MM`, Ende auch `24:00`; Ende vor Beginn = Fenster über Mitternacht in den Folgetag; gleiche Uhrzeiten sowie Überschneidungen der Fenster eines Tages abgelehnt (auch über Mitternacht, Prüfung mit Versatz ±24 h); höchstens 10 Fenster je Tag.
- Programmnamen ohne Pfad, Vergleich ohne Groß-/Kleinschreibung, `.exe` optional; höchstens 50.

Auswertung im Worker-Client (alle 5 s, `marathon/client/availability.py`), in dieser Reihenfolge:
1. **Zeitplan:** Ist `schedule.enabled` und liegt die Uhrzeit des Rechners in keinem Fenster → nicht verfügbar.
2. **Programme:** Läuft eines der `blocked_processes` → nicht verfügbar.
3. **Leerlauf** (nur wenn 1 und 2 erlauben und `idle.enabled`): Der Worker wird verfügbar, wenn `idle.minutes` lang keine Tastatur-/Mauseingabe erfolgte und der Mittelwert von CPU, RAM und GPU über diese Minuten unter den Höchstwerten liegt (ohne GPU-Sensor erfüllt). Danach deaktiviert ihn nur eine Eingabe (`idle_seconds` kleiner als beim vorigen Messpunkt), nicht die Last; dann beginnt die Leerlauf-Beobachtung neu. Der Lastverlauf wird immer aufgezeichnet.

Meldung und Folgen:
- Der Client meldet `available` und `availability_reason` mit der nächsten Poll-Anfrage (bis ca. 25 s Verzögerung, kein eigener Endpunkt). Während eines anstehenden Updates meldet er nicht verfügbar. Der Server-Worker meldet immer verfügbar.
- `available: false` gibt zugeteilte, nicht gestartete Jobs sofort zurück wie „Nicht abgeholt“ (kein Versuch); laufende Jobs laufen zu Ende. Neue Jobs erst wieder bei `available: true`.

**Worker-Protokoll 3 (`/api/v1/worker/…`):**
- `POST /worker/register` und `POST /worker/poll` verlangen `protocol: 3` und senden `available`, `availability_reason`, `availability_revision` (zuletzt übernommene Regel) und `client_version`; Protokoll 2 → `409` „Protokollversion nicht unterstützt“. Der Server-Worker spricht ebenfalls Protokoll 3.
- Die Antwort enthält bei abweichender Revision `availability: { config, revision }`; der Poll antwortet dann sofort. Optional `client_update` (Angebot für das Auto-Update, vom Server noch nicht gesendet).
- `fs_request`- und `path_check`-Aufträge folgen mit Release Lokale Watchfolder & Rechnerwechsel.

## 3.5 Watchfolder auf Workern, lokale Pfade & Rechnerwechsel

### Strukturiertes Pfadmodell & Rechnerwechsel (Rechner 1 → Rechner 2)

```json
{
  "path_scope": "local",
  "worker_id": "wrk_01j…",
  "path": "D:\\Ingest"
}
```

- Bei Netzwerkpfaden (`\\server\freigabe\…`): `path_scope = "network"`, `worker_id = null`.
- Migration bestehender Einstellungen: fehlendes `path_scope` wird für `\\…` als `"network"` interpretiert; lokale Pfade ohne `worker_id` gelten als unvollständig (Workflow nicht startbar, bis ein Worker gewählt ist).
- **UI-Darstellung:** Netzwerkpfade normal; lokale Pfade mit Worker-Chip `[<aktueller Worker-Name>] D:\Ingest` (über `worker_id` live aufgelöst, robust gegen Umbenennung).
- **Erstellen an Rechner 1:** Wählt der Nutzer einen lokalen Pfad, schlägt Marathon automatisch den per Loopback-Bridge erkannten lokalen Worker vor bzw. übernimmt ihn aus dem Datei-Dialog (`Dieser Rechner`).
- **Wechseln zu Rechner 2 (1-Klick-Umstellung):**
  - Öffnet ein berechtigter Nutzer (`edit`) einen Workflow mit lokalem Pfad an Rechner 2 (erkannt via Loopback-Bridge) und der Workflow steht noch auf Rechner 1:
    - Im Workflow-Kopf und direkt am lokalen Modul erscheint ein deutlicher Hinweis samt Aktion **„Auf diesen Rechner (Rechner 2) umstellen“**.
    - Beim Klick auf **„Starten“** eines gestoppten Workflows an Rechner 2 bietet ein kurzer Dialog direkt: *„Auf diesem Rechner (Rechner 2) starten“* vs. *„Auf Rechner 1 starten“*.
    - Läuft der Workflow bereits aktiv auf Rechner 1, wird er nicht ungefragt umgezogen (Hinweis: erst stoppen, dann umstellen).
  - **Live-Pfadprüfung nach Umstellung:** Über `POST /api/v1/workflows/{id}/bind-local-worker` (abgesichert durch `presence_token` für Rechner 2 oder Admin-Rolle) werden alle lokalen Module des Workflows auf `worker_id = <Rechner 2>` umgestellt; gleichzeitig prüft der Server per kurzlebigem Check über Rechner 2, ob die konfigurierten lokalen Pfade dort existieren. Fehlt ein Ordner auf Rechner 2, erscheint sofort eine klare Meldung am Modul mit direktem Button zum Datei-/Ordner-Dialog auf Rechner 2.

### Watchfolder als Worker-Fähigkeit & Sticky Locality

- `watchfolder` erhält `execution = "worker"` im Modulkatalog; neue Worker erhalten `watchfolder` ab Werk an oberster Stelle ihrer `skills`-Liste (auch der `server-worker`).
- Der alte Hintergrund-Thread `marathon/server/watcher.py` entfällt; der Engine-Tick erzeugt fällige Watchfolder-Jobs:
  - `path_scope == "network"` → Zuteilung an den `server-worker` (bzw. passenden verfügbaren Worker nach Fähigkeiten-Rang).
  - `path_scope == "local"` → Zuteilung **ausschließlich** an `worker_id`.
- **Sticky Locality für Folgejobs:**
  - Jedes Asset aus einem lokalen Watchfolder wird mit `assets.locality_worker_id = watchfolder.worker_id` angelegt.
  - Im Scheduler (`marathon/server/engine/tick.py`): Hat ein Asset `locality_worker_id IS NOT NULL`, kommt **nur** dieser eine Worker für Folgejobs infrage.
  - Schreibt ein Modul (`copy_file`, `move_file`, künftig `transcode` etc.) die resultierende Datei auf einen **Netzwerkpfad** (`\\…`), setzt die Engine `assets.locality_worker_id = NULL`. Ab dem nächsten Modul greift wieder die normale Verteilung nach Fähigkeiten-Rang.

### Kontextsensitive Modul-Hinweise & Statusspalten

- **Direkte Hinweise am Watchfolder-Modul (Editor + Überwachen):**
  1. Lokaler Pfad ohne laufenden Worker-Client auf dem aktuellen Rechner (und keine gültige `worker_id` gesetzt) → Meldung am Modul mit Link **„Worker-Client herunterladen“**.
  2. Konfigurierte `worker_id` ist ein anderer Rechner als der lokal erkannte → Hinweis + Aktion **„Auf diesen Rechner umstellen“** (für Nutzer mit `edit`-Recht).
  3. Konfigurierter `worker_id` ist offline, `stopped`, `draining`/`stopping`, nicht zugelassen (`approved = false`) oder `client_available = false` → Meldung am Modul mit genauem Grund und Link zu den Worker-Einstellungen (beim lokal erkannten Rechner direkt über `/worker-control` bzw. Hinweis auf Tray-Icon, für Admins `/workers/<worker_id>`).
  4. Ist beim fälligen Scan kein passender Worker verfügbar, wartet der Scan und schreibt *„Kein Worker für den Watchfolder verfügbar“* (bzw. den konkreten Grund) ins Modul-Log.
- **Spalten & Status:**
  - Watchfolder: Spalten **neu** (links: Funde des laufenden Scans; gehen nach Scan-Abschluss in `erfasst` über) und **erfasst** (rechts); Spalte `wartet` entfällt; gefundene Assets gehen sofort weiter.
  - Warten-Modul: Assets stehen während der Wartezeit in Spalte **wartet**, danach `erledigt` über Ausgang `Erfolg`.

## 3.6 Datei- und Ordner-Dialog (`FileBrowserDialog`)

### Funktionsumfang & Bedienung (React 19 / TypeScript, `lucide-react`)

Ausbau des bestehenden `ui/src/components/FolderDialog.tsx` zu einer wiederverwendbaren Komponente `FileBrowserDialog` (ohne externe File-Manager-Library, ohne Favoritenspalte links):

- **Props / Modi:** `mode: "folder" | "file"`, `accept_extensions?: string[]`, `allow_local_worker?: boolean` (Standard `true`); Rückgabe strukturiert: `{ scope: "network" | "local", worker_id: string | null, path: string }`.
- **Quellen-Leiste oben:** Umschalter **`Server`** (Freigaben von `\\<server_address>` bzw. Server-Pfade) vs. **`Dieser Rechner`** (lokal erkannter Worker via Loopback-Bridge; ohne Client klare Meldung + Download-Link). Admins erhalten optional zusätzlich ein Dropdown für beliebige Online-Worker.
- **Navigations- und Pfadzeile:**
  - Buttons: `Zurück` (`←`), `Vor` (`→`) mit clientseitigem Verlauf-Stack, `Nach oben` (`↑`), `Aktualisieren` (`↻`).
  - **Pfadleiste:** standardmäßig klickbare Breadcrumb-Knoten; Klick auf freie Fläche (oder `Strg+L` / `Alt+D`) wechselt in Editiermodus; Vorschlagmenü nach 150 ms Debounce (clientseitiger Cache je Elternpfad): `↓`/`↑` markiert, `Tab` übernimmt zum Weitertippen, `Enter` betritt, `Esc` schließt.
  - **Filterfeld rechts:** clientseitige Filterung verzögerungsfrei (case-insensitive Teilstring, Endung wie `.mp4`, Wildcards `*` und `?`).
- **Ansichten (Auswahl in `localStorage`):**
  - **Liste:** mehrspaltig vertikal fließend (wie Windows „Liste“), Icon + Name, horizontales Scrollen.
  - **Details:** sortierbare Tabelle (`Name`, `Änderungsdatum`, `Typ`, `Größe`; Ordner immer vor Dateien).
  - **Icons:** über `lucide-react` nach Dateigruppe (Ordner, Video, Audio, Bild, Dokument/Text/CSV/JSON, Archiv, generische Datei).
  - **Ordner- vs. Datei-Modus:** Im Ordner-Modus sind Dateien sichtbar, aber gedimmt und nicht wählbar („Diesen Ordner wählen“); im Datei-Modus wählt Doppelklick oder „Öffnen“ die Datei.
- **Performance (5.000+ Einträge):** Virtualisiertes Rendering im Frontend für `Details` und `Liste`; Statuszeile unten zeigt Elementzahl (gesamt / gefiltert) und ggf. Kappungshinweis.

### Backend-API (`GET /api/v1/fs/entries`) & Remote-Listing (Long-Poll-RPC)

- Erweitert bzw. ersetzt `GET /api/v1/fs/dirs` (alter Pfad kann als kompatibler Alias bleiben).
- Query-Parameter: `source=server|worker`, `worker_id` (Pflicht bei `source=worker`), `path` (optional; leer = Laufwerke/Wurzeln bzw. `\\<server_address>`), `include_files=true|false` (Standard `true`).
- Antwort: `source`, `worker_id`, `path`, `parent`, `breadcrumbs`, `entries` (`name`, `path`, `is_dir`, `size`, `modified_at`, `ext`), `total_count`, `truncated`.
- `max_entries = 10_000`; Metadaten über `os.scandir` + `entry.stat(follow_symlinks=False)`.
- **Rechteprüfung:** `source=worker` nur erlaubt mit gültigem `X-Marathon-Worker-Presence`-Ticket (bzw. `marathon_local_worker`-Cookie) für genau diese `worker_id` **oder** `current_user.role == 'admin'`.
- **Long-Poll-RPC:** Bei `source=worker` prüft der Server Berechtigung und Online-Status (sonst `503`), legt kurzlebige Anfrage `{ request_id, path, include_files }` (Timeout 10 s) an, weckt den offenen Long-Poll des Workers, erhält das `scandir`-Ergebnis via `POST /api/v1/worker/fs-result` und liefert es an den Browser zurück (ausschließlich ausgehende Verbindungen vom Worker zum Server).

## 3.7 Abnahmekriterien (Releases Zugang & Nutzer bis Lokale Watchfolder & Rechnerwechsel)

- Login per 6-stelligem Code funktioniert; 3 falsche Codes in 24 h sperren die Adresse für 24 h; Antworten verraten nicht, ob ein Konto existiert; Session überlebt Browser-Neustart und verlängert sich bei Aktivität.
- Selbstregistrierung akzeptiert nur exakt konfigurierte Domains; bestehende Konten können sich ebenfalls anmelden, neue Konten erhalten immer `role = 'user'`. Der feste Notfallzugang per Admin-Code funktioniert ohne Mailversand und ohne vorhandene Admin-Konten.
- Workflow-Freigaben (privat, `view`, `run`, `edit`) greifen in UI und API; Workflows ohne Zugriff erscheinen nirgends; Admins verwalten Nutzer, Sessions, Eigentümer und Freigaben.
- Nutzerkonten und Worker sind vollständig entkoppelt: Eine Person vor einem Worker kann diesen über das Tray-Icon im Browser steuern (Starten, Stoppen/Drain, Sofort stoppen, Positiv-Verfügbarkeit) – ganz ohne Marathon-Nutzerkonto und ohne Zugriff auf fremde Worker.
- Ein eingeloggter Nutzer kann einen Workflow mit lokalen Pfaden an Rechner 1 anlegen, zu Rechner 2 wechseln, per 1-Klick-Umschaltung dort aktivieren (inkl. Pfadprüfung) und laufen lassen; fremde Workstations lassen sich ohne lokalen Presence-Nachweis nicht browsen oder kapern.
- Lokale Watchfolder binden Folgejobs per Sticky Locality bis zum ersten Netzwerkpfad und zeigen fehlende/abweichende/inaktive Worker mit direktem Link am Modul an.
- `FileBrowserDialog` beherrscht `Server` und `Dieser Rechner`, `Liste` und `Details`, Breadcrumb + Autocomplete, Verlauf (`←`/`→`/`↑`/`↻`), Filterfeld und scrollt 5.000+ Einträge flüssig.

---

# Teil 4: Release Modul-Builder – erster Wurf (in Umsetzung, Migration `0012_macros`, Worker-Protokoll unverändert)

> **Abgelöst (Entscheidung Martin, 03.12.2026):** Der Modul-Builder wird zurückgebaut (`docs/mission_log.md`, Release *Modul-Builder zurückbauen*). Dieser Teil beschreibt den Code bis dahin; der neue Vertrag entsteht in diesem Release.

Umfang: Modul-Builder als eigene Seite, Module aus Bausteinen ohne Code, Versionen mit Update-Hinweis, bestehende Modultypen als Standardmodule. Nicht enthalten: Teilen (privat/öffentlich, fremde Workflows, automatische Updates von Admin-Modulen), verschachtelte Module, Ausdruckssprache, Rollout von Code-Modulen. Bezeichner im Code `macro`, in der Oberfläche „Modul“.

## 4.1 Begriffe & Grundsätze

| Begriff | Bedeutung |
|---|---|
| **Baustein** | Modultyp aus `marathon/modules/` (Tabelle `module_types`, `GET /api/v1/module-types`). Nur im Modul-Builder sichtbar. |
| **Modul** | Im Builder gebaute, versionierte Zusammenstellung aus Bausteinen ohne eigenen Code (Tabellen `macros`, `macro_versions`). Die Workflow-Palette zeigt nur Module. |
| **Standardmodul** | Je Baustein ein Modul mit `id = type_id`, `owner_user_id NULL`, genau einem Baustein `main`, allen Einstellungen und Ausgängen 1:1 (`standard_definition`). |
| **Modulinstanz** | Ein im Workflow platziertes Modul in fester Version (Tabelle `workflow_instances`). |
| **Laufzeitgraph** | Die in Bausteine aufgelöste Fassung jeder Workflow-Version in `workflow_modules`/`workflow_connections`. Engine, Watchfolder, Scheduler und Worker arbeiten nur hierauf und bleiben unverändert. |

- Laufzeit-ID eines Bausteins: `f"{instanz_id}.{baustein_id}"`; `.` kommt in Instanz- und Baustein-IDs (`^[A-Za-z0-9_-]{1,64}$`) nicht vor.
- Laufzeitzeile: `name` = Name der Instanz, `description` = `""`, Position und `locked` der Instanz, dazu `instance_id`, `block_id`, `exits`.
- Bausteine eines Moduls sind nur Modultypen (keine verschachtelten Module).
- *Rechte abgelöst durch Teil 5.* Bisher: Ändern, Löschen und Innenleben ansehen dürfen Eigentümer und Admins; Standardmodule (`owner_user_id NULL`) nur Admins. Alle anderen sehen nur Hülle und Einstellungen. Bis zum Schritt „Teilen“ stehen alle nicht gelöschten Module allen Nutzern in der Palette zur Verfügung.

## 4.2 Definition & Hülle (`marathon/server/macros/definition.py`, rein, ohne Datenbank)

```python
class MacroValidationError(ValueError): ...
def validate_definition(definition: Mapping[str, Any], module_types: Mapping[str, Mapping[str, Any]]) -> None
def standard_definition(module_type: Mapping[str, Any]) -> dict[str, Any]
def macro_hull(macro_id: str, version: int, definition: Mapping[str, Any], module_types: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]
```

`module_types`: `type_id` → Zeile wie in `module_types` (`id`, `name`, `category`, `icon`, `description`, `has_input`, `outputs`, `settings`, `sort_order`).

Definition (JSONB `macro_versions.definition`):

```json
{
  "name": "Kopieren", "category": "Dateien", "icon": "copy", "description": "…", "sort_order": 20,
  "blocks": [{"id": "main", "type_id": "copy_file", "name": "Kopieren", "position": {"x": 0, "y": 0}, "settings": {}}],
  "connections": [{"source_block_id": "a", "source_output_id": "success", "target_block_id": "b"}],
  "entry_block_id": "main",
  "outputs": [{"id": "success", "label": "Erfolg", "description": "…", "sources": [{"block_id": "main", "output_id": "success"}]}],
  "settings": [{"key": "target", "block_id": "main", "setting_key": "target", "label": "Zielordner", "help": ""}]
}
```

- `entry_block_id`: Baustein, an dem Assets eintreten, oder `null` (Modul ohne Eingang, z. B. Watchfolder).
- `outputs[].sources`: freie Baustein-Ausgänge, die über diesen Modul-Ausgang das Modul verlassen. Nicht zugeordnete freie Ausgänge enden wie heute ein unverbundener Ausgang.
- `settings`: im Modul einstellbare Baustein-Einstellungen (je Baustein-Einstellung höchstens einmal). Alle übrigen Werte in `blocks[].settings` sind fest.

**`validate_definition`** wirft beim ersten Fehler `MacroValidationError` mit genau diesem Text (Prüfreihenfolge wie aufgeführt; Texte nach `strip()` prüfen):

0. Typen: Definition kein dict oder `blocks`, `connections`, `outputs`, `settings`, `sources` keine Liste (fehlende Listen gelten als leer), Einträge darin kein dict: „Definition ungültig: {feld}“ (`feld` = Schlüssel, z. B. `blocks`); Texte, die kein `str` sind, gelten als leer
1. `name` 1–100 Zeichen: „Name fehlt“ / „Name ist zu lang (max. 100 Zeichen)“
2. `category` 1–50: „Kategorie fehlt“ / „Kategorie ist zu lang (max. 50 Zeichen)“
3. `icon` 1–64: „Icon fehlt“
4. `description` Text ≤ 500: „Beschreibung ist zu lang (max. 500 Zeichen)“
5. `sort_order` ganze Zahl (kein bool): „Sortierung muss eine ganze Zahl sein“
6. `blocks` mindestens einer: „Modul braucht mindestens einen Baustein“
7. je Baustein: ID-Muster „Ungültige Baustein-ID: {id}“; doppelt „Baustein-ID doppelt: {id}“; `type_id` unbekannt „Unbekannter Baustein: {type_id}“; Name leer „Bausteinname fehlt: {id}“; `settings` kein dict „Einstellungen ungültig: {id}“; Schlüssel nicht im Baustein „Unbekannte Einstellung {key} in Baustein {id}“
8. je Verbindung: Baustein fehlt „Verbindung zu unbekanntem Baustein: {id}“; Quelle = Ziel „Baustein {id} kann nicht mit sich selbst verbunden werden“; Ausgang fehlt „Unbekannter Ausgang {output} an Baustein {id}“; Ziel ohne Eingang „Baustein {id} hat keinen Eingang“; Ausgang doppelt „Ausgang {output} an Baustein {id} ist mehrfach verbunden“
9. `entry_block_id` nicht `null`: unbekannt „Unbekannter Eingangs-Baustein: {id}“; ohne Eingang „Eingangs-Baustein hat keinen Eingang: {id}“
10. je Modul-Ausgang: ID `^[a-z0-9_]{1,64}$` „Ungültige Ausgangs-ID: {id}“; doppelt „Ausgangs-ID doppelt: {id}“; Beschriftung 1–50 „Ausgangsname fehlt: {id}“; Quelle unbekannt „Ungültige Ausgangsquelle: {block_id}.{output_id}“; Quelle intern verbunden „Ausgang ist bereits intern verbunden: {block_id}.{output_id}“; Quelle in mehreren Ausgängen „Ausgangsquelle doppelt: {block_id}.{output_id}“; Daten-Quelle (`data: true`) nicht als einzige Quelle „Daten-Ausgang braucht genau eine Quelle: {id}“
11. je Einstellung: Schlüssel `^[a-z0-9_]{1,64}$` „Ungültiger Einstellungs-Schlüssel: {key}“; doppelt „Einstellungs-Schlüssel doppelt: {key}“; Baustein fehlt „Einstellung {key}: unbekannter Baustein {block_id}“; Baustein-Einstellung fehlt „Einstellung {key}: unbekannte Einstellung {setting_key}“; doppelt freigegeben „Einstellung mehrfach freigegeben: {block_id}.{setting_key}“; Beschriftung 1–100 „Einstellung {key}: Beschriftung fehlt“; `help` Text ≤ 300 „Einstellung {key}: Hilfetext ist zu lang (max. 300 Zeichen)“

Einstellungswerte selbst prüft `validate_definition` nicht; sie prüft der Workflow wie bisher (`validate_settings` des Bausteins auf den aufgelösten Laufzeitzeilen).

**`standard_definition(t)`**: `name`, `category`, `icon`, `description`, `sort_order` aus `t`; `blocks = [{"id": "main", "type_id": t["id"], "name": t["name"], "position": {"x": 0, "y": 0}, "settings": {}}]`; `connections = []`; `entry_block_id = "main"` bei `has_input`, sonst `null`; `outputs` je Baustein-Ausgang in Reihenfolge `{"id", "label", "description" (fehlt → ""), "sources": [{"block_id": "main", "output_id": id}]}`; `settings` je Baustein-Einstellung in Reihenfolge `{"key": k, "block_id": "main", "setting_key": k, "label", "help" (fehlt → "")}`.

**`macro_hull`** liefert das Format eines Modultyps für die Oberfläche: `{"id", "version", "name", "category", "icon", "description", "sort_order", "has_input" (= entry_block_id nicht null), "outputs", "settings"}`.
- `outputs`: je Modul-Ausgang `{"id", "label", "description"}`, zusätzlich `"data": true`, wenn die Quelle ein Daten-Ausgang ist.
- `settings`: je Einstellung eine Kopie der Feldbeschreibung des Bausteins mit `key` = Modul-Schlüssel, `label` = Beschriftung, `help` = Hilfetext, falls nicht leer, sonst der des Bausteins (fehlt beides: kein Schlüssel); `default` = fester Wert des Bausteins, falls gesetzt, sonst Vorgabe des Bausteins (fehlt beides: kein Schlüssel); `exclusive_with` auf den Modul-Schlüssel des Partners im selben Baustein umgeschrieben, ohne freigegebenen Partner entfernt.

## 4.3 Auflösen (`marathon/server/macros/expand.py`, rein, ohne Datenbank)

```python
def runtime_id(instance_id: str, block_id: str) -> str
def block_settings(definition: Mapping[str, Any], block_id: str, instance_settings: Mapping[str, Any]) -> dict[str, Any]
def expand_graph(
    instances: Sequence[Mapping[str, Any]],      # {id, name, macro_id, macro_version, settings, position: {x, y}, locked}
    connections: Sequence[Mapping[str, Any]],    # {source_module_id, source_output_id, target_module_id} zwischen Instanzen
    definitions: Mapping[tuple[str, int], Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]
def remap_settings(settings: Mapping[str, Any], hull: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]
```

- `block_settings`: Kopie von `blocks[].settings`; je Einstellung dieses Bausteins, deren Modul-Schlüssel in `instance_settings` steht, `setting_key` = Wert der Instanz. Fehlende Werte bleiben dem Baustein überlassen (seine Vorgabe).
- `expand_graph` liefert Laufzeitmodule `{"id", "instance_id", "block_id", "type_id", "name", "description": "", "position", "settings", "locked", "exits"}` (Instanzen in Eingabe-, Bausteine in Definitionsreihenfolge) und Laufzeitverbindungen `{"source_module_id", "source_output_id", "target_module_id"}`: zuerst je Instanz die internen Verbindungen in Definitionsreihenfolge, dann je Instanz-Verbindung in Eingabereihenfolge für jede Quelle des Modul-Ausgangs (Definitionsreihenfolge) `(runtime_id(Quelle, block_id), output_id) → runtime_id(Ziel, entry_block_id)`.
- `exits`: `{baustein_ausgang: modul_ausgang}` für jede Quelle dieses Bausteins.
- Fehlende Definition → `KeyError`; unbekannter Modul-Ausgang → `ValueError("Unbekannter Ausgang {output} an Modul {id}")`; Ziel ohne Eingang → `ValueError("Modul {id} hat keinen Eingang")`.
- `remap_settings`: behält nur Schlüssel, die in `hull["settings"]` vorkommen; zweiter Wert = sortierte Liste der entfallenen Schlüssel.

## 4.4 Datenbank: Migration `0012_macros`

| Tabelle | Spalten & Constraints |
|---|---|
| `macros` | `id TEXT PK`, `owner_user_id TEXT NULL` (FK `users.id` ON DELETE SET NULL, `fk_macros_owner_user_id_users`), `current_version INTEGER NOT NULL`, `archived_at TIMESTAMPTZ NULL`, `created_at`, `updated_at` (`now()`) |
| `macro_versions` | `macro_id TEXT` (FK `macros.id` ON DELETE CASCADE), `version INTEGER`, `definition JSONB NOT NULL`, `created_by_user_id TEXT NULL` (FK `users.id` ON DELETE SET NULL), `created_at`; PK `(macro_id, version)` |
| `workflow_instances` | `workflow_id`, `version`, `id`, `macro_id`, `macro_version`, `name`, `description TEXT NOT NULL DEFAULT ''`, `position_x`, `position_y` (FLOAT), `settings JSONB NOT NULL DEFAULT '{}'`, `locked BOOLEAN NOT NULL DEFAULT false`; PK `(workflow_id, version, id)`; FK `(workflow_id, version)` → `workflow_versions` ON DELETE CASCADE; FK `(macro_id, macro_version)` → `macro_versions` |
| `workflow_instance_connections` | `workflow_id`, `version`, `source_id`, `source_output_id`, `target_id`; PK `(workflow_id, version, source_id, source_output_id)`; FKs `(workflow_id, version, source_id)` und `(workflow_id, version, target_id)` → `workflow_instances` ON DELETE CASCADE |
| `workflow_modules` | neu `instance_id TEXT NULL`, `block_id TEXT NULL`, `exits JSONB NOT NULL DEFAULT '{}'` |

Datenübernahme in derselben Migration:
1. Je Zeile in `module_types`: Standardmodul (`macros`: `id = type_id`, `owner_user_id NULL`, `current_version 1`; `macro_versions` Version 1 mit der Definition nach `standard_definition`, in der Migration selbst nachgebildet, ohne Import aus `marathon.server`).
2. Je Zeile in `workflow_modules` (alle Versionen): Instanz mit derselben ID, `macro_id = type_id`, `macro_version = 1`, Name, Beschreibung, Position, Einstellungen und `locked`. Je Zeile in `workflow_connections`: Instanz-Verbindung mit den bisherigen IDs.
3. Laufzeitgraph umbenennen: `workflow_modules.id` → `id || '.main'`, `instance_id` = alte ID, `block_id = 'main'`, `exits` = `{id: id}` für alle Ausgänge des Typs (inkl. Daten-Ausgänge); `workflow_connections.source_module_id`/`target_module_id` entsprechend.
4. Verweise umbenennen (Wert ohne `.` → `|| '.main'`): `assets.current_module_id`, `assets.from_module_id`, `jobs.module_id`, `log_lines.module_id`, `watch_modules.module_id`, `watch_files.module_id`.
5. Fremdschlüssel, die die Umbenennung blockieren, werden vorher entfernt und danach unter demselben Namen wieder angelegt.

`downgrade` macht 1–5 rückgängig; enthält `workflow_modules` eine Zeile mit `block_id <> 'main'`, bricht er mit „Downgrade nicht möglich: Workflows verwenden gebaute Module“ ab.

Beim Serverstart legt `ensure_standard_macros(connection)` direkt nach `sync_module_types` für jeden Modultyp ohne Modul gleicher ID ein Standardmodul an (Version 1); bestehende Module bleiben unverändert.

## 4.5 Workflow-Graph (Instanz-Ebene)

- `PUT /workflows/{id}/graph` und `POST …/graph/impact`: `ModuleInput.type_id` = Modul-ID, neu `macro_version: int | None` (`None` = aktuelle Version). Verbindungen verbinden Instanzen.
- `save_graph` (Signatur unverändert): bisherige Prüfungen auf Instanz-Ebene mit der Hülle statt des Modultyps; „Unbekannter Modultyp: {type_id}“ wird „Unbekanntes Modul: {type_id}“; unbekannte Version „Unbekannte Modulversion: {type_id} v{version}“; gelöschtes Modul nur erlaubt, wenn genau diese Version schon in der aktuellen Workflow-Version steht, sonst „Modul ist gelöscht: {type_id}“. Danach Instanz-Ebene und aufgelösten Laufzeitgraph (`expand_graph`) in derselben neuen Version schreiben; `remove_missing_modules` und Prüfung der Einstellungen wie bisher auf dem Laufzeitgraphen.
- `duplicate_workflow` kopiert beide Ebenen.
- `graph/impact` löst den vorgeschlagenen Graphen auf und bewertet den Laufzeitgraphen; `removed_modules` je Instanz zusammengefasst (`id` = Instanz-ID, `assets`, `jobs` summiert).
- `workflow_invalid_modules` liefert `{"id": instance_id (sonst id), "name"}` je Instanz einmal; `workflow_issues` entsprechend ohne doppelte Namen.
- `GET /workflows/{id}/graph` liefert die Instanz-Ebene. Je Modul zusätzlich `macro_version`, `latest_version` (`macros.current_version`), `update_available` (`latest_version > macro_version` und Modul nicht gelöscht), `can_edit` und `hull` (Hülle der verwendeten Version). Zähler je Instanz über ihre Laufzeitmodule: `waiting`, `running`, `failed`, `discovered` summiert; `done` = Ergebnisse (`outcome 'result'`) eines Laufzeitmoduls der Instanz mit `output_id` NULL, oder mit `output_id` in `exits` und Ziel ≠ `error`, oder mit `output_id` nicht in `exits`, nicht intern verbunden und ≠ `error` (für Standardmodule gleich der bisherigen Regel). Die Zuordnung Laufzeitmodul → Instanz erfolgt immer über die Spalte `instance_id`, nie über das ID-Muster. Verbindungen aus `workflow_instance_connections` (`id` = `{workflow_id}-{source_id}-{source_output_id}`).
- `GET /workflows/{id}/modules/{module_id}/activity`: `module_id` = Instanz-ID; Assets, Jobs und Logs aller Laufzeitmodule der Instanz (Logs zusätzlich mit `module_id` = Instanz-ID).

## 4.6 Modul-API (`/api/v1/macros`, angemeldete Nutzer)

*Rechte, Löschen und Aktualisieren geändert durch §5.7.*

- Listeneintrag: Hülle der aktuellen Version plus `owner` (`{id, email, display_name}` oder `null`), `can_edit`, `usage` (Anzahl Workflows, deren aktuelle Version das Modul verwendet), `updated_at`. Sortierung `sort_order`, `name`, `id`; gelöschte Module fehlen.
- `GET /macros` → Liste.
- `GET /macros/{id}` → Listeneintrag plus `definition`; 404 „Modul nicht gefunden“ (auch gelöscht), 403 „Keine Berechtigung für dieses Modul“ ohne `can_edit`.
- `POST /macros` `{definition}` → `id = "mc-" + 12 hex`, Eigentümer = Nutzer, Version 1; 201 mit Detail; 422 mit Text aus `validate_definition`.
- `PUT /macros/{id}` `{base_version, definition}` → neue Version (jede Speicherung); 409 „Modul wurde zwischenzeitlich geändert. Bitte neu laden.“ bei `base_version ≠ current_version`; Antwort Detail plus `outdated_workflows`: `[{id, name}]` der Workflows mit `owner_user_id` = Nutzer, deren aktuelle Version eine ältere Version des Moduls verwendet (nach Name).
- `DELETE /macros/{id}` → setzt `archived_at`, 204; 409 „Standardmodule können nicht gelöscht werden“ bei `owner_user_id NULL`; 409 „Modul wird in Workflows verwendet: {Name, …}“, solange die aktuelle Version eines Workflows es verwendet.
- `POST /macros/{id}/update-workflows` → je Workflow aus `outdated_workflows`: neue Graph-Version über `save_graph` mit `macro_version` = aktuell und `remap_settings`; übersprungen, wenn `graph_impact` laufende Assets meldet („Laufende Assets betroffen“) oder `save_graph` einen Fehler meldet (dessen Text). Antwort `{"updated": [{id, name, dropped_settings}], "skipped": [{id, name, reason}]}`.
- `PUT`, `DELETE` und `update-workflows` verlangen `can_edit` (sonst 403 wie oben).

## 4.7 Oberfläche

*Rechte, „Standard“ und `can_edit` geändert durch §5.8.*

- **Seitenleiste:** Eintrag „Module“ (Icon `blocks`, lucide `Blocks`) direkt nach „Workflows“, Route `/modules`, für alle Nutzer.
- **Seite „Module“** (`/modules`): Schaltfläche „Neues Modul“ (→ `/modules/new`). Tabelle mit Name (mit Icon), Kategorie, Eigentümer („Standard“ bei `owner null`, sonst Anzeigename oder E-Mail), Version („v{n}“), Verwendet („1 Workflow“, sonst „{n} Workflows“, bei 0 „–“), Geändert. Zeilenklick öffnet `/modules/{id}` nur bei `can_edit`. Drei-Punkte-Menü „Löschen“ bei `can_edit` und `owner` nicht `null`, Rückfrage „Modul „{name}“ löschen?“, Fehlertext als Meldung. Ohne Einträge „Keine Module vorhanden“.
- **Builder** (`/modules/new`, `/modules/:macro_id`), Aufbau wie der Workflow-Editor:
  - Links Palette „Bausteine“ (`GET /module-types`, Suche „Bausteine suchen …“), Mitte der Flow (Bausteine platzieren und verbinden wie Module), rechts das Seitenpanel. Kopf: Modulname, „v{n}“, „Speichern“, „Zurück“ (→ `/modules`); ungespeicherte Änderungen beim Verlassen: „Ungespeicherte Änderungen verwerfen?“.
  - Seitenpanel ohne Auswahl, Titel „Modul“: Name, Kategorie, Icon (Auswahl aus den Icon-Namen der Oberfläche), Beschreibung; „Eingang“ (Bausteine mit Eingang oder „Kein Eingang (Quelle)“); „Ausgänge“ (Beschriftung, Beschreibung; „Ausgang hinzufügen“, Entfernen; neue ID aus der Beschriftung: klein, jedes Zeichen außer `a-z0-9` → `_`, bei Doppelung `_2`, `_3` …; bestehende IDs bleiben beim Umbenennen); „Zuordnung“: je freiem Baustein-Ausgang „{Bausteinname} › {Ausgang}“ mit Auswahl eines Modul-Ausgangs oder „– endet hier“.
  - Seitenpanel mit gewähltem Baustein: „Name“, darunter seine Einstellungen als feste Werte (Felder wie im Workflow); je Einstellung Schalter „Im Modul einstellbar“, eingeschaltet zusätzlich „Beschriftung“ (Vorgabe: Beschriftung des Bausteins) und „Hilfetext“. Modul-Schlüssel = Einstellungsschlüssel, bei Doppelung `_2`, `_3` ….
  - Neues Modul: Name „Neues Modul“, Kategorie „Eigene“, Icon `workflow`, Ausgänge „Erfolg“ (`success`) und „Fehler“ (`error`), keine Bausteine.
  - Speichern: neu `POST` (danach `/modules/{id}`), sonst `PUT`. Fehlertext der API als Meldung. Ist `outdated_workflows` nicht leer: Seitenpanel „Workflows aktualisieren“ mit „{n} eigene Workflows verwenden eine ältere Version dieses Moduls.“, Namensliste, „Später“ und „Alle aktualisieren“ (→ `update-workflows`); danach Meldung „{n} Workflows aktualisiert“ und je übersprungenem Workflow „{name}: {reason}“.
- **Workflow-Editor:**
  - Palette aus `GET /macros`; Knoten und Seitenpanel einer Instanz nutzen `module.hull`; neue Instanz mit `macro_version` = `hull.version`.
  - `update_available`: Hinweis am Knoten (Titel „Neue Version verfügbar“) und im Seitenpanel beim Bearbeiten „Neue Version verfügbar (v{latest_version})“ mit „Aktualisieren“: Hülle aus `GET /macros`, Einstellungen gleicher Schlüssel bleiben, `macro_version` neu; entfallene Einstellungen → Meldung „Entfallene Einstellungen: {schlüssel, …}“. Wirksam erst mit dem normalen Speichern.
  - `can_edit`: Schaltfläche „Im Builder öffnen“ im Seitenpanel → `/modules/{type_id}`; bei ungespeicherten Änderungen dieselbe Rückfrage wie beim Verlassen.

## 4.8 Abnahme

- Bestehende Workflows laufen nach der Migration unverändert weiter; Assets bleiben an ihrer Position, Watchfolder übernehmen bereits bekannte Dateien nicht erneut.
- Ein Modul aus „Kopieren“ → „Umbenennen“ verhält sich im Workflow wie dieselben zwei Standardmodule: gleiche Wege, Jobs, Versuche, Logs und Stopp-Verhalten; der Workflow zeigt es als ein Modul mit summierten Zählern.
- Eine neue Modulversion ändert keinen Workflow, bis sie übernommen wird; der Update-Hinweis erscheint in jedem Workflow mit älterer Version.
- Bausteine erscheinen nur im Builder, Module nur in der Workflow-Palette.

---

# Teil 5: Release Freigaben & Besitz (umgesetzt, Migration `0013_access`, Worker-Protokoll unverändert)

> **Teilweise abgelöst (Entscheidung Martin, 03.12.2026):** Mit dem Rückbau des Modul-Builders entfallen der Objekttyp `macro`, die Modul-Spalte in §5.2, §5.3, §5.7, die Modul-Teile von §5.5, §5.6 und §5.8 sowie das Blindmodul. Ein freigegebener Workflow gibt dann alle seine Module mit frei. Bis zum Rückbau beschreibt dieser Teil den Code.

Ein Freigabesystem für alle teilbaren Objekte. Es ersetzt §3.3 „Workflow-Freigaben“, die Rechte in §4.1, `can_edit` in §4.5–§4.7, die Lösch- und Aktualisierungsregeln in §4.6 sowie die Anzeige „Standard“ in §4.7. Es gibt keine Sonderregeln je Objekttyp; Lücken werden hier gelöst.

## 5.1 Modell

- **Objekttypen** `object_types = ("workflow", "macro")` (Tabellen `workflows`, `macros`; Presets folgen später).
- **Besitzer:** alle Admins (Rolle `admin`, inkl. Notfallzugang) immer, dazu höchstens ein **Nutzer-Besitzer** in `owner_user_id`; `NULL` = nur Admins. Admins können nie entzogen werden.
- **Anzeige „Besitzer“:** Anzeigename, sonst E-Mail des Nutzer-Besitzers; ohne Nutzer-Besitzer „Admin“.
- **Anlegen und Duplizieren:** durch einen Nutzer → `owner_user_id = user.id`; durch einen Admin → `NULL`. `ensure_standard_macros` legt `NULL` an und gibt nur neu angelegte Module für Alle mit `use` frei (Standardmodul). Alle anderen neuen Objekte sind privat.
- **Freigaben** (`object_shares`): Empfänger ein Nutzer oder **Alle** (`user_id NULL`), Stufe `view` | `use` | `edit`. Kein Eintrag = privat.
- **Stufen** `access_levels = ("view", "use", "edit", "owner")`, aufsteigend; jede Stufe enthält die darunter.
- **Wirksame Stufe** eines Nutzers: Objekt fehlt → keine; Admin → `owner`; `owner_user_id = user.id` → `owner`; sonst die höhere aus eigener Freigabe und Freigabe für Alle; ohne beide → keine (Objekt unsichtbar). Serverinterne Aufrufe ohne Nutzer (`user None`) haben `owner`.
- **Standardmodul** (Systemmodul): Modul ohne Nutzer-Besitzer mit Freigabe für Alle ab `use`. Abgeleitet, kein eigenes Merkmal, keine Sonderregel.
- **Nutzer gelöscht:** `owner_user_id` wird `NULL` (Besitz geht an Admin); seine Freigaben und Sperren entfallen (`ON DELETE CASCADE`).
- **Archivierte Module** (`archived_at`) behalten ihre Stufen; Modulliste, Palette, Builder und neue Instanzen behandeln sie als nicht vorhanden; bestehende Instanzen laufen in ihrer Version weiter.

## 5.2 Rechte je Stufe

| Stufe | Workflow | Modul |
|---|---|---|
| `view` | Workflow, Module, Assets, Logs, Status, Reports sehen; duplizieren | Hülle sehen (Name, Icon, Einstellungen, Ausgänge, Logs im Workflow); in der Modulliste |
| `use` | zusätzlich starten, stoppen, Assets erneut verarbeiten (Quelle und Ziel) | zusätzlich in Workflows einfügen und Name und Einstellungen einer Instanz ändern; in der Palette |
| `edit` | zusätzlich Metadaten, Zeitplan und Graph speichern, Module aktualisieren | zusätzlich im Builder öffnen und neue Versionen speichern (Innenleben); duplizieren |
| `owner` | zusätzlich teilen, löschen, Verlauf sehen | zusätzlich teilen, löschen (archivieren), Verlauf sehen, „In allen meinen Workflows aktualisieren“ |
| nur Admins | Nutzer-Besitzer setzen oder entfernen, fremde Bearbeitungssperren aufheben, Aktualisieren trotz Sperre erzwingen | wie Workflow |

Fehler: ohne Zugriff `404` „Workflow nicht gefunden“ / „Modul nicht gefunden“; Stufe zu niedrig `403` „Keine Berechtigung für diesen Workflow“ / „Keine Berechtigung für dieses Modul“; Admin-Aktion `403` „Nur für Admins“.

Unsichtbare Workflows erscheinen nirgends (Listen, Dashboard, Assets, Reports, Zähler, Namenslisten, Verwendung von Modulen). Worker zeigen nur die Anzahl ihrer Jobs. Worker, Nutzer und Einstellungen sind keine Objekte; dort gilt nur die Rolle.

## 5.3 Modul im Workflow

Die Modul-Stufe wird je Instanz über `macro_id` bestimmt, unabhängig von der Workflow-Stufe.

| Modul-Stufe | Knoten | Name, Einstellungen | Logs, Meldungen | Builder |
|---|---|---|---|---|
| keine → **Blindmodul** | „Nicht freigegebenes Modul“, kein Icon; Zähler, Eingang, Ausgänge mit Beschriftung | verborgen, nicht änderbar | verborgen | – |
| `view` | Name, Icon, Zähler, Ausgänge | lesen | sichtbar | – |
| `use` | wie `view` | ändern (Workflow `edit`) | sichtbar | – |
| `edit`, `owner` | wie `view` | ändern (Workflow `edit`) | sichtbar | „Im Builder öffnen“ |

| Aktion im Workflow | Workflow-Stufe | Modul-Stufe |
|---|---|---|
| sehen, Zähler, Assets | `view` | – |
| starten, stoppen, erneut verarbeiten | `use` | – |
| verschieben, verbinden, sperren (`locked`), entfernen | `edit` | – |
| Name, Beschreibung, Einstellungen einer Instanz ändern | `edit` | `use` |
| Modul neu einfügen | `edit` | `use`, nicht archiviert |
| Version aktualisieren | `edit` | – |
| duplizieren (Blindmodule bleiben blind) | `view` | – |

**Graph lesen** (`GET /workflows/{id}/graph`): Je Instanz `access` (Modul-Stufe oder `null`) und `blind` (`access` ist `null`); `can_edit` entfällt. Blindmodul: `type_id` `""`, `name` `""`, `description` `""`, `settings` `{}`, `hull` = `{"id": "", "version": macro_version, "name": "", "category": "", "icon": "", "description": "", "sort_order": 0, "has_input", "outputs": [{"id", "label", "description": ""}, zusätzlich "data": true wie in der Hülle], "settings": []}`; `macro_version`, `latest_version`, `update_available`, `position`, `locked` und `counters` wie sonst.

**Graph speichern** (`save_graph(..., user: AuthUser | None = None)`, `user None` = intern ohne Prüfung): Eine Eingabe-Instanz ist *bestehend*, wenn ihre ID in der aktuellen Version steht und `type_id` leer ist oder deren `macro_id` entspricht; sonst *neu*.
- Bestehend mit Modul-Stufe unter `use`: `type_id`, `name`, `description` und `settings` kommen aus der gespeicherten Instanz, Eingabewerte dafür werden ignoriert. Ändert sich `macro_version`, gilt `settings = remap_settings(gespeicherte Einstellungen, Hülle der neuen Version)[0]`. Fehlt `macro_version`, bleibt die gespeicherte Version. Ohne Modul-Stufe und mit unbekannter Version → `403` „Keine Berechtigung für dieses Modul“.
- Neu: Modul-Stufe mindestens `use`, sonst `403` „Keine Berechtigung für dieses Modul“, auch bei unbekanntem Modul (Admins wie bisher `422` „Unbekanntes Modul: {type_id}“); archiviert wie bisher „Modul ist gelöscht: {type_id}“.
- Alle übrigen Prüfungen wie in §4.5.

**Aktivität** (`GET /workflows/{id}/modules/{module_id}/activity`): Blindmodul → `logs: []`, `logs_hidden: true`, sonst `logs_hidden: false`. Modul-Stufe unter `edit` → je Job `module_id` = Instanz-ID.

**Asset-Detail** (`GET /assets/{id}`): Laufzeitmodul → Instanz über `workflow_modules.instance_id` derselben Version → `macro_id` über `workflow_instances`, über alle Versionen des Workflows; ergibt das mehrere Module, gilt die niedrigste Modul-Stufe (keine zuunterst). Für Laufzeitmodule eines Blindmoduls: `current_module` und `timeline[].module_name` = „Nicht freigegebenes Modul“; `log`-Zeilen entfallen; `messages[].text` mit diesem `module_id` = „Meldung eines nicht freigegebenen Moduls“. Modul-Stufe unter `edit`: `timeline[].output_label` = Beschriftung des Modul-Ausgangs aus `exits` der neuesten Version mit diesem Laufzeitmodul (Beschriftung aus der Definition der zugehörigen Instanz-Version), ist der Baustein-Ausgang nicht in `exits` → `null`. Laufzeitmodule ohne `instance_id` und Meldungen ohne `module_id` bleiben unverändert.

**Asset-Listen** (`GET /assets`, Assets der Aktivität): `current_module` eines Blindmoduls (aktuelle Version) = „Nicht freigegebenes Modul“.

**Graph-Auswirkung** (`POST /workflows/{id}/graph/impact`, `edit`): Eingaben laufen vorher durch die Modulrechte wie beim Speichern; `removed_modules[].name` eines Blindmoduls = „Nicht freigegebenes Modul“.

**Modul-Liste** (`GET /macros`): Module ab `view`, je Eintrag `access` statt `can_edit`; `usage` zählt nur Workflows, die der Nutzer sehen darf. Die Palette zeigt Einträge ab `use`.

## 5.4 Datenbank: Migration `0013_access` (auf Basis `0012`)

| Tabelle | Spalten & Constraints |
|---|---|
| `object_shares` | `object_type TEXT NOT NULL` (`CHECK object_type IN ('workflow','macro')`), `object_id TEXT NOT NULL`, `user_id TEXT NULL` (FK `users.id` ON DELETE CASCADE), `access TEXT NOT NULL` (`CHECK access IN ('view','use','edit')`), `updated_at TIMESTAMPTZ NOT NULL DEFAULT now()`; eindeutiger Index `ux_object_shares_target` auf `(object_type, object_id, COALESCE(user_id, ''))`; Index `ix_object_shares_user_id` |
| `edit_locks` | `object_type TEXT NOT NULL` (CHECK wie oben), `object_id TEXT NOT NULL`, `user_id TEXT NOT NULL` (FK `users.id` ON DELETE CASCADE), `token_hash TEXT NOT NULL`, `expires_at TIMESTAMPTZ NOT NULL`, `created_at TIMESTAMPTZ NOT NULL DEFAULT now()`; PK `(object_type, object_id)` |
| `object_events` | `id BIGINT IDENTITY PK`, `object_type TEXT NOT NULL`, `object_id TEXT NOT NULL`, `ts TIMESTAMPTZ NOT NULL DEFAULT now()`, `actor_user_id TEXT NULL` (FK `users.id` ON DELETE SET NULL), `actor_name TEXT NOT NULL`, `text TEXT NOT NULL`; Index `ix_object_events_object` auf `(object_type, object_id, ts)` |
| `asset_history` | neu `module_id TEXT NULL` (Laufzeitmodul, ohne Fremdschlüssel) |

Datenübernahme: jede Zeile aus `workflow_shares` → `object_shares` (`object_type 'workflow'`, `access` `run` → `use`); danach wird `workflow_shares` entfernt. Jedes nicht archivierte Modul erhält eine Freigabe für Alle mit `use` (heutiges Verhalten bleibt). `object_shares` erhält die Live-Kanal-Trigger wie in `0010` (`marathon_notify_change()`), `edit_locks` und `object_events` nicht.

`downgrade`: `workflow_shares` wie in `0010` neu anlegen und aus `object_shares` (`workflow`, `user_id` nicht `NULL`, `use` → `run`) füllen; die drei Tabellen und `asset_history.module_id` entfernen.

Die Engine schreibt `asset_history.module_id` bei jeder Meldung mit Modulbezug (Laufzeit-ID des Moduls, an dem das Asset steht oder dessen Job die Meldung auslöst), sonst `NULL`.

## 5.5 Freigaben, Besitzer, Verlauf (`/api/v1/access/{object_type}/{object_id}`)

`object_type` im Pfad: `workflow` oder `macro`, sonst `404` „Unbekannter Objekttyp“. Archivierte Module → `404` „Modul nicht gefunden“. Die bisherigen Routen `/workflows/{id}/shares` und `/workflows/{id}/owner` entfallen.

- `GET …/shares` (`owner`) → `{"owner": {id, email, display_name} | null, "shares": [{"user_id": str | null, "email", "display_name", "access"}]}`; zuerst Alle (`email ""`, `display_name` „Alle“), dann Nutzer nach E-Mail.
- `PUT …/shares` (`owner`) `{"shares": [{"user_id": str | null, "access": "view" | "use" | "edit"}]}` ersetzt alle Freigaben; leere Liste = privat. `422` vor jeder Änderung: „Unbekannter Nutzer: {id}“ (auch Notfallkonto), „Der Besitzer kann nicht freigegeben werden“, „Nutzer doppelt: {id}“, „„Alle“ doppelt“, „Ungültige Freigabestufe: {access}“. Antwort wie `GET`.
- `PUT …/owner` (nur Admins) `{"user_id": str | null}`; `null` = nur Admin; unbekannt → `422` „Unbekannter Nutzer: {id}“; eine Freigabe des neuen Nutzer-Besitzers entfällt. Antwort wie `GET …/shares`.
- `GET …/events` (`owner`) → `{"events": [{"ts", "actor", "text"}]}`, neueste zuerst, höchstens 200.

**Eingriffe der Admins** (`object_events`, `actor_name` = Anzeigename, sonst E-Mail, Notfallkonto „Notfallzugang“): geschrieben, wenn ein Admin an einem Objekt handelt, dessen `owner_user_id` gesetzt und nicht er selbst ist, sowie immer bei Besitzerwechsel und beim Aufheben einer fremden Sperre. Texte:
- „Besitzer geändert: {alt} → {neu}“ (Anzeige wie „Besitzer“)
- „Freigaben geändert“
- „Bearbeitet“ (Metadaten, Graph, neue Modulversion)
- „Gelöscht“
- „Bearbeitungssperre von {name} aufgehoben“
- „Modul „{name}“ auf v{n} aktualisiert“ (Aktualisieren aus dem Builder)

Löschen eines Workflows entfernt seine Freigaben und Sperre; Verlaufseinträge bleiben.

## 5.6 Bearbeitungssperre

Konfiguration `config/marathon.toml`:

```toml
[edit_lock]
ttl_s = 120   # Bearbeitungssperre verfällt nach so vielen Sekunden ohne Lebenszeichen (30–3600)
```

`EditLockConfig(ttl_s: int = 120)` in `ServerConfig.edit_lock`; Prüffehler „[edit_lock] ttl_s in {datei} muss eine ganze Zahl zwischen 30 und 3600 sein“. Lebenszeichen alle `heartbeat_s = max(5, ttl_s // 4)` Sekunden.

- `POST …/lock` (`edit`), optional Header `X-Edit-Lock: <token>`: Hält der Token die Sperre → Verlängerung; ist keine oder nur eine abgelaufene Sperre da → neue Sperre mit neuem Token (32 Byte, gespeichert als SHA-256). Sonst `409` „Wird gerade bearbeitet von {name}“. Antwort `{"token", "expires_at", "heartbeat_s"}`. Jeder Browser-Tab hat eine eigene Sperre; ein zweiter Tab desselben Nutzers erhält ebenfalls `409`.
- `GET …/lock` (`view`) → `{"holder": {id, email, display_name} | null, "expires_at": … | null}` (nur nicht abgelaufene Sperren).
- `DELETE …/lock` mit Header `X-Edit-Lock` gibt die eigene Sperre frei (`204`, auch wenn sie nicht mehr besteht). `DELETE …/lock?force=true` (nur Admins) entfernt jede Sperre (`204`) und schreibt bei fremder Sperre den Verlaufseintrag.
- **Speichern verlangt die Sperre:** `PUT /workflows/{id}`, `PUT /workflows/{id}/graph` und `PUT /macros/{id}` brauchen den Header `X-Edit-Lock` mit dem Token der aktuellen Sperre (auch abgelaufen, solange sie niemand übernommen hat), sonst `409` „Bearbeitungssperre fehlt oder wurde aufgehoben. Bitte neu laden.“ Die Versionsprüfung (`base_version`) bleibt zusätzlich.
- Serverinterne Speicherungen (Aktualisieren aus dem Builder) brauchen keinen Token; eine nicht abgelaufene fremde Sperre überspringt den Workflow mit „Wird gerade bearbeitet von {name}“, bei `force` (nur Admins) wird sie vorher aufgehoben (Verlaufseintrag).

## 5.7 Modul-API (Änderungen zu §4.6)

- `GET /macros/{id}` (Definition) verlangt `edit`; `PUT /macros/{id}` verlangt `edit` und die Sperre.
- `POST /macros` → Besitz nach §5.1, privat.
- `DELETE /macros/{id}` (`owner`): archiviert immer; verwendende Workflows laufen in ihrer Version weiter. „Standardmodule können nicht gelöscht werden“ und „Modul wird in Workflows verwendet: …“ entfallen. Die Sperre des Moduls entfällt.
- `outdated_workflows`: Workflows mit Workflow-Stufe `owner` (Admins: alle), deren aktuelle Version eine ältere Version des Moduls verwendet.
- `POST /macros/{id}/update-workflows[?force=true]` verlangt Modul-Stufe `edit`; `force` nur für Admins (`403` „Nur für Admins“). Übersprungen zusätzlich „Wird gerade bearbeitet von {name}“.

## 5.8 Oberfläche

- **Stufen-Texte:** `view` „Ansicht“, `use` „Verwendung“, `edit` „Bearbeitung“, `owner` „Besitzer“. Eine zentrale Prüfung `has_access(access, minimum)` ersetzt alle Stufenlisten.
- **Teilen-Dialog** (eine Komponente für Workflows und Module, Titel „Teilen“): Admins sehen „Besitzer“ (Auswahl „Admin“ und alle Nutzer des Verzeichnisses); Schalter „Teilen“ (aus = privat, beim Speichern werden alle Freigaben entfernt); eingeschaltet die Zeile „Alle“ und je Nutzer (Filter „Nach E-Mail filtern“) die Auswahl „–“, „Zur Ansicht“, „Zur Verwendung“, „Zur Bearbeitung“; Abschnitt „Verlauf“ (Zeit, Wer, Text; leer „Keine Einträge“). Aufruf über „Teilen“ für Besitzer in der Workflow-Liste, der Modul-Liste und im Builder-Kopf.
- **Listen:** Spalte „Besitzer“ (Anzeige nach §5.1) und „Zugriff“ (Stufen-Text) in Workflows und Modulen; „Standard“ entfällt.
- **Workflow-Editor:** Palette ab `use`. Blindmodul: Knoten „Nicht freigegebenes Modul“ ohne Icon mit Hinweis „Dieses Modul ist für Dich nicht zur Ansicht freigegeben“; Seitenpanel nur Hinweis, Zähler und „Aktualisieren“. Modul-Stufe `view`: Name und Einstellungen nur lesbar, Hinweis „Einstellungen ändern verlangt die Freigabe zur Verwendung“. Entfernen eines Blindmoduls fragt „Dieses Modul ist für Dich nicht freigegeben. Nach dem Entfernen kannst Du es nicht wieder einfügen. Entfernen?“. „Im Builder öffnen“ ab `edit`. „Aktualisieren“ eines Blindmoduls setzt nur `macro_version` = `latest_version`; die Einstellungen ordnet der Server beim Speichern zu.
- **Sperre:** Wechsel in „Bearbeiten“, das Metadaten-Formular eines Workflows und der Builder holen die Sperre, senden Lebenszeichen und geben sie beim Verlassen frei. Bei `409` bleibt die Ansicht nur lesbar mit der Meldung „Wird gerade bearbeitet von {name}“; Admins erhalten „Sperre aufheben“ mit Rückfrage „Bearbeitungssperre von {name} aufheben? Nicht gespeicherte Änderungen gehen dort verloren.“ Schlägt eine Verlängerung oder ein Speichern mit der Sperr-Meldung fehl, wird die Ansicht nur lesbar und zeigt die Meldung.
- **Builder „Workflows aktualisieren“:** Übersprungene wie bisher; Admins erhalten bei gesperrten Workflows „Gesperrte trotzdem aktualisieren“ (`force=true`).

## 5.9 Abnahme

- Jede Rechteprüfung in API, Abfragen und Oberfläche nutzt nur §5.1–§5.2; `workflow_shares` und `can_edit_macro` gibt es nicht mehr.
- Ein Nutzer ohne Zugriff findet einen Workflow oder ein Modul nirgends, auch nicht in Zählern oder Namenslisten.
- Ein Blindmodul verhält sich im Workflow wie jedes Modul (gleiche Wege, Zähler, Fehlerausgang), verrät aber weder Name, Icon, Einstellungen noch Logs.
- Ein gelöschter Nutzer hinterlässt keine verwaisten Objekte; Admins sehen und ändern alles; jeder Eingriff in ein fremdes Objekt steht im Verlauf.
- Zwei Personen können ein Objekt nie gleichzeitig bearbeiten; nach dem Aufheben einer Sperre kann der bisherige Bearbeiter nicht mehr speichern.

---

# Teil 6: Release Presets – Gerüst (umgesetzt, Migration `0002_presets`, Worker-Protokoll unverändert)

Ein eigener Menüpunkt mit der Liste der Presets und dem Anlegen neuer Presets. Das Gerüst hat noch keinen Bezug zu Bausteinen; Bearbeiten, Löschen, Papierkorb und „Als Preset speichern“ in den Moduleinstellungen kommen mit dem Modul Transcode.

## 6.1 Modell

- Presets sind Objekte im Freigabesystem nach Teil 5, ohne Sonderregeln: `object_types = ("workflow", "macro", "preset")`, Tabelle `presets`.
- Besitz nach §5.1: Anlage durch einen Nutzer → `owner_user_id = user.id`, durch einen Admin → `NULL`; neue Presets sind privat. Nutzer gelöscht → `owner_user_id NULL`.
- Stufen nach §5.2: `view` = in der Liste sehen; `owner` = zusätzlich teilen und Verlauf sehen. `use` und `edit` sind wählbar, haben im Gerüst aber noch keine eigene Wirkung.
- Fehler: ohne Zugriff `404` „Preset nicht gefunden“; Stufe zu niedrig `403` „Keine Berechtigung für dieses Preset“. Die Texte für Workflow und Modul bleiben unverändert.

## 6.2 Datenbank: Migration `0002_presets` (auf Basis `0001`)

| Tabelle | Spalten & Constraints |
|---|---|
| `presets` | `id TEXT PK` (wie `macros.id`), `name TEXT NOT NULL`, `description TEXT NOT NULL DEFAULT ''`, `owner_user_id TEXT NULL` (FK `users.id` ON DELETE SET NULL), `created_at TIMESTAMPTZ NOT NULL DEFAULT now()`, `updated_at TIMESTAMPTZ NOT NULL DEFAULT now()` |
| `object_shares`, `edit_locks` | `ck_object_shares_object_type` und `ck_edit_locks_object_type` neu als `object_type = ANY (ARRAY['workflow','macro','preset'])` (`object_events` hat keinen solchen Constraint) |

`presets` erhält die Live-Kanal-Trigger (`marathon_live_presets_write`, `marathon_live_presets_update` wie in `0001`). `downgrade` entfernt `presets` samt aller Zeilen mit `object_type = 'preset'` und stellt die alten `CHECK`-Constraints wieder her.

## 6.3 API

- `GET /api/v1/presets` (angemeldet) → `{"presets": [{"id", "name", "description", "owner", "access", "updated_at"}]}` – nur Presets ab `view`, sortiert nach `name` (`casefold`). `owner` und `access` wie in `GET /macros`.
- `POST /api/v1/presets` (angemeldet) mit `{"name": str, "description": str = ""}` → `201` mit dem Eintrag wie in der Liste. `name` nach `strip()` 1–100 Zeichen („Name fehlt“, „Name ist zu lang (max. 100 Zeichen)“), `description` nach `strip()` höchstens 2000 Zeichen („Beschreibung ist zu lang (max. 2000 Zeichen)“) → sonst `422`. Namen müssen nicht eindeutig sein.
- Freigaben, Besitzer und Verlauf über `/api/v1/access/preset/{id}/…` wie in §5.5.

## 6.4 Oberfläche

- Seitenleiste: Eintrag „Presets“ direkt unter „Module“, Route `/presets`, Icon `presets` im Icon-Register (`SlidersHorizontal` aus `lucide-react`).
- Seite „Presets“: Kopf mit „Neues Preset“; Tabelle mit „Name“, „Beschreibung“, „Besitzer“, „Zugriff“ (Stufen-Text nach §5.8) und „Geändert“; ohne Einträge „Noch keine Presets“. Drei-Punkte-Menü mit „Teilen“ für Besitzer (Teilen-Dialog aus §5.8). Die Liste aktualisiert sich über den Live-Kanal (Tabellen `presets` und `object_shares`).
- „Neues Preset“ öffnet ein Seitenpanel mit „Name“ und „Beschreibung“, Schaltflächen „Anlegen“ und „Abbrechen“; Fehler der API stehen am Feld, die Eingaben bleiben erhalten.

## 6.5 Abnahme

- Ein angelegtes Preset steht sofort in der Liste, Besitzer nach §5.1, privat.
- Ein Nutzer ohne Freigabe findet ein Preset nirgends; mit „Zur Ansicht“ sieht er es in der Liste, „Teilen“ hat nur der Besitzer.
- Workflows und Module verhalten sich unverändert.

---

# Teil 7: Release Dev & Prod – Umgebungen und Updates (geplant, Migration `0003_packages`, Worker-Protokoll 3 mit optionalen Feldern)

Zwei getrennte Installationen: Dev zum Entwickeln und Testen mit dem eingebauten Worker, Prod für den Betrieb mit Worker-Clients. Prod läuft vorerst auf Windows; Linux und Pfadzuordnung folgen später. Neue oder geänderte Bausteine und der Worker-Client kommen als signierte Pakete aus Dev und wirken in Prod ohne Neustart; der Kern (Server, Oberfläche, Datenbank) kommt als Update-Paket aus Dev (siehe §7.9). Kommt der Release nach dem Rückbau des Modul-Builders (Fahrplan), heißt die Migration `0004_packages` (auf Basis `0003`), und `ensure_standard_macros` in §7.6 entfällt.

## 7.1 Konfiguration

- Neue optionale Datei `config/marathon.local.toml` (in `.gitignore`): Ihre Einträge überschreiben `config/marathon.toml` je Eintrag (Tabellen eine Ebene tief zusammengeführt). Fehlermeldungen nennen die Datei, aus der der Wert stammt. So bleibt `config/marathon.toml` bei `git pull` unverändert.
- Neue Einträge:

```toml
[instance]
role = "dev"          # "dev" = Entwicklung (nur eingebauter Worker), "prod" = Betrieb

[packages]
trusted_keys = []     # Öffentliche Schlüssel (Base64, Ed25519), deren Pakete dieser Server annimmt
```

- Prüffehler: „[instance] role in {datei} muss "dev" oder "prod" sein“, „[packages] trusted_keys in {datei}: ungültiger Schlüssel an Position {n}“.
- Standard ist `dev`: Eine Prod-Installation, die `role = "prod"` vergisst, zeigt sofort „Dev“ und nimmt keine Clients an.

## 7.2 Kennung und Anzeige

- Jede Installation erzeugt beim ersten Start `.data/instance.id` (UUID4 als Hex). Die Kennung steht nie in der Datenbank, damit eine kopierte Datenbank keine fremde Kennung übernimmt.
- `GET /api/v1/system` liefert zusätzlich `instance_role`.
- Mit `role = "dev"` zeigt die Seitenleiste unter dem Logo das Abzeichen „Dev“ (Warnfarbe aus dem Theme), der Browser-Titel beginnt mit „[Dev] “. Prod zeigt nichts zusätzlich.

## 7.3 Worker und Umgebung

- `POST /worker/register` und `POST /worker/poll` liefern zusätzlich `instance_id`.
- Der Worker-Client speichert bei der ersten erfolgreichen Anmeldung `server_instance_id` im lokalen Zustand. Meldet der Server später eine andere Kennung, nimmt der Client keine Jobs an, fragt nicht weiter ab, das Tray wird rot mit „Falscher Server – Client neu installieren“ und `client.log` erhält einen Eintrag. Ein Client ohne gespeicherte Kennung übernimmt die erste. Der Server-Worker prüft die Kennung nicht.
- Mit `role = "dev"`: Jede Anmeldung eines Worker-Clients (Einschreibung und `register` mit einer anderen ID als `server-worker`) → `403` „Dev-Server nimmt keine Worker-Clients an“. `GET /api/v1/client/download` → `404` „Im Dev-Server nicht verfügbar“; die Oberfläche zeigt „Client herunterladen“ nicht. Bereits eingetragene Worker bleiben in der Liste.

## 7.4 Pakete

- Datei `<kind>-<id>-<version>.mpkg` (ZIP) mit `manifest.json`, `manifest.sig` (Ed25519-Signatur über die exakten Bytes von `manifest.json`, Base64) und den Nutzdaten unter `payload/`.
- `manifest.json`: `{"format": 1, "kind": "module" | "client", "id", "version", "app_version", "created_at" (UTC, ISO 8601), "key_id" (erste 16 Hex-Zeichen von SHA-256 des öffentlichen Schlüssels), "files": [{"path", "size", "sha256"}]}`.
- **Modulpaket:** `id` = Modultyp-ID (`^[a-z0-9_]{1,64}$`), Nutzdaten = Inhalt von `marathon/modules/<id>/` (nur Ordner-Bausteine, ohne `__pycache__`), `version` = erste 12 Hex-Zeichen von SHA-256 über die sortierte Liste `path:sha256`.
- **Client-Paket:** `id = "worker-client"`, `version` = `app_version` (`X.Y.Z`), Nutzdaten = `MarathonWorker.exe`, gebaut für die öffentliche Adresse und das Stammzertifikat des Ziel-Servers.
- Abhängigkeit: `cryptography` (gepinnt) in `requirements/server.txt`; der Client braucht sie nicht.

### Pakete bauen (Dev)

| Befehl | Wirkung |
|---|---|
| `python build.py --package-key` | Öffentlichen Schlüssel ausgeben; legt `.data/signing/package_ed25519.pem` beim ersten Aufruf an |
| `python build.py --package-module <id>` | Modulpaket nach `.data/packages/out/` schreiben |
| `python build.py --package-client --public-url <https://…> --root-cert <datei>` | Client für diesen Server bauen und als Paket nach `.data/packages/out/` schreiben (nur Windows) |

Fehler: „Baustein nicht gefunden: {id}“, „Baustein {id} ist kein Ordner“, „Stammzertifikat nicht gefunden: {datei}“. Der private Schlüssel verlässt Dev nie.

### Pakete einspielen (Prod)

- Einstellungen → Abschnitt „Pakete“ (nur Admins): Liste mit „Art“ („Baustein“ / „Worker-Client“), „Name“, „Version“, „Aktiv“, „Eingespielt“ (Zeit, Wer); Schaltfläche „Paket einspielen“ (Datei-Auswahl); je inaktiver Version „Aktivieren“ mit Rückfrage.
- `POST /api/v1/packages` (nur Admins, Datei bis 500 MB), Prüfung in dieser Reihenfolge, jede mit `422` und ohne Änderung:
  1. ZIP und `manifest.json` lesbar und vollständig → sonst „Paket ist beschädigt“
  2. Signatur mit einem Schlüssel aus `trusted_keys` → sonst „Paket ist nicht von einem vertrauenswürdigen Dev-Server signiert“
  3. Jede Datei unter `payload/` mit Größe und SHA-256 laut Manifest, keine weiteren Dateien, keine absoluten Pfade, kein `..`, keine Verknüpfungen → sonst „Paket ist beschädigt: {path}“
  4. `app_version` mit gleicher Haupt- und Nebenversion wie der Server → sonst „Paket braucht Marathon {app_version}“
  5. Modul: `__init__.py` mit gültigem `MODULE` nach `build_catalog`, `MODULE["id"]` = `id`, lässt sich laden → sonst „Paket passt nicht zum Baustein: {id}“ bzw. „Paket lässt sich nicht laden: {fehler}“. Client: `version` neuer als die aktive → sonst „Version {version} ist nicht neuer als {aktiv}“
- Ist dieselbe Version schon eingespielt: `200` mit `{"changed": false}` ohne Änderung; sonst `201`.
- `POST /api/v1/packages/{kind}/{id}/{version}/activate` (nur Admins) macht eine eingespielte Version wieder aktiv (Rückfall); ohne diese Version `404` „Paket nicht gefunden“.
- Ablage: `.data/packages/<kind>/<id>/<version>/` (erst in einen `.part`-Ordner, dann umbenennen); Datenbank wie in §7.5. Je `kind` und `id` ist genau eine Version aktiv.

## 7.5 Datenbank: Migration `0003_packages` (auf Basis `0002`)

| Tabelle | Spalten & Constraints |
|---|---|
| `packages` | `kind TEXT NOT NULL` (`CHECK kind IN ('module','client')`), `package_id TEXT NOT NULL`, `version TEXT NOT NULL`, `app_version TEXT NOT NULL`, `key_id TEXT NOT NULL`, `active BOOLEAN NOT NULL`, `installed_at TIMESTAMPTZ NOT NULL DEFAULT now()`, `installed_by TEXT NULL` (FK `users.id` ON DELETE SET NULL); PK `(kind, package_id, version)`; eindeutiger Teilindex auf `(kind, package_id) WHERE active` |
| `workers` | neu `module_versions JSONB NOT NULL DEFAULT '{}'` |

`packages` erhält die Live-Kanal-Trigger. `downgrade` entfernt beides.

## 7.6 Bausteine aus Paketen

- Ein aktives Modulpaket wirkt wie der Baustein im Repo nach einem Neustart: Es ergänzt den Katalog oder ersetzt den eingebauten Baustein gleicher ID.
- Geladen wird über `importlib` unter dem eindeutigen Namen `marathon_packages.<id>_<version>`, sodass relative Importe im Paket funktionieren; `marathon.modules._job` und `marathon.modules._files` sind nutzbar. Ein Paket darf nur Python-Pakete verwenden, die Server und Client mitbringen.
- Nach dem Einspielen oder Aktivieren lädt der laufende Server den Katalog neu und führt `sync_module_types` und `ensure_standard_macros` in einer Transaktion aus; die Palette aktualisiert sich über den Live-Kanal. Server-Teile, die Bausteine selbst ausführen (Engine, Watchfolder), nutzen danach die aktive Version. Kein Neustart.

## 7.7 Worker und Pakete

- `GET /api/v1/worker/modules` (Worker-Token) → `{"modules": [{"id", "version", "files": [{"path", "size", "sha256"}]}]}` mit allen aktiven Modulpaketen; `GET /api/v1/worker/modules/{id}/{version}/files/{path}` liefert eine Datei.
- Worker-Client und Server-Worker gleichen beim Start und alle 60 s ab: Ablage `%LOCALAPPDATA%\MarathonWorker\modules\<id>\<version>\` bzw. `.data/server-worker/modules/<id>/<version>/`, SHA-256-Prüfung, `.part` und Umbenennen wie bei den Zusatzprogrammen. Eine nicht mehr aktive Version wird entfernt, sobald kein Job sie nutzt. Abgleich und Download laufen entkoppelt vom Job-Abruf, mit Zeitlimit und abbrechbar beim Stopp.
- `POST /worker/poll` sendet zusätzlich (optional) `capabilities` und `module_versions` (`{id: version}` der geladenen Pakete), sobald sie sich ändern; der Server übernimmt beide ohne erneute Anmeldung (eine erneute Anmeldung würde laufende Jobs abbrechen).
- Zuteilung: Für einen Modultyp mit aktivem Paket in Version V kommen nur Worker mit `module_versions[id] == V` in Frage; sonst wie bisher. Ein laufender Job endet in der Version, mit der er begonnen hat.
- Fähigkeiten: Ein neuer Modultyp erscheint in den gemeldeten Fähigkeiten; ein Admin trägt ihn wie bisher in die Rangliste ein.

## 7.8 Worker-Client aus Paketen

- Ein aktives Client-Paket ist der Download unter `/api/v1/client/download` und das Update-Angebot an alle Clients (`version`, `url`, `sha256`; die Client-Seite besteht seit Release Worker-Client & Steuerung). Ohne Client-Paket gilt wie bisher der Bau aus `.data/client`.

## 7.9 Kern-Update und Konsole

*Abgelöst (Martin, 03.12.2026): Der Kern kommt als Update-Paket aus Dev; ein Update-Helfer stoppt in Prod Server und Datenbank, installiert und startet neu. Die Einzelheiten klärt `docs/mission_log.md` (Release Dev & Prod), danach folgt hier der Vertrag.*

- Bisher: README-Abschnitt „Prod aktualisieren“ mit `git pull`, `python build.py` und `restart`. Jobs auf den Workern laufen während des Neustarts weiter (Teil 2).
- Konsole von `python run.py`: `help` oder `--help` gibt alle Befehle mit je einer Zeile Erklärung aus (`stop`, `restart`, `admin-code`, `test-dummy-code`, `help`). Eine unbekannte Eingabe gibt „Unbekannter Befehl: {eingabe} – „help“ zeigt alle Befehle“ aus.

## 7.10 Grenzen

- Kein automatischer Weg von Dev nach Prod; ein Admin spielt jedes Paket bewusst ein.
- Pakete werden nicht gelöscht, nur durch eine andere Version abgelöst.
- Braucht ein Baustein neue Python-Pakete, ist ein Kern-Update nötig; Fachprogramme kommen weiter als Zusatzprogramme.
- Linux-Betrieb (Dienst) und Pfadzuordnung folgen später.

## 7.11 Abnahme

- Dev und Prod beeinflussen sich nicht: eigene Kennung, Dev nimmt keine Clients an, ein Prod-Client arbeitet nie für einen anderen Server.
- Ein neuer oder geänderter Baustein aus Dev läuft in Prod ohne Neustart und ohne neuen Client; laufende Jobs bleiben ungestört.
- Ein verändertes, unsigniertes oder fremd signiertes Paket wird abgelehnt, ohne etwas zu ändern.
- Ein neuer Client aus Dev verteilt sich über das Auto-Update; ein Rückfall auf eine ältere Version ist möglich.
- Ein Kern-Update unterbricht laufende Jobs nicht.
