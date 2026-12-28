import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

const css = readFileSync(new URL('../src/pages/WorkflowDetailPage.css', import.meta.url), 'utf8')
const page = readFileSync(new URL('../src/pages/WorkflowDetailPage.tsx', import.meta.url), 'utf8')

function declarations(selector) {
  const escaped_selector = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const rule = css.match(new RegExp(`${escaped_selector}\\s*\\{([^}]*)\\}`))
  assert.ok(rule, `Missing CSS rule for ${selector}`)
  return rule[1]
}

test('hidden editor is clipped behind an opaque assets panel', () => {
  const hidden_editor = declarations('.workflow-canvas-panel.is-hidden')
  assert.match(hidden_editor, /clip-path:\s*inset\(100%\)/)
  assert.doesNotMatch(hidden_editor, /\bvisibility\s*:/)
  assert.match(hidden_editor, /pointer-events:\s*none/)

  assert.match(declarations('.workflow-detail-panel'), /grid-area:\s*1\s*\/\s*1\s*\/\s*2\s*\/\s*2/)
  assert.match(declarations('.workflow-assets-panel'), /background:\s*var\(--bg-app\)/)
  assert.ok(page.indexOf('workflow-canvas-panel${canvas_view.visible') < page.indexOf('workflow-assets-panel'))
})
