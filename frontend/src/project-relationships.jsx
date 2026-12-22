import React, { useEffect, useRef, useState } from 'react'
import { api } from './api'
import { locale, t } from './i18n'
import { inheritedAdministrators, linkCandidates } from './project-hierarchy'
import { NewProject } from './sidebar'
import './project-hierarchy.css'

const parentsLabel = () => t('Parent projects', '상위 프로젝트', '親プロジェクト')
const childrenLabel = () => t('Child projects', '하위 프로젝트', '子プロジェクト')
const createLabel = () => t('Create child project', '하위 프로젝트 만들기', '子プロジェクトを作成')

function confirmLink() {
  return window.confirm(t(
    'Link these projects? Parent project administrators will gain access to the child and its descendants, including administrator-only documents.',
    '프로젝트를 연결할까요? 상위 프로젝트 관리자는 하위 프로젝트와 그 하위 프로젝트의 관리자 전용 문서에도 접근할 수 있습니다.',
    'プロジェクトをリンクしますか？親プロジェクトの管理者は、子孫プロジェクトとその管理者限定の文書にアクセスできるようになります。'
  ))
}

function RelationshipGroup({ direction, rows, candidates, busy, change, openProject, createChild }) {
  const [choice, setChoice] = useState('')
  const parents = direction === 'parents'
  const title = parents ? parentsLabel() : childrenLabel()
  const candidate = candidates.find(item => String(item.id) === choice)

  return <section aria-label={title}>
    <h3>{title}</h3>
    {rows.length ? <ul>{rows.map(project => <li key={project.id}>
      {openProject ? <button type="button" className="date-link" onClick={() => openProject(project.id)}>{project.name}</button> : <span>{project.name}</span>}
      {change && project.direct_admin && <button type="button" className="button secondary" disabled={busy}
        aria-label={t(`Unlink ${project.name}`, `${project.name} 연결 해제`, `${project.name}のリンクを解除`)}
        onClick={() => {
          if (window.confirm(t(`Unlink ${project.name}? Its project and tasks will remain available.`, `${project.name} 연결을 해제할까요? 프로젝트와 태스크는 그대로 이용할 수 있습니다.`, `${project.name}のリンクを解除しますか？プロジェクトとタスクは引き続き利用できます。`))) {
            change(direction, project, 'DELETE')
          }
        }}>{t('Unlink', '연결 해제', 'リンクを解除')}</button>}
    </li>)}</ul> : <p className="muted">{parents ? t('No visible parent projects.', '표시할 상위 프로젝트가 없습니다.', '表示できる親プロジェクトがありません。')
      : t('No visible child projects.', '표시할 하위 프로젝트가 없습니다.', '表示できる子プロジェクトがありません。')}</p>}
    {change && <form className="form" onSubmit={event => {
      event.preventDefault()
      if (candidate && confirmLink()) change(direction, candidate, 'PUT').then(success => { if (success) setChoice('') })
    }}>
      {candidates.length > 0 && <label>{parents ? t('Choose a parent project', '상위 프로젝트 선택', '親プロジェクトを選択') : t('Choose a child project', '하위 프로젝트 선택', '子プロジェクトを選択')}
        <select value={candidate ? choice : ''} disabled={busy} onChange={event => setChoice(event.target.value)}>
          <option value="">{t('Select a project', '프로젝트 선택', 'プロジェクトを選択')}</option>
          {candidates.map(project => <option value={project.id} key={project.id}>{project.name}</option>)}
        </select>
      </label>}
      <div className="form-actions">
        {candidates.length > 0 && <button className="button secondary" disabled={busy || !candidate}>
          {parents ? t('Link parent project', '상위 프로젝트 연결', '親プロジェクトをリンク') : t('Link child project', '하위 프로젝트 연결', '子プロジェクトをリンク')}
        </button>}
        {createChild && <button type="button" className="button secondary" disabled={busy} onClick={createChild}>{createLabel()}</button>}
      </div>
    </form>}
  </section>
}

export function ProjectRelationships({ active, path, project, projects, canCreate, labelSuggestions, refresh, openProject, onBusyChange }) {
  const [data, setData] = useState(null)
  const [readError, setReadError] = useState('')
  const [notice, setNotice] = useState(null)
  const [attempt, reload] = useState(0)
  const [creating, setCreating] = useState(false)
  const [unlinked, setUnlinked] = useState(null)
  const [busy, setBusy] = useState(false)
  const inFlight = useRef(false)

  useEffect(() => {
    if (!active || project.archived) return
    const controller = new AbortController()
    const options = { signal: controller.signal, fresh: true }
    setReadError('')
    Promise.all([api(path + '/hierarchy', options), api(path + '/inherited-permissions', options)])
      .then(([hierarchy, permissions]) => {
        if (!controller.signal.aborted) setData({ hierarchy, permissions: permissions.items })
      })
      .catch(failure => {
        if (!controller.signal.aborted) { setReadError(failure.message); setData(null) }
      })
    return () => controller.abort()
  }, [active, path, attempt, project.archived])

  const canLink = project.direct_admin && !project.archived
  async function change(direction, related, method, newChild = false) {
    if (inFlight.current) return false
    inFlight.current = true
    setBusy(true)
    onBusyChange?.(true)
    setNotice(null)
    const edge = direction === 'parents' ? `/projects/${related.id}/children/${project.id}` : path + '/children/' + related.id
    try {
      await api(edge, { method })
      if (method === 'PUT' && related.id === unlinked?.id) setUnlinked(null)
      setNotice({ text: method === 'PUT' ? t('Project link added.', '프로젝트를 연결했습니다.', 'プロジェクトをリンクしました。')
        : t('Project link removed.', '프로젝트 연결을 해제했습니다.', 'プロジェクトのリンクを解除しました。') })
      return true
    } catch (error) {
      if (newChild) setUnlinked(related)
      setNotice({ error: true, text: newChild ? t(
        `${related.name} was created. Retry the link below.`,
        `${related.name} 프로젝트를 만들었습니다. 아래에서 연결을 다시 시도하세요.`,
        `${related.name}を作成しました。下のボタンでリンクを再試行してください。`
      ) + ' ' + error.message : error.message })
      return false
    } finally {
      setData(null)
      reload(value => value + 1)
      try {
        await refresh({ fresh: true })
      } catch (error) {
        setNotice(previous => ({ error: true, text: [previous?.text, error.message].filter(Boolean).join(' ') }))
      } finally {
        inFlight.current = false
        setBusy(false)
        onBusyChange?.(false)
      }
    }
  }

  const inherited = inheritedAdministrators(data?.permissions ?? [])
  const candidateProjects = [...(projects ?? [])].sort((a, b) => a.name.localeCompare(b.name, locale) || a.id - b.id)
  return <section className="project-relationships" hidden={!active} aria-label={t('Project relationships', '프로젝트 관계', 'プロジェクトの関連付け')}>
    <p className="muted">{canLink
      ? t('Link independent projects to organize them in a hierarchy. Linking a project gives parent project administrators administrative access to the child.', '독립된 프로젝트를 연결해 계층으로 구성할 수 있습니다. 연결하면 상위 프로젝트 관리자에게 하위 프로젝트 관리 권한이 부여됩니다.', '独立したプロジェクトをリンクして階層化できます。リンクすると、親プロジェクトの管理者に子プロジェクトの管理権限が付与されます。')
      : t('Changing a link requires direct administrator access to both active projects.', '연결을 변경하려면 보관되지 않은 두 프로젝트 모두에 직접 관리자 권한이 필요합니다.', 'リンクを変更するには、アーカイブされていない両方のプロジェクトで直接の管理者権限が必要です。')}</p>
    {notice && <p className={notice.error ? 'error' : 'muted'} role={notice.error ? 'alert' : 'status'}>{notice.text}</p>}
    {unlinked && canLink && <div className="form-actions"><button type="button" className="button secondary" disabled={busy} onClick={() => { if (confirmLink()) change('children', unlinked, 'PUT', true) }}>
      {t('Retry child link', '하위 프로젝트 연결 재시도', '子プロジェクトのリンクを再試行')}
    </button></div>}
    {project.archived ? <p className="muted">{t('Restore this project to see its relationships.', '프로젝트 관계를 보려면 보관을 해제하세요.', '関連付けを表示するにはプロジェクトを復元してください。')}</p>
      : readError ? <div className="load-error"><p role="alert">{readError}</p><button type="button" className="button secondary" onClick={() => { setReadError(''); reload(attempt => attempt + 1) }}>{t('Try again')}</button></div>
      : !data ? <p role="status">{t('Loading project relationships…', '프로젝트 관계를 불러오는 중입니다…', 'プロジェクトの関連付けを読み込み中…')}</p>
      : <>
        <div className="project-relationship-groups">
          {['parents', 'children'].map(direction => <RelationshipGroup key={direction} direction={direction} rows={data.hierarchy[direction]}
            candidates={canLink ? linkCandidates(candidateProjects, project.id, data.hierarchy, direction) : []} busy={busy}
            change={canLink ? change : null} openProject={openProject} createChild={canLink && canCreate && direction === 'children' ? () => { if (confirmLink()) setCreating(true) } : null} />)}
        </div>
        <section className="project-inherited-access">
          <h3>{t('Inherited administrators', '상속된 관리자', '継承された管理者')}</h3>
          {inherited.length ? <ul>{inherited.map(({ id, name, sources }) => {
            const names = sources.map(source => source ?? t('Private project', '비공개 프로젝트', '非公開プロジェクト')).join(' · ')
            return <li key={id}>
              <strong>{name}</strong>
              <span className="muted">{t(`From ${names}`, `${names}에서 상속`, `${names}から継承`)}</span>
            </li>
          })}</ul> : <p className="muted">{t('No inherited administrators are visible.', '표시할 상속된 관리자가 없습니다.', '表示できる継承された管理者はいません。')}</p>}
        </section>
      </>}
    {creating && <div onCancel={event => event.stopPropagation()}><NewProject title={createLabel()} submitLabel={t('Create and link', '만들고 연결', '作成してリンク')} suggestions={labelSuggestions}
      close={() => setCreating(false)} onCreate={created => { setCreating(false); change('children', created, 'PUT', true) }} /></div>}
  </section>
}
