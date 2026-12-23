import { isGroup, progressLabel } from './task-kind'
import { GroupIcon } from './ui'
import React from 'react'
import { ClipboardList, Plus } from 'lucide-react'
import { useTaskScreenDetails } from './task-screen'
import { t } from './i18n'

const statusLabel = { todo: t('Received', '접수됨', '受付済み'), doing: t('In progress'), done: t('Done'), rejected: t('Rejected', '반려', '却下') }

// Requesters see only what they asked for: its state, who is working on it, and when it is due.
export function MyRequests({ onScreenDetails, tasks, openTask, newTask, canCreate }) {
  const roots = tasks.filter(task => !task.parent_id || !tasks.some(other => other.id === task.parent_id))
  const rows = tasks.filter(task => task.is_leaf || roots.includes(task))
  useTaskScreenDetails(onScreenDetails, { view: 'requests' }, rows)
  return <section className="my-requests" aria-label={t('My requests', '내 요청', '自分の依頼')}>
    <div className="my-requests-heading">
      <h2>{t('My requests', '내 요청', '自分の依頼')}</h2>
      {canCreate && <button type="button" className="button primary" onClick={() => newTask(null)}><Plus size={16} />{t('New request', '새 요청', '新しい依頼')}</button>}
    </div>
    {!rows.length ? <div className="empty"><ClipboardList size={26} /><h3>{t('You have not made any requests yet.', '아직 등록한 요청이 없습니다.', 'まだ依頼はありません。')}</h3></div> :
      <table className="my-requests-table">
        <thead><tr>
          <th scope="col">{t('Request', '요청', '依頼')}</th><th scope="col">{t('Status', '상태', '状態')}</th>
          <th scope="col">{t('Assignee', '담당자', '担当')}</th><th scope="col">{t('Due', '마감일', '期限')}</th><th scope="col">{t('Progress')}</th>
        </tr></thead>
        <tbody>{rows.map(task => <tr key={task.id}>
          <th scope="row"><button type="button" className="date-link" onClick={() => openTask(task.id)}><GroupIcon task={task} />{task.title}</button></th>
          <td><span className={'status-pill status-' + task.status}>{statusLabel[task.status] || task.status}</span></td>
          <td>{isGroup(task) ? '—' : task.assignee_name || t('Not assigned yet', '아직 배정 전', '未割り当て')}</td>
          <td>{task.due_date || '—'}</td>
          <td>{progressLabel(task)}</td>
        </tr>)}</tbody>
      </table>}
  </section>
}
