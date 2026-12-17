import React, { useEffect, useState } from 'react'
import { DocumentPreview, previewKind } from './document-preview'
import { api } from './api'
import { t } from './i18n'
import { selectedDocumentTarget } from './document-processing'

const limit = 100

// Selection drives the visible text and the assistant context. A failed read never switches versions.
export function DocumentReader({ path, doc, revision, passage, setCitation }) {
  const current = doc.current_version?.revision
  const versions = doc.versions || [doc.current_version]
  const target = selectedDocumentTarget(doc.id, doc, revision, passage)
  const selected = target.document_revision
  const ordinal = target.passage_ordinal
  const [content, setContent] = useState(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const version = versions.find(v => v?.revision === selected)
  const readable = version?.processing_status === 'ready'
  const offset = Math.floor((ordinal ?? 0) / limit) * limit
  const [preview, setPreview] = useState(true)
  const kind = previewKind(version)
  const showFile = preview && ordinal == null && kind
  const active = ordinal != null || (preview && selected != null && readable && !kind)
  const open = active || showFile
  const visible = active && readable && content?.revision === selected && content.offset === offset ? content : null
  useEffect(() => {
    setContent(null); setError('')
    if (!readable || !active) return
    const controller = new AbortController()
    const params = new URLSearchParams({ offset, limit, revision: selected })
    api(path + '/documents/' + doc.id + '/passages?' + params, { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setContent(data) })
      .catch(failure => { if (!controller.signal.aborted) setError(failure.message) })
    return () => controller.abort()
  }, [path, doc.id, selected, offset, active, readable, attempt])
  useEffect(() => {
    if (visible && ordinal != null) document.getElementById('document-passage-' + ordinal)?.scrollIntoView({ block: 'center' })
  }, [visible, ordinal])

  function selectVersion(revision) {
    setPreview(true)
    setCitation(revision === current ? {} : { revision })
  }
  function read(revision, passage = 0) { setCitation({ revision, passage }) }
  return <section className="document-reader">
    <div className="doc-inline">
      {versions.length > 1 && <label>{t('Version', '버전', 'バージョン')} <select value={version ? selected : ''} onChange={event => selectVersion(Number(event.target.value))}>
        {!version && <option value="" disabled>{t('Unavailable', '사용 불가', '利用不可')}</option>}
        {versions.map(item => <option key={item.id} value={item.revision} disabled={item.processing_status !== 'ready' && !previewKind(item)}>
          v{item.revision} · {item.revision === current ? t('Current', '현재 버전', '現在の版') : t('Previous version', '이전 버전', '過去の版')}
        </option>)}
      </select></label>}
      {open && selected !== current && <strong className="document-audience-badge">{t('Previous version', '이전 버전', '過去の版')} · v{selected}</strong>}
      {selected !== current && <button type="button" className="button secondary" onClick={() => selectVersion(current)}>
        {t('Read current version', '현재 버전 보기', '現在の版を表示')}
      </button>}
      {kind && !showFile && <button type="button" className="date-link" onClick={() => selectVersion(selected)}>
        {t('Preview', '미리보기', 'プレビュー')}
      </button>}
      {!active && readable && <button type="button" className="date-link" onClick={() => read(selected)}>
        {t('Read extracted text', '추출된 본문 보기', '抽出された本文を表示')}
      </button>}
      {open && <button type="button" className="date-link" onClick={() => { setPreview(false); setCitation({}) }}>
        {showFile ? t('Close preview', '미리보기 닫기', 'プレビューを閉じる') : t('Close text', '본문 닫기', '本文を閉じる')}
      </button>}
    </div>
    {showFile && <DocumentPreview key={version.id} path={path} id={doc.id} version={version} kind={kind} />}
    {ordinal == null && selected != null && !version && <p role="alert" className="error">{t('Version unavailable.', '해당 버전을 사용할 수 없습니다.', 'この版は利用できません。')}</p>}
    {selected == null && <p role="alert" className="error">{t('Invalid citation.', '올바르지 않은 인용입니다.', '無効な引用です。')}</p>}
    {active && !readable && <p role="alert" className="error">{t('This version is unavailable or not indexed.', '해당 버전을 사용할 수 없거나 색인이 완료되지 않았습니다.', 'この版は利用できないか、索引が作成されていません。')}</p>}
    {active && readable && error && <p role="alert" className="error">{error} <button type="button" className="date-link" onClick={() => setAttempt(a => a + 1)}>{t('Retry', '다시 시도', '再試行')}</button></p>}
    {active && readable && !error && !visible && <p role="status">{t('Loading text…', '본문을 불러오는 중입니다…', '本文を読み込み中…')}</p>}
    {visible && ordinal != null && !visible.passages.some(p => p.ordinal === ordinal) && <p role="alert" className="error">{t('Passage unavailable.', '본문 구간을 사용할 수 없습니다.', '該当箇所は利用できません。')}</p>}
    {visible && <div className="document-text">
      <p>{t('Version', '버전', 'バージョン')} {selected}</p>
      <ul>{visible.passages.map(p => <li key={p.ordinal} id={'document-passage-' + p.ordinal} className={ordinal === p.ordinal ? 'document-cited-passage' : undefined}>
        <button type="button" className="date-link" aria-pressed={p.ordinal === ordinal} onClick={() => read(selected, p.ordinal)}>{t('Passage', '본문', '本文')} {p.ordinal}{p.page != null && ' · ' + t('Page', '페이지', 'ページ') + ' ' + p.page}</button>
        <p>{p.content}</p>
      </li>)}</ul>
      {offset > 0 && <button type="button" className="button secondary" onClick={() => read(selected, offset - limit)}>{t('Previous', '이전', '前へ')}</button>}
      {visible.has_more && <button type="button" className="button secondary" onClick={() => read(selected, offset + limit)}>{t('Next', '다음', '次へ')}</button>}
    </div>}
  </section>
}
