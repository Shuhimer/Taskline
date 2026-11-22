import React, { useCallback, useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  ArrowDown, BarChart3, Check, CheckCircle2, ChevronDown, ChevronRight, Circle,
  CircleHelp, ClipboardList, Clock3, Folder, FolderOpen, GitBranch, Layers3, MessageSquare, Paperclip, Ban, Menu,
  GripVertical, Home, KeyRound, LayoutGrid, LogOut, Plus, Search, Upload, UsersRound, X,
} from 'lucide-react'
import { api, readImport } from './api'
import './styles.css'

const statuses = [
  { id: 'todo', label: '할 일', icon: Circle },
  { id: 'doing', label: '진행 중', icon: Clock3 },
  { id: 'done', label: '완료', icon: CheckCircle2 },
  { id: 'rejected', label: '반려', icon: Ban },
]
const priorityLabels = { high: '높음', normal: '보통', low: '낮음' }
const tabItems = [
  { id: 'tasks', label: '전체 태스크', icon: ClipboardList },
  { id: 'board', label: '칸반 보드', icon: LayoutGrid },
  { id: 'tree', label: '태스크 트리', icon: GitBranch },
  { id: 'wbs', label: 'WBS', icon: BarChart3 },
  { id: 'team', label: '팀 작업', icon: UsersRound },
]
const taskCode = (id) => 'TASK-' + String(id).padStart(3, '0')

function Brand() {
  return <div className="brand"><img src="/mark.svg" alt="" /><span>Taskline</span></div>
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

function Dialog({ title, children, close }) {
  const ref = useRef(null)
  useEffect(() => {
    ref.current.showModal()
  }, [])
  return (
    <dialog ref={ref} aria-labelledby="dialog-title" onCancel={(event) => { event.preventDefault(); close() }}>
      <div className="dialog-heading">
        <h2 id="dialog-title">{title}</h2>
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

function Sidebar({ projects, projectId, selectProject, openHome, openProject, openToken, user, logout, mobileOpen, closeMobile }) {
  return (
    <>
      {mobileOpen && <button type="button" className="nav-overlay" aria-label="프로젝트 탐색 닫기" onClick={closeMobile} />}
      <aside className={'sidebar' + (mobileOpen ? ' mobile-open' : '')}>
        <Brand />
        <button className={'project-link home-link' + (projectId === null ? ' current' : '')}
          aria-current={projectId === null ? 'page' : undefined} onClick={openHome}><Home size={17} />홈</button>
        <nav className="project-nav" aria-label="프로젝트">
          <div className="section-label"><span>프로젝트</span><button className="nav-add" aria-label="새 프로젝트" title="새 프로젝트" onClick={openProject}><Plus size={18} /></button></div>
          {!projects.length && <p className="nav-empty">등록된 프로젝트가 없습니다.</p>}
          {projects.map((project) => (
            <button key={project.id} className={'project-link' + (projectId === project.id ? ' current' : '')}
              aria-current={projectId === project.id ? 'page' : undefined} onClick={() => selectProject(project.id)}>
              <span className={'project-dot tone-' + (project.id % 6)} /><span>{project.name}</span>
              {projectId === project.id && <ChevronRight size={16} className="project-arrow" />}
            </button>
          ))}
          <button className="new-project-link" onClick={openProject}><Plus size={16} />프로젝트 추가</button>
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

function Stats({ totals }) {
  return (
    <div className="stats-grid" aria-label="프로젝트 요약">
      <div className="stat-card stat-progress">
        <div className="stat-label"><span className="stat-icon progress-icon"><BarChart3 size={18} /></span> 전체 진행률</div>
        <div className="stat-value">{totals.progress}<span>%</span></div>
        <Progress value={totals.progress} label="전체 진행률" />
      </div>
      <div className="stat-card">
        <div className="stat-label"><span className="stat-icon total-icon"><Layers3 size={18} /></span> 집계 대상</div>
        <div className="stat-value">{totals.total}<span>개</span></div>
      </div>
      <div className="stat-card">
        <div className="stat-label"><span className="stat-icon active-icon"><Clock3 size={18} /></span> 진행 중</div>
        <div className="stat-value">{totals.active}<span>개</span></div>
      </div>
      <div className="stat-card">
        <div className="stat-label"><span className="stat-icon done-icon"><CheckCircle2 size={18} /></span> 완료</div>
        <div className="stat-value">{totals.completed}<span>개</span></div>
      </div>
    </div>
  )
}

function ActionButtons({ task, user, onAction, busy, detail = false }) {
  if (!task.is_leaf) return null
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
  if (!task?.is_leaf) return false
  const ownWork = task.status === 'doing' && task.assignee_id === user.id
  return status === 'done' ? ownWork : task.status === 'todo' || ownWork
}

function TaskCard({ task, parent, user, onAction, busy, openTask, canDrag, dragging, startDrag, endDrag }) {
  return (
    <article className={'task-card' + (dragging ? ' dragging' : '')} draggable={canDrag}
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
      {parent && <div className="card-parent"><GitBranch size={14} /><span>{parent.title}</span></div>}
      {task.description && <p className="card-description">{task.description}</p>}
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
  const query = search.trim().toLocaleLowerCase()
  const leaves = tasks.filter((task) => task.is_leaf && (!mine || task.assignee_id === user.id) &&
    [task.title, task.description, task.assignee_name, taskCode(task.id)].some((value) => value?.toLocaleLowerCase().includes(query)))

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
    onAction(task.id, status === 'done' ? 'complete' : 'reject')
  }

  return (
    <>
      <div className="view-heading">
        <div><h2>작업 보드</h2><p>카드 버튼으로 작업을 맡거나 처리하세요. 완료·반려 영역으로 끌어 놓을 수도 있습니다.</p></div>
        <div className="board-controls">
          <label className="search"><Search size={17} /><input type="search" aria-label="태스크 검색" placeholder="태스크 검색" value={search} onChange={(event) => setSearch(event.target.value)} /></label>
          <button className={'button secondary filter' + (mine ? ' filter-on' : '')} aria-pressed={mine} onClick={() => setMine(!mine)}><UsersRound size={16} /> 내 작업</button>
        </div>
      </div>
      <div className="kanban">
        {statuses.slice(0, 2).map(({ id, label, icon: Icon }) => {
          const cards = leaves.filter((task) => task.status === id)
          return <section className={'kanban-column ' + id} key={id} aria-label={label}>
            <div className="column-heading"><Icon size={19} /><h3>{label}</h3><span>{cards.length}</span></div>
            <div className="column-items">
              {cards.map((task) => <TaskCard key={task.id} task={task} parent={byId.get(task.parent_id)} user={user}
                onAction={onAction} busy={busyId === task.id} openTask={openTask}
                canDrag={busyId === null && canDropTask(task, user, 'rejected')}
                dragging={dragging === task.id} startDrag={startDrag} endDrag={endDrag} />)}
              {!cards.length && <div className="column-empty">{query || mine ? '검색 조건에 맞는 작업이 없습니다.' : id === 'todo' ? '대기 중인 작업이 없습니다.' : '진행 중인 작업이 없습니다.'}</div>}
              {id === 'todo' && !query && !mine && <button className="column-add" onClick={() => newTask(null)}><Plus size={16} />태스크 추가</button>}
            </div>
          </section>
        })}
        <aside className="board-archive" aria-label="완료·반려">
          {statuses.slice(2).map(({ id, label, icon: Icon }) => {
            const eligible = dragging !== null && canDropTask(byId.get(dragging), user, id)
            const targetClass = eligible ? (hoverTarget === id ? ' drop-over' : ' drop-ready') : dragging !== null ? ' drop-blocked' : ''
            return (
              <button className={'archive-link ' + id + targetClass} key={id} onClick={() => openTasks(id)}
                onDragOver={(event) => {
                  if (busyId !== null || !canDropTask(byId.get(draggedId.current), user, id)) return
                  event.preventDefault()
                  event.dataTransfer.dropEffect = 'move'
                  setHoverTarget(id)
                }}
                onDragLeave={(event) => {
                  if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setHoverTarget(null)
                }}
                onDrop={(event) => drop(event, id)}>
                <span className="archive-icon"><Icon size={19} /></span>
                <span className="archive-label"><strong>{label}</strong><small>{eligible ? '여기에 놓기' : '태스크 조회'}</small></span>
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
      number: parent ? parent.number + '.' + siblings.length : String(siblings.length),
    })
  }
  return { positions, children }
}

function Tree({ tasks, info, openTask, newTask }) {
  const [collapsed, setCollapsed] = useState(new Set())
  function toggle(id) {
    setCollapsed((previous) => {
      const next = new Set(previous)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }
  const hidden = new Set()
  for (const task of tasks) {
    if (hidden.has(task.parent_id) || collapsed.has(task.parent_id)) hidden.add(task.id)
  }
  return (
    <>
      <div className="view-heading"><div><h2>태스크 트리</h2><p>작업을 계층으로 나누고 하위 태스크를 추가하세요.</p></div></div>
      {!tasks.length && <Empty icon={GitBranch} title="태스크가 없습니다." text="첫 태스크를 추가해 작업 구조를 만드세요." />}
      {info.children.get(null)?.map((root) => (
        <section key={root.id} className="tree-group" aria-label={root.title}>
          {tasks.filter((task) => info.positions.get(task.id).root === root.id && !hidden.has(task.id)).map((task) => {
            const { depth } = info.positions.get(task.id)
            return (
              <div key={task.id} className={'tree-row' + (depth === 0 ? ' tree-root' : '')} style={{ '--indent': Math.min(depth, 8) }}>
                <div className="tree-name">
                  {task.is_leaf ? <span className="tree-leaf"><ClipboardList size={17} /></span> :
                    <button className="icon-button tree-toggle" aria-label={task.title + (collapsed.has(task.id) ? ' 펼치기' : ' 접기')}
                      aria-expanded={!collapsed.has(task.id)} onClick={() => toggle(task.id)}>
                      {collapsed.has(task.id) ? <ChevronRight size={19} /> : <ChevronDown size={19} />}
                    </button>}
                  <button className="card-title" onClick={() => openTask(task.id)}>{task.title}</button>
                </div>
                <div className="tree-meta">
                  <TaskStatus status={task.status} /><span className="tree-percent">{task.progress}%</span>
                  <button className="icon-button add-child" title="하위 태스크 추가" aria-label={task.title + ' 하위 태스크 추가'} disabled={task.is_leaf && ['doing', 'rejected'].includes(task.status)} onClick={() => newTask(task.id)}><Plus size={18} /></button>
                </div>
              </div>
            )
          })}
        </section>
      ))}
    </>
  )
}

function Wbs({ tasks, totals, info, openTask }) {
  const [scope, setScope] = useState('')
  const selected = tasks.find((task) => task.id === Number(scope))
  const total = selected || totals
  const rows = selected ? tasks.filter((task) => {
    const number = info.positions.get(task.id).number
    const prefix = info.positions.get(selected.id).number
    return task.id === selected.id || number.startsWith(prefix + '.')
  }) : tasks

  return (
    <>
      <div className="view-heading">
        <div><h2>WBS 진행률</h2><p>진행률은 최하위 태스크 중 완료한 비율입니다. 반려된 태스크는 집계에서 제외됩니다.</p></div>
        <label className="scope-label">조회 범위 <span className="select-wrap"><select value={scope} onChange={(event) => setScope(event.target.value)}>
          <option value="">전체 태스크</option>
          {tasks.filter((task) => !task.is_leaf).map((task) => <option key={task.id} value={task.id}>{info.positions.get(task.id).number} · {task.title}</option>)}
        </select><ChevronDown size={16} /></span></label>
      </div>
      <div className="wbs-overview">
        <div><strong>{selected?.title || '프로젝트 전체'}</strong><span>{total.completed} / {total.total}개 완료</span></div>
        <div><Progress value={total.progress} label="조회 범위 진행률" /><strong>{total.progress}%</strong></div>
      </div>
      {!rows.length ? <Empty icon={BarChart3} title="집계할 태스크가 없습니다." text="태스크를 추가하면 WBS에서 진행률을 확인할 수 있습니다." /> :
        <div className="table-card"><table className="wbs-table">
          <thead><tr><th scope="col">WBS</th><th scope="col">태스크</th><th scope="col">상태</th><th scope="col">완료 / 전체</th><th scope="col">진행률</th></tr></thead>
          <tbody>{rows.map((task) => (
            <tr key={task.id}>
              <td className="task-code">{info.positions.get(task.id).number}</td>
              <td><button className="card-title" onClick={() => openTask(task.id)}>{task.title}</button></td>
              <td><TaskStatus status={task.status} /></td>
              <td>{task.total ? <><span className="mobile-caption">완료 / 전체 </span>{task.completed} / {task.total}</> : "집계 제외"}</td>
              <td>{task.total ? <div className="cell-progress"><Progress value={task.progress} label={task.title + ' 진행률'} /><span>{task.progress}%</span></div> : "—"}</td>
            </tr>
          ))}</tbody>
        </table></div>}
    </>
  )
}

function Team({ tasks, members, user, openTask }) {
  const byUser = new Map()
  for (const task of tasks) {
    if (!task.is_leaf || task.status !== 'doing') continue
    const active = byUser.get(task.assignee_id) ?? []
    active.push(task)
    byUser.set(task.assignee_id, active)
  }
  return (
    <>
      <div className="view-heading"><div><h2>팀 작업</h2><p>이 프로젝트에서 팀원이 진행 중인 작업을 확인하세요.</p></div></div>
      <div className="member-grid">
        {members.map((member) => {
          const active = byUser.get(member.id) ?? []
          return <article className="member-card" key={member.id}>
            <header><Avatar name={member.name} id={member.id} /><strong>{member.name}{member.id === user.id && <span> (나)</span>}</strong>
              <span className="member-count">{active.length}개 진행 중</span>
            </header>
            {active.length ? <ul>{active.map((task) => <li key={task.id}><button className="card-title" onClick={() => openTask(task.id)}>{task.title}</button><span className="task-code">{taskCode(task.id)}</span></li>)}</ul> :
              <p className="muted">진행 중인 작업이 없습니다.</p>}
          </article>
        })}
      </div>
    </>
  )
}

function TaskList({ tasks, byId, filter, setFilter, leafOnly, setLeafOnly, openTask, newTask }) {
  const [search, setSearch] = useState('')
  const query = search.trim().toLocaleLowerCase()
  const matches = tasks.filter((task) => (!leafOnly || task.is_leaf)
    && (!filter || task.status === filter)
    && [task.title, task.description, task.assignee_name, taskCode(task.id)].some((value) => value?.toLocaleLowerCase().includes(query)))

  return <>
    <div className="view-heading">
      <div><h2>전체 태스크</h2><p>상위 태스크와 최하위 태스크를 검색하고 조회하세요.</p></div>
      <label className="search"><Search size={17} /><input type="search" aria-label="전체 태스크 검색" placeholder="태스크 검색" value={search} onChange={(event) => setSearch(event.target.value)} /></label>
    </div>
    <div className="task-list-controls">
      <div className="task-filters" aria-label="태스크 상태">
        {[{ id: '', label: '전체' }, ...statuses].map(({ id, label }) => (
          <button key={id} className={'button secondary filter' + (filter === id ? ' filter-on' : '')} aria-pressed={filter === id} onClick={() => setFilter(id)}>{label}</button>
        ))}
      </div>
      <label className="leaf-filter"><input type="checkbox" checked={leafOnly} onChange={(event) => setLeafOnly(event.target.checked)} />최하위 태스크만</label>
    </div>
    {matches.length ? <div className="table-card">
      <table className="task-list-table">
        <thead><tr><th scope="col">태스크</th><th scope="col">상위 태스크</th><th scope="col">상태</th><th scope="col">담당자</th></tr></thead>
        <tbody>{matches.map((task) => (
          <tr key={task.id}>
            <td><div className="task-list-name"><span className="task-code">{taskCode(task.id)}</span>
              <button className="card-title" onClick={() => openTask(task.id)}>{task.title}</button></div></td>
            <td><span className="mobile-caption">상위 태스크 </span>{byId.get(task.parent_id)?.title || '없음'}</td>
            <td><TaskStatus status={task.status} /></td>
            <td><span className="mobile-caption">담당자 </span>{task.assignee_name ? <div className="assignee"><Avatar name={task.assignee_name} id={task.assignee_id} />{task.assignee_name}</div> : task.is_leaf ? '미배정' : '—'}</td>
          </tr>
        ))}</tbody>
      </table>
    </div> : tasks.length ? <Empty icon={ClipboardList} title="조건에 맞는 태스크가 없습니다." text="다른 검색어나 상태로 다시 조회해 보세요."
      action={<button className="button secondary" onClick={() => { setSearch(''); setFilter(''); setLeafOnly(false) }}>조회 조건 초기화</button>} /> :
      <Empty icon={ClipboardList} title="아직 태스크가 없습니다." text="첫 태스크를 등록하면 이곳에서 상태와 담당자를 확인할 수 있습니다."
        action={<button className="button primary" onClick={() => newTask(null)}><Plus size={16} />첫 태스크 등록</button>} />}
  </>
}

function Empty({ icon: Icon, title, text, action }) {
  return <div className="empty-state"><span className="empty-icon"><Icon size={28} /></span><h2>{title}</h2><p>{text}</p>{action}</div>
}

function TaskForm({ tasks, kind, initialParent, close, onSubmit }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [parentId, setParentId] = useState(initialParent ? String(initialParent) : '')
  const info = branchInfo(tasks)
  const isImport = kind === 'import'

  async function submit(event) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setBusy(true)
    setError('')
    try {
      const body = isImport ? await readImport(form.get('file')) : {
        title: form.get('title'),
        description: form.get('description'),
        priority: form.get('priority'),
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
          <label>CSV 또는 JSON 파일<input name="file" type="file" accept=".csv,.json,text/csv,application/json" required autoFocus /></label>
          <p className="muted">파일당 최대 500개. 필수 필드는 <code>key</code>, <code>title</code>이며 <code>parent_key</code>로 상위 태스크를 연결할 수 있습니다.</p>
          <a className="inline-link" href="/tasks-example.csv" download><ArrowDown size={16} /> CSV 예제 다운로드</a>
        </> : <>
          <label>태스크 제목<input name="title" required maxLength="120" placeholder="예: 로그인 화면 구현" autoFocus /></label>
          <label>설명 <span className="muted">(선택)</span><textarea name="description" rows="3" maxLength="2000" /></label>
          <label>우선순위<span className="select-wrap"><select name="priority" defaultValue="normal">
            {Object.entries(priorityLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select><ChevronDown size={16} /></span></label>
        </>}
        <label>상위 태스크<span className="select-wrap"><select value={parentId} onChange={(event) => setParentId(event.target.value)}>
          <option value="">{isImport ? '파일에 지정된 계층 사용' : '없음 · 최상위 태스크'}</option>
          {tasks.map((task) => <option key={task.id} value={task.id} disabled={task.is_leaf && ['doing', 'rejected'].includes(task.status)}>{info.positions.get(task.id).number} · {task.title}</option>)}
        </select><ChevronDown size={16} /></span></label>
        {error && <p className="error" role="alert">{error}</p>}
        <div className="form-actions">
          <button type="button" className="button secondary" onClick={close} disabled={busy}>취소</button>
          <button className="button primary" disabled={busy}>{isImport ? '가져오기' : '태스크 만들기'}</button>
        </div>
      </form>
    </Dialog>
  )
}

const commentDate = new Intl.DateTimeFormat('ko-KR', { dateStyle: 'medium', timeStyle: 'short' })

function Discussion({ path }) {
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
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy('')
    }
  }

  return <>
    <section className="discussion-section" aria-labelledby="attachments-heading">
      <h3 id="attachments-heading"><Paperclip size={18} /> 첨부파일 <span>{discussion?.attachments.length ?? ''}</span></h3>
      {!!discussion?.attachments.length && <ul className="attachment-list">{discussion.attachments.map((file) => (
        <li key={file.id}><a href={'/api' + path + '/attachments/' + file.id} download>{file.filename}</a><small>{file.size_bytes < 1024 ? file.size_bytes + ' B' : (file.size_bytes / 1024).toLocaleString('ko-KR', { maximumFractionDigits: 1 }) + ' KB'} · {file.uploader_name}</small></li>
      ))}</ul>}
      <form className="attachment-form" onSubmit={(event) => submit(event, 'attachments')}>
        <input name="file" type="file" aria-label="첨부할 파일" required />
        <button className="button secondary" disabled={!!busy}><Upload size={16} /> 첨부</button>
      </form>
    </section>
    <section className="discussion-section" aria-labelledby="comments-heading">
      <h3 id="comments-heading"><MessageSquare size={18} /> 댓글 <span>{discussion?.comments.length ?? ''}</span></h3>
      {discussion && (!discussion.comments.length ? <p className="muted">아직 댓글이 없습니다.</p> :
        <ul className="comment-list">{discussion.comments.map((comment) => (
          <li key={comment.id}><Avatar name={comment.author_name} id={comment.author_id} /><div>
            <div className="comment-meta"><strong>{comment.author_name}</strong><time dateTime={comment.created_at}>{commentDate.format(new Date(comment.created_at))}</time></div>
            <p>{comment.body}</p>
          </div></li>
        ))}</ul>)}
      <form className="form comment-form" onSubmit={(event) => submit(event, 'comments')}>
        <textarea name="body" aria-label="댓글 내용" placeholder="의견을 남겨 주세요." required maxLength="2000" rows="2" />
        <button className="button primary" disabled={!!busy}>댓글 등록</button>
      </form>
    </section>
    {error && <p className="error" role="alert">{error}</p>}
  </>
}

function TaskDetails({ task, parent, user, close, newTask, onAction, busy, path, actionError }) {
  return (
    <Dialog title={task.title} close={close}>
      <div className="details">
        <div className="detail-labels"><span className="task-code">{taskCode(task.id)}</span><TaskStatus status={task.status} /></div>
        {parent && <div className="card-parent"><GitBranch size={16} /><span>{parent.title}</span></div>}
        {task.description && <p className="detail-description">{task.description}</p>}
        {task.status !== 'rejected' && <div className="detail-progress"><span>{task.completed} / {task.total}개 완료</span><Progress value={task.progress} label="태스크 진행률" /><strong>{task.progress}%</strong></div>}
        <div className="assignee">{task.assignee_name ? <><Avatar name={task.assignee_name} id={task.assignee_id} />{task.assignee_name}</> : task.is_leaf && <span>미배정</span>}</div>
        <div className="detail-actions">
          {(!task.is_leaf || task.status !== 'rejected') && <button className="button secondary" disabled={task.is_leaf && task.status === 'doing'} onClick={() => newTask(task.id)}><Plus size={16} /> 하위 태스크 추가</button>}
          <ActionButtons task={task} user={user} onAction={onAction} busy={busy} detail />
        </div>
        {actionError && <p className="error" role="alert">{actionError}</p>}
        <Discussion key={task.id} path={path + '/tasks/' + task.id} />
      </div>
    </Dialog>
  )
}

function Workspace({ project, user, openHome, openNavigation, onExpired }) {
  const [data, setData] = useState(null)
  const [tab, setTab] = useState('tasks')
  const [taskFilter, setTaskFilter] = useState('')
  const [leafOnly, setLeafOnly] = useState(false)
  const [dialog, setDialog] = useState(null)
  const [notice, setNotice] = useState(null)
  const [loadError, setLoadError] = useState('')
  const [busyId, setBusyId] = useState(null)
  const revision = useRef(0)
  const actionInFlight = useRef(false)
  const path = '/projects/' + project.id

  const refresh = useCallback(async () => {
    const request = ++revision.current
    try {
      const workspace = await api(path)
      if (request === revision.current) {
        setData(workspace)
        setLoadError('')
      }
    } catch (failure) {
      if (request !== revision.current) return
      if (failure.status === 401) onExpired()
      else setLoadError(failure.message)
    }
  }, [path, onExpired])

  useEffect(() => {
    refresh()
    const timer = window.setInterval(() => { if (!document.hidden) refresh() }, 12000)
    window.addEventListener('focus', refresh)
    return () => {
      revision.current++
      window.clearInterval(timer)
      window.removeEventListener('focus', refresh)
    }
  }, [refresh])

  async function onAction(id, action) {
    if (actionInFlight.current) return
    actionInFlight.current = true
    setBusyId(id)
    setNotice(null)
    try {
      await api(path + '/tasks/' + id, { method: 'PATCH', body: { action } })
      setNotice({ message: { claim: '작업을 가져왔습니다.', complete: '작업을 완료했습니다.', release: '작업을 반납했습니다.', reject: '작업을 반려했습니다.' }[action] })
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
  const byId = new Map(data?.tasks.map((task) => [task.id, task]))
  const current = dialog?.kind === 'detail' ? byId.get(dialog.id) : null
  const info = data && branchInfo(data.tasks)

  return (
    <main className="main-area">
      <header className="topbar">
        <button className="icon-button mobile-nav-toggle" onClick={openNavigation} aria-label="프로젝트 탐색 열기"><Menu size={20} /></button>
        <Home size={17} /><button className="breadcrumb-home" onClick={openHome}>홈</button><ChevronRight size={15} /><strong>{project.name}</strong>
      </header>
      <div className="workspace">
        <section className="project-heading">
          <span className={'project-emblem tone-' + (project.id % 6)}><FolderOpen size={27} /></span>
          <div className="project-text"><h1>{project.name}</h1>{project.description && <p>{project.description}</p>}</div>
          <div className="project-actions">
            <button className="button secondary" disabled={!data} onClick={() => setDialog({ kind: 'import' })}><Upload size={17} /> 가져오기</button>
            <button className="button primary" disabled={!data} onClick={() => newTask(null)}><Plus size={19} /> 새 태스크</button>
          </div>
        </section>
        {loadError && <div className="load-error"><p role="alert">{loadError}</p><button className="button secondary" onClick={refresh}>다시 시도</button></div>}
        {!data && !loadError && <p role="status" className="muted">프로젝트를 불러오는 중입니다.</p>}
        {data && <>
          <Stats totals={data.totals} />
          <nav className="view-tabs" aria-label="프로젝트 보기">
            {tabItems.map(({ id, label, icon: Icon }) => (
              <button key={id} aria-current={tab === id ? 'page' : undefined} onClick={() => id === 'tasks' ? openTasks() : setTab(id)}><Icon size={18} />{label}</button>
            ))}
          </nav>
          {tab === 'board' && <Board tasks={data.tasks} byId={byId} user={user} onAction={onAction} busyId={busyId} openTask={openTask} newTask={newTask} openTasks={openTasks} />}
          {tab === 'tree' && <Tree tasks={data.tasks} info={info} openTask={openTask} newTask={newTask} />}
          {tab === 'wbs' && <Wbs tasks={data.tasks} totals={data.totals} info={info} openTask={openTask} />}
          {tab === 'tasks' && <TaskList tasks={data.tasks} byId={byId} filter={taskFilter} setFilter={setTaskFilter}
            leafOnly={leafOnly} setLeafOnly={setLeafOnly} openTask={openTask} newTask={newTask} />}
          {tab === 'team' && <Team tasks={data.tasks} members={data.members} user={user} openTask={openTask} />}
          {dialog && dialog.kind !== 'detail' && <TaskForm key={dialog.kind + ':' + dialog.parentId} tasks={data.tasks} kind={dialog.kind} initialParent={dialog.parentId}
            close={() => setDialog(null)} onSubmit={submitTask} />}
          {current && <TaskDetails task={current} path={path} actionError={notice?.error ? notice.message : null} parent={byId.get(current.parent_id)} user={user} onAction={onAction} busy={busyId === current.id}
            close={() => setDialog(null)} newTask={newTask} />}
        </>}
      </div>
      {notice && <div className={'toast' + (notice.error ? ' toast-error' : '')} role={notice.error ? 'alert' : 'status'}>
        {notice.error ? <CircleHelp size={19} /> : <CheckCircle2 size={19} />}<span>{notice.message}</span>
        <button className="icon-button" onClick={() => setNotice(null)} aria-label="알림 닫기"><X size={17} /></button>
      </div>}
    </main>
  )
}

function ProjectHome({ projects, selectProject, openProject, openNavigation, missingProject, error }) {
  return <main className="main-area">
    <header className="topbar">
      <button className="icon-button mobile-nav-toggle" onClick={openNavigation} aria-label="프로젝트 탐색 열기"><Menu size={20} /></button>
      <Home size={17} /><strong>홈</strong>
    </header>
    <div className="workspace">
      <section className="project-heading">
        <span className="project-emblem tone-1"><FolderOpen size={27} /></span>
        <div className="project-text"><h1>프로젝트</h1><p>새 프로젝트를 만들거나 관리할 프로젝트를 선택하세요.</p></div>
        <div className="project-actions"><button className="button primary" disabled={!projects} onClick={openProject}><Plus size={19} /> 새 프로젝트</button></div>
      </section>
      {missingProject && <p className="error home-error" role="alert">프로젝트를 찾을 수 없습니다. 아래 목록에서 선택하세요.</p>}
      {projects?.length === 0 && <Empty icon={FolderOpen} title="등록된 프로젝트가 없습니다." text="새 프로젝트를 만들면 태스크를 추가할 수 있습니다." />}
      {!projects && !error && <p role="status" className="muted">프로젝트를 불러오는 중입니다.</p>}
      {!!projects?.length && <div className="home-projects">
        {projects.map((project) => (
          <button key={project.id} className="home-project" onClick={() => selectProject(project.id)}>
            <span className={'project-emblem tone-' + (project.id % 6)}><Folder size={22} /></span>
            <span className="home-project-text"><strong>{project.name}</strong>{project.description && <span>{project.description}</span>}</span>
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

  return <Dialog title="API 토큰" close={() => { if (!busy) close() }}>
    <div className="form">
      <p className="muted">외부 도구의 Authorization 헤더에 Bearer 토큰으로 넣으세요. 발급한 토큰은 90일 동안 사용할 수 있습니다.</p>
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
  const [creating, setCreating] = useState(false)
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
      setActive(projectFromLocation())
      setMobileOpen(false)
    }
    window.addEventListener('popstate', onHistory)
    return () => window.removeEventListener('popstate', onHistory)
  }, [])

  const project = projects?.find(({ id }) => id === active)
  function selectProject(id) {
    const path = id === null ? '/' : '/projects/' + id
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
    <div className="app-shell">
      <Sidebar projects={projects ?? []} projectId={project?.id ?? null} selectProject={selectProject} openHome={openHome}
        openProject={openProject} openToken={openToken} user={user} logout={logout}
        mobileOpen={mobileOpen} closeMobile={() => setMobileOpen(false)} />
      {error && <div className="toast toast-error" role="alert"><span>{error}</span><button className="button secondary" onClick={load}>다시 시도</button></div>}
      {project ? <Workspace key={project.id} project={project} user={user} openHome={openHome}
        openNavigation={() => setMobileOpen(true)} onExpired={onExpired} /> :
        <ProjectHome projects={projects} selectProject={selectProject} openProject={openProject} openNavigation={() => setMobileOpen(true)}
          missingProject={active !== null && !!projects} error={error} />}
      {creating && <NewProject close={() => setCreating(false)} onCreate={onCreate} />}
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
