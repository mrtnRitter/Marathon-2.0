# Releasevertrag – Asset-Aufbewahrung & Modul Analyse

Dieser Vertrag gilt für den laufenden Release. Bestehende Spezifikationen unter `docs/spec/` gelten weiter, soweit dieser Vertrag sie nicht ausdrücklich ändert. Keine Migration alter Analyse-Profile oder Analyse-Workflows.

## 1. Asset-Aufbewahrung im Workflow

- Keine Radiobuttons und keine Vorauswahl mit festen Optionen (wie „3 Monate (Standard)“).
- Layout analog zu „Zeitgesteuert starten“ in den Workflow-Eigenschaften:
  - Checkbox **„Assets aufbewahren“** (`enabled: bool`, beim Anlegen eines neuen Workflows standardmäßig nicht gewählt).
  - **Checkbox nicht gewählt (`enabled = false`, `unit = null`, `value = null`):** Abgeschlossene Assets (`done`, `failed`, `cancelled` mit `retention_finished_at` und ohne offene Jobs oder aktive Kind-Assets) werden im nächsten Bereinigungslauf sofort automatisch entfernt.
  - **Checkbox gewählt (`enabled = true`):** Darunter erscheint die Zeile **„Dauer“** mit einem Zahleneingabefeld samt Schaltflächen zum Verringern/Erhöhen (`−` / `+` über `Button`) und dahinter einem Dropdown mit den Optionen **„Tage“** (`days`), **„Wochen“** (`weeks`), **„Monate“** (`months`) und **„Unbegrenzt“** (`unlimited`).
  - Beim Aktivieren der Checkbox ist keine Zahl vorausgewählt (Zahlenfeld leer, Einheit `Tage`; Speichern bleibt gesperrt, bis eine Zahl `1–9999` eingetragen oder `Unbegrenzt` gewählt wird).
  - Im Zahlenfeld sind maximal **4 Ziffern** erlaubt, zulässiger Wertebereich **1 bis 9999** (ganze Zahlen).
  - **Option „Unbegrenzt“ (`unit = "unlimited"`, `value = null`):** Deaktiviert das Zahlenfeld samt `−`/`+`-Schaltflächen und leert seinen Inhalt vollständig (leeres Feld, niemals `0`). Assets werden nie automatisch entfernt, sondern nur manuell.
- Berechnung der Frist ab `retention_finished_at` in UTC:
  - `days`: `+ value * 24 Stunden`
  - `weeks`: `+ value * 7 Tage`
  - `months`: `+ value Kalendermonate` in UTC (fehlt der Kalendertag im Zielmonat, gilt dessen letzter Tag bei gleicher Uhrzeit)
  - `unlimited`: kein Ablaufdatum
  - `enabled = false`: sofort fällig ab `retention_finished_at`
- Bestehende Workflows werden in Migration `0018` verlustfrei überführt (`default` → `enabled=true, unit='months', value=3`; `days` → `enabled=true, unit='days', value=LEAST(days, 9999)`; `unlimited` → `enabled=true, unit='unlimited', value=null`).
- Mediendateien bleiben unberührt; `watch_files.retention_purged` verhindert weiterhin das erneute Einlesen unveränderter Watchfolder-Dateien. Vor einer möglichen Verkürzung der Frist warnt weiterhin der Bestätigungsdialog („Verkürzen und speichern“).

## 2. Modul Analyse

### 2.1 Baustein, Messplan und Profile (analog Transcode)

- Baustein **„Analyse“** (`id = "analyse"`, Kategorie „Medien“) trägt wieder das Fragezeichen-Symbol (`icon = "help"`). Feste Ausgänge bleiben `measured` („Gemessen“) und `error` („Fehler“).
- Es gibt keine Trennung zwischen Messungsart im Modul und Profil mehr:
  - `Analyse` deklariert genau **eine** Profilart (`kind = "analyse"`, Label „Analyse-Profil“).
  - Auf der Seite „Module“ entfällt die Spalte **„Art“** in der Profiltabelle.
  - Im Profil selbst wird eingestellt: **Profilname**, **Art** (`key = "tool"`) und die zur gewählten Art gehörenden **Parameter** (`visible_if`). Die **Art** eines Profils kann auch nachträglich in den Eigenschaften jederzeit geändert werden.
  - Im Modul hat der **Messplan** (`key = "plan"`, `type = "rows"`, `layout = "blocks"`, `max_rows = 20`, `add_label = "Messung hinzufügen"`) je Zeile direkt die Profil-Auswahl (`profile_kind = "analyse"`). Im Workflow-Editor lässt sich wie bei `Transcode` direkt aus der Zeile heraus ein **neues Profil anlegen** oder das gewählte **Profil bearbeiten** (Seitenstapel in der Seitenleiste).
  - Im Preset-/Moduleditor (`validate_settings(..., allow_empty=True)`) und beim Zwischenspeichern des Workflow-Graphen dürfen Pflichtfelder (leerer Messplan, Zeile ohne Profil, leeres Referenzbild) unbefüllt bleiben; erst der Workflow-Start bzw. Job-Start verlangt vollständige Angaben.

### 2.2 Tooltips, Wording, Stichproben und Messarten

Jede Messart zeigt eine Kurzbeschreibung, und jedes Profilfeld besitzt einen erklärenden Tooltip (`tooltip`). Alle Bezeichnungen und Auswahlwerte sind durchgängig deutsch.

1. **Bitrate** (`Art = "Bitrate"`):
   - Misst ausschließlich die Bitrate (`bitrate_bps`), keine sonstigen Stream-Eigenschaften.
   - Felder: `bitrate.stream` („Spurart“: `Video und Audio`, `Nur Video`, `Nur Audio`), `bitrate.source` („Bitrate ermitteln“: `Aus Datei-Header lesen`, `Aus Datenstrom messen`).
   - Befund: `video.tracks` bzw. `audio.tracks` mit `{track_index, stream_index, bitrate_bps}` (`stream_index` und `bitrate_bps` entfallen, falls nicht ermittelbar).
2. **Tonpegel** (`Art = "Tonpegel"` – vereinheitlicht Digitale Stille, Hörbarer Ton und Tonqualität):
   - Misst in einem gemeinsamen PCM-Durchlauf je Kanal `digital_silence`, `peak_dbfs` und `active_percent` (`audio.threshold_db` in dBFS, `audio.window_s` in s).
   - Optional per Checkbox `audio.check_dynamics` („Dynamik & Höhen prüfen“, mit `audio.min_dynamics_db` in dB): ergänzt im selben Durchlauf `audible`, `dynamic_active_percent`, `median_dynamics_db` und `high_band_share_db` (ab 2,8 kHz).
   - Optional per Checkbox `audio.check_loudness` („Lautheit & True Peak (EBU R128)“): ergänzt `integrated_lufs` je Spur und `true_peak_dbtp` je Kanal.
   - Stichproben: `audio.sample_mode` (`Gesamte Datei` | `Verteilte Abschnitte` mit `audio.samples_per_min` und `audio.sample_duration_s`).
3. **Kanalvergleich** (`Art = "Kanalvergleich"`):
   - Parameter: `compare.threshold_db` (dBFS), `compare.max_offset_ms` (ms) sowie Stichproben (`Verteilte Abschnitte` | `Gesamte Datei` mit `compare.samples_per_min` und `compare.sample_duration_s`).
   - Befund unter `audio.tracks[i].channel_pairs`: `{left_channel_index, right_channel_index, correlation, level_diff_db, offset_ms, phase_inverted}`; im Messbericht am Asset sichtbar als Kanalpaar `1–2`.
4. **Schwarzränder** (`Art = "Schwarzränder"`):
   - Parameter: `bars.edges` („Prüfbereich“: `Alle Seiten`, `Nur oben und unten`, `Nur links und rechts`), `bars.black_threshold` („Schwarz-Schwelle“: `0–64` auf 8-Bit-Luma `0–255`, Standard `18`), unter „Erweitert“ `bars.line_coverage_percent` (`50–100 %`, Standard `95`).
   - Stichproben: `bars.sample_mode` (`Feste Rate (Bilder/s)` | `Verteilte Messpunkte`), `bars.samples_per_s`, optional `bars.max_samples`.
   - Befund unter `video.tracks[i].black_bars`: `top_px`/`bottom_px` und/oder `left_px`/`right_px` passend zum Prüfbereich sowie `samples`.
5. **Halbbild-Erkennung (Interlace)** (`Art = "Halbbild-Erkennung (Interlace)"`):
   - Stichproben: `scan.sample_mode` (`Stichproben pro Sekunde` | `Alle Bilder prüfen`), `scan.samples_per_s` (`1–25`, Standard `10`), optional `scan.max_samples`.
   - Befund unter `video.tracks[i].field_scan`: `{interlaced_frames, progressive_frames, undetermined_frames, samples}`.
6. **Referenzbild** (`Art = "Referenzbild"`):
   - Ein einziges Dateipfad-Feld `ref.path` (`type = "file"`, nutzt `FileBrowserDialog` im Modus `file` samt Pfadübersetzung für Worker; darf beim Zwischenspeichern leer bleiben, Pflicht vor Job-Ausführung).
   - Suchbereich `ref.search_mode`: `Am Anfang`, `Am Ende`, `Nach Zeitversatz (Offset)` (`ref.offset_s`), `In Intervallen (gesamter Clip)` (`ref.interval_s`), jeweils mit `ref.duration_s` („Prüfdauer“ in s) und `ref.samples_per_s` („Samples pro Sekunde“).
   - Befund unter `reference_frame`: `{stream_index, similarity, time_s, samples}` mit realem Clip-Zeitpunkt `time_s`.

### 2.3 Parallele Ausführung

- Die Basis-Streamprobe (`ffprobe -show_format -show_streams`) läuft einmal je Analyse-Job; ein zusätzlicher Paketgrößen-Scan läuft höchstens einmal je Analyse-Job und nur, wenn „Aus Datenstrom messen“ gewählt ist.
- `MediaAccess` kapselt aktive FFmpeg-Subprozesse thread-sicher je Lesevorgang und beendet bei `job.stop` oder Fehler alle laufenden Prozesse vollständig (auch wenn eine einzelne Pipe beim Aufräumen einen Fehler meldet).
- `Tonpegel` bündelt Nullpegel, Spitzenpegel, Aktivität, Spektraldynamik und Höhenanteil in einem einzigen PCM-Dekodierlauf je Spur; unabhängige Messplan-Einträge laufen begrenzt parallel (bis zu 3 Worker-Threads je Analyse-Job) und werden deterministisch in Messplan-Reihenfolge zusammengeführt.
