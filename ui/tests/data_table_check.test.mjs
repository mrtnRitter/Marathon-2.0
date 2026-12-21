import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { transformSync } from 'rolldown/utils'

function load_data_table() {
  const path = '../src/components/DataTable.tsx'
  const source = transformSync(path, readFileSync(new URL(path, import.meta.url), 'utf8'), { jsx: { runtime: 'automatic' } }).code
    .replace(/export function /g, 'function ')
    .replace(/^import ["'][^"']+\.css["'];$/gm, '')
    .replace(/import \{([^}]+)\} from ["']([^"']+)["'];/g, (_, members, dependency) =>
      `const {${members.replace(/\s+as\s+/g, ': ')}} = require(${JSON.stringify(dependency)});`)
  const jsx = (type, props) => ({ type, props })
  const dependencies = {
    'react/jsx-runtime': { jsx, jsxs: jsx },
    react: {
      useState: initial => [initial, () => {}], useMemo: compute => compute(),
      useDeferredValue: value => value, useTransition: () => [false, () => {}],
    },
    './Spinner': { Spinner: 'Spinner' },
  }
  return new Function('require', `${source}\nreturn DataTable`)(dependency => dependencies[dependency])
}

function find(node, matches) {
  if (Array.isArray(node)) return node.map(child => find(child, matches)).find(Boolean)
  if (!node?.props) return undefined
  return matches(node) ? node : find(node.props.children, matches)
}

test('B4: Ein Doppelklick in der Auswahlzelle öffnet den Eintrag nicht, auf der Zeile schon', () => {
  const data_table = load_data_table()
  const entry = { id: 'row-1', name: 'Eintrag' }
  const opened = []
  const table = data_table({
    rows: [entry], columns: [{ key: 'name', label: 'Name' }], row_key: row => row.id,
    on_selection_change: () => {}, on_row_open: row => opened.push(row),
  })
  const row = find(table, node => node.type === 'tr' && node.props.onDoubleClick)
  const cell = find(row, node => node.type === 'td' && node.props.className === 'data-table-check')

  let bubbles = true
  const event = { stopPropagation() { bubbles = false } }
  cell.props.onDoubleClick?.(event)
  if (bubbles) row.props.onDoubleClick(event)
  assert.deepEqual(opened, [], 'Der Doppelklick in der Auswahlzelle darf die Zeile nicht öffnen')
  assert.equal(bubbles, false)

  row.props.onDoubleClick()
  assert.equal(opened.length, 1)
  assert.equal(opened[0], entry)
})
