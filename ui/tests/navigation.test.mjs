import assert from 'node:assert/strict'
import test from 'node:test'
import { nav_groups } from '../src/app/navigation.ts'

test('system navigation entries use the requested order', () => {
  const system_group = nav_groups.find(({ title }) => title === 'System')
  assert.deepEqual(system_group?.items.map(({ path }) => path), ['/users', '/workers', '/trash', '/settings'])
})

test('reports navigation entry is disabled', () => {
  const reports_item = nav_groups.flatMap(({ items }) => items).find(({ path }) => path === '/reports')
  assert.equal(reports_item?.disabled, true)
})
