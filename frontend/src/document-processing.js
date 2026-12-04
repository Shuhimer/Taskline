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
