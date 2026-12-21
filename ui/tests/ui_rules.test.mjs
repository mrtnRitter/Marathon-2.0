import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import test from 'node:test'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { baseline_key, non_button_classes, parse_css_rules, scan_ui } from './ui_rules_scan.mjs'

const root_dir = fileURLToPath(new URL('../../', import.meta.url))
const rewrite = '.tools/node/bin/node ui/tests/ui_rules_scan.mjs --write-baseline'

function baseline_errors(findings, baseline) {
  const expected = new Map(baseline.map(({ key, count }) => [key, count]))
  const actual = new Map()
  const errors = []
  for (const finding of findings) {
    const key = baseline_key(finding)
    if (!actual.has(key)) actual.set(key, [])
    actual.get(key).push(finding)
    if (actual.get(key).length > (expected.get(key) ?? 0)) {
      const { rule, path, line, snippet } = finding
      errors.push(`${path}:${line} ${rule} Neue Abweichung: ${snippet}`)
    }
  }
  for (const [key, count] of expected) {
    const remaining = actual.get(key) ?? []
    if (remaining.length >= count) continue
    const [rule, path, ...snippet] = key.split('|')
    const line = remaining.at(-1)?.line ?? 1
    errors.push(`${path}:${line} ${rule} Veralteter Bestand (${remaining.length}/${count}): ${snippet.join('|')}`)
  }
  return errors.length ? `${errors.join('\n')}\nNeue Abweichungen beheben. Nur nach einem Abbau den Bestand neu schreiben:\n${rewrite}` : ''
}

function fixture(context, files) {
  const dir = mkdtempSync(join(process.env.TMPDIR || process.env.TEMP || process.env.TMP || '/tmp', 'ui-rules-'))
  context.after(() => rmSync(dir, { recursive: true, force: true }))
  for (const [path, text] of Object.entries(files)) {
    const target = join(dir, 'ui/src', path)
    mkdirSync(dirname(target), { recursive: true })
    writeFileSync(target, text)
  }
  return dir
}

const locations = findings => findings.map(({ rule, path, line }) => `${path.slice('ui/src/'.length)}:${line} ${rule}`)

test('UI-Regelwerk stimmt mit der Bestandsliste überein', () => {
  const baseline = JSON.parse(readFileSync(new URL('./ui_rules_baseline.json', import.meta.url), 'utf8'))
  const errors = baseline_errors(scan_ui(root_dir), baseline)
  assert.ok(!errors, errors)
})

test('G1: feste Maße, Haarlinien, Media-Bedingungen, SVG und Flow-Geometrie', context => {
  const dir = fixture(context, {
    'features/workflow-editor/editor.css': `@media (width > 90em) {
      .module-handle { width: 10px; border-width: 1px; margin: -1px; padding: 0rem; }
      /* .skip { width: 12px } */
    }`,
    'features/workflow-editor/Canvas.tsx': `import { Background as Grid } from '@xyflow/react'
    export const view = <><Grid size={3} offset="12px" />
    <svg viewBox="0 0 10px 10px"><path d="M 20px 0" /><polyline points="30px 4" /></svg>
    <Icon
      size={16} width={icon_width}
    /></>
    const pixels = '20px'
    const runtime = \`\${width}px\``,
    'theme/tokens.css': '.skip { width: 44px; color: red }',
  })
  assert.deepEqual(locations(scan_ui(dir)), [
    'features/workflow-editor/Canvas.tsx:5 G1', 'features/workflow-editor/Canvas.tsx:7 G1',
    'features/workflow-editor/editor.css:2 G1',
  ])
})

test('G2: Farben in Kurzschreibweisen, Funktionswerten und TS-Strings', context => {
  const dir = fixture(context, {
    'faces.css': `.a {
      background: var(--background) WHITE, rgb(10 20 30), #0008;
      border: var(--line) solid rebeccapurple;
      color: color-mix(in srgb, var(--color), transparent);
      white-space: nowrap; background-image: url('/white.svg'); color: currentColor;
      /* color: white */
    }`,
    'faces.ts': `const mixed = 'color-mix(in srgb, ' + job_status_meta.running.color + ', transparent)'
    const colors = { fill: \`aliceblue \${active ? 'hsl(0 0% 1%)' : 'inherit'}\` }
    const label = 'white-space' // 'white'`,
  })
  assert.deepEqual(locations(scan_ui(dir)), [
    'faces.css:2 G2', 'faces.css:2 G2', 'faces.css:2 G2', 'faces.css:3 G2', 'faces.ts:2 G2', 'faces.ts:2 G2',
  ])
})

test('G3: Zustandsstile außerhalb von :not(), Prozentwerte und globale Ausnahme', context => {
  const dir = fixture(context, {
    'state.css': `@media (hover: hover) { .read-only,
    [aria-disabled="true"] { opacity: 75% !important; & > span { color: var(--color); } }
    .disabled { opacity: 1; opacity: 100%; }
    .normal { color: var(--color); opacity: .4; }
    .a:hover:not(:disabled) { color: var(--color); }
    .a:not([aria-disabled="true"]) .b:hover { color: var(--color); }
    .a:where(:not(:disabled):not([aria-disabled="true"])) { color: var(--color); }
    .module-node-lock.locked { color: var(--color); }
    .a:not(:is([title=")"], :disabled)):disabled { color: var(--color); } }`,
    'theme/global.css': '.read-only { color: var(--color); opacity: 0.6 }',
  })
  assert.deepEqual(locations(scan_ui(dir)), ['state.css:2 G3', 'state.css:2 G3', 'state.css:9 G3'])
})

test('G4: native Knöpfe und mehrzeilige Link-Klassen außerhalb von Button.tsx', context => {
  const dir = fixture(context, {
    'view.tsx': `const view = <><button />
    <NavLink onClick={() => value > 0}
      className={active ? 'button primary' : 'link'} />
    <Link className="sidebar-button" /><Button />
    {/* <button /> */}</>`,
    'components/Button.tsx': 'const view = <button />',
  })
  assert.deepEqual(locations(scan_ui(dir)), ['view.tsx:1 G4', 'view.tsx:2 G4'])
})

test('G5: Literale in mehrzeiligem style-Objekt, nicht Laufzeitausdrücke', context => {
  const dir = fixture(context, {
    'view.tsx': `const view = <div style={{
      width: -0xC,
      display: 'flex',
      height: size * 2,
      transform: \`translate(\${Math.max(0, position)}px)\`,
      ['--item-color' as string]: meta.color,
      ['--space' as string]: 'var(--space)'
    }} />`,
  })
  assert.deepEqual(locations(scan_ui(dir)), ['view.tsx:2 G5', 'view.tsx:3 G5', 'view.tsx:7 G5'])
})

test('G6: Unterstreichung in CSS und TSX, nicht in Kommentaren', context => {
  const dir = fixture(context, {
    'view.css': `.a { text-decoration: solid
      underline; } .b { text-decoration: none; } /* text-decoration: underline */`,
    'view.tsx': `const options = { textDecoration: active ? 'underline' : 'none' }
    const allowed = { 'textDecoration': 'none' } // textDecoration: 'underline'`,
  })
  assert.deepEqual(locations(scan_ui(dir)), ['view.css:1 G6', 'view.tsx:1 G6'])
})

test('CSS-Parser liefert Selektoren, Deklarationen und Zeilen mit Kommentaren und Zeichenketten', () => {
  assert.deepEqual(parse_css_rules('@media (width > 1px) { .a,\n.b {\n/* ignored: yes */ color: var(--fg); content: "x;{y}";\nopacity:\n 1 } }'), [{
    selector: '.a,\n.b', declarations: [
      { prop: 'color', value: 'var(--fg)', line: 3 },
      { prop: 'content', value: '"x;{y}"', line: 3 },
      { prop: 'opacity', value: '1', line: 4 },
    ],
  }])
})

test('Bestandsvergleich weist eine zusätzliche und eine behobene Fundstelle nach', context => {
  const dir = fixture(context, { 'view.css': '.a { color: white }\n.a { color: white }' })
  const findings = scan_ui(dir)
  assert.deepEqual(locations(findings), ['view.css:1 G2', 'view.css:2 G2'])
  assert.equal(baseline_key(findings[0]), 'G2|ui/src/view.css|.a { color: white }')
  const baseline = [{ key: baseline_key(findings[0]), count: 1 }]
  assert.equal(baseline_errors(findings.slice(0, 1), baseline), '')
  const extra = baseline_errors(findings, baseline)
  assert.match(extra, /ui\/src\/view\.css:2 G2 Neue Abweichung/)
  assert.ok(extra.endsWith(rewrite))
  assert.match(baseline_errors([], baseline), /ui\/src\/view\.css:1 G2 Veralteter Bestand \(0\/1\)/)
})

test('G1: rem und em in TS/TSX-Strings, aber keine Haarlinien und Laufzeitmaße', context => {
  const dir = fixture(context, {
    'units.ts': `const rem = '1rem'
    const em = '-.5em'
    const allowed = ['1px', '-1px', '0em', \`\${width}rem\`]`,
    'view.tsx': 'const view = <div data-length="2em" />',
  })
  assert.deepEqual(locations(scan_ui(dir)), ['units.ts:1 G1', 'units.ts:2 G1', 'view.tsx:1 G1'])
})

test('G2: Farbwörter nur in Stilwerten oder Farbschlüsseln, Hex und Funktionen in allen Strings', context => {
  const dir = fixture(context, {
    'colors.ts': `const label = 'red'
    const values = ['#0008', 'rgb(0 0 0)', 'rgba(0,0,0,0)', 'hsl(0 0% 0%)', 'hsla(0,0%,0%,0)']
    const palette = {color: 'red', background: 'blue', backgroundColor: 'green', borderColor: 'gray', outlineColor: 'black', fill: 'pink', stroke: 'beige', title: 'red'}
    const other_label = flag ? color : 'red'
    const color = 'red'`,
    'view.tsx': `const view = <div style={{color: 'red', border: 'solid white'}} />
    const svg = <svg fill="white" aria-label="purple" stroke="currentColor" />
    const allowed = <div title="red" />`,
  })
  const hits = scan_ui(dir).filter(finding => finding.rule === 'G2')
  assert.deepEqual(locations(hits), [
    ...Array(5).fill('colors.ts:2 G2'), ...Array(7).fill('colors.ts:3 G2'),
    'view.tsx:1 G2', 'view.tsx:1 G2', 'view.tsx:2 G2',
  ])
})

test('G2: weitere CSS-Farbfunktionen in TS-Strings, tokenbasiertes color-mix bleibt erlaubt', context => {
  const dir = fixture(context, {
    'colors.ts': `const colors = ['hwb(120 0% 0%)', 'lab(50% 0 0)', 'lch(50% 0 0)',
      'oklab(50% 0 0)', 'oklch(50% 0.2 30)', 'color(srgb 1 0 0)']
    const allowed = 'color-mix(in srgb, var(--a), var(--b))'`,
  })
  assert.deepEqual(locations(scan_ui(dir)), [...Array(3).fill('colors.ts:1 G2'), ...Array(3).fill('colors.ts:2 G2')])
})

test('G3: Zustandswerte inklusive var() und erlaubte volle Deckkraft', context => {
  const dir = fixture(context, {
    'states.css': `.a:disabled {
      opacity: var(--opacity); opacity: 110%;
      color: var(--fg); background: var(--bg); background-color: var(--bg);
      border-color: var(--border); filter: none;
      opacity: 1; opacity: 100% !important; outline-color: var(--outline);
    }
    .a:not(:disabled) { background: var(--bg); filter: none; }`,
  })
  assert.deepEqual(locations(scan_ui(dir)), ['states.css:2 G3', 'states.css:2 G3',
    'states.css:3 G3', 'states.css:3 G3', 'states.css:3 G3', 'states.css:4 G3', 'states.css:4 G3'])
})

test('G4: button-Varianten sind eigene Klassentoken, sidebar-button nicht', context => {
  const dir = fixture(context, {
    'view.tsx': `const view = <><a className="link button-primary" />
      <Link className={\`link button-\${size}\`} />
      <NavLink className="sidebar-button buttonlike" /></>`,
  })
  assert.deepEqual(locations(scan_ui(dir)), ['view.tsx:1 G4', 'view.tsx:2 G4'])
})

test('G4: native Bedienelemente brauchen ein eigenes Klassentoken ohne Knopfklasse', context => {
  assert.deepEqual(non_button_classes, [...new Set(non_button_classes)].sort())
  assert.ok(non_button_classes.includes('list-name'))
  assert.ok(!non_button_classes.includes('sidebar-link'))
  const dir = fixture(context, {
    'view.tsx': `const view = <><button className="list-name selected" />
      <button class="sidebar-link sidebar-sign-out" />
      <button className={\`tab\${active ? ' active' : ''}\`} />
      <button className={\`status-tab\${active ? ' active' : ''}\${enabled ? '' : ' static'}\`} />
      <button className={active ? 'tab' : 'status-tab'} />
      <button className="list-name-extra" />
      <button className="sidebar-link" />
      <button className="list-name button" />
      <button className={\`button share-dialog-level\${active ? ' active' : ''}\`} />
      <button className={\`list-name button-\${size}\`} />
      <button className={\`tab\${active ? ' button-primary' : ''}\`} />
      <button className={active ? 'tab' : 'other'} />
      <button className={\`tab\${suffix}\`} />
      <button className="list-name sidebar-button" />
      <a className="tab button-primary" /><Link className="tab" />
      <button className={\`tab \${active && 'button'}\`} />
      <button className={\`tab \${active && 'button-primary'}\`} />
      <button className={\`tab \${dynamic_class}\`} />
      <button className={\`tab \${active && 'active'}\`} /></>`,
  })
  assert.deepEqual(locations(scan_ui(dir)), [6, 7, 8, 9, 10, 11, 12, 13, 15, 16, 17, 18].map(line => `view.tsx:${line} G4`))
})

test('G5: feste Werte in verschachtelten bedingten Zweigen, keine Rechnungen', context => {
  const dir = fixture(context, {
    'view.tsx': `const view = <div style={{
      width: open ? 10 : 20,
      height: open ? (compact ? size : 'auto') : size,
      top: open ? 2 * 3 : offset + 1,
      left: settings?.left ?? offset,
      right: open ? width : offset
    }} />`,
  })
  assert.deepEqual(locations(scan_ui(dir)), ['view.tsx:2 G5', 'view.tsx:2 G5', 'view.tsx:3 G5'])
})

test('G6: text-decoration-line und textDecorationLine mit und ohne underline', context => {
  const dir = fixture(context, {
    'view.css': `.a { text-decoration-line: overline underline; }
    .b { text-decoration-line: overline; }`,
    'view.tsx': `const options = { textDecorationLine: active ? 'underline' : 'none' }
    const allowed = { 'textDecorationLine': 'overline' }`,
  })
  assert.deepEqual(locations(scan_ui(dir)), ['view.css:1 G6', 'view.tsx:1 G6'])
})

test('CLI kürzt den Bestand, verweigert Zuwachs ohne Freigabe und erlaubt ihn mit --allow-new', async context => {
  const dir = fixture(context, { 'view.css': '.a { color: white }\n.a { color: white }\n.b { color: red }' })
  const test_dir = join(dir, 'ui', 'tests')
  const script = join(test_dir, 'ui_rules_scan.mjs')
  const baseline_path = join(test_dir, 'ui_rules_baseline.json')
  const initial = '[{"key":"G2|ui/src/view.css|.a { color: white }","count":1}]\n'
  mkdirSync(test_dir)
  writeFileSync(script, readFileSync(new URL('./ui_rules_scan.mjs', import.meta.url)))
  writeFileSync(baseline_path, initial)
  const errors = context.mock.method(console, 'error', () => {})
  const logs = context.mock.method(console, 'log', () => {})
  async function invoke(...flags) {
    const argv = process.argv, exit_code = process.exitCode
    try {
      process.argv = [argv[0], script, ...flags]
      process.exitCode = undefined
      await import(`${pathToFileURL(script).href}?run=${flags.join(',')},${errors.mock.callCount()}`)
      return process.exitCode ?? 0
    } finally {
      process.argv = argv
      process.exitCode = exit_code
    }
  }
  assert.equal(await invoke('--write-baseline'), 1)
  assert.equal(readFileSync(baseline_path, 'utf8'), initial)
  const diagnostics = errors.mock.calls.map(call => call.arguments[0]).join('\n')
  assert.match(diagnostics, /ui\/src\/view\.css:2 G2/)
  assert.match(diagnostics, /ui\/src\/view\.css:3 G2/)
  assert.equal(await invoke('--write-baseline', '--allow-new'), 0)
  assert.deepEqual(JSON.parse(readFileSync(baseline_path, 'utf8')).map(row => row.count), [2, 1])
  writeFileSync(join(dir, 'ui/src/view.css'), '.a { color: white }')
  assert.equal(await invoke('--write-baseline'), 0)
  assert.deepEqual(JSON.parse(readFileSync(baseline_path, 'utf8')), JSON.parse(initial))
  assert.equal(await invoke('--help'), 0)
  assert.match(logs.mock.calls[0].arguments[0], /nur nach Freigabe durch CodeZilla/)
})

test('G4: Entfernen-Symbole in Listen und Feldern nutzen die Gefahr-Variante', () => {
  const paths = ['AvailabilityEditor.tsx', 'PrioListField.tsx', 'RowsField.tsx', 'ShareDialog.tsx', 'SkillListField.tsx']
  const missing = []
  let checked = 0
  for (const path of paths) {
    const source = readFileSync(new URL(`../src/components/${path}`, import.meta.url), 'utf8')
    const buttons = source.match(/<Button\b[\s\S]*?\/>/g) ?? []
    for (const button of buttons.filter(value => /label=(?:"[^\"]*entfernen|\{`[^`]*entfernen)/i.test(value))) {
      checked += 1
      if (!/\bvariant="danger"/.test(button)) missing.push(path)
    }
  }
  assert.equal(checked, 7)
  assert.deepEqual(missing, [])
})

test('G1: Symbolknöpfe der Fähigkeiten behalten die sm-Symbolgröße', () => {
  const css = readFileSync(new URL('../src/components/SkillListField.css', import.meta.url), 'utf8')
  assert.doesNotMatch(css, /--button-icon-size\s*:/)
})
