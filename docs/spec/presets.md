# Presets

Das Schema ist in [database.md](database.md) beschrieben; der Menüeintrag ist in [ui.md](ui.md) eingeordnet.

## Modell und Sichtbarkeit

Ein Preset enthält Name, Beschreibung, Besitzer, Erstellungszeit und Änderungszeit. Beim Anlegen durch einen Nutzer gehört es diesem Nutzer; beim Anlegen durch einen Admin ist der Besitzer `null` und die Besitzeranzeige „Admin“. Gelöschte Nutzer hinterlassen Presets ohne Nutzer-Besitzer.

Es gibt keine Freigaben für Presets. Admins sehen alle Presets; normale Nutzer sehen nur die eigenen. Presets sind keinem Baustein gebunden. Wenn Bausteine Presets später nutzen, stehen alle Presets dieses Bausteins immer zur Verfügung (Transcode).

## API

`GET /api/v1/presets` erfordert eine Anmeldung und liefert:

```json
{"presets": [{"id", "name", "description", "owner", "updated_at"}]}
```

Die Einträge werden nach `name` mit `casefold()`, danach nach `id` sortiert. `owner` ist `{id, email, display_name}` oder `null`.

`POST /api/v1/presets` nimmt `{ "name": str, "description": str = "" }` an und gibt bei Erfolg `201` mit dem Eintrag aus der Liste zurück. Der getrimmte Name muss 1–100 Zeichen haben, sonst `422` „Name fehlt“ oder „Name ist zu lang (max. 100 Zeichen)“. Die getrimmte Beschreibung darf höchstens 2000 Zeichen lang sein, sonst `422` „Beschreibung ist zu lang (max. 2000 Zeichen)“. Namen müssen nicht eindeutig sein. Neue Presets sind für den Besitzer sichtbar; Admins besitzen neu angelegte Presets ohne Nutzer-Besitzer.

## Oberfläche

Die Seitenleiste führt „Presets“ direkt nach „Workflows“; die Route lautet `/presets`, das Icon `presets`. Die Seite heißt „Presets“ und bietet die Aktion „Neues Preset“. Die Tabelle hat die Spalten „Name“, „Beschreibung“, „Besitzer“ und „Geändert“. Ohne Einträge erscheint „Noch keine Presets“.

„Neues Preset“ öffnet ein Seitenpanel mit „Name“ und „Beschreibung“ sowie den Schaltflächen „Anlegen“ und „Abbrechen“. API-Fehler erscheinen am jeweiligen Feld; die Eingaben bleiben erhalten. Die Liste aktualisiert sich über den Live-Kanal.

## Abnahmekriterien

- Ein neu angelegtes Preset erscheint sofort in der Liste und erhält den passenden Besitzer.
- Nutzer sehen ausschließlich ihre eigenen Presets; Admins sehen alle.
- Presets haben keine Freigabe- oder Teilen-Funktionen.
