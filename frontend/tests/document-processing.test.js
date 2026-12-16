import test from 'node:test'
import assert from 'node:assert/strict'
import { t } from '../src/i18n.js'
import { documentTarget, indexing, refreshGeneration, processingLabel, retryable, supportsExtraction } from '../src/document-processing.js'

test('unsupported files are shown as stored before and after the worker runs', () => {
  assert.equal(supportsExtraction('Project plan.DOCX'), true)
  assert.equal(supportsExtraction('Project plan.docx.zip'), false)
  for (const processing_status of ['pending', 'failed']) {
    const file = { filename: 'budget.xlsx', processing_status }
    assert.equal(processingLabel(file), t('File storage only', '파일 보관만 가능', 'ファイル保管のみ'))
    assert.equal(retryable(file), false)
    assert.equal(documentTarget({ current_version: file }).document_status, 'storage_only')
  }
})

test('searchable text and recoverable indexing errors have distinct actions', () => {
  const file = { filename: 'report.pdf', processing_status: 'ready' }
  assert.equal(processingLabel(file), t('Searchable', '본문 검색 가능', '本文検索可能'))
  assert.equal(processingLabel({ ...file, processing_status: 'pending' }), t('Processing', '처리 중', '処理中'))
  for (const [processing_error, expected] of [['no_text', false], ['processing_interrupted', true], ['storage_unavailable', true]]) {
    const failed = { ...file, processing_status: 'failed', processing_error }
    assert.equal(processingLabel(failed), t('Extraction failed', '본문 추출 실패', '本文抽出に失敗'))
    assert.equal(retryable(failed), expected)
  }
})

test('screen target uses the uploaded or cited version and clears unavailable revisions', () => {
  const current = { revision: 3, processing_status: 'pending' }
  const old = { revision: 2, processing_status: 'ready' }
  const doc = { id: 4, title: 'Plan', current_version: current, versions: [current, old] }
  assert.deepEqual(documentTarget(doc), {
    document_id: 4, document_title: 'Plan', document_revision: 3, document_status: 'pending',
  })
  assert.equal(documentTarget(doc, 2).document_status, 'ready')
  assert.equal(documentTarget(doc, null).document_revision, null)
  assert.equal(documentTarget(null).document_id, null)
  assert.equal(indexing(current), true)
  assert.equal(indexing({ processing_status: 'processing' }), true)
  assert.equal(indexing(old), false)
  assert.equal(indexing({ processing_status: 'failed' }), false)
})

test('generation refresh keeps draft and edit version together and removes stale suggestions', () => {
  const draft = { edit_version: 3, title: 'Plan', body: 'Local', generation_status: 'running', suggestion: 'Old' }
  const next = refreshGeneration(draft, {
    title: 'Other', body: 'Remote', edit_version: 4, generation_status: 'done', suggestion: null, suggestion_stale: true,
  })
  assert.equal(next.generation_status, 'done')
  assert.equal(next.edit_version, 3)
  assert.equal(next.body, 'Local')
  assert.equal(next.title, 'Plan')
  assert.equal(next.suggestion_stale, true)
  assert.equal(next.suggestion, null)
})

test('a first suggestion can appear after indexing without importing concurrent draft edits', () => {
  const generated = { edit_version: 0, generation_status: 'queued', title: null, body: null }
  assert.deepEqual(refreshGeneration(null, generated), generated)
  assert.equal(refreshGeneration(null, { ...generated, edit_version: 1, body: 'Remote' }), null)
})
