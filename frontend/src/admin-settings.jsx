import React, { useEffect, useState } from 'react'
import { api } from './api'
import { t as tr } from './i18n'

import './ai-settings.css'

function GlobalDocumentMcp() {
  const endpoint = '/admin/document-mcp'
  const [enabled, setEnabled] = useState(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [saving, setSaving] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    setError('')
    api(endpoint, { signal }).then(result => {
      if (!signal.aborted) setEnabled(result.enabled)
    }).catch(failure => {
      if (!signal.aborted) setError(failure.message)
    })
    return () => controller.abort()
  }, [attempt])
  async function toggle() {
    const prompt = enabled
      ? tr('Block external MCP document access for all projects? Project preferences will be kept.', '모든 프로젝트의 외부 MCP 문서 접근을 차단할까요? 프로젝트별 설정은 유지됩니다.', '全プロジェクトの外部 MCP 文書アクセスを停止しますか？個別の設定は保持されます。')
      : tr('Allow external MCP document access in projects that have opted in?', '프로젝트에서 허용한 경우 외부 MCP 문서 접근을 허용할까요?', '許可済みのプロジェクトで外部 MCP による文書アクセスを有効にしますか？')
    if (!window.confirm(prompt)) return
    setSaving(true)
    setError('')
    try {
      const result = await api(endpoint, { method: 'PUT', body: { enabled: !enabled } })
      setEnabled(result.enabled)
    } catch (failure) { setError(failure.message) }
    finally { setSaving(false) }
  }
  return <section className="global-mcp" aria-labelledby="global-mcp-title">
    <div className="ai-setting-row">
      <h3 id="global-mcp-title">{tr('External MCP document access', '외부 MCP 문서 접근', '外部 MCP の文書アクセス')}</h3>
      <span role="status" className="muted">{saving ? tr('Saving…') : enabled == null
        ? (!error && tr('Loading…', '불러오는 중…', '読み込み中…'))
        : enabled ? tr('Allowed', '허용됨', '許可') : tr('Blocked', '차단됨', 'ブロック中')}</span>
      {enabled != null && <button type="button" className="button secondary" disabled={saving} onClick={toggle}>
        {enabled ? tr('Block external MCP', '외부 MCP 문서 접근 차단', '外部 MCP の文書アクセスを停止') : tr('Allow external MCP', '외부 MCP 문서 접근 허용', '外部 MCP の文書アクセスを許可')}
      </button>}
    </div>
    <small>{tr('Each project must also allow access under Project settings → Features. Token and document permissions still apply.', '프로젝트 설정 → 기능관리에서도 접근을 허용해야 합니다. 토큰과 문서별 권한은 그대로 적용됩니다.', 'プロジェクト設定 → 機能管理でも許可が必要です。トークンと文書の権限は引き続き適用されます。')}</small>
    {error && <p role="alert" className="error">{error} {enabled == null && <button type="button" className="date-link" onClick={() => setAttempt(value => value + 1)}>{tr('Retry', '다시 시도', '再試行')}</button>}</p>}
  </section>
}

function AuditLog() {
  const [rows, setRows] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => { api('/admin/audit?limit=50').then(setRows).catch(failure => setError(failure.message)) }, [])
  const label = row => row.action.replaceAll('_', ' ') + (row.detail?.role ? ' (' + row.detail.role + ')' : '')
  return <details className="audit-log"><summary>{tr('Permission change history', '권한 변경 기록', '権限変更の履歴')}</summary>
    {error && <p role="alert" className="error">{error}</p>}
    {rows && !rows.length && <p className="muted">{tr('No changes recorded yet.', '기록된 변경이 없습니다.', '記録された変更はありません。')}</p>}
    {!!rows?.length && <table className="audit-table"><tbody>{rows.map(row => <tr key={row.id}>
      <td>{new Date(row.created_at).toLocaleString()}</td><td>{row.actor_name || '—'}</td><td>{label(row)}</td><td>{row.target_name || row.detail?.name || ''}</td>
    </tr>)}</tbody></table>}
  </details>
}

function PasswordResetIssue() {
  const [email, setEmail] = useState('')
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  async function issue(event) {
    event.preventDefault()
    setError('')
    setResult(null)
    try { setResult(await api('/admin/password-resets', { method: 'POST', body: { email: email.trim() } })) } catch (failure) { setError(failure.message) }
  }
  return <section aria-label={tr('Password reset link', '비밀번호 재설정 링크', 'パスワード再設定リンク')}>
    <h3>{tr('Password reset link', '비밀번호 재설정 링크', 'パスワード再設定リンク')}</h3>
    <p className="muted">{tr('Create a one-hour, single-use link and send it to the account owner yourself. Using it signs the account out everywhere.', '1시간 동안 한 번만 쓸 수 있는 링크를 만들어 계정 주인에게 직접 전달하세요. 사용하면 모든 기기에서 로그아웃됩니다.', '1時間有効で一度だけ使えるリンクを作り、本人に直接渡してください。使用するとすべての端末からログアウトされます。')}</p>
    <form className="form creation-grant" onSubmit={issue}>
      <label>{tr('Registered account email')}<input type="email" required value={email} onChange={event => setEmail(event.target.value)} /></label>
      <button className="button secondary">{tr('Create link', '링크 만들기', 'リンクを作成')}</button>
    </form>
    {error && <p role="alert" className="error">{error}</p>}
    {result && <p className="reset-link" role="status">{window.location.origin + result.path}</p>}
  </section>
}

function TwoStepReset() {
  const [email, setEmail] = useState('')
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  async function reset(event) {
    event.preventDefault()
    setError('')
    setMessage('')
    try { await api('/admin/totp-reset', { method: 'POST', body: { email: email.trim() } }); setMessage(tr('Two-step verification was turned off for that account.', '해당 계정의 2단계 인증을 해제했습니다.', 'そのアカウントの2段階認証を無効にしました。')) } catch (failure) { setError(failure.message) }
  }
  return <section aria-label={tr('Reset two-step verification', '2단계 인증 초기화', '2段階認証のリセット')}>
    <h3>{tr('Reset two-step verification', '2단계 인증 초기화', '2段階認証のリセット')}</h3>
    <p className="muted">{tr('For a user who lost both their authenticator and recovery codes. Confirm who they are first.', '인증 앱과 복구 코드를 모두 잃은 사용자를 위한 기능입니다. 먼저 본인 여부를 확인하세요.', '認証アプリとリカバリーコードの両方を失った人向けです。先に本人確認をしてください。')}</p>
    <form className="form creation-grant" onSubmit={reset}>
      <label>{tr('Registered account email')}<input type="email" required value={email} onChange={event => setEmail(event.target.value)} /></label>
      <button className="button secondary">{tr('Reset', '초기화', 'リセット')}</button>
    </form>
    {error && <p role="alert" className="error">{error}</p>}
    {message && <p role="status">{message}</p>}
  </section>
}

export function CreationSettings(props) {
  if (props.documentMcpOnly) return <div className="project-settings"><GlobalDocumentMcp /></div>
  return <FullCreationSettings {...props} />
}

function FullCreationSettings({ close, user }) {
  const endpoint = '/admin/project-creation'
  const [accounts, setAccounts] = useState(null)
  const [email, setEmail] = useState('')
  const [role, setRole] = useState('creator')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState(null)

  useEffect(() => {
    let active = true
    api(endpoint).then(rows => { if (active) setAccounts(rows) })
      .catch(error => { if (active) setNotice({ error: true, text: error.message }) })
    return () => { active = false }
  }, [])

  async function changePermission(target, allowed, permission) {
    if (busy) return
    const admin = permission === 'admin'
    const viewer = permission === 'viewer'
    if (admin && !window.confirm(tr(`${allowed ? "Grant" : "Revoke"} system administrator permission for ${target}?`, `${target} 계정의 전체 관리자 권한을 ${allowed ? "부여" : "해제"}할까요?`, `${target}のシステム管理者権限を${allowed ? "付与" : "解除"}しますか？`))) return
    setBusy(true)
    setNotice(null)
    try {
      const account = await api(admin ? '/admin/administrators' : viewer ? '/admin/viewers' : endpoint, { method: 'PUT', body: { email: target, allowed } })
      if (admin && !allowed && account.id === user.id) { window.location.reload(); return }
      setAccounts(await api(endpoint))
      if (allowed) setEmail('')
      setNotice({ text: tr(`${admin ? "System administrator" : "Project creation"} permission ${allowed ? "granted to" : "revoked from"} ${account.name}.`, `${account.name} 계정의 ${admin ? "전체 관리자" : "프로젝트 생성"} 권한을 ${allowed ? "부여했습니다." : "해제했습니다."}`, `${account.name}の${admin ? "システム管理者" : "プロジェクト作成"}権限を${allowed ? "付与" : "解除"}しました。`) })
    } catch (error) {
      setNotice({ error: true, text: error.message })
    } finally {
      setBusy(false)
    }
  }

  const adminCount = accounts?.filter(account => account.is_admin).length
  return <div className="project-settings creation-settings">
    <section aria-label={tr("Project creation permissions")}>
      <p className="creation-scope">{tr("Multiple system administrators can manage all projects and global permissions.")}</p>
      <form className="form creation-grant" onSubmit={event => {
        event.preventDefault()
        changePermission(email.trim(), true, role)
      }}>
        <label>{tr("Registered account email")}<input type="email" required value={email} disabled={busy} onChange={e => setEmail(e.target.value)} /></label>
        <label>{tr("Permission to grant")}<select value={role} onChange={e => setRole(e.target.value)} disabled={busy}><option value="creator">{tr("Create projects")}</option><option value="admin">{tr("System administrator")}</option><option value="viewer">{tr("Integrated viewer","통합 뷰어","統合ビューア")}</option></select></label>
        <button className="button primary" disabled={busy}>{tr("Grant permission")}</button>
      </form>
      <GlobalDocumentMcp />
      <PasswordResetIssue />
      <TwoStepReset />
      <AuditLog />
      <h3>{tr("Accounts with global permissions")} {accounts && <small>{accounts.length}{tr("","명","人")}</small>}</h3>
      {accounts ? <table className="settings-members creation-accounts">
        <thead><tr><th scope="col">{tr("Account")}</th><th scope="col">{tr("Current permissions")}</th><th scope="col">{tr("Manage")}</th></tr></thead>
        <tbody>{accounts.map(person => <tr key={person.email}>
          <th scope="row">{person.name}<small>{person.email}</small></th>
          <td><span className="member-role">{[person.is_admin && tr("System administrator"), person.can_create && tr("Create projects"), person.is_viewer && tr("Integrated viewer","통합 뷰어","統合ビューア")].filter(Boolean).join(' · ')}</span></td>
          <td>{person.is_admin && adminCount === 1 ? <small className="muted">{tr("Last system administrator")}</small> :
            <button className="button secondary" disabled={busy} aria-label={person.name+(person.is_admin ? tr(" Revoke system administrator") : tr(" Revoke project creation permission"))} onClick={() => changePermission(person.email, false, person.is_admin ? 'admin' : person.is_viewer && !person.can_create ? 'viewer' : 'creator')}>{tr("Revoke permission")}</button>}</td>
        </tr>)}</tbody>
      </table> : !notice && <p role="status">{tr("Loading accounts.")}</p>}
    </section>
    <footer className="project-settings-footer">
      {notice && <span role={notice.error ? 'alert' : 'status'} className={notice.error ? 'error' : 'muted'}>{notice.text}</span>}
      <button type="button" className="button secondary" onClick={close}>{tr("Close")}</button>
    </footer>
  </div>
}
