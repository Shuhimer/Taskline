import React, { useEffect, useRef, useState } from 'react'
import { api } from './api'

const labels = {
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

export function Assistant({ project, changed, openToken, logout }) {
  const [config, setConfig] = useState(null)
  const [message, setMessage] = useState('')
  const [turns, setTurns] = useState([])
  const historyRef = useRef(null)
  useEffect(() => {
    const history = historyRef.current
    if (history) history.scrollTop = history.scrollHeight
  }, [turns])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => { api('/agent/status').then(setConfig).catch(f => setError(f.message)) }, [])
  async function submit(event) {
    event.preventDefault()
    if (busy || !message.trim()) return
    setBusy(true); setError('')
    try {
      const question = message.trim()
      const history = turns.slice(-12).map(({ role, content }) => ({ role, content: content.slice(0, 6000) }))
      const answer = await api('/agent/chat', { method: 'POST', body: { message: question, project_id: project?.id, history } })
      setTurns(prev => [...prev, { role: 'user', content: question }, { role: 'assistant', content: answer.message, proposals: answer.proposals }])
      setMessage('')
    } catch (failure) { setError(failure.message) }
    finally { setBusy(false) }
  }
  return <div className="details">
    <p className="muted">{project?.name || '프로젝트 홈'}{config?.model && ' · ' + config.model}</p>
    {config && !config.enabled && <p role="status">서버의 OPENAI_MODEL을 설정하면 공통 LLM을 사용할 수 있습니다.</p>}
    {!!turns.length && <div className="agent-history" ref={historyRef} tabIndex={0} role="log" aria-label="대화 내역">
    {turns.map((turn, i) => <section className={'agent-turn ' + turn.role} key={i}><strong>{turn.role === 'user' ? '나' : 'AI 에이전트'}</strong>
      <p>{turn.content}</p>{turn.proposals?.map((action, j) => <Proposal key={j} action={action} changed={changed} openToken={openToken} logout={logout}
        record={content => setTurns(prev => [...prev, { role: 'assistant', content }])} />)}</section>)}
    </div>}
    <form onSubmit={submit} className="form">
      <label>요청<textarea required maxLength={6000} rows={3} value={message} onChange={e => setMessage(e.target.value)} placeholder="이번 달 마감할 작업을 담당자별로 정리해 줘." /></label>
      <button className="button primary" disabled={!config?.enabled || busy || !message.trim()}>{busy ? '처리 중…' : '보내기'}</button>
    </form>
    {error && <p role="alert" className="error">{error}</p>}
  </div>
}
