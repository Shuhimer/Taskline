import React, { useEffect, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, RotateCcw } from 'lucide-react'
import { api } from './api'

const weekday = '일월화수목금토'
const iso = date => date.toLocaleDateString('sv-SE')
const monthAt = offset => {
  const now = new Date()
  return new Date(now.getFullYear(), now.getMonth() + offset, 1)
}

function MonthGrid({offset, navigate, editable, members, project, user, path, notify}) {
  const groups = Array.from({length: editable ? 1 : 2}, (_, index) => {
    const month = monthAt(offset + index)
    const count = new Date(month.getFullYear(), month.getMonth()+1, 0).getDate()
    const days = Array.from({length:count}, (_,i) => new Date(month.getFullYear(), month.getMonth(), i+1))
    return {days, title:month.toLocaleDateString('ko-KR', {year:'numeric', month:'long'})}
  })
  const monthKeys = groups.map(group=>iso(group.days[0])).join(',')
  const days = groups.flatMap(group=>group.days)
  const today = iso(new Date())
  const [saved, setSaved] = useState(null)
  const [error, setError] = useState('')
  const [revision,setRevision] = useState(0)
  const [busy,setBusy] = useState(false)
  const [selection,setSelection] = useState(null)
  const pending = useRef(false)
  useEffect(() => {
    let current = true
    setError('')
    const requests = [...new Set(monthKeys.split(','))].map(month=>api(path+'/roster?month='+month))
    Promise.all(requests).then(results=>{
      const rows = results.flat()
      if (current) setSaved(new Map(rows.map(row=>[row.user_id+'/'+row.day,row.capacity])))
    }).catch(e=>{if(current)setError(e.message)})
    return () => {current=false}
  },[path,monthKeys,revision])
  useEffect(()=>{
    const cancel=()=>setSelection(null)
    window.addEventListener('pointerup',cancel)
    window.addEventListener('pointercancel',cancel)
    window.addEventListener('blur',cancel)
    return ()=>{
      window.removeEventListener('pointerup',cancel)
      window.removeEventListener('pointercancel',cancel)
      window.removeEventListener('blur',cancel)
    }
  },[])

  async function save(update) {
    if(pending.current) return
    pending.current=true
    setBusy(true)
    setError('')
    try { await update() } catch(e){setError(e.message)}
    finally {pending.current=false;setBusy(false)}
  }
  function apply(memberId, from, to) {
    const [start,end]=[from,to].sort()
    return save(async () => {
      const changed = await api(path+'/roster/toggle',{method:'POST',body:{user_id:memberId,start,end}})
      setSaved(previous=>{
        const next=new Map(previous)
        for(const row of changed) next.set(memberId+'/'+row.day,row.capacity)
        return next
      })
      notify(start+(start===end?'':' ~ '+end)+' 일정을 저장했습니다.')
    })
  }
  function resetMonth(member) {
    const title = groups[0].title
    if (!window.confirm(member.name+'님의 '+title+' 근무표를 평일 활성·주말 비활성으로 초기화할까요? 모든 참여 프로젝트에 반영됩니다.')) return
    return save(async () => {
      await api(path+'/roster/members/'+member.id+'/month?month='+monthKeys,{method:'DELETE'})
      setSaved(previous => {
        const next = new Map(previous)
        for (const day of days) next.delete(member.id+'/'+iso(day))
        return next
      })
      notify(member.name+'님의 '+title+' 근무표를 초기화했습니다.')
    })
  }
  const [selectionStart, selectionEnd] = selection ? [selection.from,selection.to].sort() : []
  function attrs(date) {
    const day=date.getDay()
    return {'data-weekend':day===6?'sat':day===0?'sun':undefined,'data-today':iso(date)===today || undefined}
  }
  return <section className="roster-month" aria-label="월별 근무표">
    {error && <p role="alert" className="error">{error} <button className="date-link" onClick={()=>setRevision(n=>n+1)}>다시 조회</button></p>}
    {saved ? <div className="roster-scroll"><table className={'roster-grid'+(editable?'':' roster-wide')} style={{'--days':days.length}}>
      <colgroup><col className="roster-name-col"/>{editable && <col className="roster-reset-col"/>}</colgroup>
      {groups.map((group,index)=><colgroup key={index} span={group.days.length}/>)}
      <thead><tr><th scope="col" rowSpan={2}>멤버</th>
        {editable && <th scope="col" rowSpan={2} className="roster-reset">초기화</th>}
        {groups.map(({title,days},index)=><th key={index} colSpan={days.length} scope="colgroup">
          <div className="roster-month-nav"><button className="icon-button" aria-label={title+' 이전 달'} onClick={()=>navigate(offset-1)} disabled={busy}><ChevronLeft size={16}/></button>
            <h3>{title}</h3><button className="icon-button" aria-label={title+' 다음 달'} onClick={()=>navigate(offset+1)} disabled={busy}><ChevronRight size={16}/></button></div>
        </th>)}</tr><tr>{days.map((date,index)=><th key={index} scope="col" {...attrs(date)} aria-current={iso(date)===today?'date':undefined}>
        {date.getDate()}<small>{weekday[date.getDay()]}</small></th>)}</tr></thead>
      <tbody>{members.map(member=><tr key={member.id}><th scope="row">
          <div className="roster-member"><span title={member.name}>{member.name}</span><small>{member.id===project.owner_id?'소유자':member.role==='admin'?'관리자':'개발자'}</small></div>
        </th>
        {editable && <td className="roster-reset">{(project.role==='admin' || user.id===member.id) &&
          <button type="button" className="icon-button" disabled={busy} title={member.name+' '+groups[0].title+' 일정 초기화'}
            aria-label={member.name+' '+groups[0].title+' 일정 초기화'} onClick={()=>resetMonth(member)}><RotateCcw size={15} aria-hidden="true"/></button>}
        </td>}
        {days.map((date,index)=>{
          const day=iso(date)
          const value=saved.get(member.id+'/'+day) ?? ([0,6].includes(date.getDay())?0:100)
          const text=value>0?'활성':'비활성'
          const mark=value>0?'●':'–'
          const label=member.name+' '+day+' '+text
          const edit=editable && (project.role==='admin' || user.id===member.id)
          const selected=selection?.id===member.id && day>=selectionStart && day<=selectionEnd
          return <td key={index} {...attrs(date)} data-selected={selected || undefined} data-capacity={value}>
            {edit ? <button type="button" disabled={busy} aria-label={label} title={label}
              onPointerDown={e=>{if(e.button===0)setSelection({id:member.id,from:day,to:day})}}
              onPointerEnter={()=>setSelection(s=>s?.id===member.id?{...s,to:day}:s)}
              onPointerUp={()=>{if(selection?.id===member.id)apply(member.id,selection.from,day)}}
              onClick={e=>{if(e.detail===0)apply(member.id,day,day)}}>
              {mark}</button> : <span title={label} aria-label={label}>{mark}</span>}
          </td>
        })}</tr>)}</tbody>
    </table></div> : !error && <p role="status">근무표를 불러오는 중입니다.</p>}
  </section>
}

export function Roster({path,members,project,user,refresh}) {
  const [edit,setEdit]=useState(false)
  const [left,setLeft]=useState(0)
  const [notice,setNotice]=useState('')
  const changeMode=value=>{setEdit(value);setNotice('')}
  const [savingMember,setSavingMember]=useState(null)
  const [error,setError]=useState('')
  const managed=members.filter(member=>member.roster_managed)
  async function toggleMember(member) {
    setSavingMember({id:member.id,managed:!member.roster_managed})
    setError('')
    try {
      await api(path+'/roster/members/'+member.id,{method:'PUT',body:{managed:!member.roster_managed}})
      await refresh()
    } catch(e){setError(e.message)}
    finally {setSavingMember(null)}
  }
  const props={path,members:managed,project,user,notify:setNotice}
  return <div className="roster">
    <header className="roster-heading"><div><h2>근무표</h2><p>관리 대상 {managed.length}명 · 일정 관리 여부와 근무 일정은 사용자별로 모든 참여 프로젝트에 적용됩니다.</p></div>
      <div className="wbs-modes"><button className="button secondary" aria-pressed={!edit} onClick={()=>changeMode(false)}>조회 모드</button>
      {project.role!=='guest' && <button className="button secondary" aria-pressed={edit} onClick={()=>changeMode(true)}>입력 모드</button>}</div></header>
    {error && <p className="error" role="alert">{error}</p>}
    {managed.length ? <><small className="roster-key">● 활성　– 비활성{edit && '　·　날짜를 클릭하거나 범위를 드래그하면 각 날짜의 상태가 반전됩니다.'}</small>
    <MonthGrid key={path+'/'+edit+'/'+left+'/'+managed.map(m=>m.id).join(',')}
      offset={left} navigate={value=>{setLeft(value);setNotice('')}}
      editable={edit} {...props}/></> : <p>이 프로젝트의 일정 관리 대상이 없습니다.</p>}
    {edit && <fieldset className="roster-person-settings"><legend>사용자별 일정 관리</legend>
      {members.map(member=><label key={member.id}><input type="checkbox" aria-label={member.name+' 일정 관리'}
        checked={savingMember?.id===member.id?savingMember.managed:member.roster_managed}
        disabled={!!savingMember || (project.role!=='admin' && member.id!==user.id)}
        onChange={()=>toggleMember(member)}/>{member.name}</label>)}
    </fieldset>}
    {notice && <p role="status">{notice}</p>}
  </div>
}
