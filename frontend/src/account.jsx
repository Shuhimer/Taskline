import { useState, useEffect } from 'react'
import { api } from './api'
import { t, locale } from './i18n'
import { Dialog } from './ui'
import { commentDate } from './task-detail'
import { ExecutionHistory } from './execution-history'
import { eligibleTokenTools, expandsToken, tokenPresets } from './account-utils'
import './account.css'

export function TokenDialog({ close, onExpired, user }) {
  const [details, setDetails] = useState(null)
  const [token, setToken] = useState('')
  const [busy, setBusy] = useState(false)
  const [guideMessage, setGuideMessage] = useState('')
  const [diagnostic, setDiagnostic] = useState(null)
  const [testing, setTesting] = useState(false)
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
    api('/auth/token').then(current => {
      setDetails(current)
      if (current.expires_at) {
        setScope(current.scope)
        setCustomTools(current.allowed_tools != null)
        setSelectedTools(current.allowed_tools || [])
        if (current.allowed_tools != null) loadTools()
      }
    }).catch((failure) => {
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
    const allowedTools = customTools ? selectedTools : null
    if (!revoking && expandsToken(details, scope, allowedTools) && !window.confirm(t(
      'This replacement expands the token permissions and invalidates the old token. Continue?',
      '새 토큰은 권한을 확대하고 기존 토큰을 무효화합니다. 계속하시겠습니까?',
      '新しいトークンは権限を拡張し、古いトークンを無効にします。続行しますか？'
    ))) return
    setBusy(true)
    setDiagnostic(null)
    setError('')
    setMessage('')
    try {
      const result = await api('/auth/token', revoking ? { method } : { method, body: { scope, allowed_tools: allowedTools } })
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

  const mcpUrl = window.location.origin + '/api/mcp'
  const mcpConfig = `[mcp_servers.taskline]\nurl = "${mcpUrl}"\nbearer_token_env_var = "TASKLINE_API_TOKEN"`

  async function copyGuide(value, success) {
    try {
      await navigator.clipboard.writeText(value)
      setGuideMessage(success)
    } catch {
      setGuideMessage(t('Copy the value from its field.', '필드에서 직접 복사하세요.', 'フィールドから値をコピーしてください。'))
    }
  }

  async function testConnection() {
    setTesting(true)
    setDiagnostic(null)
    try {
      const result = await fetch('/api/auth/token/test', {
        method: 'POST', cache: 'no-store',
        headers: { 'X-Taskline-Test-Token': 'Bearer ' + token, 'Accept-Language': locale },
      })
      if (!result.ok) throw new Error(String(result.status))
      const { tools } = await result.json()
      if (!Array.isArray(tools)) throw new Error()
      setDiagnostic({ tools })
    } catch (failure) {
      setDiagnostic({ error: failure.message === '403'
        ? t('The token expired or was replaced.', '토큰이 만료되었거나 교체되었습니다.', 'トークンの期限が切れたか、更新されました。')
        : t('The connection test failed. Check that Taskline is available.', '연결 테스트에 실패했습니다. Taskline 상태를 확인하세요.', '接続テストに失敗しました。Taskline の稼働状況を確認してください。') })
    } finally {
      setTesting(false)
    }
  }

  const availableTools = eligibleTokenTools(tools || [], scope)
  const visibleTools = availableTools.filter(tool => (tool.name + ' ' + (tool.description || '')).toLocaleLowerCase().includes(toolSearch.trim().toLocaleLowerCase()))
  const unavailable = selectedTools.filter(name => !availableTools.some(tool => tool.name === name))
  const canIssue = !customTools || (!!tools && selectedTools.length > 0 && selectedTools.length <= 128 && selectedTools.every(name => availableTools.some(tool => tool.name === name) || (scope === details?.scope && details.allowed_tools?.includes(name))))

  const presetLabels = {
    taskRead: t('Read tasks', '태스크 읽기', 'タスクを読む'),
    taskWrite: t('Manage tasks', '태스크 관리', 'タスクを管理'),
    knowledge: t('Read project knowledge', '프로젝트 지식 읽기', 'プロジェクトの情報を読む'),
  }
  const allowedSuggestions = (diagnostic?.tools || details?.allowed_tools || [])
    .filter(name => ['projects', 'project_capabilities', 'search_tasks', 'search_knowledge'].includes(name))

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
      <fieldset className="token-scope" disabled={busy || !details}><legend>{t('New token scope', '새 토큰 범위', '新しいトークンの範囲')}</legend>
        <label><input type="radio" name="token-scope" checked={scope === 'read'} onChange={() => changeScope('read')} />{t('Read only', '읽기 전용', '読み取り専用')}</label>
        <label><input type="radio" name="token-scope" checked={scope === 'write'} onChange={() => changeScope('write')} />{t('Read and write', '읽기 및 쓰기', '読み取りと書き込み')}</label>
      </fieldset>
      <label className="token-tool-toggle"><input type="checkbox" disabled={busy || !details} checked={customTools} onChange={event => { setCustomTools(event.target.checked); if (event.target.checked && !tools && !toolsLoading) loadTools() }} />{t('Limit this token to selected tools', '선택한 도구로 토큰 제한', 'トークンを選択したツールに制限')}</label>
      {customTools && <section className="token-tools" aria-label={t('Allowed tools', '허용 도구', '許可するツール')}>
        <p className="muted">{t('Select 1 to 128 tools. Only tools allowed by the selected scope are shown. The restriction applies to both MCP and REST requests.', '도구를 1~128개 선택하세요. 선택한 범위에서 허용되는 도구만 표시됩니다. 이 제한은 MCP와 REST 요청 모두에 적용됩니다.', 'ツールを1〜128個選択してください。選択した範囲で許可されるツールのみ表示されます。この制限は MCP と REST の両方に適用されます。')}</p>
        {tools && <div className="token-presets" aria-label={t('Tool presets', '도구 프리셋', 'ツールのプリセット')}>
          {Object.entries(tokenPresets).map(([key, names]) => {
            const matches = names.filter(name => availableTools.some(tool => tool.name === name))
            return <button key={key} type="button" className="button secondary" disabled={busy || !matches.length || (key === 'taskWrite' && scope === 'read')} onClick={() => setSelectedTools(matches)}>
              {presetLabels[key]} ({matches.length})
            </button>
          })}
        </div>}
        {tools && unavailable.length > 0 && <p role="alert">{t('Some selected tools are currently unavailable.', '선택한 일부 도구를 현재 사용할 수 없습니다.', '選択したツールの一部は現在利用できません。')} <button type="button" className="date-link" onClick={() => setSelectedTools(selectedTools.filter(name => !unavailable.includes(name)))}>{t('Remove unavailable tools', '사용할 수 없는 도구 제거', '利用できないツールを削除')}</button></p>}
        <label>{t('Search tools', '도구 검색', 'ツールを検索')}<input type="search" value={toolSearch} onChange={event => setToolSearch(event.target.value)} /></label>
        {toolsLoading && <p role="status">{t('Loading tools…', '도구를 불러오는 중입니다…', 'ツールを読み込み中…')}</p>}
        {toolError && <p className="error" role="alert">{toolError} <button type="button" className="date-link" onClick={loadTools}>{t('Retry', '다시 시도', '再試行')}</button></p>}
        {tools && <><p className="muted">{t('Selected:', '선택:', '選択:')} {selectedTools.length} / 128</p><div className="token-tool-list">{visibleTools.map(tool => <label key={tool.name}><input type="checkbox" checked={selectedTools.includes(tool.name)} disabled={busy || (selectedTools.length >= 128 && !selectedTools.includes(tool.name))} onChange={event => { const checked = event.target.checked; setSelectedTools(current => checked ? [...current, tool.name] : current.filter(name => name !== tool.name)) }} /><span><strong>{tool.name}</strong> · {tool.method}{tool.description && <small>{tool.description}</small>}</span></label>)}{!visibleTools.length && <p>{t('No matching tools.', '일치하는 도구가 없습니다.', '一致するツールがありません。')}</p>}</div></>}
      </section>}
      {token && <div className="token-result">
        <label>{t("Issued token")}<input value={token} readOnly onFocus={(event) => event.target.select()} /></label>
        <button className="button secondary" onClick={copyToken}>{t("Copy")}</button>
        <p className="muted">{t("Copy it to your integration's secret store before closing this dialog.")}</p>
      </div>}
      {message && <p className="muted" role="status">{message}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <div className="form-actions">
        {details?.expires_at && <button className="button secondary" disabled={busy || testing} onClick={() => changeToken('DELETE')}>{t("Revoke token")}</button>}
        {details && <button className="button primary" disabled={busy || testing || !canIssue} onClick={() => changeToken('POST')}>{details.expires_at ? t("Reissue token") : t("Issue token")}</button>}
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
        <div className="form"><label>{t("MCP server URL")}<input readOnly value={mcpUrl} onFocus={event => event.target.select()}/></label>
        <label>{t("Add to Codex configuration")}<textarea value={mcpConfig} readOnly rows={3} onFocus={event => event.target.select()} /></label>
        </div><div><button className="button secondary" type="button" onClick={() => copyGuide(mcpUrl, t('MCP server URL copied.', 'MCP 서버 URL을 복사했습니다.', 'MCP サーバー URL をコピーしました。'))}>{t('Copy MCP server URL', 'MCP 서버 URL 복사', 'MCP サーバー URL をコピー')}</button>
          <button className="button secondary" type="button" onClick={() => copyGuide(mcpConfig, t("MCP configuration copied."))}>{t("Copy MCP configuration")}</button></div>
        {guideMessage && <p className="muted" role="status">{guideMessage}</p>}
        {token && <button className="button secondary" type="button" disabled={testing || busy} onClick={testConnection}>{testing
          ? t('Testing connection…', '연결 테스트 중…', '接続確認中…')
          : t('Test Taskline connection', 'Taskline 연결 테스트', 'Taskline への接続をテスト')}</button>}
        {diagnostic?.error && <p role="alert">{diagnostic.error}</p>}
        {diagnostic?.tools && <p role="status">{t('Taskline MCP responded. Available tools:', 'Taskline MCP가 응답했습니다. 사용 가능한 도구:', 'Taskline MCP が応答しました。利用できるツール数:')} {diagnostic.tools.length}. {t('Run tools/list from your external client to check its connection.', '외부 클라이언트에서 tools/list를 실행해 연결을 확인하세요.', '外部クライアントで tools/list を実行して接続を確認してください。')}</p>}
        {allowedSuggestions.length > 0 && <p>{t('Try an available tool', '사용 가능한 도구를 실행해 보세요', '利用可能なツールを試す')} {allowedSuggestions.map(name => <code key={name}>{name} </code>)}</p>}
        <p>{t('Run tools/list after connecting. Document and wiki calls also require external MCP access in both global and project settings.', '연결 후 tools/list를 실행하세요. 문서와 위키를 사용하려면 전역 권한과 프로젝트 설정에서 외부 MCP 접근을 모두 허용해야 합니다.', '接続後に tools/list を実行してください。文書と Wiki には、全体とプロジェクトの両方で外部 MCP アクセスの許可が必要です。')}</p>
      </details>
    </div>}
    </div>
    </div>
  </Dialog>
}
