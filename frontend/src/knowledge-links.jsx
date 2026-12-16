import React, { useEffect, useState } from 'react'
import { api } from './api'
import { t } from './i18n'
import './knowledge-links.css'

const types = {
  wiki: t('Wiki', '위키', 'Wiki'),
  task: t('Task', '태스크', 'タスク'),
  document: t('Document', '문서', '文書'),
}
const directions = {
  incoming: t('References this item', '이 항목을 참조', 'この項目を参照'),
  outgoing: t('Referenced here', '이 항목에서 참조', 'ここから参照'),
  linked: t('Linked', '연결됨', 'リンク済み'),
  both: t('Mutual reference', '상호 참조', '相互参照'),
}
const statuses = {
  todo: t('To do', '할 일', '未着手'), doing: t('In progress', '진행 중', '進行中'),
  done: t('Completed', '완료', '完了'), rejected: t('Rejected', '반려', '却下'),
}

export function KnowledgeLink({ path, item }) {
  const key = item.kind === 'wiki' ? 'wiki_page' : item.kind
  return <a href={path + '?' + key + '=' + item.id}>
    <small>{types[item.kind]} #{item.id}</small> {item.title}
    <small>{[statuses[item.status], directions[item.direction]].filter(Boolean).join(' · ')}</small>
  </a>
}

// Fetch only while expanded. Never show the previous item's page during navigation.
export function KnowledgePage({ url, children, limit = 10 }) {
  const [offset, setOffset] = useState(0)
  const [result, setResult] = useState(null)
  const [reload, setReload] = useState(0)
  const endpoint = url + (url.includes('?') ? '&' : '?') + new URLSearchParams({ offset, limit })
  useEffect(() => {
    const controller = new AbortController()
    const refresh = () => { setResult(null); setReload(value => value + 1) }
    window.addEventListener('taskline-change', refresh)
    api(endpoint, { signal: controller.signal }).then(data => {
      if (!controller.signal.aborted) setResult({ endpoint, data })
    }).catch(error => {
      if (!controller.signal.aborted) setResult({ endpoint, error })
    })
    return () => { controller.abort(); window.removeEventListener('taskline-change', refresh) }
  }, [endpoint, reload])
  if (result?.endpoint !== endpoint) return <p role="status">{t('Loading…', '불러오는 중…', '読み込み中…')}</p>
  if (result.error) return <p role="alert" className="error">{result.error.message} <button type="button" className="date-link" onClick={() => setReload(n => n + 1)}>{t('Retry', '다시 시도', '再試行')}</button></p>
  return <>{children(result.data)}
    {(offset > 0 || result.data.has_more) && <div className="knowledge-pagination">
      <button type="button" disabled={!offset} onClick={() => setOffset(offset - limit)}>{t('Previous', '이전', '前へ')}</button>
      {offset / limit + 1}
      <button type="button" disabled={!result.data.has_more} onClick={() => setOffset(offset + limit)}>{t('Next', '다음', '次へ')}</button>
    </div>}
  </>
}

export function RelatedKnowledge({ path, kind, id }) {
  const [open, setOpen] = useState(false)
  const url = path + '/knowledge/relations?' + new URLSearchParams({ kind, id })
  return <details className="knowledge-links" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>{t('Links and references', '연결 및 참조', 'リンクと参照')}</summary>
    {open && <KnowledgePage key={url} url={url}>{data => <>
      <ul>{data.items.map(item => <li key={item.kind + item.id}><KnowledgeLink path={path} item={item} /></li>)}</ul>
      {!data.items.length && <p>{t('No references yet.', '참조가 없습니다.', '参照はありません。')}</p>}
      <p className="muted">{t('Reference this item in another description or wiki page with', '다른 설명이나 위키에서 이 항목을 참조하려면 다음을 입력하세요.', '説明や Wiki でこの項目を参照するには次を入力します。')} <code>{'[[' + kind + ':' + id + ']]'}</code></p>
    </>}</KnowledgePage>}
  </details>
}
