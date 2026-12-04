import React, { useEffect, useState } from 'react'
import { api } from './api'
import { t } from './i18n'

export function SharedDocuments({ path }) {
  const [page, setPage] = useState({ items: [], next: null })
  const [before, setBefore] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(true)
  useEffect(() => {
    let active = true
    setBusy(true)
    api(path + '/documents/shared' + (before ? '?before=' + before : '')).then(result => {
      if (active) {
        setPage(prev => ({ items: before ? [...prev.items, ...result.items] : result.items, next: result.next }))
        setError('')
      }
    }).catch(err => { if (active) setError(err.message) }).finally(() => { if (active) setBusy(false) })
    return () => { active = false }
  }, [path, before])
  return <section className="documents-view"><h2>{t('Shared documents', '공유 문서', '共有文書')}</h2>
    {error && <p role="alert">{error}</p>}
    {!busy && !error && !page.items.length && <p>{t('No shared documents.', '공유된 문서가 없습니다.', '共有文書はありません。')}</p>}
    <ul>{page.items.map(item => <li key={item.id}><a href={'/api' + path + '/documents/shared/' + item.id + '/versions/' + item.version_id + '/download'}>{item.title} · v{item.revision} · {item.filename}</a></li>)}</ul>
    {page.next && <button type="button" disabled={busy} onClick={() => setBefore(page.next)}>{t('Load more', '더 보기', 'さらに表示')}</button>}
  </section>
}

export function DocumentAudience({ path, doc, onChanged }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const shared = doc.shared_version_id === doc.current_version_id
  async function toggle() {
    setBusy(true); setError('')
    try {
      await api(path + '/documents/' + doc.id + '/share', shared ? { method: 'DELETE' } : { method: 'PUT', body: { version_id: doc.current_version_id } })
      await onChanged()
    } catch (err) { setError(err.message) } finally { setBusy(false) }
  }
  return <div><button type="button" className="button secondary" disabled={busy} onClick={toggle}>{shared
    ? t('Stop guest sharing', '게스트 공유 해제', 'ゲスト共有を解除')
    : t('Share this version with project guests', '이 버전을 프로젝트 게스트와 공유', 'この版をプロジェクトのゲストに共有')}</button>
    {error && <p role="alert">{error}</p>}</div>
}
