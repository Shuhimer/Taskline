import { useLayoutEffect } from 'react'

const TASK_CONTEXT_LIMIT = 500

export function taskScreenDetails(details, visibleTasks, { selectedIds, periodTasks } = {}) {
  return {
    ...details,
    visible_task_ids: visibleTasks.slice(0, TASK_CONTEXT_LIMIT).map(task => task.id),
    visible_task_count: visibleTasks.length,
    ...(selectedIds && {
      selected_task_ids: selectedIds.slice(0, TASK_CONTEXT_LIMIT),
      selected_task_count: selectedIds.length,
    }),
    ...(periodTasks && {
      period_task_ids: periodTasks.slice(0, TASK_CONTEXT_LIMIT).map(task => task.id),
      period_task_count: periodTasks.length,
    }),
  }
}

export function useTaskScreenDetails(report, details, visibleTasks, selection) {
  // Parent renders can rebuild the task lists without changing any reported IDs.
  const snapshot = JSON.stringify(taskScreenDetails(details, visibleTasks, selection))
  useLayoutEffect(() => { report?.(JSON.parse(snapshot)) }, [report, snapshot])
  useLayoutEffect(() => () => report?.(null), [report])
}
