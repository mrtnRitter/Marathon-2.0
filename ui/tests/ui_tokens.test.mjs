import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import test from 'node:test'

const source_dir = fileURLToPath(new URL('../src/', import.meta.url))
const expected_tokens = {
  'control-sm': '24px',
  'control-md': '28px',
  'control-lg': '36px',
  'icon-sm': '14px',
  'icon-md': '16px',
  'icon-lg': '20px',
  'icon-stroke': '1.75',
  'letter-spacing-caps': '0.08em',
  'space-0-5': '2px',
  'space-1-5': '6px',
  'radius-full': '999px',
  'line-mark': '2px',
  'width-list': '240px',
  'width-label-sm': '104px',
  'width-label-md': '200px',
  'width-panel-min': '320px',
  'width-panel': '520px',
  'width-page-sm': '560px',
  'width-dialog': '640px',
  'width-page': '840px',
  'width-dialog-lg': '960px',
  'width-page-lg': '1100px',
  'text-strong': '#f4f6f9',
  'text-on-danger': '#ffffff',
  'opacity-disabled': '0.45',
}

function source_files(directory) {
  return fs.readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const entry_path = path.join(directory, entry.name)
    if (entry.isDirectory()) return source_files(entry_path)
    return entry.isFile() ? [entry_path] : []
  }).sort()
}

function stylesheet(name) {
  return fs.readFileSync(path.join(source_dir, 'theme', name), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')
}

function global_rules() {
  const css = stylesheet('global.css')
  return new Set([...css.matchAll(/[^{}]+\{[^{}]*\}/g)].map(([rule]) =>
    rule.trim().replace(/\s+/g, ' ').replace(/\s*([{},;])\s*|(:)\s+/g, '$1$2'),
  ))
}

test('UI tokens have the specified values in :root', () => {
  const roots = [...stylesheet('tokens.css').matchAll(/(?:^|\})\s*:root\s*\{([^{}]*)\}/g)]
  const declarations = roots.flatMap(([, body]) => [...body.matchAll(/--([\w-]+)\s*:\s*([^;]+);/g)])
  const actual = Object.fromEntries(Object.keys(expected_tokens).map((name) => [
    name, declarations.filter(([, key]) => key === name).map(([, , value]) => value.trim()),
  ]))
  const expected = Object.fromEntries(Object.entries(expected_tokens).map(([name, value]) => [name, [value]]))
  assert.deepEqual(actual, expected)
})

test('disabled elements have a shared style without repeated dimming', () => {
  const rules = global_rules()
  const disabled = ':where(:disabled,[aria-disabled="true"])'
  assert.ok(rules.has(`${disabled}{opacity:var(--opacity-disabled);cursor:default;}`), 'Missing disabled rule')
  assert.ok(rules.has(`${disabled} ${disabled}{opacity:1;}`), 'Missing nested disabled rule')
})

test('list names share a plain style and a stronger hover color', () => {
  const rules = global_rules()
  assert.ok(rules.has('.list-name{padding:0;border:0;background:none;font:inherit;color:inherit;text-align:left;cursor:pointer;text-decoration:none;}'), 'Missing list name rule')
  assert.ok(rules.has('.list-name:hover{color:var(--text-strong);}'), 'Missing list name hover rule')
})

test('UI source does not reference obsolete radius or shadow tokens', () => {
  const obsolete = /\bvar\(\s*--(?:radius|shadow-md)\s*(?=[,)])/
  const offenders = source_files(source_dir).filter((file_path) => obsolete.test(fs.readFileSync(file_path, 'utf8')))
  assert.deepEqual(offenders.map((file_path) => path.relative(source_dir, file_path)), [])
})
