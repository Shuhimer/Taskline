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

export function useProjectScreen(report, view, projects, labels, search) {
  useScreenSnapshot(report, {
    view, project_label_ids: labels.slice(0, SCREEN_LIMIT), search: search?.slice(0, 500),
    ...(projects && screenRows('project', projects)),
  })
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
