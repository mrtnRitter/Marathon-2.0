# Analyse und Asset-Aufbewahrung

## Globale Vorgaben

- Analyse befüllt strukturierte Metadaten am Asset; die neueste erfolgreiche Messung ersetzt dessen bisherigen Analysebefund.
- Keine Kompatibilität zu bestehenden Analyse-Workflows.
- Asset-Aufbewahrung: Standard drei Kalendermonate ab Abschluss, je Workflow konfigurierbar.
- Vertrag: `docs/spec.md`; laufender Fahrplan: `docs/mission.md`. Keine Produktivtests.

| ID | Paket | Dateien | Abhängig von | Modus | Review | Status |
|---|---|---|---|---|---|---|
| T1 | Projektgrundlagen und Dateikarte | `AGENTS.md` | – | direct | A | Prüfung |
| T2 | Strukturprüfung für den reservierten Analysebefund | `marathon/common/analysis_metadata.py`, `tests/test_analysis_metadata.py` | – | direct | B | läuft |
| T9 | Atomare Übernahme am Asset und Dateibindung | nach Dateikarte | T2 | direct | B | offen |
| T3 | Messplan und bestehende Stream-/Tonmessungen | nach Dateikarte | T1 | direct | B | offen |
| T4 | Bild-, FFE- und Kanalvergleichsmessungen | nach Dateikarte | T3 | direct | B | offen |
| T5 | Messbericht und Profilbedienung | nach Dateikarte | T9, T3 | direct | B | offen |
| T6 | Asset-Aufbewahrung: Workflow-Eigenschaft und Datenmodell | nach Dateikarte | T1 | direct | B | offen |
| T7 | Asset-Aufbewahrung: sichere Bereinigung und Wiedererkennung | nach Dateikarte | T6 | direct | B | offen |
| T8 | Integration und Nutzungsdokumentation | nach Dateikarte | T3–T7, T9 | direct | B | offen |

## Entscheidungen

- T2: Nur `analysis` wird vollständig ersetzt; keine Änderung fremder Metadaten. Fehler oder verspätete alte Ergebnisse ersetzen nichts.
- T6: Drei Kalendermonate statt 90 Tagen; Upgrade ohne automatische Löschung alter abgeschlossener Assets.
