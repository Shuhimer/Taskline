// Keep the root first and visit each accessible project only once.
export function projectScope(projects, root) {
  const children = new Map()
  for (const project of projects ?? []) {
    for (const parent of project.parent_ids ?? []) {
      if (!children.has(parent)) children.set(parent, [])
      children.get(parent).push(project)
    }
  }
  const seen = new Set([root.id])
  const scope = [root]
  for (const item of scope) {
    for (const child of children.get(item.id) ?? []) {
      if (seen.has(child.id)) continue
      scope.push(child)
      seen.add(child.id)
    }
  }
  return scope
}
