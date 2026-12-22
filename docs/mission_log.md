# Mission-Log Marathon 2.0

Laufendes Protokoll: Hier planen wir die Releases.

- Ein Release ist ein kleiner, lauffähiger Schritt.
- `[ ]` offen. Umgesetzte Punkte werden gestrichen, nicht abgehakt; die Historie liegt in Git.
- Architektur & Vertrag: `docs/spec/` (Einstieg `docs/spec/index.md`); Hinweise für Co-Agenten: `AGENTS.md`
- Prüfpläne für Martin stehen in `docs/approval.md`; alle neuen Prüfpläne kommen dorthin (Martin)
- Marathon 2.0 assimiliert alle bestehenden Tools (Searcher, Restorer, Transcoder, AQC u. a.) als eigene Module; die Tools und Marathon 1 sind nur Vorlagen, übernommen werden die Erkenntnisse, nicht der Code. Abweichende Ergebnisse sind zulässig, solange Marathon 1 produktiv läuft (Martin; Regel in `docs/spec/index.md`, 1.1)
- Abgeglichen mit dem Code: 18.12.2026

---

## Fahrplan
Jedes Modul ist ein eigener Release. Eine erste Runde wird gebaut, Martin sieht sich jedes Modul an, Detailänderungen folgen später (Martin).

---

## Geplant

Reihenfolge = Umsetzungsreihenfolge. `Offen:` klären wir je Release Punkt für Punkt, bevor der Punkt umgesetzt wird; `Vorschlag:` ist eine Empfehlung, keine Entscheidung. Wo die Spec (`docs/spec/`) und ein offener Punkt sich widersprechen, gilt bis zur Klärung der offene Punkt. Entscheidungen: F = Martin, E = CodeZilla.


### Release UI-Regelwerk

Festes Regelwerk für die Oberfläche, vor dem Release „Transcode – Feinschliff & Oberfläche“; eigener Chat (Martin, **F25**, Vorschlag a aus C2). Gestalterische Regeln sind im Code abgebildet und durch einen Test abgesichert, bedienerische Regeln stehen als Text in `docs/spec/ui-rules.md`.

**Stand: abgenommen (Martin, 22.12.2026).** Der Abschnitt bleibt bis zum Abschluss des Release „Transcode – Feinschliff & Oberfläche“ stehen und wird danach vollständig gelöscht (Martin).

**Offene Fragen CodeZilla**

- keine
  - entschieden: ja, a. Hauptaktion wird orange und zählt als "erschaffen" in einem weiten Sinne, bzw. als "weiter" oder zuminest als Gegensatz von "zurück", "beenden", "schließen", "demontieren". Orange ist der Weg nach vorn. Visuell soll es leiten, wo man hinklicken muss, um weiter zu kommen. 

- ~~Die Oberfläche folgt einem festen Regelwerk; gestalterische Regeln (Farben, Größen, Abstände, Zustände) sind im Code abgebildet, bedienerische Regeln stehen als Text in der Spec (Martin)~~
  - Stand (Bestandsaufnahme 21.12.2026, 188 Dateien unter `ui/src`, Belege mit Datei:Zeile in `.monarch/ui-inventory-css.md` und `.monarch/ui-inventory-tsx.md`): rund 470 feste Maße außerhalb von `tokens.css` (davon rund 90 Haarlinien 1 px; Symbolgrößen 13–17 px, Abstände mit 2, 3, 5, 6, 7, 9 und 10 px neben der 4-px-Skala); 2 feste Farben (`white` in `Toolbar.css`, `#0008` in `FileBrowserDialog.css`) und 1× `color-mix` mit Laufzeitfarbe; 58 Inline-Styles, davon 30 mit festen Werten; 114 direkte `<button>` und 6 Links mit Knopfklasse neben der Knopf-Komponente (`Button` in `Toolbar.tsx`, ohne Größen und ohne „nur Symbol“); gesperrt und deaktiviert nutzen sechs Deckkräfte (0,4 bis 0,7); ausgegraut wird nur in `.module-settings-form.read-only` bei `:disabled`, Musterfelder sind `readOnly` und zeigen ihren Text in einer eigenen Spiegelebene (Ursache für „Ordner“ und „Dateiname“); `--radius` und `--shadow-md` werden genutzt, sind aber nicht definiert; `--control-height` (28 px) gilt nur in `.module-settings`
  - **E43** Regelwerk in `docs/spec/ui-rules.md`, Verweis in `AGENTS.md`, damit jeder MiniZilla es erhält; nummerierte Regeln: G = gestalterisch (im Code erzwungen), B = bedienerisch (Martin), H = Hauptmenüleisten (CodeZilla)
  - **E44** Ablauf: 1) vollständige Bestandsaufnahme mit Datei:Zeile durch einen lesenden MiniZilla, 2) Regelwerk-Entwurf von CodeZilla, Durchsicht durch Martin im Log, 3) Tokens, Basiskomponenten und Prüftest, 4) Umstellung je Bereich; der Release „Transcode – Feinschliff & Oberfläche“ nutzt danach nur noch das Regelwerk (CodeZilla)
- ~~**G1** Größenklassen: Maße kommen aus zentralen Größenklassen (klein, mittel, groß und nötige Zwischenstufen) für Bedienelemente, Symbole, Schrift, Abstände und Radien statt aus Einzelmaßen je Element; nebeneinanderstehende Elemente sind gleich groß (Martin)~~
  - Stand: „Starten“ und „Abbrechen“ im Editor sind kleiner als „Verwerfen“ und „Speichern“ (Martin; behoben im Release Feinschliff, Abschnitt 4)
- ~~**G2** Farben nur aus Tokens, keine Farbwörter oder Farbwerte in Komponenten (CodeZilla)~~
- ~~**G3** Gesperrt ist immer ausgegraut: Texte (sofern nicht schon grau) und Texte in Eingabefeldern, über eine einzige Regel, nie je Element (Martin)~~
  - **F21** Gilt immer und global; die Regel wird einprogrammiert, Elemente setzen keine eigenen Werte (Martin)
  - Stand: Ist das Profil im Preset gesperrt, sind alle Einträge ausgegraut außer „Name“; „Ordner“ und „Dateiname“ sind gesperrt (nicht editierbar), aber nicht ausgegraut (Martin)
  - **E45** Eine Zustandsregel für `:disabled` und `aria-disabled`, ein Token für die Deckkraft; Basiskomponenten (Knopf, Feld, Auswahl, Schalter) setzen nur den Zustand (CodeZilla)
- ~~**G4** Knöpfe nur über die Knopf-Komponente mit festen Varianten (normal, hervorgehoben, Gefahr, nur Symbol) und Größenklassen; auch Links, die wie Knöpfe aussehen, haben deren Textfarbe (CodeZilla)~~
  - Stand: „Client herunterladen“ ist ein Link mit Knopf-Klasse und erbt die orange Linkfarbe (Martin: wird normal)
  - **E46** Knopf-Komponente `Button` in `ui/src/components/Button.tsx` mit Variante (normal, hervorgehoben, Gefahr), Form (mit Text, nur Symbol) und Größe (`sm`, `md`, `lg`); Gefahr zeigt außerhalb von Bestätigungen nur ein rotes Symbol; „Entfernen“ in der Bestätigung auf der Seite „Worker“ wird rot statt orange (CodeZilla)
  - **E51** „Nur Symbol“ ohne Rahmen und Fläche wie heute die Symbolknöpfe in Zeilen; Bedienelemente, die keine Knöpfe sind (Reiter, Menüpunkte, Listeneinträge, Namen, Ausklapper), bleiben native Elemente, ihre Klassen führt der Prüftest (CodeZilla)
  - **E52** `Icon` mit Größenklassen `sm`/`md`/`lg` statt Pixelzahl, Größe und Strichstärke per CSS; 13 und 15 px werden `sm`, 17 px wird `md` (CodeZilla)
- ~~Prüftest: meldet feste Pixelwerte (außer Haarlinien), Farbwerte und Inline-Styles außerhalb der Tokens sowie Knöpfe ohne Komponente; neue Abweichungen lassen den Test scheitern (CodeZilla)~~
  - **E47** Zusätzlich **G5**: Inline-Styles nur für Laufzeitwerte, feste Werte im Stylesheet (CodeZilla)
  - **E48** Größenklassen, Breiten und Deckkraft wie im Entwurf `docs/spec/ui-rules.md` (Steuerhöhen 24/28/36 px, Symbole 14/16/20 px, Deckkraft 0,45); noch nicht umgestellte Stellen stehen in `ui/tests/ui_rules_baseline.json`, die Liste darf nur kürzer werden (CodeZilla)
- ~~**B-Regeln** (bedienerisch, von Martin): **B1** Es gibt nur ein Seitenpanel, es darf Seiten haben; **B2** Knöpfe sind kontextbezogen und dürfen je Kontext anders beschriftet sein (z. B. F14); **B3** wenige Klickschritte für häufige Einstellungen (Martin; vorerst keine Ergänzungen)~~
- ~~**H-Regeln** (Hauptmenüleisten) H1–H6 aus dem Release „Transcode – Feinschliff & Oberfläche“, Abschnitt 5, ins Regelwerk übernehmen; umgesetzt werden die Leisten im Feinschliff (Martin: alle Regeln OK)~~
- ~~**H0** Hervorhebung: Orange bedeutet immer „erschaffen“ und markiert nur die erschaffende oder speichernde Hauptaktion einer Seite, sonst gibt es keine Hervorhebung; rot bedeutet immer „beenden“, rot gefüllt nur in Bestätigungen (z. B. „Workflow abbrechen“, „Endgültig löschen“ im Panel); die Regel „immer ein Knopf orange oder rot“ entfällt (Martin, **F26**, Vorschlag a aus C3)~~
  - **F27** Orange bleibt zur Hervorhebung besonderer Elemente und zur Strukturierung; die Regel wird erweitert. So wie Orange heute in Marathon eingesetzt ist, ist es gut und stimmig, mit Ausnahme der schon notierten Änderungen (Martin, aus C4)
  - **F28** Die Hauptaktion ist orange und zählt als „erschaffen“ im weiten Sinne bzw. als „weiter“, zumindest als Gegensatz zu „zurück“, „beenden“, „schließen“, „demontieren“. Orange ist der Weg nach vorn; es leitet visuell, wo man klicken muss, um weiterzukommen (Martin, Vorschlag a aus C5)
  - Leitlinie: Mit dem Regelwerk sieht Marathon insgesamt aus wie heute, nur stringenter (Martin)
  - **E49** H0 im Regelwerk zählt die heutigen orangen Stellen abschließend auf; eine neue orange Stelle kommt nur mit Eintrag dort (CodeZilla)
- ~~**B4** Listen: Ein Klick auf den Namen öffnet die Einstellungen des Eintrags, ein Doppelklick auf den Listeneintrag öffnet ihn; bei Workflows öffnet der Name die Eigenschaften und der Doppelklick den Workflow, bei den anderen Elementen ist beides dasselbe. Namen stehen in normaler Textfarbe; über dem Namen wird der Mauszeiger zur Hand und es gibt ein Mouse-over, aber keine Unterstreichung (Martin, **F29**)~~
  - Stand: Auf der Seite „Module“ sind Preset- und Profilnamen orange und bei Mouse-over unterstrichen (`ui/src/pages/ModulesPage.css:17`–`18`); der Klick öffnet die Einstellungen (Martin: sehr praktisch, wird für alle Listen übernommen)
  - **G6** Keine Unterstreichung, auch nicht bei Mouse-over; Unterstreichung ist grundsätzlich unschön und altbacken (Martin, F29)
  - **E50** B4 gilt für Workflows (Liste und Dashboard), Module (Presets, Profile), Worker, Nutzer und Assets (Name und Doppelklick öffnen das Asset-Detail); der Papierkorb ist ausgenommen, weil seine Einträge nur wiederhergestellt oder gelöscht werden. Mouse-over über dem Namen: heller Text (`--text-strong`), gemeinsame Klasse `.list-name` (CodeZilla)

  - **E53** B4 gilt für Workflow-Liste, Module (Presets und Profile), Worker und Assets, einschließlich Modul-Aktivität im Editor. Dashboard: Der Name bleibt Text; nur Doppelklick öffnet den Workflow. Nutzer: kein B4, da kein Einstellungspanel vorhanden ist; Zeilenaktionen bleiben neutrale Textknöpfe. Papierkorb ausgenommen. Doppelklick auf die Auswahlspalte wählt nur aus und öffnet nichts (grenzt E50 ein; B4 in `ui-rules.md` nachgezogen).
  - **E54** Freigegebener Bestand: G1 genau 13 Funde: Canvas-Geometrie `ui/src/features/workflow-editor/editor.css:63,72×2,74,75×3,77×2,82,84`, `ui/src/components/PatternInput.css:69` (`12rem`) und `ui/src/pages/LoginPage.css:9` (`0.3em`); G2–G6: 0.
  - **E55** Neues Symbol `eye-off`; die Abbruch-Bestätigung zeigt das weiße X (`close`) auf Rot. Rot gefüllt nur in Bestätigungen; rotes Symbol in Zeilen nur für Abbrechen, ‚Jobs abbrechen‘ und das Entfernen eines Eintrags aus einem Feld (Zeitfenster, Zeilen, Freigaben, Pfadzuordnung) sowie ‚Endgültig löschen‘ im Papierkorb (wie heute); Löschen und Wiederherstellen in Listen bleiben normal.
  - **E56** Leisten bleiben bis zum Feinschliff (H1–H6, F22) in Reihenfolge, Beschriftungen und Farben unverändert.

### Release Transcode – Feinschliff & Oberfläche

Detailänderungen nach Martins Durchsicht von Transcoder 2, Runde 4, dazu die Punkte aus „Oberfläche“ und Nutzer-Presets mit kaskadierenden Rechten; baut auf dem Release „UI-Regelwerk“ auf und nutzt nur dessen Regeln; eigener Chat (Martin). Reihenfolge der Abschnitte = Umsetzungsreihenfolge: erst Rechte und Vertrag, dann Seite „Module“, Seitenleiste, Editor, zuletzt die Hauptmenüleisten.

**Offene Fragen CodeZilla**

- keine

**Abschluss dieses Release**

**Stand: umgesetzt, Abnahme durch Martin offen (22.12.2026).**

- [ ] Nach der Abnahme den Abschnitt „Release UI-Regelwerk“ vollständig löschen (Martin). Vorher prüft CodeZilla, dass `docs/spec/ui-rules.md` und dieser Abschnitt ohne die dort stehenden Nummern (F21, F25–F29, E43–E56) verständlich bleiben, und formuliert betroffene Verweise aus (CodeZilla)

**1. Rechte: Presets und Profile für Nutzer**

- [x] Nutzer legen eigene Presets an, ändern und löschen sie; Profile wie bisher (Martin)
  - Stand: Anlegen, Ändern, Löschen, Sperren, Ausblenden und Teilen von Presets ist heute nur Admins erlaubt, „Als Preset speichern“ ebenso (`docs/spec/presets.md`); Profile legt jeder Nutzer an, ändern dürfen Besitzer und Admins (`docs/spec/profiles.md`)
  - **F17** Kaskadierendes Berechtigungsmodell: Ein Nutzer verfügt im Preset nur über die Optionen, die für ihn mindestens sichtbar sind; eine für ihn nur sichtbare (gesperrte) Einstellung kann er höchstens sichtbar weitergeben; ein Drittnutzer kann nie mehr als der Zweitnutzer (Martin)
  - **F18** „Weiterteilen“ ist eine Eigenschaft von Preset und Profil: Der Besitzer entscheidet, ob Empfänger einer Freigabe das Objekt weiterteilen dürfen. Profile werden nie zur Bearbeitung geteilt, immer nur zur Verwendung, auch von Nutzern angelegte (Martin)
  - **F20** Ein abgeleitetes Preset erbt das Verbot des Weiterteilens; sonst ließe sich F18 durch Ableiten umgehen (Martin, Vorschlag a aus C1)
  - **E36** Ein neues Nutzer-Preset entsteht immer aus einem für ihn sichtbaren Preset und erbt dessen Sperren und ausgeblendete Einstellungen; er kann weitere sperren oder ausblenden, aber keine geerbte lösen. Im Editor ist die Basis das Preset des Moduls, auf der Seite „Module“ das gewählte bzw. das Standard-Preset des Bausteins; ohne sichtbares Preset kein Anlegen (CodeZilla)
  - **E37** „Weiterteilen erlaubt“ ist ein Schalter am Objekt, Standard aus, nur Besitzer und Admins setzen ihn; Weitergaben gelten nur zur Verwendung; nimmt der Besitzer eine Freigabe zurück oder schaltet das Weiterteilen aus, entfallen auch die Weitergaben daraus (CodeZilla)
  - **E38** Admins sehen und ändern weiterhin alle Presets und Profile; Standard-Presets ändern nur Admins (CodeZilla)
  - **E63** Geerbte Sperren: Das neue Preset übernimmt Einstellungen und beide Listen der Basis; was der Besitzer nicht lösen darf, steht in `base_locked_keys`/`base_hidden_keys` (Listen der Basis bzw., wenn er die Basis selbst besitzt, deren geerbte Listen). Werte geerbter Sperren setzt der Server aus der Basis. Admins dürfen alles lösen (CodeZilla)
  - **E64** Weitergaben nur an einzelne Nutzer, nicht an „Alle“; jede Weitergabe trägt den Weitergebenden (`granted_by`); Empfänger sehen und ändern nur ihre eigenen Weitergaben (CodeZilla)
  - **E65** Wegfall über alle Stufen in derselben Transaktion; je Nutzer und Objekt gibt es eine Freigabe, eine bestehende bleibt bei weiterer Weitergabe unverändert (CodeZilla)
  - **E66** F20 als Merkmal `share_blocked`: gesetzt, wenn die Basis es trägt oder der Anlegende weder Admin noch Besitzer der Basis ist und die Basis kein „Weiterteilen erlaubt“ hat; der Besitzer kann ein solches Preset nicht teilen, Admins schon (CodeZilla)
  - **E67** Nicht-Admins erhalten keine Werte ausgeblendeter Einstellungen (alle `hidden_keys`, beim Besitzer nur die geerbten); der Server ergänzt sie beim Speichern eines Graphen aus dem Stand (CodeZilla)
  - **E68** Profile: „Weiterteilen erlaubt“, Weitergaben und Wegfall wie bei Presets; Teilverbot beim Ableiten und geerbte Sperren gibt es bei Profilen nicht, weil ihre Werte für Empfänger ohnehin sichtbar sind (CodeZilla)
  - **E70** Wegfall über Erreichbarkeit: Eine Weitergabe bleibt nur, wenn sie über eine Kette auf eine Freigabe des Besitzers oder eines Admins zurückgeht; so entfallen auch gegenseitige Weitergaben und Weitergaben gelöschter Nutzer über alle Stufen (CodeZilla)
- [x] Seite „Module“ für Nutzer: eigene Presets in der Übersicht sehen und bearbeiten; das Preset-Panel steht Besitzern offen, nicht nur Admins (Martin)
  - Stand: Die Seite ist für Nutzer sichtbar, Presets nur schreibgeschützt
  - **E69** Nutzer erhalten dieselbe Ansicht wie Admins (Bausteine links, Tabellen „Presets“ und „Profile“ rechts) mit den für sie sichtbaren Einträgen. Der Name öffnet das Preset-Panel: für Besitzer bearbeitbar mit Schloss und Auge (geerbte gesperrt), sonst schreibgeschützt ohne ausgeblendete Einstellungen. „Neues Preset“ nutzt das ausgewählte Preset als Basis, sonst das Standard-Preset des Bausteins, ohne sichtbares Preset gesperrt; „Löschen“ für eigene; „Teilen“ je Zeile, wo erlaubt; im Teilen-Dialog Schalter „Weiterteilen erlaubt“ für Besitzer und Admins (CodeZilla)
- [x] Seite „Module“: Spalte „Besitzer“ in der Tabelle „Presets“ (Martin)
  - Stand: Presets haben einen Besitzer; neue Presets legen heute nur Admins an (Anzeige „Admin“)
  - **E35** Die Spalte kommt unabhängig von den Nutzer-Presets (CodeZilla)

**2. Seite „Module“ und Preset-Panel**

- [x] Hauptmenüleiste: „Löschen“ nicht rot, sondern normal (Martin)
- [x] Preset ebenfalls ausblendbar (Martin)
  - **F19** Der Admin blendet im Preset das Feld „Preset“ aus (Auge wie bei anderen Einstellungen); für Nutzer ist „Preset“ mit der Auswahl in den Moduleinstellungen dann nicht sichtbar; Palette, Modulname und Beschreibung bleiben sichtbar (Martin, Variante a)
- [x] Sperrsymbole im Preset-Panel: Die aktive Sperrregel färbt nur die Linien ihres Symbols rot, nicht den Knopf: geschlossenes Schloss rot; ist zusätzlich ausgeblendet, wird das durchgestrichene Auge rot und das Schloss wieder normal weiß (Martin)
- [x] Gleiches Layout von Seitenleiste im Workflow und Preset-Panel auf der Seite „Module“; maßgeblich ist das Layout im Workflow, auf der Seite „Module“ kommen nur Sichtbarkeit und Sperre dazu (Martin)
  - Stand: Bei Transcode steht „Encoder“ auf der Seite „Module“ ganz unten, im Workflow oben
  - Alle Module auf gleiche Reihenfolge prüfen; eine solche Abweichung darf nicht mehr entstehen (Martin)
  - Stand: Auch in „Überwachen“ steht „Encoder“ in den Einstellungen von Transcode unten (Martin)
  - **E39** Seitenleiste in „Bearbeiten“ und „Überwachen“ sowie Preset-Panel nutzen dieselbe Komponente für Reihenfolge und Gruppierung der Einstellungen; ein Test prüft für jeden Baustein, dass alle drei Ansichten dieselbe Reihenfolge zeigen (CodeZilla)

**3. Transcode im Workflow-Editor: Modul und Seitenleiste**

- [x] Ein Ausgang ohne Namen hat im Modul auf der Arbeitsfläche schon dieselbe Höhe wie ein benannter Ausgang; heute ist er kaum sichtbar (Martin)
- [x] Ausgänge am Modul tragen nur ihre Namen, keine Zähler; die Zähler stehen in der Tabelle in der Modulmitte (Martin)
  - Stand: Der Zähler am Ausgang ist kein Fehler des Dummys, Marathon zeigt ihn in „Überwachen“ an jedem Ausgang („Erfolg · 4“ bzw. Zahl neben dem Namen); die Zahlen je Ausgang sind danach am Modul nicht mehr zu sehen
- [x] Fortschrittsanzeige im Modulkopf: Text (MB/s, ETA, %) rechtsbündig auf der Zeile des Modultyps, gleiche Schriftgröße und Farbe (grau) wie der Modultyp; Abstand zum rechten Modulrand wie heute; Klick zum Umschalten bleibt (Martin; Dummy gefällt)
- [x] Ausgangsliste: Ausgangsname ohne Unterstreichung bei Mouseover; mehr Abstand zwischen Ausgangsname und Profilname (Martin)
- [x] „Überwachen“: Ausgänge in den Einstellungen nur eingeklappt und nicht ausklappbar (Martin)
- [x] Preset- und Profil-Knöpfe nach einem Schema; „Als Preset speichern“ und „Als neues Profil speichern“ entfallen (Martin)
  - **F14** Beschriftung: „Preset aktualisieren“ / „Neues Preset …“; in den Profileinstellungen „Profil aktualisieren“ / „Neues Profil …“; „…“ heißt: danach öffnet sich die Maske für den Namen (Preset: Name und Beschreibung) (Martin, Variante 1)
  - **F15** Namen gleich behandeln: Der Name gehört bei Preset und Profil zum Objekt, nicht zu den Einstellungen. Er wird nur in der Maske von „Neues … …“ eingegeben oder auf der Seite „Module“ geändert; die Profilmaske im Editor hat kein Namensfeld mehr (Martin)
  - „… aktualisieren“ überschreibt das Preset des Moduls bzw. das Profil des Ausgangs mit den aktuellen Einstellungen; „Neues … …“ legt ein neues Objekt an (Martin)
  - Antwort CodeZilla auf „Löst das noch andere Konflikte?“: ja. Der Namensvergleich aus dem früheren E32 entfällt, weil „aktualisieren“ immer das zugeordnete Objekt trifft und nicht ein gleichnamiges. Wer kein Änderungsrecht hat, sieht nur „Neues … …“ und erhält eine eigene Kopie. „Neues Profil“ für einen Ausgang ohne Profil braucht keinen Sonderweg: erst Einstellungen, dann Name. Einen neuen Konflikt sehe ich nicht; Namenskonflikte meldet die Maske wie bisher
  - **E32** Nach „Neues Preset …“ trägt das Modul das neue Preset, nach „Neues Profil …“ trägt der Ausgang das neue Profil (CodeZilla; ersetzt den früheren Namensvergleich)
  - **E33** „Preset aktualisieren“ ohne Rückfrage; nur sichtbar, wenn das Modul ein Preset trägt, das man ändern darf; gesperrte und ausgeblendete Einstellungen bleiben; das Modul trägt danach den neuen Stand; „Profil aktualisieren“ entsprechend (CodeZilla)
- [x] Profil bearbeiten: Die Knöpfe des Profils stehen in der Kopfzeile der Seitenleiste mit „Zurück“ und „Profil bearbeiten“; „Abbrechen“ entfällt, „Zurück“ bricht die Bearbeitung ab; es sind nie zwei Speichern-Knöpfe zu sehen (Martin)
  - **F13** Solange die Profilmaske offen ist, ist die ganze Hauptmenüleiste gedimmt und gesperrt, einschließlich Reiter (Martin, Variante b)
  - **E40** In der Kopfzeile stehen beide Profil-Knöpfe aus F14 (CodeZilla)
- [x] Hinweise auf neue Stände von Preset und Profil (Martin)
  - Stand: Der Hinweis „Preset „{Name}“ wurde geändert.“ mit „Übernehmen“ existiert in den Moduleinstellungen, ist aber kaum zu sehen (Martin)
  - **F16** Am Modul steht ein Warnzeichen (wie am Workflow); in den Moduleinstellungen steht ganz oben dasselbe Warnzeichen mit Text zum neuen Stand und dem Knopf zur Übernahme. Ein neuer Profilstand folgt derselben Logik. Haben sich Preset und Profil geändert, gibt es ein Warnzeichen, aber zwei Meldungen mit je eigener Übernahme. Die Übernahme gilt erst mit dem Speichern des Workflows; „Verwerfen“ stellt den alten Stand mit den Warnungen wieder her (Martin)
  - F16 (Fortsetzung): Auf der Seite „Module“ gibt es keine Warnung und keine Übernahme, dort gelten immer die aktuellen Stände; ein neu in den Workflow gelegtes Modul trägt ebenfalls die aktuellen Stände (Beispiel: Transcode1 hat die Warnung zum Profil „Proxy“, das danach eingefügte Transcode2 nicht) (Martin)
  - **E41** Warnzeichen auch in „Überwachen“; „Übernehmen“ nur in „Bearbeiten“, weil die Übernahme ein Speichern braucht (CodeZilla)
  - **E42** Das Warnzeichen am Modul ist das bestehende Symbol neben dem Modulnamen; liegen zusätzlich Ordnerhinweise vor, bleibt es ein Symbol und der Tooltip nennt alle Meldungen (CodeZilla)
- [x] Hinweise in den Moduleinstellungen lassen sich nicht schließen und stören: Infos über gesperrte Einstellungen braucht es grundsätzlich nicht, da der Nutzer sie dort nicht entsperren kann; Bestätigungen nach einer Übernahme erscheinen einmal als kurze Notifikation unten rechts und sind nicht dauerhaft sichtbar (Martin)
  - Stand: Dauerhaft stehen dort „Gesperrte Einstellungen konnten nicht geladen werden.“, „Im Preset gesperrt“ bzw. „Im Preset ausgeblendet“ sowie „Preset/Profil „{Name}“ wurde geändert.“ (mit „Übernehmen“) und „… wurde gelöscht.“ (ohne Übernahme)
  - Stand: Die Notifikation unten rechts (`ui/src/components/Toast.tsx`, `notify`) zeigt nur Text und verschwindet nach 2,6 s
  - **E57** Die Meldungen „… wurde gelöscht.“ folgen derselben Regel wie „… wurde geändert.“; das Warnzeichen am Modul bleibt, solange das gelöschte Preset oder Profil zugeordnet ist (CodeZilla)
  - **F30** Bei einem neuen Stand von Profil oder Preset bleibt die Meldung ganz oben in den Moduleinstellungen mit der Übernahme, wie besprochen (F16). Meldungen im Sinne von „… wurde übernommen“, die nach dem Aktualisieren und Übernehmen eines Profils erscheinen, sind nicht dauerhaft sichtbar, sondern kommen genau einmal pro Übernahme als Notifikation; alle Stellen, die sie anzeigen oder auslösen, werden dorthin umgelenkt (Martin, aus C6)
  - **F31** „Im Preset gesperrt“ entfällt für Nutzer und Admins: Nutzer sollen nicht sehen, dass sie etwas nicht sehen; was Nutzer sehen und bearbeiten können, ergibt sich auf der Seite „Module“ beim Preset (Martin, aus C7)
  - **F32** „Gesperrte Einstellungen konnten nicht geladen werden.“ darf nie erscheinen; Anzeigen oder Ausblenden von Preset-Einstellungen muss so robust sein, dass das Laden nicht scheitert; möglicherweise eine Folge des vorherigen Release (Martin, aus C7)
  - **E59** Nach einer eigenen Aktion trägt das Modul sofort den neuen Stand und zeigt dazu keine Meldung: nach „Übernehmen“, „Preset aktualisieren“ und „Profil aktualisieren“ (bis zu deren Einführung nach „Speichern“ in der Profilmaske). Stattdessen kommt genau eine Notifikation: „Preset „{Name}“ übernommen“, „Profil „{Name}“ übernommen“, „Preset „{Name}“ aktualisiert“ bzw. „Profil „{Name}“ aktualisiert“. Andere Module mit demselben Preset oder Profil zeigen die Meldung nach F16 (CodeZilla)
  - **E60** Scheitert das Laden der Sperren trotz Behebung (z. B. Server nicht erreichbar), bleiben die Einstellungen gesperrt und ausgegraut; eine eigene Meldung gibt es nicht, die bestehende Notifikation „Server nicht erreichbar“ genügt (CodeZilla)
  - **E61** In den Moduleinstellungen („Bearbeiten“ und „Überwachen“) entfallen Text und Symbol zu Sperre und Ausblendung, auch „Gesperrt“ an der Preset-Auswahl; gesperrte Einstellungen sind nur ausgegraut (G3), im Preset ausgeblendete sehen Admins ausgegraut wie gesperrte. Schloss und Auge gibt es nur im Preset-Panel auf der Seite „Module“ (CodeZilla)
  - **E62** Ursache von F32: Das Preset wurde endgültig gelöscht, damit fehlen auch seine Stände. Dann gilt `docs/spec/presets.md` („Preset gelöscht oder nicht mehr vorhanden: `_preset` wird entfernt, die Werte bleiben; kein Fehler“): Das Modul hat keine Sperren mehr, die Werte bleiben, es erscheint „Preset „{Name}“ wurde gelöscht.“ mit Warnzeichen (E57); nur andere Ladefehler folgen E60 (CodeZilla)
- [x] Fehler: Beim Speichern erscheint „Unbekannte Einstellung: target“ (Martin, aus C7)
  - Stand: Die Meldung kommt nur beim Speichern von Presets (`marathon/server/db/preset_writes.py:170`, `:189`, `:192`); bei Transcode ist `target` keine eigene Einstellung, sondern die Spalte „Ordner“ der Ausgänge (`marathon/modules/transcode/__init__.py:71`), bei Kopieren und Verschieben eine eigene Einstellung


**4. Workflow-Editor: Hauptmenüleiste**

- [x] „Starten“ und „Abbrechen“ sind so groß wie „Verwerfen“ und „Speichern“ (Martin)
- [x] Ein Workflow mit ungespeicherten Änderungen lässt sich nicht starten (Martin)
  - **E34** „Starten“ ist dann gesperrt mit dem Hinweis „Erst speichern oder verwerfen“ (CodeZilla)

**5. Hauptmenüleisten und Kopfbereich**

- [x] Alle Hauptmenüleisten nach den Entscheidungen F22 und den Regeln H0–H6 vereinheitlichen (Martin); H0 (Hervorhebung) steht in `docs/spec/ui-rules.md`
  - Stand: Die Seite „Module“ hebt „Neues Preset“ und „Neues Profil“ bewusst beide hervor (Martin)
  - **F22** Entscheidungen zur HTML (Nummern wie dort, Martin):
    - 3 Workflows: „Löschen“ ganz nach rechts, „Teilen“ zwischen „Duplizieren“ und „Starten“/„Pause“
    - 8 Module: „Löschen“ nicht hervorgehoben, wie „Löschen“ bei Workflows; „Neues Preset“ und „Neues Profil“ bleiben beide hervorgehoben
    - 12 Asset-Detail: „Abbrechen“ mit dem roten X wie sonst; „Freigeben“/„Anhalten“ und „Abbrechen“ tauschen die Plätze (Play links, X rechts)
    - 14 Nutzer: obere Leiste bleibt; zusätzlich je Zeile „Alle abmelden“ und „Löschen“ als Symbole (wie im Papierkorb)
    - 15 Worker, von links: „Client herunterladen“, „Starten“, „Jobs abbrechen“, „Bearbeiten“, „Version ausrollen“, „Zulassen“, „Entfernen“; „Client herunterladen“ als normaler Knopf
    - 18 Einstellungen: „Jetzt sichern“ heißt „Backup erstellen“; „Speichern“ steht ganz links
  - Regeln, abgeleitet aus F22 und der Durchsicht der Leisten (CodeZilla; Martin: alle OK):
    - **H1** Links erschaffen, rechts beenden: Die hervorgehobene Aktion steht ganz links, nie rechts; „Löschen“, „Entfernen“ und „Abbrechen“ stehen ganz rechts (aus F22, 18). Heute verletzt: Workflows („Teilen“ nach „Löschen“), Einstellungen („Speichern“ rechts)
    - **H2** Play links, X rechts, direkt nebeneinander: „Starten“, „Freigeben“ bzw. „Pause“ steht unmittelbar links von „Abbrechen“ (aus F22, 12). Heute verletzt: Asset-Liste und Asset-Detail
    - **H3** Eine Aktion – ein Name – ein Symbol, und ein Symbol nur für eine Aktion. Heute verletzt: „Abbrechen“ in der Asset-Liste mit Kreis-X (wie F22, 12); „Wiederherstellen“ im Papierkorb oben mit `undo`, in der Zeile mit Kreispfeil; derselbe Kreispfeil steht für „Erneut verarbeiten“; `save` für „Backup erstellen“ und „Speichern“; `upload` für „Backup einspielen“ und „Update einspielen“; Stift für „Öffnen“ (Workflows) und „Bearbeiten“ (Worker, Reiter)
    - **H4** Knöpfe springen nicht: Alle Aktionen einer Leiste sind immer sichtbar und gesperrt, wenn sie nicht passen; ausgeblendet wird nur, was der Nutzer nie darf. Heute verletzt: Workflows („Eigenschaften“, „Abbrechen“, „Löschen“, „Teilen“ erscheinen erst mit Auswahl)
    - **H5** Zeilensymbole folgen der Leiste: Tabellen mit Symbolen je Zeile (Workflows, Worker, Papierkorb, Module, künftig Nutzer) nutzen dieselben Symbole in derselben Reihenfolge wie die Leiste; H1–H3 gelten auch dort
    - **H6** Kein Pfad im Kopfbereich: Nach F23 gilt das auch für das Asset-Detail („Assets / {Workflow}“); dort bleibt „Zurück“
  - **E58** Seite „Worker“: Die Reihenfolge aus F22, 15 gilt; „Jobs abbrechen“ steht nach H2 direkt rechts von „Starten“, ganz rechts steht „Entfernen“. H1 heißt damit: Die stärkste beendende Aktion („Löschen“, „Entfernen“) steht ganz rechts, „Abbrechen“ folgt H2 (CodeZilla)
  - Hinweis: Aktionen für Assets stehen auf der Seite „Assets“ und im Reiter „Assets“ in einer eigenen Leiste unter den Status-Reitern, auf allen anderen Seiten in der Hauptmenüleiste; im Reiter „Assets“ belegt die Workflow-Steuerung die Hauptmenüleiste. Ich schlage vor, das so zu lassen
- [x] **F23** Workflow-Ansicht: Der Pfad „Workflows / {Name}“ über dem Titel entfällt; man sieht auch ohne ihn, wo man ist (Martin)
- [x] **F24** Navigation links: Der Name über „Abmelden“ (beim Konto „Server“ steht dort „Server“) entfällt (Martin)
- [x] Analyse zeigt in Palette und Modul ein Fragezeichen: Ihr Symbol `shield-check` fehlt in `ui/src/components/Icon.tsx` (CodeZilla, gefunden beim Dummy)

### Module – übergreifende Entscheidungen

- **E2** Metadaten – Schlüssel – `snake_case`: `clip_id`, `identifier`, `title`, `collection`, `veritone_id`, `masters`, `ffe_tafel`, `silence_expected`, `restore_master`
- **E24** Zugangsdaten – Ort und Rechte – Einstellungen → neuer Abschnitt „Anbindungen“ (EditShare, Veritone, später ARK), nur für Admins wie SMTP, nur in der Datenbank; der Worker erhält sie nur mit dem Job, speichert sie nicht und schreibt sie nie ins Log
- **F2** Bestand – kein Bestand aus Marathon 1; nichts darf den Stand von Marathon 1 überschreiben
- **E31** Schutz – Marathon 2.0 schreibt nie in Felder, Dateien oder Aufträge, die Marathon 1 nutzt; schreibende Module gegen EditShare, Veritone und ARK laufen bis zur Inbetriebnahme nur gegen Testfelder oder bleiben ausgeschaltet
- Entschieden: Die Fachlogik aus `TOOLBOX`, Searcher und `ES-ARK-API` wird als Marathon-Code nachgebaut, ohne Abhängigkeit auf diese Tools (Martin); neue Fremdpakete kommen mit Kern und Worker-Client oder als Zusatzprogramm (Entscheidung Dev & Prod: neue Abhängigkeiten = Kern-Update)

### Release Modul „Wenn“ (Weiche)

- [ ] Weiche nach Metadaten und Dateisystem, z. B. `ffe_tafel`, Kollektion, Präfix des Identifiers, `veritone_id` vorhanden, Datei vorhanden
  - **E4** Regeln von oben nach unten: Feld, Bedingung (gleich, beginnt mit, enthält, vorhanden, leer), optional ohne Groß-/Kleinschreibung; je Regel ein Ausgang plus „Sonst“; die erste passende Regel gilt
  - **E29** Bedingungen auf Metadaten (E4), Listen (E28) und Dateisystem („Datei vorhanden“); je Regel ein Ausgang plus „Sonst“. Die Bedingung „steht auf Liste“ kommt mit dem Release Modul „Liste“ (CodeZilla)
  - **E5** Beispiel Clip ohne Veritone-ID: Weiche „`veritone_id` vorhanden“ → nein → Warten → zurück zur Weiche; die ID ergänzt die wiederholte Suche (F9)

### Release Modul „Liste“

- [ ] Benannte Liste für alle Workflows: Assets auf eine Liste setzen, Liste als Quelle, Bedingung „steht auf Liste“ im Wenn-Modul (Martin)
  - **F3** Zweck – zum Ansehen und zum Übergeben an andere Workflows oder Module (Sammeln); Beispiel: 200 Restores scheitern am fehlenden Band, genau diese Assets sammeln, Band einlegen, nur sie neu restoren; Listen erlauben weitere Sortierungen: eine große Suche, dann mehrfach filtern über Weichen in verschiedene Pfade
  - **E28** Modell – benannte Liste in der Datenbank, für alle Workflows; Einträge mit Asset-Bezug oder Schlüssel und Status; Module „Auf Liste setzen“, Liste als Quelle und Bedingung „steht auf Liste“ im Wenn-Modul; der Interpreter füllt eine Liste aus Excel, CSV oder JSON (ersetzt E6, E7)
  - **F11** FTP – zweiter Durchgang: Ausgabeordner als Quelle (Fileingest, manuell), Analyse und Kopieren; welche Clips schon auf dem FTP sind, hält eine Liste fest (auf Liste „fertig“ und Datei vorhanden → Analyse → Kopieren → Eintrag „auf FTP“); beliebig wiederholbar ohne Dubletten, auch aus einem anderen Workflow
  - **E20** Test-Modus – eigener Workflow mit Liste als Quelle und ohne ausliefernde Module; keine Wirkung auf die Produktion
  - Anwendungsfälle: FFE-Liste als Bedingung (F4), Zielordner je Kollektion, Testliste als Quelle (E20), Liste „auf FTP“ (F11)

### Release Modul „Interpreter“

- [ ] Liest externe Dateien (Excel, CSV, JSON), füllt daraus eine Liste und speist die Werte als Bedingung ins Wenn-Modul ein (Martin)
  - **F4** Beispiel FFE: „Name ist Element von Liste FFE“ → Merge mit Preset „ffe_filmtafel“ → Transcode (Release Merge); setzt `ffe_tafel` (Vorlage: FFE-Abgleich im alten Marathon)
  - **E18** (Teil) „Stille erwartet“ ist das Metadatum `silence_expected`, gesetzt über Interpreter und Wenn-Modul nach Kollektion und Identifier-Präfix (Vorlage: `expected_silence`/`silent_clips`)
  - `silence_expected` liest nur noch die Analyse, nicht Transcode (Martin)

### Release Modul „Fileingest“

- [ ] Quelle, die einmal mit dem Workflowstart oder manuell einen Ordner einliest und Assets erzeugt; sie bekommt keine Assets
  - **F5** Vorarbeiten (vorhandene Master und Proxys) erfasst der Fileingest; ersetzt „Datei finden nach Muster“ (Vorlage: `ingest-master`, `ingest-proxy` über die DEFA-ID)
  - Ausgabeordner als Quelle für einen zweiten FTP-Durchgang (F11)

### Release Prioliste nach Metadaten

Erweiterung der bestehenden Prioliste.

- [ ] Reihenfolge je Modul nach Metadatum (z. B. Kollektion; Vorlage `res/priority.txt`), Metadaten je Eintrag bearbeiten
  - **E11** Einträge sind Werte eines gewählten Metadatums (z. B. `collection`); nicht aufgeführte Werte folgen nach Eingangszeit; je Modul eine Prioliste über den bestehenden Datenausgang
- [ ] Das Modul Prioliste bekommt einen Eingang und wirkt als Filter: Alle Assets gehen hinein, werden nach der Prio neu sortiert und gehen in neuer Reihenfolge hinaus (Martin)
  - Offen: Verhältnis zu E11 (Prioliste je Modul über den Datenausgang), geklärt bei der Überarbeitung des Moduls
- [ ] „Bearbeiten“ und „Entfernen“ nur als Symbol (Martin)

### Release Analyse

Erweiterung der bestehenden Analyse. Vorlage: `PROGRESS-MAM/AQC`.

- [ ] Mit `ffe_tafel` prüft die Analyse gegen das Referenzbild der FFE-Tafel aus dem Preset-Ordner
- [ ] Prüfplan „Ton“, z. B. für die Prüfung vor dem FTP: beide Kanäle, keine Stille, kein Rauschen
  - **E18** Prüfplan-Preset wie AQC `qc_plan`; `ffe_tafel` schaltet die FFE-Tools zu, Referenzbild aus dem Preset-Ordner; im Prüfplan „Ton“ gilt die Ausnahme „Stille erwartet“ nicht (wie AQC)
- [ ] Profildialog überarbeiten (Martin)

### Release Modul „API“

Vorlagen: `PROGRESS-MAM/ES-Search`, `TOOLBOX`, altes Marathon (`core/editshare.py`, `veritone.py`).

- [ ] Baustein „API“ mit Adaptern je System im Kern: EditShare, Veritone und „REST allgemein“ für fremde Systeme; Anbindungen unter Einstellungen → „Anbindungen“ (E24)
- [ ] Preset bzw. Variante „EditShare“ mit der Aktion „Felder lesen“ (EditShare-Feld → Metadatum) oder „Felder schreiben“ (Muster → EditShare-Feld); Feldliste, Zuordnung und „Clip finden über“ im Preset
  - Anwendungsfall: EditShare-Feld `39d 10 Mbit Proxy Path` mit dem Pfad des Proxys setzen
- [ ] Preset „Veritone – Felder lesen“
- [ ] Fehler beim Schreiben: Versuchsregel, danach „Fehler“
  - **E23** Versuchsregel, danach Ausgang „Fehler“; im Workflow führt „Fehler“ über Warten zurück zum Modul (wie das alte Wiederholen je Zyklus), wiederholte Fehler stehen im Modul-Log
- Entschieden: ein Baustein „API“; je System ein Adapter im Kern (EditShare, Veritone, dazu „REST allgemein“ für fremde Systeme); die spezifische Ausprägung ist ein Preset bzw. eine Variante; ersetzt „ein Baustein je System“ (Martin, Schnitt CodeZilla)
- Entschieden: Prüfen übernimmt das nachgeschaltete Wenn-Modul (F10); die Suche ist ein eigener Quellbaustein ohne Eingang auf denselben Adaptern (CodeZilla)

### Release Quelle „EditShare-Suche“

Vorlagen: `PROGRESS-MAM/ES-Search`, Searcher, altes Marathon (`update-index`; `core/search.py`, `veritone.py`, `index.py`). Nutzt die Adapter aus dem Release Modul „API“.

- [ ] EditShare-Suche ∩ Veritone (Barcode = Identifier in derselben Kollektion); legt je Clip ein Asset mit Metadaten an (`clip_id`, Identifier, Titel, Kollektion, `veritone_id`, Masterdateien mit Hash, Größe und Bändern) und erkennt schon erfasste Clips an der `clip_id`
  - **F8** Zeitpunkt – eigener Zeitplan, bei jedem Workflow-Lauf (auch nach Zeitplan) und manuell
  - **F9** wiederholte Suche – wie heute
  - **F10** unvollständige Metadaten – Suche wie heute (der Searcher ist Vorlage), sie liefert leere Felder; ein nachgeschaltetes Wenn-Modul prüft die kritischen Metadaten und gibt die Assets frei
  - **E21** Umfang – Kollektionen als Einstellung der Quelle; Kriterien und Feldzuordnung wie `core/search.py` und `core/index.py`; je neuer `clip_id` ein Asset, eine vorhandene `clip_id` (auch erledigt) ergibt kein neues Asset

### Release Modul „Letzte Prüfung“

Vorlagen: altes Marathon (`send-to-ftp`; `core/ftpcheck.py`).

- [ ] Prüft je Asset neu in EditShare und Veritone, z. B. vor dem FTP
  - **E22** Kriterien wie alt (genau ein EditShare-Clip, Kollektion, Identifier, Titel und Veritone-ID wie in den Metadaten, Identifier eindeutig in der Kollektion, Barcode genau ein Veritone-Asset); Ausgänge „Bestanden“, „Nicht bestanden“, „Fehler“ (Dienst nicht erreichbar)
  - FTP-Durchgang siehe F11

### Release Modul „Restore (ARK)“

Vorlagen: `PROGRESS-MAM/ES-Restore`, `ES-ARK-API`, altes Marathon (`core/restore.py`, README „Restore-Sammeljobs“).

- [ ] Sammeljobs im Kern: Ein Modul fasst wartende Assets nach einem Schlüssel zu einem Job zusammen; Ergebnisse je Asset schon während des Jobs (alt: Teilberichte)
- Entschieden: Baustein „ARK Restorer“, aufgesetzt als universeller Restore-Baustein, der über eine API Daten von LTO herstellt; die Besonderheiten von EditShare ARK (große Jobs, Bandsperren) liegen im ARK-Teil; eine allgemeine Ableitung erst, wenn andere Restore-Systeme bekannt sind (Martin)
- [ ] Baustein „Restore (ARK)“: kleine Sammeljobs nach Hauptband, Anzahl und Größe aus dem Preset; Hauptbänder laufender Jobs sind gesperrt; ein Versuch je Asset; vollständig, wenn jede Datei restauriert und so groß wie in EditShare ist
  - **F12** Jobs – große Jobs lohnen sich nicht; 2 kleine Jobs, weil es 2 Laufwerke gibt
  - **E30** Jobs – nur kleine Sammeljobs; Anzahl gleichzeitiger Jobs und Dateien je Job kommen aus dem Preset (z. B. 2 × 50); keine Höchstzahl im Kern
  - **E25** Bandauswahl – im Baustein; der Kern liefert die wartenden Assets mit Metadaten und die Sammeljob-Schnittstelle
  - **E26** Datei des Assets – nach dem Restore der Clip-Ordner; aufgeräumt wird mit dem Baustein „Löschen“ (Datei oder Ordner des Assets)
  - **E27** Stopp – Stopp bricht den laufenden ARK-Auftrag ab, soweit die ARK API es erlaubt; bei Pause läuft er zu Ende wie jeder Job
- [ ] Speicherreserve, Stillstand und gesperrte Bänder regelt der Baustein wie ES-Restore heute

### Release Modul „Mail senden“

- [ ] Modul, das aus einem Workflow eine Mail versendet; nutzt den zentralen Mailversand (Martin)
  - Offen: Empfänger, Betreff und Inhalt (z. B. mit Metadaten), Versand je Asset oder gesammelt

### Release Modul „Merge“

Eigener Release, später, keine Prio (Martin). Vorlage: `PROGRESS-MAM/Transcoder` (Abschnitt „Merge und Timecode“, FFE-Regeln im Marathon-Adapter).

- [ ] Neues Modul „Merge“: macht aus mehreren Quellen einen Stream; dieser geht in Transcode als Quelle, Transcode speichert ihn als Datei (Martin)
  - Vorschlag: Merge schreibt keine Datei, sondern legt die Zusammenstellung (Segmente in Reihenfolge) am Asset ab; Transcode rendert sie in seinem einen ffmpeg-Lauf (wie `merge` im Transcoder). Segmente: Datei, Schwarzbild mit Sekunden, die Quelle selbst. Ausgänge „Erfolg“, „Abgelehnt“ (Segment fehlt, mehrdeutig oder passt nicht), „Fehler“
  - Offen: Merge allgemein (Segmente frei im Preset) oder nur FFE; Assets ohne `ffe_tafel` (durchreichen oder Weiche über das Wenn-Modul)
- [ ] FFE-Filmtafel: Merge liest `ffe_tafel` (FFE-Tafel bzw. Referenzclips); bei `true` Tafel-Clip + 1 s Schwarz + Film, der Film beginnt beim alten Start-TC (Vorlage: 9 s Tafel + 1 s Schwarz = 10 s vor dem Film); daraus entsteht im Transcode der neue Master mit FFE-Tafel
  - **E13** Referenzdateien – Tafel-PNG und FFE-Clips liegen in einem Ordner auf einer Freigabe, der im Preset steht; der Worker liest sie dort; angepasst: der Ordner steht im Merge-Preset (CodeZilla)
  - Auswahl wie Vorlage: genau der FFE-Clip mit Bildgröße und fps der Quelle; keiner oder mehrere → „Abgelehnt“; Segmente ohne Ton → Stille
  - Vorlage: `silence_expected` zusammen mit `ffe_tafel` → „Abgelehnt“ zur manuellen Prüfung; ist das Interlacing für den neuen Master unklar, „Abgelehnt“ ohne Rendern
  - **E14** eigenes Asset über den Ausgang „Neuer Master“ mit kopierten Metadaten (wie „Original“ beim Kopieren); der Proxy läuft über „Erfolg“ und trägt den Restore-Master als `restore_master` für Löschen oder Verschieben nach der Analyse
  - E14 angepasst: „Erfolg“ ist der Ausgang des jeweiligen Profils; der neue Master ist ein Ausgang mit Master-Profil statt eines festen Ausgangs „Neuer Master“ (CodeZilla)
  - **F6** Prüfungsablage – der Restore-Master wartet vor einer Weiche, die bestandene Analyse gibt sie frei, dann Löschen; alte Master sammeln = Löschen durch Verschieben ersetzen; Aufräumen von Hand oder mit einem eigenen Flow
  - Anwendungsfall: Interpreter/Wenn setzt `ffe_tafel` (F4) → Merge (Preset „ffe_filmtafel“) → Transcode (Ausgänge Proxy und Master) → Analyse mit Referenzbild (Release Analyse)

### Release Modul „Reports“

Niedrige Priorität, ganz hinten (F1).

- [ ] **F1** ein Modul „Reports“ als Sammler für Assets und deren Status, dazu die Seite „Reports“
- [ ] Berichte: Tagesbericht (Zahlen je Stufe und Kollektion, FTP), Detailbericht je Stufe mit den Fehlern je Asset und den häufigsten Analyse-Kriterien, Fehlerlisten von Suche, Abgleich und Ingest (Vorlage: Berichte des alten Marathon)

## Backlog

### Assets und Daten

- [ ] Assets hinzufügen: manuell und einfacher Listenimport
  - Über ein Modul oder die Workflow-Ansicht, nicht über die Asset-Liste des Workflows (Martin)
- [ ] Asset-Aktionen im Workflow und in der Asset-Ansicht: Nach oben, Abbrechen, Anhalten/Freigeben, Entfernen
- [ ] Aufbewahrung und Aufräumregel der Daten (blockweises Entfernen alter Historien/Logs)
  - Offen: Daten pro Workflow oder global aufheben?
  - Offen: Größenordnung (Assets je Workflow, Anzahl Worker), Aufbewahrungsdauer und konkrete Aufräumregel (was wird wann entfernt?)


### Reports

- [ ] Reports ausbauen: weitere Filter und Kennzahlen

### Worker

- [ ] Workereinstellungen: Oberfläche überarbeiten und Rangfolge der Bedingungen klären (Martin)
  - Erst nach Inbetriebnahme von Prod: Dev nimmt keine Worker-Clients an, die Einstellungen lassen sich erst dort wieder ansehen (Martin)
  - Stand: Reihenfolge Zeitplan, dann Programme, dann Leerlauf; der Leerlauf zählt nur, wenn der Zeitplan es erlaubt und kein gesperrtes Programm läuft
  - Offen: was an der Oberfläche geändert wird und ob die Rangfolge so bleibt (Martin)

### Mailversand

- [ ] Versand über Microsoft Graph API (Microsoft 365) als weitere Methode neben SMTP; SMTP bleibt die universelle Methode
  - Offen: Details klärt Martin (App-Registrierung im Tenant, Berechtigung zum Senden, Wahl der Methode in Einstellungen → Mailversand); Einrichtung wie bei SMTP nur über die Oberfläche, Daten nur in der Datenbank

### Zugang und Sicherheit

- [ ] Ausgeblendete Preset-Einstellungen: Die Graphdaten eines Workflows (`GET …/graph`) enthalten deren Werte weiterhin für alle mit Leserecht; die Oberfläche zeigt sie Nutzern nicht. Eine Bereinigung braucht auch die Prüfung der Einstellungen in der Oberfläche (fehlende Pflichtwerte) (CodeZilla, aus E67)
- [ ] Sperren in den Moduleinstellungen bei stillem Neuladen der Preset-Liste: Liefert der Preset-Stand eines noch nicht gespeicherten Moduls 404, während die Liste im Hintergrund neu lädt, kann kurz „Preset wurde gelöscht.“ erscheinen, und die Einstellungen sind frei. Der Server setzt Sperren beim Speichern durch, ausgeblendete Werte sind für Nutzer schon gefiltert (E67); `use_data` meldet das stille Neuladen nicht als laufend (CodeZilla, aus T8c)
- [ ] „Preset aktualisieren“ und „Profil aktualisieren“ senden keinen erwarteten Stand: Ändert jemand das Preset oder Profil zwischen dem Laden der Liste und dem Speichern, überschreibt der Editor diese Änderung. Abhilfe wäre ein erwarteter Stand im `PUT` mit `409` bei Abweichung (CodeZilla, aus T9c1)
- [ ] Warnzeichen am Modul für ungespeicherte Entwürfe: Nach einem Preset-Wechsel oder einer Übernahme im Editor und bei neu eingefügten Modulen fehlen bis zum Speichern die Graphdaten des Presets; das Warnzeichen am Modul erscheint dann erst nach dem Speichern, die Meldungen in den Moduleinstellungen sind vorhanden (CodeZilla, aus T9d)
- [ ] Anbindung an übergeordnetes Ökosystem (SSO / Landingpage mit Tool-Übersicht ohne zweiten Login in Marathon; nutzt `AuthProvider` und `users.external_subject` aus dem Release Zugang & Nutzer)
  - Offen: Übernimmt der übergeordnete Server nur den Login oder auch mehrere Instanzen/Mandanten?
- [ ] Geführte Ersteinrichtung: Der erste Admin hinterlegt seine E-Mail-Adresse und erhält darüber den Code; der Zugang über das Konto „Server“ per `admin-code` bleibt
  - Erst nach Klärung des Mail-Wegs (SMTP, Graph API) und nach wichtigeren Releases
- [ ] Öffentlicher Zugang aus dem Internet (HTTPS im LAN kommt mit Release HTTPS)
  - Offen: Übernimmt den Zugang von außen ein übergeordneter Server / Reverse-Proxy?
- [ ] Papierkorb auch für Nutzer, aber nur mit deren Elementen; der Papierkorb des Admins zeigt alles (Martin)
  - Stand: Seite und Schnittstelle des Papierkorbs sind nur für Admins freigegeben

### Medien

- [ ] Reparaturmodule: Ton belegen (hörbare Kanäle, Dubletten), schwarze Ränder entfernen, Deinterlacing mit Analyse; Transcode repariert nichts (Martin; Vorlage: Fixes im `PROGRESS-MAM/Transcoder`)
- [ ] Bildrate wandeln: eigenes Modul, erst bei Bedarf (Martin)

### Doku

- [ ] Versionsregel vereinheitlichen: `AGENTS.md` (2.0.0 bis zum Produktivbetrieb) widerspricht `docs/spec/dev-prod.md` und README (ab 0.1.0, je Release letzte Stelle +1) – Offen: welche gilt (Martin) -- martin: versionsregel 2.0.0 bis Prod gilt, Regel 0.1.0 war mein Fehler, bitte verwerfen

### Dateiserver

- [ ] Datei-Dialog unter Windows: Die Anmeldung an den Dateiserver liegt außerhalb des Zeitlimits von 10 s; ein hängender Server lässt den Dialog länger warten (bestand schon vor dem Release Dateiserver-Zugang & Feinschliff)
- [ ] Datei-Dialog unter Linux: Eine fehlende Freigabe meldet „nicht lesbar“ (502) statt „nicht gefunden“ (404), weil der Helfer „nicht gefunden“ und „nicht erreichbar“ nicht unterscheidet
- [ ] Linux: Ein Passwort mit Zeilenumbruch lässt sich nicht einhängen (der Helfer liest Benutzername und Passwort zeilenweise); die Prüfung der Zugangsdaten lässt Zeilenumbrüche bisher zu
- [ ] Linux-Scan: Während des ersten Einhängens (bis 45 s) sendet der Worker noch keine Lebenszeichen; der Server kann den ersten Scan abbrechen, der nächste läuft mit bestehendem Einhängepunkt
- [ ] Einstellungen → Dateiserver → Bearbeiten: „Passwort löschen“ wird ein rotes Papierkorb-Symbol hinter dem Auge-Symbol; heute ist der Knopf größer als der Text (Martin)
- [ ] Windows: Dateiserver hinzufügen, erste Anmeldung gelingt, Verbindung löschen, erneut anmelden → „Zugriff verweigert“ (Fehler 5) (Martin)
  - Vorschlag: Ursache im Log prüfen; beim Löschen die von Marathon aufgebaute Sitzung zum Server trennen und vor einer neuen Anmeldung eine verbliebene Sitzung abbauen (Windows hält die alte Anmeldung je Server)
  - Offen: welcher Weg gilt, klären wir mit dem Log (Martin)

### Änderungen Martin (diesen Bereich immer im Doc belassen!)

Eingang für neue Punkte; einsortierte Punkte tragen den Vermerk „(Martin)“.
