import React, { Suspense, lazy, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { MessageSquare, X } from 'lucide-react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { api } from './api'
import { AgentResizer } from './agent-resizer'
import { t as tr } from './i18n'

const pendingConversations = new Map()

const labels = {
  transfer_tasks: tr("Move tasks to another project", "다른 프로젝트로 태스크 이동", "タスクを別のプロジェクトへ移動"),
  toggle_roster_batch: tr("Toggle work schedule", "근무 일정 전환", "勤務予定の切り替え"),
  reset_roster_month: tr("Reset monthly schedule", "월 근무표 초기화", "月間勤務表をリセット"),
  replace_attachment: tr("Replace attachment", "첨부파일 교체", "添付ファイルを差し替え"),
  administrator_permission: tr("Change system administrator permission", "전체 관리자 권한 변경", "システム管理者権限を変更"),
  update_project_fields: tr("Update project settings", "프로젝트 설정 변경", "プロジェクト設定を変更"),
  edit_task_text: tr("Edit task title and description", "태스크 이름과 설명 수정", "タスク名と説明を編集"),
  delete_task: tr("Delete task", "태스크 삭제", "タスクを削除"),
  edit_comment: tr("Edit comment", "댓글 수정", "コメントを編集"),
  visit_project: tr("Record project visit", "프로젝트 방문 기록", "プロジェクト訪問を記録"),
  set_progress: tr("Change progress", "진행률 변경", "進捗を変更"),
  order_task: tr("Change task order", "태스크 순서 변경", "タスク順序を変更"),
  create_tag: tr("Create tag", "태그 추가", "タグを追加"),
  rename_tag: tr("Rename tag", "태그 이름 변경", "タグ名を変更"),
  delete_project_tag: tr("Delete project tag", "프로젝트 태그 삭제", "プロジェクトタグを削除"),
  tag_task: tr("Add task tag", "태스크 태그 추가", "タスクにタグを追加"),
  untag_task: tr("Remove task tag", "태스크 태그 해제", "タスクのタグを解除"),
  reassign_task: tr("Change assignee", "담당자 변경", "担当者を変更"),
  transfer_owner: tr("Transfer project ownership", "프로젝트 소유권 이전", "プロジェクトの所有権を移譲"),
  member_role: tr("Change member role", "멤버 역할 변경", "メンバーの役割を変更"),
  set_availability: tr("Change availability", "근무 가능률 변경", "勤務可能率を変更"),
  set_project_features: tr("Change project features", "프로젝트 기능 변경", "プロジェクト機能を変更"),
  update_roster: tr("Update work schedule", "근무 일정 변경", "勤務予定を変更"),
  roster_membership: tr("Change schedule membership", "근무표 관리 대상 변경", "勤務表の対象者を変更"),
  toggle_roster: tr("Toggle workdays", "근무일 전환", "勤務日を切り替え"),
  projects: tr("List projects"), project_workspace: tr("View tasks and schedules"), task_discussion: tr("View comments and attachments"),
  create_project: tr("Create projects"), create_task: tr("Create task","태스크 등록","タスクを登録"), import_tasks: tr("Import tasks","일괄 등록","一括登録"), change_task: tr("Change status"),
  add_comment: tr("Add comment"), schedule_task: tr("Change schedule"), move_task: tr("Change parent task"), link_tasks: tr("Link tasks"),
  unlink_tasks: tr("Unlink"), assign_member: tr("Add member"), remove_member: tr("Remove member","멤버 해제","メンバーを解除"), project_access: tr("Change visibility"),
  issue_token: tr("Create API token"), revoke_token: tr("Revoke API token"), logout: tr("Log out"),
  creation_permission: tr("Change project creation permissions"), add_attachment: tr("Attach file"), download_attachment: tr("Download attachment"),
}

function Proposal({ action, changed, record, openToken, logout }) {
  const [state, setState] = useState('')
  const [error, setError] = useState('')
  const [file, setFile] = useState(null)
  const upload = ['add_attachment', 'replace_attachment'].includes(action.name)
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(action.query || {})) {
    for (const item of Array.isArray(value) ? value : [value]) if (item != null) query.append(key, String(item))
  }
  const target = action.path + (query.size ? '?' + query.toString() : '')
  const rosterMember = action.name === 'reset_roster_month' ? action.path.match(/\/roster\/members\/(\d+)\/month$/)?.[1] : null
  async function apply() {
    if (['issue_token', 'revoke_token'].includes(action.name)) { openToken(); return }
    if (action.name === 'logout') { logout(); return }
    setState('busy')
    setError('')
    try {
      let body = action.body ?? undefined
      if (upload) { body = new FormData(); body.append('file', file) }
      const result = await api(target.slice(4), { method: action.method, body })
      setState('done')
      record((labels[action.name] || action.name) + tr(" applied ") + (result?.id ? '#' + result.id : ''))
      changed()
    } catch (failure) { setError(failure.message); setState('') }
  }
  return <div className="agent-proposal"><strong>{labels[action.name] || action.name}</strong>
    <small>{action.method} {target}</small>
    {rosterMember && <p>{tr('Member ID', '멤버 ID', 'メンバーID')}: {rosterMember} · {tr('Month', '월', '月')}: {action.query?.month}</p>}
    {action.body && <pre>{JSON.stringify(action.body, null, 2)}</pre>}
    {upload && <input aria-label={tr("File to attach")} type="file" onChange={e => setFile(e.target.files[0])} />}
    {action.name === 'download_attachment' ? <a href={target} download>{tr("Download")}</a> :
      <button className="button secondary" disabled={!!state || (upload && !file)} onClick={apply}>{state === 'done' ? tr("Applied") : state === 'busy' ? tr("Applying") : tr("Apply")}</button>}
    {error && <p role="alert" className="error">{error}</p>}
  </div>
}

function citationHref(source) {
  if (source.kind === 'wiki_page') return '/projects/' + source.project_id + '?wiki_page=' + source.page_id + '&wiki_page_revision=' + source.revision
  if (source.kind === 'wiki') return '/projects/' + source.project_id + '?wiki=1&wiki_revision=' + source.revision
  const query = new URLSearchParams({document: String(source.document_id), revision: String(source.revision), passage: String(source.ordinal)})
  return '/projects/' + source.project_id + '?' + query.toString()
}

const WikiMarkdown = lazy(() => import('./wiki-pages').then(module => ({ default: module.WikiMarkdown })))

function WikiCitationDialog({ source, close, trigger }) {
  const ref = useRef(null)
  const [page, setPage] = useState(null)
  const [error, setError] = useState('')
  const path = '/projects/' + source.project_id
  useLayoutEffect(() => {
    const dialog = ref.current
    dialog.showModal()
    return () => { if (dialog.open) dialog.close(); if (trigger?.isConnected) trigger.focus({preventScroll: true}) }
  }, [trigger])
  useEffect(() => {
    let live = true
    const controller = new AbortController()
    const endpoint = source.kind === 'wiki_page' ? path + '/wiki/pages/' + source.page_id + '/published' : path + '/wiki/published/' + source.page_id
    api(endpoint, {signal: controller.signal}).then(result => {
      if (!live) return
      if (result.revision !== source.revision) setError(tr('This source is no longer current.', '이 출처는 더 이상 최신 버전이 아닙니다.', 'この出典は最新ではありません。'))
      else setPage(result)
    }).catch(() => { if (live) setError(tr('This source is no longer available.', '이 출처를 더 이상 사용할 수 없습니다.', 'この出典は利用できません。')) })
    return () => { live = false; controller.abort() }
  }, [path, source])
  return <dialog ref={ref} aria-labelledby="agent-wiki-citation-title" onKeyDown={event => { if (event.key === 'Escape') event.stopPropagation() }} onCancel={event => { event.preventDefault(); event.stopPropagation(); close() }}>
    <div className="dialog-heading"><h2 id="agent-wiki-citation-title">{tr('Wiki source', '위키 출처', 'Wiki の出典')}</h2>
      <button type="button" className="icon-button" autoFocus onClick={close} aria-label={tr('Close', '닫기', '閉じる')}><X size={20}/></button></div>
    {!page && !error && <p role="status">{tr('Loading source…', '출처를 불러오는 중입니다…', '出典を読み込み中…')}</p>}
    {error && <p role="alert" className="error">{error}</p>}
    {page && <><h3>{page.title}</h3>{source.kind === 'wiki_page' ? <Suspense fallback={<p role="status">{tr('Loading source…', '출처를 불러오는 중입니다…', '出典を読み込み中…')}</p>}><WikiMarkdown path={path} body={page.content} /></Suspense> :
      <div className="agent-markdown"><Markdown remarkPlugins={[remarkGfm]} skipHtml components={{img:()=>null}}>{page.content}</Markdown></div>}
      <p><a href={citationHref(source)}>{tr('Open full wiki page', '전체 위키 페이지 열기', 'Wiki ページ全体を開く')}</a></p></>}
  </dialog>
}

export function Assistant({ project, applyScreenAction, sessionSignal, screen, viewLabel, taskTitle, visible, close, changed, openToken, logout }) {
  const [citation, setCitation] = useState(null)
  const [config, setConfig] = useState(null)
  const [message, setMessage] = useState('')
  const [turns, setTurns] = useState([])
  const [autoApply, setAutoApply] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [historyReady, setHistoryReady] = useState(false)
  const [historyError, setHistoryError] = useState('')
  const [historyAttempt, setHistoryAttempt] = useState(0)
  const saveQueue = useRef(Promise.resolve())
  const historyPath = '/agent/history' + (project?.id ? '?project_id=' + project.id : '')
  const historyRef = useRef(null)
  const inputRef = useRef(null)
  const sending = useRef(false)
  const pending = turns.at(-1)?.question

  useEffect(() => {
    const history = historyRef.current
    if (visible && history) history.scrollTop = history.scrollHeight
  }, [turns, visible])
  useEffect(() => { if (visible) inputRef.current?.focus({ preventScroll: true }) }, [visible])
  useEffect(() => { api('/agent/status').then(setConfig).catch(f => setError(f.message)) }, [])
  useEffect(() => {
    let live = true
    setHistoryReady(false)
    setHistoryError('')
    Promise.resolve(pendingConversations.get(historyPath)).then(() => api(historyPath, { signal: sessionSignal })).then(rows => {
      if (live) { setTurns(rows.map(({ role, content, sources }) => ({ role, content, sources: sources || [] }))); setHistoryReady(true) }
    }).catch(failure => { if (live) setHistoryError(failure.message) })
    return () => { live = false }
  }, [historyPath, historyAttempt, sessionSignal])

  function openCitation(event, source) {
    if (!['wiki_page', 'wiki'].includes(source.kind) || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.defaultPrevented) return
    event.preventDefault()
    setCitation({source, trigger: event.currentTarget})
  }

  function saveTurn(role, content, sources = []) {
    const references = sources.map(source => ['wiki', 'wiki_page'].includes(source.kind) ? ({kind: source.kind, project_id: source.project_id, page_id: source.page_id, revision: source.revision}) : ({project_id: source.project_id, document_id: source.document_id, revision: source.revision, ordinal: source.ordinal}))
    const request = saveQueue.current.then(() => api(historyPath, { method: 'POST', signal: sessionSignal, body: { role, content: content.slice(0, 30000), sources: references } }))
    saveQueue.current = request.catch(() => {})
    return request
  }

  async function recordAction(content) {
    setTurns(prev => [...prev, { role: 'assistant', content }])
    try { await saveTurn('assistant', content) }
    catch (failure) { setError(tr('Could not save conversation history: ', '대화 기록을 저장하지 못했습니다: ', '会話履歴を保存できませんでした: ') + failure.message) }
  }

  async function send(text) {
    const question = text.trim()
    if (sending.current || pendingConversations.has(historyPath) || !question || !config?.enabled || !historyReady) return
    let finishPending
    const pendingRequest = new Promise(resolve => { finishPending = resolve })
    pendingConversations.set(historyPath, pendingRequest)
    sending.current = true
    setBusy(true)
    setError('')
    setMessage('')
    const history = turns.slice(-12).map(turn => ({
      role: turn.role, content: [turn.content, turn.question?.options?.join(' / '), turn.result].filter(Boolean).join('\n').slice(0, 6000),
      sources: (turn.sources || []).map(source => ['wiki', 'wiki_page'].includes(source.kind) ? ({kind: source.kind, project_id: source.project_id, page_id: source.page_id, revision: source.revision}) : ({project_id: source.project_id, document_id: source.document_id, revision: source.revision, ordinal: source.ordinal})),
    }))
    try {
      await saveTurn('user', question)
      setTurns(prev => [...prev, { role: 'user', content: question }])
      const answer = await api('/agent/chat', { method: 'POST', signal: sessionSignal, body: {
        message: question, screen, project_id: project?.id, history, apply_changes: autoApply,
      } })
      if (answer.screen_action && !applyScreenAction(answer.screen_action)) {
        answer.message = tr('The requested view is unavailable on the current screen or with its active filters.', '현재 화면이나 필터에서는 요청한 캘린더 보기를 적용할 수 없습니다.', '現在の画面またはフィルターでは、指定された表示設定を適用できません。')
      }
      const result = (answer.receipts || []).map(r => (labels[r.name] || r.name) + ' · ' + r.status + ' ' + r.path + (r.result?.id ? ' → #' + r.result.id : '')).join('\n')
      setTurns(prev => [...prev, { role: 'assistant', content: answer.message, question: answer.question,
        proposals: answer.proposals, tools: answer.tools, sources: answer.sources || [], result }])
      if (answer.receipts?.length) changed()
      const proposalSummary = (answer.proposals || []).map(action => labels[action.name] || action.name).join(', ')
      const plain = [answer.message, answer.question?.options?.join(' / '), proposalSummary && tr('Proposed actions: ', '변경 제안: ', '変更提案: ') + proposalSummary, result].filter(Boolean).join('\n')
      try { await saveTurn('assistant', plain, answer.sources || []) }
      catch (failure) { setError(tr('Could not save conversation history: ', '대화 기록을 저장하지 못했습니다: ', '会話履歴を保存できませんでした: ') + failure.message) }
    } catch (failure) {
      setError(failure.message)
      setMessage(question)
    } finally {
      if (pendingConversations.get(historyPath) === pendingRequest) pendingConversations.delete(historyPath)
      finishPending()
      sending.current = false
      setBusy(false)
    }
  }

  return <aside id="task-agent-panel" className="agent-panel" hidden={!visible} aria-labelledby="agent-heading"
    onKeyDown={e => { if (e.key === 'Escape') { e.stopPropagation(); close() } }}>
    {visible && <AgentResizer />}
    <header><div><h2 id="agent-heading"><MessageSquare size={19} /> {tr("AI agent")}</h2>
      <small>{[project?.name, viewLabel, screen.task_id && ('#' + screen.task_id + ' ' + taskTitle)].filter(Boolean).join(' › ')}</small></div>
      <button className="icon-button" onClick={close} aria-label={tr("Close AI panel")}><X size={19} /></button></header>
    <div className="agent-history" ref={historyRef} tabIndex={0} role="log" aria-label={tr("Conversation history")}>
      {config && !config.enabled && <p className="agent-unavailable" role="status">{tr("You can start a conversation once an administrator configures the AI connection.")}</p>}
      {historyError && <p role="alert" className="error">{historyError} <button type="button" className="date-link" onClick={() => setHistoryAttempt(v => v + 1)}>{tr('Retry history', '대화 기록 다시 불러오기', '履歴を再読み込み')}</button></p>}
      {!historyReady && !historyError && <p role="status">{tr('Loading conversation history…', '대화 기록을 불러오는 중입니다…', '会話履歴を読み込み中…')}</p>}
      {historyReady && !turns.length && config?.enabled && <div className="agent-starters" aria-label={tr("Suggested prompts")}>
        {(screen.task_id ? [tr("Summarize this task.", "이 태스크를 요약해 줘.", "このタスクを要約して。")] :
          screen.view === 'wbs' ? [tr("Which tasks are at risk in this period?", "이 기간에 일정 지연 위험이 있는 태스크를 알려줘.", "この期間に遅延リスクがあるタスクを教えて。")] :
          project ? [tr("Summarize work in progress by assignee."), tr("Show me upcoming deadlines.")] : [tr("Summarize the projects I can access.")]).map(prompt =>
          <button key={prompt} className="button secondary" onClick={() => send(prompt)}>{prompt}</button>)}
      </div>}
      {turns.map((turn, i) => <section className={'agent-turn ' + turn.role} key={i}>
        <strong>{turn.role === 'user' ? tr("Me") : tr("AI agent")}</strong>
        {turn.role==='assistant' ? <div className="agent-markdown"><Markdown remarkPlugins={[remarkGfm]} skipHtml components={{img:()=>null,
          a: ({href, children}) => {
            const source = (turn.sources || []).find(item => citationHref(item) === href)
            return (href?.includes('document=') || href?.includes('wiki=') || href?.includes('wiki_page=')) && !source ? <span>{children}</span> : <a href={href} onClick={source ? event => openCitation(event, source) : undefined}>{children}</a>
          }}}>{turn.content}</Markdown></div> : <p>{turn.content}</p>}
        {!!turn.sources?.length && <div className="agent-sources"><strong>{tr('Sources consulted', '참고 문서', '参照した文書')}</strong><ol>
          {turn.sources.map((source, index) => <li key={index}><a href={citationHref(source)} onClick={event => openCitation(event, source)}>{source.title}{source.page ? ' · '+tr('page ', '쪽 ', 'ページ ')+source.page : ''}{source.superseded === true && !['wiki', 'wiki_page'].includes(source.kind) && <> · {tr('Previous version', '이전 버전', '以前のバージョン')}</>}</a></li>)}
        </ol></div>}
        {!!turn.tools?.length && <details><summary>{tr("Tools used")} {turn.tools.length}{tr("","건","件")}</summary>
          <ul>{turn.tools.map((tool, j) => <li key={j}>{labels[tool.name] || tool.name} · {tool.status < 300 ? tr("Succeeded") : tr("Failed: ") + tool.status}</li>)}</ul></details>}
        {turn.proposals?.map((action, j) => <Proposal key={j} action={action} changed={changed} openToken={openToken} logout={logout}
          record={recordAction} />)}
        {turn.question && i === turns.length - 1 && <div className="agent-options">
          {turn.question.options?.map((opt, j) => <button className="button secondary" key={j} onClick={() => send(opt)}>{opt}</button>)}
        </div>}
      </section>)}
      {citation && <WikiCitationDialog source={citation.source} trigger={citation.trigger} close={() => setCitation(null)} />}
      {busy && <p role="status" className="muted">{tr("Processing your request…")}</p>}
    </div>
    <form className="form agent-composer" onSubmit={e => { e.preventDefault(); send(message) }}>
      {error && <p role="alert" className="error">{error}</p>}
      <label>{pending ? tr("Answer the question") : tr("Message")}<textarea ref={inputRef} disabled={config?.enabled === false || !historyReady} maxLength={6000} rows={3} value={message} onChange={e => setMessage(e.target.value)}
        placeholder={pending ? tr("Enter your answer.") : tr("Ask about this project.")}
        onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(message) } }} /></label>
      <div className="agent-send"><label><input type="checkbox" checked={autoApply} disabled={busy || !config?.enabled} onChange={e => setAutoApply(e.target.checked)} />{tr("Apply changes automatically")}</label>
        <button className="button primary" disabled={!config?.enabled || !historyReady || busy || !message.trim()}>{tr("Send")}</button></div>
    </form>
  </aside>
}
