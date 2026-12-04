import React, { useEffect, useRef, useState } from 'react'
import { api } from './api'
import { t } from './i18n'

export function KnowledgeSearch({ path, onPassage }) {
  const [query, setQuery] = useState('')
  const [results, setResults] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const request = useRef(null)
  useEffect(() => () => request.current?.abort(), [path])

  async function search(event) {
    event.preventDefault()
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    setBusy(true)
    setError('')
    setResults(null)
    try {
      const params = new URLSearchParams({ q: query.trim() })
      const options = { signal: controller.signal }
      const [documents, wiki] = await Promise.all([
        api(path + '/documents/search?' + params, options),
        api(path + '/wiki/published-pages?' + params, options),
      ])
      if (!controller.signal.aborted) setResults({ passages: documents.results, pages: wiki.items })
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure.message)
    } finally {
      if (!controller.signal.aborted) setBusy(false)
    }
  }

  return <>
    <form className="form document-search" onSubmit={search}>
      <label>{t('Search documents and wiki', '문서·위키 검색', '文書・Wiki を検索')}
        <input value={query} onChange={event => setQuery(event.target.value)} maxLength={120} required />
      </label>
      <button className="button secondary" disabled={busy || !query.trim()}>{t('Search', '검색', '検索')}</button>
    </form>
    {error && <p className="error" role="alert">{error}</p>}
    {results && <section className="document-search-results">
      <h3>{t('Search results', '검색 결과', '検索結果')}</h3>
      <button className="date-link" onClick={() => setResults(null)}>{t('Clear results', '결과 지우기', '結果を消去')}</button>
      {!results.passages.length && !results.pages.length && <p>{t('No matches.', '검색 결과가 없습니다.', '該当する結果はありません。')}</p>}
      <ul>
        {results.pages.map(page => <li key={'wiki-' + page.id}><a href={path + '?wiki_page=' + page.id + '&wiki_page_revision=' + page.revision}>{page.title}</a> · {t('Wiki', '위키', 'Wiki')}</li>)}
        {results.passages.map(hit => <li key={hit.version_id + '-' + hit.ordinal}><a
          href={path + '?document=' + hit.document_id + '&revision=' + hit.revision + '&passage=' + hit.ordinal}
          onClick={event => { if (!event.ctrlKey && !event.metaKey && !event.shiftKey) { event.preventDefault(); onPassage(hit) } }}>
          {hit.title} · {t('Passage', '본문', '本文')} {hit.ordinal}{hit.page != null && ' · ' + t('Page', '페이지', 'ページ') + ' ' + hit.page}
        </a><p>{hit.content}</p></li>)}
      </ul>
    </section>}
  </>
}
