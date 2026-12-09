import { t, locale } from './i18n'
import { useWikiNavigation, WikiLeavePrompt } from './wiki-navigation'
import { LanguagePicker } from './language-picker'
import { randomGroupHues, visibleGroupHues } from './wbs-colors'
import React, { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  Link2, ArrowDown, BarChart3, Check, CheckCircle2, ChevronDown, ChevronRight, Circle,
  CircleHelp, ClipboardList, Clock3, Folder, FolderOpen, GitBranch, Layers3, MessageSquare, Paperclip, Ban, Menu,
  CalendarDays, GripVertical, Home, KeyRound, LayoutGrid, LogOut, Plus, Search, Upload, UsersRound, X,
} from 'lucide-react'
import { textMatcher } from './search'
import { api, projectSampleCsv, readImport, validateImport } from './api'
import { Badges, Dashboard, History, ProjectInsight, TagFilters, TaskControls, orderProps, tagMatches } from './insights'
import { NotificationButton } from './notifications'
import { MyRequests } from './my-requests'
import { resetAgentStore } from './agent-store'
import { TaskRelations, AccessSelect, CreationSettings, MemberSettings, ProjectLifecycle, ScheduleFields } from './management'
import { TaskAutoSaveForm, TaskSaveProvider } from './task-autosave'
import './styles.css'

const DescriptionView = React.lazy(() => import('./description').then(module => ({ default: module.Description })))
function Description(props) { return <React.Suspense fallback={null}><DescriptionView {...props} /></React.Suspense> }
const Assistant = React.lazy(() => import('./assistant').then(module => ({ default: module.Assistant })))
const Roster = React.lazy(() => import('./roster').then(module => ({ default: module.Roster })))
const WbsCalendar = React.lazy(() => import('./calendar').then(module => ({ default: module.WbsCalendar })))
const Documents = React.lazy(() => import('./documents').then(module => ({ default: module.Documents })))
const TaskDocuments = React.lazy(() => import('./documents').then(module => ({ default: module.TaskDocuments })))

const statuses = [
  { id: 'todo', label: t("To do"), icon: Circle },
  { id: 'doing', label: t("In progress"), icon: Clock3 },
  { id: 'done', label: t("Done"), icon: CheckCircle2 },
  { id: 'rejected', label: t("Rejected", "반려", "却下"), icon: Ban },
]
const priorityLabels = { high: t("High"), normal: t("Normal"), low: t("Low") }
const tabItems = [
  { id: 'insight', label: t("Overview"), icon: BarChart3 },
  { id: 'board', label: t("Kanban board"), icon: LayoutGrid },
  { id: 'tree', label: t("Task tree"), icon: GitBranch },
  { id: 'wbs', label: t("Gantt chart (WBS)"), icon: BarChart3 },
  { id: 'team', label: t("Team workload"), icon: UsersRound },
  { id: 'tasks', label: t("All tasks"), icon: ClipboardList },
]
const taskCode = (id) => 'TASK-' + String(id).padStart(3, '0')

function Brand({ openHome }) {
  const content = <><img src="/mark.svg" alt="" /><span>Taskline</span></>
  return openHome ? <button className="brand brand-home" type="button" aria-label={t("Taskline home")} onClick={openHome}>{content}</button> : <div className="brand">{content}</div>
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

function Dialog({ title, children, close, headerAction, agentAccessible = false }) {
  const titleId = useId()
  const ref = useRef(null)
  useLayoutEffect(() => {
    const dialog = ref.current
    const trigger = document.activeElement
    return () => {
      if (dialog.open) dialog.close()
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus({ preventScroll: true })
    }
  }, [])
  useLayoutEffect(() => {
    const dialog = ref.current
    if (dialog.open) dialog.close()
    if (agentAccessible) dialog.show()
    else dialog.showModal()
  }, [agentAccessible])
  return (
    <dialog ref={ref} aria-labelledby={titleId} className={agentAccessible ? 'task-dialog-with-agent' : undefined}
      onKeyDown={event => { if (agentAccessible && event.key === 'Escape' && !event.defaultPrevented) { event.preventDefault(); event.stopPropagation(); close() } }}
      onCancel={(event) => { event.preventDefault(); close() }}>
      <div className="dialog-heading">
        <h2 id={titleId}>{title}</h2>{headerAction}
        <button type="button" className="icon-button" onClick={close} aria-label={t("Close")}><X size={21} /></button>
      </div>
      {children}
    </dialog>
  )
}

function ResetPassword() {
  const [error, setError] = useState('')
  const [done, setDone] = useState(false)
  const [busy, setBusy] = useState(false)
  const token = new URLSearchParams(location.search).get('token') || ''
  async function submit(event) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    if (form.get('password') !== form.get('confirm')) { setError(t('The passwords do not match.', '비밀번호가 일치하지 않습니다.', 'パスワードが一致しません。')); return }
    setBusy(true)
    setError('')
    try { await api('/auth/password-reset', { method: 'POST', body: { token, password: form.get('password') } }); setDone(true) }
    catch (failure) { setError(failure.message) } finally { setBusy(false) }
  }
  return <main className="auth-page"><section className="auth-form-wrap"><LanguagePicker />
    <form className="auth-form form" onSubmit={submit}>
      <Brand />
      <h2>{t('Set a new password', '새 비밀번호 설정', '新しいパスワードを設定')}</h2>
      {done ? <><p role="status">{t('Your password was changed. Sign in with the new password.', '비밀번호를 변경했습니다. 새 비밀번호로 로그인하세요.', 'パスワードを変更しました。新しいパスワードでログインしてください。')}</p>
        <a className="button primary" href="/">{t('Sign in')}</a></> : <>
        <label>{t('New password', '새 비밀번호', '新しいパスワード')}<input type="password" name="password" autoComplete="new-password" minLength="8" maxLength="128" required /></label>
        <label>{t('Confirm password', '비밀번호 확인', 'パスワード確認')}<input type="password" name="confirm" autoComplete="new-password" minLength="8" maxLength="128" required /></label>
        {error && <p className="error" role="alert">{error}</p>}
        <button className="button primary" disabled={busy || !token}>{t('Change password', '비밀번호 변경', 'パスワードを変更')}</button></>}
    </form></section></main>
}

function AuthScreen({ onAuth }) {
  return location.pathname === '/reset-password' ? <ResetPassword /> : <SignInScreen onAuth={onAuth} />
}

function SignInScreen({ onAuth }) {
  const [signup, setSignup] = useState(false)
  const [requiresCode, setRequiresCode] = useState(false)
  const [authMode, setAuthMode] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => { api('/auth/config').then((config) => { setRequiresCode(config.signup_code_required); setAuthMode(config.auth_mode || 'local') }).catch(failure => setError(failure.message)) }, [])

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
          <h1>{t("Your team's work and progress")}<br />{t("at a glance.")}</h1>
          <p>{t("Break projects into tasks and track your team's work on the Kanban board.")}</p>
        </div>
        <div className="auth-illustration" aria-hidden="true">
          <div><span><GitBranch size={23} /></span><i /><i /></div>
          <div><span><LayoutGrid size={23} /></span><i /><i /></div>
          <div><span><CheckCircle2 size={23} /></span><i /><i /></div>
        </div>
      </section>
      <section className="auth-form-wrap">
        <LanguagePicker />
        <form className="auth-form form" onSubmit={submit}>
          <h2>{signup ? t("Create account") : t("Sign in")}</h2>
          <p className="muted">{signup ? t("Join your team's workspace.") : t("Sign in to your team's workspace.")}</p>
          {authMode === 'local' && <>
          {signup && <label>{t("Name")}<input name="name" autoComplete="name" maxLength="120" required /></label>}
          <label>{t("Email")}<input type="email" name="email" autoComplete="username" placeholder="name@company.com" maxLength="254" required /></label>
          <label>{t("Password")}<input type="password" name="password" autoComplete={signup ? 'new-password' : 'current-password'} placeholder={t("At least 8 characters")} minLength="8" maxLength="128" required /></label>
          {signup && requiresCode && <label>{t("Sign-up code")}<input name="signup_code" type="password" maxLength="256" required /></label>}
          {error && <p className="error" role="alert">{error}</p>}
          <button className="button primary" disabled={busy}>{signup ? t("Sign up") : t("Sign in")}</button>
          <button type="button" className="text-button" disabled={busy} onClick={() => { setSignup(!signup); setError('') }}>
            {signup ? t("Already have an account? Sign in") : t("New here? Create an account")}
          </button>
          </>}
          {(authMode === 'oidc' || authMode === 'custom') && <a className="button primary" href="/api/auth/sso/start">{t('Sign in with SSO', 'SSO로 로그인', 'SSOでログイン')}</a>}
          {!authMode && !error && <p role="status">{t('Loading sign-in options…', '로그인 설정을 불러오는 중입니다…', 'ログイン設定を読み込み中…')}</p>}
          {error && authMode !== 'local' && <p className="error" role="alert">{error}</p>}
          {!authMode && error && <button type="button" className="button secondary" onClick={() => window.location.reload()}>{t('Try again')}</button>}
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
    <Dialog title={t("New project")} close={() => { if (!busy) close() }}>
      <form className="form" onSubmit={submit}>
        <AccessSelect />
        <label>{t("Project name")}<input name="name" required maxLength="120" placeholder={t("e.g. Customer portal redesign")} autoFocus /></label>
        <label><span>{t("Description ")}<span className="muted">{t("(optional)")}</span></span><textarea placeholder={t("Markdown supported", "Markdown 사용 가능", "Markdown 対応")} name="description" maxLength="2000" rows="3" /></label>
        {error && <p className="error" role="alert">{error}</p>}
        <div className="form-actions">
          <button type="button" className="button secondary" onClick={close} disabled={busy}>{t("Cancel")}</button>
          <button className="button primary" disabled={busy}>{t("Create project")}</button>
        </div>
      </form>
    </Dialog>
  )
}

function Sidebar({ openLink, dashboard, openDashboard, projects, projectId, selectProject, openHome, openProject, openToken, user, logout, mobileOpen, closeMobile }) {
  return (
    <>
      {mobileOpen && <button type="button" className="nav-overlay" aria-label={t("Close project navigation")} onClick={closeMobile} />}
      <aside className={'sidebar' + (mobileOpen ? ' mobile-open' : '')}>
        <Brand openHome={openHome} />
        <button className={'project-link home-link' + (!dashboard && projectId === null ? ' current' : '')}
          aria-current={!dashboard && projectId === null ? 'page' : undefined} onClick={openHome}><Home size={17} />{t("Home")}</button>
        <button className={'project-link' + (dashboard ? ' current' : '')} aria-current={dashboard ? 'page' : undefined} onClick={openDashboard}><BarChart3 size={17} />{t("Dashboard")}</button>
        <NotificationButton openLink={openLink} Dialog={Dialog} />
        <nav className="project-nav" aria-label={t("Projects", "프로젝트", "プロジェクト")}>
          <div className="section-label"><span>{t("Projects", "프로젝트", "プロジェクト")}</span>{openProject && <button className="nav-add" aria-label={t("New project")} title={t("New project")} onClick={openProject}><Plus size={18} /></button>}</div>
          {projects?.length === 0 && <p className="nav-empty">{t("No projects yet.")}</p>}
          {projects?.map((project) => (
            <button key={project.id} title={project.name} className={'project-link' + (projectId === project.id ? ' current' : '')}
              aria-current={projectId === project.id ? 'page' : undefined} onClick={() => selectProject(project.id)}>
              <span className={'project-dot tone-' + (project.id % 6)} /><span>{project.name}{project.archived_at && t(' (archived)', ' (보관됨)', '（アーカイブ済み）')}</span>
              {projectId === project.id && <ChevronRight size={16} className="project-arrow" />}
            </button>
          ))}
        </nav>
        <div className="sidebar-footer">
          <LanguagePicker />
          <button className="sidebar-tool" onClick={openToken}><KeyRound size={18} />{t(" API token")}</button>
          <a href="/api/docs" target="_blank" rel="noreferrer"><CircleHelp size={18} />{t(" API documentation")}</a>
          <div className="profile">
            <Avatar name={user.name} id={user.id} />
            <div className="profile-name"><strong>{user.name}</strong><span title={user.email}>{user.email}</span></div>
            <button className="nav-add" type="button" onClick={logout} title={t("Sign out")} aria-label={t("Sign out")}><LogOut size={17} /></button>
          </div>
        </div>
      </aside>
    </>
  )
}

const isClosed = task => ['done', 'rejected'].includes(task.status)

function IncludeClosed({ checked, change }) {
  return <label className="leaf-filter"><input type="checkbox" checked={checked} onChange={e => change(e.target.checked)} />{t("Include done and rejected")}</label>
}

function ActionButtons({ task, user, onAction, busy, detail = false }) {
  if (!task.is_leaf || user.guest) return null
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

function Board({ onScreenDetails, tasks, byId, user, onAction, busyId, openTask, newTask, openTasks }) {
  const [search, setSearch] = useState('')
  const [mine, setMine] = useState(false)
  useLayoutEffect(() => { onScreenDetails({ view: 'board', search, mine_only: mine }) }, [onScreenDetails, search, mine])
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
        <div><h2>{t("Task board")}</h2><p>{user.guest ? t("Submit a new task.") : t("Drag a task to In progress to claim it, or back to To do to release it.")}</p></div>
        <div className="board-controls">
          <label className="search"><Search size={17} /><input type="search" aria-label={t("Search tasks")} placeholder={t("Search tasks")} value={search} onChange={(event) => setSearch(event.target.value)} /></label>
          {(search.trim() || mine) && <button className="date-link" onClick={() => { setSearch(''); setMine(false) }}>{t("Clear search and My tasks")}</button>}
          <button className={'button secondary filter' + (mine ? ' filter-on' : '')} aria-pressed={mine} onClick={() => setMine(!mine)}><UsersRound size={16} />{t(" My tasks")}</button>
        </div>
      </div>
      <div className="kanban">
        {statuses.slice(0, 2).map(({ id, label, icon: Icon }) => {
          const cards = leaves.filter((task) => task.status === id)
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
          {statuses.slice(2).map(({ id, label, icon: Icon }) => {
            const eligible = dragging !== null && canDropTask(byId.get(dragging), user, id)
            const targetClass = eligible ? (hoverTarget === id ? ' drop-over' : ' drop-ready') : dragging !== null ? ' drop-blocked' : ''
            return (
              <button className={'archive-link ' + id + targetClass} key={id} onClick={() => openTasks(id)}
                {...dropProps(id)}>
                <span className="archive-icon"><Icon size={19} /></span>
                <span className="archive-label"><strong>{label}</strong><small>{user.guest ? t("View tasks") : t("Drop card to ") + label}</small></span>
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

function Tree({ onScreenDetails, move, tasks, info, openTask, newTask, filters }) {
  const [leafOnly, setLeafOnly] = useState(false)
  useLayoutEffect(() => { onScreenDetails({ view: 'tree', leaf_only: leafOnly }) }, [onScreenDetails, leafOnly])
  const { collapsed, toggle, hidden } = useBranches(tasks)
  return (
    <>
      <div className="view-heading"><div><h2>{t("Task tree")}</h2><p>{t("Organize work into a hierarchy and add subtasks.")}</p></div><div className="inline-filters">{filters}<label className="leaf-filter"><input type="checkbox" checked={leafOnly} onChange={e => setLeafOnly(e.target.checked)} />{t("Leaf tasks only")}</label></div></div>
      {!tasks.length && <Empty icon={GitBranch} title={t("No tasks to display.")} text={t("Add a task or include done and rejected tasks.")} />}
      <div className="tree-list" role="region" aria-label={t("Task hierarchy")} tabIndex={0}>{tasks.filter(task => task.parent_id === null).map((root) => (
        <section key={root.id} className="tree-group" aria-label={root.title}>
          {tasks.filter((task) => info.positions.get(task.id).root === root.id && (leafOnly ? task.is_leaf : !hidden.has(task.id))).map((task) => {
            const { depth } = info.positions.get(task.id)
            return (
              <div {...orderProps(task,tasks,move)} data-overdue={task.overdue} key={task.id} className={'tree-row' + (depth === 0 ? ' tree-root' : '')} style={{ '--indent': leafOnly ? 0 : Math.min(depth, 8) }}>
                <div className="tree-name">
                  {move && <GripVertical className="order-grip" size={15} aria-hidden="true" />}
                  {task.is_leaf ? <span className="tree-leaf"><ClipboardList size={17} /></span> :
                    <button className="icon-button tree-toggle" aria-label={task.title + (collapsed.has(task.id) ? t(" Expand") : t(" Collapse"))}
                      aria-expanded={!collapsed.has(task.id)} onClick={() => toggle(task.id)}>
                      {collapsed.has(task.id) ? <ChevronRight size={19} /> : <ChevronDown size={19} />}
                    </button>}
                  <button className="card-title" onClick={() => openTask(task.id)}>{task.title}</button>
                </div>
                <div className="tree-meta"><Badges task={task} />
                  <TaskStatus status={task.status} /><span className="tree-percent">{task.progress}%</span>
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

function Wbs({ move, tasks, info, openTask, filters, onScreenDetails, screenCommand }) {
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
  return <React.Suspense fallback={<p role="status" className="muted">{t('Loading…', '불러오는 중…', '読み込み中…')}</p>}><WbsCalendar groupHues={groupHues} move={move} options={options} rows={rows} info={info} scopeTaskId={selected?.id ?? null} onScreenDetails={onScreenDetails} screenCommand={screenCommand}
    collapsed={collapsed} toggle={toggle} openTask={openTask} /></React.Suspense>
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
    if (!roster.some(member => member.id === id)) roster.push({ id, name: items[0].assignee_name || t("Unassigned") })
  }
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

function TaskListTags({ task, tagNames, selectedTags, setTagIds }) {
  const ids = task.tag_ids.filter(id => tagNames.has(id))
  if (!ids.length) return '—'
  return <div className="task-list-tags" role="group" tabIndex={0}
    aria-label={t("Tags for ", "태그: ", "タグ: ") + task.title}>
    {ids.map(id => {
      const name = tagNames.get(id)
      return <button type="button" key={id} className="task-list-tag" title={name}
        aria-label={t("Filter by tag: ", "태그로 필터: ", "タグで絞り込み: ") + name}
        aria-pressed={selectedTags.includes(id)} onClick={() => setTagIds([id])}>{name}</button>
    })}
  </div>
}

function TaskList({ onScreenDetails, tasks, tags, selectedTags, setTagIds, clearTags, byId, filter, setFilter, leafOnly, setLeafOnly, openTask, newTask, onAction, busyId, onTransfer, transferRevision }) {
  const [search, setSearch] = useState('')
  const reopenControl = useRef(null)
  const activeStatusFilter = useRef(null)
  const reopenButtons = useRef(new Map())
  const taskButtons = useRef(new Map())
  useLayoutEffect(() => {
    const prior = reopenControl.current
    if (!prior || busyId !== null) return
    const focus = document.activeElement
    if (prior.hadFocus && !prior.userMoved && (focus === prior.button || focus === document.body || !focus?.isConnected)) {
      const target = (prior.button.isConnected && !prior.button.disabled ? prior.button : null)
        || taskButtons.current.get(prior.taskId)
        || prior.nextIds.map(id => reopenButtons.current.get(id)).find(Boolean)
        || activeStatusFilter.current
      target?.focus()
    }
    reopenControl.current = null
  }, [busyId, tasks, filter])
  useEffect(() => {
    const prior = reopenControl.current
    if (!prior || busyId === null) return
    function markMoved(event) {
      if (event.target !== prior.button && !prior.button.contains(event.target)) prior.userMoved = true
    }
    document.addEventListener('pointerdown', markMoved, true)
    document.addEventListener('focusin', markMoved, true)
    return () => {
      document.removeEventListener('pointerdown', markMoved, true)
      document.removeEventListener('focusin', markMoved, true)
    }
  }, [busyId])
  useLayoutEffect(() => { onScreenDetails({ view: 'tasks', search }) }, [onScreenDetails, search])
  const [selected, setSelected] = useState([])
  useEffect(() => { setSelected([]) }, [transferRevision])
  useEffect(() => { setSelected(ids => ids.every(id => byId.has(id)) ? ids : ids.filter(id => byId.has(id))) }, [tasks])
  const matchesText = textMatcher(search)
  const tagNames = new Map(tags.map(tag => [tag.id, tag.name]))
  const matches = tasks.filter((task) => (!leafOnly || task.is_leaf)
    && (filter === 'all' || (filter ? task.status === filter : !isClosed(task)))
    && matchesText(task.title, task.description, task.assignee_name, taskCode(task.id), byId.get(task.parent_id)?.title))
    .sort((a, b) => b.id - a.id)

  const visibleIds = new Set(matches.map(task => task.id))
  const hiddenSelection = selected.filter(id => !visibleIds.has(id)).length

  return <>
    <div className="view-heading">
      <div><h2>{t("All tasks")}</h2><p>{t("Search and view parent and leaf tasks.")}</p></div>
      <label className="search"><Search size={17} /><input type="search" aria-label={t("Search all tasks")} placeholder={t("Search tasks")} value={search} onChange={(event) => setSearch(event.target.value)} /></label>
    </div>
    <div className="task-list-controls">
      {onTransfer && <button className="button secondary" disabled={!selected.length} onClick={() => onTransfer(selected)}>{t('Transfer selected tasks', '선택한 태스크 이동', '選択したタスクを移動')} ({selected.length})</button>}
      {hiddenSelection > 0 && <span className="hidden-task-selection">
        {t(`${hiddenSelection} selected outside this view`, `선택한 태스크 중 ${hiddenSelection}개가 현재 목록 밖에 있습니다.`, `選択中の${hiddenSelection}件は表示範囲外です。`)}
        <button type="button" className="date-link" onClick={() => setSelected(ids => ids.filter(id => visibleIds.has(id)))}>
          {t("Deselect hidden tasks", "숨겨진 태스크 선택 해제", "表示範囲外の選択を解除")}
        </button>
      </span>}
      <div className="task-filters" aria-label={t("Task status")}>
        {[{ id: '', label: t("Open") }, { id: 'all', label: t("All") }, ...statuses].map(({ id, label }) => (
          <button key={id} ref={filter === id ? activeStatusFilter : undefined} className={'button secondary filter' + (filter === id ? ' filter-on' : '')} aria-pressed={filter === id} onClick={() => setFilter(id)}>{label}</button>
        ))}
      </div>
      <div className="inline-filters"><span role="status" className="result-count">{matches.length}{t(" tasks", "개 태스크", "件のタスク")}</span><label className="leaf-filter"><input type="checkbox" checked={leafOnly} onChange={(event) => setLeafOnly(event.target.checked)} />{t("Leaf tasks only")}</label></div>
    </div>
    {matches.length ? <div className="table-card task-list-card" role="region" aria-label={t("All tasks")} tabIndex={0}>
      <table className="task-list-table">
        <thead><tr><th scope="col">{t("Task")}</th><th scope="col">{t("Status")}</th><th scope="col">{t("Assignee")}</th><th scope="col">{t("Parent task")}</th><th scope="col">{t("Tags")}</th></tr></thead>
        <tbody>{matches.map((task) => (
          <tr key={task.id} data-overdue={task.overdue}>
            <td><div className="task-list-name">{onTransfer && <label><input type="checkbox" aria-label={t('Select task: ', '태스크 선택: ', 'タスクを選択: ') + task.title} checked={selected.includes(task.id)} onChange={e => { const checked = e.target.checked; setSelected(ids => checked ? [...ids, task.id] : ids.filter(id => id !== task.id)) }} /></label>}<span className="task-code">{taskCode(task.id)}</span>
              <button className="card-title" title={task.title} ref={node => { if (node) taskButtons.current.set(task.id,node); else taskButtons.current.delete(task.id) }} onClick={() => openTask(task.id)}>{task.title}</button><Badges task={task} /></div></td>
            <td><TaskStatus status={task.status} /> {onAction && task.is_leaf && isClosed(task) && <button className="date-link" ref={node => { if (node) reopenButtons.current.set(task.id,node); else reopenButtons.current.delete(task.id) }} disabled={busyId !== null} onClick={event => {
              const candidates = matches.filter(row => row.is_leaf && isClosed(row))
              const index = candidates.findIndex(row => row.id === task.id)
              reopenControl.current = {button:event.currentTarget, hadFocus:document.activeElement === event.currentTarget, taskId:task.id,
                nextIds:[...candidates.slice(index + 1), ...candidates.slice(0,index).reverse()].map(row => row.id)}
              onAction(task.id, 'reopen')
            }}>{t("Return to queue")}</button>}</td>
            <td>{task.assignee_name ? <div className="assignee"><Avatar name={task.assignee_name} id={task.assignee_id} /><span className="task-list-cell-text" title={task.assignee_name}>{task.assignee_name}</span></div> : task.is_leaf ? t("Unassigned") : '—'}</td>
            <td><span className="task-list-cell-text" title={byId.get(task.parent_id)?.title || t("None")}>{byId.get(task.parent_id)?.title || t("None")}</span></td>
            <td><TaskListTags task={task} tagNames={tagNames} selectedTags={selectedTags} setTagIds={setTagIds} /></td>
          </tr>
        ))}</tbody>
      </table>
    </div> : byId.size ? <Empty icon={ClipboardList} title={t("No tasks match the filters.")} text={t("Try another search or status.")}
      action={<button className="button secondary" onClick={() => { setSearch(''); setFilter(''); setLeafOnly(false); clearTags() }}>{t("Clear filters")}</button>} /> :
      <Empty icon={ClipboardList} title={t("No tasks yet.")} text={t("Add your first task to see its status and assignee here.")}
        action={user.viewer ? null : <button className="button primary" onClick={() => newTask(null)}><Plus size={16} />{t("Add first task")}</button>} />}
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
  const [attachments, setAttachments] = useState([])
  const selection = useRef(0)
  const creationKey = useRef(null)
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
      const files = isImport ? [] : attachments
      if (files.length > 10 || files.some(file => file.size < 1 || file.size > 10 * 1024 * 1024)) {
        throw new Error(t('Choose up to 10 nonempty attachments, each no larger than 10 MB.', '첨부파일은 최대 10개까지 선택할 수 있으며, 각 파일은 1바이트 이상 10MB 이하여야 합니다.', '添付ファイルは最大10件で、それぞれ1バイト以上10MB以下にしてください。'))
      }
      if (files.length && !creationKey.current) creationKey.current = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('')
      await onSubmit(body, files, creationKey.current)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog title={isImport ? t("Import tasks", "태스크 가져오기", "タスクをインポート") : t("New task")} close={() => { if (!busy) close() }}>
      <form className="form task-entry-form" onSubmit={submit} onChange={() => { creationKey.current = null }}>
        {isImport ? <>
          {tasks.length ? <button type="button" className="button secondary" onClick={downloadSampleCsv}><ArrowDown size={16} />{t(" Download sample CSV")}</button> :
          <a className="inline-link" href={t("/tasks-example.csv")} download><ArrowDown size={16} />{t(" Download sample CSV")}</a>}
          <p className="muted">{t("Only title is required. List parents first and use depth 0 (root), 1 (child), or 2 (grandchild) to create a hierarchy.")}</p>
          <p className="muted">{t("Enter planned_start and due_date as YYYY-MM-DD, for example 2026-12-01. Import up to 500 tasks at a time; each upload creates new tasks.")}</p>
          <label>{t("CSV or JSON file")}<input name="file" type="file" accept=".csv,.json,text/csv,application/json" required onChange={e => previewFile(e.target.files[0])} /></label>
          {preview && <p role="status" className="import-preview">{t("Importing ")}{preview.tasks.length}{t(" tasks · root tasks in file: ")}{preview.tasks.filter(t => !t.parent_key && !t.depth).length}{t(" · subtasks: ")}{preview.tasks.filter(t => t.parent_key || t.depth).length}{t(" tasks", "건", "件")}</p>}
        </> : <>
          <label>{t("Task title", "태스크 제목", "タスクのタイトル")}<input name="title" required maxLength="120" placeholder={t("e.g. Implement sign-in screen")} autoFocus /></label>
          <label>{t("Description ")}<span className="muted">{t("(optional)")}</span><textarea placeholder={t("Markdown supported", "Markdown 사용 가능", "Markdown 対応")} name="description" rows="3" maxLength="2000" /></label>
          <ScheduleFields />
          <label>{t("Priority")}<span className="select-wrap"><select name="priority" defaultValue="normal">
            {Object.entries(priorityLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select><ChevronDown size={16} /></span></label>
          {!!tags.length && <fieldset className="new-task-tags"><legend>{t("Tags (optional)")}</legend>{tags.map(tag=><label key={tag.id}><input type="checkbox" name="tag_ids" value={tag.id}/>{tag.name}</label>)}</fieldset>}
          <div className="create-attachments"><span>{t('Attachments (optional)', '첨부파일 (선택)', '添付ファイル（任意）')}</span>
            <div className="attachment-picker-row"><label className="button secondary attachment-picker"><Paperclip size={15} />
              {t('Add files', '파일 추가', 'ファイルを追加')}<input name="attachments" type="file" multiple disabled={busy} onChange={event => {
            setError('')
            const chosen = Array.from(event.currentTarget.files)
            setAttachments(previous => [...previous, ...chosen])
            event.target.value = ''
          }}/></label>
            <small className="muted">{t('Up to 10 files, 10 MiB each.', '최대 10개 · 파일당 10 MiB', '最大10件・各10 MiBまで')}</small></div>
          {!!attachments.length && <ul className="pending-files" aria-label={t('Selected attachments', '선택한 첨부파일', '選択した添付ファイル')}>
            {attachments.map((file, index) => <li key={index}><span>{file.name}</span><button type="button" className="date-link" disabled={busy}
              aria-label={t(`Remove ${file.name}`, `${file.name} 삭제`, `${file.name}を削除`)} onClick={() => {
                creationKey.current = null
                setError('')
                setAttachments(previous => previous.filter((_, i) => i !== index))
              }}>{t('Remove', '삭제', '削除')}</button></li>)}
          </ul>}</div>
        </>}
        <label>{t("Parent task")}<span className="select-wrap"><select value={parentId} onChange={(event) => setParentId(event.target.value)}>
          <option value="">{isImport ? t("Use hierarchy from file") : t("None · root task")}</option>
          {allowParent && tasks.map((task) => <option key={task.id} value={task.id} disabled={task.is_leaf && ['doing', 'rejected'].includes(task.status)}>{info.positions.get(task.id).number} · {task.title}</option>)}
        </select><ChevronDown size={16} /></span></label>
        {error && <p className="error" role="alert">{error}</p>}
        <div className="form-actions">
          <button type="button" className="button secondary" onClick={close} disabled={busy}>{t("Cancel")}</button>
          <button className="button primary" disabled={busy || (isImport && !preview)}>{busy ? t('Saving…', '저장 중…', '保存中…') : isImport ? t("Import") : t("Create task", "태스크 만들기", "タスクを作成")}</button>
        </div>
      </form>
    </Dialog>
  )
}

const commentDate = new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short' })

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
        throw new Error(t("Attachments must be 10MB or smaller."))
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
  const [preview, setPreview] = useState(null)
  const [version, setVersion] = useState(0)
  const lightbox = useRef(null)
  const previewTrigger = useRef(null)
  useLayoutEffect(() => {
    if (!preview) return
    const dialog = lightbox.current
    dialog.showModal()
    return () => { dialog.close(); const trigger = previewTrigger.current; if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus({preventScroll: true}) }
  }, [preview])
  return <section className="discussion-section" aria-labelledby="attachments-heading">
      <h3 id="attachments-heading"><Paperclip size={18} />{t(" Attachments ")}<span>{discussion?.attachments.length ?? ''}</span></h3>
      {!!discussion?.attachments.length && <ul className="attachment-list">{discussion.attachments.map((file) => (
        <li key={file.id}>
          {file.preview_candidate && <button key={file.preview_revision + '-' + version} type="button" className="attachment-preview-button"
            aria-label={t('Preview image', '이미지 미리보기', '画像をプレビュー') + ': ' + file.filename}
            onClick={e => { previewTrigger.current = e.currentTarget; setPreview(file) }}>
            <img src={'/api' + path + '/attachments/' + file.id + '/preview?size=thumb&v=' + file.preview_revision + '-' + version}
              alt="" loading="lazy" onError={e => { e.currentTarget.parentElement.hidden = true }}/>
          </button>}
          <a href={'/api' + path + '/attachments/' + file.id} download>{file.filename}</a><small>{file.size_bytes < 1024 ? file.size_bytes + ' B' : (file.size_bytes / 1024).toLocaleString(locale, { maximumFractionDigits: 1 }) + ' KB'} · {file.uploader_name}</small>
          {file.uploaded_by === user.id && <details><summary>{t("Replace file")}</summary><form onSubmit={async e=>{
            e.preventDefault()
            const form=e.currentTarget
            try { await api(path+'/attachments/'+file.id,{method:'PUT',body:new FormData(form)}); form.reset(); setVersion(v => v + 1); await load(); await refresh() }
            catch(failure){setError(failure.message)}
          }}><input type="file" name="file" required aria-label={t("Replacement file")}/><button className="button secondary">{t("Save replacement")}</button></form></details>}</li>
      ))}</ul>}
      {preview && <dialog ref={lightbox} className="attachment-lightbox" aria-label={t('Image preview', '이미지 미리보기', '画像プレビュー')} onCancel={e => { e.preventDefault(); e.stopPropagation(); setPreview(null) }}>
        <button type="button" className="attachment-lightbox-close" onClick={() => setPreview(null)} aria-label={t('Close image preview', '이미지 미리보기 닫기', '画像プレビューを閉じる')} autoFocus><X size={24}/></button>
        <img src={'/api' + path + '/attachments/' + preview.id + '/preview?v=' + version} alt={preview.filename}/>
      </dialog>}
      <form className="attachment-form" onSubmit={(event) => submit(event, 'attachments')}>
        <input name="file" type="file" aria-label={t("File to attach")} required />
        <button className="button secondary" disabled={!!busy}><Upload size={16} />{t(" Attach")}</button>
      </form>
    </section>
}

function Comments({ user, thread }) {
  const { path, refresh, discussion, busy, load, submit } = thread
  return <section className="discussion-section" aria-labelledby="comments-heading">
      <h3 id="comments-heading"><MessageSquare size={18} />{t(" Comments ")}<span>{discussion?.comments.length ?? ''}</span></h3>
      {discussion && (!discussion.comments.length ? <p className="muted">{t("No comments yet.")}</p> :
        <ul className="comment-list">{discussion.comments.map((comment) => (
          <li key={comment.id}><Avatar name={comment.author_name} id={comment.author_id} /><div>
            <div className="comment-meta"><strong>{comment.author_name}</strong><time dateTime={comment.created_at}>{commentDate.format(new Date(comment.created_at))}</time></div>
            <p>{comment.body}</p>
            {comment.author_id === user.id && <details><summary>{t("Edit comment", "댓글 수정", "コメントを編集")}</summary><TaskAutoSaveForm submit={async v=>{
              await api(path+'/comments/'+comment.id,{method:'PUT',body:{body:v.body}}); await load(); await refresh()
            }}><textarea name="body" aria-label={t("Edit comment", "수정할 댓글", "編集するコメント")} defaultValue={comment.body} required maxLength={2000}/></TaskAutoSaveForm></details>}
          </div></li>
        ))}</ul>)}
      <form className="form comment-form" onSubmit={(event) => submit(event, 'comments')}>
        <textarea name="body" aria-label={t("Comment")} placeholder={t("Leave a comment.")} required maxLength="2000" rows="2" />
        <button className="button primary" disabled={!!busy}>{t("Post comment")}</button>
      </form>
    </section>
}

function TaskDetails({ data, tasks, info, openTask, refresh, task, user, close, newTask, onAction, onTransfer, busy, path, actionError, agentOpen, openAgent }) {
  const thread = useDiscussion(path + '/tasks/' + task.id, refresh)
  const saveRegistry = useRef(new Set())
  const closing = useRef(false)
  async function afterSaves(action) {
    if (closing.current) return
    closing.current = true
    try {
      for (const flush of [...saveRegistry.current]) {
        if (!await flush()) return
      }
      action()
    } finally { closing.current = false }
  }
  const closeSafely = () => { void afterSaves(close) }

  const [saving,setSaving] = useState(false)
  const [saveNote,setSaveNote] = useState(null)
  async function saveField(field, body) {
    setSaving(true)
    setSaveNote(null)
    try {
      await api(path+'/tasks/'+task.id+'/'+field,{method:'PUT',body})
      await refresh()
      setSaveNote({text:t("Saved.")})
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
    <TaskSaveProvider registry={saveRegistry.current}><Dialog title={<span className={task.overdue ? 'overdue-title' : undefined}>{task.title}</span>} close={closeSafely} agentAccessible={!!agentOpen}
      headerAction={<><AgentButton expanded={agentOpen} openAgent={openAgent} /><button className="icon-button task-share" title={t("Copy task link")} aria-label={t("Copy task link")} onClick={copyLink}><Link2 size={18}/></button></>}>
      <div className="task-detail-body">
      <div className="detail-labels">
        {copyStatus === 'copied' && <small role="status">{t("Copied.")}</small>}
        {copyStatus === 'manual' && <input aria-label={t("Task sharing link")} readOnly value={shareUrl} autoFocus onFocus={e => e.target.select()} />}
        <span className="task-code">{taskCode(task.id)}</span><TaskStatus status={task.status} />
        {data.tags.filter(tag => task.tag_ids.includes(tag.id)).map(tag => <span className="detail-tag" key={tag.id}>{tag.name}</span>)}
      </div>
      <div className="task-overview">
      <dl className="task-facts">
        <div><dt>{t("Assignee")}</dt><dd>{activeLeaf && data.project.role==='admin' ? <select aria-label={t("Change assignee")} value={task.assignee_id} disabled={saving}
          onChange={e=>saveField('assignee',{user_id:Number(e.target.value)})}>{data.members.map(m=><option key={m.id} value={m.id}>{m.name}</option>)}</select> : task.assignee_name || t("Unassigned")}</dd></div>
        {task.status !== 'rejected' && <div><dt>{t("Progress")}</dt><dd><Progress value={task.progress} label={t("Task progress")} />{activeLeaf && !user.guest && task.assignee_id===user.id ?
          <select aria-label={t("Change progress")} value={task.progress} disabled={saving} onChange={e=>saveField('progress',{percent:Number(e.target.value)})}>
            {Array.from({length:11},(_,i)=><option key={i} value={i*10}>{i*10}%{i===10?t(' · Done'):''}</option>)}</select> : Math.round(task.progress)+'%'}</dd>
          {!task.is_leaf && <small>{task.completed} / {task.total}{t(" completed")}</small>}</div>}
        {user.guest && <><div><dt>{t("Planned start")}</dt><dd>{task.planned_start || t("Not set")}</dd></div>
        <div><dt>{t("Due date")}</dt><dd>{task.due_date || t("Not set")}{task.overdue && t(' · Overdue')}</dd></div></>}
      </dl>
      {!user.guest && <div className="detail-schedule">
        <TaskAutoSaveForm submit={async values => {
          await api(path + '/tasks/' + task.id + '/schedule', { method: 'PUT', body: { planned_start: values.planned_start || null, due_date: values.due_date || null } })
          await refresh()
        }}><ScheduleFields task={task} /></TaskAutoSaveForm>
        {task.overdue && <small>{t("Overdue", "마감 지연", "期限超過")}</small>}
      </div>}
      </div>
      {saveNote && <small role={saveNote.error ? 'alert' : 'status'}>{saveNote.text}</small>}
      <div className="task-detail-layout"><section className="details detail-main" aria-label={t("Task information")} tabIndex={0}>
        <h3>{t("Description")}</h3>
        <Description className="detail-description">{task.description || t("No description provided.")}</Description>
        {!user.guest && <details><summary>{t("Edit title and description")}</summary><TaskAutoSaveForm submit={async v=>{
          await api(path+'/tasks/'+task.id+'/text',{method:'PUT',body:v}); await refresh()
        }}><label>{t("Task name")}<input name="title" required maxLength={120} defaultValue={task.title}/></label>
        <label>{t("Description")}<textarea placeholder={t("Markdown supported", "Markdown 사용 가능", "Markdown 対応")} name="description" maxLength={2000} defaultValue={task.description}/></label></TaskAutoSaveForm></details>}
        <Attachments user={user} thread={thread} />
        {data.project.documents_enabled && !user.guest && <React.Suspense fallback={null}><TaskDocuments path={path} task={task} /></React.Suspense>}
        {thread.error && <p className="error" role="alert">{thread.error}</p>}
        <div className="schedule-summary">{t("Actual start ")}{task.started_at ? commentDate.format(new Date(task.started_at)) : '—'}{t("  · Actual end ")}{task.ended_at ? commentDate.format(new Date(task.ended_at)) : '—'}</div>
        {!user.guest && <TaskControls task={task} path={path} data={data} refresh={refresh} close={close} />}
        <TaskRelations task={task} tasks={tasks} info={info} openTask={id => { void afterSaves(() => openTask(id)) }} editable={!user.guest} base={path + '/tasks/' + task.id} refresh={refresh} />
        </section>
        <section className="details detail-conversation" aria-label={t("Comments and history")} tabIndex={0}>
          <Comments user={user} thread={thread} />
          <History key={String(fullHistory)} limit={fullHistory ? 100 : 10} path={path + '/history?task_id=' + task.id} revision={data} />
          <button className="date-link" onClick={() => setFullHistory(!fullHistory)}>{fullHistory ? t("Show latest 10") : t("Show full history")}</button>
        </section>
      </div>
      </div>
        <div className="detail-actions">
          {onTransfer && <button className="button secondary" onClick={() => onTransfer([task.id])}>{t('Transfer task', '태스크 이동', 'タスクを移動')}</button>}
          {!user.guest && (!task.is_leaf || task.status !== 'rejected') && <button className="button secondary" disabled={task.is_leaf && task.status === 'doing'} onClick={() => newTask(task.id)}><Plus size={16} />{t(" Add subtask")}</button>}
          <ActionButtons task={task} user={user} onAction={onAction} busy={busy} detail />
        </div>
        {actionError && <p className="error" role="alert">{actionError}</p>}
    </Dialog></TaskSaveProvider>
  )
}

function AgentButton({ openAgent, expanded }) {
  return <button className="button agent-launch" aria-controls="task-agent-panel" aria-expanded={!!expanded} onClick={openAgent}><MessageSquare size={17} />{t("AI agent")}</button>
}

function TransferDialog({ projects, sourceId, taskIds, tasksById, close, complete, onExpired }) {
  const [destination, setDestination] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const choices = (projects || []).filter(p => p.id !== sourceId && p.role && p.role !== 'requester')
  const target = choices.find(p => String(p.id) === destination)
  async function submit(event) {
    event.preventDefault()
    if (!target || busy) return
    setBusy(true)
    setError('')
    let result
    try {
      result = await api('/projects/' + sourceId + '/tasks/transfer', { method: 'POST', body: { destination_project_id: target.id, task_ids: taskIds } })
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setError(failure.message)
      setBusy(false)
      return
    }
    await complete(result)
  }
  return <Dialog title={t('Transfer tasks', '태스크 이동', 'タスクの移動')} close={() => { if (!busy) close() }}>
    <form className="form" onSubmit={submit}>
      <p>{t('Selected tasks: ', '선택한 태스크: ', '選択したタスク: ')}{taskIds.length}</p>
      <ul>{taskIds.map(id => <li key={id}>{tasksById.get(id)?.title || taskCode(id)}</li>)}</ul>
      <p>{t('Selected tasks and all their descendants will move. Project tags are mapped to the destination; links to tasks outside the moved set are removed. Active tasks whose assignees are unavailable in the destination return to the queue.', '선택한 태스크와 모든 하위 태스크가 이동합니다. 프로젝트 태그는 대상 프로젝트에 맞게 연결되며, 이동 범위 밖 태스크와의 연관 관계는 삭제됩니다. 대상 프로젝트에 없는 담당자의 진행 중 태스크는 대기열로 돌아갑니다.', '選択したタスクとそのすべての子タスクが移動します。プロジェクトタグは移動先に対応付けられ、移動範囲外のタスクとの関連は解除されます。移動先にいない担当者の進行中タスクは待機列に戻ります。')}</p>
      <label>{t('Destination project', '이동할 프로젝트', '移動先プロジェクト')}<select required value={destination} onChange={e => setDestination(e.target.value)} disabled={busy}>
        <option value="">{t('Choose a project', '프로젝트 선택', 'プロジェクトを選択')}</option>
        {choices.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
      </select></label>
      {!choices.length && <p>{t('No eligible destination projects are available.', '이동할 수 있는 프로젝트가 없습니다.', '移動先に選べるプロジェクトがありません。')}</p>}
      {target && <p>{target.public_intake ? t('This project allows public intake. Signed-in users can see its tasks, comments and attachments.', '이 프로젝트는 공개 접수로, 로그인한 사용자가 태스크와 댓글, 첨부파일을 볼 수 있습니다.', 'このプロジェクトは公開受付です。ログインユーザーはタスク、コメント、添付ファイルを閲覧できます。') : t('This project is restricted to approved members.', '이 프로젝트는 승인 멤버 전용입니다.', 'このプロジェクトは承認されたメンバー専用です。')}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <div className="form-actions"><button type="button" className="button secondary" disabled={busy} onClick={close}>{t('Cancel', '취소', 'キャンセル')}</button><button className="button primary" disabled={busy || !target}>{t('Confirm transfer', '이동 확인', '移動を確定')}</button></div>
    </form>
  </Dialog>
}

function Workspace({ wikiNavigation, screenCommand, reportScreen, dashboardView, deadline, closeDeadline, reloadProjects, projects, onTransferComplete, agentOpen, openAgent, project, user, openHome, openNavigation, onExpired }) {
  const [data, setData] = useState(null)
  const [selectedTab, setTab] = useState(() => { const params = new URLSearchParams(location.search); return params.has('document') || params.has('wiki') || params.has('wiki_page') ? 'documents' : 'board' })
  const [screenDetails, setScreenDetails] = useState(null)
  const [wbsDetails, setWbsDetails] = useState(null)
  const [tagIds,setTagIds] = useState([])
  const [summaryOpen, setSummaryOpen] = useState(false)
  const [includeClosed, setIncludeClosed] = useState(false)
  const [taskFilter, setTaskFilter] = useState('')
  const [leafOnly, setLeafOnly] = useState(false)
  const settingsCloseGuard = useRef(null)
  const [dialog, setDialog] = useState(() => {
    const id = deadline?.id || Number(new URLSearchParams(location.search).get('task'))
    return Number.isSafeInteger(id) && id > 0 ? { kind: 'detail', id } : null
  })
  const [notice, setNotice] = useState(null)
  const [loadError, setLoadError] = useState('')
  const [busyId, setBusyId] = useState(null)
  const [transferIds, setTransferIds] = useState(null)
  const [transferRevision, setTransferRevision] = useState(0)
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
      setNotice({ message: { claim: t("Task claimed."), complete: t("Task completed."), release: t("Task released."), reject: t("Task rejected."), reopen: t("Returned to the queue.") }[action] })
    } catch (failure) {
      setNotice({ message: failure.message, error: true })
    } finally {
      await refresh()
      actionInFlight.current = false
      setBusyId(null)
    }
  }

  async function submitTask(body, files = [], creationKey = null) {
    const importing = dialog.kind === 'import'
    let payload = body
    if (!importing && files.length) {
      payload = new FormData()
      payload.append('task', JSON.stringify(body))
      payload.append('request_key', creationKey)
      for (const file of files) payload.append('files', file)
    }
    const result = await api(path + (importing ? '/tasks/import' : files.length ? '/tasks/with-attachments' : '/tasks'), { method: 'POST', body: payload })
    setDialog(importing ? null : { kind: 'detail', id: result.id })
    setNotice({ message: importing ? result.count + t(" tasks imported.") : t("Task added.") })
    await refresh()
  }

  const newTask = (parentId) => setDialog({ kind: 'new', parentId })
  const openTask = (id) => { setNotice(null); setDialog({ kind: 'detail', id }) }
  function openTasks(status = '') {
    wikiNavigation.requestLeave(() => {
      setTaskFilter(status)
      setLeafOnly(!!status)
      setTab('tasks')
    })
  }
  const tab = (selectedTab === 'roster' && !data?.project.roster_enabled) || (selectedTab === 'documents' && data && !data.project.documents_enabled && !data.project.shared_documents_available) ? 'board' : selectedTab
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
  const requesterRole = data?.project.role === 'requester'
  const guest = requesterRole || data?.project.role === 'viewer'
  useEffect(() => { if (requesterRole) setTab(current => current === 'board' ? 'requests' : current) }, [requesterRole])
  const locationParams = new URLSearchParams(location.search)
  const viewerRole = data?.project.role === 'viewer'
  const actor = { ...user, guest, viewer: viewerRole }
  const closedFilter = <IncludeClosed checked={includeClosed} change={setIncludeClosed} />
  const current = dialog?.kind === 'detail' ? byId.get(dialog.id) : null
  const view = deadline ? dashboardView : tab
  const screen = { view, task_id: current?.id ?? null }
  if (!deadline && data && tab !== 'insight' && tab !== 'roster') {
    screen.tag_ids = selectedTags
    screen.include_closed = tab === 'tasks' ? ['done', 'rejected', 'all'].includes(taskFilter) : tab !== 'board' && includeClosed
    if (tab === 'board') screen.leaf_only = true
    if (tab === 'tasks') Object.assign(screen, { status: taskFilter || 'open', leaf_only: leafOnly })
    if (screenDetails?.view === tab) Object.assign(screen, screenDetails)
    if (tab === 'wbs') Object.assign(screen, wbsDetails)
  }
  const snapshot = JSON.stringify({ projectId: project.id, screen, taskTitle: current?.title,
    wbsScopes: view === 'wbs' ? visibleTasks.filter(task => !task.is_leaf).map(task => task.id) : undefined })
  useLayoutEffect(() => {
    reportScreen(JSON.parse(snapshot))
    return () => reportScreen(null)
  }, [reportScreen, snapshot])
  const info = data && branchInfo(data.tasks)
  async function completeTransfer(result) {
    setTransferIds(null)
    setTransferRevision(v => v + 1)
    const message = t('Transferred tasks: ', '이동한 태스크: ', '移動したタスク: ') + result.moved_count
    if (deadline) {
      onTransferComplete(message)
      closeDeadline()
    } else {
      closeDialog()
      setNotice({ message })
      await Promise.all([refresh(), reloadProjects()])
      window.dispatchEvent(new Event('taskline-change'))
    }
  }

  const closeDialog = closeDeadline || (() => {
    const url = new URL(location.href)
    if (url.searchParams.has('task')) {
      url.searchParams.delete('task')
      history.replaceState(history.state, '', url)
    }
    setDialog(null)
  })
  const taskDialogs = data && <>
          {!deadline && dialog?.kind === 'detail' && !current && <Dialog title={t("View tasks")} close={closeDialog}><p>{t("Task not found.")}</p></Dialog>}
          {dialog && ['new', 'import'].includes(dialog.kind) && <TaskForm tags={data.tags} key={dialog.kind + ':' + dialog.parentId} tasks={data.tasks} allowParent={!guest} kind={dialog.kind} initialParent={dialog.parentId}
            close={closeDialog} onSubmit={submitTask} />}
          {dialog?.kind === 'members' && data.project.role === 'admin' && <Dialog title={t("Project settings")} close={() => settingsCloseGuard.current ? settingsCloseGuard.current() : closeDialog()}><MemberSettings close={closeDialog} confirmDisableDocuments={wikiNavigation.confirmLeave} closeGuardRef={settingsCloseGuard} lifecycle={{ goHome: openHome }} tags={data.tags} user={user} path={path} project={data.project} members={data.members} refresh={async () => { await refresh(); await reloadProjects() }} /></Dialog>}
          {current && <TaskDetails data={data} key={current.id} tasks={data.tasks} info={info} openTask={openTask} refresh={refresh} task={current} path={path} actionError={notice?.error ? notice.message : null} user={actor} onAction={onAction} busy={busyId === current.id}
            close={closeDialog} newTask={newTask} onTransfer={guest ? null : setTransferIds} agentOpen={agentOpen} openAgent={openAgent} />}
          {transferIds && <TransferDialog projects={projects} sourceId={project.id} taskIds={transferIds} tasksById={byId} close={() => setTransferIds(null)} complete={completeTransfer} onExpired={onExpired} />}
  </>
  if (deadline) return taskDialogs && (current || dialog?.kind === 'new') ? taskDialogs :
    <Dialog title={t("Deadline tasks")} close={closeDialog}><p role="status">{loadError || (data ? t("Task not found.") : t("Loading tasks."))}</p></Dialog>

  return (
    <main id="workspace-content" className="main-area" tabIndex={-1}>
      <header className="topbar">
        <button className="icon-button mobile-nav-toggle" onClick={openNavigation} aria-label={t("Open project navigation")}><Menu size={20} /></button>
        <button className="breadcrumb-home" onClick={openHome}>{t("Home")}</button><ChevronRight size={15} /><h1>{data?.project.name || project.name}</h1>
        <div className="project-actions">
          <AgentButton expanded={agentOpen} openAgent={openAgent} />
          {data?.project.role === 'admin' && <button className="button secondary" onClick={() => setDialog({ kind: 'members' })}>{t("Project settings")}</button>}
          {data && <a className="button secondary" href={'/api' + path + '/export/tasks.csv'} download>{t('Export CSV', 'CSV 내보내기', 'CSVを出力')}</a>}
          {!viewerRole && <button className="button secondary" disabled={!data} onClick={() => setDialog({ kind: 'import' })}>{t("Import")}</button>}
          {!viewerRole && <button className="button primary" disabled={!data} onClick={() => newTask(null)}><Plus size={16} />{t(" New task")}</button>}
        </div>
      </header>
      {data?.project.archived && <div className="archive-banner" role="status"><strong>{t('This project is archived and read-only.', '이 프로젝트는 보관되어 읽기 전용입니다.', 'このプロジェクトはアーカイブ済みで読み取り専用です。')}</strong>
        {data.project.can_manage_lifecycle && <ProjectLifecycle project={data.project} path={path} done={async () => { await refresh(); await reloadProjects() }} goHome={() => { reloadProjects(); openHome() }} />}</div>}
      <div className="workspace project-workspace">
        {loadError && <div className="load-error"><p role="alert">{loadError}</p><button className="button secondary" onClick={refresh}>{t("Try again")}</button></div>}
        {!data && !loadError && <p role="status" className="muted">{t("Loading projects.")}</p>}
        {data && <>

          <div className="workspace-navigation"><nav className="view-tabs" aria-label={t("Project views")}>
            {[...(requesterRole ? [{ id: 'requests', label: t('My requests', '내 요청', '自分の依頼'), icon: ClipboardList }] : []), ...tabItems, ...((data.project.documents_enabled || (guest && data.project.shared_documents_available)) ? [{id:'documents',label:t('Documents', '문서', '文書'),icon:Folder}] : []), ...(data.project.roster_enabled ? [{id:'roster',label:t("Work schedule"),icon:CalendarDays}] : [])].map(({ id, label, icon: Icon }) => (
              <button key={id} aria-current={tab === id ? 'page' : undefined} onClick={() => id === tab ? undefined : id === 'tasks' ? openTasks() : wikiNavigation.requestLeave(() => setTab(id))}><Icon size={18} />{label}</button>
            ))}
          </nav>
          {tab !== 'roster' && tab !== 'insight' && tab !== 'documents' && <TagFilters key={tab} tags={data.tags} selected={selectedTags} setSelected={setTagIds} />}
          {tab !== 'roster' && <><button className="summary-toggle" aria-expanded={summaryOpen} aria-controls="workspace-summary" onClick={() => setSummaryOpen(!summaryOpen)}>
            {summaryOpen ? <ChevronDown size={15} /> : <ChevronRight size={15} />}{t("Project summary · Progress ")}{data.totals.progress}%
          </button>
          <div id="workspace-summary" hidden={!summaryOpen}>{data.project.description && <Description>{data.project.description}</Description>}{t("Leaf tasks: ", "최하위 태스크: ", "末端タスク: ")}{data.totals.total}{t(" · In progress: ")}{data.totals.active}{t(" · Done: ")}{data.totals.completed}{t(" items")}
            <div>{t("Progress averages each task’s non-rejected children equally, then averages the top-level tasks.", "진행률은 반려되지 않은 각 하위 태스크를 동일하게 평균한 후 최상위 태스크의 평균을 계산합니다.", "進捗率は却下されていない各子タスクを均等に平均し、その後、最上位タスクを平均します。")}</div></div></>}
          </div>

          {tab === 'insight' && <ProjectInsight path={path} data={data} openTask={openTask} />}
          {tab === 'board' && <Board onScreenDetails={setScreenDetails} tasks={matches.direct} byId={byId} user={actor} onAction={onAction} busyId={busyId} openTask={openTask} newTask={newTask} openTasks={openTasks} />}
          {tab === 'tree' && <Tree onScreenDetails={setScreenDetails} move={guest ? null : move} filters={closedFilter} tasks={visibleTasks} info={info} openTask={openTask} newTask={guest ? null : newTask} />}
          {tab === 'requests' && <MyRequests tasks={visibleTasks} openTask={openTask} newTask={newTask} canCreate={!viewerRole} />}
          {tab === 'wbs' && <Wbs screenCommand={screenCommand} onScreenDetails={setWbsDetails} move={guest ? null : move} filters={closedFilter} tasks={visibleTasks} info={info} openTask={openTask} />}
          {tab === 'tasks' && <TaskList onScreenDetails={setScreenDetails} tags={data.tags} selectedTags={selectedTags} setTagIds={setTagIds} clearTags={() => setTagIds([])} tasks={matches.direct} byId={byId} filter={taskFilter} setFilter={setTaskFilter}
            busyId={busyId} onAction={guest ? null : onAction} onTransfer={guest ? null : setTransferIds} transferRevision={transferRevision} leafOnly={leafOnly} setLeafOnly={setLeafOnly} openTask={openTask} newTask={newTask} />}
          {tab === 'roster' && <React.Suspense fallback={null}><Roster refresh={refresh} path={path} members={data.members} project={data.project} user={user}/></React.Suspense>}
          {tab === 'documents' && <React.Suspense fallback={<p role="status">{t('Loading documents…', '문서를 불러오는 중입니다…', '文書を読み込み中…')}</p>}>
            <Documents onDirtyChange={wikiNavigation.onDirtyChange} requestLeave={wikiNavigation.requestLeave} path={path} tasks={data.tasks} userId={user.id} readOnly={viewerRole} isGuest={requesterRole} isManager={data.project.role === 'admin'}
              publicIntake={data.project.public_intake} openTask={openTask} onScreenDetails={setScreenDetails}
              initialDocumentId={Number(locationParams.get('document')) || null} initialRevision={locationParams.get('revision')}
              initialPassage={locationParams.get('passage')} wikiRevision={locationParams.get('wiki_revision')}
              initialPageId={Number(locationParams.get('wiki_page')) || null} initialPageRevision={locationParams.get('wiki_page_revision')} />
          </React.Suspense>}
          {tab === 'team' && <Team filters={closedFilter} tasks={matches.direct.filter(t=>includeClosed || !isClosed(t))} members={data.members} user={user} openTask={openTask} />}
          {taskDialogs}
        </>}
      </div>
      {notice && <div className={'toast' + (notice.error ? ' toast-error' : '')} role={notice.error ? 'alert' : 'status'}>
        {notice.error ? <CircleHelp size={19} /> : <CheckCircle2 size={19} />}<span>{notice.message}</span>
        <button className="icon-button" onClick={() => setNotice(null)} aria-label={t("Close notification")}><X size={17} /></button>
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
      <button className="icon-button mobile-nav-toggle" onClick={openNavigation} aria-label={t("Open project navigation")}><Menu size={20} /></button>
      <Home size={17} /><h1>{t("Projects", "프로젝트", "プロジェクト")}</h1>
      <div className="project-actions"><AgentButton expanded={agentOpen} openAgent={openAgent} />{openPermissions && <button className="button secondary" onClick={openPermissions}>{t("Global permissions")}</button>}{openProject && <button className="button primary" disabled={!projects} onClick={openProject}><Plus size={19} />{t(" New project")}</button>}</div>
    </header>
    <div className="workspace home-workspace">
      {!!projects?.length && <div className="home-toolbar"><label className="search"><Search size={17} /><input type="search" aria-label={t("Search projects")} placeholder={t("Search name or description")} value={search} onChange={e => setSearch(e.target.value)} /></label></div>}
      {!!projects?.length && !matches.length && <Empty icon={Search} title={t("No projects match.")} action={<button className="button secondary" onClick={() => setSearch('')}>{t("Clear search")}</button>} />}
      {missingProject && <p className="error home-error" role="alert">{t("Project not found. Choose one below.")}</p>}
      {projects?.length === 0 && <Empty icon={FolderOpen} title={t("No projects yet.")} text={openProject ? t("Create a project to get started.") : t("Ask a project administrator to add you.")} />}
      {!projects && !error && <p role="status" className="muted">{t("Loading projects.")}</p>}
      {!!matches?.length && <div className="home-projects">
        {matches.map((project) => (
          <button key={project.id} className="home-project" onClick={() => selectProject(project.id)}>
            <span className={'project-emblem tone-' + (project.id % 6)}><Folder size={22} /></span>
            <span className="home-project-text"><strong>{project.name}{project.archived_at && <em className="badge-archived"> {t('Archived', '보관됨', 'アーカイブ済み')}</em>}</strong><small>{t("Leaf tasks: ")}{project.leaf_count ?? 0}{t(" items")}</small>
              <span className="home-work-counts"><b>{t("Unclaimed: ")}{project.todo ?? 0}{t(" items")}</b><b>{t("In progress ")}{project.doing ?? 0}{t(" items")}</b></span>{project.description && <Description preview>{project.description}</Description>}</span>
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
      if (revoking) setMessage(t("API token revoked."))
    } catch (failure) {
      handleError(failure)
    } finally {
      setBusy(false)
    }
  }

  async function copyToken() {
    try {
      await navigator.clipboard.writeText(token)
      setMessage(t("API token copied."))
    } catch {
      setMessage(t("Copy the token from the field manually."))
    }
  }

  const mcpConfig = `[mcp_servers.taskline]\nurl = "${window.location.origin}/api/mcp"\nbearer_token_env_var = "TASKLINE_API_TOKEN"`

  async function copyMcpConfig() {
    try {
      await navigator.clipboard.writeText(mcpConfig)
      setMessage(t("MCP configuration copied."))
    } catch {
      setMessage(t("Copy the MCP configuration from the field manually."))
    }
  }

  return <Dialog title={t("API token")} close={() => { if (!busy) close() }}>
    <div className="form">
      <p className="muted">{t("Use this token as a Bearer token in an external tool's Authorization header. Tokens are valid for 90 days.")}</p>
      {details?.expires_at && <p className="muted">{t("Expires: ")}{commentDate.format(new Date(details.expires_at))}{t(". Issuing a new token immediately revokes the old one.")}</p>}
      {token && <div className="token-result">
        <label>{t("Issued token")}<input value={token} readOnly onFocus={(event) => event.target.select()} /></label>
        <button className="button secondary" onClick={copyToken}>{t("Copy")}</button>
        <p className="muted">{t("Copy it to your integration's secret store before closing this dialog.")}</p>
      </div>}
      {message && <p className="muted" role="status">{message}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <div className="form-actions">
        {details?.expires_at && <button className="button secondary" disabled={busy} onClick={() => changeToken('DELETE')}>{t("Revoke token")}</button>}
        {details && <button className="button primary" disabled={busy} onClick={() => changeToken('POST')}>{details.expires_at ? t("Reissue token") : t("Issue token")}</button>}
      </div>
      <details className="agent-connect-guide" open><summary>{t("External agent connection guide")}</summary>
        <ol>
          <li>{t("Save the token issued in this dialog to ")}<code>TASKLINE_API_TOKEN</code>{locale === "en-US" && " "}{t("in the agent's environment.")}</li>
          <li>{t("Select ")}<strong>Streamable HTTP</strong>{locale === "en-US" && " "}{t("in your client and register the server URL below. Select Bearer authentication and provide the stored token.")}</li>
        </ol>
        <label>{t("MCP server URL")}<input readOnly value={window.location.origin+'/api/mcp'} onFocus={event => event.target.select()}/></label>
        <label>{t("Add to Codex configuration")}<textarea value={mcpConfig} readOnly rows={3} onFocus={event => event.target.select()} /></label>
        <div><button className="button secondary" type="button" onClick={copyMcpConfig}>{t("Copy MCP configuration")}</button></div>
        <p>{t("Reload the configuration, then run the ")}<code>projects</code>{t(" tool. A list of accessible projects confirms the connection.")}</p>
        <p>{t("REST API URL: ")}<code>{window.location.origin}/api</code>{t(". Use the same token in the ")}<code>Authorization: Bearer</code>{t(" header. ")}<a href="/api/docs" target="_blank" rel="noreferrer">{t("Open API documentation")}</a></p>
      </details>
    </div>
  </Dialog>
}

function projectFromLocation() {
  const match = /^\/projects\/([1-9]\d*)\/?$/.exec(window.location.pathname)
  return match ? Number(match[1]) : null
}

function SignedIn({ user, onExpired }) {
  const wikiNavigation = useWikiNavigation()
  const { requestLeave, saveDraft } = wikiNavigation
  const historyIndex = useRef(history.state?.tasklineIndex ?? 0)
  const replayHistory = useRef(false)
  const [projects, setProjects] = useState(null)
  const [active, setActive] = useState(projectFromLocation)
  const [dashboard, setDashboard] = useState(() => location.pathname === '/dashboard')
  const [deadline, setDeadline] = useState(null)
  const [dashboardView, setDashboardView] = useState('projects')
  const [workspaceScreen, reportScreen] = useState(null)
  const [dashboardRevision, setDashboardRevision] = useState(0)
  const [permissions, setPermissions] = useState(false)
  const [creating, setCreating] = useState(false)
  const [agentOpen, setAgentOpen] = useState(null)
  const [linkRevision, setLinkRevision] = useState(0)
  const [tokenOpen, setTokenOpen] = useState(false)
  const [mobileOpen, setMobileOpen] = useState(false)
  const [error, setError] = useState('')
  const sessionRequests = useRef(null)
  useLayoutEffect(() => {
    sessionRequests.current = new AbortController()
    return () => sessionRequests.current.abort()
  }, [])
  const projectLoad = useRef(0)
  const [transferMessage, setTransferMessage] = useState('')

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
    if (history.state?.tasklineIndex == null) history.replaceState({ ...history.state, tasklineIndex: historyIndex.current }, '')
    let afterRestore = null
    function onHistory(event) {
      const index = event.state?.tasklineIndex ?? 0
      if (afterRestore && index === historyIndex.current) {
        const ask = afterRestore
        afterRestore = null
        ask()
        return
      }
      const delta = index - historyIndex.current
      if (delta && saveDraft.current && !replayHistory.current) {
        // Restore the current entry before asking so Cancel also preserves Forward history.
        afterRestore = () => requestLeave(() => {
          replayHistory.current = true
          history.go(delta)
        })
        history.go(-delta)
        return
      }
      replayHistory.current = false
      historyIndex.current = index
      setDeadline(null)
      setDashboard(location.pathname === '/dashboard')
      load()
      setActive(projectFromLocation())
      setMobileOpen(false)
    }
    window.addEventListener('popstate', onHistory)
    return () => window.removeEventListener('popstate', onHistory)
  }, [load, requestLeave, saveDraft])

  const project = projects?.find(({ id }) => id === active)
  const agentProject = project || deadline?.project
  const globalView = dashboard ? 'dashboard_' + dashboardView : 'home'
  const agentContext = agentProject && workspaceScreen?.projectId === agentProject.id ? workspaceScreen : null
  const screen = agentContext?.screen ?? { view: project ? 'board' : globalView }
  // Discard a delayed calendar command if the user has left its originating view.
  const screenOrigin = useMemo(() => ({}), [agentProject?.id, screen.view, screen.task_id])
  const liveOrigin = useRef(null)
  const wbsScopes = useRef(null)
  useLayoutEffect(() => { wbsScopes.current = agentContext?.wbsScopes }, [agentContext])
  const [calendarCommand, setCalendarCommand] = useState(null)
  useLayoutEffect(() => {
    liveOrigin.current = screenOrigin
    return () => { liveOrigin.current = null }
  }, [screenOrigin])
  function applyScreenAction(action) {
    if (action?.type !== 'set_wbs_view' || screen.view !== 'wbs' || liveOrigin.current !== screenOrigin) return false
    if (action.scope_task_id != null && !wbsScopes.current?.includes(action.scope_task_id)) return false
    setCalendarCommand({ origin: screenOrigin, action })
    return true
  }
  const viewLabel = tabItems.find(item => item.id === screen.view)?.label ?? ({
    roster: t("Work schedule"), home: t("Project home"), dashboard_projects: t("Projects","프로젝트별 현황","プロジェクト別状況"),
    dashboard_developers: t("Developer workload"),
  })[screen.view]
  function selectProject(id, showDashboard = false) {
    const path = showDashboard ? '/dashboard' : id === null ? '/' : '/projects/' + id
    if (location.pathname === path) { setMobileOpen(false); return }
    requestLeave(() => {
      setDeadline(null)
      setDashboard(showDashboard)
      historyIndex.current += 1
      history.pushState({ tasklineIndex: historyIndex.current }, '', path)
      setActive(id)
      setMobileOpen(false)
    })
  }
  // Open an assistant citation inside the app so the conversation, drafts and pending answers stay mounted.
  function openLink(href) {
    const url = new URL(href, window.location.origin)
    const match = /^\/projects\/([1-9]\d*)\/?$/.exec(url.pathname)
    const id = match ? Number(match[1]) : null
    if (url.origin !== window.location.origin || !id || !projects?.some(item => item.id === id)) { window.location.assign(url.href); return }
    requestLeave(() => {
      setDeadline(null)
      setDashboard(false)
      historyIndex.current += 1
      history.pushState({ tasklineIndex: historyIndex.current }, '', url.pathname + url.search)
      setActive(id)
      setLinkRevision(value => value + 1)
      setMobileOpen(false)
    })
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
      resetAgentStore()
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
      }}>{t("Skip to content")}</a>
      <Sidebar openLink={openLink} dashboard={dashboard} openDashboard={() => selectProject(null, true)} projects={projects} projectId={project?.id ?? null} selectProject={selectProject} openHome={openHome}
        openProject={user.is_admin || user.can_create ? openProject : null} openToken={openToken} user={user} logout={() => requestLeave(logout)}
        mobileOpen={mobileOpen} closeMobile={() => setMobileOpen(false)} />
      {error && <div className="toast toast-error" role="alert"><span>{error}</span><button className="button secondary" onClick={load}>{t("Try again")}</button></div>}
      {transferMessage && <div className="toast" role="status"><span>{transferMessage}</span><button className="icon-button" onClick={() => setTransferMessage('')} aria-label={t('Close', '닫기', '閉じる')}><X size={17} /></button></div>}
      {project ? <Workspace key={project.id + ':' + linkRevision} wikiNavigation={wikiNavigation} screenCommand={calendarCommand?.origin === screenOrigin ? calendarCommand.action : null} reportScreen={reportScreen} projects={projects} reloadProjects={load} agentOpen={agentOpen} openAgent={() => setAgentOpen(open => !open)} project={project} user={user} openHome={openHome}
        openNavigation={() => setMobileOpen(true)} onExpired={onExpired} /> :
        dashboard ? <main id="workspace-content" className="main-area" tabIndex={-1}>
          <header className="topbar"><button className="icon-button mobile-nav-toggle" onClick={()=>setMobileOpen(true)} aria-label={t("Open project navigation")}><Menu size={20}/></button><BarChart3 size={17}/><h1>{t("Dashboard")}</h1><div className="project-actions"><AgentButton expanded={agentOpen} openAgent={()=>setAgentOpen(open=>!open)}/></div></header>
          <div className="workspace"><Dashboard view={dashboardView} setView={setDashboardView} selectProject={selectProject} revision={dashboardRevision} openDeadline={setDeadline}/>
            {deadline && <Workspace wikiNavigation={wikiNavigation} reportScreen={reportScreen} dashboardView={globalView} key={deadline.id} deadline={deadline} project={deadline.project} projects={projects} reloadProjects={load} agentOpen={agentOpen} openAgent={() => setAgentOpen(open => !open)} onTransferComplete={message => { setTransferMessage(message); load(); window.dispatchEvent(new Event('taskline-change')) }} user={user} onExpired={onExpired}
              closeDeadline={() => { setDeadline(null); setDashboardRevision(v => v + 1) }} />}</div></main> :
        <ProjectHome admin={user.is_admin} agentOpen={agentOpen} openAgent={() => setAgentOpen(open => !open)} openPermissions={user.is_admin ? () => setPermissions(true) : null} projects={projects} selectProject={selectProject} openProject={user.is_admin || user.can_create ? openProject : null} openNavigation={() => setMobileOpen(true)}
          missingProject={active !== null && !!projects} error={error} />}
      {permissions && <Dialog title={t("Global permissions")} close={() => setPermissions(false)}><CreationSettings user={user} close={() => setPermissions(false)} /></Dialog>}
      {creating && <NewProject close={() => setCreating(false)} onCreate={onCreate} />}
      {agentOpen !== null && <React.Suspense fallback={null}><Assistant navigate={openLink} applyScreenAction={applyScreenAction} project={agentProject} screen={screen} viewLabel={viewLabel} taskTitle={agentContext?.taskTitle} visible={agentOpen}
        close={() => { setAgentOpen(false); document.querySelector('.agent-launch')?.focus() }}
        logout={() => requestLeave(logout)} openToken={openToken} changed={() => { load(); window.dispatchEvent(new Event('taskline-change')) }} /></React.Suspense>}
      <WikiLeavePrompt navigation={wikiNavigation} Dialog={Dialog} />
      {tokenOpen && <TokenDialog close={() => setTokenOpen(false)} onExpired={onExpired} />}
    </div>
  )
}

function App() {
  const [user, setUser] = useState(undefined)
  const [error, setError] = useState('')
  const expire = useCallback(() => { resetAgentStore(); setUser(null) }, [])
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
  if (error) return <main className="startup"><p role="alert">{error}</p><button className="button primary" onClick={load}>{t("Try again")}</button></main>
  if (user === undefined) return <main className="startup"><Brand /><p role="status">{t("Loading workspace.")}</p></main>
  return user ? <SignedIn user={user} onExpired={expire} /> : <AuthScreen onAuth={account => { resetAgentStore(); setUser(account) }} />
}

createRoot(document.getElementById('root')).render(<App />)
