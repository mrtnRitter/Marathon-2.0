# Zugang, Nutzer und Workflow-Freigaben

Schema: [Datenbank](database.md). Die Oberfläche ist in [ui.md](ui.md) beschrieben.

## Anmeldung

### Authentifizierung

`marathon/server/auth/provider.py` definiert `AuthProvider` mit `resolve_session`, `start_login` und `complete_login`. `EmailCodeProvider` ist die Standardimplementierung. Die Schnittstelle kann später durch einen OIDC- oder Reverse-Proxy-Header-Provider ersetzt werden.

Die Anmeldeseite ist auch ohne eingerichteten Mailversand erreichbar. Ist SMTP nicht eingerichtet, zeigt erst „Code senden“ den Hinweis „Anmeldung per E-Mail ist nicht eingerichtet. Bitte wende Dich an Deinen Administrator.“ Anmeldeantworten geben nicht preis, ob ein Konto oder eine erlaubte Domain existiert.

Öffentliche Routen sind `GET /health`, `POST /api/v1/auth/request-code`, `POST /api/v1/auth/confirm`, `POST /api/v1/auth/admin-code` und `POST /api/v1/auth/logout`. Die Worker-Schnittstelle authentifiziert sich mit Worker-Token.

`POST /api/v1/auth/request-code` nimmt `{ "email": "…" }` an. Die Adresse wird getrimmt und mit `casefold()` normalisiert; ungültige Syntax ergibt `422` „Bitte eine gültige E-Mail-Adresse eingeben“. Eine gesperrte Adresse erhält `429` „Zu viele falsche Codes. Die Anmeldung für diese Adresse ist vorübergehend gesperrt.“ Mehr als fünf Code-Anfragen innerhalb von 15 Minuten ergeben `429` „Zu viele Anfragen. Bitte in ein paar Minuten erneut versuchen.“

Berechtigt ist eine Adresse, wenn bereits ein Konto besteht oder ihre Domain exakt in `auth.allowed_domains` steht. Subdomains müssen eigens eingetragen sein. Ältere unverbrauchte Codes werden ungültig gemacht. Der neue sechsstellige Zahlencode gilt 15 Minuten und wird nur als SHA-256 von `<email>:<code>` gespeichert. Für nicht berechtigte Adressen entsteht ebenfalls ein Eintrag, es wird jedoch keine Mail gesendet. Die Antwort lautet immer `200` mit `{ "detail": "Falls die Adresse für Marathon freigegeben ist, ist eine E-Mail mit Code unterwegs. Keine E-Mail erhalten? Adresse prüfen oder an den Administrator wenden." }`. Die Mail wird im begrenzten Hintergrund-Thread-Pool versendet; die Antwort wartet nicht auf den Versand.

`POST /api/v1/auth/confirm` nimmt `{ "email": "…", "code": "123456" }` an. Der passende Code wird atomar verbraucht. Ein ungültiger oder abgelaufener Code ergibt `400` „Code ungültig oder abgelaufen“. Drei Fehlversuche innerhalb von 24 Stunden sperren die Adresse 24 Stunden und ergeben die Sperrmeldung mit `429`. Bei Erfolg wird ein fehlendes Konto mit Rolle `user` angelegt und eine Session erstellt. Das Cookie `marathon_session` ist `HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` und gilt 180 Tage. Bei authentifizierten Anfragen wird die Session verlängert; sobald weniger als 80 % ihrer Laufzeit verbleibt, werden Ablaufzeit und Cookie erneuert.

`GET /api/v1/auth/me` liefert `{ "id", "email", "display_name", "role" }`; ohne gültige Session `401`. `POST /api/v1/auth/logout` antwortet immer mit `204` und entfernt das Cookie. Der Code wird in Logs und Fehlermeldungen nie ausgegeben.

### Mailversand

SMTP verwendet `smtplib` und `email.message` aus der Python-Standardbibliothek. Für den gesamten Versand gilt ein Zeitlimit von 10 Sekunden. SMTP-Einstellungen liegen in `settings` unter `smtp`; nach dem Speichern gelten die Datenbankwerte ohne Neustart. Ein leerer `host` bedeutet, dass der Mailversand nicht eingerichtet ist.

Nur Admins dürfen `GET` und `PUT /api/v1/settings/smtp` verwenden. Antworten enthalten `{host, port, username, encryption, from_address, from_name, password_set}`, nie das Passwort. `encryption` ist `none`, `starttls` oder `tls`; gespeicherte Altwerte ohne `encryption` werden aus `use_tls` abgeleitet. `PUT` akzeptiert `{host, port, username, encryption, from_address, from_name, password}`. `password: null` lässt das gespeicherte Passwort unverändert; ein nichtleeres Passwort wird atomar unter `.data/smtp.pass` gespeichert. Ein Passwort wird nur mit gesetztem `username` verwendet. Die Oberfläche bietet „SMTP-Server“, „Port“, „Benutzername“, „Verschlüsselung“ (Keine / STARTTLS / SSL/TLS), „Absenderadresse“, „Absendername“ und „Passwort“. Vorgaben sind Port 587, STARTTLS und Absendername Marathon; SSL/TLS verwendet üblicherweise Port 465.

Validierungsfehler ergeben `422`: „Mailversand: Server nur als Rechnername oder IP-Adresse, z. B. smtp.office365.com“, „Mailversand: Port muss zwischen 1 und 65535 liegen“, „Mailversand: Absenderadresse fehlt“, „Mailversand: Absenderadresse ungültig“, „Mailversand: Absendername ist zu lang (max. 100 Zeichen)“, „Mailversand: Passwort darf keinen Zeilenumbruch enthalten“, „Mailversand: Passwort ist zu lang (max. 1024 Zeichen)“, „Mailversand: Verschlüsselung muss none, starttls oder tls sein“ oder „Mailversand: Passwort fehlt für den Benutzernamen“. Ist das Passwort bei gesetztem Benutzernamen nicht verfügbar, lautet der Fehler „SMTP-Passwort fehlt (Einstellungen → Mailversand)“.

`POST /api/v1/settings/smtp/test` ist Admins vorbehalten und nimmt `{address}` an. Erfolg: `200` „Testmail an <adresse> gesendet“. Eine ungültige Adresse ergibt `422` „Bitte eine gültige E-Mail-Adresse eingeben“, fehlende SMTP-Einrichtung `409` „Mailversand ist nicht eingerichtet (Einstellungen → Mailversand)“ und ein Versandfehler `502` „Testmail nicht gesendet: <Grund>“. Die Oberfläche zeigt „Testmail an“, „Testmail senden“ und „Verwendet die gespeicherten Einstellungen“.

`python run.py mail-test <adresse>` sendet die Testmail mit Betreff „Marathon: Testmail“ und Text „Der Mailversand von Marathon funktioniert.“ Erfolg gibt „Testmail an <adresse> gesendet“ (Exit-Code 0) aus; bei Fehler erscheint „Fehler: Testmail nicht gesendet: <Grund>“ (Exit-Code 1). Ohne SMTP-Einrichtung erscheint „Fehler: Mailversand ist nicht eingerichtet (Einstellungen → Mailversand)“. Der Einzelbefehl startet die Datenbank bei Bedarf und beendet sie nur dann wieder, wenn er sie selbst gestartet hat.

Die Anmelde-Mail hat Betreff „<code> ist Dein Marathon-Code“ und Text „Dein Anmeldecode für Marathon: <code>\n\nDer Code gilt <code_ttl_minutes> Minuten. Falls Du keine Anmeldung angefordert hast, ignoriere diese E-Mail.“

## Zugriffsschutz und Nutzerverwaltung

Ohne gültige Session antworten Routen unter `/api/v1` mit `401` „Nicht angemeldet“, ausgenommen die öffentlichen Routen oben und `/api/v1/worker/…`. `GET /api/v1/events` verlangt ebenfalls eine Session. Unbekannte API-Pfade unter `/api/` verlangen eine gültige Session. Admin-Routen antworten normalen Nutzern mit `403` „Nur für Admins“. Statische Oberflächendateien sind ohne Anmeldung erreichbar; die Oberfläche leitet bei `401` zu `/login` um.

`GET /api/v1/users` (nur Admins) liefert `{id, email, display_name, role, protected, created_at, last_login_at, session_count, locked_until}`. `protected` ist beim Konto „Server“ `true`; `locked_until` ist nur bei aktiver Sperre gesetzt. `PUT /api/v1/users/{id}` ändert die Rolle zu `user` oder `admin`. Das Konto „Server“ kann nicht herabgestuft werden (`409` „Das Konto „Server“ lässt sich nicht ändern oder löschen“); der letzte echte Admin kann nicht herabgestuft oder gelöscht werden (`409` „Der letzte Admin kann nicht herabgestuft oder gelöscht werden“).

`DELETE /api/v1/users/{id}` entfernt Konto und Sessions. Weitergaben des Kontos an Presets und Profilen entfallen über alle Stufen (E70); ist ein betroffenes Objekt länger als 5 s gesperrt: `409` „Die Freigaben werden gerade geändert. Versuche es erneut.“ ohne Löschung. Workflows des gelöschten Besitzers haben danach keinen Nutzer-Besitzer und sind nur Admins zugänglich. Das eigene Konto kann nicht gelöscht werden (`409` „Du kannst Dein eigenes Konto nicht löschen“); auch das Konto „Server“ ist geschützt. Mit freigegebener Domain kann sich eine gelöschte Adresse als neues, leeres Konto registrieren. Ein Deaktivieren von Konten gibt es nicht. Das Konto „Server“ zählt nicht als letzter Admin und erscheint nicht im Teilen-Dialog.

Admins können mit `GET /api/v1/users/{id}/sessions` Sitzungen lesen (`{id, user_agent, created_at, last_seen_at, expires_at, current}`) und einzelne oder alle Sitzungen über `DELETE /api/v1/users/{id}/sessions/{session_id}` beziehungsweise `DELETE /api/v1/users/{id}/sessions` widerrufen. Nutzer können ihre eigenen Sitzungen nur durch Abmelden beenden. `DELETE /api/v1/users/{id}/lock` hebt eine Codesperre auf. Diese Regeln gelten auch für das Konto „Server“. `GET /api/v1/users/directory` steht allen angemeldeten Nutzern zur Verfügung und liefert `{id, email, display_name}` aller Nutzer außer dem Konto „Server“.

### Konto „Server“

Das geschützte Konto „Server“ funktioniert unabhängig von SMTP und davon, ob andere Admins vorhanden sind. Während `python run.py` läuft, kann in der Konsole `admin-code` eingegeben werden; alternativ läuft `python run.py admin-code` ohne Server. Eine mitgegebene Adresse ist ungültig: Der Befehl gibt „admin-code erwartet keine Adresse“ aus und endet mit Exit-Code 2. Der Einzelbefehl startet die Datenbank bei Bedarf, führt bei eigenem Datenbankstart das Upgrade aus und stoppt sie anschließend wieder; eine bereits laufende Datenbank bleibt aktiv. Der Hilfetext für `admin-code` lautet `Admin-Code für das Konto „Server“ ausgeben`.

Der Code hebt eine Sperre des geschützten Kontos auf und wird nur lokal ausgegeben: „Admin-Code: <code> (gültig 15 Minuten) – auf der Anmeldeseite unter „Mit Admin-Code anmelden“ eingeben“. In der Anmeldeseite führt „Mit Admin-Code anmelden“ zum Feld „Admin-Code“ und zur Schaltfläche „Anmelden“; „Zurück zur Anmeldung per E-Mail“ führt zurück. `POST /api/v1/auth/admin-code` nimmt `{ "code": "…" }` an. Das geschützte Konto hat `id = "emergency"`, eine leere E-Mail-Adresse und Rolle `admin`. Gespeicherte Anzeigenamen bleiben ohne Migration unverändert; die Oberfläche zeigt das geschützte Konto als „Server“. Drei falsche Codes innerhalb von 24 Stunden sperren es 24 Stunden.

Zur Ersteinrichtung meldet sich ein Admin per Admin-Code an, richtet Mailversand und erlaubte E-Mail-Domains ein, registriert das eigene Konto per E-Mail und macht es auf der Seite „Nutzer“ zum Admin.

### Erlaubte E-Mail-Domains

`GET /api/v1/settings` ist allen angemeldeten Nutzern erlaubt; `PUT /api/v1/settings` nur Admins und mit allen Einstellungsabschnitten. Die Antwort enthält `"auth": { "allowed_domains": ["looks.film"] }`. Einträge werden getrimmt, mit `casefold()` normalisiert, ein führendes `@` wird entfernt und Duplikate werden entfernt, ohne die Reihenfolge zu ändern. Jede Domain benötigt mindestens einen Punkt; Labels bestehen aus `a–z`, `0–9` und `-`, haben 1–63 Zeichen und beginnen oder enden nicht mit `-`. Höchstens 253 Zeichen insgesamt. Ungültige Listen ergeben `422` „E-Mail-Domains: nur Domains ohne Adresse, z. B. looks.film“. Der Vergleich ist exakt: `looks.film` erlaubt `max@looks.film`, aber nicht `max@berlin.looks.film`. Die Liste gilt nur für neue Konten; bestehende Konten können sich weiter anmelden. Die Oberfläche zeigt unter „Anmeldung“ das Feld „Erlaubte E-Mail-Domains“, durch Komma getrennt, mit Platzhalter „z. B. looks.film“.

## Workflow-Zugriff

Freigebbar sind Workflows und ab Release B Presets (`share_object_types = ("workflow", "preset", "profile")`; Presets und Profile nur Stufe `use`, Rechte und Weiterteilen in [presets.md](presets.md) und [profiles.md](profiles.md)); andere Objekttypen unter `/api/v1/access/…` ergeben `404` „Unbekannter Objekttyp“. Besitzer, Verlauf und Bearbeitungssperren gelten weiterhin nur für Workflows (`object_types = ("workflow",)`). Eine Freigabe für einen Workflow umfasst sämtliche darin enthaltenen Module.

Stufen, Weitergabe, Ableiten und Mehrfach-Teilen von Presets und Profilen: [presets.md](presets.md), „Weitergabe und Mehrfach-Teilen“ (gilt vor diesem Abschnitt).

Admins haben immer Vollzugriff. Nutzer, die einen Workflow anlegen, werden dessen Besitzer; bei einer Anlage durch Admins ist `owner_user_id = NULL` und nur Admins haben Zugriff. Workflows ohne Zugriff sind unsichtbar und antworten direkt mit `404` „Workflow nicht gefunden“. Bei einer bekannten Workflow-ID mit zu niedriger Berechtigung antwortet die API mit `403` „Keine Berechtigung für diesen Workflow“.

| Stufe | Rechte am Workflow |
|---|---|
| `view` | Workflow, Module, Assets, Logs, Status und Reports ansehen; Workflow duplizieren |
| `use` | zusätzlich starten, stoppen und Assets erneut verarbeiten; Quell- und Ziel-Workflow benötigen diese Stufe |
| `edit` | zusätzlich Metadaten, Zeitplan und Graph ändern und speichern |
| `owner` | zusätzlich Freigaben verwalten, löschen und den Verlauf ansehen |
| Admin | Vollzugriff auf alle Workflows; Nutzer-Besitzer setzen oder entfernen und fremde Bearbeitungssperren aufheben |

Eine Freigabe kann für einen einzelnen Nutzer oder für „Alle“ gesetzt werden. Ohne Freigabe bleibt ein Workflow privat. Die wirksame Stufe ist die höhere aus Nutzer- und „Alle“-Freigabe; der Besitzer hat implizit `owner`.

### Freigaben, Besitzer und Verlauf

Die Routen liegen unter `/api/v1/access/workflow/{workflow_id}`. Dieselben Routen gibt es für Presets und Profile unter `/api/v1/access/preset/{id}` bzw. `/api/v1/access/profile/{id}` (nur Stufe `use`; [presets.md](presets.md)). Für Presets und Profile enthält `GET …/shares` zusätzlich `can_reshare`, `share_blocked` (Presets) und je Freigabe `granted_by` (`{id, email, display_name}` oder `null`); `GET` enthält außerdem `can_manage` (Besitzer oder Admin). `PUT …/shares` nimmt optional `can_reshare` (nur Besitzer und Admins). Besitzer und Admins ersetzen alle Freigaben; ein Nutzer, der erneut in der Liste steht, behält seinen bisherigen `granted_by`, neue Einträge erhalten `null`. Für einen Weitergebenden liefert und ersetzt die Route nur seine eigenen Weitergaben; Nutzer, die schon eine Freigabe haben, bleiben unverändert. Ohne Recht: `403` „Keine Berechtigung für dieses Preset“ bzw. „Keine Berechtigung für dieses Profil“. Das Objekt wird beim Ändern gesperrt; wartet die Sperre länger als 5 s: `409` „Die Freigaben werden gerade geändert. Versuche es erneut.“ ohne Teiländerung. `GET …/shares` (Stufe `owner`) liefert `{ "owner": {id, email, display_name} | null, "shares": [{"user_id": str | null, "email", "display_name", "access"}] }`. Der Eintrag „Alle“ steht zuerst (`email` leer, `display_name` „Alle“), danach folgen Nutzer nach E-Mail.

`PUT …/shares` (Stufe `owner`) nimmt `{ "shares": [{"user_id": str | null, "access": "view" | "use" | "edit"}] }` an und ersetzt sämtliche bisherigen Freigaben; eine leere Liste macht den Workflow privat. `422` erfolgt vor Änderungen bei „Unbekannter Nutzer: {id}“ (auch für das Konto „Server“), „Der Besitzer kann nicht freigegeben werden“, „Nutzer doppelt: {id}“, „„Alle“ doppelt“ oder „Ungültige Freigabestufe: {access}“. Die Antwort entspricht `GET …/shares`.

Nur Admins dürfen mit `PUT …/owner` `{ "user_id": str | null }` den Nutzer-Besitzer setzen oder entfernen. `null` bedeutet Zugriff nur für Admins. Unbekannte Nutzer ergeben `422` „Unbekannter Nutzer: {id}“; eine Freigabe des neuen Besitzers wird entfernt. `GET …/events` (Stufe `owner`) liefert `{ "events": [{"ts", "actor", "text"}] }`, neueste zuerst, höchstens 200 Einträge.

Wenn ein Admin an einem Workflow mit fremdem Nutzer-Besitzer handelt, wird der Eingriff protokolliert; das gilt immer für Besitzerwechsel und das Aufheben fremder Sperren. Texte sind „Besitzer geändert: {alt} → {neu}“, „Freigaben geändert“, „Bearbeitet“, „Gelöscht“ und „Bearbeitungssperre von {name} aufgehoben“. Die Besitzeranzeige verwendet Anzeigename, sonst E-Mail; ohne Nutzer-Besitzer „Server“ (Martin; auch in Listen, Papierkorb und der Besitzerauswahl). Beim Löschen eines Workflows werden Freigaben und Sperre entfernt, Verlaufseinträge bleiben.

### Bearbeitungssperre

Sperren gelten ausschließlich für Workflows. `POST /api/v1/access/workflow/{workflow_id}/lock` erfordert `edit` und kann optional den Header `X-Edit-Lock: <token>` erhalten. Mit passendem Token wird die Sperre verlängert; ohne bestehende aktive Sperre wird eine neue Sperre mit zufälligem Token angelegt, gespeichert wird nur dessen SHA-256. Andernfalls `409` „Wird gerade bearbeitet von {name}“. Die Antwort enthält `{ "token", "expires_at", "heartbeat_s" }`. Jeder Browser-Tab erhält eine eigene Sperre; ein zweiter Tab desselben Nutzers erhält ebenfalls `409`.

`GET …/lock` erfordert `view` und liefert `{ "holder": {id, email, display_name} | null, "expires_at": … | null }`; abgelaufene Sperren werden nicht angezeigt. `DELETE …/lock` mit `X-Edit-Lock` gibt die eigene Sperre mit `204` frei, auch wenn sie nicht mehr besteht. `DELETE …/lock?force=true` steht nur Admins offen, entfernt jede Sperre mit `204` und protokolliert das Aufheben einer fremden Sperre.

Das Speichern von Workflow-Metadaten mit `PUT /api/v1/workflows/{id}` und des Graphen mit `PUT /api/v1/workflows/{id}/graph` verlangt `X-Edit-Lock` mit dem Token der aktuellen Sperre. Fehlt die Sperre oder wurde sie übernommen, antwortet die API mit `409` „Bearbeitungssperre fehlt oder wurde aufgehoben. Bitte neu laden.“

## Rollen und weitere Bereiche

Admins haben Vollzugriff auf Workflows und Worker sowie auf Servereinstellungen, Nutzerverwaltung und Server-Neustart. Normale Nutzer sehen in Workflows, Dashboard, Assets und Reports nur eigene und freigegebene Workflows. Sie sehen Worker nur lesend. Worker-Bearbeitung und -Steuerung sind Admins vorbehalten. Live-Ereignisse enthalten nur die Namen geänderter Tabellen; die Oberfläche lädt Daten anschließend über die zugriffsgefilterte API.

Eine Person vor einem Worker ohne Marathon-Anmeldung kann über die dedizierte Seite `/worker-control` ausschließlich diesen einen Worker starten, sanft stoppen, sofort stoppen und dessen Verfügbarkeitsregeln ändern. Die lokale `marathon_worker_control`-Session ist an genau diese Worker-ID gebunden; Workflows, Assets, Nutzer, Servereinstellungen und andere Worker sind nicht zugänglich. Ein angemeldeter Nutzer kann im Browser genau den Worker-Client auf seinem Rechner steuern.

Nur Admins dürfen `POST /api/v1/server/restart` verwenden. Erfolg antwortet mit `202` `{ "detail": "Server wird neu gestartet" }`; ist kein Neustart registriert (zum Beispiel bei einem Start ohne `run.py`), antwortet der Endpunkt mit `503` „Neustart nicht verfügbar“. Der Neustart startet erst nach dem Senden der Antwort, beendet den Server sauber mit Exit-Code `75` und wird von `run.py` wieder gestartet. Jeder andere Exit-Code beendet `run.py` wie zuvor. In der Konsole von `python run.py` löst `restart` und Enter einen sauberen Serverneustart aus; Datenbank und Live-Vorschau laufen weiter. Die Oberfläche fragt vor „Server neu starten“ mit „Server jetzt neu starten? Laufende Jobs werden unterbrochen und neu verteilt.“ und zeigt währenddessen das Verbindungs-Overlay.

## Abnahmekriterien

- Anmelden per sechsstelligen Code, gleichförmige Antworten unabhängig von Konto oder Domain, 24-Stunden-Sperre nach drei Fehlversuchen und gleitend verlängerte Session funktionieren.
- Neue Konten sind auf exakt erlaubte Domains beschränkt und erhalten Rolle `user`; bestehende Konten bleiben anmeldbar. Das Konto „Server“ funktioniert ohne Mailversand und vorhandene Admin-Konten.
- Workflow-Freigaben mit `view`, `use` und `edit` gelten in Oberfläche und API. Nicht zugängliche Workflows erscheinen nirgends; Admins können Nutzer, Sessions, Besitzer und Freigaben verwalten.
- Nutzerkonten und Worker sind entkoppelt: Eine Person vor einem Worker kann ihn ohne Marathon-Nutzerkonto steuern und erhält keinen Zugriff auf fremde Worker.
- Workflows sind nur durch eine Person gleichzeitig bearbeitbar. Ein Admin kann eine fremde Sperre aufheben; der bisherige Bearbeiter kann danach mit seinem alten Token nicht mehr speichern.
- Admin-Eingriffe an fremden Workflows erscheinen im Verlauf.
