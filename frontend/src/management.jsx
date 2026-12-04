import React, { useEffect, useRef, useState } from 'react'
import { api } from './api'
import { t as tr } from './i18n'

export function AccessSelect({ value }) {
  const [mode, setMode] = useState(String(!!value))
  return <label>{tr("Project visibility")}<select name="public_intake" value={mode} onChange={e => setMode(e.target.value)}>
    <option value="false">{tr("Approved members only")}</option><option value="true">{tr("Public intake · All signed-in users can view and submit")}</option>
  </select>{mode === 'true' && <small className="muted">{tr("Existing tasks, comments and attachments will also be visible to signed-in users.")}</small>}</label>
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
      const result = await submit(values)
      if (result === false) return
      setError(false)
      setMessage(tr("Saved."))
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
    if (admin && !window.confirm(tr(`${allowed ? "Grant" : "Revoke"} system administrator permission for ${target}?`, `${target} 계정의 전체 관리자 권한을 ${allowed ? "부여" : "해제"}할까요?`, `${target}のシステム管理者権限を${allowed ? "付与" : "解除"}しますか？`))) return
    setBusy(true)
    setNotice(null)
    try {
      const account = await api(admin ? '/admin/administrators' : endpoint, { method: 'PUT', body: { email: target, allowed } })
      if (admin && !allowed && account.id === user.id) { window.location.reload(); return }
      setAccounts(await api(endpoint))
      if (allowed) setEmail('')
      setNotice({ text: tr(`${admin ? "System administrator" : "Project creation"} permission ${allowed ? "granted to" : "revoked from"} ${account.name}.`, `${account.name} 계정의 ${admin ? "전체 관리자" : "프로젝트 생성"} 권한을 ${allowed ? "부여했습니다." : "해제했습니다."}`, `${account.name}の${admin ? "システム管理者" : "プロジェクト作成"}権限を${allowed ? "付与" : "解除"}しました。`) })
    } catch (error) {
      setNotice({ error: true, text: error.message })
    } finally {
      setBusy(false)
    }
  }

  const adminCount = accounts?.filter(account => account.is_admin).length
  return <div className="project-settings creation-settings">
    <section aria-label={tr("Project creation permissions")}>
      <p className="creation-scope">{tr("Multiple system administrators can manage all projects and global permissions.")}</p>
      <form className="form creation-grant" onSubmit={event => {
        event.preventDefault()
        changePermission(email.trim(), true, role)
      }}>
        <label>{tr("Registered account email")}<input type="email" required value={email} disabled={busy} onChange={e => setEmail(e.target.value)} /></label>
        <label>{tr("Permission to grant")}<select value={role} onChange={e => setRole(e.target.value)} disabled={busy}><option value="creator">{tr("Create projects")}</option><option value="admin">{tr("System administrator")}</option></select></label>
        <button className="button primary" disabled={busy}>{tr("Grant permission")}</button>
      </form>
      <h3>{tr("Accounts with global permissions")} {accounts && <small>{accounts.length}{tr("","명","人")}</small>}</h3>
      {accounts ? <table className="settings-members creation-accounts">
        <thead><tr><th scope="col">{tr("Account")}</th><th scope="col">{tr("Current permissions")}</th><th scope="col">{tr("Manage")}</th></tr></thead>
        <tbody>{accounts.map(person => <tr key={person.email}>
          <th scope="row">{person.name}<small>{person.email}</small></th>
          <td><span className="member-role">{person.is_admin ? tr("System administrator") : tr("Create projects")}</span></td>
          <td>{person.is_admin && adminCount === 1 ? <small className="muted">{tr("Last system administrator")}</small> :
            <button className="button secondary" disabled={busy} aria-label={person.name+(person.is_admin ? tr(" Revoke system administrator") : tr(" Revoke project creation permission"))} onClick={() => changePermission(person.email, false, person.is_admin ? 'admin' : 'creator')}>{tr("Revoke permission")}</button>}</td>
        </tr>)}</tbody>
      </table> : !notice && <p role="status">{tr("Loading accounts.")}</p>}
    </section>
    <footer className="project-settings-footer">
      {notice && <span role={notice.error ? 'alert' : 'status'} className={notice.error ? 'error' : 'muted'}>{notice.text}</span>}
      <button type="button" className="button secondary" onClick={close}>{tr("Close")}</button>
    </footer>
  </div>
}

function DirectoryPicker({ path, refresh }) {
  const [query, setQuery] = useState('')
  const [departmentPath, setDepartmentPath] = useState([])
  const [filters, setFilters] = useState({ q: '', department: '' })
  const [people, setPeople] = useState([])
  const [departments, setDepartments] = useState([])
  const [cursor, setCursor] = useState(null)
  const [selected, setSelected] = useState('')
  const [role, setRole] = useState('developer')
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const revision = useRef(0)

  function navigateDepartment(nextPath) {
    setDepartmentPath(nextPath)
    setNotice('')
    setFilters({ q: query.trim(), department: nextPath.at(-1)?.key || '' })
  }

  async function load(next, activeFilters) {
    const request = ++revision.current
    setLoading(true)
    setError('')
    const params = new URLSearchParams()
    if (activeFilters.q) params.set('q', activeFilters.q)
    if (activeFilters.department) params.set('department', activeFilters.department)
    if (next) params.set('cursor', next)
    try {
      const result = await api(path + '/directory' + (params.size ? '?' + params : ''))
      if (request !== revision.current) return
      setPeople(previous => next ? [...previous, ...result.people.filter(person => !previous.some(item => item.key === person.key))] : result.people)
      if (!next) setDepartments(result.departments)
      setCursor(result.next_cursor)
    } catch (failure) { if (request === revision.current) setError(failure.message) }
    finally { if (request === revision.current) setLoading(false) }
  }
  useEffect(() => { setPeople([]); setDepartments([]); setCursor(null); setSelected(''); load(null, filters); return () => { revision.current++ } }, [path, filters])

  async function add(event) {
    event.preventDefault()
    if (!selected || saving) return
    setSaving(true); setError(''); setNotice('')
    try {
      await api(path + '/members', { method: 'POST', body: { directory_key: selected, role } })
      await refresh()
      setNotice(tr('Member added.', '멤버를 추가했습니다.', 'メンバーを追加しました。'))
      setSelected('')
    } catch (failure) { setError(failure.message) }
    finally { setSaving(false) }
  }

  return <div className="directory-picker">
    <form className="form directory-search" onSubmit={event => { event.preventDefault(); setNotice(''); setFilters({ q: query.trim(), department: departmentPath.at(-1)?.key || '' }) }}>
      <label>{tr('Search directory', '디렉터리 검색', 'ディレクトリを検索')}<input value={query} onChange={event => setQuery(event.target.value)} /></label>
      <div aria-label={tr('Current department', '현재 부서', '現在の部署')}>
        <button type="button" className="date-link" disabled={loading || !departmentPath.length} onClick={() => navigateDepartment([])}>{tr('All departments', '전체 부서', 'すべての部署')}</button>
        {departmentPath.map((item, index) => <React.Fragment key={item.key}> / <button type="button" className="date-link" disabled={loading || index === departmentPath.length - 1} onClick={() => navigateDepartment(departmentPath.slice(0, index + 1))}>{item.name}</button></React.Fragment>)}
      </div>
      {!!departments.length && <label>{tr('Browse subdepartments', '하위 부서 보기', '下位部署を表示')}<select value="" disabled={loading} onChange={event => { const child = departments.find(item => item.key === event.target.value); if (child) navigateDepartment([...departmentPath, child]) }}><option value="">{tr('Choose a department', '부서 선택', '部署を選択')}</option>{departments.map(item => <option key={item.key} value={item.key}>{item.name}</option>)}</select></label>}
      <button className="button secondary" disabled={loading}>{tr('Search', '검색', '検索')}</button>
    </form>
    {loading && <p role="status">{tr('Loading directory…', '디렉터리를 불러오는 중입니다…', 'ディレクトリを読み込み中…')}</p>}
    {error && <p className="error" role="alert">{error}</p>}
    {notice && <p className="muted" role="status">{notice}</p>}
    {!loading && !error && !people.length && !cursor && <p className="muted">{tr('No directory results.', '검색 결과가 없습니다.', '検索結果がありません。')}</p>}
    {!!people.length && <form className="form directory-results" onSubmit={add}>
      <fieldset><legend>{tr('Select a person', '사용자 선택', 'ユーザーを選択')}</legend>{people.map(person => <label key={person.key}><input type="radio" name="directory-person" value={person.key} checked={selected === person.key} onChange={() => setSelected(person.key)} /> {person.name} {person.email && <span className="muted">({person.email})</span>}</label>)}</fieldset>
      <label>{tr('Project role')}<select value={role} onChange={event => setRole(event.target.value)}><option value="developer">{tr('Developer')}</option><option value="admin">{tr('Project administrator')}</option></select></label>
      <button className="button secondary" disabled={!selected || saving}>{tr('Add member')}</button>
    </form>}
    {cursor && <button type="button" className="button secondary" disabled={loading} onClick={() => load(cursor, filters)}>{tr('Load more', '더 보기', 'さらに表示')}</button>}
  </div>
}

export function MemberSettings({ close, tags, user, path, project, members, refresh }) {
  const [section, setSection] = useState('general')
  const [dirty, setDirty] = useState(false)
  const [saving, setSaving] = useState(false)
  const [notice, setNotice] = useState(null)
  const [directoryOpen, setDirectoryOpen] = useState(false)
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
      setNotice({text:tr("General settings saved.")})
    } catch (error) {
      setNotice({text:error.message, error:true})
    } finally {
      setSaving(false)
    }
  }
  const request = async (endpoint, method, body) => { await api(path + endpoint, { method, body }); await refresh() }
  return <div className="project-settings">
    <nav aria-label={tr("Project settings sections")} className="settings-navigation">
      {[['general',tr("General")],['members',tr("Members and permissions")],['features',tr("Features")]].map(([id,label]) =>
        <button key={id} type="button" aria-current={section === id ? 'page' : undefined} onClick={() => setSection(id)}>{label}</button>)}
    </nav>
    <section hidden={section !== 'general'}>
      <div className="general-settings-grid">
    <form id="project-general-settings" className="form" onChange={updateDirty} onSubmit={saveGeneral}>
      <fieldset disabled={saving} className="general-fields">
      <label>{tr("Project name")}<input name="name" required maxLength={120} defaultValue={project.name}/></label>
      <label>{tr("Description")}<textarea aria-label={tr("Description")} placeholder={tr("Markdown supported", "Markdown 사용 가능", "Markdown 対応")} name="description" maxLength={2000} defaultValue={project.description}/></label>
      <AccessSelect value={project.public_intake} />
      </fieldset>
    </form>
    <section className="general-tags" aria-label={tr("Project tags")}>
    <h3>{tr("Project tags")} <small>{tags.length}{tr("","개","件")}</small></h3>
    <SaveForm button={tr("Add tag")} submit={v=>request('/tags','POST',v)}><label>{tr("New tag name")}<input name="name" required maxLength={50}/></label></SaveForm>
    {tags.map(tag=><details key={tag.id}><summary>{tag.name}</summary>
      <SaveForm button={tr("Save tag name")} submit={v=>request('/tags/'+tag.id,'PUT',v)}><input aria-label={tr("Tag name")} name="name" required maxLength={50} defaultValue={tag.name}/></SaveForm>
      <SaveForm button={tr("Delete tag")} submit={async()=>{if(!window.confirm(tr("Remove this tag from linked tasks and delete it?"))) return false; await request('/tags/'+tag.id,'DELETE')}}/>
    </details>)}
    </section>
      </div>
    </section>
    <section hidden={section !== 'members'}>
    <h3>{tr("Add member")}</h3>
    <button type="button" className="button secondary" aria-expanded={directoryOpen} onClick={() => setDirectoryOpen(value => !value)}>{directoryOpen ? tr('Close directory', '디렉터리 닫기', 'ディレクトリを閉じる') : tr('Choose from directory', '디렉터리에서 선택', 'ディレクトリから選択')}</button>
    {directoryOpen && <DirectoryPicker path={path} refresh={refresh} />}
    <div className="member-invite"><SaveForm button={tr("Add member")} submit={v => request('/members', 'POST', v)}>
      <label>{tr("Registered account email")}<input type="email" name="email" required /></label>
      <label>{tr("Project role")}<select name="role"><option value="developer">{tr("Developer")}</option><option value="admin">{tr("Project administrator")}</option></select></label>
    </SaveForm></div>
    <h3>{tr("Project members")} <small>{members.length}{tr("","명","人")}</small></h3>
    <table className="settings-members">
      <thead><tr><th scope="col">{tr("Name")}</th><th scope="col">{tr("Current permissions")}</th><th scope="col">{tr("Manage")}</th></tr></thead>
      <tbody>{members.map(m => <tr key={m.id}>
        <th scope="row">{m.name}{m.id === user.id && <small>{tr(" (me)"," (나)","（自分）")}</small>}</th>
        <td><span className="member-role">{m.id === project.owner_id ? tr("Owner","소유자","オーナー") : m.role === 'admin' ? tr("Administrator") : tr("Developer")}</span></td>
        <td>{m.id === project.owner_id ? '—' : <div className="member-actions">
          <SaveForm button={m.role==='admin'?tr("Change to developer"):tr("Change to administrator")} submit={()=>request('/members/'+m.id+'/role','PUT',{role:m.role==='admin'?'developer':'admin'})}/>
          {(user.is_admin || user.id===project.owner_id) && <SaveForm button={tr("Transfer ownership")} submit={async()=>{
            if (!window.confirm(m.name+tr(": transfer project ownership to this member?"))) return false
            await request('/owner','PUT',{user_id:m.id})
          }}/>}
          <SaveForm button={tr("Remove member","배정 해제","メンバーを解除")} submit={() => request('/members/' + m.id, 'DELETE')} />
        </div>}</td>
      </tr>)}</tbody>
    </table>
    </section>
    <section hidden={section !== 'features'} className="roster-feature">
      <h3>{tr("Project features")}</h3>
      <SaveForm button={tr("Save feature settings")} submit={v => request('/features', 'PUT', {roster_enabled: v.roster === 'on', ...(project.documents_available ? {documents_enabled: v.documents === 'on'} : {})})}>
        <label><input type="checkbox" name="roster" defaultChecked={project.roster_enabled}/> {tr("Enable roster")}</label>
        {project.documents_available && <label><input type="checkbox" name="documents" defaultChecked={project.documents_enabled}/> {tr("Enable project documents", "프로젝트 문서 사용", "プロジェクト文書を有効にする")}</label>}
        <small>{tr("View and edit monthly member schedules in the last project tab.")}</small>
      </SaveForm>
    </section>
    <footer className="project-settings-footer">
      {section === 'general' && <>
        {notice && <span role={notice.error ? 'alert' : 'status'} className={notice.error ? 'error' : 'muted'}>{notice.text}</span>}
        <button type="submit" form="project-general-settings" className="button primary" disabled={!dirty || saving}>{saving ? tr("Saving…") : tr("Save")}</button>
      </>}
      <button type="button" className="button secondary" onClick={close}>{tr("Close")}</button>
    </footer>
  </div>
}

export function ScheduleFields({ task }) {
  const [defaultDate] = useState(() => task ? '' : new Date().toLocaleDateString('sv-SE'))
  const [start, setStart] = useState(task?.planned_start || defaultDate)
  return <div className="schedule-fields">
    <label>{tr("Planned start date")}<input name="planned_start" type="date" value={start} onChange={e => setStart(e.target.value)} /></label>
    {task && !task.is_leaf
      ? <label>{tr("Due date · based on subtasks")}<input aria-label={tr("Due date based on subtasks")} readOnly value={task.due_date || tr("Not set")} /></label>
      : <label>{tr("Due date")}<input name="due_date" type="date" defaultValue={task?.due_date || defaultDate} min={start || undefined} /></label>}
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
      setNote({error:true,text:tr("The due date cannot be before the start date.")})
      return
    }
    dirty.current = false
    const version = ++revision.current
    setNote({text:tr("Saving…")})
    queue.current = queue.current.then(async () => {
      try {
        await submit(values)
        if (revision.current===version) setNote({text:tr("Saved.")})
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
    {children}{note && <small role={note.error?'alert':'status'}>{note.text}{note.error && <button type="submit" className="date-link">{tr("Retry","다시 시도","再試行")}</button>}</small>}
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
  return <section className="relation-panel" aria-label={tr("Task relationships")}>
    <h3>{tr("Task relationships")}</h3>
    {editable ? <div className="relation-form">
      <label>{tr("Parent task")}<select aria-label={tr("Parent task")} disabled={busy} value={task.parent_id ?? ''}
        onChange={e=>update('/parent','PUT',{parent_id:e.target.value ? Number(e.target.value) : null})}>
        <option value="">{tr("None · move to top level")}</option>
        {parents.map(item => <option key={item.id} value={item.id}>{info.positions.get(item.id).number} · {item.title}</option>)}
      </select></label>
    </div> : <div><h4>{tr("Parent task")}</h4>{parent ? <button className="date-link" onClick={()=>openTask(parent.id)}>{parent.title}</button> : <p className="muted">{tr("This is a top-level task.")}</p>}</div>}
    <h4>{tr("Subtasks ·")} {children.length}{tr("","개","件")}</h4>
    {children.length ? <ul className="relation-list">{children.map(item => <li key={item.id}>
      <button className="date-link" onClick={()=>openTask(item.id)}>{info.positions.get(item.id).number} · {item.title}</button>
    </li>)}</ul> : <p className="muted">{tr("No subtasks.")}</p>}
    <h4>{tr("Related tasks ·")} {linkedTasks.length}{tr("","개","件")}</h4>
    {linkedTasks.length ? <ul className="relation-list">{linkedTasks.map(item => <li key={item.id} className="member-setting">
      <button className="date-link" onClick={() => openTask(item.id)}>{item.title}</button>
      {editable && <button className="date-link" disabled={busy} aria-label={item.title + tr(" Unlink")} onClick={() => update('/related/' + item.id, 'DELETE')}>{tr("Unlink")}</button>}
    </li>)}</ul> : <p className="muted">{tr("No linked tasks.")}</p>}
    {editable && options.length > 0 && <div className="relation-form">
      <label>{tr("Add related task")}<select aria-label={tr("Related task")} disabled={busy} value="" onChange={e=>update('/related/'+e.target.value,'PUT')}><option value="">{tr("Select task")}</option>{options.map(item => <option key={item.id} value={item.id}>{info.positions.get(item.id).number} · {item.title}</option>)}</select></label>
    </div>}
    {error && <p role="alert" className="error">{error}</p>}
  </section>
}
