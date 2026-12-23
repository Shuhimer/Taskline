export const isGroup = task => task?.task_kind === 'group'

// A group without children is a structural leaf, never an item of work.
export const isWorkLeaf = task => !isGroup(task) && (task?.is_actionable ?? task?.is_leaf)

export const progressLabel = task => task.progress == null ? '—' : task.progress + '%'

// The tree arrives parent-first. Use only the filtered, authorized work leaves,
// before collapsing rows. Never write the display range back into a task.
export function subtaskRanges(tasks) {
  const ranges = new Map()
  for (let i = tasks.length - 1; i >= 0; i--) {
    const task = tasks[i]
    if (task.parent_id == null) continue
    const dates = isWorkLeaf(task) ? task : ranges.get(task.id)
    if (!dates) continue
    const first = dates.planned_start || dates.due_date
    const last = dates.due_date || dates.planned_start
    if (!first) continue
    const prior = ranges.get(task.parent_id)
    ranges.set(task.parent_id, {
      planned_start: prior?.planned_start < first ? prior.planned_start : first,
      due_date: prior?.due_date > last ? prior.due_date : last,
    })
  }
  return ranges
}
