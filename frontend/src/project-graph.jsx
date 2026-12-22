import React, { useLayoutEffect, useMemo, useRef, useState } from 'react'
import { ArrowUpRight, AlertTriangle, Boxes, ChevronDown, Crosshair, Folder, Layers, Maximize, Minus, Plus, X } from 'lucide-react'
import { t } from './i18n'
import { layoutProjects, pathsFrom, connector, PROJECT_GRAPH_NODE_WIDTH as cardWidth, PROJECT_GRAPH_NODE_HEIGHT as cardHeight } from './project-graph-layout'
import { withAncestors } from './project-hierarchy'
import { pngScale, renderGraph } from './project-graph-export'
import './project-graph.css'

const minZoom = .1
const maxZoom = 2
const zoomRange = value => Math.max(minZoom, Math.min(maxZoom, value))

function Tool({ label, children, ...props }) {
  return <button type="button" className="icon-button" title={label} aria-label={label} {...props}>{children}</button>
}

function GraphCard({ node, state, select, open, onFocus }) {
  const { id, project, parents, children, x, y } = node
  const Icon = parents.length > 1 ? Layers : parents.length ? Folder : Boxes
  return <div className="map-card" data-state={state} data-context={node.context} data-id={id}
    data-kind={parents.length > 1 ? 'shared' : !parents.length ? 'root' : children.length ? 'branch' : 'leaf'}
    style={{ left: x, top: y }} onFocus={onFocus}>
    <button className="map-select" type="button" aria-pressed={state === 'selected'} title={project.name}
      onClick={() => select(id)} onDoubleClick={() => open(id)}
      onKeyDown={event => {
        if (event.key === 'Enter') { event.preventDefault(); open(id) }
      }}>
      <span className="map-name"><i><Icon size={18} /></i><strong>{project.name}</strong></span>
      <span className="map-progress" title={t('Mean progress of non-rejected leaf tasks in this project', '이 프로젝트의 반려되지 않은 최하위 태스크 평균 진행률', 'このプロジェクトの却下を除く末端タスクの平均進捗率')}>
        <span className="sr-only">{t('Progress', '진행률', '進捗率')}</span>
        <span className="map-meter"><span style={{width: (project.progress ?? 0) + '%'}} /></span>
        <b>{project.progress === undefined ? '…' : project.progress === null ? '—' : project.progress + '%'}</b>
      </span>
      <span className="map-counts">
        <span>{t('To do', '할 일', '未着手')} <b>{project.todo}</b></span>
        <span>{t('In progress', '진행 중', '進行中')} <b>{project.doing}</b></span>
        <span className={project.overdue > 0 ? 'map-late' : ''} title={t('Includes overdue parent tasks', '지연된 상위 태스크 포함', '期限超過の親タスクを含む')}>
          {project.overdue > 0 && <AlertTriangle size={12} aria-hidden="true" />}
          {t('Overdue', '지연', '遅延')} <b>{project.overdue ?? '…'}</b>
        </span>
      </span>
      <span className="map-links">
        {!!parents.length && <span>{t('Parents', '상위', '親')} {parents.length}</span>}
        {!!children.length && <span>{t('Children', '하위', '子')} {children.length}</span>}
        {parents.length > 1 && <em>{t('Shared', '공유 프로젝트', '共有')}</em>}
      </span>
    </button>
    <Tool label={t('Open project', '프로젝트 열기', 'プロジェクトを開く') + ' · ' + project.name} onClick={() => open(id)}><ArrowUpRight size={17} /></Tool>
  </div>
}

function Downloads({ layout, selected, refresh, notify }) {
  const [busy, setBusy] = useState(false)
  const active = useRef(null)
  useLayoutEffect(() => () => { active.current = null }, [layout, selected])
  async function download(format) {
    if (busy) return
    notify('')
    const ticket = Symbol()
    active.current = ticket
    setBusy(true)
    try {
      if (format === 'png' && pngScale(layout) < 2 && !window.confirm(t(
        'This large graph needs a lower resolution. Continue with PNG?',
        '관계도가 커서 해상도를 낮춰야 합니다. PNG로 저장할까요?',
        '大きな図のため解像度を下げます。PNG で保存しますか？'))) return
      const blob = await renderGraph(layout, selected, format)
      if (active.current !== ticket) return
      // Recheck access and displayed data after rendering, before releasing the file.
      const rows = await refresh()
      const fresh = new Map(rows?.map(row => [row.id, row]))
      if (layout.nodes.some(({ id, project }) => JSON.stringify(project) !== JSON.stringify(fresh.get(id)))) {
        notify(t('Project data or access changed. Review the graph and try again.',
          '프로젝트 정보 또는 권한이 변경되었습니다. 관계도를 확인하고 다시 시도하세요.',
          'プロジェクト情報または権限が変更されました。図を確認して再試行してください。'))
        return
      }
      if (active.current !== ticket) return
      const link = document.createElement('a')
      link.href = URL.createObjectURL(blob)
      link.download = 'taskline-projects.' + format
      link.click()
      setTimeout(() => URL.revokeObjectURL(link.href), 30000)
    } catch (error) {
      if (active.current === ticket) notify(error.message)
    } finally {
      setBusy(false)
    }
  }
  return <div className="map-downloads" aria-busy={busy}>
    {['svg', 'png'].map(format => <button key={format} type="button" className="button secondary"
      title={t('Export connected projects only', '연결된 프로젝트만 저장', '接続されたプロジェクトのみ保存') + ' · ' + format.toUpperCase()}
      disabled={busy || layout.nodes.some(node => node.project.progress === undefined)}
      onClick={() => download(format)}>{format.toUpperCase()}</button>)}
  </div>
}

function Canvas({ refresh, notify, layout, memory, signature, selectProject, onSelection }) {
  const { nodes, edges, width, height } = layout
  const area = useRef(null)
  const drag = useRef(null)
  const byId = useMemo(() => new Map(nodes.map(node => [node.id, node])), [nodes])
  const initial = memory.current.signature === signature ? memory.current : {}
  const [selected, select] = useState(initial.selected ?? null)
  const [camera, move] = useState(initial.camera)
  const current = byId.get(selected)
  const focus = useMemo(() => current && pathsFrom(current, byId), [current, byId])
  const center = (scale, node) => {
    const { clientWidth: w, clientHeight: h } = area.current
    move({ scale, x: w / 2 - (node ? node.x + cardWidth / 2 : width / 2) * scale,
      y: h / 2 - (node ? node.y + cardHeight / 2 : height / 2) * scale })
  }
  function fit() {
    const { clientWidth: w, clientHeight: h } = area.current
    center(Math.min(1.15, Math.max(.01, (w - 64) / width), Math.max(.01, (h - 64) / height)))
  }
  function zoom(factor) {
    const { clientWidth: w, clientHeight: h } = area.current
    const scale = zoomRange(camera.scale * factor)
    move({ scale, x: w / 2 + (camera.x - w / 2) * scale / camera.scale,
      y: h / 2 + (camera.y - h / 2) * scale / camera.scale })
  }
  useLayoutEffect(() => {
    const initialCamera = camera
    let initial = true
    const observer = new ResizeObserver(() => {
      if (!initial) fit()
      initial = false
    })
    observer.observe(area.current)
    if (!initialCamera) fit()
    return () => observer.disconnect()
  }, [])
  useLayoutEffect(() => { memory.current = { signature, camera, selected } }, [camera, selected, memory, signature])
  useLayoutEffect(() => {
    onSelection(selected)
    return () => onSelection(null)
  }, [selected, onSelection])
  const percent = Math.round((camera?.scale || 1) * 100)
  return <section className="map-shell" aria-label={t('Project graph', '프로젝트 관계도', 'プロジェクト関連図')}
    onKeyDown={event => { if (event.key === 'Escape') select(null) }}>
    <div className="map-bar">
      <strong>{t('Project graph', '프로젝트 관계도', 'プロジェクト関連図')}</strong>
      <span>{t('Projects', '프로젝트', 'プロジェクト')} {nodes.length} · {t('Links', '연결', 'リンク')} {edges.length}</span>
      <span>{t('Parent ← Child', '상위 ← 하위', '親 ← 子')}</span>
      <Downloads layout={layout} selected={selected} refresh={refresh} notify={notify} />
      <div className="map-tools">
        {current && <>
          <Tool label={t('Center selection', '선택한 프로젝트로 이동', '選択を中央に表示')} onClick={() => center(Math.max(camera.scale, 1), current)}><Crosshair size={17}/></Tool>
          <Tool label={t('Clear selection', '선택 해제', '選択解除')} onClick={() => select(null)}><X size={17}/></Tool>
        </>}
        <Tool label={t('Zoom out', '축소', '縮小')} disabled={percent <= 10} onClick={() => zoom(1 / 1.2)}><Minus size={16}/></Tool>
        <button type="button" className="map-percent" title="100%" onClick={() => center(1, current)}>{percent}%</button>
        <Tool label={t('Zoom in', '확대', '拡大')} disabled={percent >= 200} onClick={() => zoom(1.2)}><Plus size={16}/></Tool>
        <Tool label={t('Fit all', '전체 맞춤', '全体を表示')} onClick={fit}><Maximize size={16}/></Tool>
      </div>
    </div>
    <div className="map-surface" ref={area}
      onPointerDown={event => {
        if (!camera || event.target.closest('.map-card') || event.button !== 0 || !event.isPrimary) return
        event.currentTarget.setPointerCapture(event.pointerId)
        drag.current = { startX: event.clientX, startY: event.clientY, camera }
      }}
      onPointerMove={event => {
        const start = drag.current
        if (!start || !event.currentTarget.hasPointerCapture(event.pointerId)) return
        const dx = event.clientX - start.startX, dy = event.clientY - start.startY
        if (!start.moved && Math.hypot(dx, dy) < 4) return
        start.moved = true
        move({ ...start.camera, x: start.camera.x + dx, y: start.camera.y + dy })
      }}
      onPointerUp={event => {
        if (drag.current && !drag.current.moved && event.isPrimary) select(null)
        drag.current = null
      }}
      onLostPointerCapture={() => { drag.current = null }}>
      {camera && <div className="map-scene" data-small={percent < 55} style={{ width, height, transform: `translate(${camera.x}px,${camera.y}px) scale(${camera.scale})` }}>
        <svg width={width} height={height} aria-hidden="true">
          <defs>{['normal', 'active'].map(kind => <marker key={kind} id={'map-' + kind} viewBox="0 0 10 10" refX="10" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M0 0 L10 5 L0 10 Z" fill={kind === 'active' ? 'var(--accent-text)' : 'var(--map-line)'}/>
          </marker>)}</defs>
          {edges.map(edge => {
            const key = edge.from + '-' + edge.to
            const highlighted = focus?.paths.has(key)
            const direct = edge.from === selected || edge.to === selected
            return <path className="map-edge" key={key} fill="none" d={connector(edge.points)}
              stroke={highlighted ? 'var(--accent-text)' : 'var(--map-line)'} strokeWidth={direct ? 2.6 : 1.8}
              opacity={!focus || direct ? 1 : highlighted ? .65 : .25}
              markerStart={highlighted ? 'url(#map-active)' : 'url(#map-normal)'}/>
          })}
        </svg>
        {nodes.map(node => <GraphCard key={node.id} node={node} select={select} open={selectProject}
          state={!focus ? 'normal' : node.id === selected ? 'selected' : focus.direct.has(node.id) ? 'direct' : focus.related.has(node.id) ? 'related' : 'dim'}
          onFocus={event => {
            if (!event.target.matches(':focus-visible')) return
            const bounds = area.current.getBoundingClientRect(), rect = event.currentTarget.getBoundingClientRect()
            if (rect.left < bounds.left || rect.right > bounds.right || rect.top < bounds.top || rect.bottom > bounds.bottom) center(camera.scale, node)
          }}/>)}
      </div>}
    </div>
    <div className="map-hint" role="status">{current
      ? t('Highlighted paths', '연결 경로 강조 중', '経路を強調中') + ' · ' + current.project.name + '   (Esc)'
      : t('Click to highlight paths. Double-click to open a project. Drag the background to pan.', '클릭하면 연결 경로가 강조됩니다. 더블클릭하면 프로젝트가 열립니다. 빈 곳을 드래그해 이동하세요.', 'クリックで経路を強調、ダブルクリックで開きます。背景をドラッグして移動します。')}</div>
  </section>
}

export default function ProjectGraph({ projects, allProjects, filtered, memory, selectProject, onSelection, refresh, failed }) {
  const [message, notify] = useState('')
  const needsMetrics = projects.some(p => p.progress === undefined)
  React.useEffect(() => { if (needsMetrics) refresh() }, [needsMetrics, refresh])
  React.useEffect(() => {
    if (!needsMetrics) refresh()
    const update = () => { if (!document.hidden) refresh() }
    window.addEventListener('focus', update)
    const timer = setInterval(update, 60000)
    return () => { clearInterval(timer); window.removeEventListener('focus', update) }
  }, [refresh])
  const [parents, setParents] = useState(false)
  const expanded = useMemo(() => filtered ? withAncestors(allProjects, projects) : projects,
    [allProjects, filtered, projects])
  const extra = expanded.length - projects.length
  const layout = useMemo(() => {
    if (!parents || !extra) return layoutProjects(projects)
    const matches = new Set(projects.map(item => item.id))
    const graph = layoutProjects(expanded)
    for (const node of graph.nodes) node.context = !matches.has(node.id)
    return graph
  }, [parents, extra, projects, expanded])
  const isolated = [...layout.isolated, ...projects.filter(item => item.archived_at)]
  const signature = JSON.stringify([layout.nodes.map(n => [n.id, !!n.context]), layout.edges.map(e => [e.from,e.to])])
  useLayoutEffect(() => {
    if (!layout.nodes.length) memory.current = {}
  }, [layout, memory])
  if (!projects.length) return null
  return <>
    {failed && <div className="map-error" role="alert">{t('Graph data unavailable.', '관계도 정보를 불러오지 못했습니다.', '関係図を取得できません。')}
      <button type="button" className="text-button" onClick={refresh}>{t('Try again')}</button></div>}
    {!failed && extra > 0 && <label className="project-scope-switch">
      <input type="checkbox" checked={parents} onChange={event => setParents(event.target.checked)} />
      {t('Show parent paths', '상위 경로 표시', '親の経路を表示')} (+{extra}) · {t('Matches', '검색 결과', '一致')} {projects.length}
      {parents && ' · ' + t('Dashed parents included in exports', '점선으로 표시된 상위 프로젝트도 저장됩니다', '破線の親も出力に含まれます')}
    </label>}
    {!failed && message && <div className="map-error" role="alert">{message}
      <Tool label={t('Close')} onClick={() => notify('')}><X size={16}/></Tool></div>}
    {!failed && !!layout.nodes.length && <Canvas refresh={refresh} notify={notify} onSelection={onSelection} key={signature} memory={memory} signature={signature} layout={layout} selectProject={selectProject} />}
    {!failed && !!isolated.length && <details className="map-isolated" open={!layout.nodes.length}>
      <summary><ChevronDown size={16}/>{t('No visible connections', '표시할 연결이 없는 프로젝트', '表示できる接続がないプロジェクト')} ({isolated.length})</summary>
      {isolated.map(item => <button className="button secondary" type="button" key={item.id} onClick={() => selectProject(item.id)}>
        {item.name}{item.archived_at && ' · ' + t('Archived', '보관됨', 'アーカイブ済み')}</button>)}
    </details>}
  </>
}
