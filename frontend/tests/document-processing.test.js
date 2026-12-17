import test from 'node:test'
import assert from 'node:assert/strict'
import { t } from '../src/i18n.js'
import { storageSize, documentTarget, selectedDocumentTarget, groupPassages, indexing, refreshGeneration, processingLabel, retryable, supportsExtraction } from '../src/document-processing.js'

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

test('assistant keeps the requested revision and passage while loading or after pruning', () => {
  const current = { revision: 4, processing_status: 'ready' }
  const doc = { id: 5, current_version: current, versions: [current, { revision: 2, processing_status: 'ready' }] }
  for (const source of [null, doc]) {
    const target = selectedDocumentTarget(5, source, '1', '120')
    assert.equal(target.document_id, 5)
    assert.equal(target.document_revision, 1)
    assert.equal(target.passage_ordinal, 120)
    assert.notEqual(target.document_status, 'ready')
  }
  const historical = selectedDocumentTarget(5, doc, 2, 0)
  assert.equal(historical.document_revision, 2)
  assert.equal(historical.passage_ordinal, 0)
  assert.equal(historical.document_status, 'ready')
  assert.deepEqual(selectedDocumentTarget(5, doc), documentTarget(doc))
  for (const [revision, passage] of [['1', '-1'], ['0', '1'], ['2', null], ['3', 'Infinity'], ['3', '2147483648'], [null, '0']]) {
    assert.equal(selectedDocumentTarget(5, doc, revision, passage).document_revision, null)
  }
})

test('knowledge results group by version without conflating duplicate titles or changing rank order', () => {
  const hits = [14, 12, 14].map((version_id, ordinal) => ({ version_id, ordinal, title: 'Roadmap', revision: 1 }))
  const groups = groupPassages(hits)
  assert.deepEqual(groups.map(g => g.version_id), [14, 12])
  assert.deepEqual(groups[0].hits, [hits[0], hits[2]])
  assert.deepEqual(groups[1].hits, [hits[1]])
})

test('storage sizes remain legible for small Markdown and large document libraries', () => {
  assert.equal(storageSize(140), '140 B')
  assert.equal(storageSize(2048), '2 KiB')
  assert.equal(storageSize(3145728), '3 MiB')
})

test('version picker can preview an image without fabricating a passage or switching to a newer revision', () => {
  const doc = { id: 7, versions: [{ revision: 1, filename: 'old.png' }], current_version: { revision: 2 } }
  const image = selectedDocumentTarget(7, doc, 1)
  assert.equal(image.document_revision, 1)
  assert.equal(image.document_status, 'storage_only')
  assert.equal(image.passage_ordinal, undefined)
  const removed = selectedDocumentTarget(7, { ...doc, versions: [] }, 1)
  assert.equal(removed.document_revision, 1)
  assert.equal(removed.document_status, 'failed')
})
