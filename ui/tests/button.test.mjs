import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'

test('button classes match the size, variant, icon-only and confirmation matrix', async () => {
  const { button_class_name } = await import('../src/lib/button.ts')
  assert.equal(button_class_name({}), 'button')

  const variants = { normal: '', primary: 'button-primary', danger: 'button-danger-symbol' }
  const sizes = { sm: 'button-sm', md: '', lg: 'button-lg' }
  for (const [size, size_class] of Object.entries(sizes)) {
    for (const [variant, variant_class] of Object.entries(variants)) {
      for (const confirm of [false, true]) {
        for (const icon_only of [false, true]) {
          const options = { variant, size, confirm, icon_only }
          const style = confirm && variant === 'danger' ? 'danger' : variant_class
          const expected = ['button', size_class, style, icon_only && 'button-icon-only'].filter(Boolean).join(' ')
          assert.equal(button_class_name(options), expected, JSON.stringify(options))
        }
      }
    }
  }
})

test('Button leaves icon sizing to CSS', async () => {
  const source = await readFile(new URL('../src/components/Button.tsx', import.meta.url), 'utf8')
  const icons = source.match(/<Icon\b[^>]*>/g)
  assert.ok(icons?.length)
  for (const icon of icons) assert.doesNotMatch(icon, /\bsize\s*=/)
})

test('SlidePanel enables confirmation styling on its footer toolbar', async () => {
  const source = await readFile(new URL('../src/components/SlidePanel.tsx', import.meta.url), 'utf8')
  assert.match(source, /<footer\b[^>]*className="slide-panel-footer"[^>]*>[\s\S]*?<Toolbar\b[^>]*\sconfirm(?=\s|\/|=)[^>]*\/>[\s\S]*?<\/footer>/)
})

test('disabled buttons retain the default cursor', async () => {
  const css = await readFile(new URL('../src/components/Button.css', import.meta.url), 'utf8')
  const base = css.match(/\.button\s*\{([^}]*)\}/)
  assert.ok(base)
  assert.doesNotMatch(base[1], /cursor\s*:\s*pointer/)
  assert.match(css, /\.button:not\(:disabled\):not\(\[aria-disabled="true"\]\)\s*\{\s*cursor:\s*pointer;/)
})

test('the default link color excludes primary and filled danger buttons', async () => {
  const css = await readFile(new URL('../src/components/Button.css', import.meta.url), 'utf8')
  assert.match(css, /^a\.button:not\(\.button-primary,\s*\.danger\)\s*\{\s*color:\s*var\(--text\);\s*\}/m)
})
