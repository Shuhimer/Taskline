import React from 'react'
import { useState, useRef, useCallback, useEffect, useLayoutEffect } from 'react'
import { projectSampleCsv, readImport, validateImport, api } from './api'
import { isGroup, isWorkLeaf, progressLabel } from './task-kind'
import { t, locale } from './i18n'
import { ArrowDown, Folder, ChevronDown, Paperclip, X, Upload, MessageSquare, Link2, Plus } from 'lucide-react'
import { ScheduleFields, TaskRelations } from './task-relations'
import { TaskAutoSaveForm, TaskSaveProvider } from './task-autosave'
import { CommentBody, MentionTextarea } from './mentions'
import { TaskControls, History } from './insights'
import { ActionButtons, branchInfo } from './boards'
import { AgentButton, Avatar, Dialog, Progress, TaskStatus, priorityLabels, taskCode } from './ui'
import { Description, TaskDocuments } from './lazy'

export function TaskForm({ tags, tasks, allowParent, kind, initialParent, close, onSubmit }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [parentId, setParentId] = useState(initialParent ? String(initialParent) : '')
  const info = branchInfo(tasks)
  const isImport = kind === 'import'
  const [taskKind, setTaskKind] = useState('task')
  const group = allowParent && taskKind === 'group'

  const [preview, setPreview] = useState(null)
  const [attachments, setAttachments] = useState([])
  const selection = useRef(0)
  const creationKey = useRef(null)
  const formRef = useRef(null)
  const initialValues = useRef(null)
  const snapshot = () => JSON.stringify([...new FormData(formRef.current)].map(([key, value]) => [key, typeof value === 'string' ? value : value.name]))
  useEffect(() => { initialValues.current = snapshot() }, [])
  function closeSafely() {
    if (busy) return
    if ((attachments.length || snapshot() !== initialValues.current) && !window.confirm(t('Discard your changes?', '작성한 내용을 버릴까요?', '入力内容を破棄しますか？'))) return
    close()
  }
  function downloadSampleCsv() {
    const url = URL.createObjectURL(new Blob([projectSampleCsv(tasks, info.positions)], {type:'text/csv;charset=utf-8'}))
    const link = document.createElement('a')
    link.href = url
    link.download = 'tasks-example.csv'
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  async function previewFile(file) {
    const version = ++selection.current
    setPreview(null)
    setError('')
    if (!file) return
    try {
      const parsed = await readImport(file)
      validateImport(parsed.tasks)
      if (version === selection.current) setPreview(parsed)
    } catch (failure) {
      if (version === selection.current) setError(failure.message)
    }
  }

  async function submit(event) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setBusy(true)
    setError('')
    try {
      const body = isImport ? { ...preview } : {
        title: form.get('title'),
        description: form.get('description'),
        tag_ids: form.getAll('tag_ids').map(Number),
        ...(group ? { task_kind: 'group' } : {
          priority: form.get('priority'),
          planned_start: form.get('planned_start') || null,
          due_date: form.get('due_date') || null,
        }),
      }
      if (parentId) body.parent_id = Number(parentId)
      const files = isImport ? [] : attachments
      if (files.length > 10 || files.some(file => file.size < 1 || file.size > 10 * 1024 * 1024)) {
        throw new Error(t('Choose up to 10 nonempty attachments, each no larger than 10 MB.', '첨부파일은 최대 10개까지 선택할 수 있으며, 각 파일은 1바이트 이상 10MB 이하여야 합니다.', '添付ファイルは最大10件で、それぞれ1バイト以上10MB以下にしてください。'))
      }
      if (files.length && !creationKey.current) creationKey.current = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('')
      await onSubmit(body, files, creationKey.current)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog title={isImport ? t("Import tasks", "태스크 가져오기", "タスクをインポート") : t("New task")} close={closeSafely}>
      <form ref={formRef} className="form task-entry-form" onSubmit={submit} onChange={() => { creationKey.current = null }}>
        {isImport ? <>
          {tasks.length ? <button type="button" className="button secondary" onClick={downloadSampleCsv}><ArrowDown size={16} />{t(" Download sample CSV")}</button> :
          <a className="inline-link" href={t("/tasks-example.csv")} download><ArrowDown size={16} />{t(" Download sample CSV")}</a>}
          <p className="muted">{t("Only title is required. List parents first and use depth 0 (root), 1 (child), or 2 (grandchild) to create a hierarchy.")}</p>
          <p className="muted">{t("Enter planned_start and due_date as YYYY-MM-DD, for example 2026-12-01. Import up to 500 tasks at a time; each upload creates new tasks.")}</p>
          <p className="muted">{t('Use task_kind=group for groups and leave both dates blank.', '분류용 그룹은 task_kind에 group을 입력하고 시작일과 마감일은 비워주세요.', 'グループは task_kind に group を指定し、開始日と期限を空にしてください。')}</p>
          <label>{t("CSV or JSON file")}<input name="file" type="file" accept=".csv,.json,text/csv,application/json" required onChange={e => previewFile(e.target.files[0])} /></label>
          {preview && <p role="status" className="import-preview">{t("Importing ")}{preview.tasks.length}{t(" tasks · root tasks in file: ")}{preview.tasks.filter(t => !t.parent_key && !t.depth).length}{t(" · subtasks: ")}{preview.tasks.filter(t => t.parent_key || t.depth).length}{t(" tasks", "건", "件")}</p>}
        </> : <>
          {allowParent && <fieldset className="task-kind-choice">
            <legend className="sr-only">{t('Task type', '태스크 유형', 'タスクの種類')}</legend>
            {['task', 'group'].map(type => <label key={type}>
              <input type="radio" name="task_kind" value={type} checked={taskKind === type} onChange={() => setTaskKind(type)} />
              {type === 'group' ? <><Folder size={16} />{t('Group', '분류용 그룹', 'グループ')}</> : t('Regular task', '일반 태스크', '通常タスク')}
            </label>)}
          </fieldset>}
          {group && <small className="muted">{t('A group tracks subtask progress without its own deadline or assignee.', '자체 마감일과 담당자 없이 하위 태스크의 진행률을 집계합니다.', 'グループに期限や担当者はなく、サブタスクの進捗を集計します。')}</small>}
          <label>{t("Task title", "태스크 제목", "タスクのタイトル")}<input name="title" required maxLength="120" placeholder={t("e.g. Implement sign-in screen")} data-initial-focus /></label>
          <label>{t("Description ")}<span className="muted">{t("(optional)")}</span><textarea placeholder={t("Markdown supported", "Markdown 사용 가능", "Markdown 対応")} name="description" rows="3" maxLength="2000" /></label>
          <fieldset className="task-kind-schedule" hidden={group} disabled={group}>
            <legend className="sr-only">{t('Schedule and priority', '일정과 우선순위', '日程と優先度')}</legend>
            <ScheduleFields />
          <label>{t("Priority")}<span className="select-wrap"><select name="priority" defaultValue="normal">
            {Object.entries(priorityLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select><ChevronDown size={16} /></span></label>
          </fieldset>
          {!!tags.length && <fieldset className="new-task-tags"><legend>{t("Tags (optional)")}</legend>{tags.map(tag=><label key={tag.id}><input type="checkbox" name="tag_ids" value={tag.id}/>{tag.name}</label>)}</fieldset>}
          <div className="create-attachments"><span>{t('Attachments (optional)', '첨부파일 (선택)', '添付ファイル（任意）')}</span>
            <div className="attachment-picker-row"><label className="button secondary attachment-picker"><Paperclip size={15} />
              {t('Add files', '파일 추가', 'ファイルを追加')}<input name="attachments" type="file" multiple disabled={busy} onChange={event => {
            setError('')
            const chosen = Array.from(event.currentTarget.files)
            setAttachments(previous => [...previous, ...chosen])
            event.target.value = ''
          }}/></label>
            <small className="muted">{t('Up to 10 files, 10 MiB each.', '최대 10개 · 파일당 10 MiB', '最大10件・各10 MiBまで')}</small></div>
          {!!attachments.length && <ul className="pending-files" aria-label={t('Selected attachments', '선택한 첨부파일', '選択した添付ファイル')}>
            {attachments.map((file, index) => <li key={index}><span>{file.name}</span><button type="button" className="date-link" disabled={busy}
              aria-label={t(`Remove ${file.name}`, `${file.name} 삭제`, `${file.name}を削除`)} onClick={() => {
                creationKey.current = null
                setError('')
                setAttachments(previous => previous.filter((_, i) => i !== index))
              }}>{t('Remove', '삭제', '削除')}</button></li>)}
          </ul>}</div>
        </>}
        <label>{t("Parent task")}<span className="select-wrap"><select value={parentId} onChange={(event) => setParentId(event.target.value)}>
          <option value="">{isImport ? t("Use hierarchy from file") : t("None · root task")}</option>
          {allowParent && tasks.map((task) => <option key={task.id} value={task.id} disabled={task.is_leaf && ['doing', 'rejected'].includes(task.status)}>{info.positions.get(task.id).number} · {task.title}</option>)}
        </select><ChevronDown size={16} /></span></label>
        {error && <p className="error" role="alert">{error}</p>}
        <div className="form-actions">
          <button type="button" className="button secondary" onClick={closeSafely} disabled={busy}>{t("Cancel")}</button>
          <button className="button primary" disabled={busy || (isImport && !preview)}>{busy ? t('Saving…', '저장 중…', '保存中…') : isImport ? t("Import") : group ? t('Create group', '그룹 만들기', 'グループを作成') : t("Create task", "태스크 만들기", "タスクを作成")}</button>
        </div>
      </form>
    </Dialog>
  )
}

export const commentDate = new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short' })

export function useDiscussion(path, refresh) {
  const [discussion, setDiscussion] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const revision = useRef(0)

  const load = useCallback(async () => {
    const request = ++revision.current
    try {
      const data = await api(path + '/discussion')
      if (request === revision.current) setDiscussion(data)
    } catch (failure) {
      if (request === revision.current) setError(failure.message)
    }
  }, [path])
  useEffect(() => {
    load()
    const timer = window.setInterval(() => { if (!document.hidden) load() }, 12000)
    return () => { revision.current++; window.clearInterval(timer) }
  }, [load])

  async function submit(event, kind) {
    event.preventDefault()
    const form = event.currentTarget
    const fields = new FormData(form)
    setBusy(kind)
    setError('')
    try {
      if (kind === 'attachments' && fields.get('file').size > 10 * 1024 * 1024) {
        throw new Error(t("Attachments must be 10MB or smaller."))
      }
      await api(path + '/' + kind, {
        method: 'POST', body: kind === 'comments' ? { body: fields.get('body') } : fields,
      })
      form.reset()
      await load()
      await refresh()
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy('')
    }
  }

  return { path, refresh, discussion, busy, load, submit, error, setError }
}

export function Attachments({ user, thread }) {
  const { path, refresh, discussion, busy, load, submit, setError } = thread
  const [preview, setPreview] = useState(null)
  const [version, setVersion] = useState(0)
  const lightbox = useRef(null)
  const previewTrigger = useRef(null)
  useLayoutEffect(() => {
    if (!preview) return
    const dialog = lightbox.current
    dialog.showModal()
    return () => { dialog.close(); const trigger = previewTrigger.current; if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus({preventScroll: true}) }
  }, [preview])
  return <section className="discussion-section" aria-labelledby="attachments-heading">
      <h3 id="attachments-heading"><Paperclip size={18} />{t(" Attachments ")}<span>{discussion?.attachments.length ?? ''}</span></h3>
      {!!discussion?.attachments.length && <ul className="attachment-list">{discussion.attachments.map((file) => (
        <li key={file.id}>
          {file.preview_candidate && <button key={file.preview_revision + '-' + version} type="button" className="attachment-preview-button"
            aria-label={t('Preview image', '이미지 미리보기', '画像をプレビュー') + ': ' + file.filename}
            onClick={e => { previewTrigger.current = e.currentTarget; setPreview(file) }}>
            <img src={'/api' + path + '/attachments/' + file.id + '/preview?size=thumb&v=' + file.preview_revision + '-' + version}
              alt="" loading="lazy" onError={e => { e.currentTarget.parentElement.hidden = true }}/>
          </button>}
          <a href={'/api' + path + '/attachments/' + file.id} download>{file.filename}</a><small>{file.size_bytes < 1024 ? file.size_bytes + ' B' : (file.size_bytes / 1024).toLocaleString(locale, { maximumFractionDigits: 1 }) + ' KB'} · {file.uploader_name}</small>
          {file.uploaded_by === user.id && <details><summary>{t("Replace file")}</summary><form onSubmit={async e=>{
            e.preventDefault()
            const form=e.currentTarget
            try { await api(path+'/attachments/'+file.id,{method:'PUT',body:new FormData(form)}); form.reset(); setVersion(v => v + 1); await load(); await refresh() }
            catch(failure){setError(failure.message)}
          }}><input type="file" name="file" required aria-label={t("Replacement file")}/><button className="button secondary">{t("Save replacement")}</button></form></details>}</li>
      ))}</ul>}
      {preview && <dialog ref={lightbox} className="attachment-lightbox" aria-label={t('Image preview', '이미지 미리보기', '画像プレビュー')} onCancel={e => { e.preventDefault(); e.stopPropagation(); setPreview(null) }}>
        <button type="button" className="attachment-lightbox-close" onClick={() => setPreview(null)} aria-label={t('Close image preview', '이미지 미리보기 닫기', '画像プレビューを閉じる')} autoFocus><X size={24}/></button>
        <img src={'/api' + path + '/attachments/' + preview.id + '/preview?v=' + version} alt={preview.filename}/>
      </dialog>}
      <form className="attachment-form" onSubmit={(event) => submit(event, 'attachments')}>
        <input name="file" type="file" aria-label={t("File to attach")} required />
        <button className="button secondary" disabled={!!busy}><Upload size={16} />{t(" Attach")}</button>
      </form>
    </section>
}

export function Comments({ user, thread }) {
  const { path, refresh, discussion, busy, load, submit } = thread
  return <section className="discussion-section" aria-labelledby="comments-heading">
      <h3 id="comments-heading"><MessageSquare size={18} />{t(" Comments ")}<span>{discussion?.comments.length ?? ''}</span></h3>
      {discussion && (!discussion.comments.length ? <p className="muted">{t("No comments yet.")}</p> :
        <ul className="comment-list">{discussion.comments.map((comment) => (
          <li key={comment.id}><Avatar name={comment.author_name} id={comment.author_id} /><div>
            <div className="comment-meta"><strong>{comment.author_name}</strong><time dateTime={comment.created_at}>{commentDate.format(new Date(comment.created_at))}</time></div>
            <CommentBody body={comment.body} />
            {comment.author_id === user.id && <details><summary>{t("Edit comment", "댓글 수정", "コメントを編集")}</summary><TaskAutoSaveForm submit={async v=>{
              await api(path+'/comments/'+comment.id,{method:'PUT',body:{body:v.body}}); await load(); await refresh()
            }}><MentionTextarea base={path} name="body" aria-label={t("Edit comment", "수정할 댓글", "編集するコメント")} defaultValue={comment.body} required maxLength={2000}/></TaskAutoSaveForm></details>}
          </div></li>
        ))}</ul>)}
      <form className="form comment-form" onSubmit={(event) => submit(event, 'comments')}>
        <MentionTextarea base={path} name="body" aria-label={t("Comment")} placeholder={t("Leave a comment. Type @ to mention someone.", "댓글을 남겨 주세요. @로 사람을 언급할 수 있습니다.", "コメントを入力してください。@で人をメンションできます。")} required maxLength="2000" rows="2" />
        <button className="button primary" disabled={!!busy}>{t("Post comment")}</button>
      </form>
    </section>
}

export function TaskDetails({ data, tasks, info, openTask, refresh, task, user, close, newTask, onAction, onTransfer, busy, path, actionNotice, agentOpen, openAgent }) {
  const thread = useDiscussion(path + '/tasks/' + task.id, refresh)
  const saveRegistry = useRef(new Set())
  const closing = useRef(false)
  async function afterSaves(action, leaving = true) {
    if (closing.current) return
    const comment = document.querySelector('.comment-form textarea')
    if (leaving && comment?.value.trim() && !window.confirm(t('Discard your unposted comment?', '작성 중인 댓글을 버릴까요?', '未投稿のコメントを破棄しますか？'))) return
    closing.current = true
    try {
      for (const flush of [...saveRegistry.current]) {
        if (!await flush()) return
      }
      await action()
    } finally { closing.current = false }
  }
  const closeSafely = () => { void afterSaves(close) }

  const [saving,setSaving] = useState(false)
  const [saveNote,setSaveNote] = useState(null)
  async function saveField(field, body) {
    setSaving(true)
    setSaveNote(null)
    try {
      await api(path+'/tasks/'+task.id+'/'+field,{method:'PUT',body})
      await refresh({ fresh: true, throwOnError: true })
      setSaveNote({text:t("Saved.")})
    } catch(error) { setSaveNote({text:error.message,error:true}) }
    finally {setSaving(false)}
  }
  const group = isGroup(task)
  const [review, setReview] = useState(null)
  const reviewing = review && review.task_kind === task.task_kind
  const kindPath = path + '/tasks/' + task.id
  const activeLeaf = isWorkLeaf(task) && task.status === 'doing'
  const mayConvert = !user.guest && data.project.role === 'admin' && !task.recurring_rule_id &&
    (group || !task.is_leaf || (task.status === 'todo' && !task.assignee_id))
  async function changeKind() {
    setSaving(true)
    setSaveNote(null)
    try {
      // A pending edit can advance kind_version during the flush. Only submit
      // the version whose consequences the administrator has reviewed.
      if (!reviewing) {
        const latest = await api(kindPath, { fresh: true })
        if (latest.task_kind !== task.task_kind) {
          await refresh({ fresh: true, throwOnError: true })
          setSaveNote({error:true, text:t('Someone else changed this task first.')})
          return
        }
        setReview(latest)
        return
      }
      await api(kindPath + '/kind', { method:'PUT', body:{
        task_kind: group ? 'task' : 'group', base_kind:review.task_kind, base_version:review.kind_version,
      } })
      setReview(null)
      await refresh({ fresh: true, throwOnError: true })
      setSaveNote({text:t("Saved.")})
    } catch (error) {
      setReview(null)
      if (error.status === 409) await refresh({ fresh:true })
      setSaveNote({error:true, text:error.message})
    } finally { setSaving(false) }
  }
  function conversionMessage(task) {
    const prior = [task.planned_start, task.due_date].filter(Boolean).join(' – ')
    const warning = group
      ? task.is_leaf
        ? t('Convert this group to an unscheduled task in the queue?', '이 그룹을 일정이 없는 대기 태스크로 전환할까요?', 'このグループを日程未定の未着手タスクに変更しますか？')
        : t('Convert to a regular parent task? Its deadline will follow its subtasks.', '일반 상위 태스크로 전환할까요? 하위 태스크에 따라 마감일이 설정됩니다.', '通常の親タスクに変更しますか？サブタスクから期限を設定します。')
      : t('Convert to a group? This clears its dates and priority and excludes it from workload counts. Subtasks and files will be kept.', '분류용 그룹으로 전환할까요? 자체 일정과 우선순위를 지우고 업무 집계에서 제외합니다. 하위 태스크와 첨부는 유지됩니다.', 'グループに変更しますか？自身の日程と優先度は削除され、業務件数から除外されます。サブタスクと添付は保持されます。')
    const parent = tasks.find(item => item.id === task.parent_id)
    const impact = parent && t(`Recalculate the branch under “${parent.title}”.`,
      `‘${parent.title}’ 아래의 집계를 다시 계산합니다.`, `「${parent.title}」配下を再集計します。`)
    return [task.title, warning, prior, impact].filter(Boolean).join(' · ')
  }
  const [copyStatus, setCopyStatus] = useState('')
  const shareUrl = new URL(path + '?task=' + task.id, location.origin).href
  async function copyLink() {
    try {
      await navigator.clipboard.writeText(shareUrl)
      setCopyStatus('copied')
    } catch { setCopyStatus('manual') }
  }
  const [fullHistory, setFullHistory] = useState(false)
  return (
    <TaskSaveProvider registry={saveRegistry.current}><Dialog title={<span className={task.overdue ? 'overdue-title' : undefined}>{task.title}</span>} close={closeSafely} agentAccessible={!!agentOpen}
      headerAction={<><AgentButton expanded={agentOpen} openAgent={openAgent} /><button className="icon-button task-share" title={t("Copy task link")} aria-label={t("Copy task link")} onClick={copyLink}><Link2 size={18}/></button></>}>
      <div className="task-detail-body">
      <div className="detail-labels">
        {copyStatus === 'copied' && <small role="status">{t("Copied.")}</small>}
        {copyStatus === 'manual' && <input aria-label={t("Task sharing link")} readOnly value={shareUrl} autoFocus onFocus={e => e.target.select()} />}
        <span className="task-code">{taskCode(task.id)}</span>
        {group && <span className="group-badge"><Folder size={15}/>{t('Group', '분류용 그룹', 'グループ')}</span>}
        <TaskStatus status={task.status} task={task} />
        {actionNotice && !actionNotice.error && <small role="status">{actionNotice.message}</small>}
        {data.tags.filter(tag => task.tag_ids.includes(tag.id)).map(tag => <span className="detail-tag" key={tag.id}>{tag.name}</span>)}
        {mayConvert && !reviewing && <button type="button" className="button secondary convert-kind"
          disabled={saving || busy} onClick={() => { void afterSaves(changeKind, false) }}>
          {group ? t('Convert to task', '일반 태스크로 전환', '通常タスクに変更') : t('Convert to group', '분류용 그룹으로 전환', 'グループに変更')}
        </button>}
      </div>
      {mayConvert && reviewing && <div className="kind-review">
        <span role="status">{conversionMessage(review)}</span>
        <button type="button" className="button secondary" disabled={saving} onClick={() => setReview(null)}>{t('Cancel')}</button>
        <button type="button" className="button primary" disabled={saving || busy}
          onClick={() => { void afterSaves(changeKind, false) }}>{t('Confirm conversion', '전환 확인', '変更を確定')}</button>
      </div>}
      <div className="task-overview">
      {group ? <dl className="task-facts group-facts">
        <div><dt>{t("Progress")}</dt><dd>{task.progress != null && <Progress value={task.progress} label={t("Task progress")} />}{progressLabel(task)}</dd></div>
        <div><dt>{t('Completed tasks', '완료한 업무', '完了タスク')}</dt><dd>{task.completed} / {task.total}</dd></div>
      </dl> : <><dl className="task-facts">
        <div><dt>{t("Assignee")}</dt><dd>{activeLeaf && data.project.role==='admin' ? <select aria-label={t("Change assignee")} value={task.assignee_id} disabled={saving}
          onChange={e=>saveField('assignee',{user_id:Number(e.target.value)})}>{data.members.map(m=><option key={m.id} value={m.id}>{m.name}</option>)}</select> : task.assignee_name || t("Unassigned")}</dd></div>
        {task.status !== 'rejected' && <div><dt>{t("Progress")}</dt><dd><Progress value={task.progress} label={t("Task progress")} />{activeLeaf && !user.guest && task.assignee_id===user.id ?
          <select aria-label={t("Change progress")} value={task.progress} disabled={saving} onChange={e=>saveField('progress',{percent:Number(e.target.value)})}>
            {Array.from({length:11},(_,i)=><option key={i} value={i*10}>{i*10}%{i===10?t(' · Done'):''}</option>)}</select> : Math.round(task.progress)+'%'}</dd>
          {!task.is_leaf && <small>{task.completed} / {task.total}{t(" completed")}</small>}</div>}
        {user.guest && <><div><dt>{t("Planned start")}</dt><dd>{task.planned_start || t("Not set")}</dd></div>
        <div><dt>{t("Due date")}</dt><dd>{task.due_date || t("Not set")}{task.overdue && t(' · Overdue')}</dd></div></>}
      </dl>
      {!user.guest && <div className="detail-schedule">
        <TaskAutoSaveForm current={{ planned_start: task.planned_start || '', due_date: task.due_date || '' }} reload={() => refresh({fresh: true, throwOnError: true})} submit={async (values, base) => {
          const body = { planned_start: values.planned_start || null, due_date: values.due_date || null }
          if (base) Object.assign(body, { has_base: true, base_planned_start: base.planned_start || null, base_due_date: base.due_date || null })
          await api(path + '/tasks/' + task.id + '/schedule', { method: 'PUT', body })
          await refresh()
        }}><ScheduleFields task={task} /></TaskAutoSaveForm>
        {task.overdue && <small>{t("Overdue", "마감 지연", "期限超過")}</small>}
      </div>}</>}
      </div>
      {saveNote && <small className={saveNote.error ? 'error' : undefined} role={saveNote.error ? 'alert' : 'status'}>{saveNote.text}</small>}
      <div className="task-detail-layout"><section className="details detail-main" aria-label={t("Task information")} tabIndex={0}>
        <h3>{t("Description")}</h3>
        <Description className="detail-description">{task.description || t("No description provided.")}</Description>
        {!user.guest && <details><summary>{t("Edit title and description")}</summary><TaskAutoSaveForm current={{ title: task.title, description: task.description }} reload={() => refresh({fresh: true, throwOnError: true})} submit={async (v, base)=>{
          const body = base ? { ...v, base_title: base.title, base_description: base.description } : v
          await api(path+'/tasks/'+task.id+'/text',{method:'PUT',body}); await refresh()
        }}><label>{t("Task name")}<input name="title" required maxLength={120} defaultValue={task.title}/></label>
        <label>{t("Description")}<textarea placeholder={t("Markdown supported", "Markdown 사용 가능", "Markdown 対応")} name="description" maxLength={2000} defaultValue={task.description}/></label></TaskAutoSaveForm></details>}
        <Attachments user={user} thread={thread} />
        {data.project.documents_enabled && (!user.guest || user.viewer) && <React.Suspense fallback={null}><TaskDocuments key={task.id} path={path} task={task} readOnly={!!user.viewer} /></React.Suspense>}
        {thread.error && <p className="error" role="alert">{thread.error}</p>}
        {!group && <div className="schedule-summary">{t("Actual start ")}{task.started_at ? commentDate.format(new Date(task.started_at)) : '—'}{t("  · Actual end ")}{task.ended_at ? commentDate.format(new Date(task.ended_at)) : '—'}</div>}
        {!user.guest && <TaskControls task={task} path={path} data={data} refresh={refresh} close={close} />}
        <TaskRelations task={task} tasks={tasks} info={info} openTask={id => { void afterSaves(() => openTask(id)) }} editable={!user.guest} base={path + '/tasks/' + task.id} refresh={refresh} />
        </section>
        <section className="details detail-conversation" aria-label={t("Comments and history")} tabIndex={0}>
          <Comments user={user} thread={thread} />
          <History key={String(fullHistory)} limit={fullHistory ? 100 : 10} path={path + '/history?task_id=' + task.id} revision={data} />
          <button className="date-link" onClick={() => setFullHistory(!fullHistory)}>{fullHistory ? t("Show latest 10") : t("Show full history")}</button>
        </section>
      </div>
      </div>
        <div className="detail-actions">
          {onTransfer && <button className="button secondary" onClick={() => { void afterSaves(() => onTransfer([task.id])) }}>{t('Transfer task', '태스크 이동', 'タスクを移動')}</button>}
          {!user.guest && (!task.is_leaf || task.status !== 'rejected') && <button className="button secondary" disabled={task.is_leaf && task.status === 'doing'} onClick={() => { void afterSaves(() => newTask(task.id)) }}><Plus size={16} />{t(" Add subtask")}</button>}
          <ActionButtons task={task} user={user} onAction={onAction} busy={busy} detail />
        </div>
        {actionNotice?.error && <p className="error" role="alert">{actionNotice.message}</p>}
    </Dialog></TaskSaveProvider>
  )
}

export function TransferDialog({ projects, sourceId, taskIds, tasksById, close, complete, onExpired }) {
  const [destination, setDestination] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const choices = (projects || []).filter(p => p.id !== sourceId && p.role && p.role !== 'requester')
  const target = choices.find(p => String(p.id) === destination)
  async function submit(event) {
    event.preventDefault()
    if (!target || busy) return
    setBusy(true)
    setError('')
    let result
    try {
      result = await api('/projects/' + sourceId + '/tasks/transfer', { method: 'POST', body: { destination_project_id: target.id, task_ids: taskIds } })
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setError(failure.message)
      setBusy(false)
      return
    }
    await complete(result)
  }
  return <Dialog title={t('Transfer tasks', '태스크 이동', 'タスクの移動')} close={() => { if (!busy) close() }}>
    <form className="form" onSubmit={submit}>
      <p>{t('Selected tasks: ', '선택한 태스크: ', '選択したタスク: ')}{taskIds.length}</p>
      <ul>{taskIds.map(id => <li key={id}>{tasksById.get(id)?.title || taskCode(id)}</li>)}</ul>
      <p>{t('Selected tasks and all their descendants will move. Task tags are mapped to the destination; links to tasks outside the moved set are removed. Active tasks whose assignees are unavailable in the destination return to the queue.', '선택한 태스크와 모든 하위 태스크가 이동합니다. 작업 태그는 대상 프로젝트에 맞게 연결되며, 이동 범위 밖 태스크와의 연관 관계는 삭제됩니다. 대상 프로젝트에 없는 담당자의 진행 중 태스크는 대기열로 돌아갑니다.', '選択したタスクとそのすべての子タスクが移動します。タスクタグは移動先に対応付けられ、移動範囲外のタスクとの関連は解除されます。移動先にいない担当者の進行中タスクは待機列に戻ります。')}</p>
      <label>{t('Destination project', '이동할 프로젝트', '移動先プロジェクト')}<select required value={destination} onChange={e => setDestination(e.target.value)} disabled={busy}>
        <option value="">{t('Choose a project', '프로젝트 선택', 'プロジェクトを選択')}</option>
        {choices.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
      </select></label>
      {!choices.length && <p>{t('No eligible destination projects are available.', '이동할 수 있는 프로젝트가 없습니다.', '移動先に選べるプロジェクトがありません。')}</p>}
      {target && <p>{target.public_intake ? t('This project allows public intake. Signed-in users can see its tasks, comments and attachments.', '이 프로젝트는 공개 접수로, 로그인한 사용자가 태스크와 댓글, 첨부파일을 볼 수 있습니다.', 'このプロジェクトは公開受付です。ログインユーザーはタスク、コメント、添付ファイルを閲覧できます。') : t('This project is restricted to approved members.', '이 프로젝트는 승인 멤버 전용입니다.', 'このプロジェクトは承認されたメンバー専用です。')}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <div className="form-actions"><button type="button" className="button secondary" disabled={busy} onClick={close}>{t('Cancel', '취소', 'キャンセル')}</button><button className="button primary" disabled={busy || !target}>{t('Confirm transfer', '이동 확인', '移動を確定')}</button></div>
    </form>
  </Dialog>
}
