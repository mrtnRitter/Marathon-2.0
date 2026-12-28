import assert from 'node:assert/strict'
import test from 'node:test'
import { current_page, page_direction, pop_page, push_page, replace_page } from '../src/lib/panel_pages.ts'

const module_page = { kind: 'module' }
const preset_page = { kind: 'preset' }
const profile_page = {
  kind: 'profile', setting_key: 'renditions', row_id: 'r_1', column_key: 'profile',
  profile_kind: 'ffmpeg', mode: 'new',
}

test('push and pop navigate nested pages without mutating the original stack', () => {
  const root = [module_page]
  const preset = push_page(root, preset_page)
  const profile = push_page(preset, profile_page)
  assert.deepEqual(root, [module_page])
  assert.deepEqual(preset, [module_page, preset_page])
  assert.equal(current_page(profile), profile_page)
  assert.deepEqual(pop_page(profile), preset)
  assert.deepEqual(pop_page(preset), root)
  assert.equal(current_page(profile), profile_page)
})

test('pop keeps the module page at the bottom', () => {
  assert.deepEqual(pop_page([module_page]), [module_page])
  assert.deepEqual(pop_page([]), [module_page])
  assert.deepEqual(current_page([]), module_page)
  assert.deepEqual(push_page([], { kind: 'preset' }), [module_page, { kind: 'preset' }])
})

test('direction follows the change in stack depth', () => {
  assert.equal(page_direction(1, 2), 'forward')
  assert.equal(page_direction(3, 1), 'back')
  assert.equal(page_direction(2, 2), null)
})

test('replace_page replaces the top page without mutating the original stack', () => {
  const profile_edit = { ...profile_page, mode: 'edit' }
  const nested = [module_page, profile_page]
  assert.deepEqual(replace_page(nested, profile_edit), [module_page, profile_edit])
  assert.deepEqual(nested, [module_page, profile_page])
  const root = [module_page]
  assert.deepEqual(replace_page(root, preset_page), [module_page, preset_page])
  assert.deepEqual(root, [module_page])
  const empty = []
  assert.deepEqual(replace_page(empty, preset_page), [module_page, preset_page])
  assert.deepEqual(empty, [])
})
