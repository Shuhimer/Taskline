import { useState } from 'react'
import { api } from './api'
import { t } from './i18n'
import { AccessSelect } from './management'
import { ThemePicker } from './theme-picker'
import { Home, BarChart3, Plus, ChevronRight, KeyRound, ShieldCheck, Activity, CircleHelp, LogOut } from 'lucide-react'
import { NotificationButton } from './notifications'
import { LanguagePicker } from './language-picker'
import { Avatar, Brand, Dialog } from './ui'

export function NewProject({ close, onCreate }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function submit(event) {
    event.preventDefault()
    const body = Object.fromEntries(new FormData(event.currentTarget))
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
    <Dialog title={t("New project")} close={() => { if (!busy) close() }}>
      <form className="form" onSubmit={submit}>
        <AccessSelect />
        <label>{t("Project name")}<input name="name" required maxLength="120" placeholder={t("e.g. Customer portal redesign")} autoFocus /></label>
        <label><span>{t("Description ")}<span className="muted">{t("(optional)")}</span></span><textarea placeholder={t("Markdown supported", "Markdown 사용 가능", "Markdown 対応")} name="description" maxLength="2000" rows="3" /></label>
        {error && <p className="error" role="alert">{error}</p>}
        <div className="form-actions">
          <button type="button" className="button secondary" onClick={close} disabled={busy}>{t("Cancel")}</button>
          <button className="button primary" disabled={busy}>{t("Create project")}</button>
        </div>
      </form>
    </Dialog>
  )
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
        <div className="sidebar-footer">
          <LanguagePicker />
          <ThemePicker />
          {user.is_admin && <button className="sidebar-tool" onClick={openStatus}><Activity size={18} />{t(" System status", " 시스템 상태", " システム状態")}</button>}
          {openTwoStep && <button className="sidebar-tool" onClick={openTwoStep}><ShieldCheck size={18} />{t(" Two-step verification", " 2단계 인증", " 2段階認証")}</button>}
          <button className="sidebar-tool" onClick={openToken}><KeyRound size={18} />{t(" API token")}</button>
          <a href="/api/docs" target="_blank" rel="noreferrer"><CircleHelp size={18} />{t(" API documentation")}</a>
          <div className="profile">
            <Avatar name={user.name} id={user.id} />
            <div className="profile-name"><strong>{user.name}</strong><span title={user.email}>{user.email}</span></div>
            <button className="nav-add" type="button" onClick={logout} title={t("Sign out")} aria-label={t("Sign out")}><LogOut size={17} /></button>
          </div>
        </div>
      </aside>
    </>
  )
}
