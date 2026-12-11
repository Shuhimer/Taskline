import React, { useEffect, useState } from 'react'
import { api } from './api'
import { t } from './i18n'
import { Dialog } from './ui'

export function MfaForm({ challenge, onAuth, cancel }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [recovery, setRecovery] = useState(false)
  async function submit(event) {
    event.preventDefault()
    const code = new FormData(event.currentTarget).get('code')
    setBusy(true)
    setError('')
    try { onAuth(await api('/auth/login/mfa', { method: 'POST', body: { challenge, code } })) } catch (failure) { setError(failure.message) } finally { setBusy(false) }
  }
  return <form className="auth-form form" onSubmit={submit}>
    <h2>{t('Two-step verification', '2단계 인증', '2段階認証')}</h2>
    <p className="muted">{recovery
      ? t('Enter one of your recovery codes. Each code works once.', '복구 코드 하나를 입력하세요. 각 코드는 한 번만 사용할 수 있습니다.', 'リカバリーコードを1つ入力してください。各コードは1回だけ使えます。')
      : t('Enter the 6-digit code from your authenticator app.', '인증 앱에 표시된 6자리 코드를 입력하세요.', '認証アプリに表示された6桁のコードを入力してください。')}</p>
    <label>{recovery ? t('Recovery code', '복구 코드', 'リカバリーコード') : t('Verification code', '인증 코드', '認証コード')}
      <input key={String(recovery)} name="code" autoFocus required autoComplete="one-time-code" inputMode={recovery ? 'text' : 'numeric'} maxLength="40" /></label>
    {error && <p className="error" role="alert">{error}</p>}
    <button className="button primary" disabled={busy}>{t('Verify', '확인', '確認')}</button>
    <button type="button" className="text-button" onClick={() => { setRecovery(!recovery); setError('') }}>
      {recovery ? t('Use an authenticator code', '인증 앱 코드 사용', '認証アプリのコードを使う') : t('Use a recovery code', '복구 코드 사용', 'リカバリーコードを使う')}</button>
    <button type="button" className="text-button" onClick={cancel}>{t('Back to sign in', '로그인으로 돌아가기', 'サインインに戻る')}</button>
  </form>
}

export function TwoStepDialog({ close }) {
  const [state, setState] = useState(null)
  const [error, setError] = useState('')
  const [setup, setSetup] = useState(null)
  const [codes, setCodes] = useState(null)
  const [busy, setBusy] = useState(false)
  const load = () => api('/auth/totp').then(setState).catch(failure => setError(failure.message))
  useEffect(() => { load() }, [])
  async function run(action) {
    setBusy(true)
    setError('')
    try { await action() } catch (failure) { setError(failure.message) } finally { setBusy(false) }
  }
  const field = (event, name) => new FormData(event.currentTarget).get(name)
  const start = event => { event.preventDefault(); const password = field(event, 'password'); run(async () => setSetup(await api('/auth/totp/setup', { method: 'POST', body: { password } }))) }
  const enable = event => { event.preventDefault(); const code = field(event, 'code'); run(async () => { const result = await api('/auth/totp/enable', { method: 'POST', body: { code } }); setCodes(result.recovery_codes); setSetup(null); await load() }) }
  const disable = event => { event.preventDefault(); const password = field(event, 'password'); const code = field(event, 'code'); run(async () => { await api('/auth/totp', { method: 'DELETE', body: { password, code } }); await load() }) }
  return <Dialog title={t('Two-step verification', '2단계 인증', '2段階認証')} close={close}>
    <div className="two-step">
      {error && <p role="alert" className="error">{error}</p>}
      {!state && !error && <p role="status" className="muted">{t('Loading…', '불러오는 중…', '読み込み中…')}</p>}
      {state && !state.available && <p className="muted">{t('Two-step verification is not available on this server.', '이 서버에서는 2단계 인증을 사용할 수 없습니다.', 'このサーバーでは2段階認証を利用できません。')}</p>}
      {codes && <section aria-label={t('Recovery codes', '복구 코드', 'リカバリーコード')}>
        <p><strong>{t('Two-step verification is on.', '2단계 인증이 켜졌습니다.', '2段階認証が有効になりました。')}</strong> {t('Save these recovery codes now. They are shown only once and each works one time.', '복구 코드를 지금 저장하세요. 한 번만 표시되며 각 코드는 한 번만 사용할 수 있습니다.', 'このリカバリーコードを今すぐ保存してください。表示は1回だけで、各コードは1回だけ使えます。')}</p>
        <ul className="recovery-codes">{codes.map(code => <li key={code}><code>{code}</code></li>)}</ul>
        <button className="button secondary" onClick={() => setCodes(null)}>{t('I saved them', '저장했습니다', '保存しました')}</button>
      </section>}
      {state?.available && !codes && !state.enabled && !setup && <form className="form" onSubmit={start}>
        <p className="muted">{t('Ask for a code from an authenticator app each time you sign in.', '로그인할 때마다 인증 앱의 코드를 요구합니다.', 'サインインのたびに認証アプリのコードを求めます。')}</p>
        <label>{t('Password', '비밀번호', 'パスワード')}<input type="password" name="password" autoComplete="current-password" required maxLength="128" /></label>
        <button className="button primary" disabled={busy}>{t('Set up', '설정 시작', '設定を開始')}</button>
      </form>}
      {setup && <form className="form" onSubmit={enable}>
        <p>{t('Add this key to your authenticator app, then enter the code it shows.', '인증 앱에 이 키를 추가한 뒤 표시되는 코드를 입력하세요.', 'このキーを認証アプリに追加し、表示されたコードを入力してください。')}</p>
        <p><code className="totp-secret">{setup.secret.replace(/(.{4})/g, '$1 ').trim()}</code></p>
        <p><a href={setup.uri}>{t('Open in authenticator app', '인증 앱에서 열기', '認証アプリで開く')}</a></p>
        <label>{t('Verification code', '인증 코드', '認証コード')}<input name="code" required autoComplete="one-time-code" inputMode="numeric" maxLength="12" /></label>
        <button className="button primary" disabled={busy}>{t('Turn on', '켜기', '有効にする')}</button>
      </form>}
      {state?.available && !codes && state.enabled && <form className="form" onSubmit={disable}>
        <p>{t(`Two-step verification is on. Recovery codes left: ${state.recovery_codes_remaining}.`, `2단계 인증이 켜져 있습니다. 남은 복구 코드: ${state.recovery_codes_remaining}개.`, `2段階認証は有効です。残りのリカバリーコード: ${state.recovery_codes_remaining}個。`)}</p>
        <label>{t('Password', '비밀번호', 'パスワード')}<input type="password" name="password" autoComplete="current-password" required maxLength="128" /></label>
        <label>{t('Code or recovery code', '인증 코드 또는 복구 코드', '認証コードまたはリカバリーコード')}<input name="code" required autoComplete="one-time-code" maxLength="40" /></label>
        <button className="button secondary" disabled={busy}>{t('Turn off', '끄기', '無効にする')}</button>
      </form>}
    </div>
  </Dialog>
}
