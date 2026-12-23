import { isGroup } from './task-kind'
import React, { useState } from 'react'
import { api } from './api'
import { t } from './i18n'
import { Dialog } from './ui'

// Bulk edit of the selected tasks. The server applies the change to all of them or to none.
export function BulkDialog({ path, taskIds, tasksById, members, tags, isManager, close, done }) {
  const hasGroups = taskIds.some(id => isGroup(tasksById.get(id)))
  const actions = [
    ['claim', t('Start working (claim)', '작업 시작 (가져오기)', '作業を開始（担当する）')],
    ['release', t('Release back to the queue', '대기열로 되돌리기', '待機に戻す')],
    ['complete', t('Mark as done', '완료 처리', '完了にする')],
    ['reject', t('Reject', '반려', '却下')],
    ['reopen', t('Reopen', '다시 열기', '再オープン')],
    ...(isManager ? [['assign', t('Assign to…', '담당자 지정…', '担当者を指定…')]] : []),
    ...(tags.length ? [['tag', t('Add tag…', '태그 추가…', 'タグを追加…')], ['untag', t('Remove tag…', '태그 제거…', 'タグを外す…')]] : []),
    ['due_date', t('Set due date…', '마감일 설정…', '期限を設定…')],
  ].filter(([id]) => !hasGroups || id === 'tag' || id === 'untag')
  const [choice, setAction] = useState('')
  const action = actions.some(([id]) => id === choice) ? choice : actions[0]?.[0]
  const [userId, setUserId] = useState('')
  const [tagId, setTagId] = useState('')
  const [dueDate, setDueDate] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [failures, setFailures] = useState([])

  async function apply(event) {
    event.preventDefault()
    if (!action) return
    setBusy(true); setError(''); setFailures([])
    const body = { task_ids: taskIds, action }
    if (action === 'assign') body.user_id = Number(userId)
    if (action === 'tag' || action === 'untag') body.tag_id = Number(tagId)
    if (action === 'due_date') body.due_date = dueDate || null
    try {
      const result = await api(path + '/tasks/bulk', { method: 'POST', body })
      await done(result.changed)
    } catch (failure) {
      setError(failure.message)
      if (failure.failures) setFailures(failure.failures)
    } finally { setBusy(false) }
  }

  return <Dialog title={t('Bulk edit', '일괄 편집', '一括編集')} close={() => { if (!busy) close() }}>
    <form className="form" onSubmit={apply}>
      <p className="muted">{t(`Applies to ${taskIds.length} selected tasks. If any task cannot be changed, none are changed.`, `선택한 태스크 ${taskIds.length}개에 적용합니다. 하나라도 변경할 수 없으면 아무것도 변경되지 않습니다.`, `選択した${taskIds.length}件に適用します。1件でも変更できない場合は、何も変更されません。`)}</p>
      {hasGroups && <p>{!tags.length
        ? t('To edit groups in bulk, create project tags first.', '그룹을 일괄 편집하려면 먼저 프로젝트 태그를 만드세요.', 'グループの一括編集にはプロジェクトタグを作成してください。')
        : t('Selections with groups can only change tags.', '그룹을 포함한 선택에서는 태그만 변경할 수 있습니다.', 'グループを含む場合はタグのみ変更できます。')}</p>}
      {action && <label>{t('Action', '작업', '操作')}
        <select value={action} onChange={event => setAction(event.target.value)}>{actions.map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select>
      </label>}
      {action === 'assign' && <label>{t('Member', '멤버', 'メンバー')}
        <select required value={userId} onChange={event => setUserId(event.target.value)}><option value="">{t('Select…', '선택…', '選択…')}</option>
          {members.filter(member => member.role !== 'requester' && member.role !== 'viewer').map(member => <option key={member.id} value={member.id}>{member.name}</option>)}</select>
      </label>}
      {(action === 'tag' || action === 'untag') && <label>{t('Tag', '태그', 'タグ')}
        <select required value={tagId} onChange={event => setTagId(event.target.value)}><option value="">{t('Select…', '선택…', '選択…')}</option>
          {tags.map(tag => <option key={tag.id} value={tag.id}>{tag.name}</option>)}</select>
      </label>}
      {action === 'due_date' && <label>{t('Due date (blank clears it)', '마감일 (비우면 삭제)', '期限（空欄で解除）')}
        <input type="date" value={dueDate} onChange={event => setDueDate(event.target.value)} /></label>}
      {error && <div role="alert" className="error"><p>{error}</p>
        {failures.length > 0 && <ul>{failures.slice(0, 10).map(item => <li key={item.task_id}>{tasksById.get(item.task_id)?.title || '#' + item.task_id}: {item.reason}</li>)}
          {failures.length > 10 && <li>{t(`and ${failures.length - 10} more`, `외 ${failures.length - 10}개`, `ほか${failures.length - 10}件`)}</li>}</ul>}</div>}
      <div className="form-actions">
        <button type="button" className="button secondary" disabled={busy} onClick={close}>{t('Cancel', '취소', 'キャンセル')}</button>
        <button className="button primary" disabled={busy || !action}>{t('Apply', '적용', '適用')}</button>
      </div>
    </form>
  </Dialog>
}
