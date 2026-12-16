import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { aiChanges, generationHint, useProjectAI } from './project-ai'
import { api } from './api'
import { locale, t as tr } from './i18n'

export function AccessSelect({ value }) {
  const [mode, setMode] = useState(String(!!value))
  return <label>{tr("Project visibility")}<select name="public_intake" value={mode} onChange={e => setMode(e.target.value)}>
    <option value="false">{tr("Approved members only")}</option><option value="true">{tr("Public intake · All signed-in users can view and submit")}</option>
  </select>{mode === 'true' && <small className="muted">{tr("Existing tasks, comments and attachments will also be visible to signed-in users.")}</small>}</label>
}

export function SaveForm({ children, submit, button }) {
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState(false)
  return <form className="form settings-form" onSubmit={async event => {
    event.preventDefault()
    const values = Object.fromEntries(new FormData(event.currentTarget))
    setBusy(true)
    setMessage('')
    try {
      const result = await submit(values)
      if (result === false) return
      setError(false)
      setMessage(tr("Saved."))
    } catch (failure) { setError(true); setMessage(failure.message) }
    finally { setBusy(false) }
  }}>
    {children}
    <button className="button secondary" disabled={busy}>{button}</button>
    {message && <p role={error ? 'alert' : 'status'} className={error ? 'error' : 'muted'}>{message}</p>}
  </form>
}

export function ProjectLifecycle({ project, path, done, goHome }) {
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
    <h3>{project.archived ? tr('Archived project', '보관된 프로젝트', 'アーカイブ済みプロジェクト') : tr('Archive project', '프로젝트 보관', 'プロジェクトのアーカイブ')}</h3>
    {project.archived ? <div className="member-actions">
      <button type="button" className="button secondary" disabled={busy} onClick={() => run(() => api(path + '/archive', { method: 'DELETE' }))}>{tr('Restore project', '프로젝트 복원', 'プロジェクトを復元')}</button>
      <button type="button" className="button secondary" disabled={busy} onClick={remove}>{tr('Delete permanently', '영구 삭제', '完全に削除')}</button>
    </div> : <button type="button" className="button secondary" disabled={busy} onClick={archive}>{tr('Archive project', '프로젝트 보관', 'プロジェクトのアーカイブ')}</button>}
    {error && <p role="alert" className="error">{error}</p>}
  </div>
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

const roleLabel = role => ({ admin: tr("Project administrator","프로젝트 관리자","プロジェクト管理者"), developer: tr("Developer","개발자","開発者"), viewer: tr("Viewer","뷰어","閲覧者"), requester: tr("Requester","요청자","依頼者") })[role] || role

export function CreationSettings({ close, user }) {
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

function DirectoryPicker({ path, refresh }) {
  const [query, setQuery] = useState('')
  const [departmentPath, setDepartmentPath] = useState([])
  const [filters, setFilters] = useState({ q: '', department: '' })
  const [people, setPeople] = useState([])
  const [departments, setDepartments] = useState([])
  const [cursor, setCursor] = useState(null)
  const [selected, setSelected] = useState('')
  const [role, setRole] = useState('developer')
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const revision = useRef(0)

  function navigateDepartment(nextPath) {
    setDepartmentPath(nextPath)
    setNotice('')
    setFilters({ q: query.trim(), department: nextPath.at(-1)?.key || '' })
  }

  async function load(next, activeFilters) {
    const request = ++revision.current
    setLoading(true)
    setError('')
    const params = new URLSearchParams()
    if (activeFilters.q) params.set('q', activeFilters.q)
    if (activeFilters.department) params.set('department', activeFilters.department)
    if (next) params.set('cursor', next)
    try {
      const result = await api(path + '/directory' + (params.size ? '?' + params : ''))
      if (request !== revision.current) return
      setPeople(previous => next ? [...previous, ...result.people.filter(person => !previous.some(item => item.key === person.key))] : result.people)
      if (!next) setDepartments(result.departments)
      setCursor(result.next_cursor)
    } catch (failure) { if (request === revision.current) setError(failure.message) }
    finally { if (request === revision.current) setLoading(false) }
  }
  useEffect(() => { setPeople([]); setDepartments([]); setCursor(null); setSelected(''); load(null, filters); return () => { revision.current++ } }, [path, filters])

  async function add(event) {
    event.preventDefault()
    if (!selected || saving) return
    setSaving(true); setError(''); setNotice('')
    try {
      await api(path + '/members', { method: 'POST', body: { directory_key: selected, role } })
      await refresh()
      setNotice(tr('Member added.', '멤버를 추가했습니다.', 'メンバーを追加しました。'))
      setSelected('')
    } catch (failure) { setError(failure.message) }
    finally { setSaving(false) }
  }

  return <div className="directory-picker">
    <form className="form directory-search" onSubmit={event => { event.preventDefault(); setNotice(''); setFilters({ q: query.trim(), department: departmentPath.at(-1)?.key || '' }) }}>
      <label>{tr('Search directory', '디렉터리 검색', 'ディレクトリを検索')}<input value={query} onChange={event => setQuery(event.target.value)} /></label>
      <div aria-label={tr('Current department', '현재 부서', '現在の部署')}>
        <button type="button" className="date-link" disabled={loading || !departmentPath.length} onClick={() => navigateDepartment([])}>{tr('All departments', '전체 부서', 'すべての部署')}</button>
        {departmentPath.map((item, index) => <React.Fragment key={item.key}> / <button type="button" className="date-link" disabled={loading || index === departmentPath.length - 1} onClick={() => navigateDepartment(departmentPath.slice(0, index + 1))}>{item.name}</button></React.Fragment>)}
      </div>
      {!!departments.length && <label>{tr('Browse subdepartments', '하위 부서 보기', '下位部署を表示')}<select value="" disabled={loading} onChange={event => { const child = departments.find(item => item.key === event.target.value); if (child) navigateDepartment([...departmentPath, child]) }}><option value="">{tr('Choose a department', '부서 선택', '部署を選択')}</option>{departments.map(item => <option key={item.key} value={item.key}>{item.name}</option>)}</select></label>}
      <button className="button secondary" disabled={loading}>{tr('Search', '검색', '検索')}</button>
    </form>
    {loading && <p role="status">{tr('Loading directory…', '디렉터리를 불러오는 중입니다…', 'ディレクトリを読み込み中…')}</p>}
    {error && <p className="error" role="alert">{error}</p>}
    {notice && <p className="muted" role="status">{notice}</p>}
    {!loading && !error && !people.length && !cursor && <p className="muted">{tr('No directory results.', '검색 결과가 없습니다.', '検索結果がありません。')}</p>}
    {!!people.length && <form className="form directory-results" onSubmit={add}>
      <fieldset><legend>{tr('Select a person', '사용자 선택', 'ユーザーを選択')}</legend>{people.map(person => <label key={person.key}><input type="radio" name="directory-person" value={person.key} checked={selected === person.key} onChange={() => setSelected(person.key)} /> {person.name} {person.email && <span className="muted">({person.email})</span>}</label>)}</fieldset>
      <label>{tr('Project role')}<select value={role} onChange={event => setRole(event.target.value)}><option value="developer">{tr("Developer","개발자","開発者")}</option><option value="admin">{tr("Project administrator","프로젝트 관리자","プロジェクト管理者")}</option><option value="viewer">{tr("Viewer","뷰어","閲覧者")}</option><option value="requester">{tr("Requester","요청자","依頼者")}</option></select></label>
      <button className="button secondary" disabled={!selected || saving}>{tr('Add member')}</button>
    </form>}
    {cursor && <button type="button" className="button secondary" disabled={loading} onClick={() => load(cursor, filters)}>{tr('Load more', '더 보기', 'さらに表示')}</button>}
  </div>
}

function UnsavedSettingsDialog({ onSave, onContinue, onDiscard, saving }) {
  const ref = useRef(null)
  useLayoutEffect(() => {
    const element = ref.current
    const trigger = document.activeElement
    element.showModal()
    return () => { if (element.open) element.close(); if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus({ preventScroll: true }) }
  }, [])
  return <dialog ref={ref} aria-labelledby="settings-unsaved-title" onCancel={event => { event.preventDefault(); if (!saving) onContinue() }}>
    <div className="dialog-heading"><h2 id="settings-unsaved-title">{tr('Unsaved settings', '저장하지 않은 설정', '保存されていない設定')}</h2></div>
    <p>{tr('Save your changes before leaving?', '이동하기 전에 변경 사항을 저장할까요?', '移動する前に変更を保存しますか？')}</p>
    <div className="form-actions">
      <button type="button" className="button secondary" disabled={saving} onClick={onContinue} autoFocus>{tr('Continue editing', '계속 편집', '編集を続ける')}</button>
      <button type="button" className="button secondary" disabled={saving} onClick={onDiscard}>{tr('Discard changes', '변경 버리기', '変更を破棄')}</button>
      <button type="button" className="button primary" disabled={saving} onClick={onSave}>{saving ? tr('Saving…') : tr('Save and continue', '저장하고 계속', '保存して続行')}</button>
    </div>
  </dialog>
}

function AIStatus({ settings }) {
  const { model_configured, worker_last_seen, mcp_enabled, index_counts: counts } = settings
  if (!counts) return null
  return <div className="feature-setting">
    <strong>{tr('AI service status', 'AI 서비스 상태', 'AI サービスの状態')}</strong>
    <small>{model_configured ? tr('Model configured', '모델 설정됨', 'モデル設定済み') : tr('Model not configured', '모델 미설정', 'モデル未設定')}
      {' · '}{mcp_enabled ? tr('Document MCP enabled', '문서 MCP 사용', '文書 MCP 有効') : tr('Document MCP disabled', '문서 MCP 사용 안 함', '文書 MCP 無効')}</small>
    <small>{tr('Last worker check-in', '워커 마지막 연결', 'ワーカーの最終接続')} · {worker_last_seen
      ? <time dateTime={worker_last_seen}>{new Date(worker_last_seen).toLocaleString(locale)}</time>
      : tr('No check-in recorded', '연결 기록 없음', '接続記録なし')}</small>
    <small>{tr('Document indexing', '문서 색인', '文書のインデックス作成')} · {tr('Ready', '완료', '完了')} {counts.ready}
      {' · '}{tr('Pending', '대기 중', '待機中')} {counts.pending}
      {' · '}{tr('Failed', '실패', '失敗')} {counts.failed}
      {' · '}{tr('Storage only', '저장 전용', '保存のみ')} {counts.storage_only}</small>
  </div>
}

export function MemberSettings({ lifecycle, close, closeGuardRef, confirmDisableDocuments, tags, user, path, project, members, refresh }) {
  const [section, setSection] = useState('general')
  const [dirty, setDirty] = useState(false)
  const [saving, setSaving] = useState(false)
  const [notice, setNotice] = useState(null)
  const [directoryOpen, setDirectoryOpen] = useState(false)
  const [pending, setPending] = useState(null)
  const generalForm = useRef(null)
  const [accessKey, setAccessKey] = useState(0)
  const [needsRefresh, setNeedsRefresh] = useState(false)
  const [rosterOverride, setRoster] = useState(null)
  const [documentsOverride, setDocuments] = useState(null)
  const roster = rosterOverride ?? !!project.roster_enabled
  const documents = documentsOverride ?? !!project.documents_enabled
  const ai = useProjectAI(path, section === 'features')
  const [aiDraft, setAiDraft] = useState({})
  const aiUpdates = aiChanges(ai.settings, aiDraft)
  const aiDirty = Object.keys(aiUpdates).length > 0
  const aiValues = { ...ai.settings, ...aiDraft }
  const overviewHint = ai.settings && aiValues.wiki_enabled && generationHint(aiValues, documents && project.documents_available)
  function toggleAI(event) {
    setAiDraft({ ...aiDraft, [event.target.name]: event.target.checked })
    setNotice(null)
  }
  const featureDirty = needsRefresh || aiDirty || roster !== !!project.roster_enabled || (project.documents_available && documents !== !!project.documents_enabled)
  function navigate(target) {
    if (saving || target === section) return
    if (dirty || featureDirty) setPending(target)
    else if (target === 'close') close()
    else setSection(target)
  }
  useEffect(() => {
    if (!closeGuardRef) return
    closeGuardRef.current = () => navigate('close')
    return () => { closeGuardRef.current = null }
  }, [closeGuardRef, dirty, featureDirty, saving, close])
  function discard() {
    generalForm.current?.reset()
    setAccessKey(value => value + 1)
    setDirty(false)
    setNeedsRefresh(false)
    setRoster(null)
    setDocuments(null)
    setAiDraft({})
    const target = pending
    setPending(null)
    if (target === 'close') close()
    else setSection(target)
  }
  async function saveAndContinue() {
    if (saving) return
    const ok = dirty ? await saveGeneral() : featureDirty ? await saveFeatures() : true
    if (!ok) { setPending(null); return }
    const target = pending
    setPending(null)
    if (target === 'close') close()
    else setSection(target)
  }
  function updateDirty(event) {
    const values = new FormData(event.currentTarget)
    setDirty(values.get('name') !== project.name || values.get('description') !== project.description ||
      (values.get('public_intake') === 'true') !== project.public_intake)
    setNotice(null)
  }
  async function saveGeneral(event) {
    event?.preventDefault()
    if (!dirty || saving) return false
    const form = generalForm.current
    if (!form.reportValidity()) return false
    const values = Object.fromEntries(new FormData(form))
    setSaving(true)
    try {
      await request('/settings', 'PUT', {...values, public_intake: values.public_intake === 'true'})
      form.elements.name.value = values.name.trim()
      form.elements.description.value = values.description.trim()
      setDirty(false)
      setNotice({text:tr("General settings saved.")})
      return true
    } catch (error) {
      setNotice({text:error.message, error:true})
      return false
    } finally { setSaving(false) }
  }
  async function saveFeatures(event) {
    event?.preventDefault()
    if (!featureDirty || saving) return false
    setSaving(true)
    let featuresSaved = false
    try {
      const changes = {}
      if (roster !== !!project.roster_enabled) changes.roster_enabled = roster
      if (!needsRefresh && project.documents_available && documents !== !!project.documents_enabled) {
        if (!documents && !await confirmDisableDocuments()) return false
        changes.documents_enabled = documents
      }
      if (needsRefresh || Object.keys(changes).length) {
        if (!needsRefresh) await api(path + '/features', { method: 'PUT', body: changes })
        try {
          await refresh({ fresh: true, throwOnError: true })
        } catch (failure) {
          setNeedsRefresh(true)
          setNotice({ error: true, text: tr(
            'Features were updated, but the project could not be reloaded. Retry to refresh and save any remaining changes.',
            '기능 변경은 적용되었지만 다시 불러오지 못했습니다. 다시 시도하여 새로고침하고 남은 변경 사항을 저장하세요.',
            '機能の変更は適用されましたが、再読み込みに失敗しました。再試行して更新し、残りの変更を保存してください。'
          ) + ' ' + failure.message })
          return false
        }
        featuresSaved = true
        setNeedsRefresh(false)
        setRoster(null)
        setDocuments(null)
      }
      if (aiDirty) {
        await ai.save(aiUpdates)
        setAiDraft({})
      }
      setNotice({text:tr('Feature settings saved.', '기능 설정을 저장했습니다.', '機能設定を保存しました。')})
      return true
    } catch (error) {
      const prefix = featuresSaved
        ? tr('Other features were saved. Check the AI settings and try again.', '다른 기능은 저장했습니다. AI 설정을 확인하고 다시 시도하세요.', '他の機能は保存されました。AI 設定を確認し、もう一度お試しください。')
        : ''
      setNotice({text: [prefix, error.message].filter(Boolean).join(' '), error:true})
      return false
    } finally { setSaving(false) }
  }
  const request = async (endpoint, method, body) => { await api(path + endpoint, { method, body }); await refresh() }
  return <div className="project-settings">
    <nav aria-label={tr("Project settings sections")} className="settings-navigation">
      {[['general',tr("General")],['members',tr("Members and permissions")],['features',tr("Features")]].map(([id,label]) =>
        <button key={id} type="button" aria-current={section === id ? 'page' : undefined} onClick={() => navigate(id)}>{label}</button>)}
    </nav>
    <section hidden={section !== 'general'}>
      <div className="general-settings-grid">
    <form id="project-general-settings" ref={generalForm} className="form" onChange={updateDirty} onSubmit={saveGeneral}>
      <fieldset disabled={saving} className="general-fields">
      <label>{tr("Project name")}<input name="name" required maxLength={120} defaultValue={project.name}/></label>
      <label>{tr("Description")}<textarea aria-label={tr("Description")} placeholder={tr("Markdown supported", "Markdown 사용 가능", "Markdown 対応")} name="description" maxLength={2000} defaultValue={project.description}/></label>
      <AccessSelect key={accessKey} value={project.public_intake} />
      </fieldset>
    </form>
    <section className="general-tags" aria-label={tr("Project tags")}>
    <h3>{tr("Project tags")} <small>{tags.length}{tr("","개","件")}</small></h3>
    <SaveForm button={tr("Add tag")} submit={v=>request('/tags','POST',v)}><label>{tr("New tag name")}<input name="name" required maxLength={50}/></label></SaveForm>
    {tags.map(tag=><details key={tag.id}><summary>{tag.name}</summary>
      <SaveForm button={tr("Save tag name")} submit={v=>request('/tags/'+tag.id,'PUT',v)}><input aria-label={tr("Tag name")} name="name" required maxLength={50} defaultValue={tag.name}/></SaveForm>
      <SaveForm button={tr("Delete tag")} submit={async()=>{if(!window.confirm(tr("Remove this tag from linked tasks and delete it?"))) return false; await request('/tags/'+tag.id,'DELETE')}}/>
    </details>)}
    </section>
      </div>
    </section>
    <section hidden={section !== 'members'}>
    <h3>{tr("Add member")}</h3>
    <button type="button" className="button secondary" aria-expanded={directoryOpen} onClick={() => setDirectoryOpen(value => !value)}>{directoryOpen ? tr('Close directory', '디렉터리 닫기', 'ディレクトリを閉じる') : tr('Choose from directory', '디렉터리에서 선택', 'ディレクトリから選択')}</button>
    {directoryOpen && <DirectoryPicker path={path} refresh={refresh} />}
    <div className="member-invite"><SaveForm button={tr("Add member")} submit={v => request('/members', 'POST', v)}>
      <label>{tr("Registered account email")}<input type="email" name="email" required /></label>
      <label>{tr("Project role")}<select name="role"><option value="developer">{tr("Developer","개발자","開発者")}</option><option value="admin">{tr("Project administrator","프로젝트 관리자","プロジェクト管理者")}</option><option value="viewer">{tr("Viewer","뷰어","閲覧者")}</option><option value="requester">{tr("Requester","요청자","依頼者")}</option></select></label>
    </SaveForm></div>
    <h3>{tr("Project members")} <small>{members.length}{tr("","명","人")}</small></h3>
    <div className="project-members-scroll" role="region" aria-label={tr("Project members")} tabIndex={0}><table className="settings-members project-members-table">
      <thead><tr><th scope="col">{tr("Name")}</th><th scope="col">{tr("Current permissions")}</th><th scope="col">{tr("Manage")}</th></tr></thead>
      <tbody>{members.map(m => <tr key={m.id}>
        <th scope="row" title={m.name}>{m.name}{m.id === user.id && <small>{tr(" (me)"," (나)","（自分）")}</small>}</th>
        <td><span className="member-role">{m.id === project.owner_id ? tr("Owner","소유자","オーナー") : roleLabel(m.role)}</span></td>
        <td>{m.id === project.owner_id ? '—' : <div className="member-actions">
          <SaveForm button={tr("Change role","역할 변경","役割を変更")} submit={v=>request('/members/'+m.id+'/role','PUT',{role:v.role})}>
            <select name="role" aria-label={m.name+tr(" role"," 역할"," の役割")} defaultValue={m.role}><option value="developer">{tr("Developer","개발자","開発者")}</option><option value="admin">{tr("Project administrator","프로젝트 관리자","プロジェクト管理者")}</option><option value="viewer">{tr("Viewer","뷰어","閲覧者")}</option><option value="requester">{tr("Requester","요청자","依頼者")}</option></select></SaveForm>
          {(user.is_admin || user.id===project.owner_id) && <SaveForm button={tr("Transfer ownership")} submit={async()=>{
            if (!window.confirm(m.name+tr(": transfer project ownership to this member?"))) return false
            await request('/owner','PUT',{user_id:m.id})
          }}/>}
          <SaveForm button={tr("Remove member","배정 해제","メンバーを解除")} submit={() => { if (!window.confirm(tr(`Remove ${m.name} from this project?`, `${m.name}님을 프로젝트에서 배정 해제할까요?`, `${m.name}をプロジェクトから解除しますか？`))) return false; return request('/members/' + m.id, 'DELETE') }} />
        </div>}</td>
      </tr>)}</tbody>
    </table></div>
    </section>
    <section hidden={section !== 'features'} className="roster-feature">
      <h3>{tr("Project features")}</h3>
      <form className="form settings-form" onSubmit={saveFeatures}>
        <div className="feature-setting">
          <label><input type="checkbox" name="roster" checked={roster} disabled={saving || needsRefresh} onChange={event => { setRoster(event.target.checked === !!project.roster_enabled ? null : event.target.checked); setNotice(null) }}/> {tr("Enable roster")}</label>
          <small>{tr("View and edit monthly member schedules in the last project tab.")}</small>
        </div>
        <div className="feature-setting">
          <label><input type="checkbox" name="documents" checked={documents} disabled={saving || needsRefresh || project.documents_available !== true} aria-describedby="documents-feature-help" onChange={event => { setDocuments(event.target.checked === !!project.documents_enabled ? null : event.target.checked); setNotice(null) }}/> {tr("Enable project documents", "프로젝트 문서 사용", "プロジェクト文書を有効にする")}</label>
          <small id="documents-feature-help">{project.documents_available === false
            ? tr('Documents are disabled on this server. Ask the server administrator to enable document storage.', '이 서버에서 문서 기능이 꺼져 있습니다. 서버 관리자에게 문서 저장소 활성화를 요청하세요.', 'このサーバーでは文書機能が無効です。サーバー管理者に文書ストレージの有効化を依頼してください。')
            : tr('Upload, search, and link project documents and use wiki pages.', '프로젝트 문서를 업로드·검색하고 연결하며 위키 페이지를 사용할 수 있습니다.', 'プロジェクト文書のアップロード・検索・関連付けと Wiki ページを利用できます。')}</small>
        </div>
        {ai.error ? <p role="alert" className="error">{ai.error} <button type="button" className="date-link" onClick={ai.retry}>{tr('Retry', '다시 시도', '再試行')}</button></p>
          : !ai.settings ? <p role="status">{generationHint(null)}</p> : <>
            <div className="feature-setting">
              <label><input type="checkbox" name="document_ai_enabled" checked={aiValues.document_ai_enabled} disabled={saving || !ai.settings.can_manage_document_ai} aria-describedby="document-ai-help" onChange={toggleAI} />
                {tr('Allow AI access to documents', 'AI 문서 접근 허용', 'AI の文書へのアクセスを許可する')}</label>
              <small id="document-ai-help">{tr('Document content may be sent to the configured AI provider. Only system administrators can change this setting.', '문서 내용이 설정된 AI 제공업체에 전송될 수 있습니다. 전체 관리자만 이 설정을 변경할 수 있습니다.', '文書の内容が設定済みの AI プロバイダーに送信される場合があります。システム管理者のみがこの設定を変更できます。')}</small>
            </div>
            <div className="feature-setting">
              <label><input type="checkbox" name="wiki_enabled" checked={aiValues.wiki_enabled} disabled={saving || !ai.settings.can_manage_wiki} aria-describedby="overview-ai-help" onChange={toggleAI} />
                {tr('Enable project overview generation', '프로젝트 개요 생성 사용', 'プロジェクト概要の生成を有効にする')}</label>
              <small id="overview-ai-help">{tr('Project administrators can generate a suggestion in Documents → Wiki → Project overview and review it before publishing.', '프로젝트 관리자는 문서 → 위키 → 프로젝트 개요에서 제안을 생성하고 게시 전에 검토할 수 있습니다.', 'プロジェクト管理者は文書 → Wiki → プロジェクト概要で提案を生成し、公開前にレビューできます。')}</small>
              {overviewHint && <small role="status">{overviewHint}</small>}
            </div>
            {project.role === 'admin' && <AIStatus settings={ai.settings} />}
          </>}
        <button className="button secondary" disabled={!featureDirty || saving}>{needsRefresh ? tr('Retry', '다시 시도', '再試行') : tr("Save feature settings")}</button>
      </form>
      {lifecycle && <ProjectLifecycle project={project} path={path} done={refresh} goHome={lifecycle.goHome} />}
    </section>
    <footer className="project-settings-footer">
      {notice && <span role={notice.error ? 'alert' : 'status'} className={notice.error ? 'error' : 'muted'}>{notice.text}</span>}
      {section === 'general' && <>
        <button type="submit" form="project-general-settings" className="button primary" disabled={!dirty || saving}>{saving ? tr("Saving…") : tr("Save")}</button>
      </>}
      <button type="button" className="button secondary" disabled={saving} onClick={() => navigate('close')}>{tr("Close")}</button>
    </footer>
    {pending && <UnsavedSettingsDialog saving={saving} onSave={saveAndContinue} onContinue={() => setPending(null)} onDiscard={discard} />}
  </div>
}

export function ScheduleFields({ task }) {
  const [defaultDate] = useState(() => task ? '' : new Date().toLocaleDateString('sv-SE'))
  const [start, setStart] = useState(task?.planned_start || defaultDate)
  return <div className="schedule-fields">
    <label>{tr("Planned start date")}<input name="planned_start" type="date" value={start} onChange={e => setStart(e.target.value)} /></label>
    {task && !task.is_leaf
      ? <label>{tr("Due date · based on subtasks")}<input aria-label={tr("Due date based on subtasks")} readOnly value={task.due_date || tr("Not set")} /></label>
      : <label>{tr("Due date")}<input name="due_date" type="date" defaultValue={task?.due_date || defaultDate} min={start || undefined} /></label>}
  </div>
}



export function TaskRelations({ task, tasks, info, base, editable, refresh, openTask }) {
  const related = new Set(task.related_ids)
  const others = tasks.filter(item => item.id !== task.id)
  const prefix = info.positions.get(task.id).number + '.'
  const parents = others.filter(item => !info.positions.get(item.id).number.startsWith(prefix) &&
    !(item.is_leaf && ['doing', 'rejected'].includes(item.status)))
  const children = info.children.get(task.id) ?? []
  const parent = others.find(item => item.id === task.parent_id)
  const linkedTasks = others.filter(item => related.has(item.id))
  const options = others.filter(item => !related.has(item.id))
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function update(endpoint, method, body) {
    setBusy(true)
    setError('')
    try { await api(base + endpoint, { method, body }); await refresh() }
    catch (failure) { setError(failure.message) }
    finally { setBusy(false) }
  }
  return <section className="relation-panel" aria-label={tr("Task relationships")}>
    <h3>{tr("Task relationships")}</h3>
    {editable ? <div className="relation-form">
      <label>{tr("Parent task")}<select aria-label={tr("Parent task")} disabled={busy} value={task.parent_id ?? ''}
        onChange={e=>update('/parent','PUT',{parent_id:e.target.value ? Number(e.target.value) : null})}>
        <option value="">{tr("None · move to top level")}</option>
        {parents.map(item => <option key={item.id} value={item.id}>{info.positions.get(item.id).number} · {item.title}</option>)}
      </select></label>
    </div> : <div><h4>{tr("Parent task")}</h4>{parent ? <button className="date-link" onClick={()=>openTask(parent.id)}>{parent.title}</button> : <p className="muted">{tr("This is a top-level task.")}</p>}</div>}
    <h4>{tr("Subtasks ·")} {children.length}{tr("","개","件")}</h4>
    {children.length ? <ul className="relation-list">{children.map(item => <li key={item.id}>
      <button className="date-link" onClick={()=>openTask(item.id)}>{info.positions.get(item.id).number} · {item.title}</button>
    </li>)}</ul> : <p className="muted">{tr("No subtasks.")}</p>}
    <h4>{tr("Related tasks ·")} {linkedTasks.length}{tr("","개","件")}</h4>
    {linkedTasks.length ? <ul className="relation-list">{linkedTasks.map(item => <li key={item.id} className="member-setting">
      <button className="date-link" onClick={() => openTask(item.id)}>{item.title}</button>
      {editable && <button className="date-link" disabled={busy} aria-label={item.title + tr(" Unlink")} onClick={() => update('/related/' + item.id, 'DELETE')}>{tr("Unlink")}</button>}
    </li>)}</ul> : <p className="muted">{tr("No linked tasks.")}</p>}
    {editable && options.length > 0 && <div className="relation-form">
      <label>{tr("Add related task")}<select aria-label={tr("Related task")} disabled={busy} value="" onChange={e=>update('/related/'+e.target.value,'PUT')}><option value="">{tr("Select task")}</option>{options.map(item => <option key={item.id} value={item.id}>{info.positions.get(item.id).number} · {item.title}</option>)}</select></label>
    </div>}
    {error && <p role="alert" className="error">{error}</p>}
  </section>
}
