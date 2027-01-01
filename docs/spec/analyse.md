# Analyse

## Bedienung

„Analyse“ ist ein Worker-Baustein der Kategorie „Medien“. Er misst die Datei des Assets nach dem „Messplan“ des Presets. Im Messplan fügst Du Zeilen mit „Messung hinzufügen“ ein und wählst je Zeile eine Messart und das dazugehörige Profil. Die Messungen laufen in der eingetragenen Reihenfolge.

Verfügbare Messarten und Profilbezeichnungen:

| Messart | Profil |
|---|---|
| `stream_specs` | Stream-Eigenschaften |
| `digital_silence` | Digitale Stille |
| `audible_sound` | Hörbarer Ton |
| `sound_quality` | Tonqualität |
| `channel_compare` | Kanalvergleich |
| `black_bars` | Schwarzränder |
| `field_scan` | Feldabtastung |
| `reference_frame` | Referenzbild |

Eine Messplanzeile braucht ein zum Messart-Schlüssel passendes Profil. Die Profilmaske zeigt die dafür verfügbaren Felder. Unter anderem gibt es beim Profil „Stream-Eigenschaften“ die Felder „Stream“ und „Bitrate-Quelle“, bei „Digitale Stille“ „Schwelle“ und „Fenster“, bei „Hörbarer Ton“ „Schwelle“, „Mindestdynamik“ und „Fenster“, bei „Feldabtastung“ „Maximale Bilder“ sowie beim Profil „Referenzbild“ „Referenzordner“, „Referenzdatei“ und „Suchdauer“.

Die Messart `reference_frame` läuft ausschließlich, wenn sie im Messplan konfiguriert ist; sie benötigt keine besondere Asset-Kennzeichnung. Eine Vorspanntafel (FFE) kann als fachliches Anwendungsbeispiel dienen. Der Befund liegt unter `metadata.analysis.reference_frame` und enthält `similarity` (gemessene Ähnlichkeit), `time_s` (Zeitpunkt) und `samples` (Stichprobenzahl); er ist kein Trefferurteil.

Der Baustein hat die festen Ausgänge „Gemessen“ und „Fehler“. „Gemessen“ bedeutet, dass die strukturierten Messungen abgeschlossen sind; es ist kein Qualitätsurteil. „Fehler“ bedeutet, dass die Messung nach allen Versuchen nicht möglich war. Analyse enthält keine Sollbewertung, keine Profil-Ausgänge und keine Auswahl eines Folgeprofils. Ein nachfolgendes QC-/Wenn-Modul entscheidet später anhand der Messdaten.

## Messbericht und Daten

Die Messwerte werden strukturiert unter `assets.metadata.analysis` gespeichert. Im Asset-Detail erscheint derselbe Befund als „Messbericht“; die Tabelle zeigt die Spalten „Messbereich“, „Spur“, „Kanal“, „Messgröße“ und „Wert“. Andere Metadaten bleiben davon getrennt. Der Bericht ist am Asset verfügbar, auch wenn der Ausgang „Gemessen“ nicht mit einem Folgemodul verbunden ist.

Bei einer erneuten erfolgreichen Messung derselben aktuellen Datei ersetzt das neue Ergebnis den bisherigen `analysis`-Befund vollständig; Messwerte werden nicht feldweise mit älteren Befunden vermischt. Fehlerhafte, abgebrochene oder zu einer überholten Dateiversion gehörende Ergebnisse veröffentlichen keinen neuen Befund. Eine durch ein Modul belegte Inhaltsänderung macht den bisherigen Befund für die aktuelle Datei bis zur Neumessung ungültig; diese Regel gilt auch für In-place-Schreiber. Einen In-place-Schreiber gibt es in diesem Release nicht. Nicht beobachtete externe Dateiänderungen erkennt Analyse nicht selbst; daraus folgt keine pauschale Erkennungsgarantie, und dieser Vertrag führt kein zusätzliches Worker-Signal ein. Bei einem erkannten Watchfolder-Ersatz bleibt der bisherige Analysebefund am alten Asset als historischem Asset. Die neu erfasste Datei erhält eine neue Asset-ID und übernimmt den Analysebefund nicht. Auch ein sonst neu erzeugtes Asset übernimmt `analysis` nicht automatisch.

Eine fehlende erwartete Tonspur ist ein Messbefund. Eine unlesbare Mediendatei ist dagegen ein technischer Fehler und wird über „Fehler“ ausgegeben. Analyse selbst beurteilt nicht, ob ein Messbefund fachlich akzeptabel ist.

## Geltungsbereich

Der laufende Release verarbeitet neue Assets. Alte Analyse-Workflows oder Berichtsformate werden nicht migriert; es gibt keine Empfehlung, alte Analyse-Workflows zu übernehmen.
