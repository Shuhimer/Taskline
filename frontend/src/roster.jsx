import { t, locale, isKorean } from './i18n.js'
import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, RotateCcw } from 'lucide-react'
import { api } from './api'
import './roster-navigation.css'

const weekday = new Intl.DateTimeFormat(locale, {weekday: isKorean ? 'narrow' : 'short'})
const shortWeekday = date => locale.startsWith('en') ? weekday.format(date).slice(0, 2) : weekday.format(date)
const iso = date => date.toLocaleDateString('sv-SE')
const monthAt = offset => {
  const now = new Date()
  return new Date(now.getFullYear(), now.getMonth() + offset, 1)
}

function MonthGrid({offset, navigate, editable, members, project, user, path, notify, onScreenDetails}) {
  const groups = Array.from({length: editable ? 1 : 2}, (_, index) => {
    const month = monthAt(offset + index)
    const count = new Date(month.getFullYear(), month.getMonth()+1, 0).getDate()
    const days = Array.from({length:count}, (_,i) => new Date(month.getFullYear(), month.getMonth(), i+1))
    return {days, title:month.toLocaleDateString(locale, {year:'numeric', month:'long'})}
  })
  const monthKeys = groups.map(group=>iso(group.days[0])).join(',')
  useLayoutEffect(() => {
    onScreenDetails?.({ view: 'roster', roster_months: monthKeys.split(',').map(day => day.slice(0, 7)) })
    return () => onScreenDetails?.(null)
  }, [monthKeys, onScreenDetails])
  const days = groups.flatMap(group=>group.days)
  const today = iso(new Date())
  const [saved, setSaved] = useState(null)
  const [error, setError] = useState('')
  const [revision,setRevision] = useState(0)
  const [busy,setBusy] = useState(false)
  const [selection,setSelection] = useState(null)
  const pending = useRef(false)
  const scrollRef = useRef(null)
  const secondMonthRef = useRef(null)
  function jumpToMonth(second) {
    const scroll = scrollRef.current
    if (!scroll) return
    if (!second) { scroll.scrollTo({left: 0, behavior: 'smooth'}); return }
    const target = secondMonthRef.current
    const nameColumn = scroll.querySelector('thead th')
    if (target) scroll.scrollTo({left: scroll.scrollLeft + target.getBoundingClientRect().left - scroll.getBoundingClientRect().left - (nameColumn?.getBoundingClientRect().width || 0), behavior: 'smooth'})
  }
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
  const selectionRef = useRef(null)
  const latest = useRef(null)
  const select = value => { selectionRef.current=value; setSelection(value) }
  useEffect(()=>{
    const move = event => {
      if (!selectionRef.current || selectionRef.current.pointerId !== event.pointerId) return
      const cell = document.elementFromPoint(event.clientX, event.clientY)?.closest('[data-roster-row][data-roster-day]')
      if (!cell || !cell.closest('.roster-grid')) return
      const row = Number(cell.dataset.rosterRow)
      const from = selectionRef.current.fromRow
      if (row === selectionRef.current.toRow && cell.dataset.rosterDay === selectionRef.current.to) return
      const {members, project, user} = latest.current
      if (members.slice(Math.min(from,row), Math.max(from,row)+1).some(member => project.role !== 'admin' && member.id !== user.id)) return
      select({...selectionRef.current, toRow:row, to:cell.dataset.rosterDay})
    }
    const finish = event => {
      const current=selectionRef.current
      if (!current || current.pointerId !== event.pointerId) return
      select(null)
      latest.current.apply(current)
    }
    const cancel = event => { if (event.type === 'blur' || selectionRef.current?.pointerId === event.pointerId) select(null) }
    window.addEventListener('pointermove',move)
    window.addEventListener('pointerup',finish)
    window.addEventListener('pointercancel',cancel)
    window.addEventListener('blur',cancel)
    return ()=>{
      window.removeEventListener('pointermove',move)
      window.removeEventListener('pointerup',finish)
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
  function apply(selection) {
    const [start,end]=[selection.from,selection.to].sort()
    const user_ids=members.slice(Math.min(selection.fromRow,selection.toRow),Math.max(selection.fromRow,selection.toRow)+1).map(member=>member.id)
    return save(async () => {
      const changed = await api(path+'/roster/toggle/batch',{method:'POST',body:{user_ids,start,end}})
      setSaved(previous=>{
        const next=new Map(previous)
        for(const row of changed) next.set(row.user_id+'/'+row.day,row.capacity)
        return next
      })
      notify(t('Schedule saved.', '근무표를 저장했습니다.', '勤務表を保存しました。'))
    })
  }
  latest.current = {members, project, user, apply}
  function resetMonth(member) {
    const title = groups[0].title
    if (!window.confirm(t(`Reset ${member.name}’s schedule for ${title} to inactive for every day across all their projects?`, `${member.name}님의 ${title} 근무표에서 모든 날짜를 비활성으로 바꿀까요? 모든 참여 프로젝트에 반영됩니다.`, `${member.name}さんの${title}の勤務表を全日休みにリセットしますか？参加するすべてのプロジェクトに反映されます。`))) return
    return save(async () => {
      await api(path+'/roster/members/'+member.id+'/month?month='+monthKeys,{method:'DELETE'})
      setSaved(previous => {
        const next = new Map(previous)
        for (const day of days) next.set(member.id+'/'+iso(day),0)
        return next
      })
      notify(t(`Reset ${member.name}’s schedule for ${title}.`, `${member.name}님의 ${title} 근무표를 초기화했습니다.`, `${member.name}さんの${title}の勤務表をリセットしました。`))
    })
  }
  const [selectionStart, selectionEnd] = selection ? [selection.from,selection.to].sort() : []
  function attrs(date) {
    const day=date.getDay()
    return {'data-weekend':day===6?'sat':day===0?'sun':undefined,'data-today':iso(date)===today || undefined}
  }
  return <section className="roster-month" aria-label={t("Monthly work schedule")}>
    {!editable && <div className="roster-range" aria-label={t('Displayed months', '조회 기간', '表示期間')}>
      <span>{groups.map(group => group.title).join(' – ')}</span>
      <button type="button" className="button secondary" onClick={() => jumpToMonth(false)}>{t('First month', '첫 달 보기', '最初の月')}</button>
      <button type="button" className="button secondary" onClick={() => jumpToMonth(true)}>{t('Second month', '다음 달 보기', '次の月')}</button>
    </div>}
    {error && <p role="alert" className="error">{error} <button className="date-link" onClick={()=>setRevision(n=>n+1)}>{t("Retry", "다시 조회", "再読み込み")}</button></p>}
    {saved ? <div ref={scrollRef} className="roster-scroll" role="region" aria-label={t("Scrollable work schedule", "스크롤 가능한 근무표", "スクロール可能な勤務表")} tabIndex={0}><table className={'roster-grid'+(editable?'':' roster-wide')} style={{'--days':days.length}}>
      <colgroup><col className="roster-name-col"/>{editable && <col className="roster-reset-col"/>}</colgroup>
      {groups.map((group,index)=><colgroup key={index} span={group.days.length}/>)}
      <thead><tr><th scope="col" rowSpan={2}>{t("Member")}</th>
        {editable && <th scope="col" rowSpan={2} className="roster-reset">{t("Reset")}</th>}
        {groups.map(({title,days},index)=><th key={index} ref={index === 1 ? secondMonthRef : undefined} colSpan={days.length} scope="colgroup">
          <div className="roster-month-nav"><button className="icon-button" aria-label={title+t(" · previous month")} onClick={()=>navigate(offset-1)} disabled={busy}><ChevronLeft size={16}/></button>
            <h3>{title}</h3><button className="icon-button" aria-label={title+t(" · next month")} onClick={()=>navigate(offset+1)} disabled={busy}><ChevronRight size={16}/></button></div>
        </th>)}</tr><tr>{days.map((date,index)=><th key={index} scope="col" {...attrs(date)} aria-current={iso(date)===today?'date':undefined}>
        {date.getDate()}<small title={weekday.format(date)} aria-label={weekday.format(date)}>{shortWeekday(date)}</small></th>)}</tr></thead>
      <tbody>{members.map((member,rowIndex)=><tr key={member.id}><th scope="row">
          <div className="roster-member"><span title={member.name}>{member.name}</span><small>{member.id===project.owner_id?t("Owner", "소유자", "所有者"):member.role==='admin'?t("Admin"):t("Developer")}</small></div>
        </th>
        {editable && <td className="roster-reset">{(project.role==='admin' || user.id===member.id) &&
          <button type="button" className="icon-button" disabled={busy} title={member.name+' '+groups[0].title+t(" · reset schedule")}
            aria-label={member.name+' '+groups[0].title+t(" · reset schedule")} onClick={()=>resetMonth(member)}><RotateCcw size={15} aria-hidden="true"/></button>}
        </td>}
        {days.map((date,index)=>{
          const day=iso(date)
          const value=saved.get(member.id+'/'+day) ?? ([0,6].includes(date.getDay())?0:100)
          const text=value>0?t("Active"):t("Inactive")
          const mark=value>0?'●':'–'
          const label=member.name+' '+day+' '+text
          const edit=editable && (project.role==='admin' || user.id===member.id)
          const selected=selection && rowIndex>=Math.min(selection.fromRow,selection.toRow) && rowIndex<=Math.max(selection.fromRow,selection.toRow) && day>=selectionStart && day<=selectionEnd
          return <td key={index} {...attrs(date)} data-roster-row={rowIndex} data-roster-day={day} data-selected={selected || undefined} data-capacity={value}>
            {edit ? <button type="button" disabled={busy} aria-label={label} title={label}
              onPointerDown={e=>{if(e.button===0 && !pending.current && !selectionRef.current){e.preventDefault(); select({pointerId:e.pointerId,fromRow:rowIndex,toRow:rowIndex,from:day,to:day})}}}
              onClick={e=>{if(e.detail===0)apply({fromRow:rowIndex,toRow:rowIndex,from:day,to:day})}}>
              {mark}</button> : <span title={label} aria-label={label}>{mark}</span>}
          </td>
        })}</tr>)}</tbody>
    </table></div> : !error && <p role="status">{t("Loading work schedule…")}</p>}
  </section>
}

export function Roster({path,members,project,user,refresh,onScreenDetails}) {
  const [requestedEdit,setEdit]=useState(false)
  const canEdit = !project.archived && ['admin', 'developer'].includes(project.role)
  const edit = canEdit && requestedEdit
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
  const props={path,members:managed,project,user,onScreenDetails,notify:setNotice}
  return <div className="roster">
    <header className="roster-heading"><div><h2>{t("Work schedule")}</h2><p>{t(`Scheduled members: ${managed.length}. Each person’s settings and workdays apply across all their projects.`, `관리 대상 ${managed.length}명 · 일정 관리 여부와 근무 일정은 사용자별로 모든 참여 프로젝트에 적용됩니다.`, `対象メンバー：${managed.length}名。勤務予定と対象者の設定は、その人が参加するすべてのプロジェクトに適用されます。`)}</p></div>
      <div className="wbs-modes"><button className="button secondary" aria-pressed={!edit} onClick={()=>changeMode(false)}>{t("View mode")}</button>
      {canEdit && <button className="button secondary" aria-pressed={edit} onClick={()=>changeMode(true)}>{t("Edit mode")}</button>}</div></header>
    {error && <p className="error" role="alert">{error}</p>}
    {managed.length ? <><small className="roster-key">{t("● Active　– Inactive")}{edit && t("　·　Click a day or drag across members and dates to toggle each day.", "　·　날짜를 클릭하거나 여러 멤버와 날짜를 드래그하여 상태를 전환합니다.", "　·　日付をクリックするか、複数のメンバーと日付をドラッグして状態を切り替えます。")}</small>
    <MonthGrid key={path+'/'+edit+'/'+left+'/'+managed.map(m=>m.id).join(',')}
      offset={left} navigate={value=>{setLeft(value);setNotice('')}}
      editable={edit} {...props}/></> : <p>{t("No members are included in this schedule.")}</p>}
    {edit && <fieldset className="roster-person-settings"><legend>{t("Schedule members")}</legend>
      {members.map(member=><label key={member.id}><input type="checkbox" aria-label={member.name+t(" · include in schedule")}
        checked={savingMember?.id===member.id?savingMember.managed:member.roster_managed}
        disabled={!!savingMember || (project.role!=='admin' && member.id!==user.id)}
        onChange={()=>toggleMember(member)}/>{member.name}</label>)}
    </fieldset>}
    {notice && <p role="status">{notice}</p>}
  </div>
}
