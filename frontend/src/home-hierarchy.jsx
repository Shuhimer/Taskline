import { ChevronRight, Folder, GitBranch, LayoutGrid } from 'lucide-react'
import React from 'react'
import { t } from './i18n'
import { projectHierarchyRows } from './project-hierarchy'
import { LabelList } from './project-label-controls'
import './project-hierarchy.css'

export function ProjectHierarchySwitch({ hierarchy, setHierarchy }) {
  return <div className="project-hierarchy-switch" role="group" aria-label={t('Project display', '프로젝트 표시 방식', 'プロジェクト表示')}>
    <button type="button" className="button secondary" aria-pressed={!hierarchy} onClick={() => setHierarchy(false)}>
      <LayoutGrid size={16} aria-hidden="true" />{t('Cards', '카드', 'カード')}
    </button>
    <button type="button" className="button secondary" aria-pressed={hierarchy} onClick={() => setHierarchy(true)}>
      <GitBranch size={16} aria-hidden="true" />{t('Hierarchy', '계층', '階層')}
    </button>
  </div>
}

export function HomeHierarchy({ projects, selectProject }) {
  const names = new Map(projects.map(project => [project.id, project.name]))
  return <ul className="project-hierarchy-list" aria-label={t('Project hierarchy', '프로젝트 계층', 'プロジェクト階層')}>
    {projectHierarchyRows(projects).map(({ project, depth, parentId, reference }) =>
      <li key={parentId + ':' + project.id} style={{ '--project-depth': depth }}>
        <button type="button" className="home-project" onClick={() => selectProject(project.id)}>
          <span className={'project-emblem tone-' + (project.id % 6)}><Folder size={17} aria-hidden="true" /></span>
          <span className="home-project-text">
            <strong>{project.name}{project.archived_at && <em className="badge-archived"> {t('Archived', '보관됨', 'アーカイブ済み')}</em>}</strong>
            {parentId != null && <small>{t(`Under ${names.get(parentId)}`, `${names.get(parentId)}의 하위 프로젝트`, `${names.get(parentId)}の子プロジェクト`)}</small>}
            {reference && <small>{t('Also listed under another parent', '다른 상위 프로젝트에도 표시됨', '別の親プロジェクトにも表示')}</small>}
            <LabelList labels={project.labels} />
          </span>
          <ChevronRight size={17} className="home-project-arrow" aria-hidden="true" />
        </button>
      </li>
    )}
  </ul>
}
