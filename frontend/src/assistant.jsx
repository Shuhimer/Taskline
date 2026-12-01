import React, { useEffect, useRef, useState } from 'react'
import { MessageSquare, X } from 'lucide-react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { api } from './api'
import { t as tr } from './i18n'

const labels = {
  transfer_tasks: tr("Move tasks to another project", "다른 프로젝트로 태스크 이동", "タスクを別のプロジェクトへ移動"),
  toggle_roster_batch: tr("Toggle work schedule", "근무 일정 전환", "勤務予定の切り替え"),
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
  const upload = action.name === 'add_attachment'
  async function apply() {
    if (['issue_token', 'revoke_token'].includes(action.name)) { openToken(); return }
    if (action.name === 'logout') { logout(); return }
    setState('busy')
    setError('')
    try {
      let body = action.body ?? undefined
      if (upload) { body = new FormData(); body.append('file', file) }
      const result = await api(action.path.slice(4), { method: action.method, body })
      setState('done')
      record((labels[action.name] || action.name) + tr(" applied ") + (result?.id ? '#' + result.id : ''))
      changed()
    } catch (failure) { setError(failure.message); setState('') }
  }
  return <div className="agent-proposal"><strong>{labels[action.name] || action.name}</strong>
    <small>{action.method} {action.path}</small>
    {action.body && <pre>{JSON.stringify(action.body, null, 2)}</pre>}
    {upload && <input aria-label={tr("File to attach")} type="file" onChange={e => setFile(e.target.files[0])} />}
    {action.name === 'download_attachment' ? <a href={action.path} download>{tr("Download")}</a> :
      <button className="button secondary" disabled={!!state || (upload && !file)} onClick={apply}>{state === 'done' ? tr("Applied") : state === 'busy' ? tr("Applying") : tr("Apply")}</button>}
    {error && <p role="alert" className="error">{error}</p>}
  </div>
}

export function Assistant({ project, visible, close, changed, openToken, logout }) {
  const [config, setConfig] = useState(null)
  const [message, setMessage] = useState('')
  const [turns, setTurns] = useState([])
  const [autoApply, setAutoApply] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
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

  async function send(text) {
    const question = text.trim()
    if (sending.current || !question || !config?.enabled) return
    sending.current = true
    setBusy(true)
    setError('')
    setMessage('')
    const history = turns.slice(-12).map(turn => ({
      role: turn.role, content: [turn.content, turn.question?.options?.join(' / '), turn.result].filter(Boolean).join('\n').slice(0, 6000),
    }))
    setTurns(prev => [...prev, { role: 'user', content: question }])
    try {
      const answer = await api('/agent/chat', { method: 'POST', body: {
        message: question, project_id: project?.id, history, apply_changes: autoApply,
      } })
      const result = (answer.receipts || []).map(r => r.name + ' ' + r.status + ' ' + JSON.stringify(r.result)).join('\n')
      setTurns(prev => [...prev, { role: 'assistant', content: answer.message, question: answer.question,
        proposals: answer.proposals, tools: answer.tools, result }])
      if (answer.receipts?.length) changed()
    } catch (failure) {
      setTurns(prev => [...prev, { role: 'assistant', content: failure.message }])
      setMessage(question)
    } finally {
      sending.current = false
      setBusy(false)
    }
  }

  return <aside id="task-agent-panel" className="agent-panel" hidden={!visible} aria-labelledby="agent-heading"
    onKeyDown={e => { if (e.key === 'Escape') { e.stopPropagation(); close() } }}>
    <header><div><h2 id="agent-heading"><MessageSquare size={19} /> {tr("AI agent")}</h2>
      <small>{project?.name || tr("Project home")}{config?.model && ' · ' + config.model}</small></div>
      <button className="icon-button" onClick={close} aria-label={tr("Close AI panel")}><X size={19} /></button></header>
    <div className="agent-history" ref={historyRef} tabIndex={0} role="log" aria-label={tr("Conversation history")}>
      {config && !config.enabled && <p className="agent-unavailable" role="status">{tr("You can start a conversation once an administrator configures the AI connection.")}</p>}
      {!turns.length && config?.enabled && <div className="agent-starters" aria-label={tr("Suggested prompts")}>
        {(project ? [tr("Summarize work in progress by assignee."), tr("Show me upcoming deadlines.")] : [tr("Summarize the projects I can access.")]).map(prompt =>
          <button key={prompt} className="button secondary" onClick={() => send(prompt)}>{prompt}</button>)}
      </div>}
      {turns.map((turn, i) => <section className={'agent-turn ' + turn.role} key={i}>
        <strong>{turn.role === 'user' ? tr("Me") : tr("AI agent")}</strong>
        {turn.role==='assistant' ? <div className="agent-markdown"><Markdown remarkPlugins={[remarkGfm]} skipHtml components={{img:()=>null}}>{turn.content}</Markdown></div> : <p>{turn.content}</p>}
        {!!turn.tools?.length && <details><summary>{tr("Tools used")} {turn.tools.length}{tr("","건","件")}</summary>
          <ul>{turn.tools.map((tool, j) => <li key={j}>{labels[tool.name] || tool.name} · {tool.status < 300 ? tr("Succeeded") : tr("Failed: ") + tool.status}</li>)}</ul></details>}
        {turn.proposals?.map((action, j) => <Proposal key={j} action={action} changed={changed} openToken={openToken} logout={logout}
          record={content => setTurns(prev => [...prev, { role: 'assistant', content }])} />)}
        {turn.question && i === turns.length - 1 && <div className="agent-options">
          {turn.question.options?.map((opt, j) => <button className="button secondary" key={j} onClick={() => send(opt)}>{opt}</button>)}
        </div>}
      </section>)}
      {busy && <p role="status" className="muted">{tr("Processing your request…")}</p>}
    </div>
    <form className="form agent-composer" onSubmit={e => { e.preventDefault(); send(message) }}>
      {error && <p role="alert" className="error">{error}</p>}
      <label>{pending ? tr("Answer the question") : tr("Message")}<textarea ref={inputRef} disabled={config?.enabled === false} maxLength={6000} rows={3} value={message} onChange={e => setMessage(e.target.value)}
        placeholder={pending ? tr("Enter your answer.") : tr("Ask about this project.")}
        onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(message) } }} /></label>
      <div className="agent-send"><label><input type="checkbox" checked={autoApply} disabled={busy || !config?.enabled} onChange={e => setAutoApply(e.target.checked)} />{tr("Apply changes automatically")}</label>
        <button className="button primary" disabled={!config?.enabled || busy || !message.trim()}>{tr("Send")}</button></div>
    </form>
  </aside>
}
