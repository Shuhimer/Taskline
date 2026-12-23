// Produce data for a readable review without executing or changing the proposal.
const fieldLabels = {
  task_kind: ['Task type', '태스크 유형', 'タスクの種類'],
  task_id: ['Task ID', '태스크 ID', 'タスク ID'], source_document_id: ['Source document ID', '원본 문서 ID', '元文書 ID'],
  source_revision: ['Source revision', '원본 버전', '元のバージョン'], expected_version: ['Draft edit version', '초안 수정 버전', '下書き編集バージョン'],
  expected_current_version: ['Current version ID', '현재 버전 ID', '現在のバージョン ID'],
  allow_member_visibility: ['Share task content with project members', '프로젝트 멤버에게 태스크 내용 공개', 'プロジェクトメンバーにタスク内容を公開'],
  title: ['Title', '제목', 'タイトル'], name: ['Name', '이름', '名前'], description: ['Description', '설명', '説明'],
  planned_start: ['Planned start', '계획 시작일', '予定開始日'], due_date: ['Due date', '마감일', '期限'],
  priority: ['Priority', '우선순위', '優先度'], action: ['Action', '작업', '操作'], role: ['Role', '역할', '役割'],
  email: ['Email', '이메일', 'メールアドレス'], user_id: ['User ID', '사용자 ID', 'ユーザーID'], member_id: ['Member ID', '멤버 ID', 'メンバーID'],
  parent_id: ['Parent task ID', '상위 태스크 ID', '親タスクID'], destination_project_id: ['Destination project ID', '대상 프로젝트 ID', '移動先プロジェクトID'],
  task_ids: ['Task IDs', '태스크 ID', 'タスクID'], tag_ids: ['Tag IDs', '태그 ID', 'タグID'], percent: ['Progress (%)', '진행률 (%)', '進捗率 (%)'],
  public_intake: ['Public intake', '공개 접수', '公開受付'], allowed: ['Allowed', '허용', '許可'], month: ['Month', '월', '月'],
  start: ['Start', '시작', '開始'], end: ['End', '종료', '終了'], user_ids: ['User IDs', '사용자 ID', 'ユーザーID'],
  capacity: ['Availability (%)', '근무 가능률 (%)', '勤務可能率 (%)'], roster_enabled: ['Work schedule', '근무표', '勤務表'],
  directory_key: ['Directory ID', '디렉터리 ID', 'ディレクトリID'], body: ['Comment', '댓글', 'コメント'], day: ['Date', '날짜', '日付'],
  target_id: ['Target task ID', '대상 태스크 ID', '対象タスクID'], after: ['Place after target', '대상 뒤에 배치', '対象の後に配置'],
  tasks: ['Tasks', '태스크', 'タスク'], documents_enabled: ['Documents', '문서', '文書'], enabled: ['Enabled', '활성화', '有効'],
}
const markdownActions = ['create_markdown_document', 'create_wiki_draft', 'create_document_version_markdown', 'update_wiki_draft']
const dangerous = new Set([...markdownActions, 'set_task_kind', 'regenerate_wiki', 'retry_document_index', 'link_document_task', 'unlink_document_task', 'create_task_from_document', 'reset_roster_month', 'toggle_roster_batch', 'transfer_tasks', 'transfer_owner', 'administrator_permission',
  'creation_permission', 'viewer_permission', 'project_access', 'update_project_fields', 'project_settings', 'assign_member', 'remove_member', 'member_role',
  'link_project', 'unlink_project', 'delete_task', 'delete_project_tag', 'delete_project', 'set_project_features'])
const actions = { claim: ['Claim', '가져오기', '引き受け'], release: ['Release', '반납', '担当解除'], complete: ['Complete', '완료', '完了'], reject: ['Reject', '반려', '却下'], reopen: ['Return to queue', '대기열로 복귀', '待機列に戻す'] }
const enumValues = {
  task_kind: { task: ['Regular task', '일반 태스크', '通常タスク'], group: ['Group', '분류용 그룹', 'グループ'] },
  priority: { high: ['High', '높음', '高'], normal: ['Normal', '보통', '通常'], low: ['Low', '낮음', '低'] },
  role: { admin: ['Project administrator', '프로젝트 관리자', 'プロジェクト管理者'], developer: ['Developer', '개발자', '開発者'], viewer: ['Viewer', '조회자', '閲覧者'], requester: ['Requester', '요청자', '依頼者'] },
}

export function proposalExecution(action, historyId, historyIndex) {
  if (['download_attachment', 'export_tasks'].includes(action.name)) return { kind: 'download' }
  if (['issue_token', 'revoke_token'].includes(action.name)) return { kind: 'token' }
  if (action.name === 'logout') return { kind: 'logout' }
  if (['add_attachment', 'replace_attachment'].includes(action.name)) return { kind: 'upload' }
  if (!['POST', 'PUT', 'PATCH', 'DELETE'].includes(action.method) || !Number.isSafeInteger(historyId) || historyId < 1 || !Number.isSafeInteger(historyIndex) || historyIndex < 0) return { kind: 'unavailable' }
  return { kind: 'stored', path: '/agent/history/' + historyId + '/apply', body: { index: historyIndex } }
}

export function proposalReview(action, translate) {
  const path = typeof action.path === 'string' ? action.path : ''
  const project = path.match(/\/projects\/(\d+)/)?.[1]
  const task = path.match(/\/tasks\/(\d+)/)?.[1]
  const member = path.match(/\/members\/(\d+)/)?.[1]
  const tag = path.match(/\/tags\/(\d+)/)?.[1]
  const documentId = path.match(/\/documents\/(\d+)/)?.[1]
  const wikiPageId = path.match(/\/wiki\/drafts\/(\d+)/)?.[1]
  const versionId = path.match(/\/versions\/(\d+)/)?.[1]
  const child = path.match(/\/children\/(\d+)/)?.[1]
  const targets = []
  if (project) targets.push(translate('Project', '프로젝트', 'プロジェクト') + ' #' + project)
  if (child) targets.push(translate('Child project', '하위 프로젝트', '子プロジェクト') + ' #' + child)
  if (documentId) targets.push(translate('Document', '문서', '文書') + ' #' + documentId)
  if (wikiPageId) targets.push(translate('Wiki', '위키', 'Wiki') + ' #' + wikiPageId)
  if (versionId) targets.push(translate('Version ID', '버전 ID', 'バージョン ID') + ' #' + versionId)
  if (task) targets.push(translate('Task', '태스크', 'タスク') + ' #' + task)
  if (member) targets.push(translate('Member', '멤버', 'メンバー') + ' #' + member)
  if (tag) targets.push(translate('Tag', '태그', 'タグ') + ' #' + tag)
  const format = (value, key) => {
    if (value === null) return translate('None', '없음', 'なし')
    if (value === true) return translate('Enabled', '활성화', '有効')
    if (value === false) return translate('Disabled', '비활성화', '無効')
    if (key === 'action' && actions[value]) return translate(...actions[value])
    if (enumValues[key]?.[value]) return translate(...enumValues[key][value])
    if (Array.isArray(value)) return value.map(item => typeof item === 'object' ? translate('Item', '항목', '項目') : String(item)).join(', ')
    if (typeof value === 'object') return translate('See request details', '요청 세부 정보 참조', 'リクエストの詳細を参照')
    return String(value)
  }
  const rows = []
  if (action.name === 'set_task_kind' && action.body?.base_kind) {
    rows.push({ label: translate(...fieldLabels.task_kind), before: format(action.body.base_kind, 'task_kind'), after: format(action.body.task_kind, 'task_kind') })
  } else if (action.name === 'schedule_task') {
    const schedule = action.schedule_values
    const body = action.body || {}
    const hasBase = schedule?.old != null || body.has_base === true
    for (const key of ['planned_start', 'due_date']) {
      const field = translate(...fieldLabels[key])
      const previous = schedule?.old ? schedule.old[key] : body['base_' + key]
      const next = schedule?.new ? schedule.new[key] : body[key]
      rows.push({ label: field, before: hasBase ? format(previous ?? null, key) : translate('Not provided', '제공되지 않음', '未提供'), after: format(next ?? null, key) })
    }
  } else {
    const entries = [...Object.entries(action.body || {}), ...Object.entries(action.query || {})]
    for (const [key, value] of entries) {
      if (key === 'has_base' || key.startsWith('base_')) continue
      rows.push({ label: key === 'body' && markdownActions.includes(action.name)
        ? translate('Markdown content', '마크다운 본문', 'Markdown 本文') : fieldLabels[key] ? translate(...fieldLabels[key]) : key.replaceAll('_', ' '), value: format(value, key) })
    }
  }
  return { target: targets.join(' · ') || translate('Account or workspace', '계정 또는 워크스페이스', 'アカウントまたはワークスペース'), rows, confirm: dangerous.has(action.name) || action.method === 'DELETE' }
}
