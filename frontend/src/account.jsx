import { useState, useEffect } from 'react'
import { api } from './api'
import { t, locale } from './i18n'
import { Dialog } from './ui'
import { commentDate } from './task-detail'
import { ExecutionHistory } from './execution-history'
import { eligibleTokenTools } from './account-utils'
import './account.css'

export function TokenDialog({ close, onExpired, user }) {
  const [details, setDetails] = useState(null)
  const [token, setToken] = useState('')
  const [busy, setBusy] = useState(false)
  const [guideMessage, setGuideMessage] = useState('')
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [tab, setTab] = useState('token')
  const [scope, setScope] = useState('read')
  const [customTools, setCustomTools] = useState(false)
  const [tools, setTools] = useState(null)
  const [toolsLoading, setToolsLoading] = useState(false)
  const [toolError, setToolError] = useState('')
  const [selectedTools, setSelectedTools] = useState([])
  const [toolSearch, setToolSearch] = useState('')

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

  async function loadTools() {
    setToolsLoading(true); setToolError('')
    try { setTools(await api('/auth/token/tools')) }
    catch (failure) { if (failure.status === 401) onExpired(); else setToolError(failure.message) }
    finally { setToolsLoading(false) }
  }

  function changeScope(value) {
    setScope(value)
    if (value === 'read' && tools) {
      const allowed = new Set(eligibleTokenTools(tools, value).map(tool => tool.name))
      setSelectedTools(current => current.filter(name => allowed.has(name)))
    }
  }

  async function changeToken(method) {
    const revoking = method === 'DELETE'
    setBusy(true)
    setError('')
    setMessage('')
    try {
      const result = await api('/auth/token', revoking ? { method } : { method, body: { scope, allowed_tools: customTools ? selectedTools : null } })
      setDetails({ expires_at: result?.expires_at || null, scope: result?.scope, allowed_tools: result?.allowed_tools })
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
      setGuideMessage(t("MCP configuration copied."))
    } catch {
      setGuideMessage(t("Copy the MCP configuration from the field manually."))
    }
  }

  const availableTools = eligibleTokenTools(tools || [], scope)
  const visibleTools = availableTools.filter(tool => (tool.name + ' ' + (tool.description || '')).toLocaleLowerCase().includes(toolSearch.trim().toLocaleLowerCase()))
  const canIssue = !customTools || (!!tools && selectedTools.length > 0 && selectedTools.length <= 128 && selectedTools.every(name => availableTools.some(tool => tool.name === name)))

  return <Dialog title={t("API token")} close={() => { if (!busy) close() }}>
    <div className="account-dialog">
    <nav className="view-tabs" aria-label={t('Account tools', '계정 도구', 'アカウントツール')}><button type="button" aria-current={tab === 'token' ? 'page' : undefined} onClick={() => setTab('token')}>{t('API token', 'API 토큰', 'APIトークン')}</button><button type="button" aria-current={tab === 'history' ? 'page' : undefined} onClick={() => setTab('history')}>{t('Execution history', '실행 이력', '実行履歴')}</button></nav>
    <div key={tab} className="account-content">
    {tab === 'history' ? <ExecutionHistory isAdmin={!!user?.is_admin} onExpired={onExpired} /> : <div className="token-layout">
      <div className="token-settings">
      <section className="form token-access">
      <h3>{t('Token permissions', '토큰 권한', 'トークンの権限')}</h3>
      <p className="muted">{t("Use this token as a Bearer token in an external tool's Authorization header. Tokens are valid for 90 days.")}</p>
      {details?.expires_at && <p className="muted">{t("Expires: ")}{commentDate.format(new Date(details.expires_at))}{t(". Issuing a new token immediately revokes the old one.")}</p>}
      {details?.expires_at && <p className="muted">{t('Current scope:', '현재 범위:', '現在の範囲:')} {details.scope === 'write' ? t('Read and write', '읽기 및 쓰기', '読み取りと書き込み') : t('Read only', '읽기 전용', '読み取り専用')}{details.allowed_tools != null && ' · ' + t('Restricted tools:', '제한된 도구:', '制限されたツール:') + ' ' + details.allowed_tools.length}</p>}
      {details?.expires_at && details.allowed_tools != null && <details><summary>{t('Current allowed tools', '현재 허용된 도구', '現在許可されているツール')}</summary><ul>{details.allowed_tools.map(name => <li key={name}><code>{name}</code></li>)}</ul></details>}
      <fieldset className="token-scope"><legend>{t('New token scope', '새 토큰 범위', '新しいトークンの範囲')}</legend>
        <label><input type="radio" name="token-scope" checked={scope === 'read'} onChange={() => changeScope('read')} />{t('Read only', '읽기 전용', '読み取り専用')}</label>
        <label><input type="radio" name="token-scope" checked={scope === 'write'} onChange={() => changeScope('write')} />{t('Read and write', '읽기 및 쓰기', '読み取りと書き込み')}</label>
      </fieldset>
      <label className="token-tool-toggle"><input type="checkbox" checked={customTools} onChange={event => { setCustomTools(event.target.checked); if (event.target.checked && !tools && !toolsLoading) loadTools() }} />{t('Limit this token to selected tools', '선택한 도구로 토큰 제한', 'トークンを選択したツールに制限')}</label>
      {customTools && <section className="token-tools" aria-label={t('Allowed tools', '허용 도구', '許可するツール')}>
        <p className="muted">{t('Select 1 to 128 tools. Only tools allowed by the selected scope are shown. The restriction applies to both MCP and REST requests.', '도구를 1~128개 선택하세요. 선택한 범위에서 허용되는 도구만 표시됩니다. 이 제한은 MCP와 REST 요청 모두에 적용됩니다.', 'ツールを1〜128個選択してください。選択した範囲で許可されるツールのみ表示されます。この制限は MCP と REST の両方に適用されます。')}</p>
        <label>{t('Search tools', '도구 검색', 'ツールを検索')}<input type="search" value={toolSearch} onChange={event => setToolSearch(event.target.value)} /></label>
        {toolsLoading && <p role="status">{t('Loading tools…', '도구를 불러오는 중입니다…', 'ツールを読み込み中…')}</p>}
        {toolError && <p className="error" role="alert">{toolError} <button type="button" className="date-link" onClick={loadTools}>{t('Retry', '다시 시도', '再試行')}</button></p>}
        {tools && <><p className="muted">{t('Selected:', '선택:', '選択:')} {selectedTools.length} / 128</p><div className="token-tool-list">{visibleTools.map(tool => <label key={tool.name}><input type="checkbox" checked={selectedTools.includes(tool.name)} disabled={selectedTools.length >= 128 && !selectedTools.includes(tool.name)} onChange={event => { const checked = event.target.checked; setSelectedTools(current => checked ? [...current, tool.name] : current.filter(name => name !== tool.name)) }} /><span><strong>{tool.name}</strong> · {tool.method}{tool.description && <small>{tool.description}</small>}</span></label>)}{!visibleTools.length && <p>{t('No matching tools.', '일치하는 도구가 없습니다.', '一致するツールがありません。')}</p>}</div></>}
      </section>}
      {token && <div className="token-result">
        <label>{t("Issued token")}<input value={token} readOnly onFocus={(event) => event.target.select()} /></label>
        <button className="button secondary" onClick={copyToken}>{t("Copy")}</button>
        <p className="muted">{t("Copy it to your integration's secret store before closing this dialog.")}</p>
      </div>}
      {message && <p className="muted" role="status">{message}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <div className="form-actions">
        {details?.expires_at && <button className="button secondary" disabled={busy} onClick={() => changeToken('DELETE')}>{t("Revoke token")}</button>}
        {details && <button className="button primary" disabled={busy || !canIssue} onClick={() => changeToken('POST')}>{details.expires_at ? t("Reissue token") : t("Issue token")}</button>}
      </div>
      </section>
      <section className="token-rest">
        <h3>REST API</h3>
        <p>{t("REST API URL: ")}<code>{window.location.origin}/api</code>{t(". Use the same token in the ")}<code>Authorization: Bearer</code>{t(" header. ")}<a href="/api/docs" target="_blank" rel="noreferrer">{t("Open API documentation")}</a></p>
      </section>
      </div>
      <details className="agent-connect-guide" open><summary>{t("External agent connection guide")}</summary>
        <ol>
          <li>{t("Save the token issued in this dialog to ")}<code>TASKLINE_API_TOKEN</code>{locale === "en-US" && " "}{t("in the agent's environment.")}</li>
          <li>{t("Select ")}<strong>Streamable HTTP</strong>{locale === "en-US" && " "}{t("in your client and register the server URL below. Select Bearer authentication and provide the stored token.")}</li>
        </ol>
        <div className="form"><label>{t("MCP server URL")}<input readOnly value={window.location.origin+'/api/mcp'} onFocus={event => event.target.select()}/></label>
        <label>{t("Add to Codex configuration")}<textarea value={mcpConfig} readOnly rows={3} onFocus={event => event.target.select()} /></label>
        </div><div><button className="button secondary" type="button" onClick={copyMcpConfig}>{t("Copy MCP configuration")}</button></div>
        {guideMessage && <p className="muted" role="status">{guideMessage}</p>}
        <p>{t("Reload the configuration, then run the ")}<code>projects</code>{t(" tool. A list of accessible projects confirms the connection.")}</p>
        <p>{t('Run project_capabilities with a project ID to check access. Use tools/list to see which tools the token allows. Document and wiki tools require external MCP access in both global and project settings.', '프로젝트 ID로 project_capabilities를 실행하여 접근 권한을 확인하세요. tools/list에서 토큰에 허용된 도구를 확인할 수 있습니다. 문서와 위키 도구는 전역 권한 관리와 프로젝트 설정에서 외부 MCP 문서 접근을 모두 허용해야 합니다.', 'プロジェクト ID で project_capabilities を実行し、権限を確認します。tools/list でトークンに許可されたツールを確認できます。文書と Wiki のツールには、全体とプロジェクトの両方で外部 MCP の文書アクセスを許可する必要があります。')}</p>
      </details>
    </div>}
    </div>
    </div>
  </Dialog>
}
