import { Bot, LayoutGrid, Plug } from 'lucide-react'
import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { aiChanges, generationHint, useProjectAI, documentMcpStatus } from './project-ai'
import { api } from './api'
import { locale, t as tr } from './i18n'
import { AccessSelect } from './access-select'
import { LabelInput } from './project-label-controls'
import { ProjectLifecycle } from './project-lifecycle'
import { ProjectRelationships } from './project-relationships'
import { SaveForm, roleLabel } from './settings-form'
import './ai-settings.css'

function DirectoryPicker({ path, refresh, self }) {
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
  const selectedPerson = people.find(person => person.key === selected)
  const selectingSelf = selectedPerson && self && (selectedPerson.key === 'local:' + self.id || (selectedPerson.email && selectedPerson.email.toLowerCase() === self.email?.toLowerCase()))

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
      await api(path + '/members', { method: 'POST', body: { directory_key: selected, role: selectingSelf && role === 'admin' ? 'developer' : role } })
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
      <label>{tr('Project role')}<select value={selectingSelf && role === 'admin' ? 'developer' : role} onChange={event => setRole(event.target.value)}><option value="developer">{tr("Developer","개발자","開発者")}</option>{!selectingSelf && <option value="admin">{tr("Project administrator","프로젝트 관리자","プロジェクト管理者")}</option>}<option value="viewer">{tr("Viewer","뷰어","閲覧者")}</option><option value="requester">{tr("Requester","요청자","依頼者")}</option></select></label>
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

function modelResult(result, mode) {
  if (result.ok) return (mode === 'tools'
    ? tr('Tool call succeeded', '도구 호출 성공', 'ツール呼び出し成功')
    : tr('Connection successful', '연결 성공', '接続成功')) + ' · ' + result.latency_ms + ' ms'
  switch (result.reason) {
    case 'unconfigured': return tr('Ask a server administrator to configure the model.', '서버 관리자에게 모델 설정을 요청하세요.', 'サーバー管理者にモデルの設定を依頼してください。')
    case 'timeout': return tr('The model timed out. Try again.', '모델 응답 시간이 초과되었습니다. 다시 시도하세요.', '応答がタイムアウトしました。もう一度お試しください。')
    case 'invalid_response': return tr('Unexpected response. Check model compatibility.', '응답 형식이 올바르지 않습니다. 모델 호환성을 확인하세요.', '応答形式が正しくありません。モデルの互換性を確認してください。')
    case 'authentication_failed': return tr('Authentication failed. Check the API key.', '인증에 실패했습니다. API 키를 확인하세요.', '認証に失敗しました。API キーを確認してください。')
    case 'permission_denied': return tr('Access denied. Check permissions for this model.', '접근이 거부됐습니다. 모델 사용 권한을 확인하세요.', 'アクセスが拒否されました。モデルの使用権限を確認してください。')
    case 'model_or_endpoint_not_found': return tr('Model or endpoint not found. Check the model name and URL.', '모델 또는 엔드포인트가 없습니다. 모델 이름과 주소를 확인하세요.', 'モデルまたはエンドポイントが見つかりません。名前と URL を確認してください。')
    case 'rate_limited': return tr('Rate limit reached. Check the quota or try again later.', '요청 한도를 초과했습니다. 사용량 한도를 확인하거나 잠시 후 다시 시도하세요.', 'レート制限に達しました。上限を確認するか、時間をおいて再試行してください。')
    case 'provider_error': return tr('The model service returned a server error. Try again later.', '모델 서비스에서 서버 오류가 발생했습니다. 잠시 후 다시 시도하세요.', 'モデルサービスでサーバーエラーが発生しました。時間をおいて再試行してください。')
    case 'request_rejected': return tr('The model service rejected the request. Check model and tool settings.', '모델 서비스가 요청을 거부했습니다. 모델 및 도구 호출 설정을 확인하세요.', 'モデルサービスが要求を拒否しました。モデルとツールの設定を確認してください。')
    case 'tool_call_missing': return tr('The model replied without calling the test tool. Check automatic tool calling.', '모델이 테스트 도구를 호출하지 않았습니다. 자동 도구 호출 설정을 확인하세요.', 'モデルがテストツールを呼び出しませんでした。自動ツール呼び出しの設定を確認してください。')
    default: return tr('Connection failed. Check the model service URL and network.', '연결에 실패했습니다. 모델 서비스 주소와 네트워크를 확인하세요.', '接続に失敗しました。モデルサービスの URL とネットワークを確認してください。')
  }
}

function AIStatus({ settings, path }) {
  const { model_configured, worker_last_seen, index_counts: counts } = settings
  const [testing, setTesting] = useState(null)
  const [results, setResults] = useState({})
  const modes = [
    ['connection', tr('Test model connection', '모델 연결 테스트', 'モデル接続テスト')],
    ['tools', tr('Test tool calling', '도구 호출 테스트', 'ツール呼び出しテスト')],
  ]
  async function testModel(mode) {
    setTesting(mode)
    setResults(values => ({ ...values, [mode]: null }))
    try {
      const result = await api(path + '/ai-settings/test?mode=' + mode, { method: 'POST' })
      setResults(values => ({ ...values, [mode]: result }))
    } catch (failure) { setResults(values => ({ ...values, [mode]: { error: failure.message } })) }
    finally { setTesting(null) }
  }
  return <div className="ai-service">
    <div className="ai-setting-row">
      <h3>{tr('AI service status', 'AI 서비스 상태', 'AI サービスの状態')}</h3>
      <small>{model_configured ? tr('Model configured', '모델 설정됨', 'モデル設定済み') : tr('Model not configured', '모델 미설정', 'モデル未設定')}</small>
    </div>
    <small>{!model_configured ? modelResult({ reason: 'unconfigured' })
      : tr('Tests send no project data and do not execute any tool.', '테스트는 프로젝트 데이터를 보내거나 도구를 실행하지 않습니다.', 'テストはプロジェクトデータを送信せず、ツールも実行しません。')}</small>
    <div className="model-probes">{modes.map(([mode, label]) => {
      const result = results[mode]
      return <div className="model-probe" key={mode}>
        <button type="button" className="button secondary" aria-describedby={"probe-" + mode} onClick={() => testModel(mode)} disabled={!!testing || !model_configured}>{label}</button>
        <small id={"probe-" + mode} role="status" aria-atomic="true" className={result && !result.ok ? 'error' : undefined}>
          {testing === mode ? tr('Testing…', '확인 중…', '確認中…') : result ? result.error || modelResult(result, mode) : ''}
        </small>
      </div>
    })}</div>
    <small>{tr('Last worker check-in', '워커 마지막 연결', 'ワーカーの最終接続')} · {worker_last_seen
      ? <time dateTime={worker_last_seen}>{new Date(worker_last_seen).toLocaleString(locale)}</time>
      : tr('No check-in recorded', '연결 기록 없음', '接続記録なし')}</small>
    {counts && <small>{tr('Document indexing', '문서 색인', '文書のインデックス作成')} · {tr('Ready', '완료', '完了')} {counts.ready}
      {' · '}{tr('Pending', '대기 중', '待機中')} {counts.pending}
      {' · '}{tr('Failed', '실패', '失敗')} {counts.failed}
      {' · '}{tr('Storage only', '저장 전용', '保存のみ')} {counts.storage_only}</small>}
  </div>
}

export function MemberSettings({ labels, labelSuggestions, lifecycle, close, closeGuardRef, confirmDisableDocuments, tags, user, path, project, members, refresh, openGlobalMcp, projects, selectProject, initialSection = 'general' }) {
  const [section, setSection] = useState(initialSection)
  const [fieldsDirty, setDirty] = useState(false)
  const [labelDraft, setLabelDraft] = useState(null)
  const labelsDirty = labelDraft !== null && [...labelDraft].sort().join('\n') !== [...labels].sort().join('\n')
  const [generalNeedsRefresh, setGeneralNeedsRefresh] = useState(false)
  const dirty = fieldsDirty || labelsDirty || generalNeedsRefresh
  const [saving, setSaving] = useState(false)
  const [notice, setNotice] = useState(null)
  const [directoryOpen, setDirectoryOpen] = useState(false)
  const [inviteEmail, setInviteEmail] = useState('')
  const [inviteRole, setInviteRole] = useState('developer')
  const [relationshipsBusy, setRelationshipsBusy] = useState(false)
  const allowOwnerTransfer = project.direct_admin && (user.is_admin || user.id === project.owner_id)
  const invitingSelf = !project.direct_admin && inviteEmail.trim().toLowerCase() === user.email?.toLowerCase()
  const [pending, setPending] = useState(null)
  const generalForm = useRef(null)
  const documentsInput = useRef(null)
  const [accessKey, setAccessKey] = useState(0)
  const [savedLabels, setSavedLabels] = useState(null)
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
  function toggleDocuments(event) {
    const checked = event.target.checked
    setDocuments(checked === !!project.documents_enabled ? null : checked)
    // Never submit a new opt-in if the user subsequently turned documents off.
    if (!checked && aiUpdates.document_mcp_enabled === true) {
      setAiDraft({ ...aiDraft, document_mcp_enabled: false })
    }
    setNotice(null)
  }
  function toggleAI(event) {
    setAiDraft({ ...aiDraft, [event.target.name]: event.target.checked })
    setNotice(null)
  }
  const featureDirty = needsRefresh || aiDirty || roster !== !!project.roster_enabled || (project.documents_available && documents !== !!project.documents_enabled)
  function navigateTo(target) {
    if (target === 'close') close()
    else if (target === 'global-mcp') openGlobalMcp?.()
    else setSection(target)
  }
  function navigate(target) {
    if (saving || relationshipsBusy || target === section) return
    if (dirty || featureDirty) setPending(target)
    else navigateTo(target)
  }
  useEffect(() => {
    if (!closeGuardRef) return
    closeGuardRef.current = () => navigate('close')
    return () => { closeGuardRef.current = null }
  }, [closeGuardRef, dirty, featureDirty, saving, relationshipsBusy, close])
  function discard() {
    generalForm.current?.reset()
    setAccessKey(value => value + 1)
    setDirty(false)
    setLabelDraft(null)
    setGeneralNeedsRefresh(false)
    setSavedLabels(null)
    setNeedsRefresh(false)
    setRoster(null)
    setDocuments(null)
    setAiDraft({})
    const target = pending
    setPending(null)
    navigateTo(target)
  }
  async function saveAndContinue() {
    if (saving) return
    const ok = dirty ? await saveGeneral() : featureDirty ? await saveFeatures() : true
    if (!ok) { setPending(null); return }
    const target = pending
    setPending(null)
    navigateTo(target)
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
    let fieldsSaved = false
    try {
      if (fieldsDirty) {
        await api(path + '/settings', { method: 'PUT', body: {...values, public_intake: values.public_intake === 'true'} })
        form.elements.name.value = values.name.trim()
        form.elements.description.value = values.description.trim()
        setDirty(false)
        fieldsSaved = true
      }
      if (labelsDirty) {
        const saved = await api(path + '/labels', { method: 'PUT', body: { names: labelDraft } })
        setSavedLabels(saved.map(label => label.name))
        setLabelDraft(null)
      }
      // Retry reads only. Show the canonical names from the PUT until both reads succeed.
      try {
        await refresh({ fresh: true, throwOnError: true })
      } catch (failure) {
        setGeneralNeedsRefresh(true)
        setNotice({error:true, text:tr(
          'General settings were saved. Retry to reload the project and its tags.',
          '일반 설정이 저장되었습니다. 다시 시도하여 프로젝트와 태그를 새로고침하세요.',
          '一般設定を保存しました。再試行してプロジェクトとタグを再読み込みしてください。'
        ) + ' ' + failure.message})
        return false
      }
      setGeneralNeedsRefresh(false)
      setSavedLabels(null)
      setAccessKey(value => value + 1)
      setNotice({text:tr("General settings saved.")})
      return true
    } catch (error) {
      // A failed tag request must leave only the tag draft pending.
      if (fieldsSaved) await refresh()
      const prefix = fieldsSaved ? tr(
        'Project details were saved. Save again to retry the tags.',
        '프로젝트 정보가 저장되었습니다. 다시 저장하여 태그를 적용하세요.',
        'プロジェクト情報を保存しました。もう一度保存してタグの更新を再試行してください。'
      ) : ''
      setNotice({text:[prefix, error.message].filter(Boolean).join(' '), error:true})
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
      } else if (featuresSaved && documents !== !!project.documents_enabled) {
        ai.retry()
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
      {[['general',tr("General")],['members',tr("Members and permissions")],['features',tr("Features")],['relationships',tr('Relationships', '관계', '関連付け')]].map(([id,label]) =>
        <button key={id} type="button" data-initial-focus={id === initialSection ? '' : undefined} disabled={relationshipsBusy} aria-current={section === id ? 'page' : undefined} onClick={() => navigate(id)}>{label}</button>)}
    </nav>
    <section hidden={section !== 'general'}>
      <div className="general-settings-grid">
    <form id="project-general-settings" ref={generalForm} className="form" onChange={updateDirty} onSubmit={saveGeneral}>
      <fieldset disabled={saving || generalNeedsRefresh} className="general-fields">
      <label>{tr("Project name")}<input name="name" required maxLength={120} defaultValue={project.name}/></label>
      <label>{tr("Description")}<textarea aria-label={tr("Description")} placeholder={tr("Markdown supported", "Markdown 사용 가능", "Markdown 対応")} name="description" maxLength={2000} defaultValue={project.description}/></label>
      <AccessSelect key={accessKey} value={project.public_intake} />
      <LabelInput key={accessKey + ':' + (savedLabels !== null)} initial={savedLabels ?? labels} suggestions={labelSuggestions} onChange={names => { setLabelDraft(names); setNotice(null) }} />
      </fieldset>
    </form>
    <section className="general-tags" aria-label={tr("Task tags")}>
    <h3>{tr("Task tags")} <small>{tags.length}{tr("","개","件")}</small></h3>
    <SaveForm button={tr("Add tag")} submit={v=>request('/tags','POST',v)}><label>{tr("New tag name")}<input name="name" required maxLength={50}/></label></SaveForm>
    {tags.map(tag=><details key={tag.id}><summary>{tag.name}</summary>
      <SaveForm button={tr("Save tag name")} submit={v=>request('/tags/'+tag.id,'PUT',v)}><input aria-label={tr("Tag name")} name="name" required maxLength={50} defaultValue={tag.name}/></SaveForm>
      <SaveForm button={tr("Delete tag")} submit={async()=>{if(!window.confirm(tr("Remove this tag from linked tasks and delete it?"))) return false; await request('/tags/'+tag.id,'DELETE')}}/>
    </details>)}
    </section>
      </div>
    </section>
    <section hidden={section !== 'members'} className="member-settings" aria-label={tr("Project members")} tabIndex={0}>
    <details>
    <summary>{tr("Add member")}</summary>
    <button type="button" className="button secondary" aria-expanded={directoryOpen} onClick={() => setDirectoryOpen(value => !value)}>{directoryOpen ? tr('Close directory', '디렉터리 닫기', 'ディレクトリを閉じる') : tr('Choose from directory', '디렉터리에서 선택', 'ディレクトリから選択')}</button>
    {directoryOpen && <DirectoryPicker path={path} refresh={refresh} self={project.direct_admin ? null : user} />}
    <div className="member-invite"><SaveForm button={tr("Add member")} submit={v => request('/members', 'POST', v)}>
      <label>{tr("Registered account email")}<input type="email" name="email" required onChange={event => setInviteEmail(event.target.value)} /></label>
      <label>{tr("Project role")}<select name="role" value={invitingSelf && inviteRole === 'admin' ? 'developer' : inviteRole} onChange={event => setInviteRole(event.target.value)}><option value="developer">{tr("Developer","개발자","開発者")}</option>{!invitingSelf && <option value="admin">{tr("Project administrator","프로젝트 관리자","プロジェクト管理者")}</option>}<option value="viewer">{tr("Viewer","뷰어","閲覧者")}</option><option value="requester">{tr("Requester","요청자","依頼者")}</option></select></label>
    </SaveForm></div>
    </details>
    <h3>{tr("Project members")} <small>{members.length}{tr("","명","人")}</small></h3>
    <div className="project-members-scroll"><table className="settings-members project-members-table">
      <thead><tr><th scope="col">{tr("Name")}</th><th scope="col">{tr("Current permissions")}</th><th scope="col">{tr("Manage")}</th></tr></thead>
      <tbody>{members.map(m => <tr key={m.id}>
        <th scope="row" title={m.name}>{m.name}{m.id === user.id && <small>{tr(" (me)"," (나)","（自分）")}</small>}</th>
        <td><span className="member-role">{m.id === project.owner_id ? tr("Owner","소유자","オーナー") : roleLabel(m.role)}</span></td>
        <td>{m.id === project.owner_id ? '—' : <div className="member-actions">
          <SaveForm button={tr("Change role","역할 변경","役割を変更")} submit={v=>request('/members/'+m.id+'/role','PUT',{role:v.role})}>
            <select name="role" aria-label={m.name+tr(" role"," 역할"," の役割")} defaultValue={m.role}><option value="developer">{tr("Developer","개발자","開発者")}</option>{(project.direct_admin || m.id !== user.id) && <option value="admin">{tr("Project administrator","프로젝트 관리자","プロジェクト管理者")}</option>}<option value="viewer">{tr("Viewer","뷰어","閲覧者")}</option><option value="requester">{tr("Requester","요청자","依頼者")}</option></select></SaveForm>
          {allowOwnerTransfer && <SaveForm button={tr("Transfer ownership")} submit={async()=>{
            if (!window.confirm(m.name+tr(": transfer project ownership to this member?"))) return false
            await request('/owner','PUT',{user_id:m.id})
          }}/>}
          <SaveForm button={tr("Remove member","배정 해제","メンバーを解除")} submit={() => { if (!window.confirm(tr(`Remove ${m.name} from this project?`, `${m.name}님을 프로젝트에서 배정 해제할까요?`, `${m.name}をプロジェクトから解除しますか？`))) return false; return request('/members/' + m.id, 'DELETE') }} />
        </div>}</td>
      </tr>)}</tbody>
    </table></div>
    </section>
    <section hidden={section !== 'features'} className="roster-feature">
      <form id="project-feature-settings" className="form settings-form" onSubmit={saveFeatures}>
        <section className="feature-group feature-tabs">
          <h3><LayoutGrid aria-hidden="true" size={17}/>{tr('Project tabs', '프로젝트 탭', 'プロジェクトタブ')}</h3>
          <div className="feature-setting">
            <label><input type="checkbox" ref={documentsInput} name="documents" checked={documents} disabled={saving || needsRefresh || project.documents_available !== true} aria-describedby="documents-feature-help" onChange={toggleDocuments}/> {tr("Enable project documents", "프로젝트 문서 사용", "プロジェクト文書を有効にする")}</label>
            <small id="documents-feature-help">{project.documents_available === false
              ? tr('Documents are disabled on this server. Ask the server administrator to enable document storage.', '이 서버에서 문서 기능이 꺼져 있습니다. 서버 관리자에게 문서 저장소 활성화를 요청하세요.', 'このサーバーでは文書機能が無効です。サーバー管理者に文書ストレージの有効化を依頼してください。')
              : tr('Upload, search, and link project documents and use wiki pages.', '프로젝트 문서를 업로드·검색하고 연결하며 위키 페이지를 사용할 수 있습니다.', 'プロジェクト文書のアップロード・検索・関連付けと Wiki ページを利用できます。')}</small>
          </div>
          <div className="feature-setting">
            <label><input type="checkbox" name="roster" checked={roster} disabled={saving || needsRefresh} onChange={event => { setRoster(event.target.checked === !!project.roster_enabled ? null : event.target.checked); setNotice(null) }}/> {tr("Enable roster")}</label>
            <small>{tr("View and edit monthly member schedules in the last project tab.")}</small>
          </div>
        </section>
        {ai.error ? <p role="alert" className="error">{ai.error} <button type="button" className="date-link" onClick={ai.retry}>{tr('Retry', '다시 시도', '再試行')}</button></p>
          : !ai.settings ? <p role="status">{generationHint(null)}</p> : <>
            {project.role === 'admin' && <AIStatus settings={ai.settings} path={path} />}
            <section className="feature-group">
              <h3><Bot aria-hidden="true" size={18}/>{tr('Taskline assistant', 'Taskline AI 에이전트', 'Taskline アシスタント')}</h3>
              <div className="feature-setting">
                <label><input type="checkbox" name="document_ai_enabled" checked={aiValues.document_ai_enabled} disabled={saving || !ai.settings.can_manage_document_ai} aria-describedby="document-ai-help" onChange={toggleAI} />
                  {tr('Allow AI access to documents', 'AI 문서 접근 허용', 'AI の文書へのアクセスを許可する')}</label>
                <small id="document-ai-help">{tr('Document content may be sent to the configured AI provider. Only system administrators can change this setting.', '문서 내용이 설정된 AI 제공업체에 전송될 수 있습니다. 전체 관리자만 이 설정을 변경할 수 있습니다.', '文書の内容が設定済みの AI プロバイダーに送信される場合があります。システム管理者のみがこの設定を変更できます。')}</small>
              </div>
              <div className="feature-setting">
                <label><input type="checkbox" name="wiki_enabled" checked={aiValues.wiki_enabled} disabled={saving || !ai.settings.can_manage_wiki} aria-describedby="overview-ai-help" onChange={toggleAI} />
                  {tr('Enable project overview generation', '프로젝트 개요 생성 사용', 'プロジェクト概要の生成を有効にする')}</label>
                <small id="overview-ai-help">{tr('Project administrators can generate a suggestion in Documents → Wiki → Project overview and review it before publishing.', '프로젝트 관리자는 문서 → 위키 → 프로젝트 개요에서 제안을 생성하고 게시 전에 검토할 수 있습니다.', 'プロジェクト管理者は文書 → Wiki → プロジェクト概要で提案を生成し、公開前にレビューできます。')}</small>
                {overviewHint && <small className="feature-hint" role="status">{overviewHint}</small>}
              </div>
            </section>
            {typeof ai.settings.document_mcp_enabled === 'boolean' && <section className="feature-group">
              <h3><Plug aria-hidden="true" size={18}/>{tr('External integrations', '외부 연동', '外部連携')}</h3>
              <div className="feature-setting">
                <label><input name="document_mcp_enabled" type="checkbox" checked={aiValues.document_mcp_enabled}
                  aria-describedby="mcp-help mcp-status" disabled={saving || (!ai.settings.document_mcp_enabled && (!ai.settings.mcp_global_enabled || !documents || !project.documents_available))} onChange={toggleAI} />
                  {tr('Allow external MCP document access', '외부 MCP 문서 접근 허용', '外部 MCP の文書アクセスを許可')}</label>
                <small id="mcp-help">{tr('External clients use token and document permissions independently of Taskline’s assistant.', '내부 AI 설정과 별개로 외부 클라이언트의 토큰 및 문서 권한을 적용합니다.', '内部 AI の設定とは別に、外部クライアントのトークンと文書の権限が適用されます。')}</small>
                <small id="mcp-status" role="status" aria-atomic="true">{documentMcpStatus(ai.settings, project, documents, aiValues.document_mcp_enabled, needsRefresh)}</small>
                <ul className="mcp-readiness" aria-label={tr('External MCP prerequisites', '외부 MCP 동작 조건', '外部 MCP の前提条件')}>
                  <li><small>{tr('Server document storage', '서버 문서 저장소', 'サーバー文書ストレージ')} · {project.documents_available
                    ? tr('Enabled on server', '서버에서 켜짐', 'サーバーで有効')
                    : tr('Off. Ask a server administrator to enable document storage.', '꺼짐. 서버 관리자에게 문서 저장소 활성화를 요청하세요.', '無効です。サーバー管理者に有効化を依頼してください。')}</small></li>
                  <li><small>{tr('Project documents', '프로젝트 문서', 'プロジェクト文書')} · {documents
                    ? tr('On', '켜짐', '有効') : tr('Off', '꺼짐', '無効')}</small>
                    {!documents && project.documents_available && <button type="button" className="date-link" disabled={saving || needsRefresh} onClick={() => documentsInput.current?.focus()}>{tr('Go to document setting', '문서 설정으로 이동', '文書設定へ移動')}</button>}</li>
                  <li><small>{tr('Global permission', '전역 허용', '全体許可')} · {ai.settings.mcp_global_enabled
                    ? tr('Allowed', '허용됨', '許可') : tr('Blocked', '차단됨', 'ブロック中')}</small>
                    {!ai.settings.mcp_global_enabled && openGlobalMcp && <button type="button" className="date-link" disabled={saving} onClick={() => navigate('global-mcp')}>{tr('Open global MCP settings', '전역 MCP 설정 열기', '全体 MCP 設定を開く')}</button>}</li>
                  <li><small>{tr('Project permission', '프로젝트 허용', 'プロジェクト許可')} · {aiValues.document_mcp_enabled
                    ? tr('Allowed', '허용됨', '許可') : tr('Off', '꺼짐', '無効')}</small></li>
                </ul>

              </div>
            </section>}
          </>}
      </form>
      {lifecycle && project.can_manage_lifecycle && <ProjectLifecycle project={project} path={path} done={refresh} goHome={lifecycle.goHome} />}
    </section>
    <ProjectRelationships active={section === 'relationships'} project={project} projects={projects} path={path}
      canCreate={user.is_admin || user.can_create} labelSuggestions={labelSuggestions} refresh={refresh}
      openProject={selectProject} onBusyChange={setRelationshipsBusy} />
    <footer className="project-settings-footer">
      {notice && <span role={notice.error ? 'alert' : 'status'} className={notice.error ? 'error' : 'muted'}>{notice.text}</span>}
      {section === 'features' && <button type="submit" form="project-feature-settings" className="button primary" disabled={!featureDirty || saving}>{needsRefresh ? tr('Retry', '다시 시도', '再試行') : tr("Save feature settings")}</button>}
      {section === 'general' && <>
        <button type="submit" form="project-general-settings" className="button primary" disabled={!dirty || saving}>{saving ? tr("Saving…") : generalNeedsRefresh ? tr('Retry', '다시 시도', '再試行') : tr("Save")}</button>
      </>}
      <button type="button" className="button secondary" disabled={saving || relationshipsBusy} onClick={() => navigate('close')}>{tr("Close")}</button>
    </footer>
    {pending && <UnsavedSettingsDialog saving={saving} onSave={saveAndContinue} onContinue={() => setPending(null)} onDiscard={discard} />}
  </div>
}
