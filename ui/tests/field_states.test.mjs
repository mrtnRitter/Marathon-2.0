import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { parse_css_rules } from './ui_rules_scan.mjs'

const source = path => readFileSync(new URL(`../src/${path}`, import.meta.url), 'utf8')
const form = source('components/FormField.tsx')

for (const [type, native_control] of [['text', 'input'], ['select', 'select'], ['boolean', 'input']]) {
  test(`locked ${type} field declares the state on its control wrapper`, () => {
    const field = form.split(`    ${type}:`)[1].split(/\n    (?:\w+:|}\[spec\.type\])/)[0]
    assert.match(field, new RegExp(`<${native_control}\\b[^\\n]*disabled=\\{disabled\\}`))
    assert.match(form, /<div className="form-field-control" aria-disabled=\{disabled \|\| undefined\}>[\s\S]*?\{control\}/)
    assert.doesNotMatch(form, /<label[^>]*aria-disabled/)
  })
}

test('read-only pattern wrapper dims the visible mirror as well as the input', () => {
  const pattern = source('components/PatternInput.tsx')
  assert.match(pattern, /<div className="pattern-input" aria-disabled=\{read_only \|\| undefined\}>[\s\S]*?readOnly=\{read_only\}[\s\S]*?<div className="pattern-input-mirror"/)
})

test('read-only rows declare the state on control, block and cell wrappers', () => {
  const rows = source('components/RowsField.tsx')
  for (const [wrapper, count] of [['form-field-control', 2], ['rows-field-block', 2], ['rows-field-block-cell', 1]]) {
    const marked = new RegExp(`<div className="${wrapper}" aria-disabled=\\{read_only \\|\\| undefined\\}`, 'g')
    assert.equal([...rows.matchAll(marked)].length, count, wrapper)
  }
  assert.doesNotMatch(rows, /<label[^>]*aria-disabled/)
})

test('editor has no separate read-only opacity or color rules', () => {
  const editor = source('features/workflow-editor/editor.css').replace(/\/\*[\s\S]*?\*\//g, '')
  assert.doesNotMatch(editor, /[^{}]*\.read-only\b[^{}]*\{[^}]*\b(?:opacity|(?:[\w-]+-)?color)\s*:/)
})

test('disabled elements declare aria-disabled on the expected element', () => {
  const offenders = []
  const states = [
    ['components/FileBrowserPathBar.tsx', /<div\s+className=\{`file-browser-path-suggestion[^\n]*\$\{disabled \? ' disabled' : ''\}`\}[^<]*?aria-disabled=\{disabled \|\| undefined\}/],
    ['components/FileBrowserView.tsx', /is_dimmed \? 'is-dimmed' : ''[^<]*<div\s+role="option"[^<]*?aria-disabled=\{is_dimmed \|\| undefined\}[^<]*?className=\{class_name\}/],
    ['components/Sidebar.tsx', /<NavLink\b[^<]*?\$\{item\.disabled \? ' sidebar-link-disabled' : ''\}`\}[^<]*?aria-disabled=\{item\.disabled \? 'true' : undefined\}/],
    ['pages/ReportsPage.tsx', /<div\s+className="reports-disabled"[^<>]*\baria-disabled="true"/],
  ]
  for (const [path, marker] of states) {
    if (!marker.test(source(path))) offenders.push(`${path}: missing aria-disabled on the disabled element`)
  }
  assert.deepEqual(offenders, [])
})

test('disabled sidebar links and buttons keep the default cursor and do not react to hover', () => {
  const rules = parse_css_rules(source('components/Sidebar.css'))
  assert.ok(rules.some(rule => rule.selector === '.sidebar-link:hover:where(:not(:disabled):not([aria-disabled="true"]))'))
  assert.ok(!rules.some(rule => rule.selector === '.sidebar-link-disabled' || rule.selector === '.sidebar-link-disabled:hover'))
})

test('disabled path suggestions use the shared state without separate color or hover', () => {
  const path_bar = source('components/FileBrowserPathBar.tsx')
  assert.match(path_bar, /const disabled = !entry\.is_dir && !is_selectable\(entry, props\.mode, props\.accept_extensions\)/, 'navigable folder suggestions must not be disabled')
  const rules = parse_css_rules(source('components/FileBrowserPathBar.css'))
  const base = rules.find(rule => rule.selector === '.file-browser-path-suggestion')
  assert.ok(base)
  assert.ok(!base.declarations.some(node => node.prop === 'cursor'))
  assert.ok(rules.some(rule => rule.selector === '.file-browser-path-suggestion:not([aria-disabled="true"])'))
  assert.ok(rules.some(rule => rule.selector.includes('.file-browser-path-suggestion:hover:not([aria-disabled="true"])')))
  assert.ok(!rules.some(rule => rule.selector === '.file-browser-path-suggestion.disabled'))
})

test('file browser entries use aria-disabled for hover and the shared disabled cursor', () => {
  const css = source('components/FileBrowserView.css')
  assert.match(css, /^\.file-browser-entry:hover:not\(\[aria-disabled="true"\]\)\s*\{/m)
  assert.doesNotMatch(css, /\.is-dimmed\b/)
  assert.doesNotMatch(css, /^\.file-browser-entry\s*\{[^}]*\bcursor\s*:/m)
})
