import { Graph, layout } from '@dagrejs/dagre'

export const PROJECT_GRAPH_NODE_WIDTH = 242
export const PROJECT_GRAPH_NODE_HEIGHT = 148

function compareIds(a, b) {
  if (typeof a !== typeof b) return typeof a === 'number' ? -1 : 1
  return a < b ? -1 : a > b ? 1 : 0
}

export function layoutProjects(projects) {
  const active = projects.filter(project => !project.archived_at)
    .sort((a, b) => compareIds(a.id, b.id))
  const entries = new Map(active.map((project, index) => [project.id, {
    project,
    key: `project-${index}`,
    parents: [],
    children: [],
  }]))

  for (const { project, parents } of entries.values()) {
    const directParents = new Set(project.parent_ids ?? [])
    for (const id of [...directParents].sort(compareIds)) {
      const parent = entries.get(id)
      if (!parent || id === project.id) continue
      parents.push(id)
      parent.children.push(project.id)
    }
  }

  const graph = new Graph()
  graph.setGraph({ rankdir: 'TB', nodesep: 44, ranksep: 92, ranker: 'tight-tree' })
  const isolated = []
  const connected = []
  for (const entry of entries.values()) {
    if (entry.parents.length || entry.children.length) {
      connected.push(entry)
      graph.setNode(entry.key, { width: PROJECT_GRAPH_NODE_WIDTH, height: PROJECT_GRAPH_NODE_HEIGHT })
    } else {
      isolated.push(entry.project)
    }
  }
  if (!connected.length) return { nodes: [], edges: [], width: 0, height: 0, isolated }

  for (const { key, parents } of connected) {
    for (const id of parents) graph.setEdge(entries.get(id).key, key, {})
  }
  layout(graph)

  const rows = [...new Set(connected.map(({ key }) => graph.node(key).y))].sort((a, b) => a - b)
  const levels = new Map(rows.map((y, index) => [y, index]))
  const nodes = connected.map(({ key, project, parents, children }) => {
    const { x, y } = graph.node(key)
    return {
      id: project.id,
      x: x - PROJECT_GRAPH_NODE_WIDTH / 2,
      y: y - PROJECT_GRAPH_NODE_HEIGHT / 2,
      project,
      parents,
      children,
      level: levels.get(y),
    }
  })
  const edges = connected.flatMap(({ key, project, parents }) => parents.map(from => ({
    from,
    to: project.id,
    points: graph.edge(entries.get(from).key, key).points,
  })))
  // For adjacent ranks, distribute ports across the flat sides of the cards.
  // Keep Dagre's routing when an edge crosses intermediate ranks.
  const byId = new Map(nodes.map(n => [n.id, n]))
  if (edges.every(e => byId.get(e.to).level === byId.get(e.from).level + 1)) {
    const layers = rows.map(() => [])
    for (const node of nodes) layers[node.level].push(node)
    const horizontal = (a, b) => byId.get(a).x - byId.get(b).x
    for (const layer of layers) {
      const slots = layer.map(n => n.x).sort((a, b) => a - b)
      // Place shared children between parents without changing the available slots.
      const target = node => node.parents.length
        ? node.parents.reduce((sum, id) => sum + byId.get(id).x, 0) / node.parents.length : node.x
      layer.sort((a, b) => target(a) - target(b) || a.x - b.x)
      const preferred = layer.reduce((sum, node) => sum + target(node), 0) / layer.length
      const offset = Math.max(-slots[0], Math.min(graph.graph().width - PROJECT_GRAPH_NODE_WIDTH - slots.at(-1),
        preferred - (slots[0] + slots.at(-1)) / 2))
      layer.forEach((node, i) => { node.x = slots[i] + offset })
    }
    const ports = new Map()
    for (const node of nodes) {
      for (const group of [node.children, node.parents]) {
        const order = [...group].sort(horizontal)
        order.forEach((id, i) => ports.set(node.id + ':' + id,
          node.x + PROJECT_GRAPH_NODE_WIDTH * (i + 1) / (order.length + 1)))
      }
    }
    for (const edge of edges) {
      const { from, to } = edge
      edge.points = [
        { x: ports.get(from + ':' + to), y: byId.get(from).y + PROJECT_GRAPH_NODE_HEIGHT },
        { x: ports.get(to + ':' + from), y: byId.get(to).y },
      ]
    }
  }
  const { width, height } = graph.graph()
  return { nodes, edges, width, height, isolated }
}

export function pathsFrom(start, byId) {
  const direct = new Set([...start.parents, ...start.children])
  const related = new Set([start.id])
  const paths = new Set()
  for (const direction of ['parents', 'children']) {
    const pending = [start]
    while (pending.length) {
      const node = pending.pop()
      for (const id of node[direction]) {
        paths.add(direction === 'parents' ? id + '-' + node.id : node.id + '-' + id)
        if (!related.has(id)) pending.push(byId.get(id))
        related.add(id)
      }
    }
  }
  return { direct, related, paths }
}

// Retain the layout's intermediate waypoints on edges that skip ranks.
export function connector(points) {
  const first = points[0], last = points.at(-1)
  if (points.length <= 3) {
    const middle = (first.y + last.y) / 2
    return `M${first.x},${first.y} C${first.x},${middle} ${last.x},${middle} ${last.x},${last.y}`
  }
  return points.map(({ x, y }, index) => (index ? 'L' : 'M') + x + ',' + y).join(' ')
}
