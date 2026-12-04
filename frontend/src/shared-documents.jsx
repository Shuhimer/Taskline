import React, { useCallback, useEffect, useRef, useState } from 'react'
import { api } from './api'
import { t } from './i18n'

export function SharedDocuments({ path, initialDocumentId, initialRevision, initialPassage }) {
  const [items, setItems] = useState([])
  const [more, setMore] = useState(false)
  const [selected, setSelected] = useState(initialDocumentId || null)
  const [citation, setCitation] = useState({ revision: initialRevision, passage: initialPassage })
  const [doc, setDoc] = useState(null)
  const [passages, setPassages] = useState(null)
  const [citationFailed, setCitationFailed] = useState(false)
  const [query, setQuery] = useState('')
  const [results, setResults] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const requestRevision = useRef(0)
  const validCitation = citation.revision != null && citation.passage != null && /^\d+$/.test(String(citation.revision)) && /^\d+$/.test(String(citation.passage)) && Number.isSafeInteger(Number(citation.revision)) && Number(citation.revision) > 0 && Number.isSafeInteger(Number(citation.passage))
  const load = useCallback(async (offset = 0) => {
    setBusy(true); setError('')
    try { const data = await api(path + '/documents?' + new URLSearchParams({ offset, limit: 100 })); setItems(previous => offset ? [...previous, ...data.documents] : data.documents); setMore(data.has_more) }
    catch (failure) { setError(failure.message) } finally { setBusy(false) }
  }, [path])
  useEffect(() => { load() }, [load])
  useEffect(() => {
    let active = true
    requestRevision.current++; setDoc(null); setPassages(null); setCitationFailed(false)
    if (!selected) return () => { active = false }
    api(path + '/documents/' + selected).then(data => { if (active) setDoc(data) }).catch(failure => { if (active) setError(failure.message) })
    return () => { active = false }
  }, [path, selected])
  const read = useCallback(async (offset, revision = null) => {
    const request = ++requestRevision.current
    setError('')
    const params = new URLSearchParams({ offset: String(offset), limit: '100' })
    if (revision != null) params.set('revision', revision)
    try { const result = await api(path + '/documents/' + selected + '/passages?' + params); if (request === requestRevision.current) { setPassages(result); setCitationFailed(false) } }
    catch (failure) { if (request === requestRevision.current) { setPassages(null); setCitationFailed(revision != null); setError(failure.message) } }
  }, [path, selected])
  useEffect(() => { if (selected && validCitation) read(Math.floor(Number(citation.passage) / 100) * 100, citation.revision) }, [selected, citation.revision, citation.passage, read])
  useEffect(() => { if (validCitation && passages && Number(passages.revision) === Number(citation.revision)) document.getElementById('shared-passage-' + citation.passage)?.scrollIntoView({ block: 'center' }) }, [passages, citation.revision, citation.passage])
  async function search(event) {
    event.preventDefault(); setBusy(true); setError('')
    try { setResults((await api(path + '/documents/search?' + new URLSearchParams({ q: query }))).results) }
    catch (failure) { setError(failure.message) } finally { setBusy(false) }
  }
  return <section className="documents-view"><h2>{t('Shared documents', '공유 문서', '共有文書')}</h2>
    {error && <p className="error" role="alert">{error}</p>}
    <form className="form document-search" onSubmit={search}><label>{t('Search document content', '문서 내용 검색', '文書の内容を検索')}<input value={query} onChange={event => setQuery(event.target.value)} required /></label><button className="button secondary" disabled={busy}>{t('Search', '검색', '検索')}</button></form>
    {results && <section className="document-search-results"><h3>{t('Search results', '검색 결과', '検索結果')}</h3>{!results.length && <p>{t('No matching passages.', '일치하는 본문이 없습니다.', '一致する本文がありません。')}</p>}<ul>{results.map((hit, index) => <li key={index}><button className="date-link" onClick={() => { setSelected(hit.document_id); setCitation({ revision: hit.revision, passage: hit.ordinal }) }}>{hit.title} · {t('Passage', '본문', '本文')} {hit.ordinal}</button><p>{hit.content}</p></li>)}</ul></section>}
    <div className="document-layout"><section><h3>{t('Available documents', '열람 가능한 문서', '閲覧できる文書')}</h3>{!busy && !items.length && <p>{t('No shared documents.', '공유된 문서가 없습니다.', '共有文書はありません。')}</p>}<ul>{items.map(item => <li key={item.id}><button className="date-link" onClick={() => { setSelected(item.id); setCitation({}) }}>{item.title}</button></li>)}</ul>{more && <button className="button secondary" disabled={busy} onClick={() => load(items.length)}>{t('Load more', '더 보기', 'さらに表示')}</button>}</section>
      {doc && !citationFailed && <section className="document-detail"><h3>{doc.title}</h3>{doc.description && <p>{doc.description}</p>}{doc.current_version && <p><a href={'/api' + path + '/documents/' + doc.id + '/versions/' + doc.current_version.id + '/download'} download>{doc.current_version.filename}</a> · {t('Version', '버전', 'バージョン')} {doc.current_version.revision}</p>}<button className="button secondary" onClick={() => read(0)}>{t('Read extracted text', '추출된 본문 보기', '抽出された本文を表示')}</button>{passages && <><p>{t('Version', '버전', 'バージョン')} {passages.revision}</p><ul>{passages.passages.map(passage => <li key={passage.ordinal} id={'shared-passage-' + passage.ordinal} className={validCitation && Number(passages.revision) === Number(citation.revision) && Number(citation.passage) === passage.ordinal ? 'document-cited-passage' : undefined}><strong>{t('Passage', '본문', '本文')} {passage.ordinal}{passage.page != null && ' · ' + t('Page', '페이지', 'ページ') + ' ' + passage.page}</strong><p>{passage.content}</p></li>)}</ul>{passages.offset > 0 && <button className="button secondary" onClick={() => read(Math.max(0, passages.offset - passages.limit), passages.revision)}>{t('Previous', '이전', '前へ')}</button>}{passages.has_more && <button className="button secondary" onClick={() => read(passages.offset + passages.limit, passages.revision)}>{t('Next', '다음', '次へ')}</button>}</>}</section>}
    </div>
  </section>
}
