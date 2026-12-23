import { isGroup, isWorkLeaf, progressLabel } from './task-kind'
import React, { useEffect, useRef, useState } from 'react'
import { MessageSquare, Paperclip, CalendarDays, ListTodo, Clock3, FolderKanban, CloudRain, Cloud, Sun, X } from 'lucide-react'
import { api } from './api'
import './insights-summary.css'
import './project-hierarchy.css'
import { scopedDashboardProjects } from './project-hierarchy'
import { t as tr, locale } from './i18n'
import { useProjectScreen } from './task-screen'
import { filterIds, filterPeople, matchesLabels } from './project-labels'
import { LabelList, ProjectLabelFilter, TagMenu, clearFilterLabel } from './project-label-controls'
import { Empty, GroupIcon } from './ui'
const DescriptionView = React.lazy(() => import('./description').then(module => ({ default: module.Description })))
function Description(props) { return <React.Suspense fallback={null}><DescriptionView {...props} /></React.Suspense> }

const actionLabels = {task_kind:tr('Task type', '태스크 유형', 'タスクの種類'),transfer:tr("Project transfer","프로젝트 이동","プロジェクト間の移動"),create:tr("Created"),delete:tr("Deleted"),status:tr("Status"),assignee:tr("Assignee"),progress:tr("Progress"),reorder:tr("Order"),parent:tr("Parent changed"),schedule:tr("Schedule","일정","日程"),tag:tr("Tags"),relation:tr("Relationship"),comment:tr("Comments"),attachment:tr("Attachments","첨부파일","添付ファイル"),title:tr("Task title","태스크 이름","タスク名"),description:tr("Description"),actual_start:tr("Actual start"),actual_end:tr("Actual end"),legacy_complete:tr("Previously completed")}

function useRows(path, revision=0) {
  const [state,setState] = useState(null)
  const [attempt,setAttempt] = useState(0)
  useEffect(() => {
    if (!path) return
    let current=true
    api(path).then(rows => { if(current) setState({path,rows,error:''}) })
      .catch(e => { if(current) setState({path,rows:[],error:e.message}) })
    return () => { current=false }
  },[path,revision,attempt])
  const retry = () => { setState(null); setAttempt(n => n+1) }
  return state?.path === path ? {...state,loading:false,retry} : {rows:[],error:'',loading:true,retry}
}

function LoadError({error,retry}) {
  return <div className="load-error"><p role="alert">{error}</p><button className="button secondary" onClick={retry}>{tr("Retry","다시 시도","再試行")}</button></div>
}

export function Badges({task}) {
  return <span className="work-badges">
    {task.overdue && <em>{tr("Overdue","마감 지연","期限超過")}</em>}
    {task.comment_count>0 && <small aria-label={tr("Comments ")+task.comment_count+tr("","개","件")} title={tr("Comments")}><MessageSquare size={13} aria-hidden="true" /> {task.comment_count}</small>}
    {task.attachment_count>0 && <small aria-label={tr("Attachments ")+task.attachment_count+tr("","개","件")} title={tr("Attachments","첨부","添付")}><Paperclip size={13} aria-hidden="true" /> {task.attachment_count}</small>}
  </span>
}

export function tagMatches(tasks, selected) {
  if(!selected.length) return {direct:tasks,tree:tasks}
  const direct=tasks.filter(t=>t.tag_ids.some(id=>selected.includes(id)))
  const found=new Set(direct.map(t=>t.id))
  const descendants=new Set(found)
  for(const t of tasks) if(descendants.has(t.parent_id)) descendants.add(t.id)
  const shown=new Set(descendants)
  for(let i=tasks.length-1;i>=0;i--) if(shown.has(tasks[i].id)) shown.add(tasks[i].parent_id)
  return {direct,tree:tasks.filter(t=>shown.has(t.id))}
}

export function TagFilters({ tags, selected, setSelected }) {
  const trigger = useRef(null)
  if (!tags.length) return null
  const active = tags.filter(tag => selected.includes(tag.id))
  const clearLabel = tr("Clear tag filter", "태그 필터 해제", "タグフィルターを解除")
  function clearTags() {
    setSelected([])
    trigger.current.focus()
  }
  return <div className="project-tag-filter">
    <TagMenu trigger={trigger} label={tr("Tags")} tags={tags} selected={selected} setSelected={setSelected} />
    {active.length > 0 && <button type="button" className="clear-tag-filter" title={clearLabel} aria-label={clearLabel} onClick={clearTags}><X size={15}/></button>}
  </div>
}

export function orderProps(task,tasks,move) {
  if(!move) return {}
  return {draggable:true,tabIndex:0,role:'group','aria-label':tr("Reorder task: ","태스크 순서 변경: ","タスクの並べ替え: ")+task.title,
    'aria-keyshortcuts':'Alt+ArrowUp Alt+ArrowDown',title:tr("Drag or use Alt + up/down arrows to reorder within the same parent"),
    onDragStart:e=>{e.dataTransfer.setData('application/x-taskline-order',String(task.id));e.dataTransfer.effectAllowed='move'},
    onDragOver:e=>{if(e.dataTransfer.types.includes('application/x-taskline-order')) e.preventDefault()},
    onDrop:e=>{
      const id=Number(e.dataTransfer.getData('application/x-taskline-order'))
      if(!id || id===task.id) return
      e.preventDefault()
      const box=e.currentTarget.getBoundingClientRect()
      move(id,task.id,e.clientY>box.top+box.height/2)
    },
    onKeyDown:e=>{
      if(!e.altKey || !['ArrowUp','ArrowDown'].includes(e.key)) return
      e.preventDefault()
      const siblings=tasks.filter(t=>t.parent_id===task.parent_id)
      const down=e.key==='ArrowDown'
      const target=siblings[siblings.findIndex(t=>t.id===task.id)+(down?1:-1)]
      if(target) move(task.id,target.id,down)
    }}
}

export function History({path,revision=0,limit=100}) {
  const [before,setBefore]=useState([])
  const endpoint=before.length?path+(path.includes('?')?'&':'?')+'before='+before.at(-1):path
  const {rows,error,loading,retry}=useRows(endpoint+(endpoint.includes('?')?'&':'?')+'limit='+limit,revision)
  return <section className="history"><h3>{limit===10 ? tr("Recent changes · up to 10") : tr("All changes")}</h3>{error && <LoadError error={error} retry={retry} />}
    {loading && <p role="status">{tr("Loading change history.")}</p>}
    {!loading && !error && rows.length===0 && <p>{tr("No changes recorded.")}</p>}
    <ol>{rows.map(row=><li key={row.id}><strong>{actionLabels[row.action] || row.action}</strong> · #{row.task_id} · {row.actor || tr("Migration")} · {new Date(row.created_at).toLocaleString(locale)}
      <details><summary>{tr("Change details")}</summary><pre>{JSON.stringify(row.detail,null,2)}</pre><small>{tr("Transaction")} {row.transaction_id}</small></details></li>)}</ol>
    {before.length>0 && <button className="button secondary" onClick={()=>setBefore(before.slice(0,-1))}>{tr("Previous page")}</button>}
    {limit===100 && rows.length===100 && <button className="button secondary" onClick={()=>setBefore([...before,rows.at(-1).id])}>{tr("Older history")}</button>}
  </section>
}

export function TaskControls({task,path,data,refresh,close}) {
  const [error,setError]=useState('')
  const [confirm,setConfirm]=useState(false)
  const base=path+'/tasks/'+task.id
  const editor=data.project.role!=='requester'
  const admin=data.project.role==='admin'
  async function change(url,method,body) {
    await api(url,{method,body})
    await refresh()
  }
  return <div className="details">
    <Badges task={task} />
    <section aria-label={tr("Tags")}><h3>{tr("Tags")}</h3><div className="tag-filters">
      {data.tags.map(tag=><button className="button secondary" key={tag.id} disabled={!editor} aria-pressed={task.tag_ids.includes(tag.id)}
        onClick={()=>change(base+'/tags/'+tag.id,task.tag_ids.includes(tag.id)?'DELETE':'PUT').catch(e=>setError(e.message))}>{tag.name}</button>)}</div>
      {!data.tags.length && <p>{tr("Add tags in project settings.")}</p>}
    </section>
    {admin && task.is_leaf && (isGroup(task) || ['done','rejected'].includes(task.status)) && (confirm?<div><p>{tr("Delete this task and its comments and attachments?")}</p>
      <button className="button secondary" onClick={()=>setConfirm(false)}>{tr("Cancel")}</button> <button className="button secondary" onClick={async()=>{
        try {await change(base,'DELETE');close()} catch(e){setError(e.message)}
      }}>{tr("Confirm deletion")}</button></div>:<button className="date-link" onClick={()=>setConfirm(true)}>{isGroup(task) ? tr("Delete group", "그룹 삭제", "グループを削除") : tr("Delete task")}</button>)}
    {error && <p role="alert">{error}</p>}
  </div>
}

function DeadlinePanel({title, tasks, empty, openTask}) {
  const [expanded, setExpanded] = useState(false)
  return <section><h3>{title}<small>{tasks.length}{tr("","건","件")}</small></h3>
    {tasks.length ? <ul className="overview-list">{(expanded ? tasks : tasks.slice(0, 3)).map(task =>
      <li key={task.id}>
        <div><button className="card-title" onClick={() => openTask(task.id)}>{task.title}</button>
          <small>{task.is_leaf ? task.assignee_name || tr("Unassigned") : tr("Parent task")}</small></div>
        <time className={task.overdue ? 'late' : ''} dateTime={task.due_date}>{task.due_date}</time>
      </li>)}</ul> : <p className="muted">{empty}</p>}
    {tasks.length > 3 && <button type="button" className="date-link summary-expand" aria-expanded={expanded} onClick={() => setExpanded(value => !value)}>{expanded ? tr("Show less", "간략히 보기", "表示を減らす") : tr(`Show all ${tasks.length} tasks`, `전체 ${tasks.length}건 보기`, `全${tasks.length}件を表示`)}</button>}
  </section>
}

function RecentDocuments({ path }) {
  const { rows, error, retry } = useRows(path + '/documents?limit=3')
  if (error) return <LoadError error={error} retry={retry} />
  if (!rows.documents?.length) return null
  return <div className="recent-project-documents"><h4>{tr('Recently updated documents', '최근 변경 문서', '最近更新された文書')}</h4>
    <ul>{rows.documents.map(doc => <li key={doc.id}><a href={path + '?document=' + doc.id}>{doc.title}</a></li>)}</ul>
  </div>
}

export function ProjectInsight({path,data,openTask}) {
  const [showHistory,setShowHistory]=useState(false)
  const [showGroups,setShowGroups]=useState(false)
  const [showOwners,setShowOwners]=useState(false)
  const {rows,error,loading,retry}=useRows(path+'/trend',data)
  const leaves=data.tasks.filter(isWorkLeaf)
  const counts={todo:0,doing:0,done:0,rejected:0}
  const workload=new Map()
  for (const task of leaves) {
    counts[task.status]++
    if (task.status === 'doing') {
      const member=workload.get(task.assignee_id) || {id:task.assignee_id,name:task.assignee_name || tr("Unassigned"),active:0,late:0}
      member.active++
      if (task.overdue) member.late++
      workload.set(member.id,member)
    }
  }
  const owners=[...workload.values()].sort((a,b)=>b.active-a.active || a.name.localeCompare(b.name,locale))
  const groups=data.tasks.filter(task=>task.parent_id==null && !task.is_leaf)
  const deadlines=data.tasks.filter(task=>!isGroup(task) && task.due_date && ['todo','doing'].includes(task.status))
    .sort((a,b)=>a.due_date.localeCompare(b.due_date) || a.id-b.id)
  const overdue=deadlines.filter(task=>task.overdue)
  const weekEnd=new Date()
  weekEnd.setUTCDate(weekEnd.getUTCDate()+7)
  const lastDay=weekEnd.toISOString().slice(0,10)
  const upcoming=deadlines.filter(task=>!task.overdue && task.due_date<=lastDay)
  const max=Math.max(1,...rows.map(r=>r.completed))
  const statusLabels={todo:tr("To do"),doing:tr("In progress"),done:tr("Completed"),rejected:tr("Rejected","반려","差し戻し")}
  return <section className="insight"><h2>{tr("Project summary")}</h2>
    <div className="metrics">{[[tr("Total"),leaves.length],[tr("Unassigned to do"),counts.todo],[tr("In progress"),counts.doing],[tr("Overdue","마감 지연","期限超過"),overdue.length]].map(([title,n])=><div key={title}><small>{title}</small><strong>{n}</strong></div>)}</div>
    <div className="summary-panels">
      <section><h3>{tr("Project overview")}</h3><Description>{data.project.description || tr("No description provided.")}</Description>
        {data.project.documents_enabled && <RecentDocuments path={path} />}
        <div className="overview-progress"><span>{tr("Overall progress")}</span><strong>{data.totals.progress}%</strong></div>
        <progress aria-label={tr("Overall progress")} value={data.totals.progress} max="100"/>
        <div className="overview-status">{Object.entries(statusLabels).map(([status,label])=><span key={status}>{label} {counts[status]}</span>)}</div>
      </section>
      <section><h3>{tr("Completions over the past 13 months")}</h3>{error && <LoadError error={error} retry={retry} />}{loading && <p role="status">{tr("Loading completion trend.")}</p>}
        {rows.length>1 && <div className="trend-summary"><strong>{tr("This month")} {rows.at(-1).completed}{tr("","건","件")}</strong><span>{tr("Last month")} {rows.at(-2).completed}{tr("","건","件")}</span></div>}
        {rows.length > 0 && <div className="completion-chart">
          <div className="trend" role="group" aria-label={tr("Tasks completed per month")}>
            {rows.map(({month, completed}) => {
              const label = month + tr(" · completed ") + completed + tr("", "건", "件")
              return <div key={month} role="img" aria-label={label} title={label}>
                <span data-long={completed >= 100}>{completed}</span>
                <i style={{height: (completed / max * 58) + 'px'}}/>
                <small>{month.slice(5)}</small>
              </div>
            })}
          </div>
          <div className="trend-range" aria-hidden="true"><span>{rows[0].month}</span><span>{rows.at(-1).month}</span></div>
        </div>}
      </section>
      <DeadlinePanel title={tr("Overdue tasks","마감 지연 작업","期限超過タスク")} tasks={overdue} openTask={openTask} empty={tr("No overdue tasks.")}/>
      <section><h3>{tr("Top-level group progress")}<small>{groups.length}{tr("","개","件")}</small></h3>
        {groups.length ? <ul className="overview-list">{(showGroups ? groups : groups.slice(0,3)).map(task=><li key={task.id}>
          <div><button className="card-title" onClick={()=>openTask(task.id)}><GroupIcon task={task}/>{task.title}</button><small>{tr(`${task.completed} of ${task.total} subtasks completed`, `하위 작업 ${task.total}건 중 ${task.completed}건 완료`, `サブタスク${task.total}件中${task.completed}件完了`)}</small></div>
          <div className="group-progress"><strong>{progressLabel(task)}</strong>{task.progress != null && <progress aria-label={task.title+tr(" progress")} value={task.progress} max="100"/>}</div>
        </li>)}</ul> : <p className="muted">{tr("No top-level tasks with subtasks.")}</p>}
        {groups.length > 3 && <button type="button" className="date-link summary-expand" aria-expanded={showGroups} onClick={()=>setShowGroups(value=>!value)}>{showGroups ? tr("Show less", "간략히 보기", "表示を減らす") : tr(`Show all ${groups.length} groups`, `전체 ${groups.length}개 보기`, `全${groups.length}件を表示`)}</button>}
      </section>
      <DeadlinePanel title={tr("Due within 7 days")} tasks={upcoming} openTask={openTask} empty={tr("No tasks due within 7 days.")}/>
      <section><h3>{tr("Tasks in progress by assignee")}<small>{owners.length}{tr("","명","人")}</small></h3>
        {owners.length ? <ul className="overview-list">{(showOwners ? owners : owners.slice(0,3)).map(member=><li key={member.id}><span>{member.name}</span>
          <span>{member.late>0 && <small className="late">{tr(`Overdue ${member.late} ·`, `지연 ${member.late}건 ·`, `遅延 ${member.late}件 ·`)} </small>}{tr("In progress")} {member.active}{tr("","건","件")}</span></li>)}</ul> : <p className="muted">{tr("No tasks in progress.")}</p>}
        {owners.length > 3 && <button type="button" className="date-link summary-expand" aria-expanded={showOwners} onClick={()=>setShowOwners(value=>!value)}>{showOwners ? tr("Show less", "간략히 보기", "表示を減らす") : tr(`Show all ${owners.length} people`, `전체 ${owners.length}명 보기`, `全${owners.length}人を表示`)}</button>}
      </section>
    </div>
    <button className="button secondary" aria-expanded={showHistory} onClick={()=>setShowHistory(!showHistory)}>{tr("Project change history")}</button>
    {showHistory && <History path={path+'/history'} revision={data}/>}
  </section>
}

function DeveloperCard({person, maxLoad, openDeadline}) {
  const groups = new Map()
  for (const task of person.tasks) {
    if (!groups.has(task.project.id)) groups.set(task.project.id, {project:task.project, tasks:[]})
    groups.get(task.project.id).tasks.push(task)
  }
  return <article className="dashboard-panel developer-card">
    <header><div><h3>{person.name}</h3><small>{tr("Projects","참여 프로젝트","参加プロジェクト")} {person.project_count}{tr("","개","件")}</small></div>
      <div className="person-counts"><strong>{tr("In progress")} {person.tasks.length}{tr("","건","件")}</strong>
        {person.overdue > 0 && <span className="late">{tr("Overdue","지연","遅延")} {person.overdue}{tr("","건","件")}</span>}</div></header>
    <div className="workload-track" aria-hidden="true"><span style={{width:person.tasks.length/maxLoad*100+'%'}}>
      <i style={{flex:person.tasks.length-person.overdue}}/><i className="late-segment" style={{flex:person.overdue}}/>
    </span></div>
    {groups.size ? <div className="developer-scroll">{Array.from(groups.values(),({project,tasks})=>
      <section className="developer-project" key={project.id}><h4>{project.name} · {tasks.length}{tr("","건","件")}</h4>
        <ul className="overview-list">{tasks.map(task=><li key={task.id}>
          <button className="card-title" onClick={()=>openDeadline(task)}>{task.title}</button>
          <span>{task.progress}%</span><time dateTime={task.due_date || undefined} className={task.overdue?'late':''}>{task.overdue && tr("Overdue · ","지연 · ","遅延 · ")}{task.due_date || tr("No due date")}</time>
        </li>)}</ul>
      </section>)}</div> : <p className="muted">{tr("No tasks currently in progress.")}</p>}
  </article>
}

function DeveloperWork({projectIds, openDeadline, revision}) {
  const {rows, error, loading, retry} = useRows('/dashboard/developers', revision)
  if (error) return <LoadError error={error} retry={retry}/>
  if (loading) return <p role="status">{tr("Loading developer workloads.")}</p>
  const people = filterPeople(rows, projectIds)
  const metrics = [
    [FolderKanban,tr("Developer"),people.length,tr("","명","人")],
    [Clock3,tr("Developers working"),people.filter(person=>person.tasks.length).length,tr("","명","人")],
    [ListTodo,tr("Tasks in progress"),people.reduce((sum,person)=>sum+person.tasks.length,0),tr("","건","件")],
    [CloudRain,tr("Overdue tasks","마감 지연 태스크","期限超過タスク"),people.reduce((sum,person)=>sum+person.overdue,0),tr("","건","件")],
  ]
  const maxLoad = people.reduce((max,person)=>Math.max(max,person.tasks.length),1)
  return <div className="developer-work">
    <div className="dashboard-metrics">{metrics.map(([Icon,label,count,unit])=>
      <div className="dashboard-metric" data-overdue={Icon===CloudRain} key={label}><div><Icon size={17}/>{label}</div><strong>{count}<small>{unit}</small></strong></div>)}</div>
    <div className="developer-cards">{people.map(person=><DeveloperCard key={person.id} person={person} maxLoad={maxLoad} openDeadline={openDeadline}/>)}</div>
    {!people.length && <p className="muted">{tr("No project members to display.")}</p>}
  </div>
}

export function Dashboard({ reportProjects, view, setView, projects, projectsFailed, retryProjects, labels, selected, setSelected, ...props }) {
  const [rootId, setRootId] = useState('')
  const [includeDescendants, setIncludeDescendants] = useState(false)
  const scope = (projects ?? []).filter(project => !project.archived_at && (view === 'projects' || project.role !== 'requester'))
  const root = scope.find(project => String(project.id) === rootId)
  const canExpand = Boolean(root && root.role !== 'requester')
  const expanded = canExpand && includeDescendants
  const hierarchy = useRows(expanded ? '/projects/' + root.id + '/hierarchy' : null, props.revision)
  const scoped = scopedDashboardProjects(scope, root, expanded ? hierarchy.rows.descendants : [])
  const matchingIds = filterIds(labels, selected)
  const shown = scoped.filter(project => matchesLabels(project, matchingIds))
  useProjectScreen(reportProjects, 'dashboard_' + view, projects && shown, matchingIds)
  // Wait for the project list, otherwise a remembered filter would first show every project.
  const waiting = !projects && !projectsFailed
  const projectIds = root || selected.length ? new Set(shown.map(project => project.id)) : null
  return <>
    <nav className="view-tabs" aria-label={tr("Dashboard view")}>
      <button aria-current={view==='projects'?'page':undefined} onClick={()=>setView('projects')}>{tr("Projects","프로젝트별 현황","プロジェクト別状況")}</button>
      <button aria-current={view==='developers'?'page':undefined} onClick={()=>setView('developers')}>{tr("Developer workload")}</button>
    </nav>
    {!!scope.length && <div className="dashboard-project-scope">
      <label>{tr('Project scope', '프로젝트 범위', 'プロジェクトの範囲')}
        <select value={root ? rootId : ''} onChange={event => setRootId(event.target.value)}>
          <option value="">{tr('All accessible projects', '접근 가능한 모든 프로젝트', 'アクセス可能な全プロジェクト')}</option>
          {scope.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}
        </select>
      </label>
      {canExpand && <label className="leaf-filter">
        <input type="checkbox" checked={includeDescendants} onChange={event => setIncludeDescendants(event.target.checked)} />
        {tr('Include descendant projects', '하위 프로젝트 모두 포함', 'すべての子孫プロジェクトを含める')}
      </label>}
    </div>}
    {!!labels.length && <div className="dashboard-filter"><ProjectLabelFilter options={labels} selected={selected} setSelected={setSelected} shown={shown.length} total={scoped.length} /></div>}
    {waiting ? <p role="status">{tr("Loading project status.")}</p>
      : expanded && hierarchy.error ? <LoadError error={hierarchy.error} retry={hierarchy.retry} />
      : expanded && hierarchy.loading ? <p role="status">{tr('Loading descendant projects…', '하위 프로젝트를 불러오는 중입니다…', '子孫プロジェクトを読み込み中…')}</p>
      : !projects && projectIds ? <Empty icon={FolderKanban}
        title={tr("Could not load your saved project filter.", "저장된 프로젝트 필터를 불러오지 못했습니다.", "保存したプロジェクトフィルターを読み込めませんでした。")}
        text={tr("Try again to keep your selection, or clear the filter to see all accessible projects.", "다시 시도하면 선택한 태그가 유지됩니다. 필터를 해제하면 접근 가능한 모든 프로젝트를 표시합니다.", "再試行すると選択したタグを保持できます。フィルターを解除するとアクセス可能な全プロジェクトを表示します。")}
        action={<div className="filter-recovery">
          <button type="button" className="button primary" onClick={retryProjects}>{tr("Try again")}</button>
          <button type="button" className="button secondary" onClick={() => setSelected([])}>{clearFilterLabel()}</button>
        </div>} />
      : selected.length > 0 && !shown.length ? <Empty icon={FolderKanban} title={tr("No projects match the selected tags.", "선택한 태그에 해당하는 프로젝트가 없습니다.", "選択したタグに一致するプロジェクトはありません。")}
        action={<button type="button" className="button secondary" onClick={() => setSelected([])}>{clearFilterLabel()}</button>} />
      : view==='projects' ? <ProjectDashboard projects={projects} projectIds={projectIds} {...props}/> : <DeveloperWork projectIds={projectIds} {...props}/>}
  </>
}

function ProjectDashboard({projects: listed, projectIds, selectProject, openDeadline, revision}) {
  const [sort, setSort] = useState('deadline')
  const [showAllMine, setShowAllMine] = useState(false)
  const {rows: allRows, error, loading, retry} = useRows('/dashboard', revision)
  if (error) return <LoadError error={error} retry={retry} />
  if (loading) return <p role="status">{tr("Loading project status.")}</p>
  // Every number below is derived from these rows, so filtering here keeps them consistent.
  const rows = projectIds ? allRows.filter(project => projectIds.has(project.id)) : allRows
  const labels = new Map(listed?.map(project => [project.id, project.labels]))
  if (!rows.length) return <p>{tr("No accessible projects.")}</p>

  const sum = key => rows.reduce((total, project) => total + project[key], 0)
  const volume = project => project.todo + project.doing + project.done
  const maxVolume = rows.reduce((max,p)=>Math.max(max,volume(p)),0)
  const projects = sort==='deadline' ? rows : [...rows].sort((a,b)=>
    (sort==='volume' ? volume(b)-volume(a) : b.doing-a.doing) || a.name.localeCompare(b.name,locale))
  const deadlines = rows.flatMap(project => project.deadlines.map(task => ({...task, project})))
    .sort((a,b) => a.date.localeCompare(b.date) || a.id-b.id).slice(0,5)
  const mine = rows.flatMap(project => (project.my_tasks ?? []).map(task => ({...task, project})))
    .sort((a,b) => (a.date ?? '9999-99').localeCompare(b.date ?? '9999-99') || a.id-b.id)
  const metrics = [
    [FolderKanban,tr("Projects","프로젝트","プロジェクト"),rows.length,tr("Completed tasks: ")+sum('done')+tr("","개","件")],
    [ListTodo,tr("Unassigned to do"),sum('todo'),tr("Awaiting assignment")],
    [Clock3,tr("In progress"),sum('doing'),tr("Tasks being worked on")],
    [CloudRain,tr("Overdue","마감 지연","期限超過"),sum('overdue'),tr("Projects with overdue tasks: ")+rows.filter(p=>p.overdue).length+tr("","개","件")],
    [CalendarDays,tr("Due within 7 days"),sum('soon'),tr("Today through the next 7 days")],
  ]
  return <div className="dashboard-overview">
    <div className="dashboard-metrics">{metrics.map(([Icon,label,count,detail])=>
      <div className="dashboard-metric" data-overdue={Icon===CloudRain} key={label}><div><Icon size={17}/>{label}</div><strong>{count}</strong><small>{detail}</small></div>)}</div>
    <section className="dashboard-panel"><div className="project-comparison"><h2>{tr("Projects","프로젝트별 현황","プロジェクト別状況")}</h2>
        <label>{tr("Sort")} <select aria-label={tr("Sort projects")} value={sort} onChange={e=>setSort(e.target.value)}>
          <option value="deadline">{tr("Most overdue")}</option><option value="volume">{tr("Most tasks")}</option><option value="doing">{tr("Most in progress")}</option>
        </select></label></div>
      <div className="volume-key" aria-label={tr("Task composition legend")}><span className="todo">{tr("To do")}</span><span className="doing">{tr("In progress")}</span><span className="done">{tr("Completed")}</span>{maxVolume>0 && <small>{tr(`Maximum: ${maxVolume} tasks`, `최대 ${maxVolume}건 기준`, `最大${maxVolume}件を基準`)}</small>}</div>
      <div className="dashboard-table-wrap"><table><thead><tr>{[tr("Projects","프로젝트","プロジェクト"),tr("Schedule status"),tr("Owner · members"),tr("Task composition")].map(label=><th key={label} scope="col">{label}</th>)}</tr></thead>
      <tbody>{projects.map(p=>{
        const Weather = p.overdue ? CloudRain : p.soon ? Cloud : Sun
        return <tr key={p.id}><td><button className="card-title" onClick={()=>selectProject(p.id)}>{p.name}</button>
          <LabelList labels={labels.get(p.id)} />
          {p.description && <Description className="dashboard-description">{p.description}</Description>}</td>
          <td><span className={'dashboard-weather '+(p.overdue?'late':p.soon?'soon':'clear')}><Weather size={16}/>
            {p.overdue?tr("Overdue: ")+p.overdue+tr("","건","件"):p.soon?tr("Due soon"):tr("On track")}</span>{p.soon>0 && <small>{tr("Due within 7 days")} {p.soon}{tr("","건","件")}</small>}</td>
          <td>{p.owner_name || tr("No owner")}<small>{tr("Members")} {p.member_count}{tr("","명","人")}</small></td>
          <td><div className="dashboard-bar" aria-hidden="true">{['todo','doing','done'].map(key=>p[key]>0 && <i key={key} className={key} style={{width:p[key]/maxVolume*100+'%'}}/>)}</div>
            <small>{tr("To do")} {p.todo} · {tr("In progress")} {p.doing} · {tr("Completed")} {p.done}</small></td></tr>
      })}</tbody></table></div></section>
    <section className="dashboard-panel"><h2>{tr("My tasks ·")} {mine.length}{tr("","건","件")}</h2>
      {mine.length ? <ul className="dashboard-deadlines my-work">{(showAllMine ? mine : mine.slice(0,3)).map(t => <li key={t.id} data-overdue={t.days < 0}>
        <span>{t.date || tr("No due date")}</span><div><button className="card-title" onClick={() => openDeadline(t)}>{t.title}</button><small>{t.project.name}</small></div>
        <span className={t.days < 0 ? 'late' : ''}>{t.days == null ? '' : t.days < 0 ? -t.days+tr(" days overdue") : t.days === 0 ? tr("Due today") : t.days+tr(" days left")}</span>
      </li>)}</ul> : <p className="muted">{tr("No unfinished tasks assigned to you.")}</p>}
      {mine.length > 3 && <button type="button" className="button secondary" aria-expanded={showAllMine} onClick={() => setShowAllMine(value => !value)}>{showAllMine ? tr("Show less", "간략히 보기", "表示を減らす") : tr(`Show all ${mine.length} tasks`, `전체 ${mine.length}건 보기`, `全${mine.length}件を表示`)}</button>}
    </section>
    <section className="dashboard-panel"><h2>{tr("Upcoming and overdue deadlines")}</h2>
      {deadlines.length ? <ul className="dashboard-deadlines">{deadlines.map(t=><li key={t.id} data-overdue={t.days < 0}>
        <time dateTime={t.date}>{t.date}</time><div><button className="card-title" onClick={() => openDeadline(t)}>{t.title}</button><small>{t.project.name} · {t.is_leaf === false ? tr("Parent task") : t.assignee || tr("Unassigned")}</small></div>
        <span className={t.days<0?'late':''}>{t.days<0?-t.days+tr(" days overdue"):t.days===0?tr("Due today"):t.days+tr(" days left")}</span>
      </li>)}</ul> : <p className="muted">{tr("No open tasks with due dates.")}</p>}
    </section>
  </div>
}
