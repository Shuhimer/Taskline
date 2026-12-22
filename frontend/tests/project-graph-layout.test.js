import assert from 'node:assert/strict'
import test from 'node:test'
import {
  layoutProjects, PROJECT_GRAPH_NODE_HEIGHT, PROJECT_GRAPH_NODE_WIDTH,
} from '../src/project-graph-layout.js'

const root = { id: 1, name: 'Root' }
const left = { id: 2, name: 'Left', parent_ids: [1] }
const right = { id: 3, name: 'Right', parent_ids: [1] }
const shared = { id: 4, name: 'Shared', parent_ids: [3, 2, 2] }

function assertGeometry({ nodes, edges, width, height }) {
  for (const [index, node] of nodes.entries()) {
    assert.ok(node.x >= 0 && node.x + PROJECT_GRAPH_NODE_WIDTH <= width)
    assert.ok(node.y >= 0 && node.y + PROJECT_GRAPH_NODE_HEIGHT <= height)
    for (const other of nodes.slice(index + 1)) {
      assert.ok(
        Math.abs(node.x - other.x) >= PROJECT_GRAPH_NODE_WIDTH ||
        Math.abs(node.y - other.y) >= PROJECT_GRAPH_NODE_HEIGHT,
        `Projects ${node.id} and ${other.id} overlap`,
      )
    }
  }

  const byId = new Map(nodes.map(node => [node.id, node]))
  for (const { from, to, points } of edges) {
    const parent = byId.get(from)
    const child = byId.get(to)
    assert.ok(parent.level < child.level)
    assert.ok(points.length >= 2)
    const start = points[0]
    const end = points.at(-1)
    const onCard = ({ x, y }, card) => {
      const right = card.x + PROJECT_GRAPH_NODE_WIDTH
      const bottom = card.y + PROJECT_GRAPH_NODE_HEIGHT
      const approximately = (a, b) => Math.abs(a - b) < 1e-7
      return ((approximately(x, card.x) || approximately(x, right)) && y >= card.y && y <= bottom) ||
        ((approximately(y, card.y) || approximately(y, bottom)) && x >= card.x && x <= right)
    }
    assert.ok(onCard(start, parent))
    assert.ok(onCard(end, child))
  }
}

test('lays out a diamond with one shared node and each direct relationship once', () => {
  const result = layoutProjects([root, left, right, shared])
  assert.deepEqual(result.nodes.map(({ id, parents, children, level }) => [id, parents, children, level]), [
    [1, [], [2, 3], 0], [2, [1], [4], 1], [3, [1], [4], 1], [4, [2, 3], [], 2],
  ])
  assert.deepEqual(result.edges.map(({ from, to }) => [from, to]), [[1, 2], [1, 3], [2, 4], [3, 4]])
  assert.deepEqual(result.isolated, [])
  assertGeometry(result)

  const reordered = layoutProjects([{ ...shared, parent_ids: [2, 2, 3] }, right, root, left])
  assert.deepEqual(reordered.nodes.map(({ id, x, y }) => [id, x, y]), result.nodes.map(({ id, x, y }) => [id, x, y]))
  assert.deepEqual(reordered.edges, result.edges)
})

test('excludes archived and hidden parents and returns active isolated projects separately', () => {
  const archived = { ...right, archived_at: '2026-01-01' }
  const isolated = { id: 5, name: 'Isolated', parent_ids: [3, 99] }
  const result = layoutProjects([isolated, archived, shared, left])
  assert.deepEqual(result.nodes.map(({ id, parents, children, level }) => [id, parents, children, level]), [
    [2, [], [4], 0], [4, [2], [], 1],
  ])
  assert.deepEqual(result.edges.map(({ from, to }) => [from, to]), [[2, 4]])
  assert.deepEqual(result.isolated, [isolated])
  assertGeometry(result)
})

test('returns a zero-size canvas when the filtered projects have no relationships', () => {
  assert.deepEqual(layoutProjects([left]), { nodes: [], edges: [], width: 0, height: 0, isolated: [left] })
  assert.deepEqual(layoutProjects([]), { nodes: [], edges: [], width: 0, height: 0, isolated: [] })
})

for (const count of [100, 150]) {
  test(`lays out ${count} projects with shared children`, context => {
    const projects = Array.from({ length: count }, (_, id) => {
      if (id === 0) return { id }
      const parent_ids = [Math.floor((id - 1) / 3)]
      if (id > 9 && id % 3 === 0) parent_ids.push(Math.floor((id - 4) / 3))
      return { id, parent_ids }
    })
    const start = performance.now()
    const result = layoutProjects(projects)
    context.diagnostic(`Layout took ${Math.round(performance.now() - start)} ms`)
    assert.equal(result.nodes.length, count)
    assert.equal(result.edges.length, projects.reduce((total, project) => total + (project.parent_ids?.length ?? 0), 0))
    assertGeometry(result)
  })
}
