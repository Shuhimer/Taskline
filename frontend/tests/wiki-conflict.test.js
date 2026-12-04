import test from 'node:test'
import assert from 'node:assert/strict'
import { resolveWikiConflict } from '../src/wiki-conflict.js'

test('conflict resolution preserves local edits or explicitly replaces them without changing the server snapshot', () => {
  const latest = { draft: { title: 'Remote title', body: 'Remote body', edit_version: 8 }, archived_at: null }
  const local = { title: 'Local title', body: 'Local body' }
  const kept = resolveWikiConflict(latest, 'keep', local)
  assert.equal(kept.page.draft.edit_version, 8)
  assert.deepEqual([kept.title, kept.body], ['Local title', 'Local body'])
  const replaced = resolveWikiConflict(latest, 'replace', local)
  assert.deepEqual([replaced.title, replaced.body], ['Remote title', 'Remote body'])
  assert.deepEqual(latest.draft, { title: 'Remote title', body: 'Remote body', edit_version: 8 })
})

test('conflict recovery refuses unavailable or unchosen drafts', () => {
  const local = { title: 'Local', body: 'Local content' }
  assert.throws(() => resolveWikiConflict(null, 'keep', local))
  assert.throws(() => resolveWikiConflict({ draft: { edit_version: 3 }, archived_at: '2026-01-01' }, 'keep', local))
  assert.throws(() => resolveWikiConflict({ draft: { edit_version: 3 } }, 'overwrite', local))
})
