import test from 'node:test'
import assert from 'node:assert/strict'
import { randomGroupHues, visibleGroupHues } from '../src/wbs-colors.js'

test('visible neighbors remain distinct after filtering and reordering identical stored hues', () => {
  const positions = new Map([1,2,3,4,5].map(id => [id, {root: id === 2 ? 1 : id, hue: 212}]))
  for (const ids of [[1,2,3,4,5], [1,2,4], [4,1,2], [1,5], []]) {
    const colors = visibleGroupHues(ids.map(id => ({id})), positions)
    assert.equal(colors.size, new Set(ids.map(id => positions.get(id).root)).size)
    const values = [...colors.values()]
    for (let i = 1; i < values.length; i++) {
      const d = Math.abs(values[i] - values[i-1])
      assert.ok(Math.min(d,360-d) >= 85)
    }
  }
})

test('reapplying changes every visible group and rendering preserves its assigned hue', () => {
  const rows = Array.from({length: 25}, (_, id) => ({id}))
  const positions = new Map(rows.map(({id}) => [id, {root: Math.floor(id / 2), hue: 210}]))
  let previous = new Map()
  for (let pass = 0; pass < 10; pass++) {
    const colors = randomGroupHues(rows, positions, previous)
    assert.deepEqual(visibleGroupHues(rows, positions, colors), colors)
    for (const [root, hue] of colors) assert.notEqual(hue, previous.get(root))
    previous = colors
  }
})
