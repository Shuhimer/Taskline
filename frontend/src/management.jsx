import React, { useEffect, useRef, useState } from 'react'
import { api } from './api'

export function AccessSelect({ value }) {
  const [mode, setMode] = useState(String(!!value))
  return <label>프로젝트 공개 범위<select name="public_intake" value={mode} onChange={e => setMode(e.target.value)}>
    <option value="false">승인 멤버 전용</option><option value="true">공개 접수 · 로그인 사용자 누구나 조회 및 등록</option>
  </select>{mode === 'true' && <small className="muted">기존 태스크, 댓글, 첨부파일도 로그인 사용자에게 공개됩니다.</small>}</label>
}

export function SaveForm({ children, submit, button }) {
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

export function CreationSettings({ close, user }) {
  const endpoint = '/admin/project-creation'
  const [accounts, setAccounts] = useState(null)
  const [email, setEmail] = useState('')
  const [role, setRole] = useState('creator')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState(null)

  useEffect(() => {
    let active = true
    api(endpoint).then(rows => { if (active) setAccounts(rows) })
      .catch(error => { if (active) setNotice({ error: true, text: error.message }) })
    return () => { active = false }
  }, [])

  async function changePermission(target, allowed, permission) {
    if (busy) return
    const admin = permission === 'admin'
    if (admin && !window.confirm(target + ' 계정의 전체 관리자 권한을 ' + (allowed ? '부여' : '해제') + '할까요?')) return
    setBusy(true)
    setNotice(null)
    try {
      const account = await api(admin ? '/admin/administrators' : endpoint, { method: 'PUT', body: { email: target, allowed } })
      if (admin && !allowed && account.id === user.id) { window.location.reload(); return }
      setAccounts(await api(endpoint))
      if (allowed) setEmail('')
      setNotice({ text: account.name + (admin ? ' 계정의 전체 관리자 권한을 ' : ' 계정의 프로젝트 생성 권한을 ') + (allowed ? '부여했습니다.' : '해제했습니다.') })
    } catch (error) {
      setNotice({ error: true, text: error.message })
    } finally {
      setBusy(false)
    }
  }

  const adminCount = accounts?.filter(account => account.is_admin).length
  return <div className="project-settings creation-settings">
    <section aria-label="프로젝트 생성 권한">
      <p className="creation-scope">전체 관리자는 여러 명을 지정할 수 있으며, 모든 프로젝트와 전역 권한을 관리합니다.</p>
      <form className="form creation-grant" onSubmit={event => {
        event.preventDefault()
        changePermission(email.trim(), true, role)
      }}>
        <label>가입한 계정 이메일<input type="email" required value={email} disabled={busy} onChange={e => setEmail(e.target.value)} /></label>
        <label>부여할 권한<select value={role} onChange={e => setRole(e.target.value)} disabled={busy}><option value="creator">프로젝트 생성</option><option value="admin">전체 관리자</option></select></label>
        <button className="button primary" disabled={busy}>권한 부여</button>
      </form>
      <h3>전역 권한 보유자 {accounts && <small>{accounts.length}명</small>}</h3>
      {accounts ? <table className="settings-members creation-accounts">
        <thead><tr><th scope="col">계정</th><th scope="col">현재 권한</th><th scope="col">관리</th></tr></thead>
        <tbody>{accounts.map(person => <tr key={person.email}>
          <th scope="row">{person.name}<small>{person.email}</small></th>
          <td><span className="member-role">{person.is_admin ? '전체 관리자' : '프로젝트 생성'}</span></td>
          <td>{person.is_admin && adminCount === 1 ? <small className="muted">마지막 전체 관리자</small> :
            <button className="button secondary" disabled={busy} aria-label={person.name+(person.is_admin ? ' 전체 관리자 해제' : ' 생성 권한 해제')} onClick={() => changePermission(person.email, false, person.is_admin ? 'admin' : 'creator')}>권한 해제</button>}</td>
        </tr>)}</tbody>
      </table> : !notice && <p role="status">계정 목록을 불러오는 중입니다.</p>}
    </section>
    <footer className="project-settings-footer">
      {notice && <span role={notice.error ? 'alert' : 'status'} className={notice.error ? 'error' : 'muted'}>{notice.text}</span>}
      <button type="button" className="button secondary" onClick={close}>닫기</button>
    </footer>
  </div>
}

export function MemberSettings({ close, tags, user, path, project, members, refresh }) {
  const [section, setSection] = useState('general')
  const [dirty, setDirty] = useState(false)
  const [saving, setSaving] = useState(false)
  const [notice, setNotice] = useState(null)
  function updateDirty(event) {
    const values = new FormData(event.currentTarget)
    setDirty(values.get('name') !== project.name || values.get('description') !== project.description ||
      (values.get('public_intake') === 'true') !== project.public_intake)
    setNotice(null)
  }
  async function saveGeneral(event) {
    event.preventDefault()
    if (!dirty || saving) return
    const form = event.currentTarget
    const values = Object.fromEntries(new FormData(form))
    setSaving(true)
    try {
      await request('/settings', 'PUT', {...values, public_intake: values.public_intake === 'true'})
      form.elements.name.value = values.name.trim()
      form.elements.description.value = values.description.trim()
      setDirty(false)
      setNotice({text:'기본 정보를 저장했습니다.'})
    } catch (error) {
      setNotice({text:error.message, error:true})
    } finally {
      setSaving(false)
    }
  }
  const request = async (endpoint, method, body) => { await api(path + endpoint, { method, body }); await refresh() }
  return <div className="project-settings">
    <nav aria-label="프로젝트 설정 항목" className="settings-navigation">
      {[['general','기본 정보'],['members','멤버 및 권한'],['features','기능관리']].map(([id,label]) =>
        <button key={id} type="button" aria-current={section === id ? 'page' : undefined} onClick={() => setSection(id)}>{label}</button>)}
    </nav>
    <section hidden={section !== 'general'}>
      <div className="general-settings-grid">
    <form id="project-general-settings" className="form" onChange={updateDirty} onSubmit={saveGeneral}>
      <fieldset disabled={saving} className="general-fields">
      <label>프로젝트 이름<input name="name" required maxLength={120} defaultValue={project.name}/></label>
      <label>설명<textarea aria-label="설명" name="description" maxLength={2000} defaultValue={project.description}/></label>
      <AccessSelect value={project.public_intake} />
      </fieldset>
    </form>
    <section className="general-tags" aria-label="프로젝트 태그">
    <h3>프로젝트 태그 <small>{tags.length}개</small></h3>
    <SaveForm button="태그 추가" submit={v=>request('/tags','POST',v)}><label>새 태그 이름<input name="name" required maxLength={50}/></label></SaveForm>
    {tags.map(tag=><details key={tag.id}><summary>{tag.name}</summary>
      <SaveForm button="태그 이름 저장" submit={v=>request('/tags/'+tag.id,'PUT',v)}><input aria-label="태그 이름" name="name" required maxLength={50} defaultValue={tag.name}/></SaveForm>
      <SaveForm button="태그 삭제" submit={async()=>{if(!window.confirm('연결된 작업에서도 이 태그를 해제하고 삭제할까요?')) throw new Error('삭제를 취소했습니다.'); await request('/tags/'+tag.id,'DELETE')}}/>
    </details>)}
    </section>
      </div>
    </section>
    <section hidden={section !== 'members'}>
    <h3>멤버 배정</h3>
    <div className="member-invite"><SaveForm button="멤버 배정" submit={v => request('/members', 'POST', v)}>
      <label>가입한 계정 이메일<input type="email" name="email" required /></label>
      <label>프로젝트 역할<select name="role"><option value="developer">개발자</option><option value="admin">프로젝트 관리자</option></select></label>
    </SaveForm></div>
    <h3>프로젝트 멤버 <small>{members.length}명</small></h3>
    <table className="settings-members">
      <thead><tr><th scope="col">이름</th><th scope="col">현재 권한</th><th scope="col">관리</th></tr></thead>
      <tbody>{members.map(m => <tr key={m.id}>
        <th scope="row">{m.name}{m.id === user.id && <small> (나)</small>}</th>
        <td><span className="member-role">{m.id === project.owner_id ? '소유자' : m.role === 'admin' ? '관리자' : '개발자'}</span></td>
        <td>{m.id === project.owner_id ? '—' : <div className="member-actions">
          <SaveForm button={m.role==='admin'?'개발자로 변경':'관리자로 변경'} submit={()=>request('/members/'+m.id+'/role','PUT',{role:m.role==='admin'?'developer':'admin'})}/>
          {(user.is_admin || user.id===project.owner_id) && <SaveForm button="소유권 이전" submit={async()=>{
            if (!window.confirm(m.name+'에게 프로젝트 소유권을 이전할까요?')) throw new Error('이전을 취소했습니다.')
            await request('/owner','PUT',{user_id:m.id})
          }}/>}
          <SaveForm button="배정 해제" submit={() => request('/members/' + m.id, 'DELETE')} />
        </div>}</td>
      </tr>)}</tbody>
    </table>
    </section>
    <section hidden={section !== 'features'} className="roster-feature">
      <h3>프로젝트 기능</h3>
      <SaveForm button="기능 설정 저장" submit={v => request('/features', 'PUT', {roster_enabled: v.roster === 'on'})}>
        <label><input type="checkbox" name="roster" defaultChecked={project.roster_enabled}/> 근무표 활성화</label>
        <small>프로젝트 마지막 탭에서 멤버별 월간 근무 일정을 확인하고 입력합니다.</small>
      </SaveForm>
    </section>
    <footer className="project-settings-footer">
      {section === 'general' && <>
        {notice && <span role={notice.error ? 'alert' : 'status'} className={notice.error ? 'error' : 'muted'}>{notice.text}</span>}
        <button type="submit" form="project-general-settings" className="button primary" disabled={!dirty || saving}>{saving ? '저장 중…' : '저장'}</button>
      </>}
      <button type="button" className="button secondary" onClick={close}>닫기</button>
    </footer>
  </div>
}

export function ScheduleFields({ task }) {
  const [defaultDate] = useState(() => task ? '' : new Date().toLocaleDateString('sv-SE'))
  const [start, setStart] = useState(task?.planned_start || defaultDate)
  return <div className="schedule-fields">
    <label>계획 시작일<input name="planned_start" type="date" value={start} onChange={e => setStart(e.target.value)} /></label>
    {task && !task.is_leaf
      ? <label>마감일 · 하위 기준<input aria-label="하위 태스크 기준 마감일" readOnly value={task.due_date || '미정'} /></label>
      : <label>마감일<input name="due_date" type="date" defaultValue={task?.due_date || defaultDate} min={start || undefined} /></label>}
  </div>
}

export function AutoSaveForm({ children, submit }) {
  const queue = useRef(Promise.resolve())
  const dirty = useRef(false)
  const revision = useRef(0)
  const [note,setNote] = useState(null)
  function save(form) {
    if (!dirty.current) return
    if (!form.reportValidity()) return
    const values = Object.fromEntries(new FormData(form))
    if (values.planned_start && values.due_date && values.planned_start > values.due_date) {
      setNote({error:true,text:'마감일은 시작일보다 빠를 수 없습니다.'})
      return
    }
    dirty.current = false
    const version = ++revision.current
    setNote({text:'저장 중…'})
    queue.current = queue.current.then(async () => {
      try {
        await submit(values)
        if (revision.current===version) setNote({text:'저장했습니다.'})
      } catch (failure) {
        if (revision.current===version) {
          dirty.current = true
          setNote({error:true,text:failure.message})
        }
      }
    })
  }
  return <form className="form settings-form" onChange={e=>{
    dirty.current=true
    if (e.target.type==='date') save(e.currentTarget)
  }} onBlur={e=>save(e.currentTarget)} onSubmit={e=>{e.preventDefault();save(e.currentTarget)}}>
    {children}{note && <small role={note.error?'alert':'status'}>{note.text}{note.error && <button type="submit" className="date-link">다시 시도</button>}</small>}
  </form>
}

export function ScheduleForm({ task, path, refresh }) {
  return <AutoSaveForm submit={async v => {
    await api(path + '/schedule', { method: 'PUT', body: { planned_start: v.planned_start || null, due_date: v.due_date || null } })
    await refresh()
  }}><ScheduleFields task={task} /></AutoSaveForm>
}

export function TaskRelations({ task, tasks, info, base, editable, refresh, openTask }) {
  const related = new Set(task.related_ids)
  const others = tasks.filter(item => item.id !== task.id)
  const prefix = info.positions.get(task.id).number + '.'
  const parents = others.filter(item => !info.positions.get(item.id).number.startsWith(prefix) &&
    !(item.is_leaf && ['doing', 'rejected'].includes(item.status)))
  const children = info.children.get(task.id) ?? []
  const parent = others.find(item => item.id === task.parent_id)
  const linkedTasks = others.filter(item => related.has(item.id))
  const options = others.filter(item => !related.has(item.id))
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function update(endpoint, method, body) {
    setBusy(true)
    setError('')
    try { await api(base + endpoint, { method, body }); await refresh() }
    catch (failure) { setError(failure.message) }
    finally { setBusy(false) }
  }
  return <section className="relation-panel" aria-label="태스크 관계">
    <h3>태스크 관계</h3>
    {editable ? <div className="relation-form">
      <label>상위 태스크<select aria-label="상위 태스크" disabled={busy} value={task.parent_id ?? ''}
        onChange={e=>update('/parent','PUT',{parent_id:e.target.value ? Number(e.target.value) : null})}>
        <option value="">없음 · 최상위로 이동</option>
        {parents.map(item => <option key={item.id} value={item.id}>{info.positions.get(item.id).number} · {item.title}</option>)}
      </select></label>
    </div> : <div><h4>상위 태스크</h4>{parent ? <button className="date-link" onClick={()=>openTask(parent.id)}>{parent.title}</button> : <p className="muted">최상위 태스크입니다.</p>}</div>}
    <h4>하위 태스크 · {children.length}개</h4>
    {children.length ? <ul className="relation-list">{children.map(item => <li key={item.id}>
      <button className="date-link" onClick={()=>openTask(item.id)}>{info.positions.get(item.id).number} · {item.title}</button>
    </li>)}</ul> : <p className="muted">하위 태스크가 없습니다.</p>}
    <h4>연관 태스크 · {linkedTasks.length}개</h4>
    {linkedTasks.length ? <ul className="relation-list">{linkedTasks.map(item => <li key={item.id} className="member-setting">
      <button className="date-link" onClick={() => openTask(item.id)}>{item.title}</button>
      {editable && <button className="date-link" disabled={busy} aria-label={item.title + ' 연결 해제'} onClick={() => update('/related/' + item.id, 'DELETE')}>연결 해제</button>}
    </li>)}</ul> : <p className="muted">연결된 태스크가 없습니다.</p>}
    {editable && options.length > 0 && <div className="relation-form">
      <label>연관 태스크 추가<select aria-label="연관 태스크" disabled={busy} value="" onChange={e=>update('/related/'+e.target.value,'PUT')}><option value="">태스크 선택</option>{options.map(item => <option key={item.id} value={item.id}>{info.positions.get(item.id).number} · {item.title}</option>)}</select></label>
    </div>}
    {error && <p role="alert" className="error">{error}</p>}
  </section>
}
