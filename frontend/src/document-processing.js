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
    ...(version?.filename && { document_filename: version.filename }),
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

// A cited revision remains the target while loading, after pruning, or after a failed read.
// Sending the current revision instead would silently change the assistant's source.
export function selectedDocumentTarget(id, doc, revision, passage) {
  if (!id) return documentTarget(null)
  const target = documentTarget(doc)
  target.document_id = id
  if (revision == null && passage == null) return target
  // The version picker selects a retained file without claiming a passage citation.
  if (passage === undefined && Number.isInteger(revision) && revision > 0) {
    const file = documentTarget(doc, revision)
    return { ...file, document_id: id, document_revision: revision,
      document_status: file.document_revision == null ? 'failed' : file.document_status }
  }
  const valid = /^\d+$/.test(String(revision)) && Number.isSafeInteger(Number(revision)) && Number(revision) > 0 && Number(revision) <= 2147483647
    && /^\d+$/.test(String(passage)) && Number.isSafeInteger(Number(passage)) && Number(passage) >= 0 && Number(passage) <= 2147483647
  if (!valid) return { ...target, document_revision: null, document_status: 'failed' }
  const historical = documentTarget(doc, Number(revision))
  return {
    ...historical, document_id: id, document_revision: Number(revision), passage_ordinal: Number(passage),
    document_status: doc && historical.document_revision == null ? 'failed' : historical.document_status,
  }
}

export function groupPassages(passages) {
  const groups = new Map()
  for (const hit of passages) {
    if (!groups.has(hit.version_id)) {
      groups.set(hit.version_id, { version_id: hit.version_id, title: hit.title, revision: hit.revision, hits: [] })
    }
    groups.get(hit.version_id).hits.push(hit)
  }
  return [...groups.values()]
}

export function storageSize(bytes) {
  const unit = bytes >= 1048576 ? 'MiB' : bytes >= 1024 ? 'KiB' : 'B'
  const size = bytes / (unit === 'MiB' ? 1048576 : unit === 'KiB' ? 1024 : 1)
  return size.toLocaleString(undefined, { maximumFractionDigits: 2 }) + ' ' + unit
}
