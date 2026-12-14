# Transcode

Release A, Teil R3. Vorlage: `PROGRESS-MAM/Transcoder` (Profile, Bildeinpassung, Codec-Argumente, NVENC-Prüfung, Fehlerregeln). Marathon bindet die Bibliothek nicht ein, sondern setzt den hier beschriebenen Ausschnitt selbst um (ohne numpy). Kernregeln (Ausgänge aus Einstellungen, Versuchsregel, Abbruch ohne Verbindung) stehen in [engine.md](engine.md).

## Baustein

- `id = "transcode"`, Name „Transcode“, Kategorie „Medien“, Icon `film`, `execution = "worker"`, `has_input = True`, `sort_order = 70`. Dateien: `marathon/modules/transcode/__init__.py` (Deskriptor, Prüfung, `run`), `plan.py` (reine Funktionen).
- Beschreibung: „Rechnet aus dem Master in einem Lauf alle Renditions. Jeder Proxy läuft als neues Asset über den Ausgang seiner Rendition, der Master über „Original“.“
- Ausgänge: je Rendition einer (aus `renditions`, Beschreibung „Proxy dieser Rendition läuft als neues Asset weiter“), danach `original` „Original“ („Der Master läuft weiter“), `rejected` „Abgelehnt“ („Master nicht verarbeitbar“, `fail_unconnected: true`), `error` „Fehler“ („Transcode nach allen Versuchen fehlgeschlagen“).
- `outputs_from = {"setting": "renditions", "label_key": "name", "description": "Proxy dieser Rendition läuft als neues Asset weiter"}`.

Einstellungen:

| Schlüssel | Label | Typ | Standard | Hilfe |
|---|---|---|---|---|
| `renditions` | Renditions | `rows`, `row_id: true`, `add_label` „Rendition hinzufügen“, Spalten `name` „Name“ (Text), `profile` „Profil“ (Typ `profile`, Profilart `transcode`) | siehe unten | „Je Rendition ein Ausgang; alle entstehen in einem Lauf“ |
| `target` | Ausgabeordner | `path` (Muster erlaubt) | `""` | „Hierhin schreibt Transcode die Proxys“ |
| `name_pattern` | Dateiname | Text | `{name}_{rendition}` | „Ohne Endung; {rendition} = Name der Rendition“ |
| `encoder` | Encoder | Auswahl `Automatisch`, `CPU` | `Automatisch` | „Automatisch nutzt NVENC, wenn der Worker es kann“ |

Standard `renditions`: `[{"id": "r_10mbit", "name": "10 Mbit", "profile": "h264_10mbit_1080p"}, {"id": "r_5mbit", "name": "5 Mbit", "profile": "h264_5mbit_1080p"}, {"id": "r_1_5mbit", "name": "1.5 Mbit VBR", "profile": "h264_1_5mbit_1080p_vbr"}]`.

Prüfung (`validate_settings`, Feldfehler wörtlich):

- `renditions`: Liste mit 1–8 Einträgen („1 bis 8 Renditions“); je Eintrag `id` nach `^[a-z0-9_]{1,40}$`, eindeutig und keiner der festen Ausgänge („Rendition {n}: Kennung ungültig“), `name` nicht leer („Rendition {n}: Name fehlt“), Namen eindeutig ohne Groß-/Kleinschreibung („Rendition {n}: Name doppelt: {name}“), `profile` als Verweis vorhanden („Rendition {n}: Profil fehlt“; Existenz über `validate_profile_refs`, [profiles.md](profiles.md)).
- `target`: `validate_path_ref` und `validate_pattern`; `name_pattern`: nicht leer („Dateiname fehlt“), `validate_pattern`, `check_name_text`; `encoder`: „Ungültige Auswahl“.

## Profile

Ab Release Profile & Presets in der Datenbank ([profiles.md](profiles.md)); `profiles/*.toml` entfällt. Profilart `transcode`, Label „Transcode-Profil“. Maske (`fields`, alle Pflicht), Prüfregeln wie bisher `load_profile`:

| key | Label | Typ | Standard |
|---|---|---|---|
| `container` | Container | Auswahl `mp4` | `mp4` |
| `faststart` | Faststart | `bool` | `true` |
| `video.bitrate` | Video-Bitrate | Text | `10M` |
| `video.maxrate` | maxrate | Text | `10.5M` |
| `video.bufsize` | bufsize | Text | `20M` |
| `video.frame` | Bildgröße | Text | `1920x1080` |
| `video.profile` | H.264-Profil | Auswahl `high` | `high` |
| `video.pix_fmt` | Pixelformat | Auswahl `yuv420p` | `yuv420p` |
| `video.color` | Farbraum | Auswahl `bt709` | `bt709` |
| `video.x264_preset` | x264-Preset | Auswahl `ultrafast` … `veryslow` | `medium` |
| `nvenc.preset` | NVENC-Preset | Auswahl `p1` … `p7` | `p5` |
| `nvenc.tune` | NVENC-Tune | Auswahl `hq`, `ll`, `ull` | `hq` |
| `nvenc.rc` | NVENC-Ratensteuerung | Auswahl `vbr`, `cbr` | `vbr` |
| `audio.codec` | Ton-Codec | Auswahl `aac` | `aac` |
| `audio.bitrate` | Ton-Bitrate | Text | `320k` |
| `audio.sample_rate` | Abtastrate | Zahl | `48000` |
| `audio.layout` | Kanäle | Auswahl `stereo` | `stereo` |

Bitraten: Zahl mit optionalem `k`/`M` (`^[0-9]+(\.[0-9]+)?[kM]?$`, „Ungültige Bitrate“); Bildgröße `{B}x{H}` mit geraden Werten 2–8192 („Ungültige Bildgröße“). `prepare_job_settings` prüft die Einstellungen; `_profiles` setzt der Server ([profiles.md](profiles.md)). `run` liest nur `_profiles` (fehlt ein Profil: Ausgang `error` mit Log „Profil fehlt im Job: {id}“). Fortschritt nach [progress.md](progress.md).

Standard `renditions` ab Release Profile & Presets: `[{"id": "r_proxy", "name": "Proxy", "profile": null}]`.

## Ablauf je Asset

1. `ffmpeg` und `ffprobe` über `job.tool("ffmpeg")`: Der Ordner enthält `ffmpeg[.exe]` und `ffprobe[.exe]` direkt oder unter `bin/`. Fehlt etwas: `ToolMissing` „Zusatzprogramm fehlt: ffmpeg“.
2. Analyse: `ffprobe -v error -print_format json -show_format -show_streams <datei>` mit Zeitlimit 60 s. Ausgang „Abgelehnt“ mit Log „Abgelehnt: {Grund}“, wenn ffprobe mit Fehler endet („Datei nicht lesbar: {letzte Zeile}“), kein Videostrom („Kein Videobild“), Breite/Höhe fehlen („Bildgröße unbekannt“) oder die Dauer fehlt bzw. ≤ 0 („Dauer unbekannt“). Zeitüberschreitung von ffprobe: `RetryableError` „ffprobe antwortet nicht“.
3. Ziele: Ordner = `render_pattern(target)` (fehlende Ordner unter `static_base` anlegen wie bei Kopieren); je Rendition `render_pattern(name_pattern, extra={"rendition": name}) + ".mp4"`. Gleiche Namen zweier Renditions oder ein vorhandenes Ziel: Ausgang „Fehler“ ohne Lauf („Datei existiert bereits: {pfad}“ bzw. „Dateiname doppelt: {name}“). Musterfehler: „Fehler“ mit der Musterzeile.
4. Encoder: `Automatisch` prüft NVENC einmal je Worker-Prozess und ffmpeg-Pfad (Ergebnis zwischengespeichert, threadsicher): ein Bild `color=c=black:s=1920x1080:r=25`, `-frames:v 1 -an -pix_fmt yuv420p` mit den NVENC-Argumenten nach `-f null -`, Zeitlimit 30 s. Gelingt das, NVENC; sonst CPU (`libx264`). `CPU` prüft nichts.
5. Ein ffmpeg-Lauf für alle Renditions (ein Lesevorgang): `ffmpeg -hide_banner -nostdin -y -v error -nostats -progress pipe:1 -i <master> -filter_complex <graph> <je Rendition: Map- und Codec-Argumente, Teil-Datei>`. Teil-Datei: `<ziel>.part` mit `-f mp4`.
6. Erfolg: jede Teil-Datei per `os.replace` auf ihr Ziel; ist ein Ziel inzwischen vorhanden, alle Teil- und schon umbenannten Dateien dieses Laufs löschen und „Fehler“ („Datei existiert bereits: {pfad}“). Ergebnis: Ausgang `original`, Log „Transcode fertig ({Encoder}): {n} Renditions“, je Rendition `SpawnedAsset(path=<ziel>, output=<id>, log=("Rendition {name} aus {master}",), metadata={"rendition": name})`.

## Filtergraph

- Video: erster Videostrom `[0:v:0]`, `split={n}` für n Renditions, je Rendition: bei `field_order` `tt`/`tb` `bwdif=mode=send_frame:parity=tff:deint=all`, bei `bb`/`bt` dasselbe mit `parity=bff`; danach `scale={w}:{h}:flags=lanczos:in_color_matrix=auto:out_color_matrix=bt709`, `pad={W}:{H}:{x}:{y}:color=black` (nur wenn kleiner als das Bild), `setsar=1/1`, `format=yuv420p`.
- Einpassung (contain, wie Transcoder `fit`): `display = width * sar`, `scale = min(W / display, H / height)`, `w = min(W, even(display * scale))`, `h = min(H, even(height * scale))`, `even(v) = max(2, round(v / 2) * 2)`; `x = (W - w) // 4 * 2`, `y = (H - h) // 4 * 2`. `sar` aus `sample_aspect_ratio`, fehlend oder `0:1` = 1. Rechnung mit `Fraction`.
- Ton: alle Tonspuren `[0:a:i]` mit `aresample=48000`, bei mehreren `amerge=inputs={k}`, dann `pan=stereo|c0=…|c1=…` mit den Gains unten, `asplit={n}`. Ohne Tonspur: `anullsrc=r=48000:cl=stereo,atrim=duration={dauer}` und `asplit`.
- Gains (`downmix_gains(streams)` mit `streams = [(channels, channel_layout)]` je Tonspur, Ergebnis je Kanal `(links, rechts)` in Kanalreihenfolge): Kanalnamen aus dem ffmpeg-Layout (benannte Layouts wie `stereo`, `5.1`, `5.1(side)`, `7.1`, `mono` oder `FL+FR+…`); unbekanntes Layout oder falsche Kanalzahl: 1 Kanal = Mono, 2 = `FL FR`, sonst alle Kanäle Mitte. `FL` (1, 0) · `FR` (0, 1) · `LFE`/`LFE2` (0, 0) · linke Nebenkanäle `BL`, `SL`, `FLC`, `TFL`, `TBL` (0.7071, 0) · rechte `BR`, `SR`, `FRC`, `TFR`, `TBR` (0, 0.7071) · alles andere Mitte (0.7071, 0.7071). Monospuren paarweise in Reihenfolge: 1. links (1, 0), 2. rechts (0, 1), 3. links …; eine übrige letzte Monospur Mitte (0.7071, 0.7071); hat die Quelle insgesamt genau einen Kanal: (1, 1). Normierung: `m = max(Summe links, Summe rechts)`; bei `m > 1` alle Gains `/ m`; 4 Nachkommastellen. Kanäle mit Gain 0 entfallen im `pan`-Ausdruck.
- Je Rendition: `-map [v{i}] -map [a{i}]`, CPU `-c:v libx264 -profile:v high -preset medium`, NVENC `-c:v h264_nvenc -profile:v high -preset p5 -tune hq -rc vbr`, dann `-b:v -maxrate -bufsize`, `-colorspace bt709 -color_primaries bt709 -color_trc bt709 -field_order progressive`, `-c:a aac -b:a 320k -ar 48000`, `-map_metadata -1 -map_chapters -1`, bei gültigem Timecode (`format.tags.timecode` oder Tag des Videostroms, Form `HH:MM:SS:FF` oder `HH:MM:SS;FF`) `-timecode {tc} -write_tmcd 1`, `-movflags +faststart -f mp4 <teil-datei>`.

## Wartestellen, Stopp und Fehler

- ffmpeg läuft als Unterprozess; stdout (Fortschritt) liest ein Thread, stderr geht in eine temporäre Datei. Die Warteschleife prüft alle 0,5 s `job.stop` und das Prozessende.
- Stopp: `terminate`, nach 5 s `kill`, Teil-Dateien löschen, `JobStopped`.
- Hängt ffmpeg (keine neue Fortschrittszeile für 600 s): `kill`, Teil-Dateien löschen, `RetryableError` „ffmpeg reagiert nicht mehr“.
- Exit-Code ≠ 0: Teil-Dateien löschen. Meldung = letzte 5 nichtleeren stderr-Zeilen mit „ | “ verbunden („ohne Meldung“, wenn leer). Dauerhafte Fehler (Transcoder `_permanent_error`: „assertion … failed“, „not a encoding option“, „not an encoding option“, „unrecognized option“, „unknown encoder“, „error setting option“, „error parsing options“, „unable to parse option value“, „no nvenc capable devices found“, „cannot load nvcuda“, „cannot load libcuda“, „cannot load nvencodeapi“, „driver does not support the required nvenc“, „minimum required nvidia driver“; ohne Groß-/Kleinschreibung): Lief NVENC, wird der Lauf einmal mit CPU wiederholt (Log „NVENC nicht nutzbar, weiter mit CPU: {Meldung}“); sonst `RuntimeError` „Transcode fehlgeschlagen: {Meldung}“ (kein weiterer Versuch). Andere Fehler: `RetryableError` „Transcode fehlgeschlagen: {Meldung}“.
- Ein Job gelingt nur, wenn alle Renditions gelingen; Teilergebnisse werden gelöscht. Die Versuchsregel gilt für den ganzen Job; danach „Fehler“.
- Kein Prozess, keine temporäre Datei und kein Thread bleibt nach `run` zurück, auch bei Ausnahmen.

## Server-Worker und Zusatzprogramm

- Der Server-Worker startet mit `--tools-dir <datenordner>/client-tools`, also dem Ordner, aus dem die Worker-Clients ihre Zusatzprogramme beziehen. ffmpeg liegt dort unter `ffmpeg/`.
- Fähigkeiten des Server-Workers: siehe [config.md](config.md) („Engine und Server-Worker“); Transcode steht als letzte Wahl am Ende.
- NVENC und der Lauf auf einem echten Client stehen im Prüfplan (P14).
