import React, { useState } from 'react'
import { t as tr } from './i18n'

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

export const roleLabel = role => ({ admin: tr("Project administrator","프로젝트 관리자","プロジェクト管理者"), developer: tr("Developer","개발자","開発者"), viewer: tr("Viewer","뷰어","閲覧者"), requester: tr("Requester","요청자","依頼者") })[role] || role
