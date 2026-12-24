import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { parse_css_rules } from './ui_rules_scan.mjs'

const component = name => readFileSync(new URL(`../src/components/${name}`, import.meta.url), 'utf8')

function declarations(rules, selector) {
  const rule = rules.find(rule => rule.selector.split(/,(?![^()]*\))/).map(part => part.trim()).includes(selector))
  assert.ok(rule, `Missing selector: ${selector}`)
  return Object.fromEntries(rule.declarations.map(({ prop, value }) => [prop, value]))
}

test('IconSize uses a class without forwarding size or strokeWidth', () => {
  const source = component('Icon.tsx')
  assert.match(source, /export type IconSize = 'sm' \| 'md' \| 'lg'/)
  assert.match(source, /size = 'sm'.*size\?: IconSize \| number/)
  assert.match(source, /typeof size === 'number'\s*\?\s*\{\s*size,\s*strokeWidth: 1\.75\s*\}\s*:\s*\{\s*className: `icon icon-\$\{size\}`\s*\}/)
  assert.match(source, /<Component \{\.\.\.icon_props\}/)
  assert.match(source, /<CatWhiskers \{\.\.\.icon_props\}/)
  assert.match(source, /<svg className=\{className\} width=\{size\} height=\{size\}[^\n]*strokeWidth=\{strokeWidth\}/)
  assert.match(source, /class_name[^\n]*'text-error'/)
  for (const [name, symbol] of [['stop-red', 'Square'], ['jobs-cancel-red', 'X'], ['delete-forever', 'Trash2']]) {
    assert.match(source, new RegExp(`(?:'${name}'|${name}): ${symbol}\\b`))
  }
  assert.match(source, /<Component[^\n]*className=\{class_name\}/)
})

for (const [name, symbol] of [
  ['shield-check', 'ShieldCheck'],
  ['archive', 'Archive'],
  ['archive-restore', 'ArchiveRestore'],
  ['external-link', 'ExternalLink'],
]) {
  test(`${name} uses ${symbol} rather than the fallback icon`, () => {
    assert.match(component('Icon.tsx'), new RegExp(`(?:^|[,{]\\s*)(?:'${name}'|${name}): ${symbol}\\b`, 'm'))
  })
}

test('share levels have no reshare icon and keep the mixed icon', () => {
  const source = component('Icon.tsx')
  const dialog = component('ShareDialog.tsx')
  assert.doesNotMatch(source, /UsersPlus|users-plus/)
  assert.doesNotMatch(dialog, /users-plus|reshare/)
  assert.match(source, /(?:'circle-dashed'|circle-dashed): CircleDashed\b/)
})

test('reprocess and restore use different icons', () => {
  const source = component('Icon.tsx')
  assert.match(source, /\breprocess: RefreshCw\b/)
  assert.match(source, /\brestore: RotateCcw\b/)
})

test('Icon.css sets dimensions and stroke from the icon tokens', () => {
  const rules = parse_css_rules(component('Icon.css'))
  assert.equal(declarations(rules, '.icon')['stroke-width'], 'var(--icon-stroke)')
  for (const size of ['sm', 'md', 'lg']) {
    const rule = declarations(rules, `.icon-${size}`)
    assert.equal(rule.width, `var(--icon-${size})`)
    assert.equal(rule.height, `var(--icon-${size})`)
  }
})

test('only unfilled icon-only buttons are frameless, including on enabled hover', () => {
  const rules = parse_css_rules(component('Button.css'))
  const selector = '.button.button-icon-only:not(.button-primary, .danger)'
  assert.deepEqual(declarations(rules, selector), {
    background: 'transparent', 'border-color': 'transparent', color: 'var(--text-muted)',
  })
  assert.deepEqual(declarations(rules, `${selector}:hover:not(:disabled):not([aria-disabled="true"])`), {
    background: 'var(--bg-hover)', 'border-color': 'transparent', color: 'var(--text)',
  })
  assert.equal(declarations(rules, '.button-danger-symbol svg').color, 'var(--status-failed)')
  assert.equal(declarations(rules, '.button-primary').background, 'var(--accent)')
  assert.equal(declarations(rules, '.button.danger').background, 'var(--status-failed)')
})

test('button SVG dimensions override the icon class with a more specific selector', () => {
  const rules = parse_css_rules(component('Button.css'))
  const svg = declarations(rules, '.button svg')
  assert.equal(svg.width, 'var(--button-icon-size)')
  assert.equal(svg.height, 'var(--button-icon-size)')
  assert.equal(declarations(rules, '.button')['--button-icon-size'], 'var(--icon-sm)')
  assert.equal(declarations(rules, '.button-lg')['--button-icon-size'], 'var(--icon-md)')
})
