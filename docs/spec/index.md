# Marathon 2.0 – Architektur und Systemvertrag

Zentrale Spezifikation für Marathon 2.0. Bezeichner im Code sind englisch (`snake_case`); Nutzertexte sind deutsch und wörtlich wie in der Oberfläche.

Geplante Releases und offene Punkte stehen in [`docs/mission_log.md`](../mission_log.md), Prüfpläne für Martin in [`docs/approval.md`](../approval.md).

## 1.1 Ziel, Rahmen und Leitplanken

- Workflow-Engine als Webanwendung im lokalen Netz; ein Server liefert die Weboberfläche aus, steuert Workflows und hält die PostgreSQL-Datenbank.
- Worker-Rechner führen einen installierten Worker-Client aus, der ausschließlich ausgehende Verbindungen zum Server aufbaut.
- Die Oberfläche bietet einen Node-Editor im Browser. Der Kern bleibt schlank; neue Modultypen kommen unter `marathon/modules/` hinzu, ohne den Engine-Kern zu ändern.
- Dev läuft auf Windows 11; Prod auf Windows 11 oder x86_64-Linux mit systemd ([prod-installer.md](prod-installer.md)). Der Code ist plattformunabhängig.
- Nutzerkonten und Worker-Rechner sind getrennt. Nutzer erhalten über ihr Konto Zugriff auf Workflows; Worker authentifizieren sich als eigenständige Geräte mit einem individuellen Token.
- Fachlicher Dauerzustand liegt in PostgreSQL, nicht im Server-RAM. Zustandsänderung und Verlauf werden in derselben Transaktion gespeichert.
- Server, Worker und Oberfläche verwenden versionierte Schnittstellen unter `/api/v1/`; Schemaänderungen erfolgen über Alembic-Migrationen in `marathon/server/db/migrations/versions/`.
- Vorhandene Tools (Marathon 1, Searcher, Restorer, Transcoder, AQC, `TOOLBOX`, `ES-Search`, `ES-ARK-API` u. a.) sind nur Vorlagen. Marathon 2.0 übernimmt ihre Erkenntnisse und baut ihre Aufgaben als eigene Bausteine unter `marathon/modules/` neu; die Codebasis wird neu gedacht. Marathon 2.0 bindet keinen Code dieser Tools ein, hängt nicht von ihnen ab und muss ihre Ergebnisse nicht exakt nachbilden. Externe Systeme (EditShare, Veritone, EditShare ARK) bindet Marathon direkt über deren Schnittstellen an. Bis zur Inbetriebnahme laufen Marathon 1 und die Tools produktiv weiter; Marathon 2.0 schreibt nie in deren Felder, Dateien oder Aufträge (E31). (Martin)
- **F2** Bestand – kein Bestand aus Marathon 1; nichts darf den Stand von Marathon 1 überschreiben
- **E31** Bis zur Inbetriebnahme laufen schreibende Module für EditShare, Veritone und ARK nur gegen Testfelder oder bleiben ausgeschaltet.
- **E2** Metadaten – Schlüssel – `snake_case`: `clip_id`, `identifier`, `title`, `collection`, `veritone_id`, `masters`, `ffe_tafel`, `silence_expected`, `restore_master`
- Neue Abhängigkeiten kommen mit Kern und Worker-Client oder als Zusatzprogramm; neue Abhängigkeiten erfordern ein Kern-Update (siehe [Dev und Prod](dev-prod.md)).
- Konfiguration liegt in `config/marathon.toml` oder – für Oberflächeneinstellungen – in der Tabelle `settings`. Zugangsdaten gehören weder in den Code noch in `marathon.toml`.

## 1.2 Kernidee und Begriffe

Eine Liste von Assets durchläuft einen Workflow aus Modulen. Der Server erzeugt für die Verarbeitung eines Assets einen Job. Worker holen Jobs ab, verarbeiten sie und melden Fortschritt, Logs und Ergebnis. Der Status des Assets ändert sich entlang des Workflows bis zu dessen Ende.

- **Workflow:** Versionierte Definition aus Modulen und Verbindungen; jeder Workflow hat genau eine Asset-Liste.
- **Modultyp:** Katalogeintrag, der Eingänge, Ausgänge, Einstellungen und Ausführungsart beschreibt.
- **Modul:** Im Workflow platziertes Element eines Modultyps mit eigenen Einstellungen.
- **Ausgang:** Benannter Weg eines Moduls, beispielsweise Erfolg oder Fehler; Verbindungen führen zu einem Folgemodul.
- **Asset:** Eintrag einer Workflow-Liste mit Kennung, Name, Metadaten, Gesamt- und Schrittstatus, Position sowie Historie.
- **Job:** Arbeitsauftrag für ein Modul und ein oder mehrere Assets; erfasst Versuche, Fortschritt und Ergebnis je Asset.
- **Worker:** Rechner mit Worker-Laufzeit oder Worker-Client, gemeldeten Fähigkeiten (`capabilities`), konfigurierter Rangliste (`skills`), Status, Verbindungsstatus und Client-Version.
- **Historie:** Unveränderlich angehängte Einträge zu Statuswechseln sowie Fehler- und Erfolgsmeldungen.

Der Server entscheidet, der Worker führt aus. Ein Worker kennt keinen Workflow, sondern nur seine Jobs. Worker bauen ausschließlich ausgehende Verbindungen auf. Ein Asset ist für den Kern ein Listeneintrag mit Kennung, Name und frei belegbaren Metadaten; erst Module interpretieren den Inhalt.

## 1.3 Datenhaltung, Oberfläche, Installation und Aktualisierung

- PostgreSQL speichert den aktuellen Zustand und die zugehörigen Logs und Historieneinträge.
- Die Oberfläche verwendet ein Dark Theme, zentrale Farben und Statusfarben aus `ui/src/theme/` sowie lokal ausgelieferte JetBrains Mono. Die Hauptnavigation entspricht `ui/src/app/navigation.ts`: Unter „Übersicht“ stehen Dashboard, Workflows, Module, Assets und Reports; unter „System“ Worker, Papierkorb, Einstellungen und Nutzer. Papierkorb, Einstellungen und Nutzer sind nur für Admins sichtbar. Ein Workflow bietet Module und Assets; das Asset-Detail zeigt Kopfdaten, Metadaten, Zeitstrahl und Logs.
- `build.py` richtet die Laufzeitabhängigkeiten im Projektordner ein. Dazu gehören `.venv`, gepinnte Requirements, lokales PostgreSQL unter `.tools/postgres`, lokales Node.js unter `.tools/node` zum Bauen und die gebaute Oberfläche unter `marathon/server/static`. Zur Laufzeit wird nichts aus dem Internet nachgeladen.
- Als Architekturvorgabe für einen späteren Rollout besteht der Worker-Client aus einem kleinen Starter und einer austauschbaren Laufzeit. Vorgesehen sind versionierte Pakete, Prüfsummenprüfung, geordnetes Auslaufen laufender Jobs und Rückkehr zur vorherigen Version, falls die neue Laufzeit nicht startet.

## Bereiche und geltender Stand

| Bereich | Datei | Stand (umgesetzt/geplant) | Migration / Protokoll |
|---|---|---|---|
| Grundsätze und Kern | [index.md](index.md) | umgesetzt | — |
| Konfiguration | [config.md](config.md) | umgesetzt | — |
| Datenbank | [database.md](database.md) | umgesetzt, mit Export und Import; `0007` geplant | `0001_initial` bis `0007_release_b` |
| Engine | [engine.md](engine.md) | umgesetzt | `0001_initial` |
| Worker | [worker.md](worker.md) | umgesetzt | Worker-Protokoll 3 |
| Worker-Client | [worker-client.md](worker-client.md) | umgesetzt | Worker-Protokoll 3 |
| HTTPS | [https.md](https.md) | umgesetzt | keine Migration; Protokoll unverändert |
| Freigaben und Besitz | [access.md](access.md) | umgesetzt | `0001_initial` |
| Workflows | [workflows.md](workflows.md) | umgesetzt | `0001_initial` |
| Oberfläche | [ui.md](ui.md) | umgesetzt | — |
| UI-Regelwerk | [ui-rules.md](ui-rules.md) | gilt; Umsetzung im Release UI-Regelwerk; hat Vorrang vor ui.md bei Gestaltung, Knöpfen und Hauptmenüleisten | — |
| Presets, Varianten und Sperren | [presets.md](presets.md) | Release A umgesetzt, Release B umgesetzt; Release Profile & Presets geplant | `0002_presets`, `0006_release_a`, `0007_release_b` |
| Profile | [profiles.md](profiles.md) | geplant (Release Profile & Presets) | `0011_profiles` |
| Zugangsdaten für Dateiserver | [share-credentials.md](share-credentials.md) | geplant (Release Profile & Presets) | keine Migration; Worker-Protokoll 3 mit optionalem `credentials` |
| Brücke und Laufzeit | [runtime.md](runtime.md) | geplant (Release B) | Worker-Protokoll 3 mit optionalem `report`, `rate`, `rate_unit` |
| Fortschritt | [progress.md](progress.md) | geplant (Release B) | `0007_release_b`; Worker-Protokoll 3 mit optionalen Fortschrittsfeldern |
| Analyse | [analyse.md](analyse.md) | geplant (Release B) | `0007_release_b`, `0010_module_names` |
| Metadaten, Muster und Herkunft | [metadata.md](metadata.md) | umgesetzt | `0006_release_a`; Worker-Protokoll 3 mit optionalem `metadata` und `retry` |
| Transcode | [transcode.md](transcode.md) | umgesetzt | `0006_release_a` |
| Release Transcoder (Profile, Ausgänge, Pflichtfelder) | [transcoder.md](transcoder.md) | geplant; hat Vorrang vor transcode.md, profiles.md, presets.md und ui.md | keine Migration |
| Sammelpunkt und Löschen | [collect-delete.md](collect-delete.md) | umgesetzt | `0006_release_a` |
| Dev und Prod | [dev-prod.md](dev-prod.md) | umgesetzt | keine Migration; Worker-Protokoll 3 mit optionalem `client_update` |
| Prod-Installer | [prod-installer.md](prod-installer.md) | umgesetzt | keine Migration; Protokoll unverändert |
| Lokale Watchfolder und Rechnerwechsel | [local-watchfolder.md](local-watchfolder.md) | umgesetzt | `0003_local_worker`, `0005_local_paths`; Worker-Protokoll 3 mit optionalem `fs` und `scan` |
| Datei- und Ordner-Dialog | [file-dialog.md](file-dialog.md) | umgesetzt, mit Quelle „Dieser Rechner“ | keine Migration |
| Pfadzuordnung und Erreichbarkeit je Worker | [path-mapping.md](path-mapping.md) | geplant | `0009_worker_paths`; Worker-Protokoll 3 mit optionalem `platform` und `fs[].purpose` |
| Server-Backup | [backup.md](backup.md) | umgesetzt | keine Migration; Worker-Protokoll unverändert |
