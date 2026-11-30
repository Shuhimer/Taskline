import { randomGroupHues, visibleGroupHues } from './wbs-colors'
import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  Link2, ArrowDown, BarChart3, Check, CheckCircle2, ChevronDown, ChevronRight, Circle,
  CircleHelp, ClipboardList, Clock3, Folder, FolderOpen, GitBranch, Layers3, MessageSquare, Paperclip, Ban, Menu,
  CalendarDays, GripVertical, Home, KeyRound, LayoutGrid, LogOut, Plus, Search, Upload, UsersRound, X,
} from 'lucide-react'
import { textMatcher } from './search'
import { api, projectSampleCsv, readImport, validateImport } from './api'
import { Badges, Dashboard, History, ProjectInsight, TagFilters, TaskControls, orderProps, tagMatches } from './insights'
import { Assistant } from './assistant'
import { Roster } from './roster'
import { WbsCalendar } from './calendar'
import { AutoSaveForm, TaskRelations, AccessSelect, CreationSettings, MemberSettings, ScheduleFields, ScheduleForm } from './management'
import './styles.css'

const statuses = [
  { id: 'todo', label: '할 일', icon: Circle },
  { id: 'doing', label: '진행 중', icon: Clock3 },
  { id: 'done', label: '완료', icon: CheckCircle2 },
  { id: 'rejected', label: '반려', icon: Ban },
]
const priorityLabels = { high: '높음', normal: '보통', low: '낮음' }
const tabItems = [
  { id: 'insight', label: '요약', icon: BarChart3 },
  { id: 'board', label: '칸반 보드', icon: LayoutGrid },
  { id: 'tree', label: '태스크 트리', icon: GitBranch },
  { id: 'wbs', label: '간트 차트 (WBS)', icon: BarChart3 },
  { id: 'team', label: '작업 현황', icon: UsersRound },
  { id: 'tasks', label: '전체 태스크', icon: ClipboardList },
]
const taskCode = (id) => 'TASK-' + String(id).padStart(3, '0')

function Brand({ openHome }) {
  const content = <><img src="/mark.svg" alt="" /><span>Taskline</span></>
  return openHome ? <button className="brand brand-home" type="button" aria-label="Taskline 홈" onClick={openHome}>{content}</button> : <div className="brand">{content}</div>
}

function Avatar({ name, id }) {
  const initial = name?.trim().slice(0, 1).toUpperCase() || '?'
  return <span className={'avatar tone-' + ((id ?? 0) % 6)} aria-hidden="true">{initial}</span>
}

function TaskStatus({ status }) {
  const item = statuses.find(({ id }) => id === status)
  return <span className={'status-pill ' + status}><item.icon size={13} />{item.label}</span>
}

function Progress({ value, label }) {
  return <progress className="progress" value={value} max="100" aria-label={label} />
}

function Dialog({ title, children, close, headerAction }) {
  const ref = useRef(null)
  useLayoutEffect(() => {
    const dialog = ref.current
    const trigger = document.activeElement
    dialog.showModal()
    return () => {
      dialog.close()
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus({ preventScroll: true })
    }
  }, [])
  return (
    <dialog ref={ref} aria-labelledby="dialog-title" onCancel={(event) => { event.preventDefault(); close() }}>
      <div className="dialog-heading">
        <h2 id="dialog-title">{title}</h2>{headerAction}
        <button type="button" className="icon-button" onClick={close} aria-label="닫기"><X size={21} /></button>
      </div>
      {children}
    </dialog>
  )
}

function AuthScreen({ onAuth }) {
  const [signup, setSignup] = useState(false)
  const [requiresCode, setRequiresCode] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => { api('/auth/config').then((config) => setRequiresCode(config.signup_code_required)).catch(() => {}) }, [])

  async function submit(event) {
    event.preventDefault()
    const body = Object.fromEntries(new FormData(event.currentTarget))
    setBusy(true)
    setError('')
    try {
      onAuth(await api(signup ? '/auth/register' : '/auth/login', { method: 'POST', body }))
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-intro">
        <Brand />
        <div className="auth-copy">
          <h1>팀의 작업과 진행률을<br />한눈에.</h1>
          <p>프로젝트를 태스크로 나누고, 팀이 맡은 작업을 칸반 보드에서 확인하세요.</p>
        </div>
        <div className="auth-illustration" aria-hidden="true">
          <div><span><GitBranch size={23} /></span><i /><i /></div>
          <div><span><LayoutGrid size={23} /></span><i /><i /></div>
          <div><span><CheckCircle2 size={23} /></span><i /><i /></div>
        </div>
      </section>
      <section className="auth-form-wrap">
        <form className="auth-form form" onSubmit={submit}>
          <h2>{signup ? '계정 만들기' : '로그인'}</h2>
          <p className="muted">{signup ? '팀 워크스페이스에 참여하세요.' : '계정으로 팀 워크스페이스에 접속하세요.'}</p>
          {signup && <label>이름<input name="name" autoComplete="name" maxLength="120" required /></label>}
          <label>이메일<input type="email" name="email" autoComplete="username" placeholder="name@company.com" maxLength="254" required /></label>
          <label>비밀번호<input type="password" name="password" autoComplete={signup ? 'new-password' : 'current-password'} placeholder="8자 이상" minLength="8" maxLength="128" required /></label>
          {signup && requiresCode && <label>가입 코드<input name="signup_code" type="password" maxLength="256" required /></label>}
          {error && <p className="error" role="alert">{error}</p>}
          <button className="button primary" disabled={busy}>{signup ? '가입하기' : '로그인'}</button>
          <button type="button" className="text-button" disabled={busy} onClick={() => { setSignup(!signup); setError('') }}>
            {signup ? '이미 계정이 있어요 · 로그인' : '처음이신가요? 계정 만들기'}
          </button>
        </form>
      </section>
    </main>
  )
}

function NewProject({ close, onCreate }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function submit(event) {
    event.preventDefault()
    const body = Object.fromEntries(new FormData(event.currentTarget))
    setBusy(true)
    setError('')
    try {
      onCreate(await api('/projects', { method: 'POST', body }))
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog title="새 프로젝트" close={() => { if (!busy) close() }}>
      <form className="form" onSubmit={submit}>
        <AccessSelect />
        <label>프로젝트 이름<input name="name" required maxLength="120" placeholder="예: 고객 포털 리뉴얼" autoFocus /></label>
        <label>설명 <span className="muted">(선택)</span><textarea name="description" maxLength="2000" rows="3" /></label>
        {error && <p className="error" role="alert">{error}</p>}
        <div className="form-actions">
          <button type="button" className="button secondary" onClick={close} disabled={busy}>취소</button>
          <button className="button primary" disabled={busy}>프로젝트 만들기</button>
        </div>
      </form>
    </Dialog>
  )
}

function Sidebar({ dashboard, openDashboard, projects, projectId, selectProject, openHome, openProject, openToken, user, logout, mobileOpen, closeMobile }) {
  return (
    <>
      {mobileOpen && <button type="button" className="nav-overlay" aria-label="프로젝트 탐색 닫기" onClick={closeMobile} />}
      <aside className={'sidebar' + (mobileOpen ? ' mobile-open' : '')}>
        <Brand openHome={openHome} />
        <button className={'project-link home-link' + (!dashboard && projectId === null ? ' current' : '')}
          aria-current={!dashboard && projectId === null ? 'page' : undefined} onClick={openHome}><Home size={17} />홈</button>
        <button className={'project-link' + (dashboard ? ' current' : '')} aria-current={dashboard ? 'page' : undefined} onClick={openDashboard}><BarChart3 size={17} />대시보드</button>
        <nav className="project-nav" aria-label="프로젝트">
          <div className="section-label"><span>프로젝트</span>{openProject && <button className="nav-add" aria-label="새 프로젝트" title="새 프로젝트" onClick={openProject}><Plus size={18} /></button>}</div>
          {!projects.length && <p className="nav-empty">등록된 프로젝트가 없습니다.</p>}
          {projects.map((project) => (
            <button key={project.id} title={project.name} className={'project-link' + (projectId === project.id ? ' current' : '')}
              aria-current={projectId === project.id ? 'page' : undefined} onClick={() => selectProject(project.id)}>
              <span className={'project-dot tone-' + (project.id % 6)} /><span>{project.name}</span>
              {projectId === project.id && <ChevronRight size={16} className="project-arrow" />}
            </button>
          ))}
        </nav>
        <div className="sidebar-footer">
          <button className="sidebar-tool" onClick={openToken}><KeyRound size={18} /> API 토큰</button>
          <a href="/api/docs" target="_blank" rel="noreferrer"><CircleHelp size={18} /> API 문서</a>
          <div className="profile">
            <Avatar name={user.name} id={user.id} />
            <div className="profile-name"><strong>{user.name}</strong><span title={user.email}>{user.email}</span></div>
            <button className="nav-add" type="button" onClick={logout} title="로그아웃" aria-label="로그아웃"><LogOut size={17} /></button>
          </div>
        </div>
      </aside>
    </>
  )
}

const isClosed = task => ['done', 'rejected'].includes(task.status)

function IncludeClosed({ checked, change }) {
  return <label className="leaf-filter"><input type="checkbox" checked={checked} onChange={e => change(e.target.checked)} />완료·반려 포함</label>
}

function ActionButtons({ task, user, onAction, busy, detail = false }) {
  if (!task.is_leaf || user.guest) return null
  if (task.status === 'todo') {
    return <div className="task-actions">
      <button className="task-action claim" disabled={busy} onClick={() => onAction(task.id, 'claim')}><Plus size={15} /> 작업 가져오기</button>
      <button className="task-action reject" disabled={busy} onClick={() => onAction(task.id, 'reject')}><Ban size={14} /> 반려</button>
    </div>
  }
  if (task.status === 'doing' && task.assignee_id === user.id) {
    return <div className="task-actions">
      <button className="task-action complete" disabled={busy} onClick={() => onAction(task.id, 'complete')}><Check size={15} /> 완료 처리</button>
      <button className="task-action release" disabled={busy} onClick={() => onAction(task.id, 'release')}>반납</button>
      {detail && <button className="task-action reject" disabled={busy} onClick={() => onAction(task.id, 'reject')}><Ban size={14} /> 반려</button>}
    </div>
  }
  return null
}

function canDropTask(task, user, status) {
  if (!task?.is_leaf || user.guest) return false
  const ownWork = task.status === 'doing' && task.assignee_id === user.id
  return { done: ownWork, todo: ownWork, doing: task.status === 'todo', rejected: task.status === 'todo' || ownWork }[status]
}

function TaskCard({ task, parent, user, onAction, busy, openTask, canDrag, dragging, startDrag, endDrag }) {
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
      {task.due_date && <small className="due-tag">마감 {task.due_date}</small>}
      {parent && <div className="card-parent"><GitBranch size={14} /><span>{parent.title}</span></div>}
      {task.description && <p className="card-description">{task.description}</p>}
      {task.status === 'doing' && <div className="card-progress">
        <span>진행률</span>
        <Progress value={task.progress} label={task.title + ' 진행률'} />
        <strong>{task.progress}%</strong>
      </div>}
      <div className="card-footer">
        <div className="assignee">
          {task.assignee_name ? <><Avatar name={task.assignee_name} id={task.assignee_id} /><span>{task.assignee_name}</span></> : <span className="unassigned">미배정</span>}
        </div>
        <ActionButtons task={task} user={user} onAction={onAction} busy={busy} />
      </div>
    </article>
  )
}

function Board({ tasks, byId, user, onAction, busyId, openTask, newTask, openTasks }) {
  const [search, setSearch] = useState('')
  const [mine, setMine] = useState(false)
  const [dragging, setDragging] = useState(null)
  const [hoverTarget, setHoverTarget] = useState(null)
  const draggedId = useRef(null)
  const matchesText = textMatcher(search)
  const leaves = tasks.filter((task) => task.is_leaf && (!mine || task.assignee_id === user.id) &&
    matchesText(task.title, task.description, task.assignee_name, taskCode(task.id), byId.get(task.parent_id)?.title))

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
        <div><h2>작업 보드</h2><p>{user.guest ? '새 태스크로 할 일을 접수하세요.' : '진행 중으로 끌면 내가 맡고, 할 일로 되돌리면 배정이 해제됩니다.'}</p></div>
        <div className="board-controls">
          <label className="search"><Search size={17} /><input type="search" aria-label="태스크 검색" placeholder="태스크 검색" value={search} onChange={(event) => setSearch(event.target.value)} /></label>
          {(search.trim() || mine) && <button className="date-link" onClick={() => { setSearch(''); setMine(false) }}>검색·내 작업 초기화</button>}
          <button className={'button secondary filter' + (mine ? ' filter-on' : '')} aria-pressed={mine} onClick={() => setMine(!mine)}><UsersRound size={16} /> 내 작업</button>
        </div>
      </div>
      <div className="kanban">
        {statuses.slice(0, 2).map(({ id, label, icon: Icon }) => {
          const cards = leaves.filter((task) => task.status === id)
          return <section className={'kanban-column ' + id + (hoverTarget === id ? ' drop-over' : '')} {...dropProps(id)} key={id} aria-label={label}>
            <div className="column-heading"><Icon size={19} /><h3>{label}</h3><span>{cards.length}</span></div>
            <div className="column-items" role="region" aria-label={label + ' 카드 목록'} tabIndex={0}>
              {cards.map((task) => <TaskCard key={task.id} task={task} parent={byId.get(task.parent_id)} user={user}
                onAction={onAction} busy={busyId === task.id} openTask={openTask}
                canDrag={busyId === null && canDropTask(task, user, 'rejected')}
                dragging={dragging === task.id} startDrag={startDrag} endDrag={endDrag} />)}
              {!cards.length && <div className="column-empty">{search.trim() || mine ? '검색 조건에 맞는 작업이 없습니다.' : id === 'todo' ? '대기 중인 작업이 없습니다.' : '진행 중인 작업이 없습니다.'}</div>}
              {id === 'todo' && !search.trim() && !mine && <button className="column-add" onClick={() => newTask(null)}><Plus size={16} />태스크 추가</button>}
            </div>
          </section>
        })}
        <aside className="board-archive" aria-label="완료·반려">
          {statuses.slice(2).map(({ id, label, icon: Icon }) => {
            const eligible = dragging !== null && canDropTask(byId.get(dragging), user, id)
            const targetClass = eligible ? (hoverTarget === id ? ' drop-over' : ' drop-ready') : dragging !== null ? ' drop-blocked' : ''
            return (
              <button className={'archive-link ' + id + targetClass} key={id} onClick={() => openTasks(id)}
                {...dropProps(id)}>
                <span className="archive-icon"><Icon size={19} /></span>
                <span className="archive-label"><strong>{label}</strong><small>{user.guest ? '태스크 조회' : '카드를 놓아 ' + label}</small></span>
                <span className="archive-count">{tasks.filter((task) => task.is_leaf && task.status === id).length}</span>
                <ChevronRight className="archive-arrow" size={16} />
              </button>
            )
          })}
        </aside>
      </div>
    </>
  )
}

function branchInfo(tasks) {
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

function useBranches(tasks) {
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

function Tree({ move, tasks, info, openTask, newTask, filters }) {
  const [leafOnly, setLeafOnly] = useState(false)
  const { collapsed, toggle, hidden } = useBranches(tasks)
  return (
    <>
      <div className="view-heading"><div><h2>태스크 트리</h2><p>작업을 계층으로 나누고 하위 태스크를 추가하세요.</p></div><div className="inline-filters">{filters}<label className="leaf-filter"><input type="checkbox" checked={leafOnly} onChange={e => setLeafOnly(e.target.checked)} />최하위 태스크만</label></div></div>
      {!tasks.length && <Empty icon={GitBranch} title="표시할 태스크가 없습니다." text="새 태스크를 추가하거나 완료·반려 포함을 켜세요." />}
      <div className="tree-list" role="region" aria-label="태스크 계층 목록" tabIndex={0}>{tasks.filter(task => task.parent_id === null).map((root) => (
        <section key={root.id} className="tree-group" aria-label={root.title}>
          {tasks.filter((task) => info.positions.get(task.id).root === root.id && (leafOnly ? task.is_leaf : !hidden.has(task.id))).map((task) => {
            const { depth } = info.positions.get(task.id)
            return (
              <div {...orderProps(task,tasks,move)} data-overdue={task.overdue} key={task.id} className={'tree-row' + (depth === 0 ? ' tree-root' : '')} style={{ '--indent': leafOnly ? 0 : Math.min(depth, 8) }}>
                <div className="tree-name">
                  {move && <GripVertical className="order-grip" size={15} aria-hidden="true" />}
                  {task.is_leaf ? <span className="tree-leaf"><ClipboardList size={17} /></span> :
                    <button className="icon-button tree-toggle" aria-label={task.title + (collapsed.has(task.id) ? ' 펼치기' : ' 접기')}
                      aria-expanded={!collapsed.has(task.id)} onClick={() => toggle(task.id)}>
                      {collapsed.has(task.id) ? <ChevronRight size={19} /> : <ChevronDown size={19} />}
                    </button>}
                  <button className="card-title" onClick={() => openTask(task.id)}>{task.title}</button>
                </div>
                <div className="tree-meta"><Badges task={task} />
                  <TaskStatus status={task.status} /><span className="tree-percent">{task.progress}%</span>
                  <button className="icon-button add-child" title="하위 태스크 추가" aria-label={task.title + ' 하위 태스크 추가'} disabled={!newTask || (task.is_leaf && ['doing', 'rejected'].includes(task.status))} onClick={() => newTask(task.id)}><Plus size={18} /></button>
                </div>
              </div>
            )
          })}
        </section>
      ))}</div>
    </>
  )
}

function Wbs({ move, tasks, info, openTask, filters }) {
  const [scope, setScope] = useState('')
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
    <div className="inline-filters"><label className="leaf-filter"><input type="checkbox" checked={!!preferences} onChange={toggleColors}/>색상 입히기</label>{filters}<label className="scope-label">조회 범위 <span className="select-wrap"><select value={selected ? scope : ''} onChange={(event) => setScope(event.target.value)}>
          <option value="">전체 태스크</option>
          {tasks.filter((task) => !task.is_leaf).map((task) => <option key={task.id} value={task.id}>{info.positions.get(task.id).number} · {task.title}</option>)}
        </select><ChevronDown size={16} /></span></label></div>
  )
  return <WbsCalendar groupHues={groupHues} move={move} options={options} rows={rows} info={info}
    collapsed={collapsed} toggle={toggle} openTask={openTask} />
}

function Team({ tasks, members, user, openTask, filters }) {
  const byUser = new Map()
  for (const task of tasks) {
    if (!task.is_leaf || task.status === 'todo') continue
    const active = byUser.get(task.assignee_id) ?? []
    active.push(task)
    byUser.set(task.assignee_id, active)
  }
  const roster = [...members]
  for (const [id, items] of byUser) {
    if (!roster.some(member => member.id === id)) roster.push({ id, name: items[0].assignee_name || '미배정' })
  }
  return (
    <>
      <div className="view-heading"><div><h2>작업 현황</h2><p>이 프로젝트에서 담당자별 작업과 상태를 확인하세요.</p></div>{filters}</div>
      {!roster.length && <p className="muted">이 프로젝트에 배정된 멤버가 없습니다.</p>}
      <div className="member-grid">
        {roster.map((member) => {
          const active = byUser.get(member.id) ?? []
          return <article className="member-card" key={member.id ?? 'unassigned'}>
            <header><Avatar name={member.name} id={member.id} /><strong>{member.name}{member.id === user.id && <span> (나)</span>}</strong>
              <span className="member-count">{active.length}개</span>
            </header>
            {active.length ? <ul>{active.map((task) => <li key={task.id} data-overdue={task.overdue}><button className="card-title" onClick={() => openTask(task.id)}>{task.title}</button><span className="task-code"><TaskStatus status={task.status} /></span></li>)}</ul> :
              <p className="muted">진행 중인 작업이 없습니다.</p>}
          </article>
        })}
      </div>
    </>
  )
}

function TaskList({ tasks, clearTags, byId, filter, setFilter, leafOnly, setLeafOnly, openTask, newTask, onAction, busyId }) {
  const [search, setSearch] = useState('')
  const matchesText = textMatcher(search)
  const matches = tasks.filter((task) => (!leafOnly || task.is_leaf)
    && (filter === 'all' || (filter ? task.status === filter : !isClosed(task)))
    && matchesText(task.title, task.description, task.assignee_name, taskCode(task.id), byId.get(task.parent_id)?.title))

  return <>
    <div className="view-heading">
      <div><h2>전체 태스크</h2><p>상위 태스크와 최하위 태스크를 검색하고 조회하세요.</p></div>
      <label className="search"><Search size={17} /><input type="search" aria-label="전체 태스크 검색" placeholder="태스크 검색" value={search} onChange={(event) => setSearch(event.target.value)} /></label>
    </div>
    <div className="task-list-controls">
      <div className="task-filters" aria-label="태스크 상태">
        {[{ id: '', label: '미종료' }, { id: 'all', label: '전체' }, ...statuses].map(({ id, label }) => (
          <button key={id} className={'button secondary filter' + (filter === id ? ' filter-on' : '')} aria-pressed={filter === id} onClick={() => setFilter(id)}>{label}</button>
        ))}
      </div>
      <div className="inline-filters"><span role="status" className="result-count">{matches.length}개 태스크</span><label className="leaf-filter"><input type="checkbox" checked={leafOnly} onChange={(event) => setLeafOnly(event.target.checked)} />최하위 태스크만</label></div>
    </div>
    {matches.length ? <div className="table-card">
      <table className="task-list-table">
        <thead><tr><th scope="col">태스크</th><th scope="col">상위 태스크</th><th scope="col">상태</th><th scope="col">담당자</th></tr></thead>
        <tbody>{matches.map((task) => (
          <tr key={task.id} data-overdue={task.overdue}>
            <td><div className="task-list-name"><span className="task-code">{taskCode(task.id)}</span>
              <button className="card-title" onClick={() => openTask(task.id)}>{task.title}</button><Badges task={task} /></div></td>
            <td><span className="mobile-caption">상위 태스크 </span>{byId.get(task.parent_id)?.title || '없음'}</td>
            <td><TaskStatus status={task.status} /> {onAction && task.is_leaf && isClosed(task) && <button className="date-link" disabled={busyId !== null} onClick={() => onAction(task.id, 'reopen')}>대기열로 복귀</button>}</td>
            <td><span className="mobile-caption">담당자 </span>{task.assignee_name ? <div className="assignee"><Avatar name={task.assignee_name} id={task.assignee_id} />{task.assignee_name}</div> : task.is_leaf ? '미배정' : '—'}</td>
          </tr>
        ))}</tbody>
      </table>
    </div> : byId.size ? <Empty icon={ClipboardList} title="조건에 맞는 태스크가 없습니다." text="다른 검색어나 상태로 다시 조회해 보세요."
      action={<button className="button secondary" onClick={() => { setSearch(''); setFilter(''); setLeafOnly(false); clearTags() }}>조회 조건 초기화</button>} /> :
      <Empty icon={ClipboardList} title="아직 태스크가 없습니다." text="첫 태스크를 등록하면 이곳에서 상태와 담당자를 확인할 수 있습니다."
        action={<button className="button primary" onClick={() => newTask(null)}><Plus size={16} />첫 태스크 등록</button>} />}
  </>
}

function Empty({ icon: Icon, title, text, action }) {
  return <div className="empty-state"><span className="empty-icon"><Icon size={28} /></span><h2>{title}</h2><p>{text}</p>{action}</div>
}

function TaskForm({ tags, tasks, allowParent, kind, initialParent, close, onSubmit }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [parentId, setParentId] = useState(initialParent ? String(initialParent) : '')
  const info = branchInfo(tasks)
  const isImport = kind === 'import'

  const [preview, setPreview] = useState(null)
  const selection = useRef(0)
  function downloadSampleCsv() {
    const url = URL.createObjectURL(new Blob([projectSampleCsv(tasks, info.positions)], {type:'text/csv;charset=utf-8'}))
    const link = document.createElement('a')
    link.href = url
    link.download = 'tasks-example.csv'
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  async function previewFile(file) {
    const version = ++selection.current
    setPreview(null)
    setError('')
    if (!file) return
    try {
      const parsed = await readImport(file)
      validateImport(parsed.tasks)
      if (version === selection.current) setPreview(parsed)
    } catch (failure) {
      if (version === selection.current) setError(failure.message)
    }
  }

  async function submit(event) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setBusy(true)
    setError('')
    try {
      const body = isImport ? { ...preview } : {
        title: form.get('title'),
        description: form.get('description'),
        priority: form.get('priority'),
        tag_ids: form.getAll('tag_ids').map(Number),
        planned_start: form.get('planned_start') || null,
        due_date: form.get('due_date') || null,
      }
      if (parentId) body.parent_id = Number(parentId)
      await onSubmit(body)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog title={isImport ? '태스크 가져오기' : '새 태스크'} close={() => { if (!busy) close() }}>
      <form className="form" onSubmit={submit}>
        {isImport ? <>
          {tasks.length ? <button type="button" className="button secondary" onClick={downloadSampleCsv}><ArrowDown size={16} /> CSV 예제 다운로드</button> :
          <a className="inline-link" href="/tasks-example.csv" download><ArrowDown size={16} /> CSV 예제 다운로드</a>}
          <p className="muted">제목(title)만 필수입니다. 계층을 만들려면 상위 행부터 작성하고 depth에 0(최상위), 1(하위), 2(그 아래)를 입력하세요.</p>
          <p className="muted">시작일(planned_start)과 마감일(due_date)은 2026-12-01처럼 YYYY-MM-DD로 입력하세요. 한 번에 최대 500건이며, 업로드할 때마다 새 태스크가 생성됩니다.</p>
          <label>CSV 또는 JSON 파일<input name="file" type="file" accept=".csv,.json,text/csv,application/json" required onChange={e => previewFile(e.target.files[0])} /></label>
          {preview && <p role="status" className="import-preview">등록 대상 {preview.tasks.length}건 · 파일 내 최상위 {preview.tasks.filter(t => !t.parent_key && !t.depth).length}건 · 하위 {preview.tasks.filter(t => t.parent_key || t.depth).length}건</p>}
        </> : <>
          <label>태스크 제목<input name="title" required maxLength="120" placeholder="예: 로그인 화면 구현" autoFocus /></label>
          <label>설명 <span className="muted">(선택)</span><textarea name="description" rows="3" maxLength="2000" /></label>
          <ScheduleFields />
          <label>우선순위<span className="select-wrap"><select name="priority" defaultValue="normal">
            {Object.entries(priorityLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select><ChevronDown size={16} /></span></label>
          {!!tags.length && <fieldset className="new-task-tags"><legend>태그 (선택)</legend>{tags.map(tag=><label key={tag.id}><input type="checkbox" name="tag_ids" value={tag.id}/>{tag.name}</label>)}</fieldset>}
        </>}
        <label>상위 태스크<span className="select-wrap"><select value={parentId} onChange={(event) => setParentId(event.target.value)}>
          <option value="">{isImport ? '파일에 지정된 계층 사용' : '없음 · 최상위 태스크'}</option>
          {allowParent && tasks.map((task) => <option key={task.id} value={task.id} disabled={task.is_leaf && ['doing', 'rejected'].includes(task.status)}>{info.positions.get(task.id).number} · {task.title}</option>)}
        </select><ChevronDown size={16} /></span></label>
        {error && <p className="error" role="alert">{error}</p>}
        <div className="form-actions">
          <button type="button" className="button secondary" onClick={close} disabled={busy}>취소</button>
          <button className="button primary" disabled={busy || (isImport && !preview)}>{isImport ? '가져오기' : '태스크 만들기'}</button>
        </div>
      </form>
    </Dialog>
  )
}

const commentDate = new Intl.DateTimeFormat('ko-KR', { dateStyle: 'medium', timeStyle: 'short' })

function useDiscussion(path, refresh) {
  const [discussion, setDiscussion] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const revision = useRef(0)

  const load = useCallback(async () => {
    const request = ++revision.current
    try {
      const data = await api(path + '/discussion')
      if (request === revision.current) setDiscussion(data)
    } catch (failure) {
      if (request === revision.current) setError(failure.message)
    }
  }, [path])
  useEffect(() => {
    load()
    const timer = window.setInterval(() => { if (!document.hidden) load() }, 12000)
    return () => { revision.current++; window.clearInterval(timer) }
  }, [load])

  async function submit(event, kind) {
    event.preventDefault()
    const form = event.currentTarget
    const fields = new FormData(form)
    setBusy(kind)
    setError('')
    try {
      if (kind === 'attachments' && fields.get('file').size > 10 * 1024 * 1024) {
        throw new Error('첨부파일은 10MB 이하여야 합니다.')
      }
      await api(path + '/' + kind, {
        method: 'POST', body: kind === 'comments' ? { body: fields.get('body') } : fields,
      })
      form.reset()
      await load()
      await refresh()
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy('')
    }
  }

  return { path, refresh, discussion, busy, load, submit, error, setError }
}

function Attachments({ user, thread }) {
  const { path, refresh, discussion, busy, load, submit, setError } = thread
  return <section className="discussion-section" aria-labelledby="attachments-heading">
      <h3 id="attachments-heading"><Paperclip size={18} /> 첨부파일 <span>{discussion?.attachments.length ?? ''}</span></h3>
      {!!discussion?.attachments.length && <ul className="attachment-list">{discussion.attachments.map((file) => (
        <li key={file.id}><a href={'/api' + path + '/attachments/' + file.id} download>{file.filename}</a><small>{file.size_bytes < 1024 ? file.size_bytes + ' B' : (file.size_bytes / 1024).toLocaleString('ko-KR', { maximumFractionDigits: 1 }) + ' KB'} · {file.uploader_name}</small>
          {file.uploaded_by === user.id && <details><summary>파일 교체</summary><form onSubmit={async e=>{
            e.preventDefault()
            const form=e.currentTarget
            try { await api(path+'/attachments/'+file.id,{method:'PUT',body:new FormData(form)}); form.reset(); await load(); await refresh() }
            catch(failure){setError(failure.message)}
          }}><input type="file" name="file" required aria-label="교체할 파일"/><button className="button secondary">교체 저장</button></form></details>}</li>
      ))}</ul>}
      <form className="attachment-form" onSubmit={(event) => submit(event, 'attachments')}>
        <input name="file" type="file" aria-label="첨부할 파일" required />
        <button className="button secondary" disabled={!!busy}><Upload size={16} /> 첨부</button>
      </form>
    </section>
}

function Comments({ user, thread }) {
  const { path, refresh, discussion, busy, load, submit } = thread
  return <section className="discussion-section" aria-labelledby="comments-heading">
      <h3 id="comments-heading"><MessageSquare size={18} /> 댓글 <span>{discussion?.comments.length ?? ''}</span></h3>
      {discussion && (!discussion.comments.length ? <p className="muted">아직 댓글이 없습니다.</p> :
        <ul className="comment-list">{discussion.comments.map((comment) => (
          <li key={comment.id}><Avatar name={comment.author_name} id={comment.author_id} /><div>
            <div className="comment-meta"><strong>{comment.author_name}</strong><time dateTime={comment.created_at}>{commentDate.format(new Date(comment.created_at))}</time></div>
            <p>{comment.body}</p>
            {comment.author_id === user.id && <details><summary>댓글 수정</summary><AutoSaveForm submit={async v=>{
              await api(path+'/comments/'+comment.id,{method:'PUT',body:{body:v.body}}); await load(); await refresh()
            }}><textarea name="body" aria-label="수정할 댓글" defaultValue={comment.body} required maxLength={2000}/></AutoSaveForm></details>}
          </div></li>
        ))}</ul>)}
      <form className="form comment-form" onSubmit={(event) => submit(event, 'comments')}>
        <textarea name="body" aria-label="댓글 내용" placeholder="의견을 남겨 주세요." required maxLength="2000" rows="2" />
        <button className="button primary" disabled={!!busy}>댓글 등록</button>
      </form>
    </section>
}

function TaskDetails({ data, tasks, info, openTask, refresh, task, user, close, newTask, onAction, busy, path, actionError }) {
  const thread = useDiscussion(path + '/tasks/' + task.id, refresh)
  const [saving,setSaving] = useState(false)
  const [saveNote,setSaveNote] = useState(null)
  async function saveField(field, body) {
    setSaving(true)
    setSaveNote(null)
    try {
      await api(path+'/tasks/'+task.id+'/'+field,{method:'PUT',body})
      await refresh()
      setSaveNote({text:'저장했습니다.'})
    } catch(error) { setSaveNote({text:error.message,error:true}) }
    finally {setSaving(false)}
  }
  const activeLeaf = task.is_leaf && task.status==='doing'
  const [copyStatus, setCopyStatus] = useState('')
  const shareUrl = new URL(path + '?task=' + task.id, location.origin).href
  async function copyLink() {
    try {
      await navigator.clipboard.writeText(shareUrl)
      setCopyStatus('copied')
    } catch { setCopyStatus('manual') }
  }
  const [fullHistory, setFullHistory] = useState(false)
  return (
    <Dialog title={<span className={task.overdue ? 'overdue-title' : undefined}>{task.title}</span>} close={close}
      headerAction={<button className="icon-button task-share" title="태스크 링크 복사" aria-label="태스크 링크 복사" onClick={copyLink}><Link2 size={18}/></button>}>
      <div className="task-detail-body">
      <div className="detail-labels">
        {copyStatus === 'copied' && <small role="status">복사했습니다.</small>}
        {copyStatus === 'manual' && <input aria-label="태스크 공유 링크" readOnly value={shareUrl} autoFocus onFocus={e => e.target.select()} />}
        <span className="task-code">{taskCode(task.id)}</span><TaskStatus status={task.status} />
        {data.tags.filter(tag => task.tag_ids.includes(tag.id)).map(tag => <span className="detail-tag" key={tag.id}>{tag.name}</span>)}
      </div>
      <div className="task-overview">
      <dl className="task-facts">
        <div><dt>담당자</dt><dd>{activeLeaf && data.project.role==='admin' ? <select aria-label="담당자 변경" value={task.assignee_id} disabled={saving}
          onChange={e=>saveField('assignee',{user_id:Number(e.target.value)})}>{data.members.map(m=><option key={m.id} value={m.id}>{m.name}</option>)}</select> : task.assignee_name || '미배정'}</dd></div>
        {task.status !== 'rejected' && <div><dt>진행률</dt><dd><Progress value={task.progress} label="태스크 진행률" />{activeLeaf && !user.guest && task.assignee_id===user.id ?
          <select aria-label="진행률 변경" value={task.progress} disabled={saving} onChange={e=>saveField('progress',{percent:Number(e.target.value)})}>
            {Array.from({length:11},(_,i)=><option key={i} value={i*10}>{i*10}%{i===10?' · 완료':''}</option>)}</select> : Math.round(task.progress)+'%'}</dd>
          {!task.is_leaf && <small>{task.completed} / {task.total}개 완료</small>}</div>}
        {user.guest && <><div><dt>계획 시작일</dt><dd>{task.planned_start || '미정'}</dd></div>
        <div><dt>마감일</dt><dd>{task.due_date || '미정'}{task.overdue && ' · 지연'}</dd></div></>}
      </dl>
      {!user.guest && <div className="detail-schedule">
        <ScheduleForm task={task} path={path + '/tasks/' + task.id} refresh={refresh} />
        {task.overdue && <small>마감 지연</small>}
      </div>}
      </div>
      {saveNote && <small role={saveNote.error ? 'alert' : 'status'}>{saveNote.text}</small>}
      <div className="task-detail-layout"><section className="details detail-main" aria-label="태스크 정보" tabIndex={0}>
        <h3>설명</h3>
        <p className="detail-description">{task.description || '등록된 설명이 없습니다.'}</p>
        {!user.guest && <details><summary>이름·설명 수정</summary><AutoSaveForm submit={async v=>{
          await api(path+'/tasks/'+task.id+'/text',{method:'PUT',body:v}); await refresh()
        }}><label>태스크 이름<input name="title" required maxLength={120} defaultValue={task.title}/></label>
        <label>설명<textarea name="description" maxLength={2000} defaultValue={task.description}/></label></AutoSaveForm></details>}
        <Attachments user={user} thread={thread} />
        {thread.error && <p className="error" role="alert">{thread.error}</p>}
        <div className="schedule-summary">실제 시작 {task.started_at ? commentDate.format(new Date(task.started_at)) : '—'} · 실제 종료 {task.ended_at ? commentDate.format(new Date(task.ended_at)) : '—'}</div>
        {!user.guest && <TaskControls task={task} path={path} data={data} refresh={refresh} close={close} />}
        <TaskRelations task={task} tasks={tasks} info={info} openTask={openTask} editable={!user.guest} base={path + '/tasks/' + task.id} refresh={refresh} />
        </section>
        <section className="details detail-conversation" aria-label="댓글과 변경 이력" tabIndex={0}>
          <Comments user={user} thread={thread} />
          <History key={String(fullHistory)} limit={fullHistory ? 100 : 10} path={path + '/history?task_id=' + task.id} revision={data} />
          <button className="date-link" onClick={() => setFullHistory(!fullHistory)}>{fullHistory ? '최근 10건만 보기' : '전체 변경 이력 보기'}</button>
        </section>
      </div>
      </div>
        <div className="detail-actions">
          {!user.guest && (!task.is_leaf || task.status !== 'rejected') && <button className="button secondary" disabled={task.is_leaf && task.status === 'doing'} onClick={() => newTask(task.id)}><Plus size={16} /> 하위 태스크 추가</button>}
          <ActionButtons task={task} user={user} onAction={onAction} busy={busy} detail />
        </div>
        {actionError && <p className="error" role="alert">{actionError}</p>}
    </Dialog>
  )
}

function AgentButton({ openAgent, expanded }) {
  return <button className="button agent-launch" aria-controls="task-agent-panel" aria-expanded={!!expanded} onClick={openAgent}><MessageSquare size={17} />AI 에이전트</button>
}

function Workspace({ deadline, closeDeadline, reloadProjects, agentOpen, openAgent, project, user, openHome, openNavigation, onExpired }) {
  const [data, setData] = useState(null)
  const [selectedTab, setTab] = useState('board')
  const [tagIds,setTagIds] = useState([])
  const [summaryOpen, setSummaryOpen] = useState(false)
  const [includeClosed, setIncludeClosed] = useState(false)
  const [taskFilter, setTaskFilter] = useState('')
  const [leafOnly, setLeafOnly] = useState(false)
  const [dialog, setDialog] = useState(() => {
    const id = deadline?.id || Number(new URLSearchParams(location.search).get('task'))
    return Number.isSafeInteger(id) && id > 0 ? { kind: 'detail', id } : null
  })
  const [notice, setNotice] = useState(null)
  const [loadError, setLoadError] = useState('')
  const [busyId, setBusyId] = useState(null)
  const revision = useRef(0)
  const actionInFlight = useRef(false)
  const path = '/projects/' + project.id

  const refresh = useCallback(async () => {
    const request = ++revision.current
    try {
      const workspace = await api(path + '?include_closed=true')
      if (request === revision.current) {
        setData(workspace)
        setLoadError('')
      }
    } catch (failure) {
      if (request !== revision.current) return
      if (failure.status === 401) onExpired()
      else { if ([403, 404].includes(failure.status)) setData(null); setLoadError(failure.message) }
    }
  }, [path, onExpired])

  useEffect(() => {
    refresh()
    const timer = window.setInterval(() => { if (!document.hidden) refresh() }, 12000)
    window.addEventListener('focus', refresh)
    window.addEventListener('taskline-change', refresh)
    return () => {
      revision.current++
      window.clearInterval(timer)
      window.removeEventListener('focus', refresh)
      window.removeEventListener('taskline-change', refresh)
    }
  }, [refresh])

  async function onAction(id, action) {
    if (actionInFlight.current) return
    actionInFlight.current = true
    setBusyId(id)
    setNotice(null)
    try {
      await api(path + '/tasks/' + id, { method: 'PATCH', body: { action } })
      setNotice({ message: { claim: '작업을 가져왔습니다.', complete: '작업을 완료했습니다.', release: '작업을 반납했습니다.', reject: '작업을 반려했습니다.', reopen: '할 일 대기열로 복귀했습니다.' }[action] })
    } catch (failure) {
      setNotice({ message: failure.message, error: true })
    } finally {
      await refresh()
      actionInFlight.current = false
      setBusyId(null)
    }
  }

  async function submitTask(body) {
    const importing = dialog.kind === 'import'
    const result = await api(path + (importing ? '/tasks/import' : '/tasks'), { method: 'POST', body })
    setDialog(importing ? null : { kind: 'detail', id: result.id })
    setNotice({ message: importing ? result.count + '개 태스크를 가져왔습니다.' : '태스크를 추가했습니다.' })
    await refresh()
  }

  const newTask = (parentId) => setDialog({ kind: 'new', parentId })
  const openTask = (id) => { setNotice(null); setDialog({ kind: 'detail', id }) }
  function openTasks(status = '') {
    setTaskFilter(status)
    setLeafOnly(!!status)
    setTab('tasks')
  }
  const tab = selectedTab === 'roster' && !data?.project.roster_enabled ? 'board' : selectedTab
  const byId = new Map(data?.tasks.map((task) => [task.id, task]))
  const selectedTags = tagIds.filter(id => data?.tags.some(tag => tag.id === id))
  const matches = tagMatches(data?.tasks ?? [],selectedTags)
  const visibleTasks = matches.tree.filter(task => includeClosed || !isClosed(task))
  async function move(id,target_id,after) {
    try {
      await api(path+'/tasks/'+id+'/order',{method:'PUT',body:{target_id,after}})
      await refresh()
    } catch(e) {setNotice({message:e.message,error:true})}
  }
  useEffect(() => { api(path+'/visit',{method:'POST'}).then(reloadProjects).catch(e=>setLoadError(e.message)) },[path,reloadProjects])
  const guest = data?.project.role === 'guest'
  const actor = { ...user, guest }
  const closedFilter = <IncludeClosed checked={includeClosed} change={setIncludeClosed} />
  const current = dialog?.kind === 'detail' ? byId.get(dialog.id) : null
  const info = data && branchInfo(data.tasks)

  const closeDialog = closeDeadline || (() => {
    const url = new URL(location.href)
    if (url.searchParams.has('task')) {
      url.searchParams.delete('task')
      history.replaceState(history.state, '', url)
    }
    setDialog(null)
  })
  const taskDialogs = data && <>
          {!deadline && dialog?.kind === 'detail' && !current && <Dialog title="태스크 조회" close={closeDialog}><p>태스크를 찾을 수 없습니다.</p></Dialog>}
          {dialog && ['new', 'import'].includes(dialog.kind) && <TaskForm tags={data.tags} key={dialog.kind + ':' + dialog.parentId} tasks={data.tasks} allowParent={!guest} kind={dialog.kind} initialParent={dialog.parentId}
            close={closeDialog} onSubmit={submitTask} />}
          {dialog?.kind === 'members' && data.project.role === 'admin' && <Dialog title="프로젝트 설정" close={closeDialog}><MemberSettings close={closeDialog} tags={data.tags} user={user} path={path} project={data.project} members={data.members} refresh={async () => { await refresh(); await reloadProjects() }} /></Dialog>}
          {current && <TaskDetails data={data} key={current.id} tasks={data.tasks} info={info} openTask={openTask} refresh={refresh} task={current} path={path} actionError={notice?.error ? notice.message : null} user={actor} onAction={onAction} busy={busyId === current.id}
            close={closeDialog} newTask={newTask} />}
  </>
  if (deadline) return taskDialogs && (current || dialog?.kind === 'new') ? taskDialogs :
    <Dialog title="마감 태스크" close={closeDialog}><p role="status">{loadError || (data ? '태스크를 찾을 수 없습니다.' : '태스크를 불러오는 중입니다.')}</p></Dialog>

  return (
    <main id="workspace-content" className="main-area" tabIndex={-1}>
      <header className="topbar">
        <button className="icon-button mobile-nav-toggle" onClick={openNavigation} aria-label="프로젝트 탐색 열기"><Menu size={20} /></button>
        <button className="breadcrumb-home" onClick={openHome}>홈</button><ChevronRight size={15} /><h1>{data?.project.name || project.name}</h1>
        <div className="project-actions">
          <AgentButton expanded={agentOpen} openAgent={openAgent} />
          {data?.project.role === 'admin' && <button className="button secondary" onClick={() => setDialog({ kind: 'members' })}>프로젝트 설정</button>}
          <button className="button secondary" disabled={!data} onClick={() => setDialog({ kind: 'import' })}>가져오기</button>
          <button className="button primary" disabled={!data} onClick={() => newTask(null)}><Plus size={16} /> 새 태스크</button>
        </div>
      </header>
      <div className="workspace project-workspace">
        {loadError && <div className="load-error"><p role="alert">{loadError}</p><button className="button secondary" onClick={refresh}>다시 시도</button></div>}
        {!data && !loadError && <p role="status" className="muted">프로젝트를 불러오는 중입니다.</p>}
        {data && <>

          <div className="workspace-navigation"><nav className="view-tabs" aria-label="프로젝트 보기">
            {(data.project.roster_enabled ? [...tabItems, {id:'roster',label:'근무표',icon:CalendarDays}] : tabItems).map(({ id, label, icon: Icon }) => (
              <button key={id} aria-current={tab === id ? 'page' : undefined} onClick={() => id === 'tasks' ? openTasks() : setTab(id)}><Icon size={18} />{label}</button>
            ))}
          </nav>
          {tab !== 'roster' && tab !== 'insight' && <TagFilters key={tab} tags={data.tags} selected={selectedTags} setSelected={setTagIds} />}
          {tab !== 'roster' && <><button className="summary-toggle" aria-expanded={summaryOpen} aria-controls="workspace-summary" onClick={() => setSummaryOpen(!summaryOpen)}>
            {summaryOpen ? <ChevronDown size={15} /> : <ChevronRight size={15} />}프로젝트 요약 · 진행률 {data.totals.progress}%
          </button>
          <p id="workspace-summary" hidden={!summaryOpen}>{data.project.description && data.project.description + ' · '}집계 대상 {data.totals.total}개 · 진행 중 {data.totals.active}개 · 완료 {data.totals.completed}개</p></>}
          </div>

          {tab === 'insight' && <ProjectInsight path={path} data={data} openTask={openTask} />}
          {tab === 'board' && <Board tasks={matches.direct} byId={byId} user={actor} onAction={onAction} busyId={busyId} openTask={openTask} newTask={newTask} openTasks={openTasks} />}
          {tab === 'tree' && <Tree move={guest ? null : move} filters={closedFilter} tasks={visibleTasks} info={info} openTask={openTask} newTask={guest ? null : newTask} />}
          {tab === 'wbs' && <Wbs move={guest ? null : move} filters={closedFilter} tasks={visibleTasks} info={info} openTask={openTask} />}
          {tab === 'tasks' && <TaskList clearTags={() => setTagIds([])} tasks={matches.direct} byId={byId} filter={taskFilter} setFilter={setTaskFilter}
            busyId={busyId} onAction={guest ? null : onAction} leafOnly={leafOnly} setLeafOnly={setLeafOnly} openTask={openTask} newTask={newTask} />}
          {tab === 'roster' && <Roster refresh={refresh} path={path} members={data.members} project={data.project} user={user}/>}
          {tab === 'team' && <Team filters={closedFilter} tasks={matches.direct.filter(t=>includeClosed || !isClosed(t))} members={data.members} user={user} openTask={openTask} />}
          {taskDialogs}
        </>}
      </div>
      {notice && <div className={'toast' + (notice.error ? ' toast-error' : '')} role={notice.error ? 'alert' : 'status'}>
        {notice.error ? <CircleHelp size={19} /> : <CheckCircle2 size={19} />}<span>{notice.message}</span>
        <button className="icon-button" onClick={() => setNotice(null)} aria-label="알림 닫기"><X size={17} /></button>
      </div>}
    </main>
  )
}

function ProjectHome({ admin, agentOpen, openAgent, openPermissions, projects, selectProject, openProject, openNavigation, missingProject, error }) {
  const [search, setSearch] = useState('')
  const matchesText = textMatcher(search)
  const matches = projects?.filter(project => matchesText(project.name, project.description))
  return <main id="workspace-content" className="main-area" tabIndex={-1}>
    <header className="topbar">
      <button className="icon-button mobile-nav-toggle" onClick={openNavigation} aria-label="프로젝트 탐색 열기"><Menu size={20} /></button>
      <Home size={17} /><h1>프로젝트</h1>
      <div className="project-actions"><AgentButton expanded={agentOpen} openAgent={openAgent} />{openPermissions && <button className="button secondary" onClick={openPermissions}>전역 권한 관리</button>}{openProject && <button className="button primary" disabled={!projects} onClick={openProject}><Plus size={19} /> 새 프로젝트</button>}</div>
    </header>
    <div className="workspace home-workspace">
      {!!projects?.length && <div className="home-toolbar"><label className="search"><Search size={17} /><input type="search" aria-label="프로젝트 검색" placeholder="이름 또는 설명 검색" value={search} onChange={e => setSearch(e.target.value)} /></label></div>}
      {!!projects?.length && !matches.length && <Empty icon={Search} title="일치하는 프로젝트가 없습니다." action={<button className="button secondary" onClick={() => setSearch('')}>검색 초기화</button>} />}
      {missingProject && <p className="error home-error" role="alert">프로젝트를 찾을 수 없습니다. 아래 목록에서 선택하세요.</p>}
      {projects?.length === 0 && <Empty icon={FolderOpen} title="등록된 프로젝트가 없습니다." text={openProject ? "새 프로젝트를 만들어 시작하세요." : "프로젝트 관리자에게 멤버 배정을 요청하세요."} />}
      {!projects && !error && <p role="status" className="muted">프로젝트를 불러오는 중입니다.</p>}
      {!!matches?.length && <div className="home-projects">
        {matches.map((project) => (
          <button key={project.id} className="home-project" onClick={() => selectProject(project.id)}>
            <span className={'project-emblem tone-' + (project.id % 6)}><Folder size={22} /></span>
            <span className="home-project-text"><strong>{project.name}</strong><small>최하위 작업 {project.leaf_count ?? 0}개</small>
              <span className="home-work-counts"><b>미접수 할 일 {project.todo ?? 0}개</b><b>진행 중 {project.doing ?? 0}개</b></span>{project.description && <span>{project.description}</span>}</span>
            <ChevronRight size={17} className="home-project-arrow" />
          </button>
        ))}
      </div>}
    </div>
  </main>
}

function TokenDialog({ close, onExpired }) {
  const [details, setDetails] = useState(null)
  const [token, setToken] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')

  function handleError(failure) {
    if (failure.status === 401) onExpired()
    else setError(failure.message)
  }

  useEffect(() => {
    api('/auth/token').then(setDetails).catch((failure) => {
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    })
  }, [onExpired])

  async function changeToken(method) {
    const revoking = method === 'DELETE'
    setBusy(true)
    setError('')
    setMessage('')
    try {
      const result = await api('/auth/token', revoking ? { method } : { method, body: {} })
      setDetails({ expires_at: result?.expires_at || null })
      setToken(result?.token || '')
      if (revoking) setMessage('API 토큰을 폐기했습니다.')
    } catch (failure) {
      handleError(failure)
    } finally {
      setBusy(false)
    }
  }

  async function copyToken() {
    try {
      await navigator.clipboard.writeText(token)
      setMessage('API 토큰을 복사했습니다.')
    } catch {
      setMessage('토큰 입력란에서 값을 직접 복사하세요.')
    }
  }

  const mcpConfig = `[mcp_servers.taskline]\nurl = "${window.location.origin}/api/mcp"\nbearer_token_env_var = "TASKLINE_API_TOKEN"`

  async function copyMcpConfig() {
    try {
      await navigator.clipboard.writeText(mcpConfig)
      setMessage('MCP 설정을 복사했습니다.')
    } catch {
      setMessage('MCP 설정 입력란에서 내용을 직접 복사하세요.')
    }
  }

  return <Dialog title="API 토큰" close={() => { if (!busy) close() }}>
    <div className="form">
      <p className="muted">외부 도구의 Authorization 헤더에 Bearer 토큰으로 넣으세요. 발급한 토큰은 90일 동안 사용할 수 있습니다.</p>
      <details className="agent-connect-guide" open><summary>외부 에이전트 연결 가이드</summary>
        <ol>
          <li>이 창에서 발급한 토큰을 에이전트 실행 환경의 <code>TASKLINE_API_TOKEN</code>에 저장하세요.</li>
          <li>클라이언트에서 <strong>Streamable HTTP</strong>를 선택하고 아래 서버 주소를 등록하세요. 인증은 Bearer를 선택해 저장한 토큰을 연결하세요.</li>
        </ol>
        <label>MCP 서버 주소<input readOnly value={window.location.origin+'/api/mcp'} onFocus={event => event.target.select()}/></label>
        <label>Codex 설정 파일에 추가<textarea value={mcpConfig} readOnly rows={3} onFocus={event => event.target.select()} /></label>
        <div><button className="button secondary" type="button" onClick={copyMcpConfig}>MCP 설정 복사</button></div>
        <p>설정을 다시 불러온 뒤 <code>projects</code> 도구를 실행하세요. 접근 가능한 프로젝트 목록이 반환되면 연결된 것입니다.</p>
        <p>REST 연동 주소는 <code>{window.location.origin}/api</code>입니다. 같은 토큰을 <code>Authorization: Bearer</code> 헤더에 사용하세요. <a href="/api/docs" target="_blank" rel="noreferrer">API 문서 열기</a></p>
      </details>
      {details?.expires_at && <p className="muted">만료일 {commentDate.format(new Date(details.expires_at))}. 새 토큰을 발급하면 기존 토큰은 즉시 폐기됩니다.</p>}
      {token && <div className="token-result">
        <label>발급된 토큰<input value={token} readOnly onFocus={(event) => event.target.select()} /></label>
        <button className="button secondary" onClick={copyToken}>복사</button>
        <p className="muted">이 창을 닫기 전에 복사하여 연동 도구의 비밀 저장소에 보관하세요.</p>
      </div>}
      {message && <p className="muted" role="status">{message}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <div className="form-actions">
        {details?.expires_at && <button className="button secondary" disabled={busy} onClick={() => changeToken('DELETE')}>토큰 폐기</button>}
        {details && <button className="button primary" disabled={busy} onClick={() => changeToken('POST')}>{details.expires_at ? '토큰 재발급' : '토큰 발급'}</button>}
      </div>
    </div>
  </Dialog>
}

function projectFromLocation() {
  const match = /^\/projects\/([1-9]\d*)\/?$/.exec(window.location.pathname)
  return match ? Number(match[1]) : null
}

function SignedIn({ user, onExpired }) {
  const [projects, setProjects] = useState(null)
  const [active, setActive] = useState(projectFromLocation)
  const [dashboard, setDashboard] = useState(() => location.pathname === '/dashboard')
  const [deadline, setDeadline] = useState(null)
  const [dashboardRevision, setDashboardRevision] = useState(0)
  const [permissions, setPermissions] = useState(false)
  const [creating, setCreating] = useState(false)
  const [agentOpen, setAgentOpen] = useState(null)
  const [tokenOpen, setTokenOpen] = useState(false)
  const [mobileOpen, setMobileOpen] = useState(false)
  const [error, setError] = useState('')
  const projectLoad = useRef(0)

  const load = useCallback(async () => {
    const request = ++projectLoad.current
    try {
      const rows = await api('/projects')
      if (request !== projectLoad.current) return
      setProjects(rows)
      setError('')
    } catch (failure) {
      if (request !== projectLoad.current) return
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    }
  }, [onExpired])
  useEffect(() => { load() }, [load])

  useEffect(() => {
    function onHistory() {
      setDeadline(null)
      setDashboard(location.pathname === '/dashboard')
      load()
      setActive(projectFromLocation())
      setMobileOpen(false)
    }
    window.addEventListener('popstate', onHistory)
    return () => window.removeEventListener('popstate', onHistory)
  }, [load])

  const project = projects?.find(({ id }) => id === active)
  function selectProject(id, showDashboard = false) {
    setDeadline(null)
    setDashboard(showDashboard)
    const path = showDashboard ? '/dashboard' : id === null ? '/' : '/projects/' + id
    if (window.location.pathname !== path) window.history.pushState(null, '', path)
    setActive(id)
    setMobileOpen(false)
  }
  function openHome() {
    selectProject(null)
    load()
  }
  function openProject() {
    if (!projects) return
    setCreating(true)
    setMobileOpen(false)
  }
  function openToken() {
    setTokenOpen(true)
    setMobileOpen(false)
  }
  function onCreate(created) {
    projectLoad.current++
    setProjects((existing) => [...(existing ?? []), created])
    selectProject(created.id)
    setCreating(false)
  }
  async function logout() {
    try {
      await api('/auth/logout', { method: 'POST' })
      window.history.replaceState(null, '', '/')
      onExpired()
    } catch (failure) {
      setError(failure.message)
    }
  }

  return (
    <div className={'app-shell' + (agentOpen ? ' with-agent' : '')}>
      <a className="skip-workspace" href="#workspace-content" onClick={e => {
        e.preventDefault()
        document.getElementById('workspace-content')?.focus()
      }}>본문으로 이동</a>
      <Sidebar dashboard={dashboard} openDashboard={() => selectProject(null, true)} projects={projects ?? []} projectId={project?.id ?? null} selectProject={selectProject} openHome={openHome}
        openProject={user.is_admin || user.can_create ? openProject : null} openToken={openToken} user={user} logout={logout}
        mobileOpen={mobileOpen} closeMobile={() => setMobileOpen(false)} />
      {error && <div className="toast toast-error" role="alert"><span>{error}</span><button className="button secondary" onClick={load}>다시 시도</button></div>}
      {project ? <Workspace reloadProjects={load} agentOpen={agentOpen} openAgent={() => setAgentOpen(open => !open)} key={project.id} project={project} user={user} openHome={openHome}
        openNavigation={() => setMobileOpen(true)} onExpired={onExpired} /> :
        dashboard ? <main id="workspace-content" className="main-area" tabIndex={-1}>
          <header className="topbar"><button className="icon-button mobile-nav-toggle" onClick={()=>setMobileOpen(true)} aria-label="프로젝트 탐색 열기"><Menu size={20}/></button><BarChart3 size={17}/><h1>대시보드</h1><div className="project-actions"><AgentButton expanded={agentOpen} openAgent={()=>setAgentOpen(open=>!open)}/></div></header>
          <div className="workspace"><Dashboard selectProject={selectProject} revision={dashboardRevision} openDeadline={setDeadline}/>
            {deadline && <Workspace key={deadline.id} deadline={deadline} project={deadline.project} reloadProjects={load} user={user} onExpired={onExpired}
              closeDeadline={() => { setDeadline(null); setDashboardRevision(v => v + 1) }} />}</div></main> :
        <ProjectHome admin={user.is_admin} agentOpen={agentOpen} openAgent={() => setAgentOpen(open => !open)} openPermissions={user.is_admin ? () => setPermissions(true) : null} projects={projects} selectProject={selectProject} openProject={user.is_admin || user.can_create ? openProject : null} openNavigation={() => setMobileOpen(true)}
          missingProject={active !== null && !!projects} error={error} />}
      {permissions && <Dialog title="전역 권한 관리" close={() => setPermissions(false)}><CreationSettings user={user} close={() => setPermissions(false)} /></Dialog>}
      {creating && <NewProject close={() => setCreating(false)} onCreate={onCreate} />}
      {agentOpen !== null && <Assistant key={'agent-' + (project?.id ?? 'home')} project={project} visible={agentOpen}
        close={() => { setAgentOpen(false); document.querySelector('.agent-launch')?.focus() }}
        logout={logout} openToken={openToken} changed={() => { load(); window.dispatchEvent(new Event('taskline-change')) }} />}
      {tokenOpen && <TokenDialog close={() => setTokenOpen(false)} onExpired={onExpired} />}
    </div>
  )
}

function App() {
  const [user, setUser] = useState(undefined)
  const [error, setError] = useState('')
  const expire = useCallback(() => setUser(null), [])
  const load = useCallback(async () => {
    setError('')
    try {
      setUser(await api('/auth/me'))
    } catch (failure) {
      if (failure.status === 401) setUser(null)
      else setError(failure.message)
    }
  }, [])
  useEffect(() => { load() }, [load])
  if (error) return <main className="startup"><p role="alert">{error}</p><button className="button primary" onClick={load}>다시 시도</button></main>
  if (user === undefined) return <main className="startup"><Brand /><p role="status">워크스페이스를 불러오는 중입니다.</p></main>
  return user ? <SignedIn user={user} onExpired={expire} /> : <AuthScreen onAuth={setUser} />
}

createRoot(document.getElementById('root')).render(<App />)
