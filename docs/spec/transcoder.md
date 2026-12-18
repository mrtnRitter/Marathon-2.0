# Release Transcoder

Ändert Transcode ([transcode.md](transcode.md)), Profile ([profiles.md](profiles.md)), Presets ([presets.md](presets.md)) und den Editor ([ui.md](ui.md)). Wo diese Datei und die genannten Dateien sich widersprechen, gilt diese Datei. Fahrplan und Herkunft der Entscheidungen: `docs/mission_log.md`, Abschnitt „Release Transcoder“.

Grundsatz (Martin): Transcode schreibt einen Eingangsstream mit einem Profil in einen Ausgangsstream, sonst nichts. Kein Deinterlacing, keine Ton- oder Randreparatur, kein `silence_expected`, keine Bildratenwandlung. Das Preset regelt Ein- und Ausgabe, das Profil, was wie gewandelt wird.

## 1 Bausteinkatalog liefert Profilarten (Fehler)

- `GET /api/v1/module-types` liefert je Baustein zusätzlich `profiles`: die Liste aus `marathon.modules.profile_kinds(type_id)` in Deskriptor-Reihenfolge, ohne Profilarten `[]`. Keine Migration; die Werte kommen aus dem geladenen Katalog.
- Folge: Die Seite „Module“ zeigt bei Transcode und den Analyse-Bausteinen die Tabelle „Profile“ und „Neues Profil“ ([profiles.md](profiles.md), Oberfläche).

## 2 Feldvertrag der Profilmasken

Ergänzt `profiles` im Deskriptor ([profiles.md](profiles.md), Baustein-Vertrag). Helfer in `marathon/modules/_profile_fields.py`.

- Feldtypen: `text`, `number`, `bool`, `select` und neu `info` (nur Anzeige, wird nie gespeichert).
- `visible_if` (optional): `{key: [werte]}`; das Feld ist sichtbar, wenn für jeden Schlüssel der aktuelle Wert (sonst `default`) in der Liste steht. Ein Feld, dessen Bedingungsfeld unsichtbar ist, ist ebenfalls unsichtbar.
- `section` (optional): Überschrift, unter der das Feld steht (`"Video"`, `"Audio"`, `"Datei"`); Reihenfolge = erste Nennung.
- `placement: "top"` (optional, nur `bool`): Checkbox in einer Zeile ganz oben in der Maske.
- `info`: `text_from` (Schlüssel eines `select`-Felds) und `texts` (`{wert: text}`); zeigt den Text zum aktuellen Wert, schreibgeschützt.
- Gespeichert werden nur sichtbare Felder außer `info`; unsichtbare Werte entfallen beim Anlegen und Ändern (Server). Leere optionale Felder (`""`, `null`) entfallen ebenfalls und gelten auch für die Sichtbarkeit als fehlend (dann gilt `default`), in Server und Oberfläche gleich. Nicht deklarierte Schlüssel bleiben.
- Geprüft werden nur sichtbare Felder (Pflicht, Typ, Auswahl; `text` verlangt einen Text); danach die Regeln des Bausteins (`validate_profile`).
- Öffentliche Funktionen in `_profile_fields.py`:
  - `visible_fields(fields: Sequence[Mapping], values: Mapping) -> list[Mapping]`
  - `prune_values(fields: Sequence[Mapping], values: Mapping) -> dict` (nur sichtbare Nicht-`info`-Felder, verschachtelt wie gespeichert)
  - `field_errors(fields: Sequence[Mapping], values: Mapping) -> dict[str, str]` (Texte wie bisher: „Pflichtfeld“, „Ungültige Zahl“, „Ungültige Auswahl“, „Ungültiger Wert“)
  - `get_value(values: Mapping, key: str) -> tuple[bool, Any]` (Punkt-Schlüssel)
- Katalogprüfung (`build_catalog`): unbekannter Feldtyp, `visible_if` ohne Mapping auf Listen, `info` ohne `text_from`/`texts` oder `placement` an einem Nicht-`bool` ergeben „Modul {name}: ungültige profiles“.

## 3 Transcode-Profil

Profilart `transcode`, Label „Transcode-Profil“. Alle Auswahlwerte sind die angezeigten Texte. Standardwerte in Klammern. `V` = sichtbar bei `video.enabled = true`, `A` = bei `audio.enabled = true`.

| key | Label | Typ | Sichtbar | Werte (Standard) |
|---|---|---|---|---|
| `video.enabled` | Video | bool, top | immer | (true) |
| `audio.enabled` | Audio | bool, top | immer | (true) |
| `container` | Container | select, Abschnitt „Datei“ | immer | MP4, MOV, MXF, M4A, WAV (MP4) |
| `faststart` | Faststart | bool | Container MP4, MOV, M4A | (true) |
| `metadata` | Metadaten übernehmen | bool | immer | (false) |
| `video.codec` | Codec | select, Abschnitt „Video“ | V | H.264, H.265, ProRes, DNxHD, DNxHR (H.264) |
| `video.bit_depth` | Bittiefe | select | V, H.264/H.265 | 8 Bit, 10 Bit (8 Bit) |
| `video.rate_control` | Ratensteuerung | select | V, H.264/H.265 | Variable Bitrate, Konstante Bitrate, Konstante Qualität (Variable Bitrate) |
| `video.bitrate` | Bitrate | text | V, H.264/H.265, nicht Konstante Qualität | (10M) |
| `video.maxrate` | Höchstrate | text | V, H.264/H.265, Variable Bitrate | (10.5M) |
| `video.bufsize` | Puffer | text | V, H.264/H.265, nicht Konstante Qualität | (20M) |
| `video.quality` | Qualität | number 0–51 | V, H.264/H.265, Konstante Qualität | (23) |
| `video.cpu_preset` | CPU-Preset | select | V, H.264/H.265 | ultrafast … veryslow (medium) |
| `video.nvenc_preset` | NVENC-Preset | select | V, H.264/H.265 | p1 … p7 (p5) |
| `video.nvenc_tune` | NVENC-Tune | select | V, H.264/H.265 | hq, ll, ull (hq) |
| `video.prores_profile` | ProRes-Profil | select | V, ProRes | Proxy, LT, 422, HQ, 4444 (HQ) |
| `video.dnxhd_class` | DNxHD-Klasse | select | V, DNxHD | Tabelle unten (185x) |
| `video.dnxhd_info` | Bild | info | V, DNxHD | `texts` aus der Tabelle unten |
| `video.dnxhr_profile` | DNxHR-Profil | select | V, DNxHR | LB, SQ, HQ, HQX, 444 (HQ) |
| `video.frame` | Bildgröße | select | V, nicht DNxHD | Wie Quelle, Fest (Fest) |
| `video.width` / `video.height` | Breite / Höhe | number | V, nicht DNxHD, Fest | (1920 / 1080) |
| `video.fallback_width` / `video.fallback_height` | Breite ohne Bildquelle / Höhe ohne Bildquelle | number | V, nicht DNxHD, Wie Quelle | (1920 / 1080) |
| `video.fallback_fps` | Bildrate ohne Bildquelle | select | V | 23.976, 24, 25, 29.97, 30, 50, 59.94, 60 (25) |
| `video.fit` | Einpassung | select | V, nicht DNxHD, Fest | Einpassen, Füllen, Strecken (Einpassen) |
| `video.dnxhd_fit` | Einpassung | select | V, DNxHD | Einpassen, Füllen (Einpassen) |
| `video.scan` | Halbbilder | select | V | Progressiv, Interlaced oberes zuerst, Interlaced unteres zuerst (Progressiv) |
| `video.color` | Farbraum | select | V | Wie Quelle, BT.709 (BT.709) |
| `timecode.mode` | Timecode | select | V | Wie Quelle, Neu (Wie Quelle) |
| `timecode.value` | Start-Timecode | text | V, Neu | (00:00:00:00) |
| `audio.codec` | Codec | select, Abschnitt „Audio“ | A | AAC, PCM (AAC) |
| `audio.bitrate` | Bitrate | text | A, AAC | (320k) |
| `audio.bit_depth` | Bittiefe | select | A, PCM | 16 Bit, 24 Bit (24 Bit) |
| `audio.sample_rate` | Abtastrate | select | A | 44100, 48000, 96000 (48000) |
| `audio.layout` | Spuren | select | A | Stereo, Mono (Stereo) |
| `audio.tracks` | Anzahl Spuren | number 1–16 | A | (1) |
| `audio.mix` | Belegung | select | A, Stereo | Erste Kanäle, Mischung zu Stereo (Erste Kanäle) |

DNxHD-Klassen (immer 1920×1080; `p` = progressiv, `i` = interlaced; Bitrate = Zahl in Mbit/s; `x` = 10 Bit, sonst 8 Bit):

| Klasse | Bildraten | Info-Text |
|---|---|---|
| 36 | 23.976p, 24p, 25p | „1920×1080 · 23.976p, 24p, 25p · 8 Bit“ |
| 45 | 29.97p | „1920×1080 · 29.97p · 8 Bit“ |
| 115 | 23.976p, 24p | „1920×1080 · 23.976p, 24p · 8 Bit“ |
| 120 | 25p, 25i | „1920×1080 · 25p, 25i · 8 Bit“ |
| 145 | 29.97p, 29.97i | „1920×1080 · 29.97p, 29.97i · 8 Bit“ |
| 175, 175x | 23.976p, 24p | „1920×1080 · 23.976p, 24p · 8 Bit“ bzw. „· 10 Bit“ |
| 185, 185x | 25p, 25i | „1920×1080 · 25p, 25i · 8 Bit“ bzw. „· 10 Bit“ |
| 220, 220x | 29.97p, 29.97i | „1920×1080 · 29.97p, 29.97i · 8 Bit“ bzw. „· 10 Bit“ |
| 365, 365x | 50p | „1920×1080 · 50p · 8 Bit“ bzw. „· 10 Bit“ |
| 440, 440x | 59.94p | „1920×1080 · 59.94p · 8 Bit“ bzw. „· 10 Bit“ |

Regeln von `validate_profile` (nach `field_errors`, erster Fehler je Schlüssel, Texte wörtlich):

| Schlüssel | Fall | Text |
|---|---|---|
| `video.enabled` | Video und Audio aus | „Video oder Audio auswählen“ |
| `container` | MP4 mit ProRes/DNxHD/DNxHR oder PCM; MXF mit H.264/H.265/ProRes, AAC oder ohne Video; M4A/WAV mit Video; M4A mit PCM; WAV mit AAC | „{Container} erlaubt {Codec} nicht“ bzw. „{Container} braucht Video“ / „{Container} nur mit Audio“ |
| `audio.layout` | MXF mit Stereo | „MXF nur mit Mono-Spuren“ |
| `video.bitrate`, `video.maxrate`, `video.bufsize`, `audio.bitrate` | nicht `^[0-9]+(\.[0-9]+)?[kM]?$` | „Ungültige Bitrate“ |
| `video.width`, `video.height`, Ersatzwerte | nicht gerade 2–8192 | „Ungültige Bildgröße“ |
| `video.scan` | H.265 interlaced | „H.265 nur progressiv“ |
| `video.scan` | DNxHD-Klasse ohne passende Halbbildart | „DNxHD {Klasse} gibt es nicht {progressiv|interlaced}“ |
| `video.fallback_fps` | DNxHD und Bildrate nicht in der Klasse | „DNxHD {Klasse} passt nicht zu {fps}“ |
| `audio.mix` | Mischung zu Stereo mit mehr als 1 Spur | „Mischung nur mit 1 Spur“ |
| `timecode.value` | nicht `HH:MM:SS:FF` oder `HH:MM:SS;FF` | „Ungültiger Timecode“ |

Es gibt noch keine Profile (Martin); alte Werte werden nicht übernommen.

## 4 Transcode-Baustein

- Beschreibung: „Rechnet aus der Quelle in einem Lauf alle Ausgänge. Jede Datei läuft als neues Asset über ihren Ausgang, die Quelle über „Original“.“
- Feste Ausgänge unverändert: `original` „Original“, `rejected` „Abgelehnt“ (`fail_unconnected`), `error` „Fehler“. `outputs_from = {"setting": "renditions", "label_key": "name", "description": "Datei dieses Ausgangs läuft als neues Asset weiter"}`. Der Einstellungsschlüssel bleibt intern `renditions` (keine Migration).
- Einstellungen:

| Schlüssel | Label | Typ | Standard | Hilfe |
|---|---|---|---|---|
| `renditions` | Ausgänge | `rows`, `row_id: true`, `layout: "blocks"`, `required: true`, `add_label` „Ausgang hinzufügen“; Spalten `name` „Name“ (text, required), `profile` „Profil“ (profile, `profile_kind` `transcode`, required), `target` „Ordner“ (path, `pattern: true`, required), `name_pattern` „Dateiname“ (text, `pattern: true`, required, Standard `{name}_{ausgang}`) | `[]` | „Je Ausgang ein Profil; alle Ausgänge entstehen in einem Lauf“ |
| `encoder` | Encoder | select `Automatisch`, `CPU` | `Automatisch` | „Automatisch nutzt NVENC, wenn Worker und Profil es können“ |

- Platzhalter der Muster: `placeholders: ["name", "profil", "ausgang"]` an `target` und `name_pattern`; `profil` = Name des Profils, `ausgang` = Name des Ausgangs; dazu wie bisher Metadaten. `{rendition}` entfällt.
- `validate_settings(settings, *, allow_empty: bool = False)`, Texte wörtlich: „1 bis 8 Ausgänge“ (bei `allow_empty` 0 bis 8), „Ausgang {n}: Kennung ungültig“, „Ausgang {n}: Name fehlt“, „Ausgang {n}: Name doppelt: {name}“, „Ausgang {n}: Profil fehlt“, „Ausgang {n}: Ordner fehlt“, „Ausgang {n}: Dateiname fehlt“, „Ausgang {n}: {Musterfehler}“; `encoder`: „Ungültige Auswahl“. Mit `allow_empty` erzeugen leere Pflichtwerte (leerer Text, `null`, leere Liste) keinen Fehler. `validate_profile_refs`: „Ausgang {n}: Profil unbekannt“, „Ausgang {n}: Profil passt nicht zum Baustein“.

## 5 Ablauf je Asset

1. ffprobe wie bisher. „Abgelehnt“ mit Log „Abgelehnt: {Grund}“: „Datei nicht lesbar: {letzte Zeile}“, „Weder Bild noch Ton“, „Bildgröße unbekannt“ (nur mit Videostrom), „Dauer unbekannt“. „Kein Videobild“ entfällt.
2. Je Ausgang: Ordner = `render_pattern(target)` (fehlende Ordner unter `static_base` anlegen), Name = `render_pattern(name_pattern, extra={"profil", "ausgang"})` + Endung des Containers (`.mp4`, `.mov`, `.mxf`, `.m4a`, `.wav`). Musterfehler: „Fehler“ mit „Ausgang {Ausgang}: {Musterfehler}“.
3. Namenskonflikt still lösen: Ist das Ziel vorhanden oder im selben Lauf schon vergeben (Vergleich mit `casefold()`), gilt `{name}_1`, `{name}_2` … (erste freie Nummer). Das Ziel wird nie überschrieben: Transcode reserviert den Namen mit `os.open(ziel, O_CREAT | O_EXCL)` (scheitert er, nächste Nummer) und ersetzt die Reservierung mit `os.replace` durch die Teil-Datei; bei Stopp oder Fehler werden eigene Reservierungen und bereits veröffentlichte Ausgänge des Laufs entfernt. Vor `os.replace` und vor jedem Entfernen prüft Transcode, dass die Datei noch die eigene ist (Fingerabdruck `st_dev`, `st_ino`, `st_size`, `st_mtime_ns`); eine fremde Datei wird nie überschrieben oder gelöscht (verlorene Reservierung → nächste Nummer). Das kurze Restfenster zwischen Prüfung und Dateioperation ist portabel nicht schließbar und akzeptiert.
4. Encoder je Ausgang: NVENC nur bei `Automatisch`, H.264 mit 8 Bit oder H.265, progressiv und erfolgreicher NVENC-Prüfung für diesen Codec (`h264_nvenc` bzw. `hevc_nvenc`, Ergebnis je ffmpeg-Pfad und Codec zwischengespeichert); sonst CPU. Erkannter dauerhafter NVENC-Fehler (dauerhafter Fehler, NVENC lief, ffmpeg-Fehlerausgabe enthält `nvenc` oder `cuda`, ohne Groß-/Kleinschreibung): der Lauf wird einmal mit CPU für alle Ausgänge wiederholt (Log „NVENC nicht nutzbar, weiter mit CPU: {Meldung}“). Jeder andere dauerhafte Fehler beendet den Lauf ohne zweiten Lesevorgang.
5. Ein ffmpeg-Lauf für alle Ausgänge mit einem Lesevorgang der Quelle (Martin). Kein Nachrechnen einzelner Ausgänge. Scheitert der Lauf, ist der ganze Lauf „Fehler“; alle Teil-Dateien des Laufs werden gelöscht. Wartestellen, Stopp, Hänger, Versuchsregel und dauerhafte Fehler wie [transcode.md](transcode.md). Fortschritt wird entkoppelt gemeldet (nur der neueste Wert); Stopp, Hängerprüfung und Abschluss warten nie auf die Meldung oder auf das Ende der Fortschritts-Pipe – maßgeblich ist das Prozessende.
6. Fehlertext: Nennt die ffmpeg-Meldung genau einen Ausgang (Teil-Datei-Pfad oder `out#{i}`), „Ausgang {Ausgang} (Profil {Profil}) fehlgeschlagen: {Meldung}“, sonst „Transcode fehlgeschlagen: {Meldung}“. Das Quell-Asset läuft über „Fehler“ statt über „Original“; ein erneuter Lauf rechnet alle Ausgänge neu.
7. Erfolg: Ausgang `original`, Log „Transcode fertig: {n} Ausgänge“, je Ausgang `SpawnedAsset(path, output=<id>, log=("Ausgang {Ausgang} (Profil {Profil}, {NVENC|CPU}) aus {quelle}",), metadata={"ausgang": name, "profil": profilname})`.

## 6 Bild (`marathon/modules/transcode/plan_video.py`)

- Kein Deinterlacing; das bisherige `bwdif` entfällt. Die Bildrate bleibt die der Quelle.
- Quelle mit Video: Halbbildart der Quelle aus `field_order` (`tt`/`tb` = oberes zuerst, `bb`/`bt` = unteres zuerst, sonst progressiv).
  - Ziel progressiv: normal skalieren; interlaced Quellen behalten eingebrannte Halbbilder (Martin).
  - Ziel interlaced, Quelle progressiv: PsF; normal skalieren, `setfield=tff|bff`.
  - Ziel interlaced, Quelle interlaced gleicher Reihenfolge: halbbildweise skalieren (`scale=…:interl=1`), `setfield`.
  - Ziel interlaced, Quelle mit anderer Reihenfolge: `PlanError` „Halbbild-Reihenfolge der Quelle passt nicht zum Profil {Profil}“; das Asset läuft ohne ffmpeg-Lauf über „Fehler“.
- Bildgröße: Fest = `width`×`height` mit Einpassung; Wie Quelle = Größe der Quelle (ungerade Werte auf die nächste gerade Zahl abgerundet), keine Einpassung; DNxHD = 1920×1080 mit `video.dnxhd_fit` (Einpassen oder Füllen). Einpassen wie bisher `fit` + `pad`; Füllen = proportional bis der Rahmen voll ist, mittig beschneiden (gerade Werte); Strecken = auf den Rahmen skalieren. Immer `setsar=1/1`.
- Farbraum BT.709 wie bisher (`in_color_matrix=auto:out_color_matrix=bt709` und Tags); Wie Quelle: keine Wandlung, bekannte Farbangaben der Quelle als Tags.
- Pixelformat: H.264/H.265 8 Bit `yuv420p`, 10 Bit `yuv420p10le`; ProRes `yuv422p10le` (4444: `yuv444p10le`); DNxHD `yuv422p` bzw. `yuv422p10le` bei `x`; DNxHR LB/SQ/HQ `yuv422p`, HQX `yuv422p10le`, 444 `yuv444p10le`.
- Codec-Argumente: H.264 CPU `libx264 -profile:v high|high10 -preset {cpu_preset}`, NVENC `h264_nvenc -profile:v high -preset {nvenc_preset} -tune {nvenc_tune}`; H.265 CPU `libx265 -profile:v main|main10 -preset {cpu_preset}`, NVENC `hevc_nvenc -profile:v main|main10 …`, bei MP4/MOV `-tag:v hvc1`. Variable Bitrate `-b:v -maxrate -bufsize` (NVENC `-rc vbr`), Konstante Bitrate `-b:v -minrate -maxrate` = Bitrate und `-bufsize` (NVENC `-rc cbr`), Konstante Qualität CPU `-crf {q}`, NVENC `-rc vbr -cq {q} -b:v 0`. ProRes `prores_ks -profile:v 0|1|2|3|4 -vendor apl0`. DNxHD `dnxhd -b:v {Bitrate}M`. DNxHR `dnxhd -profile:v dnxhr_lb|dnxhr_sq|dnxhr_hq|dnxhr_hqx|dnxhr_444`. Interlaced: `-flags +ildct+ilme`, bei libx264 `-x264-params tff=1` bzw. `bff=1`, `-field_order tt|bb`; progressiv `-field_order progressive`.
- DNxHD prüft die Bildrate der Quelle (Toleranz 0,01) und die Halbbildart gegen die Klasse: `PlanError` „DNxHD {Klasse} passt nicht zur Bildrate der Quelle ({fps})“; das Asset läuft ohne ffmpeg-Lauf über „Fehler“.
- Quelle ohne Video, Profil mit Video: Schwarzbild `color=c=black:s={B}x{H}:r={fallback_fps}:d={dauer}` (Größe: Fest bzw. Ersatzwerte bzw. 1920×1080 bei DNxHD), dann dieselbe Kette.
- Timecode: Wie Quelle = erster gültiger Timecode der Quelle (Format, sonst Videostrom; gültig wie `timecode.value`: `HH:MM:SS:FF` oder `HH:MM:SS;FF`), keiner gültig → ohne Timecode, Neu = `timecode.value`; `-timecode {tc}`, bei MP4/MOV zusätzlich `-write_tmcd 1`. Metadaten: `metadata = false` `-map_metadata -1 -map_chapters -1`, sonst `-map_metadata 0`.

## 7 Ton (`marathon/modules/transcode/plan_audio.py`)

- Kanäle der Quelle in Reihenfolge über alle Tonspuren (Spur 1 Kanal 1, 2 …, dann Spur 2 …); alle Spuren mit `aresample={sample_rate}` und bei mehreren `amerge`.
- Erste Kanäle: `N = tracks × (2 bei Stereo, 1 bei Mono)`; Ausgabespur `t` erhält die Quellkanäle `t×k … t×k+k-1`; fehlende Kanäle sind digital stumm (`0*c0`). Keine Mischung (Martin: 6 Kanäle, 1 Stereospur = Kanäle 1 und 2).
- Mischung zu Stereo: bisherige Gewichte `downmix_gains` (zieht von `plan.py` nach `plan_audio.py`), eine Stereospur.
- Quelle ohne Ton, Profil mit Audio: Spuren nach Profil, digital stumm (`anullsrc=r={sample_rate}:cl=mono`, Dauer der Quelle) (Martin).
- WAV: ein Stream mit allen `N` Kanälen (`pan=mono`, `pan=stereo`, ab 3 Kanälen `pan={N}C` ohne feste Kanalbedeutung); sonst je Spur ein Stream.
- Codec: AAC `-c:a aac -b:a {bitrate}`; PCM 16 Bit `pcm_s16le`, 24 Bit `pcm_s24le` (MOV und MXF `pcm_s24le`/`pcm_s16le` ebenso); `-ar {sample_rate}`. Ohne Audio im Profil keine Tonspur (`-an`); ohne Video `-vn`.

## 8 Presets und Pflichtfelder

- Setting- und Spalten-Spezifikationen kennen `required: true` (optional).
- Preset speichern ruft `validate_settings(settings, allow_empty=True)` auf, wenn der Baustein den Parameter kennt; sonst wie bisher. „Profil fehlt“ verhindert das Speichern eines Presets nicht mehr; unbekannte Profile weiter schon.
- Sperren oder Ausblenden einer Pflichteinstellung ohne Wert (leerer Text, `null`, leere Liste oder eine leere Pflichtspalte in einer Zeile): `422` „{Label}: Sperren und Ausblenden nur mit Wert“.
- Preset-Panel (Seite „Module“): leere Pflichtfelder ohne rote Umrandung und ohne Fehlertext; andere Fehler wie bisher. Schloss und Auge einer leeren Pflichteinstellung sind gesperrt (Tooltip „Erst einen Wert eintragen“).
- Modul im Workflow: leere Pflichtfelder (auch Zellen von Ausgängen) rot umrandet; Fehler wie bisher „Einstellungen prüfen: {Namen}“.

## 9 Oberfläche

- **Profilmaske** (Seite „Module“ und Editor, ein Bauteil): „Name“, bei mehreren Profilarten „Art“, dann die `top`-Checkboxen in einer Zeile, dann die Abschnitte mit den sichtbaren Feldern; `info`-Felder schreibgeschützt. „Anlegen“/„Speichern“ gesperrt, solange `video.enabled` und `audio.enabled` beide aus sind. Gesendet werden nur sichtbare Werte. Heutige Panelbreite; die Maske scrollt senkrecht.
- **Profil anlegen im Editor:** Die Auswahl „Profil“ eines Ausgangs zeigt die verwendbaren Profile, „Kein Profil“ und als letzten Eintrag „Neues Profil“. Das wechselt den Inhalt des Seitenpanels zur Profilmaske mit der Kopfzeile „← {Modulname}“ (zurück ohne Speichern) und „Anlegen“/„Abbrechen“. Nach „Anlegen“ zeigt das Panel wieder das Modul; der Ausgang trägt das neue Profil (Stand 1). Ungespeicherte Moduleinstellungen bleiben erhalten.
- **Ausgänge** (`layout: "blocks"`): je Ausgang ein Block mit „Name“, Pfeil hoch, Pfeil runter (an den Enden gesperrt), Papierkorb, darunter „Profil“, „Ordner“ (mit Datei-Dialog) und „Dateiname“; darunter „Ausgang hinzufügen“. Ein verschobener Block leuchtet 1 s auf. Wählt man ein Profil und ist der Name leer oder gleich dem Namen des bisherigen Profils, wird der Name zum Profilnamen. Kennung bleibt bei Umbenennen und Profilwechsel.
- **Platzhalter-Eingabe** (Bauteil für Felder mit `pattern: true`): `<` öffnet die Auswahl der `placeholders` (dazu bekannte Metadaten, falls das Feld sie anbietet); Weitertippen filtert (Anfang, `casefold()`), Tab springt durch die Treffer, Enter trägt `{key}` ein und entfernt `<` und den getippten Text, Esc schließt. Ein eingetragener Platzhalter erscheint als oranger, anklickbarer Text (`key`); Klick öffnet die Auswahl zum Ersetzen, Rücktaste entfernt ihn ganz. Gespeichert wird der Text mit `{key}`; `<` wird nie gespeichert. Gilt in diesem Release für Ordner und Dateiname der Transcode-Ausgänge.
- **Ausgänge in Schichten** (ersetzt Block „Original“ und Ausgangs-Knoten, [ui.md](ui.md), Release B, B2), für Bausteine mit Ausgang `original` (Transcode, Kopieren) oder mit Ausgängen aus Einstellungen (`outputs_from`); ohne `original` beginnt die erste Zeile mit dem ersten übrigen Ausgang: Unter dem Modul stehen Zeilen mit je zwei Ausgängen; linke Zelle mit Anschluss links, rechte Zelle mit Anschluss rechts, je Zelle Label und Zähler. Obere Schichten: zuerst „Original“ (immer links in der ersten Zeile), dann die übrigen Ausgänge (Ausgänge aus Einstellungen in Listenreihenfolge, bei Kopieren „Erfolg“), von links nach rechts und zeilenweise. Unterste Schicht: „Abgelehnt“ und „Fehler“ (soweit vorhanden). Änderungen der Ausgänge erscheinen sofort; Verbindungen hängen an der Ausgangskennung und wandern mit. `_layout` wird nicht mehr gelesen und nicht mehr geschrieben, auch nicht beim Anwenden oder Übernehmen eines Presets.
- „Neues Preset“ und „Neues Profil“ bleiben beide hervorgehoben (Martin).

## Abnahmekriterien

- Auf der Seite „Module“ zeigt Transcode die Tabelle „Profile“ und „Neues Profil“, auch ohne vorhandene Profile.
- Ein Profil ohne Video und Audio lässt sich nicht speichern; ausgeschaltete Streams zeigen keine Optionen.
- Ein Transcode mit den Ausgängen „Proxy“ (H.264, MP4) und „Master“ (DNxHD 185x, MXF) erzeugt aus einer 25p-Quelle in einem Lauf zwei Dateien; eine 24p-Quelle endet mit „DNxHD 185x passt nicht zur Bildrate der Quelle (24)“ über „Fehler“ ohne Dateien.
- Ein Preset mit leerem Ordner lässt sich speichern, ohne rote Umrandung; im Workflow ist das Feld rot und der Workflow startet nicht.
- Ein Ausgang mit Muster `<pro` + Tab + Enter ergibt `{profil}` und zeigt „profil“ orange.
