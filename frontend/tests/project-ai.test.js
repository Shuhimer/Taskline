import test from 'node:test'
import assert from 'node:assert/strict'
import { aiChanges, generationHint } from '../src/project-ai.js'

const enabled = {
  can_manage_document_ai: true,
  can_manage_wiki: true,
  document_ai_enabled: true,
  wiki_enabled: true,
  model_configured: true,
}

test('AI updates contain only changed settings allowed for this administrator', () => {
  const draft = { document_ai_enabled: false, wiki_enabled: false }
  assert.deepEqual(aiChanges(null, draft), {})
  assert.deepEqual(aiChanges(enabled, draft), draft)
  assert.deepEqual(aiChanges(enabled, { wiki_enabled: true }), {})
  assert.deepEqual(aiChanges({ ...enabled, can_manage_document_ai: false }, draft), { wiki_enabled: false })
  assert.deepEqual(aiChanges({ ...enabled, can_manage_wiki: false }, draft), { document_ai_enabled: false })
})

test('generation waits for settings, project documents, both switches and the model', () => {
  assert.ok(generationHint(null, true))
  assert.ok(generationHint(enabled, false))
  for (const key of ['document_ai_enabled', 'wiki_enabled', 'model_configured']) {
    assert.ok(generationHint({ ...enabled, [key]: false }, true))
  }
  assert.equal(generationHint({ ...enabled, can_manage_document_ai: false }, true), '')
})

test('project managers can change external MCP permissions separately from internal AI', () => {
  const settings = { ...enabled, can_manage_document_ai: false, document_mcp_enabled: false }
  const draft = { document_ai_enabled: false, document_mcp_enabled: true }
  assert.deepEqual(aiChanges(settings, draft), { document_mcp_enabled: true })
  assert.deepEqual(aiChanges(settings, { document_mcp_enabled: false }), {})
  assert.deepEqual(aiChanges(null, draft), {})
  assert.equal(generationHint(settings, true), '')
})
