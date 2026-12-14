import React, { useEffect, useState } from 'react'
import { api } from './api'
import { t } from './i18n'
import { commentDate } from './task-detail'
import { executionPageSize, executionQuery } from './account-utils'

export function ExecutionHistory({ isAdmin, onExpired }) {
  const [channel, setChannel] = useState('')
  const [allUsers, setAllUsers] = useState(false)
  const [offset, setOffset] = useState(0)
  const [rows, setRows] = useState([])
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let live = true
    const controller = new AbortController()
    setBusy(true); setError(''); setRows([])
    api('/agent/executions?' + executionQuery({ offset, channel, allUsers: isAdmin && allUsers }), { signal: controller.signal })
      .then(result => { if (live) setRows(result) })
      .catch(failure => { if (live) { if (failure.status === 401) onExpired(); else setError(failure.message) } })
      .finally(() => { if (live) setBusy(false) })
    return () => { live = false; controller.abort() }
  }, [offset, channel, allUsers, isAdmin, onExpired, attempt])
  return <section className="execution-history" aria-label={t('Execution history', '실행 이력', '実行履歴')}>
    <p className="muted">{t('Review agent and MCP tool executions from the last 30 days.', '최근 30일의 에이전트와 MCP 도구 실행 기록을 확인하세요.', '過去30日間のエージェントと MCP ツールの実行履歴を確認できます。')}</p>
    <div className="execution-filters"><label>{t('Channel', '경로', '経路')}<select value={channel} onChange={event => { setChannel(event.target.value); setOffset(0) }}>
      <option value="">{t('All channels', '전체 경로', 'すべての経路')}</option><option value="agent">{t('AI agent', 'AI 에이전트', 'AI エージェント')}</option><option value="mcp">MCP</option>
    </select></label>{isAdmin && <label className="execution-all-users"><input type="checkbox" checked={allUsers} onChange={event => { setAllUsers(event.target.checked); setOffset(0) }} />{t('All users', '모든 사용자', 'すべてのユーザー')}</label>}</div>
    {busy && <p role="status">{t('Loading execution history…', '실행 이력을 불러오는 중입니다…', '実行履歴を読み込み中…')}</p>}
    {error && <p className="error" role="alert">{error} <button type="button" className="date-link" onClick={() => setAttempt(value => value + 1)}>{t('Retry', '다시 시도', '再試行')}</button></p>}
    {!busy && !error && !rows.length && <p>{t('No executions found.', '실행 이력이 없습니다.', '実行履歴がありません。')}</p>}
    {!!rows.length && <ol className="execution-list">{rows.map(row => <li key={row.id}>
      <div><strong>{row.tool}</strong> <span className="execution-channel">{row.channel === 'agent' ? t('AI agent', 'AI 에이전트', 'AI エージェント') : row.channel === 'mcp' ? 'MCP' : row.channel}</span></div>
      <div className="muted">{commentDate.format(new Date(row.created_at))} · {row.actor_name} · {row.project_id != null ? t('Project', '프로젝트', 'プロジェクト') + ' #' + row.project_id : t('Workspace', '워크스페이스', 'ワークスペース')} · {t('Status', '상태', 'ステータス')} {row.status}</div>
    </li>)}</ol>}
    <div className="execution-pagination"><button type="button" className="button secondary" disabled={busy || offset === 0} onClick={() => setOffset(value => Math.max(0, value - executionPageSize))}>{t('Previous', '이전', '前へ')}</button><span>{t('Page', '페이지', 'ページ')} {Math.floor(offset / executionPageSize) + 1}</span><button type="button" className="button secondary" disabled={busy || rows.length < executionPageSize} onClick={() => setOffset(value => value + executionPageSize)}>{t('Next', '다음', '次へ')}</button></div>
  </section>
}
