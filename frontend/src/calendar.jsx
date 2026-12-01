import { t, monthLabel } from './i18n.js'
import React, { useEffect, useRef, useState } from 'react'
import { downloadWbsPng } from './wbs-png'
import { orderProps } from './insights'
import { ChevronDown, ChevronRight, GripVertical, ClockAlert } from 'lucide-react'

const currentRange = year => [year+"-01", year+"-12"]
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
  const last = task.due_date || task.planned_start
  const first = task.planned_start && task.planned_start <= last ? task.planned_start : last
  if (!first) return <small className="cal-note">{t("Unscheduled")}</small>
  const left = Math.max(start, position(first))
  const right = Math.min(end, position(last, true))
  if (left >= right) return <small className="cal-note">{t("Outside the selected period")}</small>
  const label = [task.planned_start && t("Start ") + task.planned_start, task.due_date && t("Due ") + task.due_date].filter(Boolean).join(' · ')
  return <button className={'cal-bar ' + task.status} aria-label={task.title + ' · ' + label} title={label} onClick={open}
    style={{ left: (left - start) / (end - start) * 100 + '%', width: (right - left) / (end - start) * 100 + '%' }} />
}

export function WbsCalendar({ move, groupHues, options, rows, info, collapsed, toggle, openTask, scopeTaskId, onScreenDetails, screenCommand }) {
  const [range, setRange] = useState(() => currentRange(thisYear))
  const [draft, setDraft] = useState(range)
  const [scale,setScale] = useState('year')
  useEffect(() => {
    if (!screenCommand) return
    if (screenCommand.period_start && screenCommand.period_end) {
      const nextRange = [screenCommand.period_start, screenCommand.period_end]
      setScale('year')
      setRange(nextRange)
      setDraft(nextRange)
    } else if (screenCommand.period_mode) {
      setScale(screenCommand.period_mode)
    }
  }, [screenCommand])
  const dates = rows.flatMap(t=>[t.planned_start,t.due_date]).filter(Boolean).sort()
  const auto = scale==='auto' && dates.length>0
  const periodStart = scale === 'auto' ? (dates[0] ?? null) : range[0]
  const periodEnd = scale === 'auto' ? (dates.at(-1) ?? null) : range[1]
  useEffect(() => {
    onScreenDetails?.({ period_mode: scale, period_start: periodStart, period_end: periodEnd, scope_task_id: scopeTaskId })
  }, [onScreenDetails, scale, periodStart, periodEnd, scopeTaskId])
  const monthStart = monthPosition(range[0]+'-01')
  const monthEnd = monthPosition(range[1]+'-01')+1
  const start = auto ? dayPosition(dates[0]) : monthStart
  const end = auto ? dayPosition(dates.at(-1),true) : monthEnd
  const today = new Date().toISOString().slice(0,10)
  const todayValue = (auto ? dayPosition : monthPosition)(today)
  const todayRatio = todayValue >= start && todayValue < end ? (todayValue-start)/(end-start) : null
  const first = Math.floor(monthStart/12)
  const yearCount = Math.floor((monthEnd-1)/12)-first+1
  const scroll = useRef(null)
  const [visible, setVisible] = useState([0, 3])
  function measure() {
    const element = scroll.current
    const header = element?.querySelector('.cal-years')
    if (!header) return
    const width = header.clientWidth * 12 / (monthEnd-monthStart)
    setVisible([Math.max(0, Math.floor(element.scrollLeft / width + (monthStart%12)/12) - 1),
      Math.ceil((element.scrollLeft + element.clientWidth) / width + (monthStart%12)/12) + 1])
  }
  useEffect(() => {
    scroll.current.scrollLeft = 0
    const observer = new ResizeObserver(measure)
    observer.observe(scroll.current)
    return () => observer.disconnect()
  }, [monthStart, monthEnd, auto, start, end])
  const startIndex = Math.min(yearCount - 1, visible[0])
  const years = Array.from({ length: Math.min(yearCount, visible[1]) - startIndex }, (_, i) => first + startIndex + i)
  function apply(from, to) {
    setRange([from, to])
    setDraft([from, to])
  }
  const [exportError,setExportError] = useState('')
  const [exporting,setExporting] = useState(false)
  async function exportPng() {
    setExporting(true)
    setExportError('')
    const tickCount = Math.min(5,end-start)
    const ticks = auto ? Array.from({length:tickCount},(_,i) => new Date((start+Math.floor(i*(end-start)/tickCount))*86400000).toISOString().slice(0,10)) :
      []
    try {
      await downloadWbsPng(scroll.current, {
        period: auto ? dates[0]+'~'+dates.at(-1) : range.join('~'),
        monthCount: auto ? 0 : monthEnd-monthStart, monthStart, ticks, todayRatio,
      })
    } catch (error) { setExportError(error.message) }
    finally { setExporting(false) }
  }
  return <section className="wbs-calendar" aria-label={t("WBS calendar")}>
    <div className="calendar-controls"><div className="calendar-period">
    <label>{t("View ")}<select aria-label={t("View")} value={scale} onChange={e=>setScale(e.target.value)}><option value="year">{t("Annual")}</option><option value="auto">{t("Auto")}</option></select></label>
    {scale==='auto' && <span>{auto ? dates[0]+' ~ '+dates.at(-1) : t("No scheduled tasks.")}</span>}
    {scale==='year' &&
    <form className="calendar-toolbar" onSubmit={e => { e.preventDefault(); apply(...draft) }}>
      <input aria-label={t("Start month")} type="month" required min="0001-01" max="9999-12" value={draft[0]} onChange={e => setDraft([e.target.value, draft[1]])} />
      <span aria-hidden="true">–</span><input aria-label={t("End month")} type="month" required min={draft[0]} max="9999-12" value={draft[1]} onChange={e => setDraft([draft[0], e.target.value])} />
      <button className="button secondary">{t("Apply dates")}</button>
      <button type="button" className="date-link" onClick={() => apply(...currentRange(thisYear))}>{t("This year")}</button>
    </form>}</div>{options}<button className="button secondary" disabled={exporting || !rows.length} onClick={exportPng}>{t("Download PNG")}</button></div>
    {exportError && <p role="alert">{exportError}</p>}
    <div ref={scroll} onScroll={measure} className="calendar-scroll" role="region" aria-label={t("Schedule", "일정표", "日程表")} tabIndex={0}>
      <div className="calendar-content" style={{ '--today':todayRatio==null?undefined:todayRatio*100+'%', '--years': auto?1:(monthEnd-monthStart)/12, '--divisions':auto?Math.min(5,end-start):monthEnd-monthStart }}>
        <div className="cal-row"><strong className="cal-label cal-head">{t("Task")}</strong>
          <div className="cal-years">{auto ? <div className="auto-ticks" style={{gridTemplateColumns:'repeat('+Math.min(5,end-start)+',1fr)'}}>
            {Array.from({length:Math.min(5,end-start)},(_,i)=><span key={i}>{new Date((start+Math.floor(i*(end-start)/Math.min(5,end-start)))*86400000).toISOString().slice(0,10)}</span>)}
          </div> : years.map(year => {
            const from = Math.max(monthStart,year*12)
            const until = Math.min(monthEnd,(year+1)*12)
            const count = until-from
            return <div key={year} className="cal-year-group" style={{left:(from-monthStart)/(monthEnd-monthStart)*100+'%',width:count/(monthEnd-monthStart)*100+'%'}}>
              <strong>{year}{t('', '년', '年')}</strong><div className="cal-months" style={{gridTemplateColumns:'repeat('+count+',1fr)'}}>
                {Array.from({length:count},(_,i)=><span key={i}>{monthLabel(from%12+i+1)}</span>)}
              </div>
            </div>
          })}{todayRatio!=null && <span className="calendar-today-label" title={today}>{t("Today")}</span>}</div>
        </div>
        {!rows.length && <p className="muted calendar-empty">{t("No tasks to display. Check the scope or include completed and rejected tasks.")}</p>}
        {rows.map(task => {
          const position = info.positions.get(task.id)
          return <div className="cal-row" key={task.id} data-overdue={task.overdue} {...orderProps(task,rows,move)} style={rowColors(position.depth,groupHues?.get(position.root))}>
            <div className="cal-label" style={{ paddingLeft: 'min(' + (.55 + position.depth * 1.15) + 'rem, 65%)' }}>
              {move && <GripVertical className="order-grip" size={15} aria-hidden="true" />}
              {task.is_leaf ? <span className="cal-branch-slot" aria-hidden="true" /> : <button className="icon-button cal-branch-slot" aria-label={task.title + (collapsed.has(task.id) ? t(" · expand") : t(" · collapse"))} aria-expanded={!collapsed.has(task.id)} onClick={() => toggle(task.id)}>
                {collapsed.has(task.id) ? <ChevronRight size={16} /> : <ChevronDown size={16} />}
              </button>}
              <button className="cal-title" title={task.title + ' · ' + (task.overdue ? t("Overdue · ", "마감 지연 · ", "期限超過 · ") : '') + task.progress + '%'} onClick={() => openTask(task.id)}>
                <small>{position.number}</small>{task.overdue && <ClockAlert className="due-icon" size={13} role="img" aria-label={t("Overdue", "마감 지연", "期限超過")} />}{task.title}
              </button><span className="cal-percent" aria-label={t("Progress")}>{Math.round(task.progress)}%</span>
            </div>
            <div className="cal-track">{todayRatio!=null && <span className="calendar-today-line" aria-hidden="true"/>}<CalendarBar position={auto ? dayPosition : monthPosition} task={task} start={start} end={end} open={() => openTask(task.id)} /></div>
          </div>
        })}
      </div>
    </div>
  </section>
}
