import test from 'node:test'
import assert from 'node:assert/strict'
import { t } from '../src/i18n.js'
import { processingLabel, retryable, supportsExtraction } from '../src/document-processing.js'

test('unsupported files are shown as stored before and after the worker runs', () => {
  assert.equal(supportsExtraction('Project plan.DOCX'), true)
  assert.equal(supportsExtraction('Project plan.docx.zip'), false)
  for (const processing_status of ['pending', 'failed']) {
    const file = { filename: 'budget.xlsx', processing_status }
    assert.equal(processingLabel(file), t('File storage only', '파일 보관만 가능', 'ファイル保管のみ'))
    assert.equal(retryable(file), false)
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
