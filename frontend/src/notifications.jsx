import React, { useCallback, useEffect, useState } from 'react'
import { Bell } from 'lucide-react'
import { api } from './api'
import { t as tr } from './i18n'
import { ExternalNotificationSettings } from './lazy'

const POLL_MS = 60000

function describe(item) {
  const title = item.title ? '“' + item.title + '” ' : ''
  switch (item.kind) {
    case 'assigned': return title + tr('was assigned to you.', '작업이 나에게 배정되었습니다.', 'があなたに割り当てられました。')
    case 'comment': return title + tr('has a new comment: ', '작업에 새 댓글이 있습니다: ', 'に新しいコメントがあります: ') + item.body
    case 'mention': return title + tr('You were mentioned: ', '댓글에서 나를 언급했습니다: ', 'コメントであなたがメンションされました: ') + item.body
    case 'status_changed': return title + tr('moved to ', '작업 상태가 변경되었습니다: ', 'のステータスが変わりました: ') + ({ todo: tr('To do'), doing: tr('In progress'), done: tr('Done'), rejected: tr('Rejected', '반려', '却下') })[item.body] || item.body
    case 'request_created': return tr('New request: ', '새 요청: ', '新しい依頼: ') + (item.title || '')
    case 'overdue': return title + tr('is overdue (due ', '마감이 지났습니다 (마감일 ', 'は期限を過ぎています (期限 ') + item.body + ')'
    case 'due_soon': return title + tr('is due soon (', '마감이 임박했습니다 (', 'の期限が近づいています (') + item.body + ')'
    case 'agent_reply': return tr('The AI agent finished answering: ', 'AI 에이전트가 응답을 마쳤습니다: ', 'AI エージェントが回答を完了しました: ') + (item.title || '')
    case 'recurring_failed': return title + tr('recurring rule could not create its tasks.', '반복 규칙이 작업을 만들지 못했습니다.', '繰り返しルールがタスクを作成できませんでした。')
    default: return item.title || item.kind
  }
}

export function NotificationButton({ openLink, Dialog }) {
  const [unread, setUnread] = useState(0)
  const [items, setItems] = useState(null)
  const [open, setOpen] = useState(false)
  const [error, setError] = useState('')
  const [settings, setSettings] = useState(false)

  const refresh = useCallback(async (list = false) => {
    try {
      const result = await api('/notifications?limit=' + (list ? 50 : 1))
      setUnread(result.unread)
      if (list) setItems(result.items)
      setError('')
    } catch (failure) { if (list) setError(failure.message) }
  }, [])

  useEffect(() => {
    refresh()
    const timer = setInterval(() => { if (document.visibilityState === 'visible') refresh(open) }, POLL_MS)
    return () => clearInterval(timer)
  }, [refresh, open])

  async function markAll() {
    await api('/notifications/read', { method: 'POST', body: {} }).catch(() => {})
    refresh(true)
  }

  async function choose(item) {
    if (!item.read_at) await api('/notifications/read', { method: 'POST', body: { ids: [item.id] } }).catch(() => {})
    setOpen(false)
    refresh()
    if (item.project_id) openLink('/projects/' + item.project_id + (item.task_id ? '?task=' + item.task_id : ''))
  }

  return <>
    <button type="button" className="project-link notification-link" onClick={() => { setOpen(true); setSettings(false); refresh(true) }}>
      <Bell size={17} />{tr('Notifications', '알림', '通知')}{unread > 0 && <span className="notification-count" aria-label={unread + tr(' unread', '건 읽지 않음', '件未読')}>{unread > 99 ? '99+' : unread}</span>}
    </button>
    {open && <Dialog title={tr('Notifications', '알림', '通知')} close={() => setOpen(false)}>
      {settings ? <ExternalNotificationSettings back={() => setSettings(false)} /> : <div className="notification-panel">
        <div className="notification-actions"><button type="button" className="button secondary" onClick={() => setSettings(true)}>{tr('Delivery settings', '전달 설정', '配信設定')}</button><button type="button" className="button secondary" disabled={!unread} onClick={markAll}>{tr('Mark all as read', '모두 읽음으로 표시', 'すべて既読にする')}</button></div>
        {error && <p role="alert" className="error">{error}</p>}
        {!items && !error && <p role="status" className="muted">{tr('Loading…', '불러오는 중…', '読み込み中…')}</p>}
        {items && !items.length && <p className="muted">{tr('No notifications yet.', '아직 알림이 없습니다.', '通知はまだありません。')}</p>}
        <ul className="notification-list">
          {items?.map(item => <li key={item.id} className={item.read_at ? 'read' : 'unread'}>
            <button type="button" onClick={() => choose(item)}>
              <span>{describe(item)}</span>
              <small>{[item.project_name, item.actor_name, new Date(item.created_at).toLocaleString()].filter(Boolean).join(' · ')}</small>
            </button>
          </li>)}
        </ul>
      </div>}
    </Dialog>}
  </>
}
