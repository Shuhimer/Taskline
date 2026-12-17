import React, { useEffect } from 'react'
import { t } from './i18n'

export const key = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('')

export const msg = (en, ko, ja) => t(en, ko, ja)

export const audienceLabel = value => ({ everyone: msg('Everyone with project access', '프로젝트 접근 사용자 모두', 'プロジェクトにアクセスできる全員'), developer: msg('Project members', '프로젝트 멤버', 'プロジェクトメンバー'), admin: msg('Project administrators', '프로젝트 관리자', 'プロジェクト管理者') })[value] || value

const audienceRank = { everyone: 0, developer: 1, admin: 2 }

export const audienceOptions = (isManager, current = 'developer') => ['everyone', 'developer', 'admin'].map(value => {
  const disabled = !isManager && (value === 'everyone' || audienceRank[value] < audienceRank[current])
  return <option key={value} value={value} disabled={disabled}>{audienceLabel(value)}</option>
})

export function confirmEveryone(publicIntake) {
  return window.confirm(publicIntake
    ? msg('Everyone with project access, including signed-in public-intake guests, can see the current version. Continue?', '프로젝트에 접근할 수 있는 모든 사용자와 공개 접수 방문자가 현재 버전을 볼 수 있습니다. 계속할까요?', 'プロジェクトにアクセスできる全員と公開受付のログイン済みゲストが現在の版を閲覧できます。続行しますか？')
    : msg('Everyone with project access can see the current version. If public intake is enabled, signed-in guests can see it too. Continue?', '프로젝트에 접근할 수 있는 모든 사용자가 현재 버전을 볼 수 있습니다. 공개 접수를 켜면 로그인한 방문자도 볼 수 있습니다. 계속할까요?', 'プロジェクトにアクセスできる全員が現在の版を閲覧できます。公開受付を有効にするとログイン済みゲストも閲覧できます。続行しますか？'))
}

export const statusLabel = status => ({ pending: msg('Pending', '대기 중', '待機中'), running: msg('Running', '실행 중', '実行中'), done: msg('Complete', '완료', '完了'), queued: msg('Queued', '대기 중', '待機中'), processing: msg('Processing', '처리 중', '処理中'), ready: msg('Ready', '준비됨', '準備完了'), failed: msg('Failed', '실패', '失敗') })[status] || status

export const processingError = code => ({
  no_text: msg('No text could be extracted; a scan may need OCR.', '텍스트를 추출할 수 없습니다. 스캔 문서는 OCR이 필요할 수 있습니다.', 'テキストを抽出できません。スキャン文書には OCR が必要な場合があります。'),
  unsupported_format: msg('This file format is not supported for extraction.', '이 파일 형식은 본문 추출을 지원하지 않습니다.', 'このファイル形式のテキスト抽出には対応していません。'),
  invalid_document: msg('The document could not be read.', '문서를 읽을 수 없습니다.', '文書を読み取れませんでした。'),
  extraction_limit: msg('The document exceeded extraction limits.', '문서가 추출 제한을 초과했습니다.', '文書が抽出の上限を超えました。'),
  storage_unavailable: msg('Document storage is unavailable.', '문서 저장소를 사용할 수 없습니다.', '文書ストレージを利用できません。'),
  integrity_error: msg('The stored document failed its integrity check.', '저장된 문서의 무결성 검사에 실패했습니다.', '保存文書の整合性チェックに失敗しました。'),
  superseded: msg('A newer version replaced this one.', '새 버전으로 대체되었습니다.', '新しいバージョンに置き換えられました。'),
  processing_interrupted: msg('Processing was interrupted; retry.', '처리가 중단되었습니다. 다시 시도하세요.', '処理が中断されました。再試行してください。'),
})[code] || msg('Processing could not be completed.', '처리를 완료하지 못했습니다.', '処理を完了できませんでした。')

export function usePolling(enabled, refresh) {
  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    const { signal } = controller
    async function poll() {
      try { await refresh(signal) }
      catch { /* Retry transient failures without dismissing the current form. */ }
      if (!signal.aborted) timer = setTimeout(poll, 3000)
    }
    let timer = setTimeout(poll, 3000)
    return () => { clearTimeout(timer); controller.abort() }
  }, [enabled, refresh])
}
