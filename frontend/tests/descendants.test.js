import test from 'node:test'
import assert from 'node:assert/strict'
import { projectScope } from '../src/descendants.js'

test('combined scope never follows parents or duplicates a shared descendant', () => {
  const projects = [[], [1], [1], [2, 3], [4], []].map((parent_ids, i) => ({ id: i+1, parent_ids }))
  const ids = index => projectScope(projects, projects[index]).map(p => p.id)
  assert.deepEqual(ids(0), [1, 2, 3, 4, 5])
  assert.deepEqual(ids(2), [3, 4, 5])
  assert.deepEqual(ids(5), [6])
})
