# UI-Regelwerk

Feste Regeln für die Oberfläche (`ui/src`), seit Release „UI-Regelwerk“. Leitlinie: Mit dem Regelwerk sieht Marathon aus wie heute, nur stringenter (Martin).

- **G** = gestalterisch, im Code erzwungen (Tokens, Basiskomponenten, Prüftest)
- **B** = bedienerisch (Martin)
- **H** = Hauptmenüleisten
- Nummern werden nie neu vergeben. Wo eine andere Spec widerspricht, gilt dieses Regelwerk.

## G – Gestaltung

### G1 Größenklassen

Maße kommen aus Tokens in `ui/src/theme/tokens.css`, nie aus Einzelwerten je Element. Nebeneinanderstehende Elemente haben dieselbe Größenklasse. Ein Wert ohne passende Klasse wird auf die nächste Stufe gesetzt (bei Gleichstand die kleinere); eine neue Stufe kommt nur mit Eintrag hier.

**Bedienelemente** (Knopf, Feld, Auswahl):

| Klasse | Höhe | Schrift Knopf / Feld | Symbol | Einsatz |
|---|---|---|---|---|
| `sm` | `--control-sm: 24px` | `--font-size-xs` / `--font-size-sm` | `--icon-sm` | Symbole in Tabellenzeilen und Listenfeldern |
| `md` | `--control-md: 28px` | `--font-size-sm` / `--font-size-md` | `--icon-sm` | Standard: Leisten, Panels, Formulare, Seitenleiste |
| `lg` | `--control-lg: 36px` | `--font-size-md` / `--font-size-md` | `--icon-md` | Einzelaktion auf Anmelde- und Download-Seite |

**Symbole:** `--icon-sm: 14px`, `--icon-md: 16px`, `--icon-lg: 20px`; Strichstärke `--icon-stroke: 1.75`. `Icon` nimmt `size="sm" | "md" | "lg"` (Standard `sm`); Größe und Strichstärke setzt CSS.

**Schrift:** `--font-size-xs` 11, `-sm` 12, `-md` 13, `-lg` 15, `-xl` 20, `-xxl` 28 px; Sperrschrift für Großbuchstaben `--letter-spacing-caps: 0.08em`, für Code-Felder `--letter-spacing-code: 0.3em`.

**Abstände:** `--space-0-5` 2, `--space-1` 4, `--space-1-5` 6, `--space-2` 8, `--space-3` 12, `--space-4` 16, `--space-5` 24, `--space-6` 32 px.

**Radien:** `--radius-sm` 3, `--radius-md` 6, `--radius-lg` 10 px, `--radius-full` 999 px.

**Linien:** Haarlinie `1px` (einzige erlaubte feste Breite für `border`, `outline`, Trennlinien); Markierung `--line-mark: 2px` (aktiver Reiter, aktiver Menüpunkt, Statuskante).

**Breiten:**

| Token | Wert | Einsatz |
|---|---|---|
| `--width-list` | 240px | Liste oder Navigation neben dem Inhalt |
| `--width-label-sm` | 104px | Beschriftungsspalte der Seitenleiste |
| `--width-label-md` | 200px | Beschriftungsspalte in Formularen |
| `--width-panel-min` | 320px | Mindestbreite des Seitenpanels |
| `--width-panel` | 520px | Seitenpanel |
| `--width-page-sm` | 560px | schmale Seiten und Karten |
| `--width-dialog` | 640px | Dialoge |
| `--width-page` | 840px | Inhaltsseiten (Einstellungen, Nutzer, Module, Worker-Steuerung) |
| `--width-dialog-lg` | 960px | Datei- und Ordner-Dialog |
| `--width-page-lg` | 1100px | Asset-Detail |

Tabellen- und Textspalten nutzen `ch` (Monospace-Schrift), `fr` oder `%`, keine Pixel. Rahmengrößen (`--sidebar-width`, `--header-height`) bleiben Tokens.

### G2 Farben

Farben nur aus Tokens in `ui/src/theme/tokens.css`; in Komponenten keine Farbwerte (Hex, `rgb()`, `hsl()`) und keine Farbwörter außer `transparent`, `currentColor`, `inherit`. `color-mix()` nur mit Tokens. Text auf Rot: `--text-on-danger`; hervorgehobener Text bei Mouse-over: `--text-strong`. Mit Laufzeitwerten gesetzte Farben (z. B. `--tab-color`) stammen aus `ui/src/theme/status.ts`, das nur Tokens liefert.

### G3 Gesperrt ist ausgegraut

- Gesperrt, deaktiviert und schreibgeschützt sind ein Zustand. Eine einzige Regel in `ui/src/theme/global.css` für `:disabled` und `[aria-disabled="true"]` setzt Deckkraft `--opacity-disabled: 0.45` und Mauszeiger `default`; Hover-Effekte entfallen.
- Basiskomponenten setzen nur den Zustand: natives Element `disabled`; schreibgeschützte und zusammengesetzte Felder (Musterfeld, Zeilenfeld) `aria-disabled="true"` am äußeren Element. Kein Element setzt eigene Deckkraft oder Farbe für den Zustand.
- Verschachtelt wird nicht doppelt abgedunkelt.

### G4 Knöpfe

- Jeder Knopf und jeder Link, der wie ein Knopf aussieht, kommt aus der Knopf-Komponente `Button` (`ui/src/components/Button.tsx`); mit `href` wird sie zum Link mit Knopf-Textfarbe.
- Variante: **normal**, **hervorgehoben** (orange gefüllt), **Gefahr** (rotes Symbol; rot gefüllt nur in Bestätigungen, siehe H0). Form: mit Text oder **nur Symbol** (Beschriftung dann als Tooltip). Größe: `sm`, `md` (Standard), `lg` aus G1.
- **Nur Symbol** ist ohne Rahmen und Fläche, mit Fläche bei Mouse-over, wie heute die Symbolknöpfe in Zeilen und Listen.
- Leisten, Panels und Bestätigungen (`Toolbar`, `SlidePanel`, `ConfirmDialog`) nutzen `Button`.
- Bedienelemente, die keine Knöpfe sind (Reiter, Menüpunkte, Listeneinträge, Namen in Listen, Ausklapper, Auswahloptionen), bleiben native Elemente mit eigener Klasse. Ihre Klassen stehen in `non_button_classes` in `ui/tests/ui_rules_scan.mjs`.

### G5 Stile in Stylesheets

Inline-Styles (`style=`) nur für Laufzeitwerte: Position, Größe aus Geometrie, Fortschritt, gesetzte Custom Properties. Feste Werte stehen im Stylesheet.

### G6 Keine Unterstreichung

Text, Namen und Links werden nie unterstrichen, auch nicht bei Mouse-over; Mouse-over zeigt sich über Farbe oder Fläche.

### Prüftest

`ui/tests/ui_rules.test.mjs` liest alle CSS-, TS- und TSX-Dateien unter `ui/src` außer `tokens.css` und meldet mit `pfad:zeile`:

- feste Maße in `px`, `rem`, `em` außer der Haarlinie `1px` und Media-Breakpoints (G1)
- Farbwerte und Farbwörter (G2)
- eigene Deckkraft oder Farbe in Regeln für `:disabled`, `[aria-disabled]` und gesperrt-Klassen außerhalb von `global.css` (G3)
- `<button>` und Links mit Knopfklasse außerhalb von `Button.tsx` (G4)
- `style=` mit festem Wert (G5)
- `text-decoration: underline` (G6)

Noch nicht umgestellte Stellen stehen in `ui/tests/ui_rules_baseline.json`; neu geschrieben wird sie mit `.tools/node/bin/node ui/tests/ui_rules_scan.mjs --write-baseline`, der Befehl kürzt nur (`--allow-new` nur nach Freigabe durch CodeZilla). Eine neue Stelle lässt den Test scheitern, eine behobene Stelle, die noch in der Liste steht, ebenfalls; so wird die Liste nur kürzer. Ausgenommen sind SVG-Pfade und Koordinaten des Workflow-Canvas.

## B – Bedienung (Martin)

- **B1** Es gibt nur ein Seitenpanel; es darf Seiten haben.
- **B2** Knöpfe sind kontextbezogen und dürfen je Kontext anders beschriftet sein (z. B. „Preset aktualisieren“ im Workflow, „Speichern“ im Preset-Panel).
- **B3** Wenige Klickschritte für häufige Einstellungen.
- **B4** Listen: Ein Klick auf den Namen öffnet die Einstellungen des Eintrags, ein Doppelklick auf den Listeneintrag öffnet ihn. Bei Workflows öffnet der Name die Eigenschaften und der Doppelklick den Workflow; bei den anderen Elementen ist beides dasselbe. Gilt für die Workflow-Liste, Module (Presets, Profile), Worker, Nutzer (Panel des Kontos, F100) und Assets (Asset-Detail, auch in der Modul-Aktivität des Editors). Ohne Einstellungspanel bleibt der Name Text: Dashboard (Doppelklick öffnet den Workflow). Nicht für den Papierkorb. Ein Doppelklick auf die Auswahlspalte wählt nur aus. Namen stehen in normaler Textfarbe mit der gemeinsamen Klasse `.list-name`: Mauszeiger Hand, Mouse-over mit `--text-strong`, keine Unterstreichung.
- **B5** Speichern nur mit Änderungen (Martin, F89): Knöpfe, die einen bestehenden Stand speichern („Speichern“, „… aktualisieren“), sind nur aktiv, solange es ungespeicherte Änderungen gibt. Maßgeblich ist der Vergleich mit dem zuletzt geladenen bzw. gespeicherten Stand; eine zurückgenommene Änderung gilt nicht als Änderung, ein eingetragenes Passwort- oder Geheimnisfeld gilt als Änderung. Nicht betroffen sind Knöpfe, die etwas Neues anlegen (auch wenn sie „Speichern“ heißen), sofort wirkende Aktionen (z. B. „Verbinden“, „Zertifikat erzeugen“, „Testmail senden“) und Neuladen. Weitere Sperrregeln (z. B. F72, F80) gelten zusätzlich. Gesperrt heißt ausgegraut (G3), nicht ausgeblendet (H4).
- **B6** Checkboxen statt Schalter (Martin, F94): Jede Ein/Aus-Einstellung ist eine native Checkbox (`accent-color: var(--accent)`); Schalter (Slider) gibt es nicht. In Formularen steht sie in der Feldspalte in `.form-checkbox` (`ui/src/components/FormField.css`, Höhe `--control-md`, vertikal mittig).

## H – Hauptmenüleisten

- **H0** Hervorhebung: Orange ist der Weg nach vorn, Rot bedeutet „beenden“.
  - Die Hauptaktion einer Seite, eines Panels oder Dialogs ist orange gefüllt: anlegen, speichern, ausführen, weiter, also das Gegenteil von zurück, beenden, schließen. Höchstens eine je Panel oder Dialog; auf der Seite „Module“ sind „Neues Preset“ und „Neues Profil“ beide hervorgehoben (Martin). Es muss nicht immer ein Knopf orange oder rot sein.
  - Außerdem markiert Orange, wie heute: die aktuelle Auswahl (aktiver Menüpunkt, aktiver Reiter, gewählter Listeneintrag, gewählte Quelle, Ansicht oder Freigabestufe), die Struktur (Abschnittsüberschriften, Symbol im Panelkopf, Sortierpfeil, Fokusrahmen, gesetzte Checkbox) und besondere Elemente (Filter „geteilt“ bzw. „Mit mir geteilt“, Platzhalter im Musterfeld, Symbole der Palette, Schloss am Modul, Linie beim Verbinden, Textlinks in Hinweisen und Texten). Namen in Listen sind nicht orange (B4). Eine neue orange Stelle kommt nur mit Eintrag hier.
  - Rot gefüllt nur in Bestätigungen (z. B. „Workflow abbrechen“, „Endgültig löschen“ im Panel); sonst zeigt Gefahr nur ein rotes Symbol. In Hauptmenüleisten gibt es keinen Knopf der Variante Gefahr; „Löschen“, „Entfernen“ und „Endgültig löschen“ sind dort normal, „Abbrechen“ und „Jobs abbrechen“ tragen das rote Symbol `jobs-cancel-red`.
  - Rotes Symbol (Gefahr) in Zeilen nur für Abbrechen, „Jobs abbrechen“ und das Entfernen eines Eintrags aus einem Feld (z. B. Zeitfenster, Zeilen, Freigaben, Pfadzuordnung) sowie „Endgültig löschen“ im Papierkorb; übriges Löschen, Wiederherstellen und Textknöpfe in Zeilen bleiben normal. Im Preset-Panel färbt die wirksame Regel einer Einstellung nur die Linien ihres Symbols rot: gesperrt → Schloss, ausgeblendet → Auge (Schloss normal).
- **H1** Links erschaffen, rechts beenden: Die hervorgehobene Aktion steht ganz links, nie rechts; die stärkste beendende Aktion („Löschen“, „Entfernen“) steht ganz rechts, „Abbrechen“ folgt H2. Verfeinert (Martin): Das gilt für Leisten oben. Oben rechts steht das Beenden (Schließen). Unten, in Fußleisten von Panels, Dialogen und Masken der Seitenleiste, steht rechts die Aktion, die weiterführt („Speichern“, „Anlegen“, „Starten“, Bestätigen), links davon „Abbrechen“ bzw. „Zurück“. Panelköpfe (Martin, F75): ganz rechts das Beenden („Schließen“; in den Moduleinstellungen und auf „Profil bearbeiten“ „Verwerfen“, F79, dort schließt ein Klick auf die freie Fläche), unmittelbar links davon die eine weiterführende Aktion (wie H2: Aktion und Beenden direkt nebeneinander); „Zurück“ ist Navigation und steht ganz links vor dem Titel.
- **H2** Play links, X rechts, direkt nebeneinander (Leisten oben; unten gilt H1): „Starten“, „Freigeben“ bzw. „Pause“ steht unmittelbar links von „Abbrechen“.
- **H3** Eine Aktion – ein Name – ein Symbol, und ein Symbol nur für eine Aktion. Zuordnung: Neu/Anlegen `plus`, Öffnen (Workflow) `external-link`, Bearbeiten `pencil`, Speichern `save`, Verwerfen `undo`, Starten/Freigeben `play`, Pause/Anhalten `pause`, Abbrechen `jobs-cancel-red`, Erneut verarbeiten `reprocess`, Duplizieren `copy`, Kopieren (in die Zwischenablage) `clipboard-copy`, Wiederherstellen `restore`, Löschen/Entfernen/Endgültig löschen `trash` (aus einer Liste nehmen), Herunterladen `download`, Backup erstellen `archive`, Backup einspielen `archive-restore`, Update einspielen `upload`, Teilen `users`, Eigenschaften `settings`, Abmelden `log-out`, Sperre aufheben `lock-open`, Einladung senden `send`.
- **H4** Knöpfe springen nicht: Alle Aktionen einer Leiste sind immer sichtbar und gesperrt, wenn sie nicht passen; ausgeblendet wird nur, was der Nutzer nie darf (fehlendes Recht am Objekt, Aktionen nur für Admins).
- **H5** Zeilensymbole folgen der Leiste: Tabellen mit Symbolen je Zeile nutzen dieselben Symbole in derselben Reihenfolge wie die Leiste; H1–H3 gelten auch dort. Zeilenaktionen ohne Gegenstück in der Leiste sind erlaubt (z. B. „Sperre aufheben“ bei Nutzern).
- **H6** Kein Pfad im Kopfbereich; im Asset-Detail bleibt „Zurück“.
