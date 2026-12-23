import React, { Suspense, lazy, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { MessageSquare, RotateCcw, X } from 'lucide-react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { api } from './api'
import { AgentResizer } from './agent-resizer'
import { t as tr } from './i18n'
import { proposalExecution, proposalReview } from './proposal-review'
import * as store from './agent-store'

const labels = {
  project_hierarchy: tr('Project hierarchy', '프로젝트 계층', 'プロジェクト階層'),
  parent_projects: tr('Parent projects', '상위 프로젝트', '親プロジェクト'),
  child_projects: tr('Child projects', '하위 프로젝트', '子プロジェクト'),
  project_rollup: tr('Combined progress', '통합 진행률', '全体の進捗'),
  inherited_permissions: tr('Inherited permissions', '상속 권한', '継承した権限'),
  link_project: tr('Link child project', '하위 프로젝트 연결', '子プロジェクトを接続'),
  unlink_project: tr('Unlink child project', '하위 프로젝트 연결 해제', '子プロジェクトの接続解除'),
  transfer_tasks: tr("Move tasks to another project", "다른 프로젝트로 태스크 이동", "タスクを別のプロジェクトへ移動"),
  toggle_roster_batch: tr("Toggle work schedule", "근무 일정 전환", "勤務予定の切り替え"),
  reset_roster_month: tr("Reset monthly schedule", "월 근무표 초기화", "月間勤務表をリセット"),
  replace_attachment: tr("Replace attachment", "첨부파일 교체", "添付ファイルを差し替え"),
  administrator_permission: tr("Change system administrator permission", "전체 관리자 권한 변경", "システム管理者権限を変更"),
  update_project_fields: tr("Update project settings", "프로젝트 설정 변경", "プロジェクト設定を変更"),
  set_task_kind: tr('Change task type', '태스크 유형 변경', 'タスクの種類を変更'),
  edit_task_text: tr("Edit task title and description", "태스크 이름과 설명 수정", "タスク名と説明を編集"),
  delete_task: tr("Delete task", "태스크 삭제", "タスクを削除"),
  edit_comment: tr("Edit comment", "댓글 수정", "コメントを編集"),
  visit_project: tr("Record project visit", "프로젝트 방문 기록", "プロジェクト訪問を記録"),
  set_progress: tr("Change progress", "진행률 변경", "進捗を変更"),
  order_task: tr("Change task order", "태스크 순서 변경", "タスク順序を変更"),
  create_tag: tr("Create tag", "태그 추가", "タグを追加"),
  rename_tag: tr("Rename tag", "태그 이름 변경", "タグ名を変更"),
  delete_project_tag: tr("Delete task tag", "작업 태그 삭제", "タスクタグを削除"),
  tag_task: tr("Add task tag", "태스크 태그 추가", "タスクにタグを追加"),
  untag_task: tr("Remove task tag", "태스크 태그 해제", "タスクのタグを解除"),
  reassign_task: tr("Change assignee", "담당자 변경", "担当者を変更"),
  transfer_owner: tr("Transfer project ownership", "프로젝트 소유권 이전", "プロジェクトの所有権を移譲"),
  member_role: tr("Change member role", "멤버 역할 변경", "メンバーの役割を変更"),
  set_availability: tr("Change availability", "근무 가능률 변경", "勤務可能率を変更"),
  set_project_features: tr("Change project features", "프로젝트 기능 변경", "プロジェクト機能を変更"),
  monthly_roster: tr('View monthly schedule', '월별 근무표 조회', '月別勤務表を表示'),
  search_knowledge: tr('Search documents, wiki and overview', '문서·위키·개요 통합 검색', '文書・Wiki・概要を検索'),
  list_project_documents: tr('List project documents', '프로젝트 문서 목록 조회', 'プロジェクト文書一覧を表示'),
  list_task_documents: tr('List linked documents', '연결 문서 조회', '関連文書を表示'),
  document_metadata: tr('Check document status and versions', '문서 상태 및 버전 조회', '文書の状態とバージョンを表示'),
  compare_document_versions: tr('Compare document versions', '문서 버전 비교', '文書のバージョンを比較'),
  document_impact: tr('Check document impact', '문서 변경 영향 확인', '文書の変更による影響を確認'),
  knowledge_relations: tr('Find linked items', '연결된 항목 찾기', '関連項目を検索'),
  overview_status: tr('Check overview generation', '개요 생성 상태 조회', '概要生成の状態を確認'),
  regenerate_wiki: tr('Generate overview suggestion', '프로젝트 개요 제안 생성', '概要の提案を生成'),
  retry_document_index: tr('Retry document indexing', '문서 색인 재시도', '文書の索引作成を再試行'),
  create_task_from_document: tr('Create task from document', '문서 기반 태스크 생성', '文書からタスクを作成'),
  link_document_task: tr('Link document to task', '태스크에 문서 연결', 'タスクに文書をリンク'),
  unlink_document_task: tr('Unlink document from task', '태스크와 문서 연결 해제', 'タスクと文書のリンクを解除'),
  create_document_version_markdown: tr('Upload new Markdown version', '새 마크다운 버전 등록', 'Markdown の新バージョンを登録'),
  wiki_draft_metadata: tr('Check wiki draft version', '위키 초안 버전 확인', 'Wiki の下書きのバージョンを確認'),
  update_wiki_draft: tr('Replace wiki draft', '위키 초안 교체', 'Wiki の下書きを置換'),
  recent_documents: tr('View recent documents', '최근 문서 조회', '最近の文書を表示'),
  search_documents: tr('Search documents', '문서 검색', '文書を検索'),
  read_document_passages: tr('Read document passages', '문서 본문 조회', '文書の本文を表示'),
  list_published_wiki_pages: tr('Find published wiki pages', '게시된 위키 검색', '公開済み Wiki を検索'),
  read_wiki_page: tr('Read wiki page', '위키 페이지 조회', 'Wiki ページを表示'),
  read_project_wiki: tr('Read project overview', '프로젝트 개요 조회', 'プロジェクト概要を表示'),
  update_roster: tr("Update work schedule", "근무 일정 변경", "勤務予定を変更"),
  roster_membership: tr("Change schedule membership", "근무표 관리 대상 변경", "勤務表の対象者を変更"),
  toggle_roster: tr("Toggle workdays", "근무일 전환", "勤務日を切り替え"),
  projects: tr("List projects"), project_workspace: tr("View tasks and schedules"), task_discussion: tr("View comments and attachments"),
  create_project: tr("Create projects"), create_task: tr("Create task","태스크 등록","タスクを登録"), import_tasks: tr("Import tasks","일괄 등록","一括登録"), change_task: tr("Change status"),
  add_comment: tr("Add comment"), schedule_task: tr("Change schedule"), move_task: tr("Change parent task"), link_tasks: tr("Link tasks"),
  unlink_tasks: tr("Unlink"), assign_member: tr("Add member"), remove_member: tr("Remove member","멤버 해제","メンバーを解除"), project_access: tr("Change visibility"),
  issue_token: tr("Create API token"), revoke_token: tr("Revoke API token"), logout: tr("Log out"),
  creation_permission: tr("Change project creation permissions"), add_attachment: tr("Attach file"), download_attachment: tr("Download attachment"),
  viewer_permission: tr('Change viewer access', '조회 권한 변경', '閲覧権限を変更'),
  delete_project: tr('Permanently delete project', '프로젝트 영구 삭제', 'プロジェクトを完全に削除'),
  create_markdown_document: tr('Save Markdown document', '마크다운 문서 저장', 'Markdown 文書を保存'),
  create_wiki_draft: tr('Create unpublished wiki draft', '미게시 위키 초안 만들기', '未公開の Wiki 下書きを作成'),
  project_report: tr('Project status report', '프로젝트 현황 보고서', 'プロジェクト状況レポート'),
  export_tasks: tr('Download task export', '태스크 내보내기 다운로드', 'タスクのエクスポートをダウンロード'),
}

function Proposal({ action, changed, record, openToken, logout, applied, onApplied, historyId, historyIndex }) {
  const [state, setState] = useState(applied ? 'done' : '')
  const [error, setError] = useState('')
  const [file, setFile] = useState(null)
  const [receipt, setReceipt] = useState(null)
  const inFlight = useRef(false)
  const execution = proposalExecution(action, historyId, historyIndex)
  const upload = execution.kind === 'upload'
  const download = execution.kind === 'download'
  const storedMutation = execution.kind === 'stored'
  const review = proposalReview(action, tr)
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(action.query || {})) {
    for (const item of Array.isArray(value) ? value : [value]) if (item != null) query.append(key, String(item))
  }
  const target = action.path + (query.size ? '?' + query.toString() : '')
  const warning = {
    set_task_kind: action.body?.task_kind === 'group'
      ? tr('Conversion removes the task’s own schedule and excludes it from workload counts.', '전환하면 자체 일정이 삭제되고 업무 집계에서 제외됩니다.', '変更すると自身の日程が削除され、業務件数から除外されます。')
      : tr('A regular task follows its subtasks’ deadlines or returns to the queue if empty.', '하위 태스크의 마감일을 따르며, 빈 그룹은 대기 태스크로 바뀝니다.', 'サブタスクの期限に従い、空のグループは未着手タスクになります。'),
    link_project: tr('Parent administrators gain access to this project and its descendants, including administrator-only documents.', '상위 관리자에게 이 프로젝트와 모든 하위 프로젝트의 관리자 전용 문서까지 공개됩니다.', '親の管理者が子孫の管理者専用文書にもアクセスできるようになります。'),
    unlink_project: tr('Only access inherited through this link is removed.', '이 연결을 통해 상속된 권한만 회수합니다.', 'この接続を通じて継承された権限のみが解除されます。'),
    create_task_from_document: tr('Project members can read the new task, even if the source is restricted.', '원본 문서의 공개 범위와 관계없이 프로젝트 멤버가 새 태스크의 내용을 볼 수 있습니다.', '元の文書に制限があってもプロジェクトメンバーが新しいタスクを閲覧できます。'),
    create_document_version_markdown: tr('The new version inherits the document audience. On public documents this includes guests.', '새 버전에는 기존 문서의 공개 범위가 적용됩니다. 전체 공개 문서라면 게스트도 볼 수 있습니다.', '新しい版は文書の公開範囲を引き継ぎます。全員に公開された文書はゲストも閲覧できます。'),
    update_wiki_draft: tr('This replaces the entire draft. Review the text before applying.', '초안 전체가 교체됩니다. 적용하기 전에 내용을 확인하세요.', '下書き全体を置き換えます。適用前に内容を確認してください。'),
  }[action.name]
  async function apply() {
    if (inFlight.current || applied || state === 'done') return
    if (execution.kind === 'unavailable') return
    if (review.confirm && !window.confirm((labels[action.name] || action.name) + '\n' + review.target + (warning ? '\n' + warning : '') + '\n\n' + tr('Apply this change? Check the target and details before continuing.', '이 변경을 적용할까요? 계속하기 전에 대상과 내용을 확인하세요.', 'この変更を適用しますか？続行する前に対象と内容を確認してください。'))) return
    if (['issue_token', 'revoke_token'].includes(action.name)) { openToken(); return }
    if (action.name === 'logout') { logout(); return }
    inFlight.current = true
    setState('busy')
    setError('')
    try {
      let result
      if (storedMutation) result = await api(execution.path, { method: 'POST', body: execution.body })
      else {
        let body = action.body ?? undefined
        if (upload) { body = new FormData(); body.append('file', file) }
        result = await api(target.slice(4), { method: action.method, body })
      }
      const destination = { create_task_from_document: 'task', create_markdown_document: 'document',
        create_document_version_markdown: 'document', create_wiki_draft: 'wiki_page', update_wiki_draft: 'wiki_page' }[action.name]
      const project = action.path.match(/^\/api(\/projects\/\d+)\//)?.[1]
      if (project && destination && result?.id) setReceipt({ ...result, href: project + '?' + destination + '=' + result.id })
      setState('done')
      onApplied(storedMutation)
      record((labels[action.name] || action.name) + tr(" applied ") + (result?.id ? '#' + result.id : ''))
      changed()
    } catch (failure) { setError((failure.status === 409 ? tr('The reviewed change could not be applied. Refresh the information and ask again. ', '검토한 변경을 적용하지 못했습니다. 정보를 새로 확인하고 다시 요청하세요. ', '確認済みの変更を適用できませんでした。情報を更新して再度依頼してください。') : '') + failure.message); setState('') }
    finally { inFlight.current = false }
  }
  return <div className="agent-proposal"><strong>{labels[action.name] || action.name}</strong>
    <p>{tr('Target', '대상', '対象')}: {review.target}</p>
    {warning && <p>{warning}</p>}
    {receipt && <a href={receipt.href}>{tr('Open result', '결과 열기', '結果を開く')} #{receipt.id}
      {receipt.edit_version && ' · ' + tr('Draft edit version', '초안 수정 버전', '下書き編集バージョン') + ' ' + receipt.edit_version}</a>}
    {!!review.rows.length && <dl>{review.rows.map((row, index) => <div key={index}><dt>{row.label}</dt><dd>{Object.hasOwn(row, 'before') ? <>{row.before} → {row.after}</> : row.value}</dd></div>)}</dl>}
    <details><summary>{tr('Request details', '요청 세부 정보', 'リクエストの詳細')}</summary><small>{action.method} {target}</small>{action.body && <pre>{JSON.stringify(action.body, null, 2)}</pre>}</details>
    {upload && <input aria-label={tr("File to attach")} type="file" onChange={e => setFile(e.target.files[0])} />}
    {execution.kind === 'unavailable' && !applied && <p className="muted">{tr('This proposal cannot be safely applied. Ask the assistant again.', '이 제안은 안전하게 적용할 수 없습니다. 에이전트에게 다시 요청하세요.', 'この提案は安全に適用できません。エージェントに再度依頼してください。')}</p>}
    {download ? <a href={target} download>{tr("Download")}</a> :
      <button className="button secondary" disabled={!!state || applied || (upload && !file) || execution.kind === 'unavailable'} onClick={apply}>{state === 'done' || applied ? tr("Applied") : state === 'busy' ? tr("Applying") : tr("Apply")}</button>}
    {error && <p role="alert" className="error">{error}</p>}
  </div>
}

function plainClick(event) {
  return event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey && !event.defaultPrevented
}

function citationHref(source) {
  if (source.kind === 'document_metadata') return '/projects/' + source.project_id + '?document=' + source.document_id + (source.superseded ? '&revision=' + source.revision + '&passage=0' : '')
  if (source.kind === 'wiki_page') return '/projects/' + source.project_id + '?wiki_page=' + source.page_id + '&wiki_page_revision=' + source.revision
  if (source.kind === 'wiki') return '/projects/' + source.project_id + '?wiki=1&wiki_revision=' + source.revision
  const query = new URLSearchParams({document: String(source.document_id), revision: String(source.revision), passage: String(source.ordinal)})
  return '/projects/' + source.project_id + '?' + query.toString()
}

const WikiMarkdown = lazy(() => import('./wiki-pages').then(module => ({ default: module.WikiMarkdown })))

function WikiCitationDialog({ source, close, trigger, navigate }) {
  const ref = useRef(null)
  const [page, setPage] = useState(null)
  const [error, setError] = useState('')
  const path = '/projects/' + source.project_id
  useLayoutEffect(() => {
    const dialog = ref.current
    dialog.showModal()
    return () => { if (dialog.open) dialog.close(); if (trigger?.isConnected) trigger.focus({preventScroll: true}) }
  }, [trigger])
  useEffect(() => {
    let live = true
    const controller = new AbortController()
    const endpoint = source.kind === 'wiki_page' ? path + '/wiki/pages/' + source.page_id + '/published' : path + '/wiki/published/' + source.page_id
    api(endpoint, {signal: controller.signal}).then(result => {
      if (!live) return
      if (result.revision !== source.revision) setError(tr('This source is no longer current.', '이 출처는 더 이상 최신 버전이 아닙니다.', 'この出典は最新ではありません。'))
      else setPage(result)
    }).catch(() => { if (live) setError(tr('This source is no longer available.', '이 출처를 더 이상 사용할 수 없습니다.', 'この出典は利用できません。')) })
    return () => { live = false; controller.abort() }
  }, [path, source])
  return <dialog ref={ref} aria-labelledby="agent-wiki-citation-title" onKeyDown={event => { if (event.key === 'Escape') event.stopPropagation() }} onCancel={event => { event.preventDefault(); event.stopPropagation(); close() }}>
    <div className="dialog-heading"><h2 id="agent-wiki-citation-title">{tr('Wiki source', '위키 출처', 'Wiki の出典')}</h2>
      <button type="button" className="icon-button" autoFocus onClick={close} aria-label={tr('Close', '닫기', '閉じる')}><X size={20}/></button></div>
    {!page && !error && <p role="status">{tr('Loading source…', '출처를 불러오는 중입니다…', '出典を読み込み中…')}</p>}
    {error && <p role="alert" className="error">{error}</p>}
    {page && <><h3>{page.title}</h3>{source.kind === 'wiki_page' ? <Suspense fallback={<p role="status">{tr('Loading source…', '출처를 불러오는 중입니다…', '出典を読み込み中…')}</p>}><WikiMarkdown path={path} body={page.content} /></Suspense> :
      <div className="agent-markdown"><Markdown remarkPlugins={[remarkGfm]} skipHtml components={{img:()=>null}}>{page.content}</Markdown></div>}
      {source.kind === 'wiki' && !!page.sources?.length && <ul>{page.sources.map(item =>
        <li key={item.label}><a href={citationHref(item)} onClick={event => {
          if (plainClick(event)) { event.preventDefault(); close(); navigate(citationHref(item)) }
        }}>[{item.label}] {tr('Document', '문서', '文書')} #{item.document_id} · {tr('Version', '버전', 'バージョン')} {item.revision}</a></li>
      )}</ul>}
      <p><a href={citationHref(source)} onClick={event => { if (plainClick(event)) { event.preventDefault(); close(); navigate(citationHref(source)) } }}>{tr('Open full wiki page', '전체 위키 페이지 열기', 'Wiki ページ全体を開く')}</a></p></>}
  </dialog>
}

function receiptText(receipts) {
  return (receipts || []).map(r => (labels[r.name] || r.name) + ' · ' + r.status + ' ' + r.path + (r.result?.id ? ' → #' + r.result.id : '')).join('\n')
}

function contextLabel(screen) {
  if (screen.view === 'home' && screen.project_display) {
    const display = {
      cards: tr('Cards', '카드', 'カード'),
      hierarchy: tr('Hierarchy', '계층', '階層'),
      graph: tr('Graph', '관계도', '関係図'),
    }[screen.project_display]
    const selected = screen.project_display === 'graph' && screen.selected_project_id &&
      tr('Selected project', '선택한 프로젝트', '選択中のプロジェクト') + ' #' + screen.selected_project_id
    return [display, selected].filter(Boolean).join(' · ')
  }
  const revision = screen.document_revision || screen.wiki_page_revision
  const version = revision && tr('Version', '버전', 'バージョン') + ' ' + revision
  if (screen.document_id) {
    const status = {
      storage_only: tr('File storage only', '파일 보관만 가능', 'ファイル保管のみ'),
      pending: tr('Queued', '대기 중', '待機中'), processing: tr('Processing', '처리 중', '処理中'),
      ready: tr('Searchable', '본문 검색 가능', '本文検索可能'), failed: tr('Extraction failed', '본문 추출 실패', '本文抽出に失敗'),
    }[screen.document_status]
    const passage = screen.passage_ordinal != null && tr('Passage', '본문 구간', '本文の区間') + ' ' + screen.passage_ordinal
    return [screen.document_title || '#' + screen.document_id, screen.document_filename !== screen.document_title && screen.document_filename, version, passage, status].filter(Boolean).join(' · ')
  }
  if (screen.project_overview) return tr('Project overview', '프로젝트 개요', 'プロジェクト概要')
  if (screen.wiki_page_id) return [tr('Published wiki page', '게시된 위키 페이지', '公開済み Wiki ページ') + ' #' + screen.wiki_page_id, version].filter(Boolean).join(' · ')
  if ('wiki_page_id' in screen) return tr('Wiki · Published pages only', '위키 · 게시된 페이지만', 'Wiki · 公開済みページのみ')
  if (screen.view === 'roster') return screen.roster_months?.join(', ')
}

function starterPrompts(screen, project, documentAccess) {
  if (screen.view === 'home' && screen.project_display === 'graph') {
    return screen.selected_project_id
      ? [tr('How is the selected project connected in this graph?', '선택한 프로젝트가 관계도에서 어떻게 연결되어 있어?', '選択中のプロジェクトはこの関係図でどのようにつながっていますか？')]
      : [tr('Summarize the projects shown in this graph.', '관계도에 표시된 프로젝트를 요약해 줘.', 'この関係図に表示されているプロジェクトを要約してください。')]
  }
  if (screen.view === 'documents' && !documentAccess) return []
  if (screen.task_id) return [tr('Summarize this task.', '이 태스크를 요약해 줘.', 'このタスクを要約して。')]
  if (screen.view === 'wbs') return [tr('Which tasks are at risk in this period?', '이 기간에 일정 지연 위험이 있는 태스크를 알려줘.', 'この期間に遅延リスクがあるタスクを教えて。')]
  if (screen.view === 'roster') return [tr('Summarize the work schedule for the visible months.', '화면에 표시된 월의 근무표를 요약해 줘.', '表示中の月の勤務予定を要約してください。')]
  if (screen.project_overview) return [tr('Summarize the published project overview.', '게시된 프로젝트 개요를 요약해 줘.', '公開済みのプロジェクト概要を要約してください。')]
  if (screen.wiki_page_id) return [tr('Summarize this published wiki page and cite it.', '게시된 이 위키 페이지를 요약하고 출처를 표시해 줘.', 'この公開済み Wiki ページを要約し、出典を示してください。')]
  if ('wiki_page_id' in screen) return [tr('List published wiki pages.', '게시된 위키 페이지를 보여 줘.', '公開済みの Wiki ページを一覧にしてください。')]
  if (screen.document_id && screen.document_status === 'ready') return [tr('Summarize this document and cite the relevant passages.', '이 문서를 요약하고 관련 본문을 인용해 줘.', 'この文書を要約し、関連する箇所を引用してください。')]
  if (screen.view === 'documents') return [tr('Which documents can I search?', '검색 가능한 문서를 알려 줘.', '検索できる文書を教えてください。')]
  return project ? [tr("Summarize work in progress by assignee."), tr("Show me upcoming deadlines.")] : [tr("Summarize the projects I can access.")]
}

function scopeLabel(screen) {
  if (screen?.include_descendants) return tr('Including subprojects', '하위 프로젝트 포함', '子プロジェクトを含む')
  const details = []
  const counts = [
    [screen.visible_project_count, tr('Projects', '프로젝트', 'プロジェクト')],
    [screen.visible_document_count, tr('Documents', '문서', '文書')],
    [screen.visible_task_count, tr('Tasks', '태스크', 'タスク')],
    [screen.done_count, tr('Done')],
    [screen.rejected_count, tr('Rejected', '반려', '却下')],
    [screen.period_task_count, tr('In period', '기간 내', '期間内')],
    [screen.selected_task_count, tr('Selected', '선택', '選択中')],
  ]
  for (const [count, label] of counts) if (count != null) details.push(label + ' ' + count)
  const filter = {
    open: tr('Open tasks', '진행 대상 태스크', '未完了のタスク'), all: tr('All tasks', '모든 태스크', 'すべてのタスク'),
    todo: tr('To do'), doing: tr('In progress'), done: tr('Done'), rejected: tr('Rejected', '반려', '却下'),
    ready: tr('Searchable', '본문 검색 가능', '本文検索可能'), pending: tr('Processing', '처리 중', '処理中'),
    failed: tr('Extraction failed', '본문 추출 실패', '本文抽出に失敗'),
    storage_only: tr('File storage only', '파일 보관만 가능', 'ファイル保管のみ'),
    recommendations: tr('Audience review', '공개 범위 검토', '公開範囲の確認'),
  }[screen.document_status_filter || screen.status]
  if (filter) details.push(filter)
  if (screen.documents_has_more) details.push(tr('More results available', '결과 더 있음', '他にも結果あり'))
  if (screen.period_start) details.push([screen.period_start, screen.period_end].filter(Boolean).join(' – '))
  if (screen.scope_task_id) details.push('#' + screen.scope_task_id)
  if (screen.mine_only) details.push(tr('Assigned to me', '내 담당', '自分の担当'))
  if (screen.leaf_only) details.push(tr('Leaf tasks only', '최하위 태스크만', '末端タスクのみ'))
  if (screen.include_closed) details.push(tr('Including closed tasks', '종료 태스크 포함', '終了タスクを含む'))
  if (screen.search) details.push('“' + screen.search + '”')
  const tags = screen.tag_ids || screen.project_label_ids
  if (tags?.length) details.push(tr('Tags', '태그', 'タグ') + ' #' + tags.join(', #'))
  return details.join(' · ')
}

function AgentScope({ config, target, refresh, failed }) {
  return <details className="agent-scope">
    <summary>{tr('Scope and tools', '범위 및 도구', '範囲とツール')} · {config
      ? config.enabled ? tr('Available', '사용 가능', '利用可能') : tr('Unavailable', '사용 불가', '利用不可')
      : failed ? tr('Check failed', '확인 실패', '確認失敗') : tr('Checking…', '확인 중…', '確認中…')}</summary>
    <p>{target}</p>
    {config?.enabled && <>
      {config.model && <p>{tr('Model', '모델', 'モデル')} · {config.model}</p>}
      <p>{config.document_access
        ? tr('Document tools can access permitted documents.', '권한이 있는 문서에 문서 도구로 접근할 수 있습니다.', '権限のある文書に文書ツールでアクセスできます。')
        : tr('Document tools are unavailable in this scope.', '이 범위에서는 문서 도구를 사용할 수 없습니다.', 'この範囲では文書ツールを利用できません。')}</p>
      <details><summary>{tr('Available tools', '사용 가능한 도구', '利用可能なツール')} · {config.tool_count ?? config.tools?.length ?? 0}</summary>
        <ul>{config.tools?.map(name => <li key={name}>{labels[name] || name}</li>)}</ul>
      </details>
    </>}
    <button type="button" className="date-link" disabled={!config && !failed} onClick={refresh}>{tr('Refresh availability', '사용 가능 여부 새로고침', '利用状況を更新')}</button>
  </details>
}

function Clarification({ turn, disabled, busy, answer, dismiss, text, setText }) {
  return <form className="agent-clarification form" onSubmit={event => { event.preventDefault(); if (!disabled && text.trim()) answer(text) }}>
    <small className="muted">{tr('Answers use the original request’s screen. Start a new request below to use this screen.', '답변은 원래 요청 화면을 기준으로 합니다. 현재 화면을 사용하려면 아래에서 새 요청을 보내세요.', '回答には元の依頼時の画面を使用します。現在の画面で依頼するには下から新規送信してください。')}</small>
    {!!turn.question.options?.length && <div className="agent-options">
      {turn.question.options.map((opt, j) => <button type="button" className="button secondary" key={j} disabled={disabled} onClick={() => answer(opt)}>{opt}</button>)}
    </div>}
    <label>{tr("Answer the question")}<textarea rows={2} maxLength={6000} value={text} disabled={busy} onChange={event => setText(event.target.value)} /></label>
    <div className="agent-options">
      <button className="button secondary" disabled={disabled || !text.trim()}>{tr('Send answer', '답변 보내기', '回答を送信')}</button>
      <button type="button" className="date-link" disabled={busy} onClick={dismiss}>{tr('Dismiss question', '질문 닫기', '質問を閉じる')}</button>
    </div>
  </form>
}

export function Assistant({ navigate, access, project, applyScreenAction, screen, viewLabel, taskTitle, visible, close, changed, openToken, logout }) {
  const [citation, setCitation] = useState(null)
  const [config, setConfig] = useState(null)
  const [statusAttempt, setStatusAttempt] = useState(0)
  const [statusFailed, setStatusFailed] = useState(false)
  const historyPath = '/agent/history' + (project?.id ? '?project_id=' + project.id : '')
  const state = useSyncExternalStore(store.subscribe, () => store.getState(historyPath))
  const elsewhere = useSyncExternalStore(store.subscribe, () => store.pendingElsewhere(historyPath))
  const { turns, ready: historyReady, loadError: historyError, busy, error, message, autoApply } = state
  const setMessage = value => store.update(historyPath, { message: value })
  const setAutoApply = value => store.update(historyPath, { autoApply: value })
  const historyRef = useRef(null)
  const inputRef = useRef(null)
  const pending = turns.at(-1)?.question
  const target = [project?.name, viewLabel, contextLabel(screen), screen.task_id && ['#' + screen.task_id, taskTitle].filter(Boolean).join(' '), scopeLabel(screen)].filter(Boolean).join(' › ')
  const refreshStatus = () => setStatusAttempt(value => value + 1)

  useEffect(() => {
    const history = historyRef.current
    if (visible && history) history.scrollTop = history.scrollHeight
  }, [turns, visible, state.retry])
  const composerReady = visible && historyReady && !!config?.enabled
  useEffect(() => {
    if (composerReady && !inputRef.current?.closest('aside')?.contains(document.activeElement)) {
      inputRef.current?.focus({ preventScroll: true })
    }
  }, [composerReady])
  useEffect(() => {
    if (!visible) return
    const controller = new AbortController()
    setConfig(null)
    setStatusFailed(false)
    api('/agent/status' + (project?.id ? '?project_id=' + project.id : ''), { signal: controller.signal }).then(result => {
      if (!controller.signal.aborted) setConfig(result)
    }).catch(() => {
      if (!controller.signal.aborted) setStatusFailed(true)
    })
    return () => controller.abort()
  }, [statusAttempt, visible, project?.id, access])
  useLayoutEffect(() => {
    setCitation(null)
    if (visible) store.refreshHistory(historyPath, access)
  }, [historyPath, access, visible])

  function openCitation(event, source) {
    if (!plainClick(event)) return
    event.preventDefault()
    if (['wiki_page', 'wiki'].includes(source.kind)) setCitation({source, trigger: event.currentTarget})
    else navigate(citationHref(source))
  }

  function submitNew() {
    if (state.retry?.body.message === message.trim() && !window.confirm(tr(
      'Send a separate request on this screen? The original may still complete and changes could be applied twice.',
      '현재 화면에서 별도 요청을 보낼까요? 원래 요청이 완료되면 변경 사항이 두 번 적용될 수 있습니다.',
      'この画面で別のリクエストを送信しますか？元のリクエストも完了すると、変更が二重に適用される可能性があります。'
    ))) return
    send(message)
  }

  const recordAction = content => store.recordAction(historyPath, content)
  const send = (text, options = {}) => { if (config?.enabled) store.send(historyPath, { text, target, ...options, projectId: project?.id, screen, applyChanges: autoApply, onScreenAction: applyScreenAction, onChanged: changed,
    failedScreenText: tr('The requested view is unavailable on the current screen or with its active filters.', '현재 화면이나 필터에서는 요청한 캘린더 보기를 적용할 수 없습니다.', '現在の画面またはフィルターでは要求された表示を適用できません。') }) }

  return <aside id="task-agent-panel" className="agent-panel" hidden={!visible} aria-labelledby="agent-heading"
    onKeyDown={e => { if (e.key === 'Escape') { e.stopPropagation(); close() } }}>
    {visible && <AgentResizer />}
    <header><div><h2 id="agent-heading"><MessageSquare size={19} /> {tr("AI agent")}</h2>
      {elsewhere > 0 && <small className="muted" role="status">{tr('Another conversation is still answering.', '다른 대화에서 응답을 생성 중입니다.', '別の会話で回答を生成中です。')}</small>}
      <small className="agent-target" title={target}>{target}</small></div>
      <div className="agent-header-actions">
        <button type="button" className="button secondary" disabled={!turns.length || busy} onClick={() => { if (window.confirm(tr('Delete this conversation and start a new one?', '이 대화를 삭제하고 새 대화를 시작할까요?', 'この会話を削除して新しい会話を始めますか？'))) store.reset(historyPath) }}>
          <RotateCcw size={15} /> {tr('New conversation', '새 대화', '新しい会話')}</button>
        <button className="icon-button" onClick={close} aria-label={tr("Close AI panel")}><X size={19} /></button></div></header>
    <AgentScope config={config} target={target} refresh={refreshStatus} failed={statusFailed} />
      {statusFailed && <p className="error" role="alert">{tr('Could not check AI availability.', 'AI 연결 상태를 확인하지 못했습니다.', 'AI の利用状況を確認できませんでした。')} <button type="button" className="date-link" onClick={refreshStatus}>{tr('Retry', '다시 시도', '再試行')}</button></p>}
      {config && !config.enabled && <p className="agent-unavailable" role="status">{tr("You can start a conversation once an administrator configures the AI connection.")}</p>}
    <div className="agent-history" ref={historyRef} tabIndex={0} role="log" aria-label={tr("Conversation history")}>
      {historyError && <p role="alert" className="error">{historyError} <button type="button" className="date-link" onClick={() => store.loadHistory(historyPath, { force: true })}>{tr('Retry history', '대화 기록 다시 불러오기', '履歴を再読み込み')}</button></p>}
      {!historyReady && !historyError && <p role="status">{tr('Loading conversation history…', '대화 기록을 불러오는 중입니다…', '会話履歴を読み込み中…')}</p>}
      {historyReady && !turns.length && !state.retry && config?.enabled && <div className="agent-starters" aria-label={tr("Suggested prompts")}>
        {project && !screen.task_id && <button className="button secondary" onClick={() => send(tr(
          'Write a project status report with progress, overdue work, workload and upcoming deadlines.',
          '프로젝트 진행 상황, 지연 업무, 담당자별 업무량과 임박한 마감 일정을 보고서로 정리해 줘.',
          '進捗、遅延、担当者別の作業量、直近の期限をまとめたプロジェクト状況レポートを作成してください。'
        ))}>{labels.project_report}</button>}
        {starterPrompts(screen, project, config.document_access).map(prompt =>
          <button key={prompt} className="button secondary" onClick={() => send(prompt)}>{prompt}</button>)}
      </div>}
      {turns.map((turn, i) => <section className={'agent-turn ' + turn.role} key={i}>
        <strong>{turn.role === 'user' ? tr("Me") : tr("AI agent")}</strong>
        {turn.role==='assistant' && turn.status !== 'pending' && turn.status !== 'failed' ? <div className="agent-markdown"><Markdown remarkPlugins={[remarkGfm]} skipHtml components={{img:()=>null,
          a: ({href, children}) => {
            const source = (turn.sources || []).find(item => citationHref(item) === href)
            return (href?.includes('document=') || href?.includes('wiki=') || href?.includes('wiki_page=')) && !source ? <span>{children}</span> : <a href={href} onClick={source ? event => openCitation(event, source) : event => { if (href?.startsWith('/projects/') && plainClick(event)) { event.preventDefault(); navigate(href) } }}>{children}</a>
          }}}>{turn.content + (turn.receipts?.length ? '\n\n' + receiptText(turn.receipts) : '')}</Markdown></div> : turn.role === 'assistant' ? null : <p>{turn.content}</p>}
        {!!turn.sources?.length && <div className="agent-sources"><strong>{tr('Sources consulted', '참고 문서', '参照した文書')}</strong><ol>
          {turn.sources.map((source, index) => <li key={index}><a href={citationHref(source)} onClick={event => openCitation(event, source)}>{source.title}{source.kind === 'document_metadata' && <> · {tr('File details', '파일 정보', 'ファイル情報')} v{source.revision}</>}{source.page ? ' · '+tr('page ', '쪽 ', 'ページ ')+source.page : ''}{source.superseded === true && !['wiki', 'wiki_page'].includes(source.kind) && <> · {tr('Previous version', '이전 버전', '以前のバージョン')}</>}</a></li>)}
        </ol></div>}
        {!!turn.tools?.length && <details><summary>{tr("Tools used")} {turn.tools.length}{tr("","건","件")}</summary>
          <ul>{turn.tools.map((tool, j) => <li key={j}>{labels[tool.name] || tool.name} · {tool.status < 300 ? tr("Succeeded") : tr("Failed: ") + tool.status}</li>)}</ul></details>}
        {turn.status === 'pending' && <p role="status" className="muted">{tr("Processing your request…")}</p>}
        {turn.status === 'failed' && <p role="alert" className="error">{turn.failure || tr('The assistant could not answer this request. Ask again.', '요청에 답하지 못했습니다. 다시 질문해 주세요.', 'このリクエストには回答できませんでした。もう一度お試しください。')}</p>}
        {turn.proposals?.map((action, j) => <Proposal key={(turn.id || i) + ':' + j} action={action} changed={changed} openToken={openToken} logout={logout}
          record={recordAction} historyId={turn.id} historyIndex={action.history_index ?? j} applied={turn.applied?.includes(action.history_index ?? j)} onApplied={serverApplied => store.markApplied(historyPath, turn, action.history_index ?? j, serverApplied)} />)}
        {turn.question && turn.id && i === turns.length - 1 && !state.retry && <Clarification key={turn.id} turn={turn}
          text={state.answer?.id === turn.id ? state.answer.text : ''}
          setText={text => store.update(historyPath, { answer: { id: turn.id, text } })}
          disabled={busy || !config?.enabled} busy={busy} answer={text => send(text, {
            answerTo: turn.id, target: tr('Answer to', '답변 대상', '回答先') + ' #' + turn.id + ' · ' + turn.content,
          })}
          dismiss={() => store.dismissQuestion(historyPath, turn.id)} />}
      </section>)}
      {state.retry && <section className="agent-turn agent-retry" role="alert">
        <p className="error">{error}</p>
        <p>{state.retry.body.message}</p>
        <small>{tr('Original target', '원래 대상', '元の対象')} · {[state.retry.target || contextLabel(state.retry.body.screen) || state.retry.body.screen.view, state.retry.body.apply_changes ? tr('Automatic changes on', '자동 적용 켜짐', '自動適用オン') : tr('Automatic changes off', '자동 적용 꺼짐', '自動適用オフ')].filter(Boolean).join(' · ')}</small>
        <div className="agent-options"><button className="button secondary" disabled={!config?.enabled || !historyReady || busy} onClick={() => send(state.retry.body.message, { retryOriginal: true })}>{tr('Retry original request', '원래 요청 다시 시도', '元のリクエストを再試行')}</button>
          <button className="date-link" onClick={() => store.update(historyPath, { retry: null, error: '' })}>{tr('Dismiss', '닫기', '閉じる')}</button></div>
      </section>}
      {citation && <WikiCitationDialog source={citation.source} trigger={citation.trigger} navigate={navigate} close={() => setCitation(null)} />}
    </div>
    <form className="form agent-composer" onSubmit={e => { e.preventDefault(); submitNew() }}>
      {error && !state.retry && <p role="alert" className="error">{error}</p>}
      <label>{pending || state.retry ? tr('New request', '새 요청', '新しいリクエスト') : tr("Message")}<textarea ref={inputRef} disabled={!composerReady} maxLength={6000} rows={3} value={message} onChange={e => setMessage(e.target.value)}
        placeholder={project ? tr("Ask about this project.") : tr('Ask about your projects.', '프로젝트에 대해 질문하세요.', 'プロジェクトについて質問してください。')}
        onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); submitNew() } }} /></label>
      <div className="agent-send"><label><input type="checkbox" checked={autoApply} aria-describedby="agent-apply-help" disabled={busy || !config?.enabled} onChange={e => setAutoApply(e.target.checked)} />{tr("Apply changes automatically")}</label>
        <button className="button primary" disabled={!config?.enabled || !historyReady || busy || !message.trim()}>{state.retry ? tr('Send as new', '새 요청으로 보내기', '新規送信') : tr("Send")}</button></div>
      <small id="agent-apply-help" className="muted">{autoApply
        ? tr('Eligible changes apply immediately. Sensitive changes still need approval.', '가능한 변경은 즉시 적용됩니다. 민감한 변경은 승인이 필요합니다.', '対象の変更は即時適用されます。重要な変更には承認が必要です。')
        : tr('Review proposed changes before applying them.', '변경 제안을 검토한 후 적용하세요.', '変更案を確認してから適用します。')}</small>
    </form>
  </aside>
}
