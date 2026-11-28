import React, { useEffect, useRef, useState } from 'react'
import { MessageSquare, X } from 'lucide-react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { api } from './api'

const labels = {
  projects: '프로젝트 목록 조회', project_workspace: '태스크 및 일정 조회', task_discussion: '댓글·첨부 조회',
  create_project: '프로젝트 생성', create_task: '태스크 등록', import_tasks: '일괄 등록', change_task: '상태 변경',
  add_comment: '댓글 등록', schedule_task: '일정 변경', move_task: '상위 태스크 변경', link_tasks: '태스크 연결',
  unlink_tasks: '연결 해제', assign_member: '멤버 배정', remove_member: '멤버 해제', project_access: '공개 범위 변경',
  issue_token: 'API 토큰 발급', revoke_token: 'API 토큰 폐기', logout: '로그아웃',
  creation_permission: '프로젝트 생성 권한 변경', add_attachment: '파일 첨부', download_attachment: '첨부파일 다운로드',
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
      record((labels[action.name] || action.name) + ' 적용 완료 ' + (result?.id ? '#' + result.id : ''))
      changed()
    } catch (failure) { setError(failure.message); setState('') }
  }
  return <div className="agent-proposal"><strong>{labels[action.name] || action.name}</strong>
    <small>{action.method} {action.path}</small>
    {action.body && <pre>{JSON.stringify(action.body, null, 2)}</pre>}
    {upload && <input aria-label="첨부할 파일" type="file" onChange={e => setFile(e.target.files[0])} />}
    {action.name === 'download_attachment' ? <a href={action.path} download>다운로드</a> :
      <button className="button secondary" disabled={!!state || (upload && !file)} onClick={apply}>{state === 'done' ? '적용 완료' : state === 'busy' ? '적용 중' : '적용'}</button>}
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
    <header><div><h2 id="agent-heading"><MessageSquare size={19} /> AI 에이전트</h2>
      <small>{project?.name || '프로젝트 홈'}{config?.model && ' · ' + config.model}</small></div>
      <button className="icon-button" onClick={close} aria-label="AI 패널 닫기"><X size={19} /></button></header>
    <div className="agent-history" ref={historyRef} tabIndex={0} role="log" aria-label="대화 내역">
      {config && !config.enabled && <p className="agent-unavailable" role="status">관리자가 AI 연결을 설정하면 대화를 시작할 수 있습니다.</p>}
      {!turns.length && config?.enabled && <div className="agent-starters" aria-label="추천 요청">
        {(project ? ['진행 중인 작업을 담당자별로 정리해 줘.', '다가오는 마감 일정을 알려줘.'] : ['접근 가능한 프로젝트를 정리해 줘.']).map(prompt =>
          <button key={prompt} className="button secondary" onClick={() => send(prompt)}>{prompt}</button>)}
      </div>}
      {turns.map((turn, i) => <section className={'agent-turn ' + turn.role} key={i}>
        <strong>{turn.role === 'user' ? '나' : 'AI 에이전트'}</strong>
        {turn.role==='assistant' ? <div className="agent-markdown"><Markdown remarkPlugins={[remarkGfm]} skipHtml components={{img:()=>null}}>{turn.content}</Markdown></div> : <p>{turn.content}</p>}
        {!!turn.tools?.length && <details><summary>사용한 도구 {turn.tools.length}건</summary>
          <ul>{turn.tools.map((tool, j) => <li key={j}>{labels[tool.name] || tool.name} · {tool.status < 300 ? '성공' : '실패 ' + tool.status}</li>)}</ul></details>}
        {turn.proposals?.map((action, j) => <Proposal key={j} action={action} changed={changed} openToken={openToken} logout={logout}
          record={content => setTurns(prev => [...prev, { role: 'assistant', content }])} />)}
        {turn.question && i === turns.length - 1 && <div className="agent-options">
          {turn.question.options?.map((opt, j) => <button className="button secondary" key={j} onClick={() => send(opt)}>{opt}</button>)}
        </div>}
      </section>)}
      {busy && <p role="status" className="muted">요청을 처리하는 중입니다…</p>}
    </div>
    <form className="form agent-composer" onSubmit={e => { e.preventDefault(); send(message) }}>
      {error && <p role="alert" className="error">{error}</p>}
      <label>{pending ? '질문에 답하기' : '메시지'}<textarea ref={inputRef} disabled={config?.enabled === false} maxLength={6000} rows={3} value={message} onChange={e => setMessage(e.target.value)}
        placeholder={pending ? '답변을 입력하세요.' : '이 프로젝트에 대해 물어보세요.'}
        onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(message) } }} /></label>
      <div className="agent-send"><label><input type="checkbox" checked={autoApply} disabled={busy || !config?.enabled} onChange={e => setAutoApply(e.target.checked)} />변경 자동 적용</label>
        <button className="button primary" disabled={!config?.enabled || busy || !message.trim()}>보내기</button></div>
    </form>
  </aside>
}
