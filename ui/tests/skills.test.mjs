import assert from 'node:assert/strict'
import test from 'node:test'
import { add_skill, available_skills, move_skill, remove_skill, shown_skills } from '../src/lib/skills.ts'

test('move_skill swaps an entry in either direction without mutating the source', () => {
  const skills = ['copy', 'move', 'rename']
  assert.deepEqual(move_skill(skills, 1, -1), ['move', 'copy', 'rename'])
  assert.deepEqual(move_skill(skills, 1, 1), ['copy', 'rename', 'move'])
  assert.deepEqual(skills, ['copy', 'move', 'rename'])
})

test('move_skill leaves first and last entries in place at list boundaries', () => {
  const skills = ['copy', 'move']
  assert.deepEqual(move_skill(skills, 0, -1), skills)
  assert.deepEqual(move_skill(skills, 1, 1), skills)
})

test('remove_skill removes entries, including the first or last', () => {
  const skills = ['copy', 'move', 'rename']
  assert.deepEqual(remove_skill(skills, 1), ['copy', 'rename'])
  assert.deepEqual(remove_skill(skills, 0), ['move', 'rename'])
  assert.deepEqual(remove_skill(skills, 2), ['copy', 'move'])
  assert.deepEqual(skills, ['copy', 'move', 'rename'])
})

test('add_skill appends a new skill and does not add duplicates', () => {
  const skills = ['copy']
  assert.deepEqual(add_skill(skills, 'move'), ['copy', 'move'])
  assert.deepEqual(add_skill(skills, 'copy'), ['copy'])
  assert.deepEqual(skills, ['copy'])
})

test('available_skills filters listed skills and preserves capability order', () => {
  assert.deepEqual(available_skills(['move', 'copy', 'rename'], ['copy']), ['move', 'rename'])
  assert.deepEqual(available_skills(['copy'], ['copy']), [])
})

test('shown_skills filters unsupported skills and preserves priority order', () => {
  assert.deepEqual(shown_skills(['move', 'copy', 'unknown'], ['copy', 'move']), ['move', 'copy'])
  assert.deepEqual(shown_skills([], ['copy']), [])
})
