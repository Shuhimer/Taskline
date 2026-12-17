import React, { useCallback, useEffect, useState } from 'react'
import { api } from './api'
import { RelatedKnowledge } from './knowledge-links'
import './document-workspace.css'
import { msg } from './document-common'

export function TaskDocuments({ path, task, readOnly = false }) {
  const [documents, setDocuments] = useState([])
  const [moreDocuments, setMoreDocuments] = useState(false)
  const [linked, setLinked] = useState([])
  const [moreLinked, setMoreLinked] = useState(false)
  const [error, setError] = useState('')
  const [selected, setSelected] = useState('')
  const [busy, setBusy] = useState(false)
  const load = useCallback(async (offset = 0) => { try { const data = await api(path + '/documents?' + new URLSearchParams({ offset, limit: 100 })); setDocuments(previous => offset ? [...previous, ...data.documents] : data.documents); setMoreDocuments(data.has_more); setError('') } catch (failure) { setError(failure.message) } }, [path])
  const loadLinked = useCallback(async (offset = 0) => { try { const data = await api(path + '/documents?' + new URLSearchParams({ task_id: task.id, offset, limit: 100 })); setLinked(previous => offset ? [...previous, ...data.documents] : data.documents); setMoreLinked(data.has_more) } catch (failure) { setError(failure.message) } }, [path, task.id])
  useEffect(() => {
    const refresh = () => { if (!readOnly) load(); loadLinked() }
    refresh()
    window.addEventListener('taskline-change', refresh)
    return () => window.removeEventListener('taskline-change', refresh)
  }, [load, loadLinked, readOnly])
  async function change(id, method) {
    setBusy(true)
    try {
      const base = path + '/documents/' + id
      await api(base + '/tasks/' + task.id, { method })
      window.dispatchEvent(new Event('taskline-change'))
      setSelected('')
    } catch (failure) { setError(failure.message) }
    finally { setBusy(false) }
  }
  return <section className="task-documents"><h3>{msg('Project documents', '프로젝트 문서', 'プロジェクト文書')}</h3><ul>{linked.map(doc => <li key={doc.id}><a href={path + '?document=' + doc.id}>{doc.title}</a> {!readOnly && <button type="button" className="date-link" disabled={busy} onClick={() => change(doc.id, 'DELETE')}>{msg('Unlink', '연결 해제', '関連を解除')}</button>}</li>)}</ul>
    {moreLinked && <button type="button" className="date-link" onClick={() => loadLinked(linked.length)}>{msg('Load more linked documents', '연결된 문서 더 보기', '関連文書をさらに表示')}</button>}
    {!readOnly && <>{moreDocuments && <button type="button" className="date-link" onClick={() => load(documents.length)}>{msg('Load more documents', '문서 더 보기', 'さらに文書を表示')}</button>}<form className="form" onSubmit={e => { e.preventDefault(); if (selected) change(selected, 'PUT') }}><label>{msg('Link document', '문서 연결', '文書を関連付け')}<select value={selected} onChange={e => setSelected(e.target.value)}><option value="">{msg('Choose a document', '문서 선택', '文書を選択')}</option>{documents.filter(doc => !(doc.task_ids || []).includes(task.id)).map(doc => <option key={doc.id} value={doc.id}>{doc.title}</option>)}</select></label><button className="button secondary" disabled={!selected || busy}>{msg('Link', '연결', '関連付け')}</button></form></>}
    <RelatedKnowledge path={path} kind="task" id={task.id} />
    {error && <p role="alert" className="error">{error}</p>}</section>
}
