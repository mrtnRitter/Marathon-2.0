# Sammelpunkt und Löschen

Release A, Teil R5. Herkunft der Assets: [metadata.md](metadata.md) („Herkunft neuer Assets“); Engine-Regeln: [engine.md](engine.md).

## Sammelpunkt

- `id = "collect"`, Name „Sammelpunkt“, Kategorie „Steuerung“, Icon `merge`, `execution = "engine"`, `has_input = True`, `sort_order = 25`, keine Einstellungen.
- Beschreibung: „Hält das Asset an, bis alle aus ihm entstandenen Assets erledigt sind.“
- Ausgänge: `success` „Weiter“ („Alle entstandenen Assets sind erledigt“), `error` „Fehler“ („Ein entstandenes Asset ist fehlgeschlagen“).
- Entstandene Assets: alle Nachkommen über `parent_asset_id` (rekursiv, also auch Kopien von Proxys).
- Eintritt (nur in aktiven Workflows, wie beim Warten): Engine-Job mit `status = 'running'`, ohne Worker und ohne `wait_until`; Log „Sammelpunkt: wartet auf {n} entstandene Assets“.
- Tick-Schritt `collect` nach den wartenden und abgelaufenen Assets, in allen nicht gelöschten Workflows (auch pausierend oder pausiert): je laufendem Sammelpunkt-Job
  - ein Nachkomme `failed` oder `cancelled` → Job `succeeded`, Ergebnis `output_id = 'error'`, Historie „Entstandenes Asset fehlgeschlagen: {Name}“ (erstes nach `created_at`, `id`), Weiterleitung über `error`;
  - kein Nachkomme mehr `pending`, `in_progress` oder `on_hold` (oder keine Nachkommen) → Job `succeeded`, Weiterleitung über `success`, Historie „Alle entstandenen Assets erledigt“;
  - sonst bleibt der Job laufend.
- Ein Sammelpunkt-Job hält das Pausieren nicht auf: `finish_pausing` und `request_pause` zählen ihn nicht als aktiven Job. Stopp bricht ihn ab wie ein Warten-Job. Eine Höchstwartezeit gibt es nicht.

## Löschen

- `id = "delete_file"`, Name „Löschen“, Kategorie „Dateien“, Icon `trash`, `execution = "worker"`, `has_input = True`, `sort_order = 55`.
- Beschreibung: „Löscht die Datei oder den Ordner des Assets oder einen Pfad aus einem Metadatum – nur unterhalb des erlaubten Bereichs.“
- Ausgänge: `success` „Erfolg“ („Gelöscht“), `error` „Fehler“ („Nicht gelöscht“).

| Schlüssel | Label | Typ | Standard | Hilfe |
|---|---|---|---|---|
| `allowed_root` | Erlaubter Bereich | `path` | `""` | „Gelöscht wird nur unterhalb dieses Ordners“ |
| `source` | Was löschen | Auswahl `Datei oder Ordner des Assets`, `Pfad aus Metadatum` | `Datei oder Ordner des Assets` | |
| `metadata_key` | Metadatum | Text | `""` | „Schlüssel mit dem Pfad, z. B. restore_master“ |

- Prüfung: `allowed_root` mit `validate_path_ref`; `source` „Ungültige Auswahl“; bei `Pfad aus Metadatum` `metadata_key` nach der Schlüsselregel („Schlüssel fehlt oder ist ungültig“).
- Ausführung (alle Fehler → Ausgang „Fehler“ mit Log):
  1. Ziel: Pfad des Assets bzw. Wert des Metadatums (fehlt oder leer: „Metadatum fehlt: {key}“). Nicht absolut: „Pfad ist nicht absolut: {pfad}“.
  2. Beide Pfade normalisieren (`abspath`, `normpath`; Vergleich mit `normcase`). Das Ziel muss echt unterhalb des Bereichs liegen, nicht gleich ihm: „Außerhalb des erlaubten Bereichs: {pfad}“.
  3. Der Bereich muss ein vorhandener Ordner und keine Verknüpfung sein: „Erlaubter Bereich nicht gefunden: {pfad}“. Jeder Pfadteil unterhalb des Bereichs bis einschließlich Ziel darf keine symbolische Verknüpfung und keine Verzeichnisverbindung (Junction) sein: „Pfad enthält eine Verknüpfung: {pfad}“ (E10).
  4. Fehlt das Ziel: „Nicht gefunden: {pfad}“.
  5. Datei: löschen, Log „Gelöscht: {pfad}“. Ordner: rekursiv von unten löschen, ohne Verknüpfungen und Junctions zu folgen (sie werden als Eintrag entfernt, nicht ihr Ziel); `job.stop` zwischen den Einträgen prüfen; Log „Gelöscht: {pfad} ({n} Dateien)“. Scheitert das Löschen an einem Dateisystemfehler: „Löschen unvollständig: {fehler}“. Ein Stopp (`JobStopped`) wird nicht abgefangen; er bricht den Job ab wie bei jedem Baustein.
- Das Asset behält seinen Pfad in den Metadaten.

## Workflow der Abnahme

Watchfolder → Transcode (3 Renditions) → je Rendition Verschieben; „Original“ → Sammelpunkt → Löschen. Der Master wird erst gelöscht, wenn alle Proxys verschoben sind (Release B ergänzt das EditShare-Feld vor dem Sammelpunkt).
