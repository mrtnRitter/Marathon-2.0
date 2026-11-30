# To-do Marathon 2.0 – Repo für Agenten

Herkunft: Auswertung des Chats „Release Freigaben & Besitz“ (27.11.2026), Repo-Stand `192b8e6`.

## Erkenntnisse

- `build.py` macht immer alle Schritte: venv, Node, PostgreSQL, Caddy, Datenordner, `npm ci`, UI-Build, Worker-Client. Jeder Co-Agent verliert dabei Minuten. `.tools/` und `ui/node_modules` sind ignoriert und fehlen deshalb im Snapshot.
- Tests:
  - 91 Python-Testdateien mit 1049 Testfunktionen. Im letzten Integrationslauf waren es mit Parametrisierung 1296 passed und 1 skipped, dazu 135 UI-Tests.
  - Rund 466 Tests nutzen Datenbank oder API-Client. `db_engine` legt je Test eine neue Datenbank an und migriert 0001 → 0013.
  - Die Suite passte nicht in 170 s; es brauchte drei Reviewer.
- `docs/spec.md` hat 1177 Zeilen, CRLF und abgelöste Teile zwischen geltenden. Der Status von Teil 4 („in Umsetzung“) ist veraltet.
- Große Dateien: `engine/jobs.py` 970, `db/workflow_writes.py` 643, `client/app.py` 564, `worker/runtime.py` 517 und `WorkflowCanvas.tsx` 491 Zeilen. Dazu die Testdateien `test_db_migrations.py` (1256), `test_run.py` (1167) und `test_api_workflows.py` (1062).
- Querschnittsänderungen treffen viele Testdateien: Der Sperr-Token brauchte ein eigenes Paket über fünf Testdateien, und `test_run.py` fiel erst in der Integration auf.

## 1. AGENTS.md (Priorität 1)

- [ ] `AGENTS.md` im Repo-Wurzelordner anlegen:
  - Zweck und Ordnerkarte: Server, Engine, Worker, Client, UI, Migrationen, Tests
  - Setup in einem Befehl (siehe 2)
  - Tests: Python-Befehle, UI-Tests (Node ≥ 23.6, sonst `--experimental-strip-types`), Typecheck; jeder Befehl unter 170 s, Gruppenbefehl für die Gesamtsuite
  - Konventionen:
    - Abschnitte IMPORTS/CONFIG/FUNC/MAIN/EXEC
    - snake_case, Bezeichner englisch, Texte in der Oberfläche deutsch mit „Du“
    - Kommentare kurz, englisch, nur wo nötig
    - LF
  - Testkarte: Bereich → Testdateien
  - Dokumente: `docs/mission_log.md` ist der Fahrplan, `docs/spec/` der Vertrag
  - Grenzen: keine echten Zugangsdaten, keine Zugriffe nach außen außer den Setup-Downloads
- [ ] `.gitattributes` mit `* text=auto eol=lf`, Zeilenenden einmal vereinheitlichen
- [ ] Pflege durch den Doku-Mini bei jeder Änderung an Setup, Tests oder Struktur

## 2. Build im Testmodus

- [ ] `python build.py --test`: nur venv, Node, PostgreSQL und `npm ci`. Ohne Caddy, Datenordner, UI-Build und Worker-Client (die Tests starten ihren eigenen PostgreSQL-Server).
- [ ] Den Worker-Client nur bauen, wenn sich seine Quellen geändert haben (Stempel über `marathon/client` und `requirements/client`), auch im normalen Build.
- [ ] Am Ende von `--test` die Testbefehle ausgeben.

## 3. Datenbank auf den heutigen Stand

- [ ] Die Migrationen 0001–0013 zu einer Basis zusammenfassen, die direkt das heutige Schema anlegt. Neue Migrationen bauen darauf auf.
- [ ] **Offene Entscheidung für Martin:** Gibt es Installationen mit einem Stand vor 0013? Falls ja, braucht es einen Upgrade-Weg: z. B. zuerst mit dem alten Stand auf 0013 aktualisieren, danach auf die Basis wechseln.
- [ ] Tests: eine Vorlage-Datenbank einmal je Testsitzung migrieren, je Test `CREATE DATABASE … TEMPLATE …`.
- [ ] `pytest-xdist` (`-n auto`). Jeder Test hat schon eine eigene Datenbank, und jeder Prozess startet seinen eigenen Server.
- [ ] Ziel: die Gesamtsuite in einem Befehl unter 170 s. Den Gewinn nach der Umstellung messen.

## 4. Tests aufräumen

Grundsatz: Tests sichern den **Vertrag und behobene Fehler**, nicht die Entstehungsgeschichte. Dass etwas „längst funktioniert“, ist allein kein Grund zum Löschen: Ein Test schützt vor dem Rückfall bei späteren Änderungen. So fing `test_run.py` in diesem Release eine Lücke ab. Gelöscht oder zusammengelegt werden:
- Tests abgelöster Verträge
- Duplikate: dieselbe Regel mehrfach über verschiedene Wege geprüft
- Tests auf Implementierungsdetails statt auf Verhalten
- Migrationstests der alten Kette (nach 3)
- übermäßige Parametrisierung

Vorgehen:
- [ ] Inventar (Test-Mini, Scout-Mini): je Datei Vertragsabschnitt oder Mission-Log-Punkt, Laufzeit (`--durations`), Duplikate
- [ ] Vorschlagsliste behalten / zusammenlegen / löschen mit Begründung; die Entscheidung trifft der Hauptagent, bei Zweifeln Martin
- [ ] In Paketen umsetzen und die Testkarte in `AGENTS.md` nachziehen
- [ ] Große Testdateien nach Themen teilen
- [ ] Gemeinsame Fixtures, z. B. Client mit Sperr-Token und Fabrik für Nutzer, Admin und Freigaben, damit eine API-Änderung nur eine Stelle betrifft
- [ ] Regel künftig: ein neuer Test nur je Vertragspunkt oder behobenem Fehler; jeder Bericht nennt, wie sich die Zahl der Tests ändert

## 5. Spec und Mission-Log (Dokumente des Hauptagenten)

- [ ] `docs/spec.md` aufteilen in `docs/spec/`:
  - `index.md`: Grundsätze, Begriffe, Status je Bereich, Verweise
  - je Bereich der **geltende** Vertrag, z. B. Engine, Worker-Protokoll, Worker-Client, HTTPS, Module und Builder, Freigaben und Besitz, Oberfläche
  - Abgelöstes streichen; die Historie liegt in Git
- [ ] Alles LF, Status-Zeilen auf den tatsächlichen Stand bringen (Teil 4)
- [ ] Mission-Log bleibt der Fahrplan (geplante Releases, Abnahmen, freie Ideen) und verweist auf die Spec-Dateien
- [ ] Briefings hängen nur die Spec-Datei des betroffenen Bereichs an

## 6. Große Dateien aufteilen

Regel (für den anderen Thread):

> Muss ein Paket eine sehr große Datei ändern (Richtwert über 400 Zeilen), schneidet der Hauptagent davor ein eigenes kleines Paket „Datei aufteilen“. Darin wandert der Code nach Aufgaben in mehrere Module, **ohne Verhalten zu ändern**. Die alte Datei bleibt als dünne Sammelstelle, die die Funktionen weiterreicht, damit andere Importe unverändert bleiben. Die bestehenden Tests müssen ohne Änderung grün bleiben. Erst danach folgt die fachliche Änderung. Aufgeteilt wird nur die Datei, die gerade gebraucht wird, kein Umbau aller großen Dateien auf Vorrat.

Beispiele:
- `engine/jobs.py`:
  - Jobs anlegen (`create_batch_job`, `create_job`, `create_engine_job`)
  - Ergebnisse übernehmen (`apply_asset_result`, `apply_job_result`, Abschluss)
  - Abbrechen und Unterbrechen (`interrupt_job`, `cancel_job`, `drop_unstarted_job`, `request_pause`)
  - Graph-Änderungen (`remove_missing_modules`, `graph_impact`)
- `db/workflow_writes.py`:
  - Workflow-Daten (anlegen, duplizieren, ändern, löschen, aktiv, Name, Zeitplan)
  - Graph (prüfen, `resolve_graph`, `apply_module_rights`, `save_graph`)
- `WorkflowCanvas.tsx`: Modus und Sperre, Editor, Aktionen

Nutzen:
- Worker lesen weniger.
- Zwei Worker können parallel an verschiedenen Teilen arbeiten.
- Die Diffs werden kleiner, die Prüfung schneller.

## Reihenfolge

1. `AGENTS.md` und `.gitattributes`
2. `build.py --test` und Client nur bei Änderung
3. Datenbank-Basis, Vorlage-Datenbank, `xdist` (nach Martins Entscheidung zu älteren Installationen)
4. Test-Inventar, danach aufräumen
5. Spec aufteilen
6. Laufend: große Dateien bei Bedarf aufteilen
