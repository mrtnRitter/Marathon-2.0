# Zugangsdaten für Dateiserver

Release Profile & Presets (Martin: Eingabe im UI, Speicherung in der Datenbank). Bisher speichert Marathon keine Zugangsdaten für Freigaben: Server und Worker greifen mit dem Windows-Konto zu, unter dem sie laufen; Linux über eingehängte Freigaben ([path-mapping.md](path-mapping.md)).

## Grundsätze

- Zugangsdaten gehören zu einem eingetragenen **Dateiserver** (`folder_dialog.servers`, [file-dialog.md](file-dialog.md)), nicht zu einer einzelnen Freigabe: Windows erlaubt je Server und Anmeldesitzung nur ein Konto (Fehler 1219).
- Ein UNC-Pfad `\\host\…` gehört zu dem Dateiserver, dessen `address` ohne Groß-/Kleinschreibung gleich `host` ist. Andere Namen desselben Rechners (FQDN, IP) gelten als anderer Server.
- Wirkung nur unter Windows (Server-Prozess, Server-Worker, Worker-Client). Unter Linux bleiben eingehängte Freigaben maßgeblich; Zugangsdaten werden dort weder gesendet noch verwendet.
- Passwörter liegen nur in der Datenbank (Tabelle `settings`, Schlüssel `folder_dialog.credentials`, `{address_key: {"username", "password"}}`, `address_key` = `casefold()` der Adresse), nie in `marathon.toml`, Logs, Fehlermeldungen, Live-Ereignissen, Exporten an Nutzer oder Antworten der Einstellungs-API. Backup und Datenbank-Export enthalten sie wie die übrigen Einstellungen.

## Einstellungen

- `GET /api/v1/settings` liefert je Dateiserver zusätzlich `username` (Text, leer = keine Zugangsdaten) und `has_password` (bool), nie das Passwort.
- `PUT /api/v1/settings` nimmt je Dateiserver optional `username` und `password` an: `password` fehlt oder `null` = unverändert; `""` = löschen. Leerer `username` löscht beide. Fällt ein Dateiserver weg, entfallen seine Zugangsdaten.
- Prüfung: `username` getrimmt, höchstens 256 Zeichen, Form `name`, `DOMÄNE\name` oder `name@domäne` („Dateiserver {name}: Benutzername ungültig“); `password` höchstens 256 Zeichen („Dateiserver {name}: Passwort zu lang“); Passwort ohne Benutzername: „Dateiserver {name}: Benutzername fehlt“.
- Oberfläche, Abschnitt „Dateiserver“: je Zeile zusätzlich „Benutzername“ und „Passwort“ (Typ `password`, Platzhalter „gespeichert“ bei `has_password`, leer lassen = unverändert, Schaltfläche „Passwort löschen“). Hilfe ergänzt: „Zugangsdaten gelten für Windows-Server und -Worker.“

## Verwendung

- Server (Windows): `GET /api/v1/fs/entries` meldet sich vor dem Auflisten an, wenn für den Dateiserver Zugangsdaten bestehen.
- Worker-Protokoll 3, optional: In `poll` erhalten `jobs[]`, `fs[]` und `scan[]` das Feld `credentials: [{"server", "username", "password"}]` mit genau den Dateiservern der hinausgehenden UNC-Pfade dieses Eintrags (Asset-Pfade, Pfad-Einstellungen, Ordner- bzw. Scan-Pfad), nur an Worker mit Plattform `Windows`. Alte Clients ignorieren das Feld.
- Anmeldung (Brücke bzw. Server-Prozess, `marathon/common/share_login.py`): `ensure_login(server, username, password, timeout_s=30) -> None` verbindet `\\server\IPC$` über `WNetAddConnection2W` mit `CONNECT_TEMPORARY`, in einem eigenen Thread mit Zeitlimit. Ein Erfolg wird je Prozess für `(server, username, Prüfsumme des Passworts)` gemerkt; dieselbe Anmeldung erfolgt nicht erneut. Fehler:
  - 1219 (anderes Konto bereits verbunden): kein Fehler, Warnung einmal je Server im Worker-Log „Anmeldung an {server}: bereits mit anderem Konto verbunden“.
  - 1326 / 86 (falsches Konto oder Passwort): Job-Asset `error` „Anmeldung an {server} fehlgeschlagen: Benutzername oder Passwort falsch“ ohne weiteren Versuch; Ordner-Anfrage: Fehlerart `denied`.
  - Zeitlimit oder andere Fehler: `RetryableError` „Anmeldung an {server} nicht möglich: {Fehlernummer}“; Ordner- und Scan-Anfragen mit ihren bisherigen Fehlerarten.
  - Ein Stopp während der Anmeldung gibt die Wartestelle sofort frei; der Thread endet von selbst.
- Die Brücke meldet sich an, bevor sie den Modul-Host eines Assets startet, eine Ordner-Anfrage beantwortet oder einen Scan beginnt; Modul-Hosts erben die Anmeldesitzung. Die Zugangsdaten werden nicht gespeichert, nicht an den Modul-Host übergeben und nicht geloggt.
- Nach einer Änderung der Zugangsdaten verwirft der Server die Erreichbarkeitsergebnisse aller Worker für die Freigaben dieses Dateiservers.

## Abnahmekriterien

- Ein Windows-Worker unter einem Konto ohne Rechte erreicht `\\srv\media` nach Eintrag der Zugangsdaten und verarbeitet den Job; das Passwort steht in keinem Log und in keiner API-Antwort.
- Falsches Passwort: Das Asset endet mit „Anmeldung an srv fehlgeschlagen: Benutzername oder Passwort falsch“.
- Linux-Worker erhalten keine Zugangsdaten.
