# Tasks – Asset-Aufbewahrung & Modul Analyse

## Globale Vorgaben

- `app_version = "2.0.0"` unverändert beibehalten.
- Asset-Aufbewahrung API-Objekt: `{"enabled": bool, "unit": "days" | "weeks" | "months" | "unlimited" | null, "value": int | null}`; Zahlenbereich `1` bis `9999` (maximal 4 Ziffern); bei `unlimited` ist `value` zwingend `null` und das Eingabefeld leer (`""`) und deaktiviert; ohne Checkbox (`enabled = false`) sofortige Bereinigung nach Abschluss.
- Analyse-Modul: `icon = "help"`, einzige Profilart `kind = "analyse"` (Label `"Analyse-Profil"`), Spalte `"Art"` auf der Seite `"Module"` entfällt, `Art` (`key = "tool"`) im Profil jederzeit änderbar.
- Die 6 Auswahlwerte von `tool` (`Art`) lauten wie bei `Transcode` direkt auf Deutsch: `"Bitrate"`, `"Tonpegel"`, `"Kanalvergleich"`, `"Schwarzränder"`, `"Halbbild-Erkennung (Interlace)"`, `"Referenzbild"`.
- `Bitrate` schreibt je gewählter Spur ausschließlich `{track_index, stream_index, bitrate_bps}`.
- UI-Regelwerk `docs/spec/ui-rules.md` (Tokens aus `tokens.css`, Knöpfe nur über `Button.tsx`, Checkboxen statt Radiobuttons/Slider, keine Unterstreichung) ist verbindlich.

## Pakete

| ID | Paket | Dateien | Abhängig von | Modus | Review | Status |
|---|---|---|---|---|---|---|
| T1 | Asset-Aufbewahrung: Migration 0018, Fristrechnung, DB & API | `marathon/server/db/migrations/versions/0018_asset_retention_units.py`, `marathon/server/asset_retention.py`, `marathon/server/db/asset_retention_writes.py`, `marathon/server/db/workflow_writes.py`, `marathon/server/db/queries.py`, `marathon/server/api/workflows.py`, `tests/test_asset_retention*.py`, `tests/test_api_workflow_asset_retention_read.py`, `tests/test_api_workflows.py`, `tests/test_db_migrations.py`, `tests/test_db_dump.py` | – | direct | B | fertig |
| T2 | Asset-Aufbewahrung: UI-Komponente & gemeinsame Typen | `ui/src/data/types.ts`, `ui/src/components/Icon.tsx`, `ui/src/lib/asset_retention.ts`, `ui/src/features/workflows/AssetRetentionFields.tsx`, `ui/src/features/workflows/AssetRetentionFields.css`, `ui/src/pages/WorkflowsPage.tsx`, `ui/src/lib/workflow_form_changes.ts`, `ui/tests/workflow_asset_retention.test.mjs`, `ui/tests/workflow_form_changes.test.mjs`, `ui/tests/icon.test.mjs` | – | direct | A | Prüfung |
| T3 | Profilfeld-Vertrag (`file`, `tooltip`) & Worker-Pfadübersetzung für Profile | `marathon/modules/__init__.py`, `marathon/modules/_profile_fields.py`, `marathon/server/engine/path_translation.py`, `marathon/server/engine/share_reach.py`, `tests/test_profile_fields.py`, `tests/test_path_translation.py`, `tests/test_share_reach.py` | – | direct | A | Prüfung |
| T4 | Analyse-Profilspezifikation, Modul-Deskriptor (`help`, `allow_empty`) & Metadatenschema | `marathon/modules/analyse/profile_spec.py`, `marathon/modules/analyse/__init__.py`, `marathon/common/analysis_metadata.py`, `marathon/server/db/profile_writes.py`, `tests/test_module_analyse_descriptor.py`, `tests/test_analysis_metadata.py`, `tests/test_module_analyse.py`, `tests/test_api_profiles.py`, `tests/test_profile_writes.py`, `tests/test_locked_profile_revisions.py`, `tests/test_presets_schema.py` | T3 | direct | A | Prüfung |
| T5 | Analyse: Paralleles `MediaAccess`, `measurement_run.py` & Messart `Bitrate` | `marathon/modules/analyse/media.py`, `marathon/modules/analyse/measurement_run.py`, `marathon/modules/analyse/stream_specs.py`, `tests/test_module_analyse_media.py`, `tests/test_analysis_measurement_run.py`, `tests/test_module_analyse_stream_specs.py` | T4 | direct | B | läuft (minizilla_9) |
| T6 | Oberfläche: Feld-Tooltips, `file`-Feld im `FormField`, Profiltabelle ohne „Art“, Messplan-Zeilen & Messbericht | `ui/src/data/types.ts`, `ui/src/components/FormField.tsx`, `ui/src/components/FormField.css`, `ui/src/components/RowsField.tsx`, `ui/src/features/profiles/ProfileForm.tsx`, `ui/src/features/profiles/ProfilePanel.tsx`, `ui/src/features/workflow-editor/ModuleSettingsPanel.tsx`, `ui/src/pages/ModulesPage.tsx`, `ui/src/lib/profiles.ts`, `ui/src/lib/analysis_measurements.ts`, `ui/tests/profiles.test.mjs`, `ui/tests/analysis_measurements.test.mjs`, `ui/tests/modules_page_b4.test.mjs` | T2, T3 | direct | A | Prüfung |
| T7 | Analyse: Vereinheitlichtes Tool `Tonpegel` & erweiterter `Kanalvergleich` mit Stichproben | `marathon/modules/analyse/advanced_audio.py`, `marathon/modules/analyse/digital_silence.py`, `marathon/modules/analyse/_spectrum.py`, `tests/test_analysis_advanced_audio.py`, `tests/test_module_analyse_digital_silence.py`, `tests/test_module_analyse_audible_sound.py`, `tests/test_module_analyse_sound_quality.py` | T4, T5 | direct | A | Prüfung |
| T8 | Analyse: `Schwarzränder`, `Halbbild-Erkennung` & `Referenzbild` (PathRef + 4 Suchmodi) | `marathon/modules/analyse/picture_measurements.py`, `marathon/modules/analyse/field_scan.py`, `tests/test_analysis_picture.py`, `tests/test_analysis_field_scan.py`, `tests/test_analysis_release_acceptance.py` | T4, T5 | direct | A | Prüfung |
| T9 | Dokumentation (`docs/spec/`, `README.md`, `docs/approval.md`) | `docs/spec/analyse.md`, `docs/spec/workflows.md`, `docs/spec/profiles.md`, `README.md`, `docs/approval.md` | T6, T7, T8 | direct | A | läuft |

## Entscheidungen

- T1: `asset_retention` speichert `(asset_retention_enabled, asset_retention_unit, asset_retention_value)` mit Migration `0018`, die bestehende `default`-Workflows verlustfrei auf `3 Monate` überführt und neue Workflows ohne Aufbewahrung (`enabled = false`) anlegt – vermeidet unbeabsichtigte Löschung bestehender Bestände beim Upgrade.
- T2/T6: Die Union-Erweiterung `'file'` an `FieldSpec['type']` und `ProfileFieldSpec['type']` wandert geschlossen nach `T6` zusammen mit `FormField.tsx` und `ProfileForm.tsx` – hält `T2` dateifremd sauber und `tsc`-grün.
- T3/T4: `Referenzbild` nutzt den neuen Profilfeld-Typ `file` (`PathRef`) analog zu Modul-Pfadfeldern inkl. Server-/Worker-Pfadübersetzung – einheitlicher Datei-Dialog ohne getrennte Ordner-/Dateinamen-Felder.
- T4: Alle `select`-Optionen in `analyse/profile_spec.py` (inkl. `tool`) tragen wie in `transcode/profile_spec.py` direkt die deutschen Anzeigenamen, da `FormField.tsx` Optionswerte direkt anzeigt.
- T4/T5: `Stream-Eigenschaften` wird zu `Bitrate` umbenannt und schreibt ausschließlich `bitrate_bps` je gewählter Video-/Audiospur – gemäß Martins Festlegung.
