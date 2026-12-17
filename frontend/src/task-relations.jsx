import React, { useState } from 'react'
import { api } from './api'
import { t as tr } from './i18n'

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
