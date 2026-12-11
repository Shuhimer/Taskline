import React, { useState } from 'react'
import { t } from './i18n'

const STORAGE = 'taskline.views.'
function load(projectId) {
  try { return JSON.parse(localStorage.getItem(STORAGE + projectId)) || [] } catch { return [] }
}

// Per-browser saved filter combinations for one project.
export function SavedViews({ projectId, current, apply }) {
  const [views, setViews] = useState(() => load(projectId))
  const [name, setName] = useState('')
  const [open, setOpen] = useState(false)
  const persist = next => { setViews(next); localStorage.setItem(STORAGE + projectId, JSON.stringify(next)) }
  const save = event => {
    event.preventDefault()
    const label = name.trim().slice(0, 40)
    if (!label) return
    persist([...views.filter(view => view.name !== label), { name: label, ...current }].slice(-20))
    setName('')
  }
  return <div className="saved-views">
    <button type="button" className="button secondary" aria-expanded={open} onClick={() => setOpen(!open)}>{t('Saved views', '저장된 보기', '保存したビュー')}{views.length ? ` (${views.length})` : ''}</button>
    {open && <div className="saved-views-panel">
      {views.length === 0 && <p className="muted">{t('No saved views yet.', '저장된 보기가 없습니다.', '保存したビューはありません。')}</p>}
      <ul>{views.map(view => <li key={view.name}>
        <button type="button" className="date-link" onClick={() => { apply(view); setOpen(false) }}>{view.name}</button>
        <button type="button" className="icon-button" aria-label={t('Delete view: ', '보기 삭제: ', 'ビューを削除: ') + view.name} onClick={() => persist(views.filter(item => item.name !== view.name))}>×</button>
      </li>)}</ul>
      <form onSubmit={save}>
        <input value={name} maxLength={40} onChange={event => setName(event.target.value)} aria-label={t('Name for the current view', '현재 보기 이름', '現在のビューの名前')} placeholder={t('Name this view', '이 보기 이름', 'このビューの名前')} />
        <button className="button primary">{t('Save current view', '현재 보기 저장', '現在のビューを保存')}</button>
      </form>
    </div>}
  </div>
}
