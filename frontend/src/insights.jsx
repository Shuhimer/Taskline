import React, { useEffect, useState } from 'react'
import { MessageSquare, Paperclip, CalendarDays, ListTodo, Clock3, FolderKanban, CloudRain, Cloud, Sun } from 'lucide-react'
import { api } from './api'

const actionLabels = {create:'생성',delete:'삭제',status:'상태',assignee:'담당자',progress:'진행률',reorder:'순서',parent:'상위 변경',schedule:'일정',tag:'태그',relation:'연관 관계',comment:'댓글',attachment:'첨부파일',title:'태스크 이름',description:'설명',actual_start:'실제 시작',actual_end:'실제 종료',legacy_complete:'기존 완료'}

function useRows(path, revision=0) {
  const [state,setState] = useState(null)
  const [attempt,setAttempt] = useState(0)
  useEffect(() => {
    let current=true
    api(path).then(rows => { if(current) setState({path,rows,error:''}) })
      .catch(e => { if(current) setState({path,rows:[],error:e.message}) })
    return () => { current=false }
  },[path,revision,attempt])
  const retry = () => { setState(null); setAttempt(n => n+1) }
  return state?.path === path ? {...state,loading:false,retry} : {rows:[],error:'',loading:true,retry}
}

function LoadError({error,retry}) {
  return <div className="load-error"><p role="alert">{error}</p><button className="button secondary" onClick={retry}>다시 시도</button></div>
}

export function Badges({task}) {
  return <span className="work-badges">
    {task.overdue && <em>마감 지연</em>}
    {task.comment_count>0 && <small aria-label={'댓글 '+task.comment_count+'개'} title="댓글"><MessageSquare size={13} aria-hidden="true" /> {task.comment_count}</small>}
    {task.attachment_count>0 && <small aria-label={'첨부 '+task.attachment_count+'개'} title="첨부"><Paperclip size={13} aria-hidden="true" /> {task.attachment_count}</small>}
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

export function TagFilters({tags,selected,setSelected}) {
  if(!tags.length) return null
  return <details className="nav-tags" onBlur={e => {if (!e.currentTarget.contains(e.relatedTarget)) e.currentTarget.open=false}}
    onKeyDown={e=>{if(e.key==='Escape'){e.currentTarget.open=false;e.currentTarget.querySelector('summary').focus()}}}>
    <summary>태그{selected.length ? ' · '+selected.length : ''}</summary>
    <div className="nav-tag-options">{tags.map(tag=><label key={tag.id}><input type="checkbox" checked={selected.includes(tag.id)}
      onChange={()=>setSelected(prev=>prev.includes(tag.id)?prev.filter(id=>id!==tag.id):[...prev,tag.id])}/>{tag.name}</label>)}
    {!!selected.length && <button className="date-link" onClick={()=>setSelected([])}>선택 해제</button>}</div>
  </details>
}

export function orderProps(task,tasks,move) {
  if(!move) return {}
  return {draggable:true,tabIndex:0,'aria-keyshortcuts':'Alt+ArrowUp Alt+ArrowDown',title:'같은 상위 작업 안에서 드래그하거나 Alt + 위·아래 화살표로 이동',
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
  return <section className="history"><h3>{limit===10 ? '최근 변경 이력 · 최대 10건' : '전체 변경 이력'}</h3>{error && <LoadError error={error} retry={retry} />}
    {loading && <p role="status">변경 이력을 불러오는 중입니다.</p>}
    {!loading && !error && rows.length===0 && <p>기록된 변경이 없습니다.</p>}
    <ol>{rows.map(row=><li key={row.id}><strong>{actionLabels[row.action] || row.action}</strong> · #{row.task_id} · {row.actor || '이관'} · {new Date(row.created_at).toLocaleString('ko-KR')}
      <details><summary>변경 내용</summary><pre>{JSON.stringify(row.detail,null,2)}</pre><small>트랜잭션 {row.transaction_id}</small></details></li>)}</ol>
    {before.length>0 && <button className="button secondary" onClick={()=>setBefore(before.slice(0,-1))}>이전 페이지</button>}
    {limit===100 && rows.length===100 && <button className="button secondary" onClick={()=>setBefore([...before,rows.at(-1).id])}>더 오래된 이력</button>}
  </section>
}

export function TaskControls({task,path,data,user,refresh,close}) {
  const [error,setError]=useState('')
  const [confirm,setConfirm]=useState(false)
  const base=path+'/tasks/'+task.id
  const editor=data.project.role!=='guest'
  const admin=data.project.role==='admin'
  async function change(url,method,body) {
    await api(url,{method,body})
    await refresh()
  }
  return <div className="details">
    <Badges task={task} />
    <details><summary>태그 · {data.tags.filter(tag=>task.tag_ids.includes(tag.id)).map(tag=>tag.name).join(', ') || '없음'}</summary><div className="tag-filters">
      {data.tags.map(tag=><button className="button secondary" key={tag.id} disabled={!editor} aria-pressed={task.tag_ids.includes(tag.id)}
        onClick={()=>change(base+'/tags/'+tag.id,task.tag_ids.includes(tag.id)?'DELETE':'PUT').catch(e=>setError(e.message))}>{tag.name}</button>)}</div>
      {!data.tags.length && <p>프로젝트 설정에서 태그를 추가할 수 있습니다.</p>}
    </details>
    {admin && task.is_leaf && ['done','rejected'].includes(task.status) && (confirm?<div><p>이 작업과 댓글·첨부파일을 삭제할까요?</p>
      <button className="button secondary" onClick={()=>setConfirm(false)}>취소</button> <button className="button secondary" onClick={async()=>{
        try {await change(base,'DELETE');close()} catch(e){setError(e.message)}
      }}>삭제 확정</button></div>:<button className="date-link" onClick={()=>setConfirm(true)}>태스크 삭제</button>)}
    {error && <p role="alert">{error}</p>}
  </div>
}

function DeadlinePanel({title, tasks, empty, openTask}) {
  return <section><h3>{title}<small>{tasks.length}건</small></h3>
    {tasks.length ? <ul className="overview-list">{tasks.map(task =>
      <li key={task.id}>
        <div><button className="card-title" onClick={() => openTask(task.id)}>{task.title}</button>
          <small>{task.is_leaf ? task.assignee_name || '미배정' : '상위 태스크'}</small></div>
        <time className={task.overdue ? 'late' : ''} dateTime={task.due_date}>{task.due_date}</time>
      </li>)}</ul> : <p className="muted">{empty}</p>}
  </section>
}

export function ProjectInsight({path,data,openTask}) {
  const [showHistory,setShowHistory]=useState(false)
  const {rows,error,loading,retry}=useRows(path+'/trend',data)
  const leaves=data.tasks.filter(task=>task.is_leaf)
  const counts={todo:0,doing:0,done:0,rejected:0}
  const workload=new Map()
  for (const task of leaves) {
    counts[task.status]++
    if (task.status === 'doing') {
      const member=workload.get(task.assignee_id) || {id:task.assignee_id,name:task.assignee_name || '미배정',active:0,late:0}
      member.active++
      if (task.overdue) member.late++
      workload.set(member.id,member)
    }
  }
  const owners=[...workload.values()].sort((a,b)=>b.active-a.active || a.name.localeCompare(b.name,'ko'))
  const groups=data.tasks.filter(task=>task.parent_id==null && !task.is_leaf)
  const deadlines=data.tasks.filter(task=>task.due_date && ['todo','doing'].includes(task.status))
    .sort((a,b)=>a.due_date.localeCompare(b.due_date) || a.id-b.id)
  const overdue=deadlines.filter(task=>task.overdue)
  const weekEnd=new Date()
  weekEnd.setUTCDate(weekEnd.getUTCDate()+7)
  const lastDay=weekEnd.toISOString().slice(0,10)
  const upcoming=deadlines.filter(task=>!task.overdue && task.due_date<=lastDay)
  const max=Math.max(1,...rows.map(r=>r.completed))
  const statusLabels={todo:'할 일',doing:'진행 중',done:'완료',rejected:'반려'}
  return <section className="insight"><h2>프로젝트 요약</h2>
    <div className="metrics">{[['등록',leaves.length],['미접수 할 일',counts.todo],['진행 중',counts.doing],['마감 지연',overdue.length]].map(([title,n])=><div key={title}><small>{title}</small><strong>{n}</strong></div>)}</div>
    <div className="summary-panels">
      <section><h3>프로젝트 개요</h3><p>{data.project.description || '등록된 설명이 없습니다.'}</p>
        <div className="overview-progress"><span>전체 진행률</span><strong>{data.totals.progress}%</strong></div>
        <progress aria-label="전체 진행률" value={data.totals.progress} max="100"/>
        <div className="overview-status">{Object.entries(statusLabels).map(([status,label])=><span key={status}>{label} {counts[status]}</span>)}</div>
      </section>
      <section><h3>최근 13개월 완료 추이</h3>{error && <LoadError error={error} retry={retry} />}{loading && <p role="status">완료 추이를 불러오는 중입니다.</p>}
        {rows.length>1 && <div className="trend-summary"><strong>이번 달 {rows.at(-1).completed}건</strong><span>지난달 {rows.at(-2).completed}건</span></div>}
        <div className="trend" aria-label="월별 완료 작업 수">{rows.map(r=><div key={r.month} title={r.month+' · 완료 '+r.completed+'건'}><span>{r.completed}</span><i style={{height:(r.completed/max*58)+'px'}}/><small>{r.month.slice(2)}</small></div>)}</div>
      </section>
      <section><h3>최상위 그룹 진척<small>{groups.length}개</small></h3>
        {groups.length ? <ul className="overview-list">{groups.map(task=><li key={task.id}>
          <div><button className="card-title" onClick={()=>openTask(task.id)}>{task.title}</button><small>하위 작업 {task.total}건 중 {task.completed}건 완료</small></div>
          <div className="group-progress"><strong>{Math.round(task.progress)}%</strong><progress aria-label={task.title+' 진행률'} value={task.progress} max="100"/></div>
        </li>)}</ul> : <p className="muted">하위 작업이 있는 최상위 태스크가 없습니다.</p>}
      </section>
      <DeadlinePanel title="마감 지연 작업" tasks={overdue} openTask={openTask} empty="지연된 작업이 없습니다."/>
      <DeadlinePanel title="7일 내 마감" tasks={upcoming} openTask={openTask} empty="7일 안에 마감할 작업이 없습니다."/>
      <section><h3>담당자별 진행 중 작업<small>{owners.length}명</small></h3>
        {owners.length ? <ul className="overview-list">{owners.map(member=><li key={member.id}><span>{member.name}</span>
          <span>{member.late>0 && <small className="late">지연 {member.late}건 · </small>}진행 중 {member.active}건</span></li>)}</ul> : <p className="muted">진행 중인 작업이 없습니다.</p>}
      </section>
    </div>
    <button className="button secondary" aria-expanded={showHistory} onClick={()=>setShowHistory(!showHistory)}>프로젝트 변경 이력</button>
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
    <header><div><h3>{person.name}</h3><small>참여 프로젝트 {person.project_count}개</small></div>
      <div className="person-counts"><strong>진행 중 {person.tasks.length}건</strong>
        {person.overdue > 0 && <span className="late">지연 {person.overdue}건</span>}</div></header>
    <div className="workload-track" aria-hidden="true"><span style={{width:person.tasks.length/maxLoad*100+'%'}}>
      <i style={{flex:person.tasks.length-person.overdue}}/><i className="late-segment" style={{flex:person.overdue}}/>
    </span></div>
    {groups.size ? <div className="developer-scroll">{Array.from(groups.values(),({project,tasks})=>
      <section className="developer-project" key={project.id}><h4>{project.name} · {tasks.length}건</h4>
        <ul className="overview-list">{tasks.map(task=><li key={task.id}>
          <button className="card-title" onClick={()=>openDeadline(task)}>{task.title}</button>
          <span>{task.progress}%</span><time dateTime={task.due_date || undefined} className={task.overdue?'late':''}>{task.overdue && '지연 · '}{task.due_date || '마감 미정'}</time>
        </li>)}</ul>
      </section>)}</div> : <p className="muted">현재 수행 중인 태스크가 없습니다.</p>}
  </article>
}

function DeveloperWork({openDeadline, revision}) {
  const {rows:people, error, loading, retry} = useRows('/dashboard/developers', revision)
  if (error) return <LoadError error={error} retry={retry}/>
  if (loading) return <p role="status">개발자별 작업을 불러오는 중입니다.</p>
  const metrics = [
    [FolderKanban,'개발자',people.length,'명'],
    [Clock3,'작업 중인 개발자',people.filter(person=>person.tasks.length).length,'명'],
    [ListTodo,'진행 중 태스크',people.reduce((sum,person)=>sum+person.tasks.length,0),'건'],
    [CloudRain,'마감 지연 태스크',people.reduce((sum,person)=>sum+person.overdue,0),'건'],
  ]
  const maxLoad = people.reduce((max,person)=>Math.max(max,person.tasks.length),1)
  return <div className="developer-work">
    <div className="dashboard-metrics">{metrics.map(([Icon,label,count,unit])=>
      <div className="dashboard-metric" data-overdue={Icon===CloudRain} key={label}><div><Icon size={17}/>{label}</div><strong>{count}<small>{unit}</small></strong></div>)}</div>
    <div className="developer-cards">{people.map(person=><DeveloperCard key={person.id} person={person} maxLoad={maxLoad} openDeadline={openDeadline}/>)}</div>
    {!people.length && <p className="muted">조회할 프로젝트 멤버가 없습니다.</p>}
  </div>
}

export function Dashboard(props) {
  const [view, setView] = useState('projects')
  return <>
    <nav className="view-tabs" aria-label="대시보드 보기">
      <button aria-current={view==='projects'?'page':undefined} onClick={()=>setView('projects')}>프로젝트별 현황</button>
      <button aria-current={view==='developers'?'page':undefined} onClick={()=>setView('developers')}>개발자별 작업 현황</button>
    </nav>
    {view==='projects' ? <ProjectDashboard {...props}/> : <DeveloperWork {...props}/>}
  </>
}

function ProjectDashboard({selectProject, openDeadline, revision}) {
  const [sort, setSort] = useState('deadline')
  const {rows, error, loading, retry} = useRows('/dashboard', revision)
  if (error) return <LoadError error={error} retry={retry} />
  if (loading) return <p role="status">프로젝트 현황을 불러오는 중입니다.</p>
  if (!rows.length) return <p>접근 가능한 프로젝트가 없습니다.</p>

  const sum = key => rows.reduce((total, project) => total + project[key], 0)
  const volume = project => project.todo + project.doing + project.done
  const maxVolume = rows.reduce((max,p)=>Math.max(max,volume(p)),0)
  const projects = sort==='deadline' ? rows : [...rows].sort((a,b)=>
    (sort==='volume' ? volume(b)-volume(a) : b.doing-a.doing) || a.name.localeCompare(b.name,'ko'))
  const deadlines = rows.flatMap(project => project.deadlines.map(task => ({...task, project})))
    .sort((a,b) => a.date.localeCompare(b.date) || a.id-b.id).slice(0,5)
  const mine = rows.flatMap(project => (project.my_tasks ?? []).map(task => ({...task, project})))
    .sort((a,b) => (a.date ?? '9999-99').localeCompare(b.date ?? '9999-99') || a.id-b.id)
  const metrics = [
    [FolderKanban,'프로젝트',rows.length,'완료된 작업 '+sum('done')+'개'],
    [ListTodo,'미접수 할 일',sum('todo'),'담당자 배정 대기'],
    [Clock3,'진행 중',sum('doing'),'담당자가 수행 중인 작업'],
    [CloudRain,'마감 지연',sum('overdue'),'지연 발생 프로젝트 '+rows.filter(p=>p.overdue).length+'개'],
    [CalendarDays,'7일 내 마감',sum('soon'),'오늘부터 7일 뒤까지'],
  ]
  return <div className="dashboard-overview">
    <div className="dashboard-metrics">{metrics.map(([Icon,label,count,detail])=>
      <div className="dashboard-metric" data-overdue={Icon===CloudRain} key={label}><div><Icon size={17}/>{label}</div><strong>{count}</strong><small>{detail}</small></div>)}</div>
    <section className="dashboard-panel"><h2>내 작업함 · {mine.length}건</h2>
      {mine.length ? <ul className="dashboard-deadlines my-work">{mine.map(t => <li key={t.id} data-overdue={t.days < 0}>
        <span>{t.date || '마감 미정'}</span><div><button className="card-title" onClick={() => openDeadline(t)}>{t.title}</button><small>{t.project.name}</small></div>
        <span className={t.days < 0 ? 'late' : ''}>{t.days == null ? '' : t.days < 0 ? -t.days+'일 지연' : t.days === 0 ? '오늘 마감' : t.days+'일 남음'}</span>
      </li>)}</ul> : <p className="muted">현재 배정된 미완료 태스크가 없습니다.</p>}
    </section>
    <section className="dashboard-panel"><div className="project-comparison"><h2>프로젝트별 현황</h2>
        <label>정렬 <select aria-label="프로젝트 정렬" value={sort} onChange={e=>setSort(e.target.value)}>
          <option value="deadline">마감 지연순</option><option value="volume">전체 작업량순</option><option value="doing">진행 중 많은 순</option>
        </select></label></div>
      <div className="volume-key" aria-label="작업 구성 범례"><span className="todo">할 일</span><span className="doing">진행 중</span><span className="done">완료</span>{maxVolume>0 && <small>최대 {maxVolume}건 기준</small>}</div>
      <div className="dashboard-table-wrap"><table><thead><tr>{['프로젝트','일정 상태','소유자 · 멤버','작업 구성'].map(label=><th key={label} scope="col">{label}</th>)}</tr></thead>
      <tbody>{projects.map(p=>{
        const Weather = p.overdue ? CloudRain : p.soon ? Cloud : Sun
        return <tr key={p.id}><td><button className="card-title" onClick={()=>selectProject(p.id)}>{p.name}</button>
          {p.description && <small>{p.description}</small>}</td>
          <td><span className={'dashboard-weather '+(p.overdue?'late':p.soon?'soon':'clear')}><Weather size={16}/>
            {p.overdue?'지연 '+p.overdue+'건':p.soon?'마감 임박':'정상'}</span>{p.soon>0 && <small>7일 내 마감 {p.soon}건</small>}</td>
          <td>{p.owner_name || '소유자 미지정'}<small>멤버 {p.member_count}명</small></td>
          <td><div className="dashboard-bar" aria-hidden="true">{['todo','doing','done'].map(key=>p[key]>0 && <i key={key} className={key} style={{width:p[key]/maxVolume*100+'%'}}/>)}</div>
            <small>할 일 {p.todo} · 진행 중 {p.doing} · 완료 {p.done}</small></td></tr>
      })}</tbody></table></div></section>
    <section className="dashboard-panel"><h2>먼저 확인할 마감 일정</h2>
      {deadlines.length ? <ul className="dashboard-deadlines">{deadlines.map(t=><li key={t.id} data-overdue={t.days < 0}>
        <time dateTime={t.date}>{t.date}</time><div><button className="card-title" onClick={() => openDeadline(t)}>{t.title}</button><small>{t.project.name} · {t.is_leaf === false ? '상위 태스크' : t.assignee || '미배정'}</small></div>
        <span className={t.days<0?'late':''}>{t.days<0?-t.days+'일 지연':t.days===0?'오늘 마감':t.days+'일 남음'}</span>
      </li>)}</ul> : <p className="muted">마감일이 지정된 미종료 작업이 없습니다.</p>}
    </section>
  </div>
}
