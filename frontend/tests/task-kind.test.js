import test from 'node:test'
import assert from 'node:assert/strict'
import { isWorkLeaf, subtaskRanges, progressLabel } from '../src/task-kind.js'
import { leafMetrics } from '../src/project-rollup-data.js'

test('empty groups remain structural leaves without a workload or progress', () => {
  const group = {id:1, task_kind:'group', is_leaf:true, status:'todo', progress:null}
  assert.equal(isWorkLeaf(group), false)
  assert.equal(progressLabel(group), '—')
  assert.equal(leafMetrics([group]).total, 0)
  assert.equal(isWorkLeaf({is_leaf:true}), true)
  assert.equal(isWorkLeaf({is_leaf:true, is_actionable:false}), false)
})

test('group brackets span visible work only, through both groups and ordinary parents', () => {
  const rows = [
    {id:1, task_kind:'group', is_leaf:false, planned_start:null, due_date:null},
    {id:2, parent_id:1, task_kind:'group', is_leaf:false},
    {id:3, parent_id:2, is_leaf:false, due_date:'2027-06-10'},
    {id:4, parent_id:3, is_leaf:true, planned_start:'2027-02-07'},
    {id:5, parent_id:1, is_leaf:true, due_date:'2027-03-20'},
    {id:6, parent_id:1, is_leaf:true},
  ]
  const ranges = subtaskRanges(rows)
  assert.deepEqual(ranges.get(1), {planned_start:'2027-02-07', due_date:'2027-03-20'})
  assert.deepEqual(ranges.get(2), {planned_start:'2027-02-07', due_date:'2027-02-07'})
  assert.equal(subtaskRanges(rows.slice(0,3)).size, 0)
  assert.equal(rows[0].due_date, null)
})
