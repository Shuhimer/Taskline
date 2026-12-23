import { isWorkLeaf } from './task-kind.js'

export const taskKey = task => task.projectId + ':' + task.id

export function projectTasks(scopes) {
  return scopes.flatMap(({ project, tasks }) => tasks.map(task => ({
    ...task, projectId: project.id, projectName: project.name,
  })))
}

export function leafMetrics(tasks) {
  const metrics = { total: 0, todo: 0, doing: 0, done: 0, rejected: 0, overdue: 0, progress: 0 }
  let progress = 0
  for (const task of tasks) {
    if (!isWorkLeaf(task)) continue
    metrics.total++
    metrics[task.status]++
    if (task.overdue) metrics.overdue++
    if (task.status !== 'rejected') progress += task.progress
  }
  const eligible = metrics.total - metrics.rejected
  metrics.progress = eligible ? Math.round(progress / eligible * 10) / 10 : 0
  return metrics
}

export function projectSchedule(tasks) {
  let start = null
  let end = null
  for (const task of tasks) {
    const last = task.due_date || task.planned_start
    if (!last) continue
    const first = task.planned_start && task.planned_start <= last ? task.planned_start : last
    if (!start || first < start) start = first
    if (!end || last > end) end = last
  }
  return { planned_start: start, due_date: end }
}

export function collectPeople(scopes) {
  const people = new Map()
  for (const { project, members, tasks } of scopes) {
    // A requester sees their own requests and has no workload or membership access.
    if (project.role === 'requester' || project.requester_scope) continue
    function person(id, name) {
      if (!people.has(id)) people.set(id, { id, name, projects: new Map(), tasks: [], overdue: 0 })
      const row = people.get(id)
      row.projects.set(project.id, project.name)
      return row
    }
    for (const member of members) person(member.id, member.name)
    for (const task of tasks) {
      if (!isWorkLeaf(task) || task.status !== 'doing' || task.assignee_id == null) continue
      const row = person(task.assignee_id, task.assignee_name)
      row.tasks.push({ ...task, projectId: project.id, projectName: project.name })
      if (task.overdue) row.overdue++
    }
  }
  return [...people.values()]
}

export function collectRoster(scopes, rows) {
  const people = new Map()
  const names = new Map(scopes.map(({ project }) => [project.id, project.name]))
  for (const { id, data } of rows) {
    if (!data || !names.has(id)) continue
    for (const member of data.members) {
      if (!people.has(member.user_id)) {
        people.set(member.user_id, { id: member.user_id, name: member.name, projects: new Map(), working: new Set() })
      }
      const person = people.get(member.user_id)
      person.projects.set(id, names.get(id))
      for (const day of member.working_days) person.working.add(day)
    }
  }
  return [...people.values()]
}
