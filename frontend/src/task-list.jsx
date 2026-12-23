import { isGroup, isWorkLeaf } from './task-kind'
import { t } from './i18n'
import './task-list-layout.css'
import { useState, useRef, useLayoutEffect, useEffect } from 'react'
import { textMatcher } from './search'
import { useTaskScreenDetails } from './task-screen'
import { Search, ClipboardList, Plus } from 'lucide-react'
import { Badges } from './insights'
import { GroupIcon, Avatar, Empty, TaskStatus, isClosed, statuses, taskCode } from './ui'

export function TaskListTags({ task, tagNames, selectedTags, setTagIds }) {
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

export function TaskList({ user, onScreenDetails, tasks, tags, selectedTags, setTagIds, clearTags, byId, filter, setFilter, leafOnly, setLeafOnly, openTask, newTask, onAction, busyId, onTransfer, transferRevision, onBulk }) {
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
  const [selected, setSelected] = useState([])
  useEffect(() => { setSelected([]) }, [transferRevision])
  useEffect(() => { setSelected(ids => ids.every(id => byId.has(id)) ? ids : ids.filter(id => byId.has(id))) }, [tasks])
  const matchesText = textMatcher(search)
  const tagNames = new Map(tags.map(tag => [tag.id, tag.name]))
  const matches = tasks.filter((task) => (!leafOnly || isWorkLeaf(task))
    && (filter === 'all' || (filter ? task.status === filter : !isClosed(task)))
    && matchesText(task.title, task.description, task.assignee_name, taskCode(task.id), byId.get(task.parent_id)?.title))
    .sort((a, b) => b.id - a.id)
  useTaskScreenDetails(onScreenDetails, { view: 'tasks', search: search.slice(0, 500) }, matches,
    { selectedIds: selected.filter(id => byId.has(id)) })

  const groupCount = matches.filter(isGroup).length
  const showActions = onAction && matches.some(task => isWorkLeaf(task) && isClosed(task))
  const visibleIds = new Set(matches.map(task => task.id))
  const hiddenSelection = selected.filter(id => !visibleIds.has(id)).length

  return <>
    <div className="view-heading">
      <div><h2>{t("All tasks")}</h2><p>{t("Search and view parent and leaf tasks.")}</p></div>
      <label className="search"><Search size={17} /><input type="search" aria-label={t("Search all tasks")} placeholder={t("Search tasks")} value={search} onChange={(event) => setSearch(event.target.value)} /></label>
    </div>
    <div className="task-list-controls">
      {onBulk && <button className="button secondary" disabled={!selected.length} onClick={() => onBulk(selected)}>{t('Bulk edit', '일괄 편집', '一括編集')} ({selected.length})</button>}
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
      <div className="inline-filters"><span role="status" className="result-count">{matches.length - groupCount}{t(" tasks", "개 태스크", "件のタスク")}{groupCount > 0 && t(` · Groups ${groupCount}`, ` · 그룹 ${groupCount}개`, ` · グループ ${groupCount}件`)}</span><label className="leaf-filter"><input type="checkbox" checked={leafOnly} onChange={(event) => setLeafOnly(event.target.checked)} />{t("Leaf tasks only")}</label></div>
    </div>
    {matches.length ? <div className="table-card task-list-card" role="region" aria-label={t("All tasks")} tabIndex={0}>
      <table className="task-list-table">
        <thead><tr><th scope="col">{t("Task")}</th><th scope="col">{t("Status")}</th><th scope="col">{t("Assignee")}</th><th scope="col">{t("Parent task")}</th><th scope="col">{t("Tags")}</th>{showActions && <th scope="col">{t("Manage", "관리", "管理")}</th>}</tr></thead>
        <tbody>{matches.map((task) => (
          <tr key={task.id} data-overdue={task.overdue}>
            <td><div className="task-list-name">{onTransfer && <label><input type="checkbox" aria-label={t('Select task: ', '태스크 선택: ', 'タスクを選択: ') + task.title} checked={selected.includes(task.id)} onChange={e => { const checked = e.target.checked; setSelected(ids => checked ? [...ids, task.id] : ids.filter(id => id !== task.id)) }} /></label>}<span className="task-code">{taskCode(task.id)}</span>
              <GroupIcon task={task}/><button className="card-title" title={task.title} ref={node => { if (node) taskButtons.current.set(task.id,node); else taskButtons.current.delete(task.id) }} onClick={() => openTask(task.id)}>{task.title}</button><Badges task={task} /></div></td>
            <td><TaskStatus task={task} status={task.status} /></td>
            <td>{task.assignee_name ? <div className="assignee"><Avatar name={task.assignee_name} id={task.assignee_id} /><span className="task-list-cell-text" title={task.assignee_name}>{task.assignee_name}</span></div> : isWorkLeaf(task) ? t("Unassigned") : '—'}</td>
            <td><span className="task-list-cell-text" title={byId.get(task.parent_id)?.title || t("None")}>{byId.get(task.parent_id)?.title || t("None")}</span></td>
            <td><TaskListTags task={task} tagNames={tagNames} selectedTags={selectedTags} setTagIds={setTagIds} /></td>
            {showActions && <td>{isWorkLeaf(task) && isClosed(task) && <button className="date-link" aria-label={t("Return to queue") + ' · ' + task.title} ref={node => { if (node) reopenButtons.current.set(task.id,node); else reopenButtons.current.delete(task.id) }} disabled={busyId !== null} onClick={event => {
              const candidates = matches.filter(row => isWorkLeaf(row) && isClosed(row))
              const index = candidates.findIndex(row => row.id === task.id)
              reopenControl.current = {button:event.currentTarget, hadFocus:document.activeElement === event.currentTarget, taskId:task.id,
                nextIds:[...candidates.slice(index + 1), ...candidates.slice(0,index).reverse()].map(row => row.id)}
              onAction(task.id, 'reopen')
            }}>{t("Return to queue")}</button>}</td>}
          </tr>
        ))}</tbody>
      </table>
    </div> : byId.size ? <Empty icon={ClipboardList} title={t("No tasks match the filters.")} text={t("Try another search or status.")}
      action={<button className="button secondary" onClick={() => { setSearch(''); setFilter(''); setLeafOnly(false); clearTags() }}>{t("Clear filters")}</button>} /> :
      <Empty icon={ClipboardList} title={t("No tasks yet.")} text={t("Add your first task to see its status and assignee here.")}
        action={user.viewer ? null : <button className="button primary" onClick={() => newTask(null)}><Plus size={16} />{t("Add first task")}</button>} />}
  </>
}
