# Analyse

Release B, Teil B5 (R6). Vorlage: `PROGRESS-MAM/AQC` (Prüftools, Prüfplanlogik); Marathon baut die Prüfungen selbst nach, Ergebnisse dürfen von AQC abweichen ([index.md](index.md), 1.1). FFE-Tafel (`reference_frame`) und erwartete Stille folgen im Release Analyse des Marathon-Nachbaus.

## Zielvertrag für den nächsten Release Analyse

Dieser Abschnitt beschreibt den geplanten Zielstand und ersetzt bei der Umsetzung die nachfolgende Beschreibung des bisherigen Prüfmoduls. Keine Übernahme alter Analyse-Ausgänge, Prüfpläne oder Berichtsformate erforderlich; der Release verarbeitet neue Assets.

- Ein Messplan nutzt die vorhandene Preset- und Profilverwaltung. Profile legen Messumfang und Verfahren fest, keine Sollanforderungen. Die Ausgänge sind „Gemessen“ und „Fehler“; keine Ausgänge je Profil, keine automatische Auswahl eines Transcode-Profils. Das sichtbare Fragezeichen bleibt vorerst.
- Befunde stehen direkt in `assets.metadata.analysis`, nicht in einem Freitextfeld und nicht nur im Job-Bericht. Der Messbericht im Asset-Detail ist eine Ansicht derselben Befunde. Ein nachfolgendes Modul bekommt die Daten über die vorhandenen Asset-Metadaten im Job. Der Server übernimmt Befunde vor der Weiterleitung, gemeinsam mit dem erfolgreichen Modulergebnis.
- Die Metadaten erhalten **nur für diesen reservierten Bereich** verschachtelte, serverseitig validierte Daten. Der allgemeine Schreibvertrag für beliebige Schlüssel bleibt unverändert ([metadata.md](metadata.md)). Analyse befüllt nur fehlende Befundfelder der aktuellen Datei; sie überschreibt weder vorhandene Befunde noch sonstige Asset-Metadaten. Keine Zeichenkette mit eingebettetem JSON. Fehlende Werte werden nicht als `0`, `false` oder Stille ausgegeben.
- Audio als Beispiel: `analysis.audio.tracks` ist eine Liste mit einem eigenen Objekt je Audiospur. Jedes Objekt trägt die explizite nullbasierte Audiospur-Kennung `track_index` (nicht den Index des Gesamtstreams). Beispiel für die zweite Audiospur: `track_index: 1`, `peak_dbfs: -58.2`. Einzelne Kanäle sind separat referenzierbar. Ein optionaler messmethodischer Befund wie `audible` ist ein eigenes Bool-Feld, kein Sollurteil; `peak_dbfs` allein entscheidet nicht über Hörbarkeit. Die UI zählt Spuren ab 1. Messdaten für Video und FFE analog nach Messart gruppieren; Einheiten stehen im Feldnamen oder im typisierten Messobjekt.
- Befunde gelten für die gemessene Datei. Ein neu erzeugtes Asset übernimmt `analysis` nicht implizit. Ändert ein Modul die zugrunde liegende Mediendatei eines bestehenden Assets, darf dessen alter Befund nicht weiter als aktuell lesbar bleiben. Die Modulfehler „unlesbar“ oder „Messung abgebrochen“ sind keine fachlichen Ablehnungen.

## Baustein

- `id = "analyse"`, Name „Analyse“, Kategorie „Medien“, Icon `shield-check`, `execution = "worker"`, `has_input = True`, `sort_order = 75`. Dateien unter `marathon/modules/analyse/`: `__init__.py` (Deskriptor, Prüfung, `prepare_job_settings`, `run`), `plan.py` (Profile, Prüfplan, Bewertung; reine Funktionen), `media.py` (ffprobe, Dekodieren über ffmpeg-Pipe), je Prüftool eine Datei. numpy ist erlaubt (Laufzeit und `.venv`).
- Beschreibung: „Prüft die Datei des Assets nach dem Prüfplan des Presets.“
- Ausgänge: `passed` „Bestanden“ („Alle Prüfungen bestanden“), `failed` „Nicht bestanden“ („Mindestens eine Prüfung nicht bestanden“, `fail_unconnected: true`), `error` „Fehler“ („Prüfung nach allen Versuchen nicht möglich“).

| Schlüssel | Label | Typ | Standard | Hilfe |
|---|---|---|---|---|
| `plan` | Prüfplan | `rows`, `row_id: true`, `add_label` „Prüfung hinzufügen“, Spalten `tool` „Prüftool“ (Auswahl `stream_specs`, `digital_silence`, `audible_sound`, `sound_quality`), `profile` „Profil“ (Typ `profile`, Profilart aus `tool`), `must_fail` „Muss scheitern“ (Auswahl `Nein`, `Ja`) | `[{"id": "r_video", "tool": "stream_specs", "profile": "video_1080p_10mbit", "must_fail": "Nein"}, {"id": "r_audio", "tool": "stream_specs", "profile": "audio_aac_stereo", "must_fail": "Nein"}, {"id": "r_silence", "tool": "digital_silence", "profile": "keine_stille", "must_fail": "Nein"}]` | „Alle Prüfungen laufen nacheinander; das Asset besteht, wenn jede Prüfung besteht“ |

Prüfung (`validate_settings`, Feldfehler wörtlich): 1–20 Einträge („1 bis 20 Prüfungen“); je Eintrag `id` nach `^[a-z0-9_]{1,40}$` und eindeutig („Prüfung {n}: Kennung ungültig“), `tool` bekannt („Prüfung {n}: Prüftool unbekannt: {tool}“), `profile` als Verweis vorhanden („Prüfung {n}: Profil fehlt“; Existenz und Prüftool über `validate_profile_refs`, [profiles.md](profiles.md)), `must_fail` `Nein` oder `Ja` („Prüfung {n}: Ungültige Auswahl“).

## Profile

Ab Release Profile & Presets in der Datenbank ([profiles.md](profiles.md)); `profiles/*.toml` entfällt. Je Prüftool eine Profilart (`kind` = Prüftool, `values.tool` = Prüftool, setzt der Server), Labels „Stream-Eigenschaften“, „Digitale Stille“, „Hörbarer Ton“, „Tonqualität“. Maske (`fields`) = die bisher erlaubten Einträge je Prüftool aus `load_profile`, Pflicht wie dort:

- `stream_specs`: `stream` (Auswahl `video`, `audio`, Pflicht), `bitrate_source` (Auswahl `file`, `measured`, Standard `file`), optional `codec`, `codec_name`, `width`, `height` (Zahl), `scan` (Auswahl `progressive`, `interlaced`), `field_order`, `fps` (Text, Komma-Liste von Zahlen → Liste), `avg_frame_rate`, `r_frame_rate`, `bitrate.min`, `bitrate.max` (Text wie Bitraten), `sample_rate`, `channels` (Zahl), `channel_layout`; mindestens ein Kriterium („Keine Kriterien angegeben“).
- `digital_silence`: `threshold` (Standard `-60dB`), `min_active` (`1%`), optional `window` (`1s`).
- `audible_sound`: `threshold` (`-60dB`), `min_dynamics` (`6dB`), `min_active` (`10%`), `window` (`2s`).
- `sound_quality`: `threshold` (`-60dB`), `min_dynamics` (`6dB`), `window` (`2s`), `min_high` (`-20dB`), `max_loudness` (`-22.5LUFS`), `max_true_peak` (`-1dBTP`).

Standard `plan` ab Release Profile & Presets: `[{"id": "r_video", "tool": "stream_specs", "profile": null, "must_fail": "Nein"}]`. `prepare_job_settings` prüft die Einstellungen; `_profiles` setzt der Server; `run` liest nur `_profiles` (fehlt ein Profil: Ausgang `error` mit Log „Profil fehlt im Job: {id}“). Log und Bericht nennen den Profilnamen.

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
