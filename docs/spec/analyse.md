# Analyse

Release B, Teil B5 (R6). Vorlage: `PROGRESS-MAM/AQC` (Prüftools, Prüfplanlogik); Marathon baut die Prüfungen selbst nach, Ergebnisse dürfen von AQC abweichen ([index.md](index.md), 1.1). FFE-Tafel (`reference_frame`) und erwartete Stille folgen im Release Analyse des Marathon-Nachbaus.

## Baustein

- `id = "analyse"`, Name „Analyse“, Kategorie „Medien“, Icon `shield-check`, `execution = "worker"`, `has_input = True`, `sort_order = 75`. Dateien unter `marathon/modules/analyse/`: `__init__.py` (Deskriptor, Prüfung, `prepare_job_settings`, `run`), `plan.py` (Profile, Prüfplan, Bewertung; reine Funktionen), `media.py` (ffprobe, Dekodieren über ffmpeg-Pipe), je Prüftool eine Datei, `profiles/*.toml`. numpy ist erlaubt (Laufzeit und `.venv`).
- Beschreibung: „Prüft die Datei des Assets nach dem Prüfplan des Presets.“
- Ausgänge: `passed` „Bestanden“ („Alle Prüfungen bestanden“), `failed` „Nicht bestanden“ („Mindestens eine Prüfung nicht bestanden“, `fail_unconnected: true`), `error` „Fehler“ („Prüfung nach allen Versuchen nicht möglich“).

| Schlüssel | Label | Typ | Standard | Hilfe |
|---|---|---|---|---|
| `plan` | Prüfplan | `rows`, `row_id: true`, `add_label` „Prüfung hinzufügen“, Spalten `tool` „Prüftool“ (Auswahl `stream_specs`, `digital_silence`, `audible_sound`, `sound_quality`), `profile` „Profil“ (Auswahl der Analyse-Profile), `must_fail` „Muss scheitern“ (Auswahl `Nein`, `Ja`) | `[{"id": "r_video", "tool": "stream_specs", "profile": "video_1080p_10mbit", "must_fail": "Nein"}, {"id": "r_audio", "tool": "stream_specs", "profile": "audio_aac_stereo", "must_fail": "Nein"}, {"id": "r_silence", "tool": "digital_silence", "profile": "keine_stille", "must_fail": "Nein"}]` | „Alle Prüfungen laufen nacheinander; das Asset besteht, wenn jede Prüfung besteht“ |

Prüfung (`validate_settings`, Feldfehler wörtlich): 1–20 Einträge („1 bis 20 Prüfungen“); je Eintrag `id` nach `^[a-z0-9_]{1,40}$` und eindeutig („Prüfung {n}: Kennung ungültig“), `tool` bekannt („Prüfung {n}: Prüftool unbekannt: {tool}“), `profile` vorhanden („Prüfung {n}: Profil unbekannt: {profile}“) und für dieses Prüftool („Prüfung {n}: Profil passt nicht zum Prüftool“), `must_fail` `Nein` oder `Ja` („Prüfung {n}: Ungültige Auswahl“).

## Profile

TOML unter `profiles/` (bis zum Release „Oberfläche aufräumen & Profile“), Name = Dateiname ohne Endung, Pflichteintrag `tool`; übrige Einträge je Prüftool wie die Configs der Vorlage. Unbekannte oder fehlende Pflichteinträge: `ValueError` mit Profilname. Mitgeliefert:

| Profil | Prüftool | Werte |
|---|---|---|
| `video_1080p_10mbit` | `stream_specs` | `stream = "video"`, `width = 1920`, `height = 1080`, `scan = "progressive"`, `fps = [24, 25]`, `bitrate = { min = "9M", max = "11M" }`, `bitrate_source = "file"` |
| `video_1080p_5mbit` | `stream_specs` | wie oben, `bitrate = { min = "4.5M", max = "5.5M" }` |
| `video_1080p_1_5mbit_vbr` | `stream_specs` | wie oben, `bitrate = { min = "1M", max = "2M" }` |
| `audio_aac_stereo` | `stream_specs` | `stream = "audio"`, `codec = "aac"`, `bitrate = { min = "160k", max = "400k" }`, `channels = 2` |
| `keine_stille` | `digital_silence` | `threshold = "-60dB"`, `min_active = "1%"`, `window = "1s"` |
| `hoerbarer_ton` | `audible_sound` | `threshold = "-60dB"`, `min_dynamics = "6dB"`, `min_active = "10%"`, `window = "2s"` |
| `ton_qualitaet` | `sound_quality` | `threshold = "-60dB"`, `min_dynamics = "6dB"`, `window = "2s"`, `min_high = "-20dB"`, `max_loudness = "-22.5LUFS"`, `max_true_peak = "-1dBTP"` |

`prepare_job_settings` setzt `_profiles` für alle Profile des Plans ([runtime.md](runtime.md)); `run` liest nur `_profiles` (fehlt ein Profil: Ausgang `error` mit Log „Profil fehlt im Job: {name}“).

## Prüftools

Bedeutung der Einträge, gemessene Werte, Kriterien (`criterion`, `expected`, `actual`, optional `stream`, `channel`, `tc`) und `info`-Zeilen wie in der Vorlage (README-Abschnitte und Code von `stream_specs`, `digital_silence`, `audible_sound`, `sound_quality`, `_spectrum`, `_loudness`):

- `stream_specs`: Eigenschaften aller Streams eines Typs gegen das Profil (Codec, Größe, Abtastung, Bildrate, Bitrate aus Datei oder gemessen, Kanäle).
- `digital_silence`: Anteil der Fenster mit Pegel ≥ `threshold` je Kanal ≥ `min_active`.
- `audible_sound`: wie `digital_silence`, zusätzlich Mindestschwankung `min_dynamics` (Rauschen, Brummen, Dauerton zählen als stumm).
- `sound_quality`: dumpf (`min_high`), Lautheit nach EBU R128 (`max_loudness`), True Peak (`max_true_peak`).

`must_fail = Ja`: Ein bestandenes Ergebnis wird zu „nicht bestanden“ mit Kriterium `must_fail` (Soll „nicht bestanden“, Ist „bestanden“); ein nicht bestandenes wird zu „bestanden“, seine Kriterien stehen als `info` „erwartet nicht bestanden: …“.

## Ablauf je Asset

1. `ffprobe` und `ffmpeg` über `job.tool("ffmpeg")` (wie Transcode). Datei fehlt: `RuntimeError` „Datei nicht gefunden: {pfad}“.
2. Analyse: `ffprobe -v error -print_format json -show_format -show_streams <datei>`, Zeitlimit 60 s (Überschreitung: `RetryableError` „ffprobe antwortet nicht“). Endet ffprobe mit Fehler, ist das Asset „Nicht bestanden“ mit einer Berichtszeile Kriterium „lesbar“, Soll „ja“, Ist „{letzte Zeile}“; keine weiteren Prüfungen.
3. Prüfungen in Reihenfolge des Plans. Dekodieren über ffmpeg als Unterprozess mit Pipe; die Warteschleife prüft `job.stop` mindestens alle 0,5 s. Stopp: `terminate`, nach 5 s `kill`, `JobStopped`. Keine neuen Daten für 600 s: `kill`, `RetryableError` „ffmpeg reagiert nicht mehr“. ffmpeg-Exit-Code ≠ 0: `RetryableError` „Analyse fehlgeschlagen: {Prüftool}({Profil}): {letzte stderr-Zeile}“.
4. Fortschritt nach [progress.md](progress.md).
5. Ergebnis: alle bestanden → Ausgang `passed`, Log „Analyse bestanden: {n} Prüfungen“; sonst `failed`, Log „Analyse nicht bestanden: {Prüftool}({Profil}): {Kriterium} Soll {Soll} Ist {Ist}“ je Fehler (höchstens 20 Zeilen, danach „… und {k} weitere“). `ModuleResult.report` enthält den Bericht.
6. Kein Prozess, Thread oder temporäre Datei bleibt nach `run` zurück, auch bei Ausnahmen.

## Prüfbericht

- `ModuleResult` erhält das letzte Feld `report: Mapping[str, Any] | None = None`; Worker-Ergebnis `report` → `job_assets.report`.
- Form: `{"file", "duration", "passed": bool, "checks": [{"tool", "profile", "must_fail": bool, "status": "bestanden" | "nicht bestanden", "failures": [{"criterion", "expected", "actual", "stream", "channel", "tc"}], "info": [str]}]}`.
- `GET /api/v1/assets/{id}` liefert zusätzlich `reports`: `[{"job_id", "module_id", "module_name", "finished_at", "report"}]`, neueste zuerst.
- Asset-Detail: Abschnitt „Prüfberichte“; je Bericht Kopf „{Modulname} · {Zeit} · Bestanden/Nicht bestanden“ und eine Tabelle „Prüfung“ (`tool(profile)`), „Status“, „Kriterium“, „Soll“, „Ist“, „Stream“, „Kanal“, „TC“ (eine Zeile je Fehler; bestandene Prüfungen eine Zeile ohne Kriterium), darunter die `info`-Zeilen. Ohne Berichte entfällt der Abschnitt.

## Server-Worker

Analyse hängt sich beim ersten Katalogabgleich hinten an die Fähigkeiten des Server-Workers an ([config.md](config.md), „Engine und Server-Worker“).
