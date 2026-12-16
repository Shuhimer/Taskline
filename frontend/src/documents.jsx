import React, { useCallback, useEffect, useRef, useState } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { generationHint, useProjectAI } from './project-ai'
import { api } from './api'
import { KnowledgeSearch } from './knowledge-search'
import { t } from './i18n'
import { WikiPages } from './wiki-pages'
import { SharedDocuments } from './shared-documents'
import { DocumentReader } from './document-reader'
import { RelatedKnowledge } from './knowledge-links'
import { DocumentActions } from './document-actions'
import './document-workspace.css'
import { storageSize, indexing, documentTarget, selectedDocumentTarget, refreshGeneration, processingLabel, retryable, supportsExtraction } from './document-processing'

const key = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('')
const msg = (en, ko, ja) => t(en, ko, ja)
const audienceLabel = value => ({ everyone: msg('Everyone with project access', '프로젝트 접근 사용자 모두', 'プロジェクトにアクセスできる全員'), developer: msg('Project members', '프로젝트 멤버', 'プロジェクトメンバー'), admin: msg('Project administrators', '프로젝트 관리자', 'プロジェクト管理者') })[value] || value
const audienceRank = { everyone: 0, developer: 1, admin: 2 }
const audienceOptions = (isManager, current = 'developer') => ['everyone', 'developer', 'admin'].map(value => {
  const disabled = !isManager && (value === 'everyone' || audienceRank[value] < audienceRank[current])
  return <option key={value} value={value} disabled={disabled}>{audienceLabel(value)}</option>
})
function confirmEveryone(publicIntake) {
  return window.confirm(publicIntake
    ? msg('Everyone with project access, including signed-in public-intake guests, can see the current version. Continue?', '프로젝트에 접근할 수 있는 모든 사용자와 공개 접수 방문자가 현재 버전을 볼 수 있습니다. 계속할까요?', 'プロジェクトにアクセスできる全員と公開受付のログイン済みゲストが現在の版を閲覧できます。続行しますか？')
    : msg('Everyone with project access can see the current version. If public intake is enabled, signed-in guests can see it too. Continue?', '프로젝트에 접근할 수 있는 모든 사용자가 현재 버전을 볼 수 있습니다. 공개 접수를 켜면 로그인한 방문자도 볼 수 있습니다. 계속할까요?', 'プロジェクトにアクセスできる全員が現在の版を閲覧できます。公開受付を有効にするとログイン済みゲストも閲覧できます。続行しますか？'))
}
const statusLabel = status => ({ pending: msg('Pending', '대기 중', '待機中'), running: msg('Running', '실행 중', '実行中'), done: msg('Complete', '완료', '完了'), queued: msg('Queued', '대기 중', '待機中'), processing: msg('Processing', '처리 중', '処理中'), ready: msg('Ready', '준비됨', '準備完了'), failed: msg('Failed', '실패', '失敗') })[status] || status
const processingError = code => ({
  no_text: msg('No text could be extracted; a scan may need OCR.', '텍스트를 추출할 수 없습니다. 스캔 문서는 OCR이 필요할 수 있습니다.', 'テキストを抽出できません。スキャン文書には OCR が必要な場合があります。'),
  unsupported_format: msg('This file format is not supported for extraction.', '이 파일 형식은 본문 추출을 지원하지 않습니다.', 'このファイル形式のテキスト抽出には対応していません。'),
  invalid_document: msg('The document could not be read.', '문서를 읽을 수 없습니다.', '文書を読み取れませんでした。'),
  extraction_limit: msg('The document exceeded extraction limits.', '문서가 추출 제한을 초과했습니다.', '文書が抽出の上限を超えました。'),
  storage_unavailable: msg('Document storage is unavailable.', '문서 저장소를 사용할 수 없습니다.', '文書ストレージを利用できません。'),
  integrity_error: msg('The stored document failed its integrity check.', '저장된 문서의 무결성 검사에 실패했습니다.', '保存文書の整合性チェックに失敗しました。'),
  superseded: msg('A newer version replaced this one.', '새 버전으로 대체되었습니다.', '新しいバージョンに置き換えられました。'),
  processing_interrupted: msg('Processing was interrupted; retry.', '처리가 중단되었습니다. 다시 시도하세요.', '処理が中断されました。再試行してください。'),
})[code] || msg('Processing could not be completed.', '처리를 완료하지 못했습니다.', '処理を完了できませんでした。')

function usePolling(enabled, refresh) {
  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    const { signal } = controller
    async function poll() {
      try { await refresh(signal) }
      catch { /* Retry transient failures without dismissing the current form. */ }
      if (!signal.aborted) timer = setTimeout(poll, 3000)
    }
    let timer = setTimeout(poll, 3000)
    return () => { clearTimeout(timer); controller.abort() }
  }, [enabled, refresh])
}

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
  useEffect(() => {
    if (!isGuest && view === 'library' && !selected) {
      onScreenDetails({ view: 'documents', project_overview: false, ...documentTarget(null) })
    }
  }, [onScreenDetails, view, selected, isGuest])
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
    <div className="view-heading"><h2>{msg('Documents', '문서', '文書')}</h2></div>
    <KnowledgeSearch key={searchKey} path={path} isGuest={isGuest}
      onPassage={(hit, clear) => openHit('library', hit, clear)}
      onWiki={(hit, clear) => openHit('wiki', hit, clear)}
      onOverview={(hit, clear) => openHit('overview', hit, clear)} />
    <nav className="view-tabs" aria-label={msg('Documents views', '문서 보기', '文書の表示')}><button type="button" aria-current={view === 'library' ? 'page' : undefined} onClick={() => changeView('library')}>{msg('Library', '문서함', '文書ライブラリ')}</button><button type="button" aria-current={view === 'wiki' ? 'page' : undefined} onClick={() => changeView('wiki')}>{msg('Wiki', '위키', 'Wiki')}</button>
    </nav>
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
      {selected && <DocumentDetail aiEnabled={aiEnabled} setCitation={setCitation} readOnly={readOnly} key={selected} path={path} id={selected} tasks={tasks} refreshList={load} onArchive={() => { setSearchKey(value => value + 1); setSelected(null); setCitation({}); load() }} onRestricted={() => { setSearchKey(value => value + 1); setSelected(null); setCitation({}); load(); setNotice(msg('Audience saved. Only a project administrator can restore your access.', '공개 대상을 저장했습니다. 프로젝트 관리자만 접근을 복원할 수 있습니다.', '公開対象を保存しました。アクセスの復元はプロジェクト管理者のみ可能です。')) }} initialDoc={documents.find(item => item.id === selected && item.versions)} onScreenDetails={onScreenDetails} openTask={openTask} isManager={isManager} userId={userId} publicIntake={publicIntake} revision={citation.revision} passage={citation.passage} />}</div>
    </>}

  </section>
}

function MyDocumentAccess({ path, isManager, publicIntake, refreshLibrary, uploadRevision, onAudienceSaved }) {
  const [items, setItems] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [hasMore, setHasMore] = useState(false)
  async function load(offset = 0) { try { const result = await api(path + '/documents/my-access-settings?' + new URLSearchParams({ offset, limit: 100 })); setItems(previous => offset ? [...(previous || []), ...result.documents] : result.documents); setHasMore(result.has_more); setError('') } catch (failure) { setError(failure.message) } }
  useEffect(() => { if (items !== null) load() }, [uploadRevision])
  async function save(event, item) {
    event.preventDefault()
    const level = new FormData(event.currentTarget).get('access_level')
    if (!level) return
    if (level === 'everyone' && level !== item.access_level && !confirmEveryone(publicIntake)) return
    setBusy(true); setError(''); setNotice('')
    try { await api(path + '/documents/' + item.id, { method: 'PATCH', body: { access_level: level } }); onAudienceSaved(); await Promise.all([load(), refreshLibrary()]); setNotice(msg('Audience saved.', '공개 대상을 저장했습니다.', '公開対象を保存しました。')) }
    catch (failure) { setError(failure.message) } finally { setBusy(false) }
  }
  return <details className="my-document-access" onToggle={event => { if (event.currentTarget.open && items === null) load() }}><summary>{msg('My document access', '내 문서 접근 설정', '自分の文書アクセス設定')}</summary><p className="muted">{msg('Review your uploads. Only project administrators can broaden the audience. AI recommendations are advisory and never change access.', '내가 올린 문서의 공개 대상을 확인합니다. 프로젝트 관리자만 공개 범위를 넓힐 수 있습니다. AI 권장은 참고용이며 접근 권한을 자동으로 변경하지 않습니다.', 'アップロードした文書の公開範囲を確認します。公開範囲を広げられるのはプロジェクト管理者のみです。AI の推奨は参考情報であり、アクセス権を自動変更しません。')}</p>
    <button type="button" className="date-link" disabled={busy} onClick={() => load()}>{msg('Refresh recommendations', '권장 사항 새로고침', '推奨を更新')}</button>{items?.map(item => <form className="form" key={item.id + ':' + item.access_level} onSubmit={event => save(event, item)}><strong>{item.title}</strong>{item.recommended_access_level && <p>{msg('AI recommendation:', 'AI 권장 공개 대상:', 'AI の推奨公開対象:')} {audienceLabel(item.recommended_access_level)}</p>}<label>{msg('Audience', '공개 대상', '公開対象')}<select name="access_level" disabled={!isManager && item.access_level === 'admin'} defaultValue={item.access_level}>{audienceOptions(isManager, item.access_level)}</select></label><button className="button secondary" disabled={busy || (!isManager && item.access_level === 'admin')}>{msg('Save audience', '공개 대상 저장', '公開対象を保存')}</button></form>)}
    {hasMore && <button type="button" className="button secondary" disabled={busy} onClick={() => load(items.length)}>{msg('Load more', '더 보기', 'さらに表示')}</button>}
    {items && !items.length && <p>{msg('No documents uploaded by you.', '내가 올린 문서가 없습니다.', '自分がアップロードした文書はありません。')}</p>}{notice && <p role="status">{notice}</p>}{error && <p className="error" role="alert">{error}</p>}</details>
}

function DocumentDetail({ aiEnabled, setCitation, readOnly = false, path, id, tasks, refreshList, onArchive, onRestricted, initialDoc, onScreenDetails, openTask, isManager, userId, publicIntake, revision, passage }) {
  const [doc, setDoc] = useState(initialDoc)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [taskId, setTaskId] = useState('')
  const uploadKey = useRef(null)
  const base = path + '/documents/' + id
  const requestId = useRef(0)
  const target = selectedDocumentTarget(id, doc, revision, passage)
  const activeRevision = target.document_revision
  const load = useCallback(async () => {
    const request = ++requestId.current
    try {
      const result = await api(base)
      if (request === requestId.current) { setDoc(result); setError('') }
    } catch (failure) {
      if (request === requestId.current) { setDoc(null); setError(failure.message) }
    }
  }, [base])
  useEffect(() => {
    load()
    const refresh = () => load()
    window.addEventListener('taskline-change', refresh)
    return () => {
      requestId.current++
      window.removeEventListener('taskline-change', refresh)
    }
  }, [base, load])
  const refreshProcessing = useCallback(async signal => {
    let latest
    try { latest = await api(base, { signal }) }
    catch (failure) {
      if (!signal.aborted && [403, 404].includes(failure.status)) {
        setDoc(null); setError(failure.message)
      }
      return
    }
    if (signal.aborted) return
    setDoc(previous => {
      if (!previous || latest.current_version_id !== previous.current_version_id) return latest
      // Avoid remounting metadata and audience forms when the worker updates timestamps.
      return { ...previous, versions: latest.versions, current_version: latest.current_version,
        recommended_access_level: latest.recommended_access_level }
    })
  }, [base])
  usePolling(!busy && indexing(doc?.current_version), refreshProcessing)
  useEffect(() => {
    onScreenDetails({ view: 'documents', project_overview: false, ...selectedDocumentTarget(id, doc, revision, passage) })
  }, [id, doc, revision, passage, onScreenDetails])
  async function mutate(endpoint, method, body) {
    setBusy(true); setError('')
    try {
      await api(base + endpoint, { method, body })
      if (endpoint.startsWith('/tasks/')) window.dispatchEvent(new Event('taskline-change'))
      else await Promise.all([load(), refreshList()])
      return true
    }
    catch (failure) { setError(failure.message); return false }
    finally { setBusy(false) }
  }
  async function uploadVersion(event) {
    event.preventDefault(); const form = event.currentTarget, body = new FormData(form)
    if (!uploadKey.current) uploadKey.current = key()
    body.set('request_key', uploadKey.current); body.set('expected_current_version', doc.current_version_id)
    if (await mutate('/versions', 'POST', body)) { form.reset(); uploadKey.current = null; setCitation({}) }
  }
  async function changeAudience(event) {
    event.preventDefault()
    const level = new FormData(event.currentTarget).get('access_level')
    if (!level || (level === doc.access_level && !doc.shared_version_id)) return
    if (level === 'everyone' && level !== doc.access_level && !confirmEveryone(publicIntake)) return
    setBusy(true); setError('')
    try {
      await api(base, { method: 'PATCH', body: { access_level: level } })
      if (level === 'admin' && !isManager) onRestricted()
      else await Promise.all([load(), refreshList()])
    } catch (failure) { setError(failure.message) }
    finally { setBusy(false) }
  }
  if (!doc) return <section className="document-detail">{error ? <p className="error" role="alert">{error}</p> : <p>{msg('Loading document…', '문서를 불러오는 중입니다…', '文書を読み込み中…')}</p>}</section>
  return <section className="document-detail"><h3>{doc.title}</h3>{doc.description && <p>{doc.description}</p>}
    <p>{msg('Audience:', '공개 대상:', '公開対象:')} <span className="document-audience-badge">{audienceLabel(doc.access_level)}</span></p>
    {isManager && doc.current_version?.processing_status === 'failed' && doc.current_version.processing_error !== 'unsupported_format' &&
      <div className="doc-inline processing-failure" role="status">
        {processingError(doc.current_version.processing_error)}
        {retryable(doc.current_version) && <button className="button secondary" disabled={busy} onClick={() => mutate('/versions/' + doc.current_version.id + '/retry', 'POST')}>{msg('Retry processing', '처리 재시도', '処理を再試行')}</button>}
      </div>}
    <DocumentReader path={path} doc={doc} revision={revision} passage={passage} setCitation={setCitation} />
    {activeRevision != null && <DocumentActions key={doc.id + ':' + activeRevision} path={path} doc={doc} revision={activeRevision} readOnly={readOnly} aiEnabled={aiEnabled} />}
    {doc.recommended_access_level && <p>{msg('AI recommendation:', 'AI 권장 공개 대상:', 'AI の推奨公開対象:')} {audienceLabel(doc.recommended_access_level)}. {msg('A recommendation does not change access.', '권장 사항은 접근 권한을 변경하지 않습니다.', '推奨はアクセス権を変更しません。')}</p>}
    {!readOnly && (isManager || doc.created_by === userId) && <button type="button" className="date-link" disabled={busy} onClick={load}>{msg('Refresh recommendation', '권장 사항 새로고침', '推奨を更新')}</button>}
    {isManager && doc.shared_version_id === doc.current_version_id && <p className="muted">{msg('An older one-version guest share is active. Save an audience to replace it.', '이전 방식의 단일 버전 방문자 공유가 활성화되어 있습니다. 공개 대상을 저장하면 해당 공유가 해제됩니다.', '従来の1バージョンのみのゲスト共有が有効です。公開対象を保存するとこの共有は解除されます。')}</p>}
    {isManager && publicIntake && doc.access_level === 'developer' && <PinnedShare path={path} doc={doc} onChanged={load} />}
    {!readOnly && (isManager || doc.created_by === userId) && <form className="form" key={'audience:' + doc.id + ':' + doc.access_level + ':' + doc.shared_version_id} onSubmit={changeAudience}><label>{msg('Change audience', '공개 대상 변경', '公開対象を変更')}<select name="access_level" defaultValue={doc.access_level}>{audienceOptions(isManager, doc.access_level)}</select></label><p className="muted">{msg('Everyone includes signed-in guests when public intake is enabled and remains selected for new versions. Saving an audience replaces any older one-version guest share. If you are not an administrator, choosing administrators only removes your access. Only an administrator can restore it.', '전체 공개에는 공개 접수가 켜진 경우 로그인한 방문자가 포함되며 새 버전에도 유지됩니다. 공개 대상을 저장하면 이전의 단일 버전 방문자 공유는 해제됩니다. 관리자가 아닌 작성자가 관리자 전용을 선택하면 파일을 볼 수 없습니다. 관리자만 접근을 복원할 수 있습니다.', '全員には公開受付が有効な場合のログイン済みゲストも含まれ、新しい版にも適用されます。公開対象の保存は従来の1版のみの共有を解除します。管理者以外の作成者が管理者限定を選ぶとファイルは読めなくなります。アクセスを復元できるのは管理者のみです。')}</p><button className="button secondary" disabled={busy}>{msg('Save audience', '공개 대상 저장', '公開対象を保存')}</button></form>}
    {isManager && <form className="form" key={doc.id + ':' + doc.updated_at} onSubmit={e => { e.preventDefault(); const values = new FormData(e.currentTarget), changes = {}; if (values.get('title') !== doc.title) changes.title = values.get('title'); if (values.get('description') !== (doc.description || '')) changes.description = values.get('description'); if (Object.keys(changes).length) mutate('', 'PATCH', changes) }}><label>{msg('Title', '제목', 'タイトル')}<input name="title" defaultValue={doc.title} required maxLength={120} /></label><label>{msg('Description', '설명', '説明')}<textarea name="description" defaultValue={doc.description || ''} maxLength={2000} rows={3} /></label><button className="button secondary" disabled={busy}>{msg('Save document details', '문서 정보 저장', '文書情報を保存')}</button></form>}
    <h4>{msg('Versions', '버전', 'バージョン')}</h4><ul>{(doc.versions || []).map(version => <li key={version.id}><a href={'/api' + base + '/versions/' + version.id + '/download'} download>{version.filename}</a> · {msg('Version', '버전', 'バージョン')} {version.revision} · {processingLabel(version)}{version.processing_error && <p className="muted">{processingError(version.processing_error)}</p>}{!isManager && !readOnly && retryable(version) && version.id === doc.current_version_id && <button className="date-link" disabled={busy} onClick={() => mutate('/versions/' + version.id + '/retry', 'POST')}>{msg('Retry processing', '처리 재시도', '処理を再試行')}</button>}</li>)}</ul>
    {!readOnly && (isManager || doc.access_level !== 'everyone') && <form className="form" onSubmit={uploadVersion} onChange={() => { uploadKey.current = null }}><label>{msg('Upload new version', '새 버전 업로드', '新しいバージョンをアップロード')}<input name="file" type="file" required /></label><p className="muted">{msg('The latest three versions, including the current version, are retained. Uploading another version removes the oldest; links and citations to removed versions become unavailable.', '현재 버전을 포함한 최신 3개 버전이 보존됩니다. 새 버전을 올리면 가장 오래된 버전이 삭제되며, 삭제된 버전의 링크와 인용은 사용할 수 없습니다.', '現在の版を含む最新3バージョンが保持されます。新しい版をアップロードすると最も古い版は削除され、その版へのリンクと引用は利用できなくなります。')}</p><button className="button secondary" disabled={busy}>{msg('Upload version', '버전 업로드', 'バージョンをアップロード')}</button></form>}
    <h4>{msg('Linked tasks', '연결된 태스크', '関連タスク')}</h4><ul>{(doc.task_ids || []).map(task => <li key={task}><button className="date-link" onClick={() => openTask(task)}>{tasks.find(item => item.id === task)?.title || '#' + task}</button> {!readOnly && <button className="date-link" disabled={busy} onClick={() => mutate('/tasks/' + task, 'DELETE')}>{msg('Unlink', '연결 해제', '関連を解除')}</button>}</li>)}</ul>
    {!readOnly && <form className="form" onSubmit={e => { e.preventDefault(); if (taskId) mutate('/tasks/' + taskId, 'PUT').then(ok => { if (ok) setTaskId('') }) }}><label>{msg('Link task', '태스크 연결', 'タスクを関連付け')}<select value={taskId} onChange={e => setTaskId(e.target.value)} required><option value="">{msg('Choose a task', '태스크 선택', 'タスクを選択')}</option>{tasks.filter(task => !(doc.task_ids || []).includes(task.id)).map(task => <option value={task.id} key={task.id}>{task.title}</option>)}</select></label><button className="button secondary" disabled={busy || !taskId}>{msg('Link', '연결', '関連付け')}</button></form>}
    {isManager && <button className="button secondary" disabled={busy} onClick={async () => { if (!window.confirm(msg('Archive this document?', '이 문서를 보관 처리할까요?', 'この文書をアーカイブしますか？'))) return; setBusy(true); setError(''); try { await api(base, { method: 'DELETE' }); onArchive() } catch (failure) { setError(failure.message); setBusy(false) } }}>{msg('Archive document', '문서 보관', '文書をアーカイブ')}</button>}{error && <p className="error" role="alert">{error}</p>}
  </section>
}

function PinnedShare({ path, doc, onChanged }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const shared = doc.shared_version_id === doc.current_version_id
  async function toggle() {
    setBusy(true); setError('')
    try { await api(path + '/documents/' + doc.id + '/share', shared ? { method: 'DELETE' } : { method: 'PUT', body: { version_id: doc.current_version_id } }); await onChanged() }
    catch (failure) { setError(failure.message) } finally { setBusy(false) }
  }
  return <div><p className="muted">{msg('Optional guest sharing applies to this version only and ends when a new version is uploaded.', '선택적 방문자 공유는 이 버전에만 적용되며 새 버전을 올리면 종료됩니다.', '任意のゲスト共有はこの版のみを対象とし、新版のアップロードで終了します。')}</p><button type="button" className="button secondary" disabled={busy} onClick={toggle}>{shared ? msg('Stop sharing this version', '이 버전 공유 해제', 'この版の共有を解除') : msg('Share this version with guests', '이 버전만 방문자에게 공유', 'この版のみゲストに共有')}</button>{error && <p className="error" role="alert">{error}</p>}</div>
}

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

function WikiCitation({ path, revision }) {
  const [page, setPage] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    if (!/^\d+$/.test(String(revision)) || !Number.isSafeInteger(Number(revision)) || Number(revision) < 1) { setError(msg('Invalid wiki citation.', '올바르지 않은 위키 인용입니다.', '無効な Wiki の引用です。')); return }
    const projectId = path.split('/').at(-1)
    api(path + '/wiki/published/' + projectId).then(result => {
      if (!live) return
      if (result.revision !== Number(revision)) setError(msg('This wiki citation is no longer current.', '이 위키 인용은 더 이상 최신 버전이 아닙니다.', 'この Wiki の引用は最新ではありません。'))
      else setPage(result)
    }).catch(failure => { if (live) setError(failure.message) })
    return () => { live = false }
  }, [path, revision])
  return <section className="document-wiki"><h3>{msg('Cited wiki', '인용된 위키', '引用された Wiki')}</h3>{error && <p className="error" role="alert">{error}</p>}{page && <><strong>{page.title}</strong><div className="agent-markdown"><Markdown remarkPlugins={[remarkGfm]} skipHtml components={{img:()=>null}}>{page.content}</Markdown></div></>}</section>
}

function generationMessage(page) {
  if (page.generation_delayed) return msg(
    'Still queued. Check the document worker and model settings. No need to resubmit.',
    '대기가 길어지고 있습니다. 문서 워커와 모델 설정을 확인하세요. 다시 요청할 필요는 없습니다.',
    '待機が続いています。文書ワーカーとモデル設定を確認してください。再送信は不要です。')
  if (page.generation_status === 'queued' && page.generation_attempt > 0) {
    return msg('Retrying automatically', '자동 재시도 예정', '自動再試行予定') + ' (' + (page.generation_attempt + 1) + '/3)'
  }
  if (page.generation_status === 'queued') return msg('Request received. This screen updates automatically.', '요청을 접수했습니다. 상태가 자동으로 갱신됩니다.', '受け付けました。状態は自動更新されます。')
  if (page.generation_status !== 'failed') return ''
  switch (page.generation_error) {
    case 'no_sources': return msg('A searchable document visible to developers is required.', '개발자가 열람 가능한 본문 검색용 문서가 필요합니다. 문서의 공개 범위와 색인 상태를 확인하세요.', '開発者が閲覧できる本文検索可能な文書が必要です。')
    case 'model_connection': return msg('Could not reach the model server.', '모델 서버에 연결할 수 없습니다.', 'モデルサーバーに接続できません。')
    case 'model_http': return msg('The model server returned an error. Check the model and credentials.', '모델 서버 오류입니다. 모델과 인증 설정을 확인하세요.', 'モデルサーバーエラーです。モデルと認証設定を確認してください。')
    case 'model_response': return msg('The model returned invalid content or citations.', '모델 응답 형식 또는 출처가 올바르지 않습니다.', 'モデルの応答形式または出典が正しくありません。')
    default: return msg('Check overview settings and try again.', '개요 설정을 확인한 후 다시 시도하세요.', '概要設定を確認して再試行してください。')
  }
}

function Wiki({ path, documentsEnabled, settingsOpen, isManager, openCitation, onDirtyChange, onOverviewChange }) {
  const ai = useProjectAI(path, isManager && !settingsOpen)
  const [page, setPage] = useState(null)
  const [loaded, setLoaded] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [title, setTitle] = useState('')
  const [body, setBody] = useState('')
  const [savedPending, setSavedPending] = useState(false)
  const dirty = loaded && (title !== (page?.title || '') || body !== (page?.body || ''))
  const [waitingForIndex, setWaitingForIndex] = useState(false)
  useEffect(() => {
    setWaitingForIndex(!!ai.settings?.index_counts?.pending)
  }, [ai.settings])
  const hint = ai.error || generationHint(ai.settings, documentsEnabled) || (waitingForIndex
    ? msg('Indexing documents. The suggestion will update automatically.', '문서 색인 중입니다. 완료되면 제안 상태가 자동으로 갱신됩니다.', '文書のインデックス作成中です。提案の状態は自動で更新されます。')
    : '') || (dirty
    ? msg('Save the draft before generating a suggestion.', '제안을 생성하기 전에 초안을 저장하세요.', '提案を生成する前に下書きを保存してください。') : '')
  const load = useCallback(async () => { try { const result = await api(path + '/wiki'); setPage(result.page); setTitle(result.page?.title || ''); setBody(result.page?.body || ''); setError(''); setLoaded(true); return true } catch (failure) { setError(failure.message); return false } }, [path])
  useEffect(() => { load() }, [load])
  const saveDraft = useCallback(async () => {
    if (busy || !title.trim() || !body.trim()) { setError(msg('Enter a title and content before saving.', '저장하기 전에 제목과 내용을 입력하세요.', '保存する前にタイトルと内容を入力してください。')); return false }
    setBusy(true); setError(''); setNotice('')
    try {
      if (!savedPending) {
        await api(path + '/wiki', { method: 'PATCH', body: { title, body, expected_version: page?.edit_version || 0 } })
        setSavedPending(true)
      }
      if (!await load()) { setError(msg('Draft saved, but refresh failed. Retry to continue.', '초안은 저장되었지만 새로고침에 실패했습니다. 다시 시도하세요.', '下書きは保存されましたが、更新に失敗しました。再試行してください。')); return false }
      setSavedPending(false)
      setNotice(msg('Saved.', '저장했습니다.', '保存しました。')); return true
    } catch (failure) { setError(failure.message); return false } finally { setBusy(false) }
  }, [busy, savedPending, title, body, page, path, load])
  useEffect(() => { onDirtyChange(isManager && dirty ? saveDraft : null); return () => onDirtyChange(null) }, [isManager, dirty, saveDraft, onDirtyChange])
  const generating = ['queued', 'running'].includes(page?.generation_status)
  // Keep the pinned entry in sync after edits and background generation.
  const lastEntry = useRef(null)
  const entryVersion = JSON.stringify([page?.edit_version, page?.suggestion_version, page?.published_revision, page?.status])
  useEffect(() => {
    if (!loaded || !isManager) return
    if (lastEntry.current !== null && lastEntry.current !== entryVersion) onOverviewChange()
    lastEntry.current = entryVersion
  }, [loaded, isManager, entryVersion, onOverviewChange])
  const refreshStatus = useCallback(async signal => {
    const settings = waitingForIndex ? await api(path + '/ai-settings', { signal }) : null
    const result = await api(path + '/wiki', { signal })
    if (signal?.aborted) return
    if (settings) setWaitingForIndex(!!settings.index_counts?.pending)
    setPage(previous => refreshGeneration(previous, result.page))
  }, [path, waitingForIndex])
  usePolling((generating || waitingForIndex) && !busy && isManager && loaded, refreshStatus)
  // A confirmed assistant action can start generation while the editor is open.
  // Only merge generation fields so unsaved draft text and its version stay together.
  useEffect(() => {
    if (!isManager || !loaded || busy) return
    const controller = new AbortController()
    const refresh = () => refreshStatus(controller.signal).catch(failure => {
      if (!controller.signal.aborted) setError(failure.message)
    })
    window.addEventListener('taskline-change', refresh)
    return () => { controller.abort(); window.removeEventListener('taskline-change', refresh) }
  }, [isManager, loaded, busy, refreshStatus])
  async function act(endpoint, method, data) {
    setBusy(true); setError(''); setNotice('')
    try {
      await api(path + '/wiki' + endpoint, { method, body: data })
      if (endpoint === '/regenerate') setPage(previous => ({ ...previous, generation_status: 'queued', generation_delayed: false, generation_attempt: 0 }))
      if (endpoint === '/reset') {
        setPage(null); setTitle(''); setBody(''); setLoaded(false)
        setNotice(msg('Overview reset.', '프로젝트 개요를 초기화했습니다.', 'プロジェクト概要をリセットしました。'))
      }
      if (await load() && endpoint !== '/regenerate' && endpoint !== '/reset') setNotice(msg('Saved.', '저장했습니다.', '保存しました。'))
    }
    catch (failure) { setError(failure.message) }
    finally { setBusy(false) }
  }
  function resetOverview() {
    if (!window.confirm(msg(
      'Reset the project overview? This removes the current publication, draft, unsaved edits and AI suggestion, and cancels pending generation. Publication history, documents and other wiki pages are kept.',
      '프로젝트 개요를 초기화할까요? 현재 게시본, 초안, 저장하지 않은 수정 내용과 AI 제안을 삭제하고 진행 중인 생성 작업을 취소합니다. 게시 이력과 원본 문서, 다른 위키 페이지는 유지됩니다.',
      'プロジェクト概要をリセットしますか？現在の公開内容、下書き、未保存の変更、AI の提案を削除し、生成中の処理を取り消します。公開履歴、元の文書、他の Wiki ページは保持されます。'
    ))) return
    act('/reset', 'POST', {
      expected_version: page.edit_version, expected_suggestion_version: page.suggestion_version,
      expected_published_revision: page.published_revision, expected_generation: page.generation_id,
    })
  }
  const canReset = isManager && loaded && page && (page.generation_status || page.body || page.suggestion ||
    page.stale || page.suggestion_stale || page.status === 'published')
  return <section className="document-wiki"><div className="wiki-pages-heading"><h3>{msg('Project overview', '프로젝트 개요', 'プロジェクト概要')}</h3>
    {canReset && <button type="button" className="button secondary" disabled={busy || savedPending} onClick={resetOverview}>
      {msg('Reset overview', '개요 초기화', '概要をリセット')}
    </button>}</div>
    {isManager && page?.audience_warning && <p role="alert" className="error">{msg('The draft or published overview uses sources that project members cannot read. Review source access or regenerate and review the draft using sources members can access; then publish the reviewed draft.', '초안 또는 게시된 개요에 프로젝트 멤버가 읽을 수 없는 원본이 있습니다. 원본의 접근 권한을 확인하거나 멤버가 접근할 수 있는 원본으로 초안을 다시 생성·검토한 뒤 게시하세요.', '下書きまたは公開済みの概要にプロジェクトメンバーが読めない出典が含まれています。出典のアクセス権を確認するか、メンバーがアクセスできる出典で下書きを再生成・レビューしてから公開してください。')}</p>}
    {(page?.stale || page?.published_stale) && <p role="status">{msg('Sources have changed since this overview was generated.', '개요 생성 후 원본 문서가 변경되었습니다.', '概要の生成後に元文書が変更されました。')}</p>}
    {page?.generation_status && <p role="status">{msg('Suggestion status:', '제안 상태:', '提案の状態:')} {statusLabel(page.generation_status)} {generationMessage(page)} <button type="button" className="date-link" disabled={busy} onClick={() => { setError(''); refreshStatus().catch(failure => setError(failure.message)) }}>{msg('Refresh status', '상태 새로고침', '状態を更新')}</button></p>}
    {!loaded && !error && <p role="status">{msg('Loading wiki…', '위키를 불러오는 중입니다…', 'Wiki を読み込み中…')}</p>}
    {loaded && (page?.body || !page?.suggestion) && (page?.body ? <div className="agent-markdown"><Markdown remarkPlugins={[remarkGfm]} skipHtml components={{img:()=>null}}>{page.body}</Markdown></div> : <p>{msg('No published overview yet.', '게시된 개요가 없습니다.', '公開された概要はまだありません。')}</p>)}
    {!!page?.citations?.length && <ul>{page.citations.map((citation, i) => <li key={i}><button className="date-link" onClick={() => openCitation(citation)}>{citation.label || msg('Source', '출처', '出典')} · {msg('Passage', '본문', '本文')} {citation.ordinal}</button></li>)}</ul>}
    {isManager && loaded && <><form className="form" onSubmit={event => { event.preventDefault(); saveDraft() }}><label>{msg('Wiki title', '위키 제목', 'Wiki のタイトル')}<input value={title} onChange={e => setTitle(e.target.value)} disabled={busy || savedPending} required maxLength={200} /></label><label>{msg('Reviewed content', '검토한 내용', 'レビュー済みの内容')}<textarea value={body} onChange={e => setBody(e.target.value)} disabled={busy || savedPending} rows={8} required maxLength={30000} /></label><button className="button secondary" disabled={busy}>{msg('Save draft', '초안 저장', '下書きを保存')}</button></form>
      {page?.suggestion_stale && <p role="status">{msg('Suggestion sources have changed.', '제안의 원본 문서가 변경되었습니다.', '提案の元文書が変更されています。')}</p>}
      {page?.suggestion && <details key={page.suggestion_version} open={page.generation_status === 'done'}><summary>{msg('Review AI suggestion', 'AI 제안 검토', 'AI の提案をレビュー')}</summary><div className="agent-markdown"><Markdown remarkPlugins={[remarkGfm]} skipHtml components={{img:()=>null}}>{page.suggestion}</Markdown></div><ul>{(page.suggestion_citations || []).map((citation, i) => <li key={i}><button className="date-link" onClick={() => openCitation(citation)}>{citation.label || msg('Source', '출처', '出典')} · {msg('Passage', '본문', '本文')} {citation.ordinal}</button></li>)}</ul><button className="button secondary" disabled={busy || generating || dirty || page.suggestion_stale} onClick={() => { if (window.confirm(msg('Replace the draft with this suggestion?', '초안을 이 제안으로 바꿀까요?', '下書きをこの提案で置き換えますか？'))) act('/apply-suggestion', 'POST', { expected_version: page.edit_version, expected_suggestion_version: page.suggestion_version }) }}>{msg('Apply suggestion to draft', '초안에 제안 적용', '提案を下書きに適用')}</button></details>}
      {hint && <p role="status" id="overview-generation-hint">{hint} {ai.error && <button type="button" className="date-link" onClick={ai.retry}>{msg('Retry', '다시 시도', '再試行')}</button>}</p>}
      <div className="form-actions"><button className="button secondary" disabled={busy || generating || !!hint} aria-describedby={hint ? 'overview-generation-hint' : undefined} onClick={() => act('/regenerate', 'POST')}>{msg('Generate suggestion', '제안 생성', '提案を生成')}</button><button className="button primary" disabled={busy || !page || page.body == null || dirty} onClick={() => act('/publish', 'POST', { expected_version: page.edit_version })}>{msg('Publish reviewed draft', '검토한 초안 게시', 'レビュー済みの下書きを公開')}</button></div></>}
    {isManager && <WikiHistory path={path} openCitation={openCitation} />}
    {notice && <p role="status">{notice}</p>}{error && <p className="error" role="alert">{error} {!loaded && <button type="button" className="date-link" onClick={load}>{msg('Retry', '다시 시도', '再試行')}</button>}</p>}
  </section>
}

function WikiHistory({ path, openCitation }) {
  const [items, setItems] = useState(null)
  const [next, setNext] = useState(null)
  const [snapshot, setSnapshot] = useState(null)
  const [error, setError] = useState('')
  async function load(before = null) {
    try { const result = await api(path + '/wiki/revisions' + (before ? '?before=' + before : '')); setItems(previous => before ? [...(previous || []), ...result.items] : result.items); setNext(result.next); setError('') } catch (failure) { setError(failure.message) }
  }
  async function open(revision) { try { setSnapshot(await api(path + '/wiki/revisions/' + revision)); setError('') } catch (failure) { setError(failure.message) } }
  return <details onToggle={event => { if (event.currentTarget.open && items === null) load() }}><summary>{msg('Published history', '게시 이력', '公開履歴')}</summary>
    {items && !items.length && <p>{msg('No published revisions.', '게시된 버전이 없습니다.', '公開された版はありません。')}</p>}
    <ul>{items?.map(item => <li key={item.revision}>{item.available ? <button className="date-link" onClick={() => open(item.revision)}>{item.title} · {msg('Version', '버전', 'バージョン')} {item.revision}</button> : <span>{msg('Unavailable revision', '사용할 수 없는 버전', '利用できない版')} {item.revision}</span>}</li>)}</ul>
    {next && <button className="button secondary" onClick={() => load(next)}>{msg('Load more', '더 보기', 'さらに表示')}</button>}
    {snapshot && <div><h4>{snapshot.title} · {msg('Version', '버전', 'バージョン')} {snapshot.revision}</h4><div className="agent-markdown"><Markdown remarkPlugins={[remarkGfm]} skipHtml components={{img:()=>null}}>{snapshot.body}</Markdown></div><ul>{(snapshot.citations || []).map((citation, index) => <li key={index}><button className="date-link" onClick={() => openCitation(citation)}>{citation.label || msg('Source', '출처', '出典')} · {msg('Passage', '본문', '本文')} {citation.ordinal}</button></li>)}</ul></div>}
    {error && <p className="error" role="alert">{error}</p>}
  </details>
}
