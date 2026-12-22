import assert from 'node:assert/strict'
import test from 'node:test'
import { readFileSync } from 'node:fs'
import { layered_output_rows } from '../src/lib/output_decorations.ts'

const original = { id: 'original', label: 'Original', description: '' }
const error = { id: 'error', label: 'Fehler', description: '' }
const [d1, d2, d3] = ['d1', 'd2', 'd3'].map(id => ({ id, label: id, description: '' }))
const outputs_from = { setting: 'renditions', label_key: 'name', description: '' }

test('layered_output_rows makes only the trailing output wide after two pairs', () => {
  assert.deepEqual(layered_output_rows({
    original_output: original, dynamic_outputs: [d1, d2, d3], fixed_outputs: [error],
  }, outputs_from), [
    { outputs: [original, error], wide: false },
    { outputs: [d1, d2], wide: false },
    { outputs: [d3], wide: true },
  ])
})

test('layered_output_rows makes a single original or error in the first row wide', () => {
  for (const first of [original, error]) {
    assert.deepEqual(layered_output_rows({
      original_output: first === original ? original : null,
      dynamic_outputs: [d1, d2],
      fixed_outputs: first === error ? [error] : [],
    }, outputs_from), [
      { outputs: [first], wide: true },
      { outputs: [d1, d2], wide: false },
    ])
  }
})

test('layered_output_rows keeps a single remaining output wide', () => {
  assert.deepEqual(layered_output_rows({
    original_output: original, dynamic_outputs: [d1], fixed_outputs: [error],
  }, outputs_from), [
    { outputs: [original, error], wide: false },
    { outputs: [d1], wide: true },
  ])
})


const editor_source = name => readFileSync(new URL(`../src/features/workflow-editor/${name}`, import.meta.url), 'utf8')

test('named and unnamed output cells reserve one token-sized line before padding', () => {
  const css = editor_source('editor.css')
  const rule = css.match(/\.module-output,\s*\.module-layer-output\s*\{([^}]+)\}/)?.[1] ?? ''
  assert.match(rule, /box-sizing:\s*content-box;/)
  assert.match(rule, /line-height:\s*var\(--space-4\);/)
  assert.match(rule, /min-height:\s*var\(--space-4\);/)
})

test('both canvas output layouts render only the output label, without counters', () => {
  const layered = editor_source('OutputDecorationNode.tsx')
  const node = editor_source('ModuleNode.tsx')
  assert.match(layered, /<span title=\{output\.label\}>\{output\.label\}<\/span>\s*<Handle/)
  assert.match(node, /<span>\{output\.label\}<\/span>\s*<Handle/)
  assert.doesNotMatch(layered, /\bcounters\b|show_counters/)
  assert.doesNotMatch(node, /module\.counters\.outputs|show_counters/)
})
