# HTTPS und Proxy

Marathon ist über `https://` erreichbar. Der Server spricht selbst HTTP und liegt hinter einem Proxy. TLS wird vom mitgelieferten Caddy oder einem externen Reverse-Proxy terminiert; Marathon enthält keinen eigenen TLS-Code. Die einstellbaren Werte und ihre Standardwerte stehen in [config.md](config.md).

## Mitgelieferter Proxy

Der mitgelieferte Caddy 2.11.9 liegt unter `.tools/caddy` (`caddy.exe` unter Windows, andernfalls `caddy`). `build.py` richtet ihn ein. Bei aktiviertem Proxy startet der Server Caddy als Kindprozess, überwacht ihn mit Neustarts nach 1, 2, 5, 10 und 30 Sekunden und schreibt Ausgaben nach `.data/caddy.log`. Beim Serverende wird der Prozess beendet.

Die Konfiguration wird bei jedem Start nach `.cert/Caddyfile` geschrieben; Zertifikatsdaten liegen unter `.cert/caddy`. Caddy lauscht auf dem Port von `public_url`, standardmäßig 443, verwendet HTTP/1.1 und HTTP/2, schaltet die Admin-Schnittstelle und HTTP-Weiterleitung aus und installiert kein Stammzertifikat automatisch. Das Zertifikat für den Host von `public_url` stammt aus Caddys interner CA (`tls internal`) und wird von Caddy erneuert. Andere Hostnamen erhalten kein passendes Zertifikat. Caddy leitet ohne Pufferung an die Marathon-Adresse weiter; bei einem Wildcard-Host (`0.0.0.0`, `::` oder leer) ist das `127.0.0.1:<port>`.

## Externer Reverse-Proxy

Bei `builtin = false` terminiert ein externer Proxy TLS und setzt `X-Forwarded-Proto`; `X-Forwarded-Host` und `X-Forwarded-For` sind optional. Der Proxy muss Anfragen länger als `poll_timeout_s` offen halten und den Live-Kanal ungepuffert weiterleiten. Seine IP-Adresse muss in `trusted_proxies` eingetragen sein.

## Weiterleitungsangaben und Umleitung

Für die Anfrageauswertung gelten die gespeicherten Proxy-Einstellungen. Bei aktiviertem Caddy gelten `127.0.0.1` und `::1` zusätzlich als vertrauenswürdig.

1. Bei einem vertrauenswürdigen Absender mit `X-Forwarded-Proto` übernimmt Marathon das erste Schema, den ersten Wert von `X-Forwarded-Host` oder ersatzweise `Host`, sowie den ersten gültigen IP-Wert von `X-Forwarded-For`.
2. Ein Loopback-Aufruf ohne `X-Forwarded-Proto` bleibt unverändert. Das ermöglicht lokalen Direktzugriff, etwa `http://127.0.0.1:8080`.
3. Bei anderen Absendern werden Weiterleitungsangaben ignoriert.
4. Stimmt Schema oder Host (Kleinschreibung; Port 443 entfällt) nicht mit `public_url` überein, antwortet Marathon mit `308` und leitet Pfad und Query an `public_url` weiter.

## Worker und Zertifikatsvertrauen

`python -m marathon.worker --server <url>` akzeptiert ausschließlich HTTPS-Adressen; sonst endet der Prozess mit Code 2 und „Server-Adresse muss mit https:// beginnen“. `--ca-file <pfad>` ist optional. Mit der Option wird das Serverzertifikat ausschließlich gegen diese Datei geprüft; ohne Option gilt der Zertifikatsspeicher des Systems über `truststore`. Zertifikats- und Namensprüfung sind immer eingeschaltet. Eine fehlende oder ungültige Datei ergibt Code 2 und „Ungültige Worker-Konfiguration: CA-Datei nicht lesbar: <pfad>“.

Der Server-Worker verwendet `public_url` und bei aktiviertem mitgeliefertem Proxy zusätzlich `.cert/caddy/pki/authorities/local/root.crt` als CA-Datei. Bis Caddy das Stammzertifikat erstellt hat, endet der Server-Worker mit Code 2 und wird durch die Aufsicht neu gestartet.

Das Stammzertifikat entsteht beim ersten Serverstart. `python run.py --trust` importiert es unter Windows mit `certutil -user -addstore Root <datei>` in den Zertifikatsspeicher des angemeldeten Benutzers. Unter Linux nennt der Befehl Pfad und Vorgehen zum Import. Fehlt die Datei, meldet er „Stammzertifikat fehlt (<pfad>). Zuerst python run.py einmal starten.“ Andere Rechner müssen das Zertifikat manuell in „Vertrauenswürdige Stammzertifizierungsstellen“ importieren; der Worker-Client übernimmt den Import beim Installieren. Der Worker-Client vertraut dem eingebetteten Stammzertifikat und zusätzlich dem Zertifikatsspeicher des Systems ([worker-client.md](worker-client.md)); so lässt sich Prod später ohne Neuinstallation der Clients auf einen externen Proxy mit Firmenzertifikat umstellen. Das Backup sichert `.cert/caddy`, damit ein neuer Rechner dasselbe Stammzertifikat verwendet ([backup.md](backup.md)). `.cert/` steht in `.gitignore`.

Session-Cookies sind immer `Secure`; diese Einstellung ist fest.
