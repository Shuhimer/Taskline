import test from 'node:test'
import assert from 'node:assert/strict'
import { visibleGroupHues } from '../src/wbs-colors.js'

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
