import { ChevronDown, ChevronRight, ChevronsDownUp, ChevronsUpDown, Folder, GitBranch, LayoutGrid, Network } from 'lucide-react'
import React, { useState } from 'react'
import { t } from './i18n'
import { projectHierarchyRows, withAncestors } from './project-hierarchy'
import { LabelList } from './project-label-controls'
import './project-hierarchy.css'

export function ProjectHierarchySwitch({ view, setView }) {
  const options = [
    ['cards', LayoutGrid, t('Cards', '카드', 'カード')],
    ['hierarchy', GitBranch, t('Hierarchy', '계층', '階層')],
    ['graph', Network, t('Graph', '관계도', '関係図')],
  ]
  return <div className="project-hierarchy-switch" role="group" aria-label={t('Project display', '프로젝트 표시 방식', 'プロジェクト表示')}>
    {options.map(([name, Icon, label]) => <button key={name} type="button" className="button secondary"
      aria-pressed={view === name} onClick={() => setView(name)}>
      <Icon size={16} aria-hidden="true" />{label}
    </button>)}
  </div>
}

const noCollapsedBranches = new Set()

export function HomeHierarchy({ projects: matches, allProjects, selectProject, filterKey }) {
  const [savedCollapsed, setSavedCollapsed] = useState(noCollapsedBranches)
  const [filtered, setFiltered] = useState(null)
  const filteredCollapsed = filtered && filtered.key === filterKey ? filtered.collapsed : noCollapsedBranches
  const collapsed = filterKey ? filteredCollapsed : savedCollapsed
  const [showParents, setShowParents] = useState(false)
  if (!matches.length) return null
  const context = filterKey ? withAncestors(allProjects, matches) : matches
  const projects = showParents ? context : matches
  const matchIds = new Set(matches.map(item => item.id))

  const names = new Map(projects.map(project => [project.id, project.name]))
  const branchIds = new Set(projects.flatMap(project => (project.parent_ids ?? []).filter(id => names.has(id))))
  const closedCount = [...branchIds].filter(id => collapsed.has(id)).length
  const rows = projectHierarchyRows(projects, collapsed)

  function changeCollapsed(next) {
    if (filterKey) setFiltered({ key: filterKey, collapsed: next })
    else setSavedCollapsed(next)
  }

  function toggleBranch(id) {
    const next = new Set(collapsed)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    changeCollapsed(next)
  }

  return <div className="project-hierarchy">
    {(branchIds.size > 0 || context.length > matches.length) && <div className="project-hierarchy-actions" role="group" aria-label={t('Project branches', '프로젝트 가지', 'プロジェクトの枝')}>
      {context.length > matches.length && <label className="project-scope-switch">
        <input type="checkbox" checked={showParents} onChange={event => setShowParents(event.target.checked)} />
        {t('Show parent paths', '상위 경로 표시', '親の経路を表示')} (+{context.length - matches.length})
      </label>}
      {branchIds.size > 0 && <><button type="button" className="button secondary" disabled={!closedCount}
        onClick={() => changeCollapsed(noCollapsedBranches)}>
        <ChevronsUpDown size={15} aria-hidden="true" />{t('Expand all', '모두 펼치기', 'すべて展開')}
      </button>
      <button type="button" className="button secondary" disabled={closedCount === branchIds.size}
        onClick={() => changeCollapsed(branchIds)}>
        <ChevronsDownUp size={15} aria-hidden="true" />{t('Collapse all', '모두 접기', 'すべて折りたたむ')}
      </button></>}
    </div>}
    <ul className="project-hierarchy-list" role="list" aria-label={t('Project hierarchy', '프로젝트 계층', 'プロジェクト階層')}>
      {rows.map(row => <ProjectHierarchyRow key={`${row.parentId}:${row.project.id}`} row={row} contextOnly={!matchIds.has(row.project.id)}
        parentName={names.get(row.parentId)} toggleBranch={toggleBranch} selectProject={selectProject} />)}
    </ul>
  </div>
}

function ProjectHierarchyRow({ row, contextOnly, parentName, toggleBranch, selectProject }) {
  const { project, parentId, depth, guides, hasChildren, open, shared, reference } = row
  return <li className="project-hierarchy-row" data-project-id={project.id} data-parent-id={parentId}
    data-depth={depth} data-reference={reference} style={{ '--project-depth': depth }}>
    <span className="project-hierarchy-guides" aria-hidden="true">
      {guides.map((continues, index) => <span key={index} className="project-hierarchy-guide"
        data-elbow={index === guides.length - 1} data-continues={continues} />)}
    </span>
    <div className="project-hierarchy-card" data-open={open} data-context={contextOnly}>
      {hasChildren ? <button type="button" className="icon-button project-hierarchy-toggle" aria-expanded={open}
        aria-label={open ? t(`Collapse ${project.name}`, `${project.name} 접기`, `${project.name}を折りたたむ`)
          : t(`Expand ${project.name}`, `${project.name} 펼치기`, `${project.name}を展開`)} onClick={() => toggleBranch(project.id)}>
        {open ? <ChevronDown size={17} aria-hidden="true" /> : <ChevronRight size={17} aria-hidden="true" />}
      </button> : <span className="project-hierarchy-toggle" aria-hidden="true" />}
      <button type="button" className="home-project project-hierarchy-open" onClick={() => selectProject(project.id)}
        title={t(`Open ${project.name}`, `${project.name} 열기`, `${project.name}を開く`)}>
        <span className={'project-emblem tone-' + (project.id % 6)}><Folder size={16} aria-hidden="true" /></span>
        <span className="home-project-text">
          <span className="project-hierarchy-title">
            <strong>{project.name}</strong>
            {contextOnly && <small>{t('Parent path', '상위 경로', '親の経路')}</small>}
            {shared && <span className="project-hierarchy-shared">{t('Shared', '공유', '共有')}</span>}
            {project.archived_at && <em className="badge-archived">{t('Archived', '보관됨', 'アーカイブ済み')}</em>}
          </span>
          <LabelList labels={project.labels} />
        </span>
        <span className="home-work-counts">
          {parentId != null && <span className="sr-only">{t(`Under ${parentName}`, `${parentName}의 하위 프로젝트`, `${parentName}の子プロジェクト`)}</span>}
          {shared && <span className="sr-only">{t('Listed under multiple parents.', '여러 상위 프로젝트에 표시됨.', '複数の親プロジェクトに表示されます。')}</span>}
          {project.archived_at && <span className="sr-only">{t('Archived.', '보관됨.', 'アーカイブ済み。')}</span>}
          <b>{t('Unclaimed', '미접수', '未着手')} {project.todo ?? 0}</b>
          <b>{t('In progress', '진행 중', '進行中')} {project.doing ?? 0}</b>
        </span>
        <ChevronRight size={17} className="home-project-arrow" aria-hidden="true" />
      </button>
    </div>
  </li>
}
