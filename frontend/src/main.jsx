import { locale, t } from './i18n'
import { filterIds, labelOptions, matchesLabels, readFilter, visibleFilter, writeFilter } from './project-labels'
import { LabelList, ProjectLabelFilter, clearFilterLabel } from './project-label-controls'
import { useWikiNavigation, WikiLeavePrompt } from './wiki-navigation'
import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  BarChart3, CheckCircle2, ChevronDown, ChevronRight, CircleHelp, ClipboardList, Folder, FolderOpen, GitBranch, Menu,
  CalendarDays, Repeat, Home, LayoutGrid, Plus, Search, UsersRound, X,
} from 'lucide-react'
import { textMatcher } from './search'
import { api } from './api'
import { Dashboard, ProjectInsight, TagFilters, tagMatches } from './insights'
import { projectScope } from './descendants'
import { useProjectScreen } from './task-screen'
import { HomeHierarchy, ProjectHierarchySwitch } from './home-hierarchy'
import { MyRequests } from './my-requests'
import { resetAgentStore } from './agent-store'
import { ActionMenu, AgentButton, Brand, Dialog, Empty, IncludeClosed, isClosed } from './ui'
import { Board, Team, Tree, Wbs, branchInfo } from './boards'
import { TaskDetails, TaskForm, TransferDialog } from './task-detail'
import { Assistant, BulkDialog, CreationSettings, Description, Documents, MemberSettings, ProjectLifecycle, RecurringDialog, Roster, SystemStatusDialog, TokenDialog, TwoStepDialog } from './lazy'
import { TaskList } from './task-list'
import { NewProject, Sidebar } from './sidebar'
import { ShortcutHelp, useShortcuts } from './shortcuts'
import { readViewParams, writeViewParams } from './view-params'
import { AuthScreen } from './auth'
import './theme.css'
import './styles.css'


const tabItems = [
  { id: 'insight', label: t("Overview"), icon: BarChart3 },
  { id: 'board', label: t("Kanban board"), icon: LayoutGrid },
  { id: 'tree', label: t("Task tree"), icon: GitBranch },
  { id: 'wbs', label: t("Gantt chart (WBS)"), icon: BarChart3 },
  { id: 'team', label: t("Team workload"), icon: UsersRound },
  { id: 'tasks', label: t("All tasks"), icon: ClipboardList },
]


const ProjectRollup = React.lazy(() => import('./project-rollup').then(module => ({ default: module.ProjectRollup })))

function Workspace({ openLink, selectProject, wikiNavigation, screenCommand, reportScreen, dashboardView, deadline, closeDeadline, reloadProjects, projects, onTransferComplete, agentOpen, openAgent, project, user, openHome, openNavigation, onExpired }) {
  const [data, setData] = useState(null)
  const [selectedTab, setTab] = useState(() => { const params = new URLSearchParams(location.search); return params.has('document') || params.has('wiki') || params.has('wiki_page') ? 'documents' : readViewParams(location.search).tab || 'board' })
  const [screenDetails, setScreenDetails] = useState(null)
  const [wbsDetails, setWbsDetails] = useState(null)
  const [tagIds,setTagIds] = useState(() => readViewParams(location.search).tagIds || [])
  const [summaryOpen, setSummaryOpen] = useState(false)
  const [includeClosed, setIncludeClosed] = useState(false)
  const [taskFilter, setTaskFilter] = useState(() => readViewParams(location.search).status || '')
  const [leafOnly, setLeafOnly] = useState(() => !!readViewParams(location.search).leafOnly)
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
  const [bulkIds, setBulkIds] = useState(null)
  const revision = useRef(0)
  const workspaceTag = useRef(null)
  const actionInFlight = useRef(false)
  const path = '/projects/' + project.id

  const refresh = useCallback(async ({ fresh, throwOnError } = {}) => {
    const request = ++revision.current
    try {
      const meta = {}
      const workspace = await api(path + '?include_closed=true', { meta, fresh })
      if (throwOnError && request !== revision.current) throw new Error(t('Refresh interrupted. Try again.', '새로고침이 중단되었습니다. 다시 시도하세요.', '更新が中断されました。もう一度お試しください。'))
      if (request === revision.current) {
        // An identical response (same ETag) needs no state update, which spares re-rendering large task lists.
        if (!meta.etag || meta.etag !== workspaceTag.current) setData(workspace)
        workspaceTag.current = meta.etag
        setLoadError('')
      }
    } catch (failure) {
      if (request !== revision.current) {
        if (throwOnError) throw failure
        return
      }
      if (failure.status === 401) onExpired()
      else { if ([403, 404].includes(failure.status)) { setData(null); workspaceTag.current = null } setLoadError(failure.message) }
      if (throwOnError) throw failure
    }
  }, [path, onExpired])

  useEffect(() => {
    refresh()
    let polls = 0
    // Every ~5 minutes skip revalidation and reload fully, as a safety net for any input the ETag does not track.
    const timer = window.setInterval(() => { if (!document.hidden) refresh({ fresh: ++polls % 25 === 0 }) }, 12000)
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
  const [combined, setCombined] = useState(false)
  const scope = useMemo(() => projectScope(projects, project), [projects, project])
  const hasChildren = scope.length > 1 && !deadline && !data?.project.archived && data?.project.role !== 'requester'
  const includeDescendants = combined && hasChildren
  useEffect(() => {
    if (!includeDescendants) return
    const update = () => { if (!document.hidden) reloadProjects() }
    const timer = setInterval(update, 30000)
    window.addEventListener('focus', update)
    return () => { clearInterval(timer); window.removeEventListener('focus', update) }
  }, [includeDescendants, reloadProjects])
  const showRoster = data?.project.roster_enabled || (includeDescendants && scope.slice(1).some(item => item.roster_enabled))
  const showDocuments = data?.project.documents_enabled || data?.project.shared_documents_available ||
    (includeDescendants && data?.project.documents_available && scope.slice(1).some(item => item.documents_enabled))
  const tab = (selectedTab === 'roster' && !showRoster) || (selectedTab === 'documents' && data && !showDocuments)
    ? 'board' : selectedTab
  useEffect(() => {
    setNotice(previous => previous?.error ? previous : null)
  }, [tab])
  useEffect(() => {
    if (!notice || notice.error) return
    const timer = setTimeout(() => setNotice(null), 4000)
    return () => clearTimeout(timer)
  }, [notice])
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
  useEffect(() => { api(path+'/visit',{method:'POST'}).then(() => reloadProjects()).catch(e=>setLoadError(e.message)) },[path,reloadProjects])
  const requesterRole = data?.project.role === 'requester'
  const guest = requesterRole || data?.project.role === 'viewer'
  const canEditTasks = ['admin', 'developer'].includes(data?.project.role) && !data?.project.archived
  useEffect(() => { if (requesterRole) setTab(current => current === 'board' ? 'requests' : current) }, [requesterRole])
  useEffect(() => {
    if (!data || deadline) return
    const url = writeViewParams(new URL(location.href), { tab, tagIds: selectedTags, status: taskFilter, leafOnly })
    if (url.href !== location.href) history.replaceState(history.state, '', url)
  }, [data, deadline, tab, selectedTags.join(','), taskFilter, leafOnly])
  const [helpOpen, setHelpOpen] = useState(false)
  useShortcuts({
    enabled: Boolean(data) && !deadline,
    search: () => {
      const focusSearch = () => document.querySelector('.main-area input[type=search]')?.focus()
      if (tab === 'tasks') focusSearch(); else { openTasks(); setTimeout(focusSearch, 150) }
    },
    newTask: () => { if (!viewerRole) newTask(null) },
    goTo: id => id === 'tasks' ? openTasks() : wikiNavigation.requestLeave(() => setTab(id)),
    help: () => setHelpOpen(true),
  })
  const locationParams = new URLSearchParams(location.search)
  const viewerRole = data?.project.role === 'viewer'
  const actor = { ...user, guest, viewer: viewerRole }
  const closedFilter = <IncludeClosed checked={includeClosed} change={setIncludeClosed} />
  const current = dialog?.kind === 'detail' ? byId.get(dialog.id) : null
  const view = deadline ? dashboardView : tab
  const screen = { view, task_id: current?.id ?? null }
  if (includeDescendants) screen.include_descendants = true
  if (!includeDescendants && !deadline && data && tab !== 'insight' && tab !== 'roster' && tab !== 'documents') {
    screen.tag_ids = selectedTags
    screen.include_closed = tab === 'tasks' ? ['done', 'rejected', 'all'].includes(taskFilter) : tab !== 'board' && includeClosed
    if (tab === 'board') screen.leaf_only = true
    if (tab === 'tasks') Object.assign(screen, { status: taskFilter || 'open', leaf_only: leafOnly })
    if (tab === 'wbs') Object.assign(screen, wbsDetails)
  }
  if (!includeDescendants && !deadline && data && screenDetails?.view === tab) Object.assign(screen, screenDetails)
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
          {dialog?.kind === 'recurring' && <RecurringDialog path={path} tasks={data.tasks} close={closeDialog} onChanged={refresh} />}
          {dialog?.kind === 'members' && data.project.role === 'admin' && <Dialog title={t("Project settings")} close={() => settingsCloseGuard.current ? settingsCloseGuard.current() : closeDialog()}><MemberSettings projects={projects} selectProject={selectProject} labels={(projects?.find(item => item.id === project.id)?.labels ?? []).map(label => label.name)} labelSuggestions={labelOptions(projects, locale).map(label => label.name)} initialSection={dialog.section} openGlobalMcp={user.is_admin ? () => setDialog({ kind: 'global-mcp' }) : undefined} close={closeDialog} confirmDisableDocuments={wikiNavigation.confirmLeave} closeGuardRef={settingsCloseGuard} lifecycle={{ goHome: openHome }} tags={data.tags} user={user} path={path} project={data.project} members={data.members} refresh={async options => { await refresh(options); await reloadProjects(options) }} /></Dialog>}
          {dialog?.kind === 'global-mcp' && user.is_admin && <Dialog title={t("Global permissions")} close={() => setDialog({ kind: 'members', section: 'features' })}>
            <CreationSettings documentMcpOnly />
          </Dialog>}
          {current && <TaskDetails data={data} key={current.id} tasks={data.tasks} info={info} openTask={openTask} refresh={refresh} task={current} path={path} actionNotice={notice} user={actor} onAction={onAction} busy={busyId === current.id}
            close={closeDialog} newTask={newTask} onTransfer={guest ? null : setTransferIds} agentOpen={agentOpen} openAgent={openAgent} />}
          {helpOpen && <ShortcutHelp close={() => setHelpOpen(false)} />}
          {bulkIds && <BulkDialog path={path} taskIds={bulkIds} tasksById={byId} members={data.members} tags={data.tags} isManager={data.project.role === 'admin'} close={() => setBulkIds(null)}
            done={async count => { setBulkIds(null); setTransferRevision(revision => revision + 1); setNotice({ message: t(`Changed ${count} tasks.`, `${count}개 태스크를 변경했습니다.`, `${count}件のタスクを変更しました。`) }); await refresh() }} />}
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
          {(() => {
            const csv = t('Export CSV', 'CSV 내보내기', 'CSVを出力'), rec = t('Recurring & templates', '반복·템플릿', '繰り返し・テンプレート')
            const canRecur = ['admin', 'developer'].includes(data?.project.role) && !data.project.archived
            const secondary = [
              { key: 'settings', label: t("Project settings"), hidden: data?.project.role !== 'admin', onClick: () => setDialog({ kind: 'members' }) },
              { key: 'csv', label: csv, hidden: !data, href: '/api' + path + '/export/tasks.csv' },
              { key: 'recurring', label: rec, icon: Repeat, hidden: !canRecur, onClick: () => setDialog({ kind: 'recurring' }) },
              { key: 'import', label: t("Import"), hidden: viewerRole || !data, onClick: () => setDialog({ kind: 'import' }) },
            ]
            return <>
              <div className="actions-inline">
                {!secondary[0].hidden && <button className="button secondary" onClick={secondary[0].onClick}>{secondary[0].label}</button>}
                {!secondary[1].hidden && <a className="button secondary" href={secondary[1].href} download>{csv}</a>}
                {!secondary[2].hidden && <button className="button secondary" onClick={secondary[2].onClick}><Repeat size={15} />{rec}</button>}
                {!viewerRole && <button className="button secondary" disabled={!data} onClick={secondary[3].onClick}>{secondary[3].label}</button>}
              </div>
              <ActionMenu items={secondary} />
            </>
          })()}
          {!viewerRole && <button className="button primary" disabled={!data} onClick={() => newTask(null)}><Plus size={16} />{t(" New task")}</button>}
        </div>
      </header>
      {data?.project.archived && <div className="archive-banner" role="status"><strong>{t('This project is archived and read-only.', '이 프로젝트는 보관되어 읽기 전용입니다.', 'このプロジェクトはアーカイブ済みで読み取り専用です。')}</strong>
        {data.project.can_manage_lifecycle && <ProjectLifecycle headingLevel={2} project={data.project} path={path} done={async () => { await refresh(); await reloadProjects() }} goHome={() => { reloadProjects(); openHome() }} />}</div>}
      <div className="workspace project-workspace">
        {loadError && <div className="load-error"><p role="alert">{loadError}</p><button className="button secondary" onClick={refresh}>{t("Try again")}</button></div>}
        {!data && !loadError && <p role="status" className="muted">{t("Loading projects.")}</p>}
        {data && <>

          <div className="workspace-navigation"><nav className="view-tabs" aria-label={t("Project views")}>
            {[...(requesterRole ? [{ id: 'requests', label: t('My requests', '내 요청', '自分の依頼'), icon: ClipboardList }] : []), ...tabItems, ...(showDocuments ? [{id:'documents',label:t('Documents', '문서', '文書'),icon:Folder}] : []), ...(showRoster ? [{id:'roster',label:t("Work schedule"),icon:CalendarDays}] : [])].map(({ id, label, icon: Icon }) => (
              <button key={id} aria-current={tab === id ? 'page' : undefined} onClick={() => id === tab ? undefined : id === 'tasks' ? openTasks() : wikiNavigation.requestLeave(() => setTab(id))}><Icon size={18} />{label}</button>
            ))}
          </nav>
          {hasChildren && <label className="project-scope-switch"><input type="checkbox" checked={includeDescendants}
            onChange={() => wikiNavigation.requestLeave(() => setCombined(!includeDescendants))} />
            {t('Include subprojects', '하위 프로젝트 포함', '子プロジェクトを含める')} ({scope.length - 1})</label>}
          {!includeDescendants && tab !== 'roster' && tab !== 'insight' && tab !== 'documents' && <TagFilters key={tab} tags={data.tags} selected={selectedTags} setSelected={setTagIds} />}
          {!includeDescendants && tab !== 'roster' && <><button className="summary-toggle" aria-expanded={summaryOpen} aria-controls="workspace-summary" onClick={() => setSummaryOpen(!summaryOpen)}>
            {summaryOpen ? <ChevronDown size={15} /> : <ChevronRight size={15} />}{t("Project summary · Progress ")}{data.totals.progress}%
          </button>
          <div id="workspace-summary" hidden={!summaryOpen}>{data.project.description && <Description>{data.project.description}</Description>}{t("Leaf tasks: ", "최하위 태스크: ", "末端タスク: ")}{data.totals.total}{t(" · In progress: ")}{data.totals.active}{t(" · Done: ")}{data.totals.completed}{t(" items")}
            <div>{t("Progress averages non-rejected subtasks at each level. Groups pass their subtasks through without adding weight.", "각 단계에서 반려되지 않은 하위 태스크의 평균을 구합니다. 분류용 그룹은 건수에 넣지 않고 그 안의 태스크를 계산합니다.", "各階層で却下を除くサブタスクの平均を求めます。グループ自体を数えず、その中のタスクで計算します。")}</div></div></>}
          </div>

          {includeDescendants ? <React.Suspense fallback={<p role="status">{t('Loading projects.')}</p>}>
            <ProjectRollup project={data.project} projects={scope} data={data} view={tab} refreshKey={projects}
              openProject={selectProject} openTask={(pid, tid) => openLink('/projects/' + pid + '?task=' + tid)} />
          </React.Suspense> : <>
          {tab === 'insight' && <ProjectInsight path={path} data={data} openTask={openTask} />}
          {tab === 'board' && <Board onScreenDetails={setScreenDetails} tasks={matches.direct} byId={byId} user={actor} onAction={onAction} busyId={busyId} openTask={openTask} newTask={newTask} openTasks={openTasks} />}
          {tab === 'tree' && <Tree onScreenDetails={setScreenDetails} move={guest ? null : move} filters={closedFilter} tasks={visibleTasks} info={info} openTask={openTask} newTask={guest ? null : newTask} />}
          {tab === 'requests' && <MyRequests onScreenDetails={setScreenDetails} tasks={visibleTasks} openTask={openTask} newTask={newTask} canCreate={!viewerRole} />}
          {tab === 'wbs' && <Wbs screenCommand={screenCommand} onScreenDetails={setWbsDetails} move={guest ? null : move} filters={closedFilter} tasks={visibleTasks} info={info} openTask={openTask} />}
          {tab === 'tasks' && <TaskList user={user} onScreenDetails={setScreenDetails} tags={data.tags} selectedTags={selectedTags} setTagIds={setTagIds} clearTags={() => setTagIds([])} tasks={matches.direct} byId={byId} filter={taskFilter} setFilter={setTaskFilter}
            busyId={busyId} onAction={guest ? null : onAction} onTransfer={guest ? null : setTransferIds} onBulk={canEditTasks ? setBulkIds : null} transferRevision={transferRevision} leafOnly={leafOnly} setLeafOnly={setLeafOnly} openTask={openTask} newTask={newTask} />}
          {tab === 'roster' && <React.Suspense fallback={null}><Roster onScreenDetails={setScreenDetails} refresh={refresh} path={path} members={data.members} project={data.project} user={user}/></React.Suspense>}
          {tab === 'documents' && <React.Suspense fallback={<p role="status">{t('Loading documents…', '문서를 불러오는 중입니다…', '文書を読み込み中…')}</p>}>
            <Documents documentsEnabled={data.project.documents_enabled} settingsOpen={dialog?.kind === 'members'}
              onDirtyChange={wikiNavigation.onDirtyChange} requestLeave={wikiNavigation.requestLeave} path={path} tasks={data.tasks} userId={user.id} readOnly={viewerRole} isGuest={requesterRole} isManager={data.project.role === 'admin'}
              publicIntake={data.project.public_intake} openTask={openTask} onScreenDetails={setScreenDetails}
              initialDocumentId={Number(locationParams.get('document')) || null} initialRevision={locationParams.get('revision')}
              initialPassage={locationParams.get('passage')} wikiRevision={locationParams.get('wiki_revision')}
              initialPageId={Number(locationParams.get('wiki_page')) || null} initialPageRevision={locationParams.get('wiki_page_revision')} />
          </React.Suspense>}
          {tab === 'team' && <Team onScreenDetails={setScreenDetails} filters={closedFilter} tasks={matches.direct.filter(t=>includeClosed || !isClosed(t))} members={data.members} user={user} openTask={openTask} />}
          </>}
          {taskDialogs}
        </>}
      </div>
      {notice && !current && <div className={'toast' + (notice.error ? ' toast-error' : '')} role={notice.error ? 'alert' : 'status'}>
        {notice.error ? <CircleHelp size={19} /> : <CheckCircle2 size={19} />}<span>{notice.message}</span>
        <button className="icon-button" onClick={() => setNotice(null)} aria-label={t("Close notification")}><X size={17} /></button>
      </div>}
    </main>
  )
}

const ProjectGraph = React.lazy(() => import('./project-graph'))

function ProjectHome({ load, homeView, setHomeView, graphState, reportProjects, admin, agentOpen, openAgent, openPermissions, projects, selectProject, openProject, openNavigation, missingProject, error, labels, selected, setSelected }) {
  const [search, setSearch] = useState('')
  const filterKey = search.trim() || selected.length ? JSON.stringify([search, selected]) : ""
  const matchesText = textMatcher(search)
  const matchingIds = filterIds(labels, selected)
  const matches = useMemo(() => projects?.filter(project => matchesLabels(project, matchingIds) &&
    matchesText(project.name, project.description)), [projects, labels, filterKey])
  const [graphSelection, setGraphSelection] = useState(null)
  const refreshGraph = useCallback(() => load({ metrics: true, fresh: true }), [load])
  useProjectScreen(reportProjects, 'home', homeView === 'graph' && error ? [] : matches,
    matchingIds, search, homeView, graphSelection)
  return <main id="workspace-content" className="main-area" tabIndex={-1}>
    <header className="topbar">
      <button className="icon-button mobile-nav-toggle" onClick={openNavigation} aria-label={t("Open project navigation")}><Menu size={20} /></button>
      <Home size={17} /><h1>{t("Projects", "프로젝트", "プロジェクト")}</h1>
      <div className="project-actions"><AgentButton expanded={agentOpen} openAgent={openAgent} />{openPermissions && <button className="button secondary" onClick={openPermissions}>{t("Global permissions")}</button>}{openProject && <button className="button primary" disabled={!projects} onClick={openProject}><Plus size={19} />{t(" New project")}</button>}</div>
    </header>
    <div className="workspace home-workspace">
      {!!projects?.length && <div className="home-toolbar"><label className="search"><Search size={17} /><input type="search" aria-label={t("Search projects")} placeholder={t("Search name or description")} value={search} onChange={e => setSearch(e.target.value)} /></label>
        <ProjectLabelFilter options={labels} selected={selected} setSelected={setSelected} shown={matches.length} total={projects.length} /><ProjectHierarchySwitch view={homeView} setView={setHomeView} /></div>}
      {!!projects?.length && !matches.length && <Empty icon={Search} title={t("No projects match.")} action={<div className="label-filter">
        {search && <button className="button secondary" onClick={() => setSearch('')}>{t("Clear search")}</button>}
        {selected.length > 0 && <button className="button secondary" onClick={() => setSelected([])}>{clearFilterLabel()}</button>}</div>} />}
      {missingProject && <p className="error home-error" role="alert">{t("Project not found. Choose one below.")}</p>}
      {projects?.length === 0 && <Empty icon={FolderOpen} title={t("No projects yet.")} text={openProject ? t("Create a project to get started.") : t("Ask a project administrator to add you.")} />}
      {!projects && !error && <p role="status" className="muted">{t("Loading projects.")}</p>}
      {homeView === 'hierarchy' && matches && <HomeHierarchy projects={matches} allProjects={projects} selectProject={selectProject} filterKey={filterKey} />}
      {homeView === 'graph' && matches && <React.Suspense fallback={<p role="status">{t('Loading projects.')}</p>}>
        <ProjectGraph allProjects={projects} filtered={!!filterKey} onSelection={setGraphSelection} refresh={refreshGraph} failed={!!error} projects={matches} selectProject={selectProject} memory={graphState} />
      </React.Suspense>}
      {!!matches?.length && homeView === 'cards' && <div className="home-projects">
        {matches.map((project) => (
          <button key={project.id} className="home-project" onClick={() => selectProject(project.id)}>
            <span className={'project-emblem tone-' + (project.id % 6)}><Folder size={22} /></span>
            <span className="home-project-text"><strong>{project.name}{project.archived_at && <em className="badge-archived"> {t('Archived', '보관됨', 'アーカイブ済み')}</em>}</strong><small>{t("Leaf tasks: ")}{project.leaf_count ?? 0}{t(" items")}</small>
              <span className="home-work-counts"><b>{t("Unclaimed: ")}{project.todo ?? 0}{t(" items")}</b><b>{t("In progress ")}{project.doing ?? 0}{t(" items")}</b></span><LabelList labels={project.labels} />{project.description && <Description preview>{project.description}</Description>}</span>
            <ChevronRight size={17} className="home-project-arrow" />
          </button>
        ))}
      </div>}
    </div>
  </main>
}


function projectFromLocation() {
  const match = /^\/projects\/([1-9]\d*)\/?$/.exec(window.location.pathname)
  return match ? Number(match[1]) : null
}

function SignedIn({ user, onExpired }) {
  const [homeView, setHomeView] = useState('cards')
  const graphState = useRef({})
  const wikiNavigation = useWikiNavigation()
  const { requestLeave, saveDraft } = wikiNavigation
  const historyIndex = useRef(history.state?.tasklineIndex ?? 0)
  const replayHistory = useRef(false)
  const [projects, setProjects] = useState(null)
  const [active, setActive] = useState(projectFromLocation)
  const [dashboard, setDashboard] = useState(() => location.pathname === '/dashboard')
  const [deadline, setDeadline] = useState(null)
  const [dashboardView, setDashboardView] = useState('projects')
  const [savedFilter, setSavedFilter] = useState(() => readFilter(user.id))
  const labels = useMemo(() => labelOptions(projects, locale), [projects])
  // Deleted or no longer visible tags drop out, so a remembered filter cannot hide everything.
  const labelFilter = projects ? visibleFilter(labels, savedFilter) : savedFilter
  function setLabelFilter(next) {
    const ids = typeof next === 'function' ? next(labelFilter) : next
    const saved = filterIds(labels, ids)
    setSavedFilter(saved)
    writeFilter(user.id, saved)
  }
  const [projectScreen, reportProjects] = useState(null)
  const [workspaceScreen, reportScreen] = useState(null)
  const [dashboardRevision, setDashboardRevision] = useState(0)
  const [permissions, setPermissions] = useState(false)
  const [creating, setCreating] = useState(false)
  const [agentOpen, setAgentOpen] = useState(null)
  useEffect(() => {
    const showAgent = () => setAgentOpen(true)
    window.addEventListener('taskline-open-agent', showAgent)
    return () => window.removeEventListener('taskline-open-agent', showAgent)
  }, [])
  const [linkRevision, setLinkRevision] = useState(0)
  const [tokenOpen, setTokenOpen] = useState(false)
  const [statusOpen, setStatusOpen] = useState(false)
  const [twoStepOpen, setTwoStepOpen] = useState(false)
  const [mobileOpen, setMobileOpen] = useState(false)
  const [error, setError] = useState('')
  const sessionRequests = useRef(null)
  useLayoutEffect(() => {
    sessionRequests.current = new AbortController()
    return () => sessionRequests.current.abort()
  }, [])
  const projectLoad = useRef(0)
  const [transferMessage, setTransferMessage] = useState('')

  useEffect(() => {
    if (!transferMessage) return
    const timer = setTimeout(() => setTransferMessage(''), 4000)
    return () => clearTimeout(timer)
  }, [transferMessage])

  const load = useCallback(async ({ fresh, throwOnError, metrics = false } = {}) => {
    const request = ++projectLoad.current
    try {
      const rows = await api(metrics ? '/projects?include_metrics=true' : '/projects', { fresh })
      if (request !== projectLoad.current) {
        if (throwOnError) throw new Error(t('Refresh interrupted. Try again.', '새로고침이 중단되었습니다. 다시 시도하세요.', '更新が中断されました。もう一度お試しください。'))
        return
      }
      setProjects(rows)
      setError('')
      return rows
    } catch (failure) {
      if (request !== projectLoad.current) {
        if (throwOnError) throw failure
        return
      }
      if (failure.status === 401) onExpired()
      else setError(failure.message)
      if (throwOnError) throw failure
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
  const agentAccess = JSON.stringify([user.is_admin, agentProject?.role,
    projects?.map(item => [item.id, item.role, item.direct_admin, item.parent_ids]).sort((a, b) => a[0] - b[0])])
  const globalView = dashboard ? 'dashboard_' + dashboardView : 'home'
  const agentContext = agentProject && workspaceScreen?.projectId === agentProject.id ? workspaceScreen : null
  const screen = agentContext?.screen ?? (!agentProject && projectScreen?.view === globalView
    ? projectScreen : { view: project ? 'board' : globalView })
  // Discard delayed commands after navigation or a change to the originating WBS view.
  const screenSnapshot = JSON.stringify(screen)
  const screenOrigin = useMemo(() => ({}), [agentProject?.id, linkRevision, screenSnapshot])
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
    requests: t('My requests', '내 요청', '自分の依頼'), documents: t('Documents', '문서', '文書'), roster: t("Work schedule"), home: t("Project home"), dashboard_projects: t("Projects","프로젝트별 현황","プロジェクト別状況"),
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
        openProject={user.is_admin || user.can_create ? openProject : null} openToken={openToken} openStatus={() => setStatusOpen(true)} openTwoStep={() => setTwoStepOpen(true)} user={user} logout={() => requestLeave(logout)}
        mobileOpen={mobileOpen} closeMobile={() => setMobileOpen(false)} />
      {error && !(dashboard && !projects && labelFilter.length) && <div className="toast toast-error" role="alert"><span>{error}</span><button className="button secondary" onClick={load}>{t("Try again")}</button></div>}
      {transferMessage && <div className="toast" role="status"><span>{transferMessage}</span><button className="icon-button" onClick={() => setTransferMessage('')} aria-label={t('Close', '닫기', '閉じる')}><X size={17} /></button></div>}
      {project ? <Workspace openLink={openLink} selectProject={selectProject} key={project.id + ':' + linkRevision} wikiNavigation={wikiNavigation} screenCommand={calendarCommand?.origin === screenOrigin ? calendarCommand.action : null} reportScreen={reportScreen} projects={projects} reloadProjects={load} agentOpen={agentOpen} openAgent={() => setAgentOpen(open => !open)} project={project} user={user} openHome={openHome}
        openNavigation={() => setMobileOpen(true)} onExpired={onExpired} /> :
        dashboard ? <main id="workspace-content" className="main-area" tabIndex={-1}>
          <header className="topbar"><button className="icon-button mobile-nav-toggle" onClick={()=>setMobileOpen(true)} aria-label={t("Open project navigation")}><Menu size={20}/></button><BarChart3 size={17}/><h1>{t("Dashboard")}</h1><div className="project-actions"><AgentButton expanded={agentOpen} openAgent={()=>setAgentOpen(open=>!open)}/></div></header>
          <div className="workspace"><Dashboard reportProjects={reportProjects} projects={projects} retryProjects={() => load({ fresh: true })} projectsFailed={!!error} labels={labels} selected={labelFilter} setSelected={setLabelFilter} view={dashboardView} setView={setDashboardView} selectProject={selectProject} revision={dashboardRevision} openDeadline={setDeadline}/>
            {deadline && <Workspace wikiNavigation={wikiNavigation} reportScreen={reportScreen} dashboardView={globalView} key={deadline.id} deadline={deadline} project={deadline.project} projects={projects} reloadProjects={load} agentOpen={agentOpen} openAgent={() => setAgentOpen(open => !open)} onTransferComplete={message => { setTransferMessage(message); load(); window.dispatchEvent(new Event('taskline-change')) }} user={user} onExpired={onExpired}
              closeDeadline={() => { setDeadline(null); setDashboardRevision(v => v + 1) }} />}</div></main> :
        <ProjectHome load={load} homeView={homeView} setHomeView={setHomeView} graphState={graphState} reportProjects={reportProjects} labels={labels} selected={labelFilter} setSelected={setLabelFilter} admin={user.is_admin} agentOpen={agentOpen} openAgent={() => setAgentOpen(open => !open)} openPermissions={user.is_admin ? () => setPermissions(true) : null} projects={projects} selectProject={selectProject} openProject={user.is_admin || user.can_create ? openProject : null} openNavigation={() => setMobileOpen(true)}
          missingProject={active !== null && !!projects} error={error} />}
      {permissions && <Dialog title={t("Global permissions")} close={() => setPermissions(false)}><CreationSettings user={user} close={() => setPermissions(false)} /></Dialog>}
      {creating && <NewProject suggestions={labels.map(label => label.name)} close={() => setCreating(false)} onCreate={onCreate} />}
      {agentOpen !== null && <React.Suspense fallback={null}><Assistant access={agentAccess} navigate={openLink} applyScreenAction={applyScreenAction} project={agentProject} screen={screen} viewLabel={viewLabel} taskTitle={agentContext?.taskTitle} visible={agentOpen}
        close={() => { setAgentOpen(false); document.querySelector('.agent-launch')?.focus() }}
        logout={() => requestLeave(logout)} openToken={openToken} changed={() => { load(); window.dispatchEvent(new Event('taskline-change')) }} /></React.Suspense>}
      <WikiLeavePrompt navigation={wikiNavigation} Dialog={Dialog} />
      {twoStepOpen && <TwoStepDialog close={() => setTwoStepOpen(false)} />}
      {statusOpen && <SystemStatusDialog close={() => setStatusOpen(false)} />}
      {tokenOpen && <TokenDialog user={user} close={() => setTokenOpen(false)} onExpired={onExpired} />}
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
