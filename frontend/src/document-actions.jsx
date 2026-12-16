import React, { useEffect, useRef, useState } from 'react'
import { api } from './api'
import { t } from './i18n'
import * as agent from './agent-store'
import { KnowledgeLink, KnowledgePage, RelatedKnowledge } from './knowledge-links'

function Compare({ base, versions, revision }) {
  const options = versions.map(v => v.revision).sort((a, b) => a - b)
  const [from, setFrom] = useState(revision < options.at(-1) ? revision : options.at(-2))
  const [to, setTo] = useState(options.at(-1))
  const url = base + '/compare?' + new URLSearchParams({ from_revision: from, to_revision: to })
  return <>
    <div className="knowledge-toolbar">
      <label>{t('Before', '변경 전', '変更前')} <select value={from} onChange={e => setFrom(Number(e.target.value))}>
        {options.map(n => <option key={n} value={n} disabled={n >= to}>v{n}</option>)}
      </select></label>
      <label>{t('After', '변경 후', '変更後')} <select value={to} onChange={e => setTo(Number(e.target.value))}>
        {options.map(n => <option key={n} value={n} disabled={n <= from}>v{n}</option>)}
      </select></label>
    </div>
    <KnowledgePage key={url} url={url} limit={5}>{data => <>
      <p>{t('Changed passages', '변경된 구간', '変更された箇所')} · {data.total}</p>
      <div className="knowledge-diff">{data.changes.map(change => <div key={change.from_ordinal + '/' + change.to_ordinal}>
        {change.before != null && <p className="knowledge-before"><strong>− v{from} · #{change.from_ordinal}</strong><br />{change.before}</p>}
        {change.after != null && <p className="knowledge-after"><strong>+ v{to} · #{change.to_ordinal}</strong><br />{change.after}</p>}
      </div>)}</div>
    </>}</KnowledgePage>
  </>
}

function Impact({ path, base }) {
  return <KnowledgePage url={base + '/impact'}>{data => <>
    <strong>{t('Tasks', '태스크', 'タスク')} {data.task_count} · {t('Wiki pages', '위키 페이지', 'Wiki ページ')} {data.page_count}</strong>
    {data.overview.affected && <p role="status">{data.overview.outdated
      ? t('The published overview needs review.', '게시된 프로젝트 개요를 다시 검토하세요.', '公開済みの概要を再確認してください。')
      : t('The published overview uses this document.', '게시된 프로젝트 개요가 이 문서를 참조합니다.', '公開済みの概要がこの文書を参照しています。')}</p>}
    <ul>{data.tasks.map(task => <li key={'t' + task.id}><KnowledgeLink item={{ ...task, kind: 'task' }} path={path} /></li>)}
      {data.pages.map(page => <li key={'w' + page.id}><KnowledgeLink item={{ ...page, kind: 'wiki' }} path={path} /></li>)}</ul>
  </>}</KnowledgePage>
}

function FromDocument({ path, doc, revision, close }) {
  const dialog = useRef(null)
  const [busy, setBusy] = useState(false)
  const [kind, setKind] = useState('task')
  const [error, setError] = useState('')
  const [result, setResult] = useState(null)
  const task = kind === 'task'
  const restricted = task && doc.access_level === 'admin'
  const label = task ? t('Create linked task', '연결 태스크 생성', '関連タスクを作成') : t('Create wiki draft', '위키 초안 생성', 'Wiki 下書きを作成')
  useEffect(() => {
    const element = dialog.current
    element.showModal()
    return () => element.close()
  }, [])
  async function save(event) {
    event.preventDefault()
    if (busy || result) return
    const fields = new FormData(event.currentTarget)
    const title = fields.get('title').trim()
    const text = fields.get('content').trim()
    const body = { title, source_revision: revision, ...(task
      ? { description: text, allow_member_visibility: fields.has('confirmed') }
      : { body: text, source_document_id: doc.id }) }
    setBusy(true); setError('')
    try {
      const data = await api(path + (task ? '/documents/' + doc.id + '/task-drafts' : '/wiki/drafts'), { method: 'POST', body })
      setResult({ id: data.id, title, kind })
      window.dispatchEvent(new Event('taskline-change'))
    } catch (failure) { setError(failure.message) }
    finally { setBusy(false) }
  }
  return <dialog ref={dialog} className="knowledge-create" aria-labelledby="knowledge-create-title"
    onCancel={e => { e.preventDefault(); if (!busy) close() }}>
    <h3 id="knowledge-create-title">{t('Create from document', '문서에서 만들기', '文書から作成')}</h3>
    <p>{doc.title} · v{revision}</p>
    {result ? <><p role="status">{t('Created.', '생성했습니다.', '作成しました。')}</p>
      <KnowledgeLink path={path} item={result} /></> :
      <form className="form" onSubmit={save}>
        <div className="knowledge-toolbar">
          <button type="button" aria-pressed={task} disabled={busy} onClick={() => setKind('task')}>{t('Task', '태스크', 'タスク')}</button>
          <button type="button" aria-pressed={!task} disabled={busy} onClick={() => setKind('wiki')}>{t('Wiki draft', '위키 초안', 'Wiki 下書き')}</button>
        </div>
        <label>{t('Title', '제목', 'タイトル')}<input name="title" maxLength={120} required disabled={busy} /></label>
        <label>{task ? t('Description', '설명', '説明') : t('Markdown content', 'Markdown 본문', 'Markdown 本文')}
          <textarea name="content" maxLength={task ? 1900 : 29900} required={!task} disabled={busy} /></label>
        <small>{t('The source link and revision will be added automatically.', '원본 문서 링크와 버전이 자동으로 추가됩니다.', '元文書のリンクとバージョンが自動で追加されます。')}</small>
        {restricted && <label><input type="checkbox" name="confirmed" required disabled={busy} />
          {t('This document is restricted. I approve sharing the new task text with project members.', '관리자 전용 문서입니다. 새 태스크 내용을 프로젝트 멤버에게 공개하는 데 동의합니다.', '管理者限定の文書です。タスクの内容をメンバーに公開することに同意します。')}</label>}
        {error && <p role="alert" className="error">{error}</p>}
        <button type="submit" className="button primary" disabled={busy}>{label}</button>
      </form>}
    <button type="button" className="button secondary" disabled={busy} onClick={close}>{t('Close', '닫기', '閉じる')}</button>
  </dialog>
}

export function DocumentActions({ path, doc, revision, readOnly, aiEnabled }) {
  const [panel, setPanel] = useState('')
  const [create, setCreate] = useState(false)
  const ready = (doc.versions || []).filter(item => item.processing_status === 'ready')
  const current = revision === doc.current_version?.revision
  function ask(kind) {
    const history = '/agent/history?project_id=' + path.split('/').at(-1)
    const state = agent.getState(history)
    const instruction = {
      task: t('Read the source and propose a linked task using create_task_from_document.', '원문을 읽고 create_task_from_document로 연결 태스크를 제안해 줘.', '原文を読み、create_task_from_document で関連タスクを提案してください。'),
      wiki: t('Read the source and propose a wiki draft with a source reference.', '원문을 읽고 출처가 연결된 위키 초안을 제안해 줘.', '原文を読み、出典を含む Wiki 下書きを提案してください。'),
      ask: t('Summarize this version with citations.', '이 버전을 출처와 함께 요약해 줘.', 'この版を出典付きで要約してください。'),
    }[kind]
    if (!state.busy && !state.retry && (!state.message.trim() || window.confirm(t('Replace your unsent message?', '보내지 않은 메시지를 바꿀까요?', '未送信のメッセージを置き換えますか？')))) {
      agent.update(history, { message: '[document_id=' + doc.id + ', revision=' + revision + '] ' + instruction, autoApply: false })
    }
    window.dispatchEvent(new Event('taskline-open-agent'))
  }
  const toggle = name => () => setPanel(old => old === name ? '' : name)
  return <section className="document-actions">
    <div className="knowledge-toolbar">
      {!readOnly && current && <button type="button" onClick={() => setCreate(true)}>{t('Create from document', '문서에서 만들기', '文書から作成')}</button>}
      {ready.length > 1 && ready.some(v => v.revision === revision) && <button type="button" aria-pressed={panel === 'compare'} onClick={toggle('compare')}>{t('Compare versions', '버전 비교', 'バージョン比較')}</button>}
      {current && <button type="button" aria-pressed={panel === 'impact'} onClick={toggle('impact')}>{t('Change impact', '변경 영향', '変更の影響')}</button>}
      {aiEnabled && ready.some(v => v.revision === revision) && <button type="button" aria-pressed={panel === 'ai'} onClick={toggle('ai')}>{t('Ask AI', 'AI에게 질문', 'AI に質問')}</button>}
    </div>
    {panel && <div className="knowledge-panel">
      {panel === 'compare' && ready.length > 1 && <Compare base={path + '/documents/' + doc.id} versions={ready} revision={revision} />}
      {panel === 'impact' && current && <Impact path={path} base={path + '/documents/' + doc.id} />}
      {panel === 'ai' && aiEnabled && <div className="knowledge-toolbar">
        <button type="button" onClick={() => ask('ask')}>{t('Summarize', '요약', '要約')}</button>
        {current && !readOnly && <><button type="button" onClick={() => ask('task')}>{t('Propose task', '태스크 제안', 'タスク提案')}</button>
        <button type="button" onClick={() => ask('wiki')}>{t('Propose wiki draft', '위키 초안 제안', 'Wiki 下書きの提案')}</button></>}
      </div>}
    </div>}
    {current && <RelatedKnowledge path={path} kind="document" id={doc.id} />}
    {create && <FromDocument path={path} doc={doc} revision={revision} close={() => setCreate(false)} />}
  </section>
}
