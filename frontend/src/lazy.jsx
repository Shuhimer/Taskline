import React, { useEffect, useState } from 'react'
import { t } from './i18n'
import { Dialog } from './ui'


export const DescriptionView = React.lazy(() => import('./description').then(module => ({ default: module.Description })))

export function Description(props) { return <React.Suspense fallback={null}><DescriptionView {...props} /></React.Suspense> }

export const Assistant = React.lazy(() => import('./assistant').then(module => ({ default: module.Assistant })))

export const Roster = React.lazy(() => import('./roster').then(module => ({ default: module.Roster })))

export const WbsCalendar = React.lazy(() => import('./calendar').then(module => ({ default: module.WbsCalendar })))

export const Documents = React.lazy(() => import('./documents').then(module => ({ default: module.Documents })))

export const TaskDocuments = React.lazy(() => import('./task-documents').then(module => ({ default: module.TaskDocuments })))


function DeploymentNotice() {
  const [updated, setUpdated] = useState(false)
  useEffect(() => {
    const selector = 'script[type="module"][src^="/assets/"]'
    const current = document.querySelector(selector)?.getAttribute('src')
    if (!current) return
    const controller = new AbortController()
    fetch('/', { cache: 'no-store', signal: controller.signal })
      .then(response => response.ok ? response.text() : '')
      .then(html => {
        if (!html || controller.signal.aborted) return
        const next = new DOMParser().parseFromString(html, 'text/html').querySelector(selector)?.getAttribute('src')
        if (next && next !== current) setUpdated(true)
      })
      .catch(() => {}) // Offline clients can still close the panel or retry.
    return () => controller.abort()
  }, [])
  return updated && <p role="status">{t('A new version of Taskline is available.', '새 버전의 Taskline이 배포되었습니다.', 'Taskline の新しいバージョンが利用できます。')}</p>
}

// Keep import failures local. A deployment can remove an older tab's hashed assets.
function deferred(load, name, standalone = false) {
  let loaded = null
  function Deferred(props) {
    const [Component, setComponent] = useState(() => loaded)
    const [failed, setFailed] = useState(false)
    useEffect(() => {
      if (Component || failed) return
      let active = true
      load().then(module => {
        loaded = module[name]
        if (active) setComponent(() => loaded)
      }, () => { if (active) setFailed(true) })
      return () => { active = false }
    }, [Component, failed])

    if (Component) return <Component {...props} />
    const content = failed ? <>
      <p role="alert" className="error">{t('This screen could not load. Retry or save your work and reload the page.', '화면을 불러오지 못했습니다. 다시 시도하거나 작업을 저장한 뒤 페이지를 새로고침하세요.', '画面を読み込めませんでした。再試行するか、作業を保存してページを再読み込みしてください。')}</p>
      <DeploymentNotice />
      <div className="form-actions">
        <button type="button" className="button primary" onClick={() => setFailed(false)}>{t('Retry', '다시 시도', '再試行')}</button>
        <button type="button" className="button secondary" onClick={() => window.location.reload()}>{t('Reload page', '페이지 새로고침', 'ページを再読み込み')}</button>
        {props.back && <button type="button" className="button secondary" onClick={props.back}>{t('Back', '뒤로', '戻る')}</button>}
      </div>
    </> : <p role="status">{t('Loading…', '불러오는 중…', '読み込み中…')}</p>
    // Settings panels already have a parent dialog with its own close action.
    return standalone ? <Dialog title={failed ? t('Loading failed', '불러오기 실패', '読み込み失敗') : t('Loading…', '불러오는 중…', '読み込み中…')} close={props.close}>{content}</Dialog> : content
  }
  Deferred.displayName = name
  return Deferred
}

export const CreationSettings = deferred(() => import('./admin-settings'), 'CreationSettings')
export const MemberSettings = deferred(() => import('./member-settings'), 'MemberSettings')
export const ProjectLifecycle = deferred(() => import('./project-lifecycle'), 'ProjectLifecycle')
export const RecurringDialog = deferred(() => import('./recurring'), 'RecurringDialog', true)
export const BulkDialog = deferred(() => import('./bulk'), 'BulkDialog', true)
export const TokenDialog = deferred(() => import('./account'), 'TokenDialog', true)
export const TwoStepDialog = deferred(() => import('./two-step'), 'TwoStepDialog', true)
export const SystemStatusDialog = deferred(() => import('./system-status'), 'SystemStatusDialog', true)
export const ExternalNotificationSettings = deferred(() => import('./external-notifications'), 'ExternalNotificationSettings')
