import React, { useCallback, useEffect, useRef, useState } from 'react'
import { api } from './api'
import { DocumentReader } from './document-reader'
import { DocumentActions } from './document-actions'
import './document-workspace.css'
import { indexing, selectedDocumentTarget, processingLabel, retryable } from './document-processing'
import { key, msg, audienceLabel, audienceOptions, confirmEveryone, processingError, usePolling } from './document-common'

export function MyDocumentAccess({ path, isManager, publicIntake, refreshLibrary, uploadRevision, onAudienceSaved }) {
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

export function DocumentDetail({ aiEnabled, setCitation, readOnly = false, path, id, tasks, refreshList, onArchive, onRestricted, initialDoc, onScreenDetails, openTask, isManager, userId, publicIntake, revision, passage }) {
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
