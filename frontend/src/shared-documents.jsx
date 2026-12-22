import React, { useCallback, useEffect, useState } from 'react'
import { api } from './api'
import { screenRows } from './task-screen'
import { DocumentReader } from './document-reader'
import { t } from './i18n'
import { processingLabel, selectedDocumentTarget } from './document-processing'

export function SharedDocuments({ path, initialDocumentId, initialRevision, initialPassage, onScreenDetails }) {
  const [items, setItems] = useState([])
  const [more, setMore] = useState(false)
  const [selected, setSelected] = useState(initialDocumentId || null)
  const [citation, setCitation] = useState({ revision: initialRevision, passage: initialPassage })
  const [doc, setDoc] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(true)
  const load = useCallback(async (offset = 0) => {
    setBusy(true); setError('')
    try { const data = await api(path + '/documents?' + new URLSearchParams({ offset, limit: 100 })); setItems(previous => offset ? [...previous, ...data.documents] : data.documents); setMore(data.has_more) }
    catch (failure) { setError(failure.message) } finally { setBusy(false) }
  }, [path])
  useEffect(() => { load() }, [load])
  useEffect(() => {
    let active = true
    setDoc(null); setError('')
    if (!selected) return () => { active = false }
    api(path + '/documents/' + selected).then(data => { if (active) setDoc(data) }).catch(failure => { if (active) setError(failure.message) })
    return () => { active = false }
  }, [path, selected])
  useEffect(() => {
    onScreenDetails({
      view: 'documents', documents_has_more: more,
      ...(items.length || (!busy && !error) ? screenRows('document', items) : {}),
      ...selectedDocumentTarget(selected, doc?.id === selected ? doc : null, citation.revision, citation.passage),
    })
  }, [onScreenDetails, items, more, busy, error, selected, doc, citation.revision, citation.passage])
  return <section className="documents-view"><h2>{t('Shared documents', '공유 문서', '共有文書')}</h2>
    {error && <p className="error" role="alert">{error}</p>}
    <div className="document-layout"><section><h3>{t('Available documents', '열람 가능한 문서', '閲覧できる文書')}</h3>{!busy && !items.length && <p>{t('No shared documents.', '공유된 문서가 없습니다.', '共有文書はありません。')}</p>}<ul>{items.map(item => <li key={item.id}><button className="date-link" onClick={() => { setSelected(item.id); setCitation({}) }}>{item.title}</button> <small className="muted">{processingLabel(item.current_version)}</small></li>)}</ul>{more && <button className="button secondary" disabled={busy} onClick={() => load(items.length)}>{t('Load more', '더 보기', 'さらに表示')}</button>}</section>
      {doc && doc.id === selected && <section className="document-detail"><h3>{doc.title}</h3>{doc.description && <p>{doc.description}</p>}{doc.current_version && <p><a href={'/api' + path + '/documents/' + doc.id + '/versions/' + doc.current_version.id + '/download'} download>{doc.current_version.filename}</a> · {t('Version', '버전', 'バージョン')} {doc.current_version.revision}</p>}<DocumentReader path={path} doc={doc} revision={citation.revision} passage={citation.passage} setCitation={setCitation} /></section>}
    </div>
  </section>
}
