import React, { useEffect, useState } from 'react'
import { api } from './api'
import { t } from './i18n'

const KIND_LABELS = {
  assigned: t('Assigned to me', '나에게 배정', '自分への割り当て'), comment: t('Comments', '댓글', 'コメント'),
  mention: t('Mentions', '언급', 'メンション'), status_changed: t('Status changes', '상태 변경', 'ステータス変更'),
  request_created: t('New requests', '새 요청', '新しい依頼'), overdue: t('Overdue', '마감 지연', '期限超過'),
  due_soon: t('Due soon', '마감 임박', '期限が近い'), agent_reply: t('AI agent replies', 'AI 에이전트 응답', 'AI エージェントの回答'),
  recurring_failed: t('Recurring rule failures', '반복 규칙 실패', '繰り返しルールの失敗'),
}

function ChannelForm({ kind, title, channel, onChange, children }) {
  const [enabled, setEnabled] = useState(channel?.enabled ?? true)
  const [kinds, setKinds] = useState(channel?.kinds ?? [])
  const [target, setTarget] = useState('')
  const [message, setMessage] = useState(null)
  const [busy, setBusy] = useState(false)

  async function run(action) {
    setBusy(true); setMessage(null)
    try { await action() } catch (failure) { setMessage({ error: true, text: failure.message }) } finally { setBusy(false) }
  }
  const save = () => run(async () => {
    await api('/notification-channels/' + kind, { method: 'PUT', body: { target: target || null, enabled, kinds } })
    setTarget(''); setMessage({ text: t('Saved.') }); await onChange()
  })
  const remove = () => run(async () => {
    await api('/notification-channels/' + kind, { method: 'DELETE' })
    setMessage({ text: t('Removed.', '삭제했습니다.', '削除しました。') }); await onChange()
  })
  const test = () => run(async () => {
    const result = await api('/notification-channels/' + kind + '/test', { method: 'POST', body: {} })
    setMessage(result.ok ? { text: t('Test message sent.', '테스트 메시지를 보냈습니다.', 'テストメッセージを送信しました。') } : { error: true, text: result.error })
  })
  return <fieldset className="channel-form">
    <legend>{title}</legend>
    {children({ channel, target, setTarget })}
    <label className="check"><input type="checkbox" checked={enabled} onChange={event => setEnabled(event.target.checked)} />{t('Send notifications to this channel', '이 채널로 알림 보내기', 'このチャンネルに通知を送る')}</label>
    <fieldset className="channel-kinds"><legend>{t('Which notifications (none selected = all)', '보낼 알림 (선택하지 않으면 전체)', '送る通知（未選択ならすべて）')}</legend>
      {Object.entries(KIND_LABELS).map(([id, label]) => <label key={id} className="check"><input type="checkbox" checked={kinds.includes(id)}
        onChange={event => setKinds(event.target.checked ? [...kinds, id] : kinds.filter(item => item !== id))} />{label}</label>)}
    </fieldset>
    <div className="form-actions">
      {channel && <button type="button" className="button secondary" disabled={busy} onClick={remove}>{t('Remove', '삭제', '削除')}</button>}
      {channel && <button type="button" className="button secondary" disabled={busy} onClick={test}>{t('Send test', '테스트 보내기', 'テスト送信')}</button>}
      <button type="button" className="button primary" disabled={busy} onClick={save}>{t('Save')}</button>
    </div>
    {message && <p role={message.error ? 'alert' : 'status'} className={message.error ? 'error' : 'muted'}>{message.text}</p>}
  </fieldset>
}

export function ExternalNotificationSettings({ back }) {
  const [state, setState] = useState(null)
  const [error, setError] = useState('')
  const load = async () => { try { setState(await api('/notification-channels')) } catch (failure) { setError(failure.message) } }
  useEffect(() => { load() }, [])
  const find = kind => state?.channels.find(item => item.kind === kind)
  return <div className="notification-panel external-settings">
    <div className="notification-actions"><button type="button" className="button secondary" onClick={back}>{t('Back to notifications', '알림으로 돌아가기', '通知に戻る')}</button></div>
    <p className="muted">{t('Also receive these notifications outside Taskline. Messages contain only the task title and a link.', 'Taskline 밖에서도 알림을 받을 수 있습니다. 메시지에는 태스크 제목과 링크만 포함됩니다.', 'Taskline の外でも通知を受け取れます。メッセージにはタスク名とリンクだけが含まれます。')}</p>
    {error && <p role="alert" className="error">{error}</p>}
    {!state && !error && <p role="status" className="muted">{t('Loading…', '불러오는 중…', '読み込み中…')}</p>}
    {state && !state.available.webhook && !state.available.email && <p className="muted">{t('Your administrator has not enabled external notifications.', '관리자가 외부 알림을 켜지 않았습니다.', '管理者が外部通知を有効にしていません。')}</p>}
    {state?.available.webhook && <ChannelForm kind="webhook" title={t('Webhook (Slack compatible)', '웹훅 (Slack 호환)', 'Webhook（Slack 互換）')} channel={find('webhook')} onChange={load}>
      {({ channel, target, setTarget }) => <label>{t('Webhook address', '웹훅 주소', 'Webhook アドレス')}
        <input type="url" value={target} onChange={event => setTarget(event.target.value)} placeholder={channel ? channel.target : 'https://hooks.example.com/…'} autoComplete="off" />
        {channel && <small className="muted">{t('Saved: ', '저장됨: ', '保存済み: ')}{channel.target} {t('(leave blank to keep it)', '(비워 두면 유지됩니다)', '（空欄のままなら変更しません）')}</small>}</label>}
    </ChannelForm>}
    {state?.available.email && <ChannelForm kind="email" title={t('E-mail', '이메일', 'メール')} channel={find('email')} onChange={load}>
      {() => <p className="muted">{t('Sent to your account address.', '계정 이메일 주소로 보냅니다.', 'アカウントのメールアドレスに送信します。')}</p>}
    </ChannelForm>}
  </div>
}
