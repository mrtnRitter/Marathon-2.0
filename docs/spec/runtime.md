# Brücke und Laufzeit

Release B, Teil B0. Entscheidung „Weg 2“ (Martin): Der Worker-Client ist nur die Brücke; alles, was der Worker zur Ausführung eines Jobs braucht, kommt vom Server. Vorbild: FileFlows, Tdarr, Jenkins (Code kommt vom Server, läuft auf dem Rechner mit der Datei).

## Begriffe

- **Brücke:** `MarathonWorker.exe` bzw. beim Server-Worker `python -m marathon.worker`. Sie meldet sich an, pollt, bezieht Zusatzprogramme (Client-Tools), prüft Verfügbarkeit, listet Ordner und scannt Watchfolder (`fs_listing`), startet je Asset eines Jobs einen Modul-Host und meldet Fortschritt und Ergebnisse. Sie enthält keinen Baustein-Code (`marathon/modules/`).
- **Laufzeit:** das Zusatzprogramm `marathon-runtime` unter `.data/client-tools/marathon-runtime/`: eingebettetes CPython für Windows, die Bibliotheken aus `requirements/runtime.txt` (u. a. numpy) und der Code `marathon/__init__.py`, `marathon/common/`, `marathon/modules/`, `marathon/worker/__init__.py`, `marathon/worker/module_host.py`. Es wird wie jedes Zusatzprogramm über die Client-Tools verteilt.
- **Modul-Host:** `python -m marathon.worker.module_host`, ein eigener Prozess je Asset eines Jobs, der genau einen Baustein ausführt.

## Modul-Host

Befehl je Asset:

- Worker-Client: `<laufzeit>/python/python.exe -m marathon.worker.module_host` (Suchpfade über die `._pth`-Datei der eingebetteten Python, ohne Umgebungsvariablen und ohne Nutzer-Site-Packages).
- Server-Worker: `sys.executable -m marathon.worker.module_host` aus `.venv` (dort liegen Code und `requirements/server.txt`, das ab Release B numpy enthält).

Protokoll (UTF-8, eine JSON-Zeile je Nachricht, LF):

- stdin, erste Zeile: `{"type_id", "asset_path", "settings", "metadata"}`.
- Zusatzprogramme: `job.tool(name)` schreibt `{"tool": name}` nach stdout und wartet höchstens 30 s auf die Antwort der Brücke auf stdin: `{"tool": name, "path": absoluter_ordner}` oder `{"tool": name, "error": text}`. Fehler, Zeitüberschreitung oder Stopp: `ToolMissing` mit dem Text bzw. „Zusatzprogramm fehlt: {name}“. Die Brücke beantwortet die Anfrage mit ihrem bisherigen `tool_path(name)`.
- stdin, sonst: `{"stop": true}` setzt `job.stop`. stdin-Ende gilt ebenfalls als Stopp.
- stdout: `{"progress": {"done", "rate", "unit", "eta_s"}}` höchstens einmal je Sekunde (der Host verdichtet häufigere Meldungen auf die letzte), dann genau eine Zeile `{"result": <Ergebnis wie im Worker-Protokoll ohne worker_id>}`; danach Ende mit Exit-Code 0. Andere Ausgaben der Bausteine gehen nach stderr.
- `--catalog` statt der Job-Zeile: eine Zeile `{"version": app_version, "capabilities": [...]}` (alle Katalogtypen mit `execution == "worker"`), Exit-Code 0.

Ergebnisregeln im Host wie bisher in `WorkerRuntime._job_result`: `JobStopped` → `outcome = "cancelled"`, `RetryableError` → `error` mit `retry: true`, andere Ausnahme → `error`, kein `ModuleResult` → „Modul lieferte kein ModuleResult“, unbekannter Typ → „Modultyp unbekannt: {type_id}“. Zusätzlich im Ergebnis: `report` (aus `ModuleResult.report`, falls gesetzt) sowie `rate` und `rate_unit` der letzten Fortschrittsmeldung mit Tempo (falls vorhanden).

Brücke je Asset (ersetzt den direkten Aufruf `module.run`):

- Startet den Host, schreibt die Job-Zeile, liest stdout in einem Thread, stderr in eine temporäre Datei.
- Stopp des Jobs: `{"stop": true}` senden; endet der Host nicht binnen 10 s, Prozessbaum beenden (`terminate`, nach 5 s `kill`, unter Windows einschließlich der Kindprozesse) → `outcome = "cancelled"`.
- Host endet ohne Ergebniszeile oder mit ungültiger Zeile: `error` „Modul-Host beendet ohne Ergebnis: {letzte stderr-Zeile oder Exit-Code}“ mit `retry: true`.
- Host startet nicht (Laufzeit fehlt oder Datei nicht ausführbar): `error` „Laufzeit nicht verfügbar: {Grund}“ mit `retry: true`.
- Kein Prozess, Thread oder temporäre Datei bleibt nach dem Asset zurück, auch bei Ausnahmen und Stopp. Brücken-Ende (Beenden, Update) stoppt alle Hosts wie ein Job-Stopp.

## Fähigkeiten und Laufzeit-Stand

- Die Brücke ermittelt ihre `capabilities` über `module_host --catalog` (Zeitlimit 30 s) und hängt `watchfolder` an, das die Brücke selbst ausführt. Ohne Laufzeit oder bei Fehler: nur `["watchfolder"]`, Tray-Status „Laufzeit fehlt“.
- Nach jeder Tool-Synchronisierung, die `marathon-runtime` geändert hat, ermittelt die Brücke die Fähigkeiten neu und meldet sie mit der nächsten Anmeldung (`register`).
- Ein neuer Stand von `marathon-runtime` wird erst aktiv, wenn kein Modul-Host läuft; der bisherige Stand bleibt bis dahin erhalten und wird erst danach entfernt (gilt für alle Zusatzprogramme, damit keine laufende Datei ersetzt wird).
- Ablauf der Aktivierung in der Brücke: Der Abgleich legt neue Stände bereit, ohne sie zu aktivieren. Liegt ein bereitgelegter Stand vor, meldet die Brücke sich als nicht verfügbar (Grund im Tray: „Zusatzprogramme werden aktualisiert“), wartet, bis der Server das bestätigt, kein Asset mehr läuft und alle Ergebnisse gesendet sind, beendet dann ihre Laufzeit-Schleife, aktiviert alle bereitgelegten Stände, entfernt die alten und startet die Schleife neu; die nächste Anmeldung meldet die neu ermittelten Fähigkeiten. Ein Beenden der Brücke während des Wartens bricht die Aktivierung ab; die bereitgelegten Stände bleiben für den nächsten Start.

## Bau der Laufzeit

- `build.py` baut `marathon-runtime` immer zusammen mit dem Worker-Client (`--client`, `--update-package` mit Worker-Client für Prod, Windows-Prod-Rückfall) und nur unter Windows: eingebettetes CPython `python-<X.Y.Z>-embed-amd64.zip` von `https://www.python.org/ftp/python/<X.Y.Z>/` mit `X.Y.Z` = Version des bauenden Python (zwischengespeichert unter `.tools/python-embed/`), die Wheels aus `requirements/runtime.txt` (`pip install --target … --only-binary=:all:` für `win_amd64` und diese Python-Version), der Code wie oben, `runtime.json` mit `{"version": app_version}`.
- Ziel bei `--client`: `.data/client-tools/marathon-runtime/` (Austausch über einen Nachbarordner und Umbenennen, nie halb geschrieben). Jedes Umbenennen beim Austausch versucht `build.py` bis zu 5-mal mit wachsender Pause (0,1 s, 0,2 s, 0,4 s, 0,8 s), etwa wenn Virenscanner oder Synchronisierung Dateien kurz offen halten; scheitert der letzte Versuch, bleibt der bisherige Stand erhalten und der Fehler wird gemeldet. Fehlt danach der Zielordner und liegt eine Sicherung `.<name>.old-*` daneben, holt der nächste Lauf die neueste Sicherung zurück, bevor er Reste aufräumt. Im Update-Paket: `payload/client-tools/marathon-runtime/`; `--update-finish` übernimmt den Ordner auf dieselbe Weise nach `.data/client-tools/marathon-runtime/`, wenn `runtime.json` die Version des Pakets trägt, sonst Fehler „Laufzeit im Update-Paket ist beschädigt“ (Update wird zurückgerollt).
- Die Client-Exe enthält `marathon/modules` nicht mehr (`--collect-submodules marathon.modules` entfällt).

## Einstellungen für den Job (Server)

- Ein Worker-Baustein kann auf Modulebene `prepare_job_settings(settings: Mapping[str, Any]) -> dict[str, Any]` anbieten. Der Server ruft sie beim Anlegen eines Worker-Jobs auf und speichert das Ergebnis als `jobs.settings`; der Worker erhält diese Einstellungen.
- Transcode und Analyse setzen damit den reservierten Schlüssel `_profiles = {profilname: profilwerte}` für alle in den Einstellungen benutzten Profile; der Worker liest keine Profildateien. Eine Ausnahme beim Aufbereiten beendet das Asset als fehlgeschlagen mit „Einstellungen für den Job ungültig: {Fehler}“.
