import React, { useEffect, useRef } from 'react'
import { t } from './i18n'
import { Dialog } from './ui'

export const SHORTCUTS = [
  ['/', t('Search tasks', '태스크 검색', 'タスクを検索')],
  ['n', t('New task', '새 태스크', '新規タスク')],
  ['g b', t('Go to Kanban board', '칸반 보드로 이동', 'カンバンへ移動')],
  ['g l', t('Go to All tasks', '전체 태스크로 이동', 'すべてのタスクへ移動')],
  ['g t', t('Go to Task tree', '태스크 트리로 이동', 'タスクツリーへ移動')],
  ['g w', t('Go to Gantt chart (WBS)', '간트 차트(WBS)로 이동', 'ガントチャート（WBS）へ移動')],
  ['?', t('Show this list', '이 목록 보기', 'この一覧を表示')],
]

function typing(target) {
  return target instanceof HTMLElement && (target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName))
}

// Single-key shortcuts; they never fire while typing, with modifier keys, or while a dialog is open.
export function useShortcuts({ enabled, search, newTask, goTo, help }) {
  const latest = useRef({})
  latest.current = { enabled, search, newTask, goTo, help }
  useEffect(() => {
    let chord = 0
    function onKey(event) {
      const handlers = latest.current
      if (!handlers.enabled || event.ctrlKey || event.metaKey || event.altKey || typing(event.target) || document.querySelector('dialog[open]')) return
      const now = Date.now()
      if (chord && now - chord < 1200) {
        chord = 0
        const target = { b: 'board', l: 'tasks', t: 'tree', w: 'wbs' }[event.key]
        if (target) { event.preventDefault(); handlers.goTo(target) }
        return
      }
      if (event.key === 'g') { chord = now; return }
      if (event.key === '/') { event.preventDefault(); handlers.search() }
      else if (event.key === 'n') { event.preventDefault(); handlers.newTask() }
      else if (event.key === '?') { event.preventDefault(); handlers.help() }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [])
}

export function ShortcutHelp({ close }) {
  return <Dialog title={t('Keyboard shortcuts', '키보드 단축키', 'キーボードショートカット')} close={close}>
    <dl className="shortcut-list">{SHORTCUTS.map(([keys, label]) => <React.Fragment key={keys}>
      <dt>{keys.split(' ').map((key, index) => <React.Fragment key={index}>{index > 0 && ' '}<kbd>{key}</kbd></React.Fragment>)}</dt><dd>{label}</dd></React.Fragment>)}</dl>
  </Dialog>
}
