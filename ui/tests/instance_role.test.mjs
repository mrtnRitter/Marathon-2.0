import assert from 'node:assert/strict'
import test from 'node:test'
import { dev_banner_label } from '../src/lib/instance_role.ts'

test('dev_banner_label shows the full label when the sidebar is expanded', () => {
  assert.equal(dev_banner_label('dev', false), 'Dev-Server')
})

test('dev_banner_label shows the short label when the sidebar is collapsed', () => {
  assert.equal(dev_banner_label('dev', true), 'Dev')
})

test('dev_banner_label hides the banner in production', () => {
  assert.equal(dev_banner_label('prod', false), null)
})

test('dev_banner_label hides the banner without an instance role', () => {
  assert.equal(dev_banner_label(null, false), null)
  assert.equal(dev_banner_label(undefined, false), null)
})
