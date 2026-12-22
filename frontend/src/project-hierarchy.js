// The project list includes only relationships visible to the current user.
// Applying the same rule to the filtered list keeps matching projects reachable.
export function projectHierarchyRows(projects) {
  const visible = new Set(projects.map(project => project.id))
  const children = new Map()
  const roots = []
  for (const project of projects) {
    const parents = (project.parent_ids ?? []).filter(id => visible.has(id))
    if (!parents.length) roots.push(project)
    for (const id of parents) {
      if (!children.has(id)) children.set(id, [])
      children.get(id).push(project)
    }
  }

  // Render a shared project under each immediate parent. Expand it once so
  // the number of rows stays proportional to the visible projects and links.
  const rows = []
  const expanded = new Set()
  const stack = roots.map(project => ({ project, depth: 0, parentId: null })).reverse()
  while (stack.length) {
    const row = stack.pop()
    const { project, depth } = row
    const reference = expanded.has(project.id)
    rows.push({ ...row, reference })
    if (reference) continue
    expanded.add(project.id)
    const branch = children.get(project.id) ?? []
    for (let index = branch.length - 1; index >= 0; index--) {
      stack.push({ project: branch[index], depth: depth + 1, parentId: project.id })
    }
  }
  return rows
}

export function scopedDashboardProjects(projects, root, descendants = []) {
  if (!root) return projects
  const ids = new Set([root.id, ...descendants.map(project => project.id)])
  return projects.filter(project => ids.has(project.id))
}

export function linkCandidates(projects, projectId, hierarchy, direction) {
  const excluded = new Set([projectId, ...hierarchy[direction].map(project => project.id)])
  // Adding an edge against an existing path would create a cycle.
  const oppositePath = direction === 'children' ? hierarchy.ancestors : hierarchy.descendants
  for (const project of oppositePath) excluded.add(project.id)
  return projects.filter(project => project.direct_admin && !project.archived_at && !excluded.has(project.id))
}

export function inheritedAdministrators(items) {
  const admins = new Map()
  for (const item of items) {
    if (!admins.has(item.id)) admins.set(item.id, { id: item.id, name: item.name, sources: new Map() })
    admins.get(item.id).sources.set(item.source_id, item.source_name)
  }
  return [...admins.values()].map(({ sources, ...admin }) => ({ ...admin, sources: [...sources.values()] }))
}
