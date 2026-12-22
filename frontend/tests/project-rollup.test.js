import assert from 'node:assert/strict'
import test from 'node:test'
import { collectPeople, collectRoster, leafMetrics, projectSchedule, projectTasks, taskKey } from '../src/project-rollup-data.js'

const parent = { id: 1, name: 'Parent', role: 'developer' }
const child = { id: 2, name: 'Child', role: 'viewer' }
const requester = { id: 3, name: 'Intake', role: 'requester' }
const scope = (project, tasks = [], members = []) => ({ project, tasks, members })
const leaf = (status, progress, extra = {}) => ({ is_leaf: true, status, progress, ...extra })

test('rollup progress weights every non-rejected leaf equally across projects', () => {
  const current = scope(parent, [
    { is_leaf: false, status: 'doing', progress: 95 },
    leaf('doing', 50, { overdue: true }),
    leaf('todo', 0),
  ])
  const descendant = scope(child, [leaf('done', 100), leaf('rejected', 0)])
  assert.equal(leafMetrics(current.tasks).progress, 25)
  assert.deepEqual(leafMetrics(projectTasks([current, descendant])), {
    total: 4, todo: 1, doing: 1, done: 1, rejected: 1, overdue: 1, progress: 50,
  })
  assert.equal(leafMetrics([leaf('rejected', 0)]).progress, 0)
})

test('task navigation preserves the owning project even when IDs overlap', () => {
  const task = { id: 10, title: 'Review' }
  const rows = projectTasks([scope(parent, [task]), scope(child, [task])])
  assert.deepEqual(rows.map(taskKey), ['1:10', '2:10'])
  assert.deepEqual(rows.map(task => task.projectName), ['Parent', 'Child'])
  assert.equal(task.projectId, undefined)
})

test('project Gantt bars span scheduled tasks and handle dates with one endpoint', () => {
  assert.deepEqual(projectSchedule([
    {},
    { due_date: '2026-01-03' },
    { planned_start: '2026-02-01' },
    { planned_start: '2026-01-31', due_date: '2026-01-15' },
  ]), { planned_start: '2026-01-03', due_date: '2026-02-01' })
  assert.deepEqual(projectSchedule([{}]), { planned_start: null, due_date: null })
})

test('workload merges a person by ID and excludes requester-scoped records', () => {
  const member = { id: 5, name: 'A' }
  const active = leaf('doing', 10, { id: 8, assignee_id: 5, assignee_name: 'A', overdue: true })
  const people = collectPeople([
    scope(parent, [active], [member]),
    scope(child, [leaf('done', 100, { assignee_id: 5 })], [member]),
    scope(requester, [active], [member]),
  ])
  assert.equal(people.length, 1)
  assert.deepEqual([...people[0].projects], [[1, 'Parent'], [2, 'Child']])
  assert.deepEqual(people[0].tasks.map(taskKey), ['1:8'])
  assert.equal(people[0].overdue, 1)
})

test('roster merges memberships and working days across projects', () => {
  const roster = (id, working) => ({ id, data: { members: [{ user_id: 5, name: 'A', working_days: working }] } })
  const rows = collectRoster([scope(parent), scope(child)], [roster(1, [1, 2]), roster(2, [1, 3]), roster(3, [4])])
  assert.equal(rows.length, 1)
  assert.deepEqual([...rows[0].projects], [[1, 'Parent'], [2, 'Child']])
  assert.deepEqual([...rows[0].working], [1, 2, 3])
})
