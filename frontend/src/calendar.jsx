import React, { useEffect, useRef, useState } from 'react'
import { downloadWbsPng } from './wbs-png'
import { orderProps } from './insights'
import { ChevronDown, ChevronRight, GripVertical, ClockAlert } from 'lucide-react'

const months = Array.from({ length: 12 }, (_, i) => i + 1)
const thisYear = new Date().getFullYear()

// Equal-width months, with dates positioned according to the actual length of each month.
function monthPosition(value, exclusiveEnd = false) {
  const [year, month, day] = value.split('-').map(Number)
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0)
  const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
  return year * 12 + month - 1 + (day - 1 + Number(exclusiveEnd)) / days[month - 1]
}

function dayPosition(value, exclusiveEnd = false) {
  return Date.parse(value + 'T00:00:00Z') / 86400000 + Number(exclusiveEnd)
}

function rowColors(depth, hue) {
  if (hue === undefined) return {}
  const lightness = 98 - 10 / (1 + depth * 0.85)
  return {
    '--group-color': 'hsl(' + hue + ' 43% 36%)',
    '--row-color': 'hsl(' + hue + ' 48% ' + lightness + '%)',
  }
}

function CalendarBar({ task, start, end, position, open }) {
  const first = task.planned_start || task.due_date
  const last = task.due_date || task.planned_start
  if (!first) return <small className="cal-note">일정 미정</small>
  const left = Math.max(start, position(first))
  const right = Math.min(end, position(last, true))
  if (left >= right) return <small className="cal-note">조회 기간 밖</small>
  const label = [task.planned_start && '시작 ' + task.planned_start, task.due_date && '마감 ' + task.due_date].filter(Boolean).join(' · ')
  return <button className={'cal-bar ' + task.status} aria-label={task.title + ' · ' + label} title={label} onClick={open}
    style={{ left: (left - start) / (end - start) * 100 + '%', width: (right - left) / (end - start) * 100 + '%' }} />
}

export function WbsCalendar({ move, groupHues, options, rows, info, collapsed, toggle, openTask }) {
  const [range, setRange] = useState([thisYear, thisYear])
  const [draft, setDraft] = useState(range.map(String))
  const [scale,setScale] = useState('year')
  const [month,setMonth] = useState(() => new Date().toLocaleDateString('sv-SE').slice(0,7))
  const dates = rows.flatMap(t=>[t.planned_start,t.due_date]).filter(Boolean).sort()
  const auto = scale==='auto' && dates.length>0
  const monthly = scale==='month'
  const focusMonth = month
  const [yearNumber,monthNumber] = focusMonth.split('-').map(Number)
  const leap = yearNumber%4===0 && (yearNumber%100!==0 || yearNumber%400===0)
  const days = [31,leap?29:28,31,30,31,30,31,31,30,31,30,31][monthNumber-1]
  const [first,last] = range
  const start = auto ? dayPosition(dates[0]) : monthly ? yearNumber*12+monthNumber-1 : first*12
  const end = auto ? dayPosition(dates.at(-1), true) : monthly ? start+1 : (last+1)*12
  const yearCount = last - first + 1
  const scroll = useRef(null)
  const [visible, setVisible] = useState([0, 3])
  function measure() {
    const element = scroll.current
    const header = element?.querySelector('.cal-years')
    if (!header) return
    const width = header.clientWidth / yearCount
    setVisible([Math.max(0, Math.floor(element.scrollLeft / width) - 1),
      Math.ceil((element.scrollLeft + element.clientWidth) / width) + 1])
  }
  useEffect(() => {
    scroll.current.scrollLeft = 0
    const observer = new ResizeObserver(measure)
    observer.observe(scroll.current)
    return () => observer.disconnect()
  }, [first, last, monthly, focusMonth, auto, start, end])
  const startIndex = Math.min(yearCount - 1, visible[0])
  const years = Array.from({ length: Math.min(yearCount, visible[1]) - startIndex }, (_, i) => first + startIndex + i)
  function apply(firstYear, lastYear) {
    setRange([firstYear, lastYear])
    setDraft([String(firstYear), String(lastYear)])
  }
  const [exportError,setExportError] = useState('')
  const [exporting,setExporting] = useState(false)
  async function exportPng() {
    setExporting(true)
    setExportError('')
    const tickCount = Math.min(5,end-start)
    const ticks = auto ? Array.from({length:tickCount},(_,i) => new Date((start+Math.floor(i*(end-start)/tickCount))*86400000).toISOString().slice(0,10)) :
      Array.from({length:days},(_,i) => String(i+1))
    try {
      await downloadWbsPng(scroll.current, {
        period: auto ? dates[0]+'~'+dates.at(-1) : monthly ? month : first+'~'+last,
        yearCount: monthly || auto ? 0 : yearCount, yearStart:first, ticks,
      })
    } catch (error) { setExportError(error.message) }
    finally { setExporting(false) }
  }
  return <section aria-label="WBS 일정 캘린더">
    <div className="calendar-controls"><div className="calendar-period">
    <label>보기 방법 <select aria-label="보기 방법" value={scale} onChange={e=>setScale(e.target.value)}><option value="year">연간</option><option value="month">월간</option><option value="auto">자동</option></select></label>
    {scale==='auto' && <span>{auto ? dates[0]+' ~ '+dates.at(-1) : '표시할 일정이 없습니다.'}</span>}
    {scale==='month' && <label>조회 월 <input type="month" value={month} onChange={e=>{if(e.target.value)setMonth(e.target.value)}}/></label>}
    {scale==='year' &&
    <form className="calendar-toolbar" onSubmit={e => { e.preventDefault(); apply(Number(draft[0]), Number(draft[1])) }}>
      <input aria-label="시작 연도" type="number" min="1" max="9999" required value={draft[0]} onChange={e => setDraft([e.target.value, draft[1]])} />
      <span aria-hidden="true">–</span><input aria-label="종료 연도" type="number" min={Number(draft[0]) || 1} max="9999" required value={draft[1]} onChange={e => setDraft([draft[0], e.target.value])} />
      <button className="button secondary">기간 적용</button>
      <button type="button" className="date-link" onClick={() => apply(thisYear, thisYear)}>올해</button>
    </form>}</div>{options}<button className="button secondary" disabled={exporting || !rows.length} onClick={exportPng}>PNG 다운로드</button></div>
    {exportError && <p role="alert">{exportError}</p>}
    <div ref={scroll} onScroll={measure} className="calendar-scroll" role="region" aria-label={monthly ? '일별 일정표' : '월별 일정표'} tabIndex={0}>
      <div className="calendar-content" style={{ '--years': monthly||auto?1:yearCount, '--divisions':auto?Math.min(5,end-start):monthly?days:yearCount*12 }}>
        <div className="cal-row"><strong className="cal-label cal-head">태스크</strong>
          <div className="cal-years">{auto ? <div className="auto-ticks" style={{gridTemplateColumns:'repeat('+Math.min(5,end-start)+',1fr)'}}>
            {Array.from({length:Math.min(5,end-start)},(_,i)=><span key={i}>{new Date((start+Math.floor(i*(end-start)/Math.min(5,end-start)))*86400000).toISOString().slice(0,10)}</span>)}
          </div> : monthly ? <div><strong>{yearNumber}년 {monthNumber}월</strong>
            <div className="cal-months" style={{gridTemplateColumns:'repeat('+days+',1fr)'}}>{Array.from({length:days},(_,i)=><span key={i}>{i+1}</span>)}</div></div> : years.map(year => (
              <React.Fragment key={year}>
                <strong style={{gridColumn: year - first + 1, gridRow: 1}}>{year}년</strong>
                <div className="cal-months" style={{gridColumn: year - first + 1, gridRow: 2}}>
                  {months.map(m => <span key={m}>{m}월</span>)}
                </div>
              </React.Fragment>
            ))}</div>
        </div>
        {!rows.length && <p className="muted calendar-empty">표시할 태스크가 없습니다. 조회 범위나 완료·반려 포함 설정을 확인하세요.</p>}
        {rows.map(task => {
          const position = info.positions.get(task.id)
          return <div className="cal-row" key={task.id} data-overdue={task.overdue} {...orderProps(task,rows,move)} style={rowColors(position.depth,groupHues?.get(position.root))}>
            <div className="cal-label" style={{ paddingLeft: 'min(' + (.55 + position.depth * 1.15) + 'rem, 65%)' }}>
              {move && <GripVertical className="order-grip" size={15} aria-hidden="true" />}
              {task.is_leaf ? <span className="cal-branch-slot" aria-hidden="true" /> : <button className="icon-button cal-branch-slot" aria-label={task.title + (collapsed.has(task.id) ? ' 펼치기' : ' 접기')} aria-expanded={!collapsed.has(task.id)} onClick={() => toggle(task.id)}>
                {collapsed.has(task.id) ? <ChevronRight size={16} /> : <ChevronDown size={16} />}
              </button>}
              <button className="cal-title" title={task.title + ' · ' + (task.overdue ? '마감 지연 · ' : '') + task.progress + '%'} onClick={() => openTask(task.id)}>
                <small>{position.number}</small>{task.overdue && <ClockAlert className="due-icon" size={13} role="img" aria-label="마감 지연" />}{task.title}
              </button>
            </div>
            <div className="cal-track"><CalendarBar position={auto ? dayPosition : monthPosition} task={task} start={start} end={end} open={() => openTask(task.id)} /></div>
          </div>
        })}
      </div>
    </div>
  </section>
}
