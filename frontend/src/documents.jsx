import React, { useCallback, useEffect, useRef, useState } from 'react'
import { api } from './api'
import { screenRows } from './task-screen'
import { KnowledgeSearch } from './knowledge-search'
import { WikiPages } from './wiki-pages'
import { SharedDocuments } from './shared-documents'
import './document-workspace.css'
import { storageSize, indexing, documentTarget, processingLabel, supportsExtraction } from './document-processing'
import { key, msg, audienceLabel, audienceOptions, confirmEveryone, usePolling } from './document-common'
import { MyDocumentAccess, DocumentDetail } from './document-detail'
import { WikiCitation, Wiki } from './document-wiki-view'

const documentFilters = () => ({
  ready: msg('Searchable', '본문 검색 가능', '本文検索可能'),
  pending: msg('Processing', '처리 중', '処理中'),
  failed: msg('Extraction failed', '본문 추출 실패', '本文抽出に失敗'),
  storage_only: msg('File storage only', '파일 보관만 가능', 'ファイル保管のみ'),
  recommendations: msg('Audience review', '공개 범위 검토', '公開範囲の確認'),
})

function DocumentStats({ stats, status, filterBy }) {
  return <div className="document-stats">
    {Object.entries({ '': msg('All', '전체', 'すべて'), ...documentFilters() }).map(([filter, label]) =>
      <button key={filter} type="button" aria-pressed={status === filter} onClick={() => filterBy(filter)}>
        <span>{label}</span><strong>{stats[filter || 'document_count']}</strong>
      </button>)}
  </div>
}

function DocumentRow({ item, active, select, isManager }) {
  const version = item.current_version
  const stored = version.processing_error === 'unsupported_format' || !supportsExtraction(version.filename)
  const state = stored ? 'stored' : version.processing_status
  const icon = { ready: '✓', failed: '!', stored: '↓' }[state] || '…'
  return <li>
    <button type="button" className="document-row" aria-current={active ? 'true' : undefined} onClick={select}>
      <span className="doc-state" data-state={state} aria-hidden="true">{icon}</span>
      <span>{item.title} <small className="muted">v{version.revision}</small></span>
      <small><span className="document-audience-badge">{audienceLabel(item.access_level)}</span> {processingLabel(version)}</small>
      {isManager && item.recommended_access_level && item.recommended_access_level !== item.access_level &&
        <small>{msg('AI recommendation', 'AI 권장', 'AI 推奨')} · {audienceLabel(item.recommended_access_level)}</small>}
    </button>
  </li>
}

const noDirtyChange = () => {}

const allowLeave = proceed => proceed()

export function Documents({ path, documentsEnabled, settingsOpen, tasks, initialDocumentId, initialRevision, initialPassage, wikiRevision, openTask, isManager, userId, publicIntake, onScreenDetails, isGuest, readOnly = false, initialPageId, initialPageRevision, onDirtyChange = noDirtyChange, requestLeave = allowLeave }) {
  const [documents, setDocuments] = useState([])
  const [moreDocuments, setMoreDocuments] = useState(false)
  const [selected, setSelected] = useState(initialDocumentId || null)
  const [citation, setCitation] = useState({ revision: initialRevision, passage: initialPassage })
  const [view, setView] = useState(initialPageId != null || (wikiRevision != null && !isGuest) ? 'wiki' : 'library')
  const [wikiTarget, setWikiTarget] = useState({ id: initialPageId, revision: initialPageRevision, key: 0 })
  const [status, setStatus] = useState('')
  const [aiEnabled, setAIEnabled] = useState(false)
  useEffect(() => {
    setAIEnabled(false)
    if (isGuest || settingsOpen) return
    const controller = new AbortController()
    api(path + '/capabilities', { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setAIEnabled(!!data.document_ai_enabled) })
      .catch(() => {})
    return () => controller.abort()
  }, [path, isGuest, settingsOpen])
  function openHit(next, hit, clear) {
    requestLeave(() => {
      if (next === 'library') {
        clearFilters(); setSelected(hit.document_id)
        setCitation({ revision: hit.revision, passage: hit.ordinal })
      } else {
        const overview = next === 'overview'
        setWikiTarget(prev => ({ id: overview ? null : hit.id, revision: overview ? null : hit.revision, key: prev.key + 1 }))
        setCitedWikiRevision(overview ? hit.revision : null)
      }
      setView(next === 'overview' ? 'wiki' : next); setNotice(''); setError(''); clear()
    })
  }
  function changeView(next) {
    if (next === view) return
    requestLeave(() => {
      setNotice(''); setError(''); setFileName(''); uploadKey.current = null
      if (next === 'wiki') {
        setCitedWikiRevision(null)
        setWikiTarget({ id: null, revision: null, key: 0 })
      }
      setView(next)
    })
  }
  const [citedWikiRevision, setCitedWikiRevision] = useState(wikiRevision)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [uploadRevision, setUploadRevision] = useState(0)
  const [busy, setBusy] = useState(false)
  const uploadKey = useRef(null)
  const [searchKey, setSearchKey] = useState(0)
  const [stats, setStats] = useState(null)
  const [loadingList, setLoadingList] = useState(true)
  const [statsError, setStatsError] = useState('')
  const [query, setQuery] = useState('')
  const [search, setSearch] = useState('')
  const dialog = useRef(null)
  const [uploadError, setUploadError] = useState('')
  function filterBy(next, text = query) {
    if (status === next && query === text) return
    setStatus(next); setQuery(text); setSelected(null); setCitation({})
    setDocuments([]); setMoreDocuments(false); setNotice('')
  }
  function clearFilters() {
    setSearch(''); setQuery(''); setStatus('')
  }
  const statsRequest = useRef(0)
  const refreshStats = useCallback(async () => {
    if (!isManager || view !== 'library') return
    const request = ++statsRequest.current
    try {
      const data = await api(path + '/documents/management')
      if (request === statsRequest.current) { setStats(data); setStatsError('') }
    } catch (failure) {
      if (request === statsRequest.current) { setStats(null); setStatsError(failure.message) }
    }
  }, [path, isManager, view])
  const listRequest = useRef(0)
  const listUrl = useCallback(offset => {
    const params = new URLSearchParams({ offset, limit: 100 })
    if (status) params.set('status', status)
    if (query) params.set('name', query)
    return path + '/documents?' + params
  }, [path, status, query])
  const load = useCallback(async (offset = 0) => {
    if (!offset) { setLoadingList(true); refreshStats() }
    const current = ++listRequest.current
    try {
      const data = await api(listUrl(offset))
      if (current !== listRequest.current) return
      setDocuments(previous => offset ? [...previous, ...data.documents] : data.documents)
      setMoreDocuments(data.has_more); setError('')
    } catch (failure) { if (current === listRequest.current) setError(failure.message) }
    finally { if (current === listRequest.current) setLoadingList(false) }
  }, [listUrl, refreshStats])
  useEffect(() => {
    if (isGuest || view !== 'library') return
    const refresh = () => load()
    refresh()
    window.addEventListener('taskline-change', refresh)
    return () => { listRequest.current++; statsRequest.current++; window.removeEventListener('taskline-change', refresh) }
  }, [load, isGuest, view])
  useEffect(() => { if (initialDocumentId) { setSelected(initialDocumentId); setCitation({ revision: initialRevision, passage: initialPassage }) } }, [initialDocumentId, initialRevision, initialPassage])
  const reportLibrary = useCallback(target => {
    onScreenDetails({
      ...target, search: query, document_status_filter: status || null,
      ...(documents.length || (!loadingList && !error) ? screenRows('document', documents) : {}),
      documents_has_more: moreDocuments,
    })
  }, [onScreenDetails, documents, moreDocuments, query, status, loadingList, error])
  useEffect(() => {
    if (!isGuest && view === 'library' && !selected) {
      reportLibrary({ view: 'documents', project_overview: false, ...documentTarget(null) })
    }
  }, [reportLibrary, view, selected, isGuest])
  const refreshIndex = useCallback(async signal => {
    const pages = new Set()
    // A finished job can enter the selected filter even when no visible row is pending.
    if (status && status !== 'pending') pages.add(0)
    documents.forEach((item, index) => {
      if (indexing(item.current_version)) pages.add(Math.floor(index / 100) * 100)
    })
    const updated = new Map()
    for (const offset of pages) {
      const data = await api(listUrl(offset), { signal })
      for (const item of data.documents) updated.set(item.id, item)
      // A removal or reordering may shift every later page. Rebuild the list once.
      const previousPage = documents.slice(offset, offset + 100)
      if (previousPage.length !== data.documents.length || previousPage.some((item, index) => item.id !== data.documents[index]?.id)) {
        if (!signal.aborted) await load()
        return
      }
    }
    if (signal.aborted) return
    if (updated.size) setDocuments(previous => previous.map(item => updated.get(item.id) || item))
    // Updating the last pending count stops polling and aborts the current signal.
    refreshStats()
  }, [documents, listUrl, load, refreshStats, status])
  usePolling(view === 'library' && !isGuest && ((isManager && !!stats?.pending) || documents.some(item => indexing(item.current_version))), refreshIndex)
  const [fileName, setFileName] = useState('')
  async function submit(event) {
    event.preventDefault()
    const form = event.currentTarget, body = new FormData(form)
    if (body.get('access_level') === 'everyone' && !confirmEveryone(publicIntake)) return
    if (!uploadKey.current) uploadKey.current = key()
    body.set('request_key', uploadKey.current)
    if (!body.get('title')) body.delete('title')
    if (!body.get('description')) body.delete('description')
    setBusy(true); setError(''); setUploadError(''); setNotice('')
    try {
      const created = await api(path + '/documents', { method: 'POST', body })
      if (form.isConnected) {
        dialog.current.close()
        clearFilters(); setSelected(created.current_version ? created.id : null)
        setCitation({})
        setDocuments(previous => created.current_version ? [created, ...previous.filter(item => item.id !== created.id)] : previous)
        setNotice(created.current_version ? msg('Document uploaded.', '문서를 업로드했습니다.', '文書をアップロードしました。')
          : msg('Uploaded for administrators only. Ask a project administrator to restore access.', '관리자 전용으로 업로드했습니다. 열람하려면 프로젝트 관리자에게 권한을 요청하세요.', '管理者限定でアップロードしました。閲覧するにはプロジェクト管理者に依頼してください。'))
      }
      setUploadRevision(value => value + 1)
      if (!status && !query) await load()
    }
    catch (failure) { if (form.isConnected) setUploadError(failure.message) }
    finally { setBusy(false) }
  }
  return <section className="documents-view">
    <header className="document-header">
      <div className="view-heading"><h2>{msg('Documents', '문서', '文書')}</h2></div>
      <nav className="view-tabs" aria-label={msg('Documents views', '문서 보기', '文書の表示')}><button type="button" aria-current={view === 'library' ? 'page' : undefined} onClick={() => changeView('library')}>{msg('Library', '문서함', '文書ライブラリ')}</button><button type="button" aria-current={view === 'wiki' ? 'page' : undefined} onClick={() => changeView('wiki')}>{msg('Wiki', '위키', 'Wiki')}</button>
      </nav>
      <KnowledgeSearch key={searchKey} path={path} isGuest={isGuest}
        onPassage={(hit, clear) => openHit('library', hit, clear)}
        onWiki={(hit, clear) => openHit('wiki', hit, clear)}
        onOverview={(hit, clear) => openHit('overview', hit, clear)} />
    </header>
    {view === 'library' && error && <p className="error" role="alert">{error}</p>}{view === 'library' && notice && <p role="status">{notice}</p>}
    {view === 'wiki' && <WikiPages path={path} hasOverviewCitation={citedWikiRevision != null}
      clearOverviewCitation={() => setCitedWikiRevision(null)}
      renderOverview={refresh => citedWikiRevision != null ? <>
        <WikiCitation path={path} revision={citedWikiRevision} />
        <button className="button secondary" onClick={() => setCitedWikiRevision(null)}>{msg('Open current overview', '현재 개요 열기', '現在の概要を開く')}</button>
      </> : <Wiki path={path} documentsEnabled={documentsEnabled} settingsOpen={settingsOpen} isManager={isManager}
        onOverviewChange={refresh} onDirtyChange={onDirtyChange} openCitation={citation => openHit('library', citation, () => {})} />}
      isManager={isManager} userId={userId} isGuest={isGuest} readOnly={readOnly}
      key={wikiTarget.key} initialPageId={wikiTarget.id} initialRevision={wikiTarget.revision} onScreenDetails={onScreenDetails} onDirtyChange={onDirtyChange} requestLeave={requestLeave} />}
    {view === 'library' && isGuest && <SharedDocuments path={path} key={[selected, citation.revision, citation.passage].join('/')} initialDocumentId={selected}
      initialRevision={citation.revision} initialPassage={citation.passage} onScreenDetails={onScreenDetails} />}
    {view === 'library' && !isGuest && <>
    <div className="wiki-pages-heading library-toolbar">
      <div className="doc-inline">
        {isManager && stats && <span className="muted">{msg('Retained versions', '보관 중인 버전', '保存中のバージョン')} {stats.version_count} · {storageSize(stats.storage_bytes)}</span>}
        {isManager && <button className="date-link" onClick={() => load()}>{msg('Refresh', '새로고침', '更新')}</button>}
      </div>
      {!readOnly && <button className="button primary upload-trigger" onClick={() => dialog.current.showModal()}>{msg('Upload document', '문서 업로드', '文書をアップロード')}</button>}
    </div>
    {isManager && statsError && <p role="alert" className="error">{statsError}</p>}
    {isManager && stats && <DocumentStats stats={stats} status={status} filterBy={filterBy} />}
    {!readOnly && <dialog ref={dialog} className="knowledge-create upload-dialog" aria-labelledby="upload-heading"
      onCancel={event => { if (busy) event.preventDefault() }}
      onClose={event => { event.currentTarget.querySelector('form').reset(); setUploadError(''); setFileName(''); uploadKey.current = null }}>
      <h3 id="upload-heading">{msg('Upload document', '문서 업로드', '文書をアップロード')}</h3>
      <form className="form document-upload" onSubmit={submit} onChange={() => { uploadKey.current = null }}>
        <label>{msg('Title (optional)', '제목 (선택)', 'タイトル（任意）')}<input name="title" maxLength={120} /></label>
        <label>{msg('File', '파일', 'ファイル')}<input type="file" name="file" required onChange={event => setFileName(event.target.files[0]?.name || '')} /></label>
        <label>{msg('Audience', '공개 대상', '公開対象')}<select name="access_level" defaultValue="developer">{audienceOptions(isManager)}</select></label>
        {!isManager && <p className="muted">{msg('Only project administrators can select everyone. Authors can later narrow, but not broaden, the audience.', '전체 공개는 프로젝트 관리자만 선택할 수 있습니다. 작성자는 이후 공개 범위를 좁힐 수 있지만 넓힐 수는 없습니다.', '全員への公開はプロジェクト管理者のみ選択できます。作成者は後から公開範囲を狭められますが、広げることはできません。')}</p>}
        <p className="muted" role="status">{fileName && !supportsExtraction(fileName) ? msg('This file can be stored and downloaded. Its content cannot be searched.', '파일을 저장하고 내려받을 수 있습니다. 이 형식은 본문 검색을 지원하지 않습니다.', '保存やダウンロードは可能ですが、この形式の本文は検索できません。') : msg('Files must be nonempty and at most 10 MiB. Text extraction supports PDF, DOCX, Markdown and text files.', '파일은 비어 있지 않아야 하며 최대 10 MiB입니다. PDF, DOCX, Markdown, 텍스트 파일의 본문 추출을 지원합니다.', 'ファイルは空でないことが必要で、最大 10 MiB です。PDF、DOCX、Markdown、テキストファイルから本文を抽出できます。')}</p>
        {uploadError && <p className="error" role="alert">{uploadError}</p>}
        <div className="form-actions">
          <button type="button" className="button secondary" disabled={busy} onClick={() => dialog.current.close()}>{msg('Cancel', '취소', 'キャンセル')}</button>
          <button className="button primary" disabled={busy}>{msg('Upload', '업로드', 'アップロード')}</button>
        </div>
      </form>
    </dialog>}
    {!readOnly && <MyDocumentAccess path={path} isManager={isManager} publicIntake={publicIntake} refreshLibrary={load} uploadRevision={uploadRevision} onAudienceSaved={() => { setSearchKey(value => value + 1); setSelected(null); setCitation({}) }} />}
    <div className="document-layout"><section className="document-library"><h3>{msg('Project documents', '프로젝트 문서', 'プロジェクト文書')}</h3>
      <form className="library-search" onSubmit={event => { event.preventDefault(); filterBy(status, search.trim()) }}>
        <input type="search" maxLength={120} value={search} onChange={event => { setSearch(event.target.value); if (!event.target.value) filterBy(status, '') }}
          aria-label={msg('Title or filename', '제목 또는 파일명', 'タイトルまたはファイル名')} placeholder={msg('Title or filename', '제목 또는 파일명', 'タイトルまたはファイル名')} />
        <button className="button secondary">{msg('Search', '검색', '検索')}</button>
      </form>
      {!isManager && <select className="document-status-filter" aria-label={msg('Document status', '문서 상태', '文書の状態')} value={status} onChange={e => filterBy(e.target.value)}>
        <option value="">{msg('All statuses', '모든 상태', 'すべての状態')}</option>
        {Object.entries(documentFilters()).filter(([value]) => isManager || value !== 'recommendations').map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select>}
      {status === 'recommendations' && <p className="muted">{msg('Review suggested audiences before changing access.', '권장 사항을 검토한 후 공개 범위를 변경하세요.', '推奨内容を確認してから公開範囲を変更してください。')}</p>}
      {loadingList && !documents.length && <p role="status">{msg('Loading documents…', '문서를 불러오는 중입니다…', '文書を読み込み中…')}</p>}
      {!loadingList && !error && !documents.length && <p>{status || query ? msg('No matching documents.', '해당하는 문서가 없습니다.', '該当する文書がありません。') : msg('No documents yet.', '아직 문서가 없습니다.', '文書はまだありません。')}</p>}
      <ul>{documents.map(item => <DocumentRow key={item.id} item={item} isManager={isManager} active={item.id === selected}
        select={() => { setSelected(item.id); setCitation({}) }} />)}</ul>
      {moreDocuments && <button className="button secondary" onClick={() => load(documents.length)}>{msg('Load more', '더 보기', 'さらに表示')}</button>}</section>
      {!selected && <section className="document-placeholder">{msg('Select a document to see its contents and versions.', '문서를 선택하면 내용과 버전을 확인할 수 있습니다.', '文書を選択すると内容とバージョンが表示されます。')}</section>}
      {selected && <DocumentDetail aiEnabled={aiEnabled} setCitation={setCitation} readOnly={readOnly} key={selected} path={path} id={selected} tasks={tasks} refreshList={load} onArchive={() => { setSearchKey(value => value + 1); setSelected(null); setCitation({}); load() }} onRestricted={() => { setSearchKey(value => value + 1); setSelected(null); setCitation({}); load(); setNotice(msg('Audience saved. Only a project administrator can restore your access.', '공개 대상을 저장했습니다. 프로젝트 관리자만 접근을 복원할 수 있습니다.', '公開対象を保存しました。アクセスの復元はプロジェクト管理者のみ可能です。')) }} initialDoc={documents.find(item => item.id === selected && item.versions)} onScreenDetails={reportLibrary} openTask={openTask} isManager={isManager} userId={userId} publicIntake={publicIntake} revision={citation.revision} passage={citation.passage} />}</div>
    </>}

  </section>
}
