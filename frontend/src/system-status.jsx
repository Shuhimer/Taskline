import React, { useEffect, useState } from 'react'
import { api } from './api'
import { t } from './i18n'
import { Dialog } from './ui'

const JOB_LABELS = {
  cleanup: t('Housekeeping', '정리 작업', '定期クリーンアップ'), deadline_reminders: t('Deadline reminders', '마감 알림', '期限リマインダー'),
  notification_delivery: t('External notification delivery', '외부 알림 전달', '外部通知の配信'), recurring_scheduler: t('Recurring tasks', '반복 작업', '繰り返しタスク'),
  document_worker: t('Document processing worker', '문서 처리 작업자', 'ドキュメント処理ワーカー'), overview_generation: t('Project overview generation', '프로젝트 개요 생성', 'プロジェクト概要の生成'),
}

function age(seconds) {
  if (seconds === null) return t('not reported yet', '아직 보고 없음', 'まだ報告なし')
  if (seconds < 90) return t(`${seconds} s ago`, `${seconds}초 전`, `${seconds}秒前`)
  if (seconds < 5400) return t(`${Math.round(seconds / 60)} min ago`, `${Math.round(seconds / 60)}분 전`, `${Math.round(seconds / 60)}分前`)
  return t(`${Math.round(seconds / 3600)} h ago`, `${Math.round(seconds / 3600)}시간 전`, `${Math.round(seconds / 3600)}時間前`)
}

export function SystemStatusDialog({ close }) {
  const [state, setState] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => { api('/admin/system').then(setState).catch(failure => setError(failure.message)) }, [])
  return <Dialog title={t('System status', '시스템 상태', 'システム状態')} close={close}>
    <div className="system-status">
      {error && <p role="alert" className="error">{error}</p>}
      {!state && !error && <p role="status" className="muted">{t('Loading…', '불러오는 중…', '読み込み中…')}</p>}
      {state && <>
        <table>
          <thead><tr><th scope="col">{t('Background job', '백그라운드 작업', 'バックグラウンドジョブ')}</th><th scope="col">{t('Status', '상태', '状態')}</th><th scope="col">{t('Last success', '마지막 성공', '最終成功')}</th></tr></thead>
          <tbody>{Object.entries(state.jobs).map(([name, job]) => <tr key={name}>
            <th scope="row">{JOB_LABELS[name] || name}</th>
            <td><strong className={job.ok ? 'status-ok' : job.critical === false ? 'status-warn' : 'status-bad'}>{job.ok ? t('OK', '정상', '正常') : t('Overdue', '지연', '遅延')}</strong>{!job.ok && job.critical === false && <small className="muted"> · {t('does not affect sign-in or tasks', '로그인·작업에는 영향 없음', 'サインインとタスクには影響しません')}</small>}</td>
            <td>{age(job.age_seconds)}{job.last_error && <small className="muted"> · {t('last error: ', '마지막 오류: ', '直近のエラー: ')}{job.last_error}</small>}</td>
          </tr>)}</tbody>
        </table>
        <ul>
          <li>{t('Pending external notifications: ', '대기 중인 외부 알림: ', '配信待ちの外部通知: ')}{state.deliveries.pending}</li>
          <li>{t('Failed external notifications (24 h): ', '실패한 외부 알림 (24시간): ', '失敗した外部通知（24時間）: ')}{state.deliveries.failed_24h}</li>
          <li>{t('Recurring rules with an error: ', '오류가 있는 반복 규칙: ', 'エラーのある繰り返しルール: ')}{state.recurring_rules_with_errors}</li>
        </ul>
      </>}
    </div>
  </Dialog>
}
