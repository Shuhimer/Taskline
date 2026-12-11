import test from 'node:test'
import assert from 'node:assert/strict'
import { readViewParams, writeViewParams } from '../src/view-params.js'

test('reads a shared view from the address', () => {
  assert.deepEqual(readViewParams('?tab=tasks&tags=3,5&status=doing&leaf=1&task=9'), { tab: 'tasks', tagIds: [3, 5], status: 'doing', leafOnly: true })
})

test('ignores unknown or malformed values', () => {
  assert.deepEqual(readViewParams('?tab=evil&tags=a,-2,0,7&status=bogus&leaf=2'), { tagIds: [7] })
  assert.deepEqual(readViewParams(''), {})
})

test('writes only non-default parts and keeps other parameters', () => {
  const url = writeViewParams(new URL('http://x/projects/1?task=9'), { tab: 'tasks', tagIds: [2], status: 'doing', leafOnly: true })
  assert.equal(url.search, '?task=9&tab=tasks&tags=2&status=doing&leaf=1')
  const clean = writeViewParams(url, { tab: 'board', tagIds: [], status: '', leafOnly: false })
  assert.equal(clean.search, '?task=9')
})

test('status and leaf only apply to the task list', () => {
  const url = writeViewParams(new URL('http://x/p'), { tab: 'tree', tagIds: [], status: 'doing', leafOnly: true })
  assert.equal(url.search, '?tab=tree')
})
