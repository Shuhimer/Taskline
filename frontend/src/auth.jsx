import { useState, useEffect } from 'react'
import { t } from './i18n'
import { api } from './api'
import { LanguagePicker } from './language-picker'
import { GitBranch, LayoutGrid, CheckCircle2 } from 'lucide-react'
import { Brand } from './ui'
import { ThemePicker } from './theme-picker'
import { MfaForm } from './two-step'

export function ResetPassword() {
  const [error, setError] = useState('')
  const [done, setDone] = useState(false)
  const [busy, setBusy] = useState(false)
  const token = new URLSearchParams(location.search).get('token') || ''
  async function submit(event) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    if (form.get('password') !== form.get('confirm')) { setError(t('The passwords do not match.', '비밀번호가 일치하지 않습니다.', 'パスワードが一致しません。')); return }
    setBusy(true)
    setError('')
    try { await api('/auth/password-reset', { method: 'POST', body: { token, password: form.get('password') } }); setDone(true) }
    catch (failure) { setError(failure.message) } finally { setBusy(false) }
  }
  return <main className="auth-page"><section className="auth-form-wrap"><LanguagePicker />
    <form className="auth-form form" onSubmit={submit}>
      <Brand />
      <h2>{t('Set a new password', '새 비밀번호 설정', '新しいパスワードを設定')}</h2>
      {done ? <><p role="status">{t('Your password was changed. Sign in with the new password.', '비밀번호를 변경했습니다. 새 비밀번호로 로그인하세요.', 'パスワードを変更しました。新しいパスワードでログインしてください。')}</p>
        <a className="button primary" href="/">{t('Sign in')}</a></> : <>
        <label>{t('New password', '새 비밀번호', '新しいパスワード')}<input type="password" name="password" autoComplete="new-password" minLength="8" maxLength="128" required /></label>
        <label>{t('Confirm password', '비밀번호 확인', 'パスワード確認')}<input type="password" name="confirm" autoComplete="new-password" minLength="8" maxLength="128" required /></label>
        {error && <p className="error" role="alert">{error}</p>}
        <button className="button primary" disabled={busy || !token}>{t('Change password', '비밀번호 변경', 'パスワードを変更')}</button></>}
    </form></section></main>
}

export function AuthScreen({ onAuth }) {
  return location.pathname === '/reset-password' ? <ResetPassword /> : <SignInScreen onAuth={onAuth} />
}

export function SignInScreen({ onAuth }) {
  const [signup, setSignup] = useState(false)
  const [requiresCode, setRequiresCode] = useState(false)
  const [authMode, setAuthMode] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [challenge, setChallenge] = useState(null)
  useEffect(() => { api('/auth/config').then((config) => { setRequiresCode(config.signup_code_required); setAuthMode(config.auth_mode || 'local') }).catch(failure => setError(failure.message)) }, [])

  async function submit(event) {
    event.preventDefault()
    const body = Object.fromEntries(new FormData(event.currentTarget))
    setBusy(true)
    setError('')
    try {
      const result = await api(signup ? '/auth/register' : '/auth/login', { method: 'POST', body })
      if (result.mfa_required) setChallenge(result.challenge); else onAuth(result)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-intro">
        <Brand />
        <div className="auth-copy">
          <h1>{t("Your team's work and progress")}<br />{t("at a glance.")}</h1>
          <p>{t("Break projects into tasks and track your team's work on the Kanban board.")}</p>
        </div>
        <div className="auth-illustration" aria-hidden="true">
          <div><span><GitBranch size={23} /></span><i /><i /></div>
          <div><span><LayoutGrid size={23} /></span><i /><i /></div>
          <div><span><CheckCircle2 size={23} /></span><i /><i /></div>
        </div>
      </section>
      <section className="auth-form-wrap">
        <LanguagePicker />
        <ThemePicker />
        {challenge ? <MfaForm challenge={challenge} onAuth={onAuth} cancel={() => setChallenge(null)} /> : <form className="auth-form form" onSubmit={submit}>
          <h2>{signup ? t("Create account") : t("Sign in")}</h2>
          <p className="muted">{signup ? t("Join your team's workspace.") : t("Sign in to your team's workspace.")}</p>
          {authMode === 'local' && <>
          {signup && <label>{t("Name")}<input name="name" autoComplete="name" maxLength="120" required /></label>}
          <label>{t("Email")}<input type="email" name="email" autoComplete="username" placeholder="name@company.com" maxLength="254" required /></label>
          <label>{t("Password")}<input type="password" name="password" autoComplete={signup ? 'new-password' : 'current-password'} placeholder={t("At least 8 characters")} minLength="8" maxLength="128" required /></label>
          {signup && requiresCode && <label>{t("Sign-up code")}<input name="signup_code" type="password" maxLength="256" required /></label>}
          {error && <p className="error" role="alert">{error}</p>}
          <button className="button primary" disabled={busy}>{signup ? t("Sign up") : t("Sign in")}</button>
          <button type="button" className="text-button" disabled={busy} onClick={() => { setSignup(!signup); setError('') }}>
            {signup ? t("Already have an account? Sign in") : t("New here? Create an account")}
          </button>
          </>}
          {(authMode === 'oidc' || authMode === 'custom') && <a className="button primary" href="/api/auth/sso/start">{t('Sign in with SSO', 'SSO로 로그인', 'SSOでログイン')}</a>}
          {!authMode && !error && <p role="status">{t('Loading sign-in options…', '로그인 설정을 불러오는 중입니다…', 'ログイン設定を読み込み中…')}</p>}
          {error && authMode !== 'local' && <p className="error" role="alert">{error}</p>}
          {!authMode && error && <button type="button" className="button secondary" onClick={() => window.location.reload()}>{t('Try again')}</button>}
        </form>}
      </section>
    </main>
  )
}
