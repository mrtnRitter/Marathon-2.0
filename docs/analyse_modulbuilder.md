# Analyse: Bausteine aus den bestehenden Tools – lohnt sich der Modul-Builder?

Stand 03.12.2026 · Grundlage: `PROGRESS-MAM/AQC`, `ES-Restore`, `Marathon` (alt), `Transcoder`, `TOOLBOX`, `ES-Search` (je `main`), Marathon 2.0 `1a61b17` · Entscheidung: **B – Zurückbauen** (Martin, 03.12.2026); Umsetzung und fehlende Module im Mission-Log

## Ergebnis in Kürze

- Die Tools teilen sich in zwei Ebenen:
  - **Infrastruktur**: Adapter, Job-Pool, Heartbeat, Versuche, Prioliste, Berichte. Das hat der Kern von Marathon 2.0 bereits vollständig ersetzt.
  - **Fachlogik**: Sie steckt in vier großen, geschlossenen Arbeitsschritten (Restore vom Band, Transcode, QC, Auslieferung), die sich nicht sinnvoll weiter zerlegen lassen.
- Kleinste gemeinsame Nenner gibt es. Es sind aber **Workflow-Bausteine, keine Innereien von Modulen**: Weiche nach Metadaten, Abgleich mit einer Liste, Umbenennen nach Muster, Asset-Quelle aus Suche/Liste und Sammeln. Sie wirken direkt im Workflow.
- Der Benchmark (das alte Marathon in 2.0 nachbauen) gelingt mit **Workflow + rund 13 Bausteinen + Presets + Freigaben**. Ein Modul aus mehreren Bausteinen kann dabei nichts, was der Workflow nicht schon kann.
- Der eigentliche Engpass ist nicht der Builder: **Module sehen heute keine Metadaten** (`ModuleJob` hat nur `asset_path` und `settings`). Ohne Lesen und Setzen von Metadaten lässt sich keine Fachregel der Tools abbilden. Dafür ist kein neues Datenmodell nötig, die Spalte `assets.metadata` gibt es schon.
- Nach Deinen Abbruchkriterien treffen 2 von 4 zu (siehe 4.). **Empfehlung: Modul-Builder einfrieren**, nicht weiter ausbauen, und den Aufwand in Metadaten, Bausteine und Presets stecken.

## 1. Was die Tools gemeinsam haben

| Gemeinsamkeit | Wo | In Marathon 2.0 |
|---|---|---|
| Job-Pool über Ordner (`offen`/`laufend`/`fertig`), Abholen, Heartbeat, Report | `marathon/marathon_adapter.py`, in AQC, ES-Restore und Transcoder kopiert (je ~545 Zeilen) | ersetzt durch Engine und Worker-Protokoll |
| Versuche, Zurückziehen, Ausfall-Erkennung | altes `core/jobs.py`, `retry.py`, `workers.py` | ersetzt (Unterbrechungsregel, 30 s) |
| Prioliste je Stufe und Kollektion, Höchstzahl offener Jobs | altes `priority.py`, `[limits]` | teilweise: Prioliste-Baustein; Limit je Modul fehlt |
| Ergebnis `ok` / `failed` / `rejected` mit Text und Preset | alle `*_marathon.py` | Ausgänge *Erfolg*/*Fehler*; *Abgelehnt* wäre ein dritter Ausgang des Fach-Bausteins |
| Regeln nach Metadaten: Kollektion + Identifier-Präfix → „Stille erwartet“; `ffe_tafel` → Tafel bzw. Referenzbild | `transcode_marathon.py`, `qc_marathon.py`, `ftp_marathon.py` | **fehlt**: Module erhalten keine Metadaten |
| Abgleich mit Listen: FFE-Liste, stille Clips, gesperrte Bänder, Ingest über DEFA-ID, letzte Prüfung vor FTP | altes Marathon, Adapter | **fehlt** (Deine Idee „Listen- und Suchbaustein“) |
| Namen aus Metadaten: `{veritone_id}_{clip_id}_10Mbit.mp4`, `<Identifier>__<Titel>.mp4` | altes `naming.py`, FTP | **fehlt** („Umbenennen: weitere Methoden“) |
| Asset-Quelle aus einer Suche (EditShare ∩ Veritone) | ES-Search, altes `index.py` | **fehlt** (nur Watchfolder) |
| Sammeljob nach Schlüssel (Band) | altes `restore.py` | **fehlt** (Backlog „Sammeljobs“) |
| Berichte, Fehlerlisten | altes `report.py` | teilweise (Reports) |
| Logging, Zugangsdaten, API-Anbindung | TOOLBOX | Bibliothek für Fach-Bausteine, kein eigener Baustein |

## 2. Fachlogik – lässt sie sich zerlegen?

- **Transcoder**: Die Bibliothek ist schon fein zusammensetzbar (`source`, `analyse`, `fix`, `crop`, `audio_map`, `black`, `centered`, `timecode`, `output`, `render`). Alles läuft aber in **einem** ffmpeg-Durchgang, und die Analyse (Ton hörbar, Balken, Interlacing) bestimmt direkt die Render-Parameter. Getrennte Bausteine würden die Datei mehrfach lesen und Zwischenergebnisse über Metadaten weiterreichen. → **ein** Baustein „Transcode“ mit Preset.
- **AQC**: hat schon ein eigenes Baukastensystem (Prüfplan = Liste aus Prüftools mit TOML-Config: `stream_specs`, `digital_silence`, `reference_frame`, `audible_sound`, `sound_quality`). Jedes Tool liest die Datei ohnehin selbst. Ein Zerlegen wäre technisch möglich, als einziger echter Kandidat für ein Modul aus Bausteinen. Gegenüber „QC-Baustein + Prüfplan als Preset“ bringt es aber nur mehr Jobs und mehr Knoten.
- **ES-Restore**: 1.568 Zeilen ARK-Ablauf (Warteschlange, Speicherreserve, Stillstand, gesperrte Bänder), dazu die Hauptband-Planung im alten Marathon. Hoch spezifisch. → **ein** Baustein „Restore (ARK)“; braucht Sammeljobs im Kern.
- **ES-Search**: Suche mit Feldlogik. → Quelle „Suche“ (legt Assets mit Metadaten an) und Baustein „Abgleich“.
- **FTP/Auslieferung**: Tonprüfung (= QC), Kopieren, Größe prüfen, Umbenennen nach Muster, EditShare-Feld setzen. Das ist eine Kette aus generischen Bausteinen, im Workflow genauso gut wie in einem Modul.

## 3. Benchmark: altes Marathon in Marathon 2.0

```text
Suche (EditShare ∩ Veritone) → Abgleich FFE-Liste (setzt ffe_tafel) → Weiche: Master schon da? (Ingest)
→ Restore ARK (sammelt nach Band) → Transcode (Preset Proxy 10 Mbit) ─ Abgelehnt → manuelle Prüfung
→ QC (Prüfplan Proxy Standard) → Kopieren in Zielordner → Abgleich „letzte Prüfung“ (Suche)
→ QC Ton → Kopieren auf FTP → Umbenennen nach Muster → EditShare-Feld setzen → Restore-Master löschen
```

| Baustein | Art | Stand |
|---|---|---|
| Quelle „Suche“ / „Liste“ (CSV, JSON) | generisch | neu |
| Abgleich mit Liste oder Suche (filtert oder setzt Metadaten) | generisch | neu (Idee Martin) |
| Weiche nach Metadaten | generisch | neu |
| Metadaten setzen | generisch | neu |
| Umbenennen nach Muster | generisch | Erweiterung |
| Kopieren, Verschieben, Löschen | generisch | vorhanden (Löschen fehlt) |
| Sammeln nach Schlüssel | generisch, braucht Kern | neu (Backlog) |
| Warten, Prioliste | generisch | vorhanden |
| Transcode, QC, Restore (ARK), EditShare-Feld | Fach, je ein Baustein | neu |
| Bericht / Mail | generisch | Backlog |

- Kein Modul braucht mehr als einen Fach-Baustein. Module aus mehreren Bausteinen kämen nur als kurze Ketten vor, z. B. „Ausliefern FTP“ aus 4 Bausteinen.
- Schutz gegen Fehlbedienung gibt es schon ohne Builder: Freigabe „Zur Verwendung“ (Starten und Stoppen, kein Bearbeiten) und Presets mit Freigabe für Fach-Einstellungen.
- Voraussetzungen im Kern, unabhängig vom Builder: Module lesen und setzen Metadaten; Sammeljobs; zweiter Ausgang für das Original bei Modulen, die neue Assets erzeugen (Deine Entscheidung).

## 4. Bewertung nach Deinen Kriterien

| Abbruchkriterium | Befund |
|---|---|
| Bausteine werden zu komplex (1 Modul aus 50 Bausteinen) | trifft nicht zu: Module hätten 1–4 Bausteine |
| Bausteine lassen sich nicht verallgemeinern | trifft für die generischen nicht zu; die Fach-Bausteine sind Einzelstücke |
| Aus Bausteinen lassen sich keine sinnvollen anderen Module bauen | trifft weitgehend zu: Was entsteht, ist ein Workflow-Abschnitt |
| Jedes Modul braucht seine eigenen Bausteine | trifft für die Fachmodule zu (je genau einer) |

- **Komplexität:** Am Builder hängen Modulversionen, das Auflösen in den Laufzeitgraph, Update-Hinweise, „Workflows aktualisieren“, Blindmodul-Rechte und Sperren (Teil 4 und große Teile von Teil 5). Das sind rund 1.100 Zeilen Server-Code, die Builder-Oberfläche und rund 3.000 Zeilen Tests.
- **Angemessenheit:** Für Stapelverarbeitung ist der Workflow die eigentliche Abstraktion. Eine zweite Graph-Ebene darüber verdoppelt Bedienung und Pflege, bringt aber keine neue Fähigkeit. Neue Fähigkeiten entstehen immer als Python-Baustein (entschieden: kein freier Code-Block).

## 5. Optionen

- **A – Einfrieren (Empfehlung):** Der Builder bleibt, wie er ist; die Palette zeigt die Standardmodule. Keine Weiterentwicklung: „Fixes & Verfeinerung“, verschachtelte Module, Ausdruckssprache und Import im Builder entfallen. Der Aufwand geht in Metadaten, Bausteine und Presets. Wiedervorlage, sobald ein echtes Modul aus mehreren Bausteinen gebraucht wird.
- **B – Zurückbauen:** Workflows nutzen die Bausteine direkt, Builder und Modulschicht entfallen. Auf Dauer weniger Pflege, aber ein eigener Umbau-Release über Laufzeitgraph, Freigaben (Blindmodul), Migration und viele Tests.
- **C – Weiterbauen wie geplant:** Das lohnt sich erst, wenn Module aus mehreren Bausteinen häufig vorkommen. Der Benchmark zeigt das nicht.
