import React, { useState } from 'react'
import { api } from './api'
import { t as tr } from './i18n'

export function ProjectLifecycle({ project, path, done, goHome, headingLevel = 3 }) {
  const Heading = `h${headingLevel}`
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function run(action) {
    setBusy(true)
    setError('')
    try { await action(); await done() } catch (failure) { setError(failure.message) } finally { setBusy(false) }
  }
  async function archive() {
    if (!window.confirm(tr('Archive this project? It becomes read-only for everyone and leaves the dashboards. You can restore it later.', '이 프로젝트를 보관할까요? 모두에게 읽기 전용이 되고 대시보드에서 빠집니다. 나중에 복원할 수 있습니다.', 'このプロジェクトをアーカイブしますか？ 全員が読み取り専用になり、ダッシュボードから外れます。後で復元できます。'))) return
    await run(() => api(path + '/archive', { method: 'PUT' }))
  }
  async function remove() {
    const typed = window.prompt(tr('This permanently deletes the project and all its tasks and files. Type the project name to confirm.', '프로젝트와 모든 작업·파일이 영구 삭제됩니다. 확인하려면 프로젝트 이름을 입력하세요.', 'プロジェクトとすべてのタスク・ファイルが完全に削除されます。確認のためプロジェクト名を入力してください。'))
    if (typed === null) return
    await run(async () => { await api(path + '?confirm_name=' + encodeURIComponent(typed), { method: 'DELETE' }); goHome() })
  }
  return <div className="danger-zone">
    <Heading>{project.archived ? tr('Archived project', '보관된 프로젝트', 'アーカイブ済みプロジェクト') : tr('Archive project', '프로젝트 보관', 'プロジェクトのアーカイブ')}</Heading>
    {project.archived ? <div className="member-actions">
      <button type="button" className="button secondary" disabled={busy} onClick={() => run(() => api(path + '/archive', { method: 'DELETE' }))}>{tr('Restore project', '프로젝트 복원', 'プロジェクトを復元')}</button>
      <button type="button" className="button secondary" disabled={busy} onClick={remove}>{tr('Delete permanently', '영구 삭제', '完全に削除')}</button>
    </div> : <button type="button" className="button secondary" disabled={busy} onClick={archive}>{tr('Archive project', '프로젝트 보관', 'プロジェクトのアーカイブ')}</button>}
    {error && <p role="alert" className="error">{error}</p>}
  </div>
}
