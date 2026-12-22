import { useLayoutEffect } from 'react'

const SCREEN_LIMIT = 500

export function screenRows(kind, rows) {
  return {
    [`visible_${kind}_ids`]: rows.slice(0, SCREEN_LIMIT).map(row => row.id),
    [`visible_${kind}_count`]: rows.length,
  }
}

function useScreenSnapshot(report, details) {
  // Parent renders can rebuild the lists without changing any reported IDs.
  const snapshot = JSON.stringify(details)
  useLayoutEffect(() => { report?.(JSON.parse(snapshot)) }, [report, snapshot])
  useLayoutEffect(() => () => report?.(null), [report])
}

export function projectScreenDetails(view, projects, labels, search, display, selectedId) {
  const rows = projects && screenRows('project', projects)
  const snapshot = { view, project_label_ids: labels.slice(0, SCREEN_LIMIT), search: search?.slice(0, 500), ...rows }
  if (view !== 'home' || display === undefined) return snapshot

  snapshot.project_display = display
  if (display === 'graph') {
    const selected = Number.isSafeInteger(selectedId) && selectedId > 0 && projects?.some(project => project.id === selectedId)
    snapshot.selected_project_id = selected ? selectedId : null
    // Keep the selected node available to filtered tools even when the snapshot is truncated.
    if (selected && !rows.visible_project_ids.includes(selectedId)) {
      snapshot.visible_project_ids = [...rows.visible_project_ids.slice(0, -1), selectedId]
    }
  }
  return snapshot
}

export function useProjectScreen(report, view, projects, labels, search, display, selectedId) {
  useScreenSnapshot(report, projectScreenDetails(view, projects, labels, search, display, selectedId))
}

export function taskScreenDetails(details, visibleTasks, { selectedIds, periodTasks } = {}) {
  return {
    ...details,
    ...screenRows('task', visibleTasks),
    ...(selectedIds && {
      selected_task_ids: selectedIds.slice(0, SCREEN_LIMIT),
      selected_task_count: selectedIds.length,
    }),
    ...(periodTasks && {
      period_task_ids: periodTasks.slice(0, SCREEN_LIMIT).map(task => task.id),
      period_task_count: periodTasks.length,
    }),
  }
}

export function useTaskScreenDetails(report, details, visibleTasks, selection) {
  useScreenSnapshot(report, taskScreenDetails(details, visibleTasks, selection))
}
