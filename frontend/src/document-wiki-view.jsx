import React, { useCallback, useEffect, useRef, useState } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { generationHint, useProjectAI } from './project-ai'
import { api } from './api'
import './document-workspace.css'
import { refreshGeneration } from './document-processing'
import { msg, statusLabel, usePolling } from './document-common'

export function WikiCitation({ path, revision }) {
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

export function Wiki({ path, documentsEnabled, settingsOpen, isManager, openCitation, onDirtyChange, onOverviewChange }) {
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
    {isManager && loaded && <button type="button" className="button primary" disabled={busy || generating || !!hint} aria-describedby={hint ? 'overview-generation-hint' : undefined} onClick={() => act('/regenerate', 'POST')}>{msg('Generate suggestion', '제안 생성', '提案を生成')}</button>}</div>
    {isManager && loaded && hint && <p role="status" id="overview-generation-hint">{hint} {ai.error && <button type="button" className="date-link" onClick={ai.retry}>{msg('Retry', '다시 시도', '再試行')}</button>}</p>}
    {notice && <p role="status">{notice}</p>}{error && <p className="error" role="alert">{error} {!loaded && <button type="button" className="date-link" onClick={load}>{msg('Retry', '다시 시도', '再試行')}</button>}</p>}
    {isManager && page?.audience_warning && <p role="alert" className="error">{msg('The draft or published overview uses sources that project members cannot read. Review source access or regenerate and review the draft using sources members can access; then publish the reviewed draft.', '초안 또는 게시된 개요에 프로젝트 멤버가 읽을 수 없는 원본이 있습니다. 원본의 접근 권한을 확인하거나 멤버가 접근할 수 있는 원본으로 초안을 다시 생성·검토한 뒤 게시하세요.', '下書きまたは公開済みの概要にプロジェクトメンバーが読めない出典が含まれています。出典のアクセス権を確認するか、メンバーがアクセスできる出典で下書きを再生成・レビューしてから公開してください。')}</p>}
    {(page?.stale || page?.published_stale) && <p role="status">{msg('Sources have changed since this overview was generated.', '개요 생성 후 원본 문서가 변경되었습니다.', '概要の生成後に元文書が変更されました。')}</p>}
    {page?.generation_status && <p role="status">{msg('Suggestion status:', '제안 상태:', '提案の状態:')} {statusLabel(page.generation_status)} {generationMessage(page)} <button type="button" className="date-link" disabled={busy} onClick={() => { setError(''); refreshStatus().catch(failure => setError(failure.message)) }}>{msg('Refresh status', '상태 새로고침', '状態を更新')}</button></p>}
    {!loaded && !error && <p role="status">{msg('Loading wiki…', '위키를 불러오는 중입니다…', 'Wiki を読み込み中…')}</p>}
    {loaded && (page?.body || !page?.suggestion) && (page?.body ? <div className="agent-markdown"><Markdown remarkPlugins={[remarkGfm]} skipHtml components={{img:()=>null}}>{page.body}</Markdown></div> : <p>{msg('No published overview yet.', '게시된 개요가 없습니다.', '公開された概要はまだありません。')}</p>)}
    {!!page?.citations?.length && <ul>{page.citations.map((citation, i) => <li key={i}><button className="date-link" onClick={() => openCitation(citation)}>{citation.label || msg('Source', '출처', '出典')} · {msg('Passage', '본문', '本文')} {citation.ordinal}</button></li>)}</ul>}
    {isManager && loaded && <><form className="form" onSubmit={event => { event.preventDefault(); saveDraft() }}><label>{msg('Wiki title', '위키 제목', 'Wiki のタイトル')}<input value={title} onChange={e => setTitle(e.target.value)} disabled={busy || savedPending} required maxLength={200} /></label><label>{msg('Reviewed content', '검토한 내용', 'レビュー済みの内容')}<textarea value={body} onChange={e => setBody(e.target.value)} disabled={busy || savedPending} rows={8} required maxLength={30000} /></label><button className="button secondary" disabled={busy}>{msg('Save draft', '초안 저장', '下書きを保存')}</button></form>
      {page?.suggestion_stale && <p role="status">{msg('Suggestion sources have changed.', '제안의 원본 문서가 변경되었습니다.', '提案の元文書が変更されています。')}</p>}
      {page?.suggestion && <details key={page.suggestion_version} open={page.generation_status === 'done'}><summary>{msg('Review AI suggestion', 'AI 제안 검토', 'AI の提案をレビュー')}</summary><div className="agent-markdown"><Markdown remarkPlugins={[remarkGfm]} skipHtml components={{img:()=>null}}>{page.suggestion}</Markdown></div><ul>{(page.suggestion_citations || []).map((citation, i) => <li key={i}><button className="date-link" onClick={() => openCitation(citation)}>{citation.label || msg('Source', '출처', '出典')} · {msg('Passage', '본문', '本文')} {citation.ordinal}</button></li>)}</ul><button className="button secondary" disabled={busy || generating || dirty || page.suggestion_stale} onClick={() => { if (window.confirm(msg('Replace the draft with this suggestion?', '초안을 이 제안으로 바꿀까요?', '下書きをこの提案で置き換えますか？'))) act('/apply-suggestion', 'POST', { expected_version: page.edit_version, expected_suggestion_version: page.suggestion_version }) }}>{msg('Apply suggestion to draft', '초안에 제안 적용', '提案を下書きに適用')}</button></details>}
      <div className="form-actions"><button className="button primary" disabled={busy || !page || page.body == null || dirty} onClick={() => act('/publish', 'POST', { expected_version: page.edit_version })}>{msg('Publish reviewed draft', '검토한 초안 게시', 'レビュー済みの下書きを公開')}</button></div></>}
    {isManager && <WikiHistory path={path} openCitation={openCitation} />}
    {canReset && <button type="button" className="button secondary" disabled={busy || savedPending} onClick={resetOverview}>
      {msg('Reset overview', '개요 초기화', '概要をリセット')}
    </button>}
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
