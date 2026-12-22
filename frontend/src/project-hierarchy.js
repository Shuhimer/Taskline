// The project list includes only relationships visible to the current user.
// Applying the same rule to the filtered list keeps matching projects reachable.
export function projectHierarchyRows(projects, collapsed = new Set()) {
  const visible = new Set(projects.map(project => project.id))
  const children = new Map()
  const roots = []
  const shared = new Set()
  for (const project of projects) {
    const parents = new Set(project.parent_ids)
    const displayedParents = [...parents].filter(id => visible.has(id))
    if (!displayedParents.length) roots.push(project)
    if (parents.size > 1) shared.add(project.id)
    for (const id of displayedParents) {
      if (!children.has(id)) children.set(id, [])
      children.get(id).push(project)
    }
  }

  // Render a shared project under each immediate parent. Expand it once so
  // the number of rows stays proportional to the visible projects and links.
  const rows = []
  const expanded = new Set()
  const stack = roots.map(project => ({ project, depth: 0, parentId: null, guides: [] })).reverse()
  while (stack.length) {
    const row = stack.pop()
    const { project, depth, guides } = row
    const reference = expanded.has(project.id)
    const branch = children.get(project.id) ?? []
    const hasChildren = !reference && branch.length > 0
    const open = hasChildren && !collapsed.has(project.id)
    rows.push({ ...row, reference, shared: shared.has(project.id), hasChildren, open })
    if (reference) continue
    expanded.add(project.id)
    if (!open) continue
    for (let index = branch.length - 1; index >= 0; index--) {
      // Keep the most recent six levels legible on narrow screens.
      stack.push({ project: branch[index], depth: depth + 1, parentId: project.id,
        guides: [...guides.slice(-5), index < branch.length - 1] })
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

// A missing intermediate project terminates the path, even when a grandparent is visible.
export function withAncestors(projects, matches) {
  const byId = new Map(projects.map(project => [project.id, project]))
  const ids = new Set(matches.map(project => project.id))
  for (const id of ids) {
    for (const parent of byId.get(id)?.parent_ids ?? []) {
      if (byId.has(parent)) ids.add(parent)
    }
  }
  return projects.filter(project => ids.has(project.id))
}
