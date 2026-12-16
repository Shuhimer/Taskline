import { t } from './i18n.js'

export function supportsExtraction(filename) {
  return /\.(pdf|docx|md|txt)$/i.test(filename || '')
}

export function processingLabel(version) {
  if (!version) return ''
  if (version.processing_status === 'ready') return t('Searchable', '본문 검색 가능', '本文検索可能')
  if (!supportsExtraction(version.filename) || version.processing_error === 'unsupported_format') {
    return t('File storage only', '파일 보관만 가능', 'ファイル保管のみ')
  }
  if (version.processing_status === 'failed') return t('Extraction failed', '본문 추출 실패', '本文抽出に失敗')
  return t('Processing', '처리 중', '処理中')
}

export function retryable(version) {
  return version.processing_status === 'failed' && ['storage_unavailable', 'processing_interrupted'].includes(version.processing_error)
}

export function indexing(version) {
  return ['pending', 'processing'].includes(version?.processing_status)
}

export function documentTarget(doc, revision = doc?.current_version?.revision) {
  const version = doc?.versions?.find(item => item.revision === revision)
    || (doc?.current_version?.revision === revision ? doc?.current_version : null)
  return {
    document_id: doc?.id ?? null,
    document_title: doc?.title ?? null,
    document_revision: version?.revision ?? null,
    document_status: version && (version.processing_error === 'unsupported_format'
      || (version.filename && !supportsExtraction(version.filename))) ? 'storage_only' : version?.processing_status ?? null,
  }
}

export function refreshGeneration(previous, latest) {
  if (!latest) return previous
  if (!previous) return latest.edit_version === 0 ? latest : null
  // Keep the local draft and its expected edit version together.
  const next = { ...previous }
  for (const field of ['generation_id', 'generation_status', 'generation_attempt', 'generation_error', 'generation_delayed',
    'suggestion', 'suggestion_citations', 'suggestion_stale',
    'suggestion_version', 'published_stale', 'audience_warning', 'stale']) {
    next[field] = latest[field]
  }
  return next
}
