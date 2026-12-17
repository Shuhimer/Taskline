import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { api } from './api'
import { t, locale } from './i18n'
import { resolveWikiConflict } from './wiki-conflict'
import './wiki-pages.css'
import { RelatedKnowledge } from './knowledge-links'

const label = (en, ko, ja) => t(en, ko, ja)
const visibilityName = value => ({ members: label('Project members', '프로젝트 멤버', 'プロジェクトメンバー'), admin: label('Project administrators', '프로젝트 관리자', 'プロジェクト管理者'), everyone: label('Everyone with project access', '프로젝트 접근 사용자 모두', 'プロジェクトにアクセスできる全員') })[value] || value
const noop = () => {}
const allowLeave = proceed => proceed()
const emptyPreviews = Object.freeze({})
const formatTime = value => { const date = new Date(value); return value && !Number.isNaN(date.getTime()) ? new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short' }).format(date) : '' }

function ImageLightbox({ source, close, trigger }) {
  const dialog = useRef(null)
  useLayoutEffect(() => {
    const element = dialog.current
    element.showModal()
    return () => { if (element.open) element.close(); if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus({ preventScroll: true }) }
  }, [])
  return <dialog className="wiki-pages-lightbox" ref={dialog} aria-label={label('Image preview', '이미지 미리보기', '画像プレビュー')} onCancel={event => { event.preventDefault(); event.stopPropagation(); close() }}>
    <button type="button" className="wiki-pages-lightbox-close" autoFocus onClick={close} aria-label={label('Close image preview', '이미지 미리보기 닫기', '画像プレビューを閉じる')}>×</button><img src={source.src} alt={source.alt} />
  </dialog>
}

export function WikiMarkdown({ path, body, previews = emptyPreviews }) {
  const [image, setImage] = useState(null)
  const prefix = '/api' + path + '/wiki/images/'
  const components = useMemo(() => ({
    img: ({ src, alt }) => {
      let url
      try { url = new URL(src, window.location.origin) } catch { return null }
      if (url.origin !== window.location.origin || !url.pathname.startsWith(prefix) || !/^\d+$/.test(url.pathname.slice(prefix.length)) || url.search || url.hash) return null
      const imageUrl = previews[url.pathname] || url.pathname
      return <button type="button" className="wiki-pages-image" onClick={event => setImage({ src: imageUrl, alt: alt || '', trigger: event.currentTarget })} aria-label={label('Enlarge image: ', '이미지 확대: ', '画像を拡大: ') + (alt || '')}><img src={imageUrl} alt={alt || ''} /></button>
    },
  }), [prefix, previews])
  return <><div className="wiki-pages-markdown"><Markdown remarkPlugins={[remarkGfm]} skipHtml components={components}>{body || ''}</Markdown></div>{image && <ImageLightbox source={image} trigger={image.trigger} close={() => setImage(null)} />}</>
}

function OverviewEntry({ overview, name, openOverview, active }) {
  const states = {
    empty: label('Not published', '미게시', '未公開'),
    suggestion: label('AI suggestion', 'AI 제안', 'AI の提案'),
    draft: label('Draft', '초안', '下書き'),
    published: label('Published', '게시됨', '公開済み'),
  }
  const customTitle = overview.title && overview.title !== 'Project overview' && overview.title !== name
  return <li className="wiki-pages-overview">
    <button type="button" className="date-link" aria-current={active ? 'page' : undefined} onClick={openOverview}>
      <strong>{name}</strong>
      {customTitle && <span>{overview.title}</span>}
      <small>{states[overview.state]}{overview.published && overview.state !== 'published' && ' · ' + states.published}</small>
    </button>
  </li>
}

export function WikiPages({ path, renderOverview, hasOverviewCitation, clearOverviewCitation, isManager, userId, isGuest = false, readOnly = false, initialPageId = null, initialRevision = null, onScreenDetails = noop, onDirtyChange = noop, requestLeave = allowLeave }) {
  const [pages, setPages] = useState([])
  const [overview, setOverview] = useState(null)
  const [filter, setFilter] = useState('')
  const [searchQuery, setSearchQuery] = useState('')
  const [searchItems, setSearchItems] = useState(null)
  const [searchNext, setSearchNext] = useState(null)
  const [next, setNext] = useState(null)
  const [includeArchived, setIncludeArchived] = useState(false)
  const [pageId, setPageId] = useState(initialPageId)
  const [page, setPage] = useState(null)
  const [snapshot, setSnapshot] = useState(null)
  const [revisionStatus, setRevisionStatus] = useState(null)
  const [editing, setEditing] = useState(false)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [creating, setCreating] = useState(false)
  const revision = useRef(0)
  const base = path + '/wiki/pages'
  const refresh = useCallback(async (overviewOnly = false) => {
    const request = ++revision.current
    setError(''); setLoading(true)
    try {
      const result = await api(base + (includeArchived ? '?include_archived=true' : ''))
      if (request !== revision.current) return
      setOverview(result.overview ?? null)
      if (!overviewOnly) { setPages(result.items); setNext(result.next) }
    }
    catch (failure) { if (request === revision.current) setError(failure.message) }
    finally { if (request === revision.current) setLoading(false) }
  }, [base, includeArchived])
  const refreshOverview = useCallback(() => refresh(true), [refresh])
  async function morePages() {
    setLoading(true); setError('')
    try { const params = new URLSearchParams({ before: String(next) }); if (includeArchived) params.set('include_archived', 'true'); const result = await api(base + '?' + params); setPages(previous => [...previous, ...result.items]); setNext(result.next) } catch (failure) { setError(failure.message) } finally { setLoading(false) }
  }
  async function searchPublished(query, before = null) {
    setLoading(true); setError('')
    try { const params = new URLSearchParams({ q: query }); if (before) params.set('before', before); const result = await api(path + '/wiki/published-pages?' + params); setSearchItems(previous => before ? [...(previous || []), ...result.items] : result.items); setSearchNext(result.next); setSearchQuery(query) } catch (failure) { setError(failure.message) } finally { setLoading(false) }
  }
  useEffect(() => { refresh(); return () => { revision.current++ } }, [refresh])
  const canOpenOverview = !isGuest && (isManager || !!overview || hasOverviewCitation)
  const overviewActive = canOpenOverview && !creating && !pageId
  function openOverview() {
    if (overviewActive && !hasOverviewCitation) return
    requestLeave(() => {
      setCreating(false); setPageId(null); setSnapshot(null); setError('')
      clearOverviewCitation()
    })
  }
  useEffect(() => { if (!canOpenOverview && !pageId && !creating && pages.length) setPageId(pages[0].id) }, [pageId, creating, canOpenOverview, pages])
  const loadPage = useCallback(async () => {
    if (!pageId) { setPage(null); return }
    try { setPage(await api(base + '/' + pageId)); setError('') }
    catch (failure) { setPage(null); setError(failure.message) }
  }, [base, pageId])
  useEffect(() => {
    const changed = () => {
      refresh()
      if (!editing && !creating) loadPage()
    }
    window.addEventListener('taskline-change', changed)
    return () => window.removeEventListener('taskline-change', changed)
  }, [refresh, loadPage, editing, creating])
  useEffect(() => { let live = true; setPage(null); if (pageId) api(base + '/' + pageId).then(data => { if (live) setPage(data) }).catch(failure => { if (live) setError(failure.message) }); return () => { live = false } }, [base, pageId])
  useEffect(() => {
    let live = true
    if (pageId && pageId === initialPageId && initialRevision != null) {
      if (!/^\d+$/.test(String(initialRevision)) || !Number.isSafeInteger(Number(initialRevision)) || Number(initialRevision) < 1) { setRevisionStatus('error'); setError(label('Invalid page version.', '올바르지 않은 페이지 버전입니다.', 'ページのバージョンが無効です。')); return () => { live = false } }
      setRevisionStatus('loading')
      api(base + '/' + pageId + '/revisions/' + initialRevision).then(data => { if (live) { setSnapshot(data); setRevisionStatus('ready') } }).catch(failure => { if (live) { setSnapshot(null); setRevisionStatus('error'); setError(failure.message) } })
    } else setRevisionStatus(null)
    return () => { live = false }
  }, [base, pageId, initialPageId, initialRevision])
  useEffect(() => { const live = !creating && !editing && revisionStatus !== 'loading' && revisionStatus !== 'error' && page?.id === pageId && page?.published && (!snapshot || snapshot.revision === page.published.revision); onScreenDetails({ view: 'documents', project_overview: overviewActive, wiki_page_id: live ? page.id : null, wiki_page_revision: live ? page.published.revision : null }) }, [onScreenDetails, overviewActive, page, pageId, snapshot, editing, creating, revisionStatus])
  const overviewName = label('Project overview', '프로젝트 개요', 'プロジェクト概要')
  const matches = title => (title || '').toLocaleLowerCase(locale).includes(searchQuery.toLocaleLowerCase(locale))
  const showOverview = canOpenOverview && (matches(overviewName) || matches(overview?.title))
  const localMatches = pages.filter(item => matches(item.draft?.title || item.published?.title))
  const shown = searchItems ? [...localMatches, ...searchItems.filter(item => !localMatches.some(page => page.id === item.id)).map(item => ({ id: item.id, published: item }))] : pages
  return <section className="wiki-pages">
    <div className="wiki-pages-heading"><h3>{label('Wiki pages', '위키 페이지', 'Wiki ページ')}</h3>{!isGuest && !readOnly && <button type="button" className="button primary" onClick={() => { if (!creating) requestLeave(() => { setCreating(true); setPageId(null); setSnapshot(null) }) }}>{label('New page', '새 페이지', '新しいページ')}</button>}</div>
    <div className="wiki-filter-bar">
      <form className="wiki-pages-search" onSubmit={event => { event.preventDefault(); const query = filter.trim(); if (query) searchPublished(query); else { setSearchItems(null); setSearchQuery(''); setSearchNext(null) } }}><label>{label('Search pages', '페이지 검색', 'ページを検索')}<input type="search" value={filter} onChange={event => setFilter(event.target.value)} maxLength={120} /></label><button type="submit" className="button secondary" disabled={loading}>{label('Search', '검색', '検索')}</button>{searchItems && <button type="button" className="date-link" onClick={() => { setFilter(''); setSearchQuery(''); setSearchItems(null); setSearchNext(null) }}>{label('Clear search', '검색 초기화', '検索をクリア')}</button>}</form>
      {isManager && <label className="wiki-pages-archived"><input type="checkbox" checked={includeArchived} onChange={event => setIncludeArchived(event.target.checked)} />{label('Include archived pages', '보관된 페이지 포함', 'アーカイブ済みページを含む')}</label>}
    </div>
    {searchItems && !isGuest && <p className="muted">{label('Search includes published pages and draft titles already loaded in the list.', '게시된 페이지와 목록에 불러온 초안 제목을 검색합니다.', '公開ページと一覧に読み込んだ下書きのタイトルを検索します。')}</p>}
    {error && <p className="error" role="alert">{error}</p>}{loading && <p role="status">{label('Loading…', '불러오는 중입니다…', '読み込み中…')}</p>}
    <div className="wiki-pages-layout"><nav aria-label={label('Wiki page list', '위키 페이지 목록', 'Wiki ページ一覧')}><ul>
      {showOverview && <OverviewEntry active={overviewActive} overview={overview ?? { state: 'empty' }} name={overviewName} openOverview={openOverview} />}
      {shown.map(item => <li key={item.id}><button type="button" className="date-link" aria-current={pageId === item.id ? 'page' : undefined} onClick={() => { if (!creating && pageId === item.id && !snapshot) return; requestLeave(() => { setCreating(false); setSnapshot(null); setPageId(item.id); setError('') }) }}>{item.draft?.title || item.published?.title} {item.archived_at && label('(archived)', '(보관됨)', '（アーカイブ済み）')}</button></li>)}</ul>{!loading && !showOverview && !shown.length && <p>{label('No matching pages.', '일치하는 페이지가 없습니다.', '一致するページはありません。')}</p>}{searchItems ? searchNext && <button type="button" className="button secondary" disabled={loading} onClick={() => searchPublished(searchQuery, searchNext)}>{label('More results', '검색 결과 더 보기', '検索結果をさらに表示')}</button> : next && <button type="button" className="button secondary" disabled={loading} onClick={morePages}>{label('Load more', '더 보기', 'さらに表示')}</button>}</nav>
      <div className="wiki-pages-content">
        {overviewActive && renderOverview(refreshOverview)}
        {creating && <NewWikiPage path={path} base={base} onDirtyChange={onDirtyChange} cancel={() => requestLeave(() => setCreating(false))} created={async id => { setCreating(false); await refresh(); setPageId(id) }} />}
        {revisionStatus === 'loading' && !creating && <p role="status">{label('Loading page version…', '페이지 버전을 불러오는 중입니다…', 'ページのバージョンを読み込み中…')}</p>}
        {page && page.id === pageId && !creating && revisionStatus !== 'loading' && revisionStatus !== 'error' && <PageDetail key={page.id} path={path} base={base} page={page} setPage={setPage} refresh={refresh} reload={loadPage} isManager={isManager} userId={userId} snapshot={snapshot} setSnapshot={setSnapshot} onEditing={setEditing} onDirtyChange={onDirtyChange} requestLeave={requestLeave} />}</div>
    </div>
  </section>
}

function NewWikiPage({ path, base, cancel, created, onDirtyChange }) {
  const [title, setTitle] = useState('')
  const [body, setBody] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [previews, setPreviews] = useState({})
  const [files, setFiles] = useState([])
  const [filesMore, setFilesMore] = useState(false)
  const [fileId, setFileId] = useState('')
  const [versions, setVersions] = useState([])
  const [versionId, setVersionId] = useState('')
  const editor = useRef(null), value = useRef(''), urls = useRef([])
  const saving = useRef(false)
  useEffect(() => () => { urls.current.forEach(url => URL.revokeObjectURL(url)) }, [])
  function position() { return { start: editor.current?.selectionStart ?? value.current.length, end: editor.current?.selectionEnd ?? value.current.length, text: value.current } }
  async function insert(input, preview, selection = position()) {
    setBusy(true); setError('')
    try {
      const response = await api(path + '/wiki/images' + (input instanceof FormData ? '' : '/from-document'), { method: 'POST', body: input })
      const url = new URL(response.url, window.location.origin), prefix = '/api' + path + '/wiki/images/'
      if (url.origin !== window.location.origin || !url.pathname.startsWith(prefix) || !/^\d+$/.test(url.pathname.slice(prefix.length)) || url.search || url.hash) throw new Error(label('Invalid image URL.', '이미지 주소가 올바르지 않습니다.', '画像 URL が無効です。'))
      if (preview) { const localUrl = URL.createObjectURL(preview); urls.current.push(localUrl); setPreviews(previous => ({ ...previous, [url.pathname]: localUrl })) }
      const markdown = '![' + label('Image', '이미지', '画像') + '](' + url.pathname + ')', current = value.current
      const start = selection.text === current ? selection.start : editor.current?.selectionStart ?? current.length, end = selection.text === current ? selection.end : editor.current?.selectionEnd ?? current.length
      value.current = current.slice(0, start) + markdown + current.slice(end); setBody(value.current)
      requestAnimationFrame(() => { editor.current?.focus(); editor.current?.setSelectionRange(start + markdown.length, start + markdown.length) })
    } catch (failure) { setError(failure.message) } finally { setBusy(false) }
  }
  function upload(file) { if (!file) return; const data = new FormData(); data.append('file', file); insert(data, file) }
  async function chooseDocuments(offset = 0) { try { const result = await api(path + '/documents?' + new URLSearchParams({ limit: '100', offset: String(offset) })); setFiles(previous => offset ? [...previous, ...result.documents] : result.documents); setFilesMore(result.has_more); setError('') } catch (failure) { setError(failure.message) } }
  async function chooseDocument(id) { setFileId(id); setVersions([]); setVersionId(''); if (!id) return; try { setVersions(((await api(path + '/documents/' + id)).versions || []).filter(version => /^image\//.test(version.content_type))); setError('') } catch (failure) { setError(failure.message) } }
  async function insertExisting() {
    const version = versions.find(item => String(item.id) === versionId); if (!version) return
    const selection = position(); setBusy(true)
    try { const response = await fetch('/api' + path + '/documents/' + fileId + '/versions/' + versionId + '/download'); if (!response.ok) throw new Error(label('Could not load the selected image.', '선택한 이미지를 불러오지 못했습니다.', '選択した画像を読み込めませんでした。')); await insert({ document_id: Number(fileId), version_id: Number(versionId) }, new Blob([await response.arrayBuffer()], { type: version.content_type }), selection) }
    catch (failure) { setError(failure.message) } finally { setBusy(false) }
  }
  const saveDraftNow = useCallback(async () => {
    if (busy && !saving.current) { setError(label('Wait for the image upload to finish before saving.', '저장하기 전에 이미지 업로드가 끝날 때까지 기다려 주세요.', '保存する前に画像のアップロードが完了するまでお待ちください。')); return false }
    if (saving.current || !title.trim() || !body.trim()) { if (!saving.current) setError(label('Enter a title and content before saving.', '저장하기 전에 제목과 내용을 입력하세요.', '保存する前にタイトルと内容を入力してください。')); return false }
    saving.current = true; setBusy(true); setError('')
    try { const page = await api(base, { method: 'POST', body: { title, body } }); await created(page.id); return true } catch (failure) { setError(failure.message); return false } finally { saving.current = false; setBusy(false) }
  }, [base, title, body, created, busy])
  useEffect(() => { onDirtyChange(title || body ? saveDraftNow : null); return () => onDirtyChange(null) }, [title, body, saveDraftNow, onDirtyChange])
  function submit(event) { event.preventDefault(); saveDraftNow() }
  return <form className="form wiki-pages-editor" onSubmit={submit}><h4>{label('Create page', '페이지 만들기', 'ページを作成')}</h4>
    <label>{label('Title', '제목', 'タイトル')}<input value={title} onChange={event => setTitle(event.target.value)} disabled={saving.current} required maxLength={200} /></label>
    <label>{label('Markdown content', 'Markdown 내용', 'Markdown の内容')}<textarea ref={editor} value={body} disabled={saving.current} onChange={event => { value.current = event.target.value; setBody(event.target.value) }} required rows={14} maxLength={30000} onPaste={event => { const file = Array.from(event.clipboardData.files).find(item => item.type.startsWith('image/')); if (file) { event.preventDefault(); if (!busy) upload(file) } }} onDragOver={event => { if (Array.from(event.dataTransfer.items).some(item => item.kind === 'file')) event.preventDefault() }} onDrop={event => { const incoming = Array.from(event.dataTransfer.files); if (incoming.length) event.preventDefault(); const file = incoming.find(item => item.type.startsWith('image/')); if (file && !busy) upload(file); else if (incoming.length && !file) setError(label('Choose an image file.', '이미지 파일을 선택하세요.', '画像ファイルを選択してください。')) }} /></label>
    <label>{label('Insert image', '이미지 삽입', '画像を挿入')}<input type="file" accept="image/png,image/jpeg,image/gif,image/webp" disabled={busy} onChange={event => { const file = event.target.files[0]; event.target.value = ''; upload(file) }} /></label>
    <details onToggle={event => { if (event.currentTarget.open && !files.length) chooseDocuments() }}><summary>{label('Insert existing document image', '기존 문서 이미지 삽입', '既存文書の画像を挿入')}</summary><label>{label('Document', '문서', '文書')}<select value={fileId} onChange={event => chooseDocument(event.target.value)}><option value="">{label('Choose a document', '문서 선택', '文書を選択')}</option>{files.map(file => <option key={file.id} value={file.id}>{file.title}</option>)}</select></label>{filesMore && <button type="button" className="button secondary" onClick={() => chooseDocuments(files.length)}>{label('Load more documents', '문서 더 보기', 'さらに文書を表示')}</button>}<label>{label('Image version', '이미지 버전', '画像のバージョン')}<select value={versionId} onChange={event => setVersionId(event.target.value)}><option value="">{label('Choose a version', '버전 선택', 'バージョンを選択')}</option>{versions.map(version => <option key={version.id} value={version.id}>{version.filename} · v{version.revision}</option>)}</select></label><button type="button" className="button secondary" disabled={!versionId || busy} onClick={insertExisting}>{label('Insert selected image', '선택한 이미지 삽입', '選択した画像を挿入')}</button></details>
    <details><summary>{label('Preview draft', '초안 미리보기', '下書きをプレビュー')}</summary><WikiMarkdown path={path} body={body} previews={previews} /></details>{error && <p className="error" role="alert">{error}</p>}<div className="form-actions"><button type="button" className="button secondary" disabled={busy} onClick={cancel}>{label('Cancel', '취소', 'キャンセル')}</button><button className="button primary" disabled={busy}>{label('Create draft', '초안 만들기', '下書きを作成')}</button></div>
  </form>
}

function PageDetail({ path, base, page, setPage, refresh, reload, isManager, userId, snapshot, setSnapshot, onEditing, onDirtyChange, requestLeave }) {
  const [mode, setMode] = useState('read')
  const [title, setTitle] = useState(page.draft?.title || '')
  const [body, setBody] = useState(page.draft?.body || '')
  const [visibility, setVisibility] = useState(!isManager && page.published?.visibility === 'everyone' ? 'members' : page.published?.visibility || 'members')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [history, setHistory] = useState(null)
  const [historyNext, setHistoryNext] = useState(null)
  const [copyStatus, setCopyStatus] = useState('')
  const [conflict, setConflict] = useState(null)
  const [files, setFiles] = useState([])
  const [filesMore, setFilesMore] = useState(false)
  const [fileId, setFileId] = useState('')
  const [versions, setVersions] = useState([])
  const [versionId, setVersionId] = useState('')
  const [previews, setPreviews] = useState({})
  const previewUrls = useRef([])
  const editor = useRef(null)
  const editorValue = useRef(body)
  const saving = useRef(false)
  useEffect(() => { onEditing(mode === 'edit'); return () => onEditing(false) }, [mode, onEditing])
  const canEdit = !!page.draft && (isManager || page.author_id === userId) && !page.archived_at
  const dirty = mode === 'edit' && !!page.draft && (title !== page.draft.title || body !== page.draft.body)
  useEffect(() => { editorValue.current = body }, [body])
  useEffect(() => () => { previewUrls.current.forEach(url => URL.revokeObjectURL(url)) }, [])
  const pagePath = base + '/' + page.id
  async function action(suffix, method, data) {
    setError(''); setBusy(true)
    try { await api(pagePath + suffix, { method, body: data }); await Promise.all([reload(), refresh()]); setHistory(null); setHistoryNext(null); return true }
    catch (failure) { setError(failure.message); return false } finally { setBusy(false) }
  }
  const saveDraftNow = useCallback(async () => {
    if (busy && !saving.current) { setError(label('Wait for the image upload to finish before saving.', '저장하기 전에 이미지 업로드가 끝날 때까지 기다려 주세요.', '保存する前に画像のアップロードが完了するまでお待ちください。')); return false }
    if (saving.current) return false
    if (conflict) { setError(label('Compare the drafts and choose how to continue before saving.', '저장하기 전에 초안을 비교하고 계속할 방법을 선택하세요.', '保存する前に下書きを比較し、続行方法を選んでください。')); return false }
    if (!title.trim() || !body.trim()) { setError(label('Enter a title and content before saving.', '저장하기 전에 제목과 내용을 입력하세요.', '保存する前にタイトルと内容を入力してください。')); return false }
    saving.current = true; setBusy(true); setError(''); setConflict(null)
    try {
      await api(pagePath, { method: 'PATCH', body: { title, body, expected_version: page.draft.edit_version } })
      await Promise.all([reload(), refresh()])
      previewUrls.current.forEach(url => URL.revokeObjectURL(url)); previewUrls.current = []; setPreviews({}); setMode('read')
      return true
    } catch (failure) {
      setError(failure.message)
      if (failure.status === 409) {
        try { const latest = await api(pagePath); if (latest.draft && !latest.archived_at) setConflict(latest) }
        catch { /* Keep the local draft available when the latest version cannot be read. */ }
      }
      return false
    } finally { saving.current = false; setBusy(false) }
  }, [title, body, pagePath, page.draft, reload, refresh, conflict, busy])
  useEffect(() => { onDirtyChange(dirty ? saveDraftNow : null); return () => onDirtyChange(null) }, [dirty, saveDraftNow, onDirtyChange])
  function save(event) { event.preventDefault(); saveDraftNow() }
  async function showHistory(before = null) {
    try { const result = await api(pagePath + '/revisions' + (before ? '?before=' + before : '')); setHistory(previous => before ? [...(previous || []), ...result.items] : result.items); setHistoryNext(result.next); setError('') } catch (failure) { setError(failure.message) }
  }
  async function showRevision(value) {
    requestLeave(async () => { try { const result = await api(pagePath + '/revisions/' + value); setMode('read'); setSnapshot(result); setError('') } catch (failure) { setError(failure.message) } })
  }
  function position() { return { start: editor.current?.selectionStart ?? body.length, end: editor.current?.selectionEnd ?? body.length, text: editorValue.current } }
  async function insertImage(input, selection = position(), previewFile = null) {
    setBusy(true); setError('')
    try {
      const response = await api(path + '/wiki/images' + (input instanceof FormData ? '' : '/from-document'), { method: 'POST', body: input })
      const url = new URL(response.url, window.location.origin), prefix = '/api' + path + '/wiki/images/'
      if (url.origin !== window.location.origin || !url.pathname.startsWith(prefix) || !/^\d+$/.test(url.pathname.slice(prefix.length)) || url.search || url.hash) throw new Error(label('Invalid image URL.', '이미지 주소가 올바르지 않습니다.', '画像 URL が無効です。'))
      if (previewFile) { const localUrl = URL.createObjectURL(previewFile); previewUrls.current.push(localUrl); setPreviews(previous => ({ ...previous, [url.pathname]: localUrl })) }
      const markdown = '![' + label('Image', '이미지', '画像') + '](' + url.pathname + ')'
      const current = editorValue.current, start = selection.text === current ? selection.start : editor.current?.selectionStart ?? current.length, end = selection.text === current ? selection.end : editor.current?.selectionEnd ?? current.length
      const value = current.slice(0, start) + markdown + current.slice(end)
      editorValue.current = value; setBody(value)
      requestAnimationFrame(() => { editor.current?.focus(); editor.current?.setSelectionRange(start + markdown.length, start + markdown.length) })
    } catch (failure) { setError(failure.message) } finally { setBusy(false) }
  }
  function uploadImage(file, selection) { if (!file) return; const data = new FormData(); data.append('file', file); insertImage(data, selection, file) }
  async function insertExistingImage() {
    const selectedVersion = versions.find(item => String(item.id) === versionId)
    if (!selectedVersion) return
    setBusy(true); setError('')
    try {
      const response = await fetch('/api' + path + '/documents/' + fileId + '/versions/' + versionId + '/download')
      if (!response.ok) throw new Error(label('Could not load the selected image.', '선택한 이미지를 불러오지 못했습니다.', '選択した画像を読み込めませんでした。'))
      const preview = new Blob([await response.arrayBuffer()], { type: selectedVersion.content_type })
      await insertImage({ document_id: Number(fileId), version_id: Number(versionId) }, position(), preview)
    } catch (failure) { setError(failure.message) } finally { setBusy(false) }
  }
  async function chooseDocuments(offset = 0) {
    try { const result = await api(path + '/documents?' + new URLSearchParams({ limit: '100', offset: String(offset) })); setFiles(previous => offset ? [...previous, ...result.documents] : result.documents); setFilesMore(result.has_more); setError('') } catch (failure) { setError(failure.message) }
  }
  async function chooseDocument(id) {
    setFileId(id); setVersions([]); setVersionId('')
    if (!id) return
    try { const doc = await api(path + '/documents/' + id); setVersions((doc.versions || []).filter(version => /^image\//.test(version.content_type))); setError('') } catch (failure) { setError(failure.message) }
  }
  const view = snapshot || page.published
  const historical = !!snapshot && snapshot.revision !== page.published?.revision
  const pageLink = view && new URL(path + '?wiki_page=' + page.id + (historical ? '&wiki_page_revision=' + view.revision : ''), window.location.origin).href
  async function copyLink() { try { await navigator.clipboard.writeText(pageLink); setCopyStatus('copied') } catch { setCopyStatus('manual') } }
  return <article className="wiki-pages-page">
    <div className="wiki-pages-heading"><h4>{view?.title || page.draft?.title}</h4><div>{view && mode === 'read' && <button type="button" className="button secondary" onClick={copyLink}>{historical ? label('Copy revision link', '버전 링크 복사', 'バージョンのリンクをコピー') : label('Copy page link', '페이지 링크 복사', 'ページのリンクをコピー')}</button>} {canEdit && <button type="button" className="button secondary" onClick={() => { if (mode === 'edit') requestLeave(() => { setError(''); setMode('read') }); else { setTitle(page.draft.title); setBody(page.draft.body); editorValue.current = page.draft.body; setConflict(null); setError(''); setSnapshot(null); setMode('edit') } }}>{mode === 'edit' ? label('Read', '읽기', '表示') : label('Edit draft', '초안 편집', '下書きを編集')}</button>}</div></div>
    {copyStatus === 'copied' && <p role="status">{label('Link copied.', '링크를 복사했습니다.', 'リンクをコピーしました。')}</p>}{copyStatus === 'manual' && <input aria-label={label('Page link', '페이지 링크', 'ページのリンク')} readOnly value={pageLink} onFocus={event => event.target.select()} />}
    {error && mode !== 'edit' && <p className="error" role="alert">{error}</p>}{page.archived_at && <p role="status">{label('Archived page', '보관된 페이지', 'アーカイブ済みページ')}</p>}
    {mode === 'read' && <>{view ? <><p className="muted">{label('Published version', '게시 버전', '公開版')} {view.revision} · {visibilityName(view.visibility)}{page.author_name && ' · ' + label('Author ', '작성자 ', '作成者 ') + page.author_name}{view.publisher_name && ' · ' + label('Published by ', '게시자 ', '公開者 ') + view.publisher_name}{view.published_at && ' · ' + formatTime(view.published_at)}{view.editor_name && ' · ' + label('Edited by ', '편집자 ', '編集者 ') + view.editor_name}{view.edited_at && ' · ' + formatTime(view.edited_at)}</p><WikiMarkdown path={path} body={view.body} /></> : <p>{label('This draft has not been published.', '아직 게시되지 않은 초안입니다.', 'この下書きはまだ公開されていません。')}</p>}{snapshot && <button type="button" className="button secondary" onClick={() => setSnapshot(null)}>{label('Current published page', '현재 게시 페이지', '現在の公開ページ')}</button>}</>}
    {view && mode === 'read' && !historical && !page.archived_at && <RelatedKnowledge path={path} kind="wiki" id={page.id} />}
    {canEdit && mode === 'edit' && <form className="form wiki-pages-editor" onSubmit={save}>
      <small>{label('Wiki page', '위키 페이지', 'Wiki ページ')} #{page.id} · {label('Draft edit version', '초안 수정 버전', '下書き編集バージョン')} {page.draft.edit_version}</small>
      {page.draft.editor_name && <p className="muted">{label('Last edited by ', '마지막 편집자 ', '最終編集者 ')}{page.draft.editor_name}{page.draft.edited_at && ' · ' + formatTime(page.draft.edited_at)}</p>}<label>{label('Title', '제목', 'タイトル')}<input value={title} onChange={event => setTitle(event.target.value)} disabled={saving.current} maxLength={200} required /></label><label>{label('Markdown content', 'Markdown 내용', 'Markdown の内容')}<textarea ref={editor} value={body} disabled={saving.current} onChange={event => { editorValue.current = event.target.value; setBody(event.target.value) }} rows={14} maxLength={30000} required onPaste={event => { const file = Array.from(event.clipboardData.files).find(item => item.type.startsWith('image/')); if (file) { event.preventDefault(); if (!busy) uploadImage(file) } }} onDragOver={event => { if (Array.from(event.dataTransfer.items).some(item => item.kind === 'file')) event.preventDefault() }} onDrop={event => { const incoming = Array.from(event.dataTransfer.files); if (incoming.length) event.preventDefault(); const file = incoming.find(item => item.type.startsWith('image/')); if (file && !busy) uploadImage(file); else if (incoming.length && !file) setError(label('Choose an image file.', '이미지 파일을 선택하세요.', '画像ファイルを選択してください。')) }} /></label>
      <label>{label('Insert image', '이미지 삽입', '画像を挿入')}<input type="file" accept="image/png,image/jpeg,image/gif,image/webp" disabled={busy} onChange={event => { const file = event.target.files[0]; event.target.value = ''; uploadImage(file) }} /></label>
      <details onToggle={event => { if (event.currentTarget.open && !files.length) chooseDocuments() }}><summary>{label('Insert existing document image', '기존 문서 이미지 삽입', '既存文書の画像を挿入')}</summary><label>{label('Document', '문서', '文書')}<select value={fileId} onChange={event => chooseDocument(event.target.value)}><option value="">{label('Choose a document', '문서 선택', '文書を選択')}</option>{files.map(file => <option key={file.id} value={file.id}>{file.title}</option>)}</select></label>{filesMore && <button type="button" className="button secondary" onClick={() => chooseDocuments(files.length)}>{label('Load more documents', '문서 더 보기', 'さらに文書を表示')}</button>}<label>{label('Image version', '이미지 버전', '画像のバージョン')}<select value={versionId} onChange={event => setVersionId(event.target.value)}><option value="">{label('Choose a version', '버전 선택', 'バージョンを選択')}</option>{versions.map(version => <option key={version.id} value={version.id}>{version.filename} · v{version.revision}</option>)}</select></label><button type="button" className="button secondary" disabled={!versionId || busy} onClick={insertExistingImage}>{label('Insert selected image', '선택한 이미지 삽입', '選択した画像を挿入')}</button></details>
      <details><summary>{label('Preview draft', '초안 미리보기', '下書きをプレビュー')}</summary><WikiMarkdown path={path} body={body} previews={previews} /></details>{error && <p className="error" role="alert">{error}</p>}{conflict && <section className="wiki-pages-conflict" aria-label={label('Compare conflicting drafts', '충돌한 초안 비교', '競合した下書きを比較')}><h5>{label('Compare your draft with the latest saved draft', '내 초안과 최신 저장 초안 비교', '自分の下書きと最新の保存済み下書きを比較')}</h5><div><section><strong>{label('Your unsaved draft', '저장하지 않은 내 초안', '保存していない自分の下書き')}</strong><p>{title}</p><pre>{body}</pre></section><section><strong>{label('Latest saved draft', '최신 저장 초안', '最新の保存済み下書き')}</strong><p>{conflict.draft.title}</p><pre>{conflict.draft.body}</pre></section></div><p>{label('Keep your text and use the latest version as a base, or replace your text with the latest draft. Nothing is saved until you choose Save draft.', '내 내용을 유지하고 최신 버전을 기준으로 삼거나, 최신 초안으로 내 내용을 바꾸세요. 초안 저장을 누르기 전에는 저장되지 않습니다.', '自分の内容を保持して最新版を基準にするか、最新の下書きで置き換えます。下書きを保存するまでは保存されません。')}</p><div className="form-actions"><button type="button" className="button secondary" onClick={() => { const resolved = resolveWikiConflict(conflict, 'keep', { title, body }); setPage(resolved.page); setTitle(resolved.title); setBody(resolved.body); editorValue.current = resolved.body; setConflict(null); setError('') }}>{label('Keep my draft and use latest as base', '내 초안을 유지하고 최신 버전을 기준으로 사용', '自分の下書きを保持して最新版を基準にする')}</button><button type="button" className="button secondary" onClick={() => { if (!window.confirm(label('Replace your unsaved draft with the latest saved draft?', '저장하지 않은 초안을 최신 저장 초안으로 바꿀까요?', '保存していない下書きを最新の保存済み下書きで置き換えますか？'))) return; const resolved = resolveWikiConflict(conflict, 'replace', { title, body }); setTitle(resolved.title); setBody(resolved.body); editorValue.current = resolved.body; setPage(resolved.page); setConflict(null); setError('') }}>{label('Replace with latest draft', '최신 초안으로 바꾸기', '最新の下書きで置き換える')}</button></div></section>}<div className="form-actions"><button type="submit" className="button primary" disabled={busy || !dirty || !!conflict}>{label('Save draft', '초안 저장', '下書きを保存')}</button></div></form>}
    {canEdit && <div className="wiki-pages-publish"><label>{label('Published audience', '게시 공개 대상', '公開対象')}<select value={visibility} onChange={event => setVisibility(event.target.value)}><option value="members">{visibilityName('members')}</option><option value="admin">{visibilityName('admin')}</option>{isManager && <option value="everyone">{visibilityName('everyone')}</option>}</select></label><button type="button" className="button primary" disabled={busy || dirty} onClick={() => { if (visibility !== 'everyone' || window.confirm(label('Publish this page to all signed-in users with project access?', '프로젝트에 접근할 수 있는 모든 로그인 사용자에게 이 페이지를 게시할까요?', 'プロジェクトにアクセスできるすべてのログインユーザーに公開しますか？'))) action('/publish', 'POST', { visibility, expected_version: page.draft.edit_version }) }}>{label('Publish saved draft', '저장한 초안 게시', '保存済みの下書きを公開')}</button>{dirty && <small>{label('Save your draft before publishing.', '게시하기 전에 초안을 저장하세요.', '公開する前に下書きを保存してください。')}</small>}</div>}
    {page.published && <details onToggle={event => { if (event.currentTarget.open && !history) showHistory() }}><summary>{label('Published history', '게시 이력', '公開履歴')}</summary><ul>{history?.map(item => <li key={item.revision}><button type="button" className="date-link" onClick={() => showRevision(item.revision)}>{item.title} · {label('Version', '버전', 'バージョン')} {item.revision}</button></li>)}</ul>{historyNext && <button type="button" className="button secondary" onClick={() => showHistory(historyNext)}>{label('Load more', '더 보기', 'さらに表示')}</button>}</details>}
    {isManager && page.draft && <button type="button" className="button secondary" disabled={busy || dirty} onClick={async () => { if (window.confirm(page.archived_at ? label('Restore this page?', '이 페이지를 복원할까요?', 'このページを復元しますか？') : label('Archive this page?', '이 페이지를 보관할까요?', 'このページをアーカイブしますか？'))) { if (await action(page.archived_at ? '/restore' : '/archive', 'POST', { expected_version: page.draft.edit_version })) setMode('read') } }}>{page.archived_at ? label('Restore', '복원', '復元') : label('Archive', '보관', 'アーカイブ')}</button>}
  </article>
}
