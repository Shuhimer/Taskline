// Project tags ("labels" in the API): options, the shared home/dashboard filter and its browser storage.
export const MAX_LABELS = 10
const storageKey = userId => 'taskline.project-filter.' + userId

export function readFilter(userId) {
  try {
    const ids = JSON.parse(localStorage.getItem(storageKey(userId)))
    return Array.isArray(ids) ? ids.filter(id => Number.isInteger(id) && id > 0) : []
  } catch {
    return []
  }
}

export function writeFilter(userId, ids) {
  try {
    if (ids.length) localStorage.setItem(storageKey(userId), JSON.stringify(ids))
    else localStorage.removeItem(storageKey(userId))
  } catch {
    // Without storage the filter still works until the page is reloaded.
  }
}

export function labelOptions(projects, locale) {
  // Independently created private tags can become visible together after a membership change.
  const groups = new Map()
  for (const project of projects ?? []) for (const label of project.labels ?? []) {
    const key = label.name.toLowerCase()
    if (!groups.has(key)) groups.set(key, new Map())
    groups.get(key).set(label.id, label)
  }
  return [...groups.values()].map(group => {
    const ids = [...group.keys()].sort((a, b) => a - b)
    const first = group.get(ids[0])
    return ids.length > 1 ? { ...first, ids } : first
  }).sort((a, b) => a.name.localeCompare(b.name, locale) || a.id - b.id)
}

export const filterIds = (options, selected) =>
  options.filter(label => selected.includes(label.id)).flatMap(label => label.ids ?? [label.id])

export const visibleFilter = (options, saved) =>
  options.filter(label => (label.ids ?? [label.id]).some(id => saved.includes(id))).map(label => label.id)

// Match any selected label; no selection means every project.
export const matchesLabels = (project, selected) =>
  !selected.length || (project.labels ?? []).some(label => selected.includes(label.id))

export const cleanLabel = name => name.normalize('NFC').split(/\s+/).filter(Boolean).join(' ')

export function addLabel(names, value, suggestions = []) {
  const name = cleanLabel(value)
  const key = name.toLowerCase()
  if (!name || names.length >= MAX_LABELS || names.some(item => item.toLowerCase() === key)) return names
  return [...names, suggestions.find(item => item.toLowerCase() === key) ?? name]
}

// Recompute each person's workload from the projects left by the filter (null: no filter).
export function filterPeople(people, projectIds) {
  if (!projectIds) return people
  return people.map(person => {
    const tasks = person.tasks.filter(task => projectIds.has(task.project.id))
    const project_ids = person.project_ids.filter(id => projectIds.has(id))
    return { ...person, tasks, project_ids, project_count: project_ids.length, overdue: tasks.filter(task => task.overdue).length }
  }).filter(person => person.tasks.length || person.project_count)
    .sort((a, b) => b.overdue - a.overdue || b.tasks.length - a.tasks.length || a.name.localeCompare(b.name) || a.id - b.id)
}
