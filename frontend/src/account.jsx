import { useState, useEffect } from 'react'
import { api } from './api'
import { t, locale } from './i18n'
import { Dialog } from './ui'
import { commentDate } from './task-detail'

export function TokenDialog({ close, onExpired }) {
  const [details, setDetails] = useState(null)
  const [token, setToken] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')

  function handleError(failure) {
    if (failure.status === 401) onExpired()
    else setError(failure.message)
  }

  useEffect(() => {
    api('/auth/token').then(setDetails).catch((failure) => {
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    })
  }, [onExpired])

  async function changeToken(method) {
    const revoking = method === 'DELETE'
    setBusy(true)
    setError('')
    setMessage('')
    try {
      const result = await api('/auth/token', revoking ? { method } : { method, body: {} })
      setDetails({ expires_at: result?.expires_at || null })
      setToken(result?.token || '')
      if (revoking) setMessage(t("API token revoked."))
    } catch (failure) {
      handleError(failure)
    } finally {
      setBusy(false)
    }
  }

  async function copyToken() {
    try {
      await navigator.clipboard.writeText(token)
      setMessage(t("API token copied."))
    } catch {
      setMessage(t("Copy the token from the field manually."))
    }
  }

  const mcpConfig = `[mcp_servers.taskline]\nurl = "${window.location.origin}/api/mcp"\nbearer_token_env_var = "TASKLINE_API_TOKEN"`

  async function copyMcpConfig() {
    try {
      await navigator.clipboard.writeText(mcpConfig)
      setMessage(t("MCP configuration copied."))
    } catch {
      setMessage(t("Copy the MCP configuration from the field manually."))
    }
  }

  return <Dialog title={t("API token")} close={() => { if (!busy) close() }}>
    <div className="form">
      <p className="muted">{t("Use this token as a Bearer token in an external tool's Authorization header. Tokens are valid for 90 days.")}</p>
      {details?.expires_at && <p className="muted">{t("Expires: ")}{commentDate.format(new Date(details.expires_at))}{t(". Issuing a new token immediately revokes the old one.")}</p>}
      {token && <div className="token-result">
        <label>{t("Issued token")}<input value={token} readOnly onFocus={(event) => event.target.select()} /></label>
        <button className="button secondary" onClick={copyToken}>{t("Copy")}</button>
        <p className="muted">{t("Copy it to your integration's secret store before closing this dialog.")}</p>
      </div>}
      {message && <p className="muted" role="status">{message}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <div className="form-actions">
        {details?.expires_at && <button className="button secondary" disabled={busy} onClick={() => changeToken('DELETE')}>{t("Revoke token")}</button>}
        {details && <button className="button primary" disabled={busy} onClick={() => changeToken('POST')}>{details.expires_at ? t("Reissue token") : t("Issue token")}</button>}
      </div>
      <details className="agent-connect-guide" open><summary>{t("External agent connection guide")}</summary>
        <ol>
          <li>{t("Save the token issued in this dialog to ")}<code>TASKLINE_API_TOKEN</code>{locale === "en-US" && " "}{t("in the agent's environment.")}</li>
          <li>{t("Select ")}<strong>Streamable HTTP</strong>{locale === "en-US" && " "}{t("in your client and register the server URL below. Select Bearer authentication and provide the stored token.")}</li>
        </ol>
        <label>{t("MCP server URL")}<input readOnly value={window.location.origin+'/api/mcp'} onFocus={event => event.target.select()}/></label>
        <label>{t("Add to Codex configuration")}<textarea value={mcpConfig} readOnly rows={3} onFocus={event => event.target.select()} /></label>
        <div><button className="button secondary" type="button" onClick={copyMcpConfig}>{t("Copy MCP configuration")}</button></div>
        <p>{t("Reload the configuration, then run the ")}<code>projects</code>{t(" tool. A list of accessible projects confirms the connection.")}</p>
        <p>{t("REST API URL: ")}<code>{window.location.origin}/api</code>{t(". Use the same token in the ")}<code>Authorization: Bearer</code>{t(" header. ")}<a href="/api/docs" target="_blank" rel="noreferrer">{t("Open API documentation")}</a></p>
      </details>
    </div>
  </Dialog>
}
