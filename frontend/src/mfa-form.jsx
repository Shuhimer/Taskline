import React, { useState } from 'react'
import { api } from './api'
import { t } from './i18n'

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
