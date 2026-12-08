# Metadaten, Muster und Herkunft

Release A, Teil R1. Datenmodell: vorhandene Spalte `assets.metadata` (kein neues Datenmodell); Herkunft ab Migration `0006` ([database.md](database.md)).

## Metadaten im Job

- Der Worker erhält je Asset zusätzlich `metadata` (das vollständige Objekt aus `assets.metadata`, `{}` wenn leer). Worker-Protokoll 3 bleibt; das Feld ist optional, ältere Clients ignorieren es.
- `ModuleJob` (`marathon/modules/_job.py`) erhält das letzte Feld `metadata: Mapping[str, Any]` (Standard leeres Mapping). Positionsaufrufe bleiben gültig.
- `ModuleResult` und `SpawnedAsset` erhalten das letzte Feld `metadata: Mapping[str, Any] | None = None`.
- Ergebnis an den Server: `metadata` (Objekt, nur bei Änderungen) und je Eintrag in `spawned` ebenfalls `metadata`.

## Metadaten schreiben (Server)

- Schlüssel: `^[a-z][a-z0-9_]{0,63}$`, sonst Modulfehler „Ungültiger Metadaten-Schlüssel: {key}“. `path` und `source_path` darf ein Modul nicht über `metadata` setzen („Metadatum nicht erlaubt: {key}“); der Dateipfad ändert sich nur über `asset_path`.
- Werte: `str`, `int`, `float`, `bool`; `None` entfernt den Schlüssel. Andere Werte: „Ungültiger Metadaten-Wert: {key}“.
- Ein ungültiges Metadaten-Ergebnis wird wie ein Modulfehler behandelt (Ausgang `error`, sonst fehlgeschlagen); nichts davon wird geschrieben.
- Reihenfolge beim Übernehmen eines Ergebnisses: Logzeilen, `asset_path`, `metadata`, neue Assets, Weiterleitung.
- Jede tatsächliche Änderung (alter ≠ neuer Wert) erhält einen Historieneintrag `info` am Modul: `Metadatum „{key}“: {alt} → {neu}`; ein fehlender Wert erscheint als `–`. Unveränderte Werte erzeugen keinen Eintrag (E2).

## Herkunft neuer Assets

- Ein neues Asset (`spawned`) übernimmt die Metadaten des Ursprungs ohne `path` und `source_path`, darüber `spawned.metadata`, darüber `path` (E14: wie „Original“ beim Kopieren). Das gilt für alle Module, auch für `copy_file`.
- Es erhält `parent_asset_id` (Ursprungs-Asset), `origin_module_id` (Modul des Jobs) und `origin_output_id` (Ausgang des neuen Assets).
- Ursprung eines Assets aus dem Watchfolder: `parent_asset_id = NULL`.

## Muster

Ein Helfer für alle Module: `marathon/modules/_pattern.py` (E3).

- Platzhalter `{schlüssel}` mit `schlüssel` nach `^[a-z][a-z0-9_]{0,63}$`; `{{` und `}}` stehen für eine wörtliche Klammer. Jede andere Klammer ist ein Syntaxfehler.
- Feste Platzhalter: `{name}` = Dateiname des Assets ohne Endung, `{ext}` = Endung ohne Punkt. Module dürfen weitere feste Platzhalter übergeben (Transcode: `{rendition}`). Feste Platzhalter haben Vorrang vor gleichnamigen Metadaten.
- Wert: `str` mit Inhalt nach `strip()`, `int` oder `float` (nicht `bool`); sonst gilt der Wert als fehlend.
- Fehlender oder leerer Wert: `PatternError` „Muster: Wert fehlt für „{key}““; das Modul meldet den Ausgang „Fehler“ mit dieser Zeile im Log.
- Syntaxfehler: „Muster: ungültige Klammer an Stelle {n}“ (n ab 1) bzw. „Muster: ungültiger Schlüssel „{key}““.
- In eingesetzten Werten werden `<>:"/\|?*` und Steuerzeichen (< 32) zu `_` (E9). Der feste Text des Musters bleibt unverändert.

Schnittstelle:

```python
class PatternError(ValueError): ...
def has_pattern(text: str) -> bool                      # enthält mindestens einen Platzhalter
def pattern_keys(pattern: str) -> list[str]            # Platzhalter in Reihenfolge, ohne Duplikate; PatternError bei Syntaxfehler
def validate_pattern(pattern: str) -> str | None       # Fehlertext oder None
def render_pattern(pattern: str, metadata: Mapping[str, Any], file_path: str | None,
                   extra: Mapping[str, str] | None = None) -> str
def static_base(path: str) -> str                       # Teil vor dem ersten Platzhalter bis zum letzten \ oder /
def check_name_text(pattern: str) -> str | None          # „Ungültiges Zeichen: x“ / „Steuerzeichen nicht erlaubt“ im festen Text eines Dateinamens
```

## Muster in Kopieren, Verschieben und Umbenennen

- `copy_file` und `move_file`: Der Zielordner (`target`) darf Platzhalter enthalten; neue Einstellung `name_pattern` („Dateiname“, Text, Standard leer, Hilfe „Leer = Originalname, z. B. {identifier}__{title}.{ext}“).
- Zielordner mit Platzhalter: `static_base(target)` muss als Ordner existieren, sonst „Zielordner nicht gefunden: {pfad}“; fehlende Ordner darunter werden angelegt (E9). Liegt der erzeugte Ordner nicht unterhalb von `static_base` (etwa durch `..` im festen Text): „Zielordner außerhalb der statischen Basis: {pfad}“. Ohne Platzhalter gilt wie bisher: Der Ordner muss existieren.
- Ein erzeugter Dateiname, der leer, `.` oder `..` ist, ergibt „Fehler“ mit „Ungültiger Dateiname: {name}“.
- Vorhandene Ziele werden nie überschrieben (Ausgang „Fehler“); `copy_file` mit „Namenskonflikt lösen“ hängt wie bisher `_1`, `_2` … an.
- `rename_file`: neue Einstellung `pattern` („Muster“, Text, Standard leer, Hilfe „Ersetzt den ganzen Dateinamen, z. B. {identifier}__{title}.{ext}“). Muster zusammen mit Präfix oder Suffix: Feldfehler an `pattern` „Muster oder Präfix/Suffix, nicht beides“. Alles leer: Feldfehler an `prefix` „Präfix, Suffix oder Muster angeben“.
- `validate_settings` prüft Muster mit `validate_pattern` (Feldfehler wörtlich) und den festen Text von Dateinamen mit `check_name_text`.

## Baustein „Metadaten setzen“

- `id = "set_metadata"`, Name „Metadaten setzen“, Kategorie „Daten“, Icon `tag`, `execution = "engine"`, `instant = True`, `has_input = True`, `sort_order = 65`.
- Beschreibung: „Setzt Metadaten des Assets auf feste Werte oder Muster.“
- Ausgänge: `success` „Erfolg“ („Metadaten sind gesetzt“), `error` „Fehler“ („Ein Wert für das Muster fehlt“).
- Einstellung `entries` („Einträge“, Typ `rows`, Standard `[]`, `add_label` „Eintrag hinzufügen“, Spalten `key` „Schlüssel“ (Text) und `value` „Wert“ (Text, Hilfe „Fester Wert oder Muster, z. B. {collection}_{name}“)).
- Prüfung: Liste mit mindestens einem Eintrag („Mindestens ein Eintrag“); je Eintrag `key` nach der Schlüsselregel („Eintrag {n}: Schlüssel ungültig“), nicht `path`, `source_path`, `name`, `ext` („Eintrag {n}: Schlüssel {key} ist reserviert“), eindeutig („Eintrag {n}: Schlüssel doppelt: {key}“); `value` ist Text mit gültigem Muster („Eintrag {n}: {Fehler}“).
- Ausführung: sofort in der Engine (siehe [engine.md](engine.md), „Sofort-Module“). Alle Werte werden zuerst berechnet; fehlt ein Wert, wird nichts geschrieben und das Asset geht über „Fehler“.
