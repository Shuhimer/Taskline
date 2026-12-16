import React, { useEffect, useRef, useState } from 'react'
import { api } from './api'
import { t } from './i18n'
import { groupPassages } from './document-processing'

const limit = 20

export function KnowledgeSearch({ path, onPassage, onWiki, onOverview, isGuest }) {
  const [query, setQuery] = useState('')
  const [results, setResults] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const request = useRef(null)
  useEffect(() => () => request.current?.abort(), [path])

  async function search(q, offset = 0) {
    if (!q) return
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    setBusy(true)
    setError('')
    try {
      const params = new URLSearchParams({ q, limit, offset })
      const data = await api(path + '/documents/knowledge-search?' + params, { signal: controller.signal })
      if (!controller.signal.aborted) setResults({ ...data, q, offset })
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure.message)
    } finally {
      if (!controller.signal.aborted) setBusy(false)
    }
  }
  function clear() {
    request.current?.abort()
    setBusy(false); setResults(null); setError(''); setQuery('')
  }
  function visit(event, open) {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    open(clear)
  }
  const sections = {
    documents: t('Documents', '문서', '文書'),
    wiki: t('Wiki', '위키', 'Wiki'),
    overview: t('Project overview', '프로젝트 개요', 'プロジェクト概要'),
    semantic: t('Semantic search', '의미 검색', '意味検索'),
  }
  return <div className="knowledge-search">
    <form role="search" className="form document-search" onSubmit={event => { event.preventDefault(); search(query.trim()) }}>
      <label>{isGuest ? t('Search documents and wiki', '문서·위키 검색', '文書・Wiki を検索')
        : t('Search documents, wiki and overview', '문서·위키·개요 검색', '文書・Wiki・概要を検索')}
        <input type="search" value={query} onChange={event => setQuery(event.target.value)} maxLength={120} required />
      </label>
      <button className="button secondary" disabled={busy || !query.trim()}>{t('Search', '검색', '検索')}</button>
      {(results || error || busy) && <button type="button" className="date-link" onClick={clear}>{t('Clear results', '결과 지우기', '結果を消去')}</button>}
    </form>
    {error && <p className="error" role="alert">{error}</p>}
    {results && <section className="document-search-results" aria-busy={busy}>
      <div className="wiki-pages-heading">
        <h3>{t('Search results', '검색 결과', '検索結果')} · {results.q}</h3>
        {(!!results.offset || results.has_more) && <div className="doc-inline">
          <button type="button" className="date-link" disabled={busy || !results.offset} onClick={() => search(results.q, results.offset - limit)}>{t('Previous', '이전', '前へ')}</button>
          <span>{Math.floor(results.offset / limit) + 1}</span>
          <button type="button" className="date-link" disabled={busy || !results.has_more} onClick={() => search(results.q, results.offset + limit)}>{t('Next', '다음', '次へ')}</button>
        </div>}
      </div>
      {!!results.errors?.length && <p role="status">{t('Unavailable results', '조회하지 못한 항목', '取得できなかった項目')} · {results.errors.map(code => sections[code] || code).join(', ')} <button type="button" className="date-link" onClick={() => search(results.q, results.offset)} disabled={busy}>{t('Retry', '다시 시도', '再試行')}</button></p>}
      {!results.errors?.length && !results.passages.length && !results.pages.length && !results.overview && <p>{t('No matches.', '검색 결과가 없습니다.', '該当する結果はありません。')}</p>}
      <ul key={results.q + ':' + results.offset} className="knowledge-hits">
        {!isGuest && results.overview && <li><span className="document-audience-badge">{sections.overview}</span> <a
          href={path + '?wiki=1&wiki_revision=' + results.overview.revision}
          onClick={event => visit(event, clear => onOverview(results.overview, clear))}>{results.overview.title}</a></li>}
        {results.pages.map(page => <li key={'wiki-' + page.id}><span className="document-audience-badge">{sections.wiki}</span> <a
          href={path + '?wiki_page=' + page.id + '&wiki_page_revision=' + page.revision}
          onClick={event => visit(event, clear => onWiki(page, clear))}>{page.title}</a></li>)}
        {groupPassages(results.passages).map(group => <li key={group.version_id}>
          <span className="document-audience-badge">{sections.documents}</span> <strong>{group.title}</strong> · v{group.revision}
          {group.hits.map(hit => <div key={hit.ordinal}>
            <a href={path + '?document=' + hit.document_id + '&revision=' + hit.revision + '&passage=' + hit.ordinal}
              onClick={event => visit(event, clear => onPassage(hit, clear))}>
              {t('Passage', '본문', '本文')} {hit.ordinal}{hit.page != null && ' · ' + t('Page', '페이지', 'ページ') + ' ' + hit.page}
            </a> <span>{hit.content}</span>
          </div>)}
        </li>)}
      </ul>
    </section>}
  </div>
}
