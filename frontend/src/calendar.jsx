import React, { useEffect, useRef, useState } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'

const months = Array.from({ length: 12 }, (_, i) => i + 1)
const thisYear = new Date().getFullYear()

// Equal-width months, with dates positioned according to the actual length of each month.
function monthPosition(value, exclusiveEnd = false) {
  const [year, month, day] = value.split('-').map(Number)
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0)
  const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
  return year * 12 + month - 1 + (day - 1 + Number(exclusiveEnd)) / days[month - 1]
}

function CalendarBar({ task, start, end, open }) {
  const first = task.planned_start || task.due_date
  const last = task.due_date || task.planned_start
  if (!first) return <small className="cal-note">일정 미정</small>
  const left = Math.max(start, monthPosition(first))
  const right = Math.min(end, monthPosition(last, true))
  if (left >= right) return <small className="cal-note">조회 기간 밖</small>
  const label = [task.planned_start && '시작 ' + task.planned_start, task.due_date && '마감 ' + task.due_date].filter(Boolean).join(' · ')
  return <button className={'cal-bar ' + task.status} aria-label={task.title + ' · ' + label} title={label} onClick={open}
    style={{ left: (left - start) / (end - start) * 100 + '%', width: (right - left) / (end - start) * 100 + '%' }} />
}

export function WbsCalendar({ modes, rows, info, collapsed, toggle, openTask }) {
  const [range, setRange] = useState([thisYear, thisYear])
  const [draft, setDraft] = useState(range.map(String))
  const [first, last] = range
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
  }, [first, last])
  const startIndex = Math.min(yearCount - 1, visible[0])
  const years = Array.from({ length: Math.min(yearCount, visible[1]) - startIndex }, (_, i) => first + startIndex + i)
  function apply(firstYear, lastYear) {
    setRange([firstYear, lastYear])
    setDraft([String(firstYear), String(lastYear)])
  }
  return <section aria-label="WBS 연간 캘린더">
    <div className="calendar-controls">{modes}
    <form className="calendar-toolbar" onSubmit={e => { e.preventDefault(); apply(Number(draft[0]), Number(draft[1])) }}>
      <label>시작 연도<input type="number" min="1" max="9999" required value={draft[0]} onChange={e => setDraft([e.target.value, draft[1]])} /></label>
      <label>종료 연도<input type="number" min={Number(draft[0]) || 1} max="9999" required value={draft[1]} onChange={e => setDraft([draft[0], e.target.value])} /></label>
      <button className="button secondary">기간 적용</button>
      <button type="button" className="date-link" onClick={() => apply(thisYear, thisYear)}>올해</button>
    </form></div>
    <div ref={scroll} onScroll={measure} className="calendar-scroll" role="region" aria-label="월별 일정표" tabIndex={0}>
      <div className="calendar-content" style={{ '--years': yearCount }}>
        <div className="cal-row"><strong className="cal-label cal-head">태스크</strong>
          <div className="cal-years">{years.map(year => <div key={year} style={{ gridColumn: year - first + 1 }}><strong>{year}년</strong><div className="cal-months">{months.map(m => <span key={m}>{m}월</span>)}</div></div>)}</div>
        </div>
        {rows.map(task => {
          const position = info.positions.get(task.id)
          return <div className="cal-row" key={task.id}>
            <div className="cal-label" style={{ paddingLeft: .55 + Math.min(position.depth, 5) * .5 + 'rem' }}>
              {!task.is_leaf && <button className="icon-button" aria-label={task.title + (collapsed.has(task.id) ? ' 펼치기' : ' 접기')} aria-expanded={!collapsed.has(task.id)} onClick={() => toggle(task.id)}>
                {collapsed.has(task.id) ? <ChevronRight size={16} /> : <ChevronDown size={16} />}
              </button>}
              <button className="cal-title" onClick={() => openTask(task.id)}><small>{position.number} · {task.progress}%</small>{task.title}</button>
            </div>
            <div className="cal-track"><CalendarBar task={task} start={first * 12} end={(last + 1) * 12} open={() => openTask(task.id)} /></div>
          </div>
        })}
      </div>
    </div>
  </section>
}
