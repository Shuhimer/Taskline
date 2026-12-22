import React, { useEffect, useState } from 'react'
import { RefreshCw } from 'lucide-react'
import './system-status.css'
import { api } from './api'
import { locale, t } from './i18n'
import { Dialog } from './ui'

const JOB_LABELS = {
  cleanup: t('Housekeeping', '정리 작업', '定期クリーンアップ'), deadline_reminders: t('Deadline reminders', '마감 알림', '期限リマインダー'),
  notification_delivery: t('External notification delivery', '외부 알림 전달', '外部通知の配信'), recurring_scheduler: t('Recurring tasks', '반복 작업', '繰り返しタスク'),
  backup: t('Daily backup', '매일 백업', '毎日のバックアップ'), document_worker: t('Document processing worker', '문서 처리 작업자', 'ドキュメント処理ワーカー'), overview_generation: t('Project overview generation', '프로젝트 개요 생성', 'プロジェクト概要の生成'),
}

function age(seconds) {
  if (seconds === null) return t('not reported yet', '아직 보고 없음', 'まだ報告なし')
  if (seconds < 90) return t(`${seconds} s ago`, `${seconds}초 전`, `${seconds}秒前`)
  if (seconds < 5400) return t(`${Math.round(seconds / 60)} min ago`, `${Math.round(seconds / 60)}분 전`, `${Math.round(seconds / 60)}分前`)
  return t(`${Math.round(seconds / 3600)} h ago`, `${Math.round(seconds / 3600)}시간 전`, `${Math.round(seconds / 3600)}時間前`)
}

function DocumentQueues({ queues }) {
  if (!queues?.indexing || !queues?.overviews) return null
  const labels = {
    indexing: t('Document indexing', '문서 색인', '文書のインデックス登録'),
    overviews: t('Project overviews', '프로젝트 개요', 'プロジェクト概要'),
    semantic: t('Semantic search indexing', '의미 검색 색인', '意味検索のインデックス登録'),
  }
  return <table className="document-queues">
    <caption>{t('Current jobs in active projects', '활성 프로젝트의 현재 작업', '有効なプロジェクトの現在のジョブ')}</caption>
    <thead><tr>
      <th scope="col">{t('Queue', '작업', 'キュー')}</th>
      <th scope="col">{t('Pending', '대기', '待機中')}</th>
      <th scope="col">{t('Running', '처리 중', '実行中')}</th>
      <th scope="col">{t('Failed', '실패', '失敗')}</th>
      <th scope="col">{t('Last success', '최근 성공', '最終成功')}</th>
    </tr></thead>
    <tbody>{Object.entries(labels).filter(([key]) => queues[key]).map(([key, label]) => {
      const job = queues[key]
      return <tr key={key}>
        <th scope="row">{label}{key === 'semantic' && job.failed > 0 && <small className="muted">{t('Auto-retry', '자동 재시도', '自動再試行')}</small>}</th>
        <td>{job.pending}</td><td>{job.running}</td>
        <td>{job.failed ? <strong className="status-bad">{job.failed}</strong> : 0}</td>
        <td>{job.last_success_at ? <time dateTime={job.last_success_at}>{new Date(job.last_success_at).toLocaleString(locale, {dateStyle: 'short', timeStyle: 'short'})}</time> : '—'}</td>
      </tr>
    })}</tbody>
  </table>
}

export function SystemStatusDialog({ close }) {
  const [state, setState] = useState(null)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const [loading, setLoading] = useState(true)
  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setError('')
    api('/admin/system', { signal: controller.signal }).then(data => {
      if (!controller.signal.aborted) setState(data)
    }).catch(failure => {
      if (controller.signal.aborted) return
      setState(null)
      setError(failure.message)
    }).finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [revision])
  const refresh = <button type="button" className="button secondary" disabled={loading} onClick={() => setRevision(n => n + 1)}>
    <RefreshCw size={16} aria-hidden="true" />{t('Refresh', '새로고침', '更新')}
  </button>
  return <Dialog title={t('System status', '시스템 상태', 'システム状態')} close={close} headerAction={refresh}>
    <div className="system-status" aria-busy={loading} role="region" tabIndex={0}
      aria-label={t('Service diagnostics', '서비스 진단', 'サービス診断')}>
      {error && <p role="alert" className="error">{error}</p>}
      {!state && !error && <p role="status" className="muted">{t('Loading…', '불러오는 중…', '読み込み中…')}</p>}
      {state && <>
        <dl className="system-metrics">
          <div>
            <dt>{t('Pending external notifications', '대기 중인 외부 알림', '配信待ちの外部通知')}</dt>
            <dd>{state.deliveries.pending}</dd>
          </div>
          <div>
            <dt>{t('Failed external notifications (24 h)', '실패한 외부 알림 (24시간)', '失敗した外部通知（24時間）')}</dt>
            <dd className={state.deliveries.failed_24h ? 'status-bad' : undefined}>{state.deliveries.failed_24h}</dd>
          </div>
          <div>
            <dt>{t('Recurring rules with an error', '오류가 있는 반복 규칙', 'エラーのある繰り返しルール')}</dt>
            <dd className={state.recurring_rules_with_errors ? 'status-bad' : undefined}>{state.recurring_rules_with_errors}</dd>
          </div>
        </dl>
        <DocumentQueues queues={state.document_queues} />
        <table className="system-jobs">
          <caption>{t('Background jobs', '백그라운드 작업', 'バックグラウンドジョブ')}</caption>
          <thead><tr>
            <th scope="col">{t('Job', '작업', 'ジョブ')}</th>
            <th scope="col">{t('Status', '상태', '状態')}</th>
            <th scope="col">{t('Last check-in', '최근 정상 응답', '最終正常応答')}</th>
          </tr></thead>
          <tbody>{Object.entries(state.jobs).map(([name, job]) => {
            const starting = job.ok && job.age_seconds === null
            const optionalDelay = !job.ok && job.critical === false
            const tone = starting ? 'status-starting' : job.ok ? 'status-ok' : optionalDelay ? 'status-warn' : 'status-bad'
            return <tr key={name}>
              <th scope="row">{JOB_LABELS[name] || name}</th>
              <td>
                <strong className={tone}>
                  {starting ? t('Starting', '시작 중', '起動中') : job.ok ? t('OK', '정상', '正常') : t('Overdue', '지연', '遅延')}
                </strong>
                {optionalDelay && <small className="muted">{t('Does not affect sign-in or tasks', '로그인·작업에는 영향 없음', 'サインインとタスクには影響しません')}</small>}
              </td>
              <td>
                {age(job.age_seconds)}
                {job.last_error && <small className="muted">{t('Last error: ', '마지막 오류: ', '直近のエラー: ')}{job.last_error}</small>}
              </td>
            </tr>
          })}</tbody>
        </table>
      </>}
    </div>
  </Dialog>
}
