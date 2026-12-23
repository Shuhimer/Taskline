import { isGroup, isWorkLeaf, progressLabel, subtaskRanges } from './task-kind'
import React from 'react'
import { Plus, Ban, Check, GripVertical, GitBranch, Search, UsersRound, ChevronRight, ClipboardList, ChevronDown } from 'lucide-react'
import { t } from './i18n'
import { Badges, orderProps } from './insights'
import { useState, useRef, useEffect } from 'react'
import { textMatcher } from './search'
import { useTaskScreenDetails } from './task-screen'
import { visibleGroupHues, randomGroupHues } from './wbs-colors'
import { GroupIcon, Avatar, Empty, Progress, TaskStatus, priorityLabels, statuses, taskCode } from './ui'
import { Description, WbsCalendar } from './lazy'

export function ActionButtons({ task, user, onAction, busy, detail = false }) {
  if (!isWorkLeaf(task) || user.guest) return null
  if (task.status === 'todo') {
    return <div className="task-actions">
      <button className="task-action claim" disabled={busy} onClick={() => onAction(task.id, 'claim')}><Plus size={15} />{t(" Claim task")}</button>
      <button className="task-action reject" disabled={busy} onClick={() => onAction(task.id, 'reject')}><Ban size={14} />{t(" Rejected")}</button>
    </div>
  }
  if (task.status === 'doing' && task.assignee_id === user.id) {
    return <div className="task-actions">
      <button className="task-action complete" disabled={busy} onClick={() => onAction(task.id, 'complete')}><Check size={15} />{t(" Complete")}</button>
      <button className="task-action release" disabled={busy} onClick={() => onAction(task.id, 'release')}>{t("Release")}</button>
      {detail && <button className="task-action reject" disabled={busy} onClick={() => onAction(task.id, 'reject')}><Ban size={14} />{t(" Rejected")}</button>}
    </div>
  }
  return null
}

export function canDropTask(task, user, status) {
  if (!isWorkLeaf(task) || user.guest) return false
  const ownWork = task.status === 'doing' && task.assignee_id === user.id
  return { done: ownWork, todo: ownWork, doing: task.status === 'todo', rejected: task.status === 'todo' || ownWork }[status]
}

export function TaskCard({ task, parent, user, onAction, busy, openTask, canDrag, dragging, startDrag, endDrag }) {
  return (
    <article data-overdue={task.overdue} className={'task-card' + (dragging ? ' dragging' : '')} draggable={canDrag}
      onDragStart={(event) => {
        if (!canDrag) { event.preventDefault(); return }
        event.dataTransfer.effectAllowed = 'move'
        event.dataTransfer.setData('text/plain', taskCode(task.id))
        startDrag(task.id)
      }}
      onDragEnd={endDrag}>
      <div className="card-meta"><span className="task-code">{taskCode(task.id)}</span>
        <span className="card-badges"><span className={'priority ' + task.priority}><i />{priorityLabels[task.priority]}</span>
          {canDrag && <GripVertical className="drag-grip" size={16} aria-hidden="true" />}</span>
      </div>
      <button className="card-title" onClick={() => openTask(task.id)}>{task.title}</button>
      <Badges task={task} />
      {task.due_date && <small className="due-tag">{t("Due ")}{task.due_date}</small>}
      {parent && <div className="card-parent"><GitBranch size={14} /><span>{parent.title}</span></div>}
      {task.description && <Description preview className="card-description">{task.description}</Description>}
      {task.status === 'doing' && <div className="card-progress">
        <span>{t("Progress")}</span>
        <Progress value={task.progress} label={task.title + t(" Progress")} />
        <strong>{task.progress}%</strong>
      </div>}
      <div className="card-footer">
        <div className="assignee">
          {task.assignee_name ? <><Avatar name={task.assignee_name} id={task.assignee_id} /><span>{task.assignee_name}</span></> : <span className="unassigned">{t("Unassigned")}</span>}
        </div>
        <ActionButtons task={task} user={user} onAction={onAction} busy={busy} />
      </div>
    </article>
  )
}

export function Board({ onScreenDetails, tasks, byId, user, onAction, busyId, openTask, newTask, openTasks }) {
  const [search, setSearch] = useState('')
  const [mine, setMine] = useState(false)
  const [dragging, setDragging] = useState(null)
  const [hoverTarget, setHoverTarget] = useState(null)
  const draggedId = useRef(null)
  const matchesText = textMatcher(search)
  const leaves = tasks.filter((task) => isWorkLeaf(task) && (task.status === 'todo' || task.status === 'doing') && (!mine || task.assignee_id === user.id) &&
    matchesText(task.title, task.description, task.assignee_name, taskCode(task.id), byId.get(task.parent_id)?.title))
  const columns = statuses.slice(0, 2).map(status => ({ ...status, cards: leaves.filter(task => task.status === status.id) }))
  const archive = statuses.slice(2).map(status => ({ ...status, count: tasks.filter(task => isWorkLeaf(task) && task.status === status.id).length }))
  useTaskScreenDetails(onScreenDetails, {
    view: 'board', search: search.slice(0, 500), mine_only: mine,
    ...Object.fromEntries(archive.map(({ id, count }) => [id + '_count', count])),
  }, columns.flatMap(column => column.cards))

  function startDrag(id) {
    draggedId.current = id
    setDragging(id)
  }

  function endDrag() {
    draggedId.current = null
    setDragging(null)
    setHoverTarget(null)
  }

  function drop(event, status) {
    const task = byId.get(draggedId.current)
    if (busyId !== null || !canDropTask(task, user, status)) return
    event.preventDefault()
    endDrag()
    onAction(task.id, { done: 'complete', rejected: 'reject', doing: 'claim', todo: 'release' }[status])
  }

  function dropProps(status) {
    return {
      onDragOver(event) {
        if (busyId !== null || !canDropTask(byId.get(draggedId.current), user, status)) return
        event.preventDefault()
        event.dataTransfer.dropEffect = 'move'
        setHoverTarget(status)
      },
      onDragLeave(event) {
        if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setHoverTarget(null)
      },
      onDrop: event => drop(event, status),
    }
  }

  return (
    <>
      <div className="view-heading">
        <div><h2>{t("Task board")}</h2><p>{user.guest ? t("Submit a new task.") : t("Drag a task to In progress to claim it, or back to To do to release it.")}</p></div>
        <div className="board-controls">
          <label className="search"><Search size={17} /><input type="search" aria-label={t("Search tasks")} placeholder={t("Search tasks")} value={search} onChange={(event) => setSearch(event.target.value)} /></label>
          {(search.trim() || mine) && <button className="date-link" onClick={() => { setSearch(''); setMine(false) }}>{t("Clear search and My tasks")}</button>}
          <button className={'button secondary filter' + (mine ? ' filter-on' : '')} aria-pressed={mine} onClick={() => setMine(!mine)}><UsersRound size={16} />{t(" My tasks")}</button>
        </div>
      </div>
      <div className="kanban">
        {columns.map(({ id, label, icon: Icon, cards }) => {
          return <section className={'kanban-column ' + id + (hoverTarget === id ? ' drop-over' : '')} {...dropProps(id)} key={id} aria-label={label}>
            <div className="column-heading"><Icon size={19} /><h3>{label}</h3><span>{cards.length}</span></div>
            <div className="column-items" role="region" aria-label={label + t(' cards')} tabIndex={0}>
              {cards.map((task) => <TaskCard key={task.id} task={task} parent={byId.get(task.parent_id)} user={user}
                onAction={onAction} busy={busyId === task.id} openTask={openTask}
                canDrag={busyId === null && canDropTask(task, user, 'rejected')}
                dragging={dragging === task.id} startDrag={startDrag} endDrag={endDrag} />)}
              {!cards.length && <div className="column-empty">{search.trim() || mine ? t("No tasks match your search.") : id === 'todo' ? t("No tasks waiting.") : t("No tasks in progress.")}</div>}
              {id === 'todo' && !search.trim() && !mine && !user.viewer && <button className="column-add" onClick={() => newTask(null)}><Plus size={16} />{t("Add task")}</button>}
            </div>
          </section>
        })}
        <aside className="board-archive" aria-label={t("Done and rejected")}>
          {archive.map(({ id, label, icon: Icon, count }) => {
            const eligible = dragging !== null && canDropTask(byId.get(dragging), user, id)
            const targetClass = eligible ? (hoverTarget === id ? ' drop-over' : ' drop-ready') : dragging !== null ? ' drop-blocked' : ''
            return (
              <button className={'archive-link ' + id + targetClass} key={id} onClick={() => openTasks(id)}
                {...dropProps(id)}>
                <span className="archive-icon"><Icon size={19} /></span>
                <span className="archive-label"><strong>{label}</strong><small>{user.guest ? t("View tasks") : t("Drop card to ") + label}</small></span>
                <span className="archive-count">{count}</span>
                <ChevronRight className="archive-arrow" size={16} />
              </button>
            )
          })}
        </aside>
      </div>
    </>
  )
}

export function branchInfo(tasks) {
  const positions = new Map()
  const children = new Map()
  for (const task of tasks) {
    const siblings = children.get(task.parent_id) ?? []
    siblings.push(task)
    children.set(task.parent_id, siblings)
    const parent = positions.get(task.parent_id)
    positions.set(task.id, {
      depth: parent ? parent.depth + 1 : 0,
      root: parent ? parent.root : task.id,
      hue: parent ? parent.hue : task.group_hue,
      number: parent ? parent.number + '.' + siblings.length : String(siblings.length),
    })
  }
  return { positions, children }
}

export function useBranches(tasks) {
  const [collapsed, setCollapsed] = useState(new Set())
  function toggle(id) {
    setCollapsed((previous) => {
      const next = new Set(previous)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }
  const inScope = new Set(tasks.map(task => task.id))
  const hidden = new Set()
  for (const task of tasks) {
    if (hidden.has(task.parent_id) || (inScope.has(task.parent_id) && collapsed.has(task.parent_id))) hidden.add(task.id)
  }
  return { collapsed, toggle, hidden }
}

export function Tree({ onScreenDetails, move, tasks, info, openTask, newTask, filters }) {
  const [leafOnly, setLeafOnly] = useState(false)
  const { collapsed, toggle, hidden } = useBranches(tasks)
  const rows = tasks.filter(task => leafOnly ? isWorkLeaf(task) : !hidden.has(task.id))
  useTaskScreenDetails(onScreenDetails, { view: 'tree', leaf_only: leafOnly }, rows)
  return (
    <>
      <div className="view-heading"><div><h2>{t("Task tree")}</h2><p>{t("Organize work into a hierarchy and add subtasks.")}</p></div><div className="inline-filters">{filters}<label className="leaf-filter"><input type="checkbox" checked={leafOnly} onChange={e => setLeafOnly(e.target.checked)} />{t("Leaf tasks only")}</label></div></div>
      {!rows.length && <Empty icon={GitBranch} title={t("No tasks to display.")} text={t("Add a task or include done and rejected tasks.")} />}
      <div className="tree-list" role="region" aria-label={t("Task hierarchy")} tabIndex={0}>{tasks.filter(task => task.parent_id === null && (!leafOnly || rows.some(row => info.positions.get(row.id).root === task.id))).map((root) => (
        <section key={root.id} className="tree-group" aria-label={root.title}>
          {rows.filter(task => info.positions.get(task.id).root === root.id).map((task) => {
            const { depth } = info.positions.get(task.id)
            return (
              <div {...orderProps(task,tasks,move)} data-overdue={task.overdue} key={task.id} className={'tree-row' + (depth === 0 ? ' tree-root' : '')} style={{ '--indent': leafOnly ? 0 : Math.min(depth, 8) }}>
                <div className="tree-name">
                  {move && <GripVertical className="order-grip" size={15} aria-hidden="true" />}
                  {task.is_leaf ? <span className="tree-leaf">{isGroup(task) ? <GroupIcon task={task}/> : <ClipboardList size={17} />}</span> :
                    <button className="icon-button tree-toggle" aria-label={task.title + (collapsed.has(task.id) ? t(" Expand") : t(" Collapse"))}
                      aria-expanded={!collapsed.has(task.id)} onClick={() => toggle(task.id)}>
                      {collapsed.has(task.id) ? <ChevronRight size={19} /> : <ChevronDown size={19} />}
                    </button>}
                  {!task.is_leaf && <GroupIcon task={task}/>}
                  <button className="card-title" onClick={() => openTask(task.id)}>{task.title}</button>
                </div>
                <div className="tree-meta"><Badges task={task} />
                  <TaskStatus task={task} status={task.status} /><span className="tree-percent">{progressLabel(task)}</span>
                  <button className="icon-button add-child" title={t("Add subtask")} aria-label={task.title + t(" Add subtask")} disabled={!newTask || (task.is_leaf && ['doing', 'rejected'].includes(task.status))} onClick={() => newTask(task.id)}><Plus size={18} /></button>
                </div>
              </div>
            )
          })}
        </section>
      ))}</div>
    </>
  )
}

export function Wbs({ move, tasks, info, openTask, filters, onScreenDetails, screenCommand }) {
  const [scope, setScope] = useState('')
  useEffect(() => {
    if (!screenCommand || !Object.hasOwn(screenCommand, 'scope_task_id')) return
    const target = screenCommand.scope_task_id
    if (target == null) setScope('')
    else if (tasks.some(task => task.id === target && !task.is_leaf)) setScope(String(target))
  }, [screenCommand])
  const selected = tasks.find((task) => task.id === Number(scope))
  const scoped = selected ? tasks.filter((task) => {
    const number = info.positions.get(task.id).number
    const prefix = info.positions.get(selected.id).number
    return task.id === selected.id || number.startsWith(prefix + '.')
  }) : tasks
  const { collapsed, toggle, hidden } = useBranches(scoped)
  const rows = scoped.filter(task => !hidden.has(task.id))
  const [preferences, setPreferences] = useState(null)
  const lastColors = useRef(null)
  const groupHues = preferences ? visibleGroupHues(rows, info.positions, preferences) : null
  function toggleColors(event) {
    if (event.target.checked) {
      setPreferences(randomGroupHues(rows, info.positions, lastColors.current))
    } else {
      lastColors.current = groupHues
      setPreferences(null)
    }
  }
  const options = (
    <div className="inline-filters"><label className="leaf-filter"><input type="checkbox" checked={!!preferences} onChange={toggleColors}/>{t("Apply colors")}</label>{filters}<label className="scope-label">{t("Scope ")}<span className="select-wrap"><select value={selected ? scope : ''} onChange={(event) => setScope(event.target.value)}>
          <option value="">{t("All tasks")}</option>
          {tasks.filter((task) => !task.is_leaf).map((task) => <option key={task.id} value={task.id}>{info.positions.get(task.id).number} · {task.title}</option>)}
        </select><ChevronDown size={16} /></span></label></div>
  )
  return <React.Suspense fallback={<p role="status" className="muted">{t('Loading…', '불러오는 중…', '読み込み中…')}</p>}><WbsCalendar ranges={subtaskRanges(scoped)} groupHues={groupHues} move={move} options={options} rows={rows} info={info} scopeTaskId={selected?.id ?? null} onScreenDetails={onScreenDetails} screenCommand={screenCommand}
    collapsed={collapsed} toggle={toggle} openTask={openTask} /></React.Suspense>
}

export function Team({ onScreenDetails, tasks, members, user, openTask, filters }) {
  const byUser = new Map()
  for (const task of tasks) {
    if (!isWorkLeaf(task) || task.status === 'todo') continue
    const active = byUser.get(task.assignee_id) ?? []
    active.push(task)
    byUser.set(task.assignee_id, active)
  }
  const roster = [...members]
  for (const [id, items] of byUser) {
    if (!roster.some(member => member.id === id)) roster.push({ id, name: items[0].assignee_name || t("Unassigned") })
  }
  useTaskScreenDetails(onScreenDetails, { view: 'team', leaf_only: true }, roster.flatMap(member => byUser.get(member.id) ?? []))
  return (
    <>
      <div className="view-heading"><div><h2>{t("Team workload")}</h2><p>{t("View tasks and status by assignee in this project.")}</p></div>{filters}</div>
      {!roster.length && <p className="muted">{t("No members assigned to this project.")}</p>}
      <div className="member-grid">
        {roster.map((member) => {
          const active = byUser.get(member.id) ?? []
          return <article className="member-card" key={member.id ?? 'unassigned'}>
            <header><Avatar name={member.name} id={member.id} /><strong>{member.name}{member.id === user.id && <span>{t(" (me)", " (나)", " （自分）")}</span>}</strong>
              <span className="member-count">{active.length}{t(" items")}</span>
            </header>
            {active.length ? <ul>{active.map((task) => <li key={task.id} data-overdue={task.overdue}><button className="card-title" onClick={() => openTask(task.id)}>{task.title}</button><span className="task-code"><TaskStatus status={task.status} /></span></li>)}</ul> :
              <p className="muted">{t("No tasks in progress.")}</p>}
          </article>
        })}
      </div>
    </>
  )
}
