import React, { useEffect, useState } from 'react'
import { api } from './api'

export function AccessSelect({ value }) {
  const [mode, setMode] = useState(String(!!value))
  return <label>프로젝트 공개 범위<select name="public_intake" value={mode} onChange={e => setMode(e.target.value)}>
    <option value="false">승인 멤버 전용</option><option value="true">공개 접수 · 로그인 사용자 누구나 조회 및 등록</option>
  </select>{mode === 'true' && <small className="muted">기존 태스크, 댓글, 첨부파일도 로그인 사용자에게 공개됩니다.</small>}</label>
}

function SaveForm({ children, submit, button }) {
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState(false)
  return <form className="form settings-form" onSubmit={async event => {
    event.preventDefault()
    const values = Object.fromEntries(new FormData(event.currentTarget))
    setBusy(true)
    setMessage('')
    try {
      await submit(values)
      setError(false)
      setMessage('저장했습니다.')
    } catch (failure) { setError(true); setMessage(failure.message) }
    finally { setBusy(false) }
  }}>
    {children}
    <button className="button secondary" disabled={busy}>{button}</button>
    {message && <p role={error ? 'alert' : 'status'} className={error ? 'error' : 'muted'}>{message}</p>}
  </form>
}

export function CreationSettings() {
  const [accounts, setAccounts] = useState([])
  const [error, setError] = useState('')
  const read = () => api('/admin/project-creation').then(setAccounts)
  useEffect(() => { read().catch(e => setError(e.message)) }, [])
  return <div className="details">
    <SaveForm button="권한 저장" submit={async values => {
      await api('/admin/project-creation', { method: 'PUT', body: { email: values.email, allowed: values.allowed === 'true' } })
      await read()
      setError('')
    }}>
      <label>가입한 계정 이메일<input name="email" type="email" required /></label>
      <label>전역 프로젝트 생성 권한<select name="allowed"><option value="true">허용</option><option value="false">해제</option></select></label>
    </SaveForm>
    <h3>생성 권한 보유자</h3>
    {error && <p role="alert">{error}</p>}
    {accounts.map(person => <div className="member-setting" key={person.email}><span>{person.name} · {person.email}</span><small>{person.is_admin ? '전체 관리자' : '생성 허용'}</small></div>)}
  </div>
}

export function MemberSettings({ path, project, members, refresh }) {
  const request = async (endpoint, method, body) => { await api(path + endpoint, { method, body }); await refresh() }
  return <div className="details">
    <SaveForm button="공개 범위 저장" submit={v => request('/access', 'PUT', { public_intake: v.public_intake === 'true' })}>
      <AccessSelect value={project.public_intake} />
    </SaveForm>
    <SaveForm button="멤버 배정 · 권한 변경" submit={v => request('/members', 'POST', v)}>
      <label>가입한 계정 이메일<input type="email" name="email" required /></label>
      <label>프로젝트 역할<select name="role"><option value="developer">개발자</option><option value="admin">프로젝트 관리자</option></select></label>
    </SaveForm>
    <h3>배정된 멤버</h3>
    {members.map(m => <div className="member-setting" key={m.id}><span>{m.name} · {m.role === 'admin' ? '관리자' : '개발자'}</span>
      {m.id === project.owner_id ? <small>소유자</small> : <SaveForm button="배정 해제" submit={() => request('/members/' + m.id, 'DELETE')} />}</div>)}
  </div>
}

export function ScheduleFields({ task }) {
  const [start, setStart] = useState(task?.planned_start || '')
  return <div className="schedule-fields">
    <label>계획 시작일<input name="planned_start" type="date" value={start} onChange={e => setStart(e.target.value)} /></label>
    <label>마감일<input name="due_date" type="date" defaultValue={task?.due_date || ''} min={start || undefined} /></label>
  </div>
}

export function ScheduleForm({ task, path, refresh }) {
  return <SaveForm button="일정 저장" submit={async v => {
    await api(path + '/schedule', { method: 'PUT', body: { planned_start: v.planned_start || null, due_date: v.due_date || null } })
    await refresh()
  }}><ScheduleFields task={task} /></SaveForm>
}
