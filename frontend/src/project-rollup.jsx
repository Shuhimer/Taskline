import { isGroup, isWorkLeaf, subtaskRanges } from './task-kind'
import React, { useCallback, useEffect, useState } from 'react'
import { api } from './api.js'
import { branchInfo } from './boards.jsx'
import { locale, t } from './i18n.js'
import { collectPeople, collectRoster, leafMetrics, projectSchedule, projectTasks, taskKey } from './project-rollup-data.js'
import { textMatcher } from './search.js'
import { GroupIcon, IncludeClosed, Progress, TaskStatus, isClosed, statuses, taskCode } from './ui.jsx'
import { dayPosition, taskBarBounds } from './wbs-period.js'
import './project-rollup.css'

const headers = {
  insight: t('Project summary'),
  board: t('Kanban board'),
  tree: t('Task tree'),
  wbs: t('Gantt chart (WBS)'),
  tasks: t('All tasks'),
  team: t('Team workload'),
  documents: t('Documents', '문서', '文書'),
  roster: t('Work schedule'),
}
const projectLabel = t('Project', '프로젝트', 'プロジェクト')
const allProjectsLabel = t('All projects', '모든 프로젝트', 'すべてのプロジェクト')
const emptyTasks = t('No tasks to display.', '표시할 태스크가 없습니다.', '表示できるタスクがありません。')
const leafLabel = t('Leaf tasks', '최하위 태스크', '末端タスク')
const overdueLabel = t('Overdue', '마감 지연', '期限超過')
const numberFormat = new Intl.NumberFormat(locale, { maximumFractionDigits: 1 })
const dateFormat = new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeZone: 'UTC' })

function useProjectReads(scopes, load, requestKey, refreshKey, interval = 30000) {
  const ids = scopes.map(item => item.id).join(',')
  const roles = scopes.map(item => [item.id, item.role]).join(',')
  const key = roles + ':' + requestKey
  const [result, setResult] = useState(null)
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (!ids) return
    let active
    async function refresh() {
      if (active) return
      const controller = new AbortController()
      active = controller
      const projectIds = ids.split(',').map(Number)
      const rows = []
      let next = 0
      async function read() {
        while (next < projectIds.length && !controller.signal.aborted) {
          const index = next++
          const id = projectIds[index]
          try { rows[index] = { id, data: await load(id, controller.signal) } }
          catch (error) { rows[index] = { id, error } }
        }
      }
      await Promise.all(Array.from({ length: Math.min(6, projectIds.length) }, read))
      if (!controller.signal.aborted) setResult({ key, rows })
      active = null
    }
    refresh()
    const timer = window.setInterval(() => { if (!document.hidden) refresh() }, interval)
    window.addEventListener('focus', refresh)
    return () => {
      active?.abort()
      window.clearInterval(timer)
      window.removeEventListener('focus', refresh)
    }
  }, [ids, key, load, refreshKey, attempt, interval])
  return {
    rows: result?.key === key ? result.rows : [],
    pending: Boolean(ids) && result?.key !== key,
    retry: () => setAttempt(attempt => attempt + 1),
  }
}
const workspacePath = id => '/projects/' + id
const loadWorkspace = (id, signal) => api(workspacePath(id) + '?include_closed=true', { signal })

function ReadState({ result }) {
  const failures = result.rows.filter(row => row.error).length
  return <>
    {result.pending && <p role="status" className="muted">{t('Loading projects.')}</p>}
    {failures > 0 && <div className="project-rollup-error">
      <p role="alert">{t(
        `Could not load data for ${failures} projects.`,
        `프로젝트 ${failures}개의 데이터를 불러오지 못했습니다.`,
        `${failures}件のプロジェクトのデータを読み込めませんでした。`,
      )}</p>
      <button type="button" className="button secondary" onClick={result.retry}>{t('Try again')}</button>
    </div>}
  </>
}

function TextButton({ children, onClick }) {
  return <button type="button" className="project-rollup-link" onClick={onClick}>{children}</button>
}

function TaskButton({ task, projectId = task.projectId, openTask }) {
  return <TextButton onClick={() => openTask(projectId, task.id)}><GroupIcon task={task}/>{task.title}</TextButton>
}

function Badge({ name }) {
  return <span className="project-rollup-badge">{name}</span>
}

function ProjectSelect({ scopes, value, change }) {
  return <label>{projectLabel} <select value={value} onChange={event => change(event.target.value)}>
    <option value="">{allProjectsLabel}</option>
    {scopes.map(({ project }) => <option key={project.id} value={project.id}>{project.name}</option>)}
  </select></label>
}

function SummaryMetrics({ title, metrics }) {
  return <section className="project-rollup-panel project-rollup-metrics">
    <h3>{title}</h3>
    <div><span>{t('Progress')}</span><strong>{numberFormat.format(metrics.progress)}%</strong></div>
    <Progress value={metrics.progress} label={title + ' · ' + t('Progress')} />
    <dl>{[[leafLabel, metrics.total], ...statuses.map(status => [status.label, metrics[status.id]]),
      [overdueLabel, metrics.overdue]].map(([label, value]) =>
      <div key={label}><dt>{label}</dt><dd>{numberFormat.format(value)}</dd></div>
    )}</dl>
  </section>
}

function Summary({ scopes, project, tasks, openProject }) {
  const current = scopes.find(scope => scope.project.id === project.id)
  const descendants = scopes.filter(scope => scope.project.id !== project.id)
  return <>
    <div className="project-rollup-cards">
      {current && <SummaryMetrics title={t('This project', '현재 프로젝트', 'このプロジェクト')} metrics={leafMetrics(current.tasks)} />}
      <SummaryMetrics title={t('This project and its descendants', '현재 및 하위 프로젝트', 'このプロジェクトと下位プロジェクト')} metrics={leafMetrics(tasks)} />
    </div>
    <p className="muted">{t(
      'Progress is the average of visible leaf tasks, excluding rejected tasks.',
      '진행률은 볼 수 있는 최하위 태스크 중 반려되지 않은 태스크의 평균입니다.',
      '進捗率は、閲覧できる末端タスクのうち却下されていないタスクの平均です。',
    )}</p>
    {descendants.length > 0 && <div className="project-rollup-scroll">
      <table><caption>{t('Descendant project breakdown', '하위 프로젝트별 현황', '下位プロジェクトの内訳')}</caption>
        <thead><tr><th scope="col">{projectLabel}</th><th scope="col">{leafLabel}</th>
          {statuses.map(({ id, label }) => <th scope="col" key={id}>{label}</th>)}
          <th scope="col">{overdueLabel}</th><th scope="col">{t('Progress')}</th>
        </tr></thead>
        <tbody>{descendants.map(({ project, tasks }) => {
          const metrics = leafMetrics(tasks)
          return <tr key={project.id}><th scope="row"><TextButton onClick={() => openProject(project.id)}>{project.name}</TextButton></th>
            <td>{metrics.total}</td>{statuses.map(({ id }) => <td key={id}>{metrics[id]}</td>)}
            <td>{metrics.overdue}</td><td>{numberFormat.format(metrics.progress)}%</td>
          </tr>
        })}</tbody>
      </table>
    </div>}
  </>
}

function Kanban({ tasks, openTask }) {
  const columns = Object.fromEntries(statuses.map(({ id }) => [id, []]))
  for (const task of tasks) if (isWorkLeaf(task) && columns[task.status]) columns[task.status].push(task)
  return <div className="project-rollup-board">
    {statuses.map(({ id, label, icon: Icon }) => <section className="project-rollup-panel" key={id}>
      <h3><Icon size={16} aria-hidden="true" /> {label} <small>{columns[id].length}</small></h3>
      {columns[id].length ? <ul className="project-rollup-list">
        {columns[id].map(task => <li className="project-rollup-card" key={taskKey(task)}>
          <Badge name={task.projectName} />
          <TaskButton task={task} openTask={openTask} />
          <small>{[task.assignee_name, task.due_date].filter(Boolean).join(' · ')}</small>
        </li>)}
      </ul> : <p className="muted">{emptyTasks}</p>}
    </section>)}
  </div>
}

function Tree({ scopes, openTask, openProject }) {
  const [includeClosed, setIncludeClosed] = useState(false)
  return <>
    <IncludeClosed checked={includeClosed} change={setIncludeClosed} />
    {scopes.map(({ project, tasks }) => {
      const { positions } = branchInfo(tasks)
      const visible = tasks.filter(task => includeClosed || !isClosed(task))
      return <details key={project.id} className="project-rollup-panel" open>
        <summary>{project.name} <small>{visible.length}</small></summary>
        <TextButton onClick={() => openProject(project.id)}>{t('Open project', '프로젝트 열기', 'プロジェクトを開く')}</TextButton>
        {visible.length ? <ul className="project-rollup-list project-rollup-tree">
          {visible.map(task => {
            const { depth, number } = positions.get(task.id)
            return <li key={task.id} style={{ '--tree-depth': Math.min(depth, 10) }}>
              <span className="muted">{number}</span><TaskButton task={task} projectId={project.id} openTask={openTask} />
              <TaskStatus task={task} status={task.status} />
            </li>
          })}
        </ul> : <p className="muted">{emptyTasks}</p>}
      </details>
    })}
  </>
}

function TimelineBar({ task, range, start, end, onClick }) {
  const datesForBar = range || task
  const bounds = taskBarBounds(datesForBar, start, end, dayPosition)
  if (!bounds) return <small className="muted">{t('Unscheduled')}</small>
  const dates = [datesForBar.planned_start, datesForBar.due_date].filter(Boolean).join(' – ')
  return <button type="button" className="project-rollup-bar" data-group={isGroup(task)} data-status={task.status}
    style={{ '--bar-start': (bounds.left - start) / (end - start) * 100 + '%',
      '--bar-width': (bounds.right - bounds.left) / (end - start) * 100 + '%' }}
    title={dates} aria-label={task.title + ' · ' + dates} onClick={onClick} />
}

function Timeline({ scopes, openTask, openProject }) {
  const [includeClosed, setIncludeClosed] = useState(false)
  const groups = scopes.map(({ project, tasks }) => {
    const { positions } = branchInfo(tasks)
    const visible = tasks.filter(task => includeClosed || !isClosed(task))
    return { project, visible, positions, ranges: subtaskRanges(visible), bar: { title: project.name, ...projectSchedule(visible) } }
  })
  const schedule = projectSchedule(groups.map(group => group.bar))
  const start = schedule.planned_start ? dayPosition(schedule.planned_start) : 0
  const end = schedule.due_date ? dayPosition(schedule.due_date, true) : 1
  const dayAt = offset => dateFormat.format(new Date((start + offset) * 86400000))
  return <>
    <IncludeClosed checked={includeClosed} change={setIncludeClosed} />
    {!schedule.planned_start && <p className="muted">{t('No scheduled tasks.')}</p>}
    <div className="project-rollup-scroll" role="region" aria-label={headers.wbs} tabIndex={0}>
      <table className="project-rollup-timeline">
        <thead><tr><th scope="col">{t('Project or task', '프로젝트 또는 태스크', 'プロジェクトまたはタスク')}</th>
          <th scope="col">{schedule.planned_start ? <span className="project-rollup-dates">
            <span>{dayAt(0)}</span>{end - start > 1 && <span>{dayAt(end - start - 1)}</span>}
          </span> : t('Schedule', '일정', '日程')}</th></tr></thead>
        {groups.map(({ project, visible, positions, ranges, bar }) => <tbody key={project.id}>
          <tr className="project-rollup-timeline-group">
            <th scope="row"><TextButton onClick={() => openProject(project.id)}>{project.name}</TextButton></th>
            <td><div className="project-rollup-track"><TimelineBar task={bar} start={start} end={end} onClick={() => openProject(project.id)} /></div></td>
          </tr>
          {visible.map(task => <tr key={task.id}>
            <th scope="row" style={{ '--tree-depth': Math.min(positions.get(task.id).depth + 1, 10) }}>
              <TaskButton task={task} projectId={project.id} openTask={openTask} />
            </th>
            <td><div className="project-rollup-track"><TimelineBar task={task} range={isGroup(task) && ranges.get(task.id)} start={start} end={end} onClick={() => openTask(project.id, task.id)} /></div></td>
          </tr>)}
        </tbody>)}
      </table>
    </div>
  </>
}

function AllTasks({ scopes, tasks, openTask }) {
  const [projectId, setProjectId] = useState('')
  const [status, setStatus] = useState('open')
  const [query, setQuery] = useState('')
  const match = textMatcher(query)
  const selected = scopes.some(scope => String(scope.project.id) === projectId) ? projectId : ''
  const shown = tasks.filter(task => (!selected || String(task.projectId) === selected) &&
    (status === 'all' || (status === 'open' ? !isClosed(task) : task.status === status)) &&
    match(task.title, taskCode(task.id), task.description, task.assignee_name))
  return <>
    <div className="project-rollup-filters">
      <ProjectSelect scopes={scopes} value={selected} change={setProjectId} />
      <label>{t('Status')} <select value={status} onChange={event => setStatus(event.target.value)}>
        <option value="open">{t('Open')}</option><option value="all">{t('All')}</option>
        {statuses.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
      </select></label>
      <label>{t('Search tasks')} <input type="search" value={query} onChange={event => setQuery(event.target.value)} /></label>
    </div>
    {shown.length ? <div className="project-rollup-scroll">
      <table aria-label={headers.tasks}>
        <thead><tr><th scope="col">{t('Task')}</th><th scope="col">{projectLabel}</th><th scope="col">{t('Status')}</th>
          <th scope="col">{t('Assignee')}</th><th scope="col">{t('Due date')}</th></tr></thead>
        <tbody>{shown.map(task => <tr key={taskKey(task)}>
          <th scope="row"><TaskButton task={task} openTask={openTask} /></th><td><Badge name={task.projectName} /></td>
          <td><TaskStatus task={task} status={task.status} /></td><td>{task.assignee_name || '—'}</td>
          <td className={task.overdue ? 'late' : undefined}>{task.due_date || '—'}</td>
        </tr>)}</tbody>
      </table>
    </div> : <p className="muted">{emptyTasks}</p>}
  </>
}

function Workload({ scopes, openTask }) {
  const people = collectPeople(scopes).sort((a, b) => b.overdue - a.overdue ||
    b.tasks.length - a.tasks.length || a.name.localeCompare(b.name, locale))
  return people.length ? <div className="project-rollup-cards">{people.map(person =>
    <article key={person.id} className="project-rollup-panel">
      <h3>{person.name}</h3>
      <div className="project-rollup-badges">{[...person.projects].map(([id, name]) => <Badge key={id} name={name} />)}</div>
      <p>{t('In progress')} <strong>{person.tasks.length}</strong> · {overdueLabel} <strong>{person.overdue}</strong></p>
      {person.tasks.length > 0 && <ul className="project-rollup-list project-rollup-work">
        {person.tasks.map(task => <li key={taskKey(task)}>
          <TaskButton task={task} openTask={openTask} /><Badge name={task.projectName} />
          {task.due_date && <time dateTime={task.due_date} className={task.overdue ? 'late' : undefined}>{task.due_date}</time>}
        </li>)}
      </ul>}
    </article>)}</div> : <p className="muted">{t('No project members to display.')}</p>
}

const documentLimit = 20
function DocumentResults({ project, documents, hits }) {
  const byDocument = new Map()
  for (const hit of hits) {
    if (!byDocument.has(hit.document_id)) byDocument.set(hit.document_id, hit)
  }
  const titles = new Map(documents.map(document => [document.id, document.title]))
  for (const [id, hit] of byDocument) titles.set(id, hit.title)
  if (!titles.size) return null
  return <section className="project-rollup-panel">
    <h3>{project.name}</h3>
    <ul className="project-rollup-list project-rollup-docs">
      {[...titles].map(([id, title]) => {
        const hit = byDocument.get(id)
        const params = new URLSearchParams({ document: id })
        if (hit) {
          params.set('revision', hit.revision)
          params.set('passage', hit.ordinal)
        }
        return <li key={id}>
          <a href={workspacePath(project.id) + '?' + params}>{title}</a>
          {hit?.content && <p className="muted">{hit.content}</p>}
        </li>
      })}
    </ul>
  </section>
}

function Documents({ scopes, refreshKey }) {
  const [draft, setDraft] = useState('')
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(0)
  const eligible = scopes.map(scope => scope.project)
    .filter(project => project.documents_enabled || project.shared_documents_available)
  const load = useCallback(async (id, signal) => {
    const path = workspacePath(id) + '/documents'
    const paging = { limit: documentLimit, offset: page * documentLimit }
    const list = await api(path + '?' + new URLSearchParams({ ...paging, name: query.slice(0, 120) }), { signal })
    if (!query) return { list, hits: null }
    try {
      const hits = await api(path + '/knowledge-search?' + new URLSearchParams({ q: query, ...paging }), { signal })
      return { list, hits }
    } catch (error) {
      if (signal.aborted || [401, 403, 404].includes(error.status)) throw error
      return { list, hits: { passages: [], errors: ['documents'] } }
    }
  }, [page, query])
  const result = useProjectReads(eligible, load, JSON.stringify([query, page]), refreshKey)
  const projects = new Map(eligible.map(project => [project.id, project]))
  const shown = result.rows.filter(({ data }) => data)
  const searchUnavailable = shown.some(({ data }) => data.hits?.errors?.includes('documents'))
  const hasMore = shown.some(({ data }) => data.list.has_more || (data.hits?.has_more && data.hits.passages.length === documentLimit))
  return <>
    <form className="project-rollup-filters" onSubmit={event => {
      event.preventDefault()
      setQuery(draft.trim())
      setPage(0)
    }}>
      <label>{t('Search documents', '문서 검색', '文書を検索')} <input type="search" maxLength={120} value={draft} onChange={event => setDraft(event.target.value)} /></label>
      <button className="button secondary">{t('Search', '검색', '検索')}</button>
    </form>
    <ReadState result={result} />
    {searchUnavailable && <p role="alert" className="muted">{t(
      'Content search is unavailable for some projects.',
      '일부 프로젝트의 본문을 검색할 수 없습니다.',
      '一部のプロジェクトで本文を検索できません。',
    )}</p>}
    {shown.map(({ id, data }) => <DocumentResults key={id} project={projects.get(id)}
      documents={data.list.documents} hits={data.hits?.passages ?? []} />)}
    {!result.pending && !result.rows.some(row => row.error) && !shown.some(({ data }) => data.list.documents.length || data.hits?.passages.length) &&
      <p className="muted">{t('No documents to display.', '표시할 문서가 없습니다.', '表示できる文書がありません。')}</p>}
    {(page > 0 || hasMore) && <div className="project-rollup-filters">
      {page > 0 && <button type="button" className="button secondary" onClick={() => setPage(page - 1)}>{t('Previous page', '이전 페이지', '前のページ')}</button>}
      {hasMore && <button type="button" className="button secondary" onClick={() => setPage(page + 1)}>{t('Next page', '다음 페이지', '次のページ')}</button>}
    </div>}
  </>
}

function currentMonth() {
  const now = new Date()
  return now.getFullYear() + '-' + String(now.getMonth() + 1).padStart(2, '0')
}

function Roster({ scopes, refreshKey }) {
  const [month, setMonth] = useState(currentMonth)
  const validMonth = /^(?!0000)[0-9]{4}-(0[1-9]|1[0-2])$/.test(month)
  const eligible = validMonth ? scopes.map(scope => scope.project)
    .filter(project => project.roster_enabled && project.role !== 'requester' && !project.requester_scope) : []
  const load = useCallback((id, signal) => api(workspacePath(id) + '/roster?' +
    new URLSearchParams({ month: month + '-01', effective: 'true' }), { signal }), [month])
  const result = useProjectReads(eligible, load, month, refreshKey)
  const people = collectRoster(scopes, result.rows).sort((a, b) => a.name.localeCompare(b.name, locale))
  const [year, monthNumber] = month.split('-').map(Number)
  const lastDay = new Date(2000 + year % 400, monthNumber, 0).getDate()
  const days = validMonth ? Array.from({ length: lastDay }, (_, index) => index + 1) : []
  const working = t('Working day', '근무일', '勤務日')
  const off = t('Day off', '휴무일', '休日')
  return <>
    <div className="project-rollup-filters"><label>{t('Month', '월', '月')} <input type="month" min="0001-01" max="9999-12" value={month} onChange={event => setMonth(event.target.value)} /></label></div>
    <ReadState result={result} />
    {people.length > 0 && <>
      <div className="project-rollup-roster-legend"><span><i data-working="true" /> {working}</span><span><i /> {off}</span></div>
      <div className="project-rollup-scroll" role="region" aria-label={headers.roster} tabIndex={0}>
        <table className="project-rollup-roster">
          <thead><tr><th scope="col">{t('Member', '구성원', 'メンバー')}</th><th scope="col">{t('Projects', '참여 프로젝트', '参加プロジェクト')}</th>
            {days.map(day => <th scope="col" key={day}>{day}</th>)}</tr></thead>
          <tbody>{people.map(person => <tr key={person.id}><th scope="row">{person.name}</th>
            <td><div className="project-rollup-badges">{[...person.projects].map(([id, name]) => <Badge key={id} name={name} />)}</div></td>
            {days.map(day => <td key={day}><span className="project-rollup-day" data-working={person.working.has(day)}
              role="img" aria-label={person.working.has(day) ? working : off} /></td>)}
          </tr>)}</tbody>
        </table>
      </div>
    </>}
    {validMonth && !people.length && !result.pending && !result.rows.some(row => row.error) &&
      <p className="muted">{t('No project members to display.')}</p>}
  </>
}

export function ProjectRollup({ project, projects, view, openTask, openProject, data, refreshKey }) {
  const needsCurrent = data?.project.id !== project.id
  const requested = needsCurrent ? projects : projects.filter(item => item.id !== project.id)
  const result = useProjectReads(requested, loadWorkspace, '', refreshKey, 12000)
  const scopesById = new Map(result.rows.filter(({ data }) => data).map(({ id, data }) => [id, data]))
  if (!needsCurrent) scopesById.set(project.id, data)
  const scopes = projects.map(item => scopesById.get(item.id))
    .filter(scope => scope && (!scope.project.archived || scope.project.id === project.id))
  const tasks = ['insight', 'board', 'tasks'].includes(view) ? projectTasks(scopes) : []
  return <section className="project-rollup">
    <h2>{headers[view]}</h2>
    <ReadState result={result} />
    {scopes.length > 0 && <>
      {view === 'insight' && <Summary scopes={scopes} project={project} tasks={tasks} openProject={openProject} />}
      {view === 'board' && <Kanban tasks={tasks} openTask={openTask} />}
      {view === 'tree' && <Tree scopes={scopes} openTask={openTask} openProject={openProject} />}
      {view === 'wbs' && <Timeline scopes={scopes} openTask={openTask} openProject={openProject} />}
      {view === 'tasks' && <AllTasks scopes={scopes} tasks={tasks} openTask={openTask} />}
      {view === 'team' && <Workload scopes={scopes} openTask={openTask} />}
      {view === 'documents' && <Documents scopes={scopes} refreshKey={refreshKey} />}
      {view === 'roster' && <Roster scopes={scopes} refreshKey={refreshKey} />}
    </>}
  </section>
}
