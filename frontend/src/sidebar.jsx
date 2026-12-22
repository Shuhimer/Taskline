import { useEffect, useRef, useState } from 'react'
import { api } from './api'
import { t } from './i18n'
import { AccessSelect } from './access-select'
import { LabelInput } from './project-label-controls'
import { ThemePicker } from './theme-picker'
import { Home, BarChart3, Plus, ChevronRight, ChevronUp, KeyRound, ShieldCheck, Activity, CircleHelp, LogOut } from 'lucide-react'
import { NotificationButton } from './notifications'
import { LanguagePicker } from './language-picker'
import { Avatar, Brand, Dialog } from './ui'

export function NewProject({ suggestions, close, onCreate, title = t("New project"), submitLabel = t("Create project") }) {
  const [labels, setLabels] = useState([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function submit(event) {
    event.preventDefault()
    const body = { ...Object.fromEntries(new FormData(event.currentTarget)), labels }
    setBusy(true)
    setError('')
    try {
      onCreate(await api('/projects', { method: 'POST', body }))
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog title={title} close={() => { if (!busy) close() }}>
      <form className="form" onSubmit={submit}>
        <AccessSelect />
        <label>{t("Project name")}<input name="name" required maxLength="120" placeholder={t("e.g. Customer portal redesign")} autoFocus /></label>
        <label><span>{t("Description ")}<span className="muted">{t("(optional)")}</span></span><textarea placeholder={t("Markdown supported", "Markdown 사용 가능", "Markdown 対応")} name="description" maxLength="2000" rows="3" /></label>
        <LabelInput initial={[]} suggestions={suggestions} onChange={setLabels} />
        {error && <p className="error" role="alert">{error}</p>}
        <div className="form-actions">
          <button type="button" className="button secondary" onClick={close} disabled={busy}>{t("Cancel")}</button>
          <button className="button primary" disabled={busy}>{submitLabel}</button>
        </div>
      </form>
    </Dialog>
  )
}

function AccountMenu({ user, logout, openStatus, openTwoStep, openToken }) {
  const [open, setOpen] = useState(false)
  const root = useRef(null)
  const trigger = useRef(null)
  useEffect(() => {
    if (!open) return undefined
    const away = event => { if (!root.current?.contains(event.target)) setOpen(false) }
    const key = event => { if (event.key === 'Escape') { setOpen(false); trigger.current?.focus() } }
    document.addEventListener('pointerdown', away)
    document.addEventListener('keydown', key)
    return () => { document.removeEventListener('pointerdown', away); document.removeEventListener('keydown', key) }
  }, [open])
  const choose = action => () => { setOpen(false); action() }
  return <div className="sidebar-footer account" ref={root}>
    {open && <div className="account-menu" id="account-menu" role="group" aria-label={t('Account', '계정', 'アカウント')}>
      <div className="account-prefs"><LanguagePicker /><ThemePicker /></div>
      {user.is_admin && <button className="sidebar-tool" onClick={choose(openStatus)}><Activity size={18} />{t(" System status", " 시스템 상태", " システム状態")}</button>}
      {openTwoStep && <button className="sidebar-tool" onClick={choose(openTwoStep)}><ShieldCheck size={18} />{t(" Two-step verification", " 2단계 인증", " 2段階認証")}</button>}
      <button className="sidebar-tool" onClick={choose(openToken)}><KeyRound size={18} />{t(" API token")}</button>
      <a href="/api/docs" target="_blank" rel="noreferrer"><CircleHelp size={18} />{t(" API documentation")}</a>
      <button className="sidebar-tool account-signout" onClick={choose(logout)}><LogOut size={18} />{t("Sign out")}</button>
    </div>}
    <button type="button" ref={trigger} className="profile account-trigger" aria-expanded={open} aria-controls="account-menu" onClick={() => setOpen(!open)}>
      <Avatar name={user.name} id={user.id} />
      <span className="profile-name"><strong>{user.name}</strong><span title={user.email}>{user.email}</span></span>
      <ChevronUp size={16} aria-hidden="true" className={open ? 'open' : ''} />
    </button>
  </div>
}

export function Sidebar({ openLink, dashboard, openDashboard, projects, projectId, selectProject, openHome, openProject, openToken, openTwoStep, openStatus, user, logout, mobileOpen, closeMobile }) {
  return (
    <>
      {mobileOpen && <button type="button" className="nav-overlay" aria-label={t("Close project navigation")} onClick={closeMobile} />}
      <aside className={'sidebar' + (mobileOpen ? ' mobile-open' : '')}>
        <Brand openHome={openHome} />
        <button className={'project-link home-link' + (!dashboard && projectId === null ? ' current' : '')}
          aria-current={!dashboard && projectId === null ? 'page' : undefined} onClick={openHome}><Home size={17} />{t("Home")}</button>
        <button className={'project-link' + (dashboard ? ' current' : '')} aria-current={dashboard ? 'page' : undefined} onClick={openDashboard}><BarChart3 size={17} />{t("Dashboard")}</button>
        <NotificationButton openLink={openLink} Dialog={Dialog} />
        <nav className="project-nav" aria-label={t("Projects", "프로젝트", "プロジェクト")}>
          <div className="section-label"><span>{t("Projects", "프로젝트", "プロジェクト")}</span>{openProject && <button className="nav-add" aria-label={t("New project")} title={t("New project")} onClick={openProject}><Plus size={18} /></button>}</div>
          {projects?.length === 0 && <p className="nav-empty">{t("No projects yet.")}</p>}
          {projects?.map((project) => (
            <button key={project.id} title={project.name} className={'project-link' + (projectId === project.id ? ' current' : '')}
              aria-current={projectId === project.id ? 'page' : undefined} onClick={() => selectProject(project.id)}>
              <span className={'project-dot tone-' + (project.id % 6)} /><span>{project.name}{project.archived_at && t(' (archived)', ' (보관됨)', '（アーカイブ済み）')}</span>
              {projectId === project.id && <ChevronRight size={16} className="project-arrow" />}
            </button>
          ))}
        </nav>
        <AccountMenu user={user} logout={logout} openStatus={openStatus} openTwoStep={openTwoStep} openToken={openToken} />
      </aside>
    </>
  )
}
