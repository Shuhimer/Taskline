import assert from 'node:assert/strict'
import test from 'node:test'
import { projectScreenDetails, taskScreenDetails, screenRows } from '../src/task-screen.js'
import { dayPosition, monthPosition, taskBarBounds } from '../src/wbs-period.js'

test('screen snapshots retain row order and selected tasks outside the visible filters', () => {
  const visible = [{ id: 9 }, { id: 3 }]
  assert.deepEqual(taskScreenDetails({ view: 'tasks' }, visible, { selectedIds: [9, 11] }), {
    view: 'tasks', visible_task_ids: [9, 3], visible_task_count: 2,
    selected_task_ids: [9, 11], selected_task_count: 2,
  })
  assert.deepEqual(taskScreenDetails({ view: 'board' }, []), {
    view: 'board', visible_task_ids: [], visible_task_count: 0,
  })
})

test('large screen snapshots carry counts alongside the bounded task IDs', () => {
  const tasks = Array.from({ length: 501 }, (_, i) => ({ id: i + 1 }))
  const snapshot = taskScreenDetails({ view: 'wbs' }, tasks, { periodTasks: tasks })
  assert.equal(snapshot.visible_task_ids.length, 500)
  assert.equal(snapshot.visible_task_count, 501)
  assert.equal(snapshot.period_task_ids.length, 500)
  assert.equal(snapshot.period_task_count, 501)
})

test('WBS period membership matches visible bars, including overlapping and boundary dates', () => {
  const rows = [
    { id: 1, planned_start: '2028-01-10', due_date: '2028-03-14' },
    { id: 2, planned_start: '2028-01-31' },
    { id: 3, due_date: '2028-02-29' },
    { id: 4, planned_start: '2028-03-01' },
    { id: 5 },
  ]
  for (const position of [monthPosition, dayPosition]) {
    const start = position('2028-02-01')
    const end = position('2028-03-01')
    const periodTasks = rows.filter(task => taskBarBounds(task, start, end, position))
    const snapshot = taskScreenDetails({ view: 'wbs' }, rows, { periodTasks })
    assert.deepEqual(snapshot.visible_task_ids, [1, 2, 3, 4, 5])
    assert.deepEqual(snapshot.period_task_ids, [1, 3])
    assert.deepEqual(taskBarBounds(rows[0], start, end, position), { left: start, right: end })
  }
})

test('project and library context distinguish empty results from omitted and truncated rows', () => {
  assert.deepEqual(screenRows('project', []), { visible_project_ids: [], visible_project_count: 0 })
  const rows = Array.from({ length: 503 }, (_, i) => ({ id: i + 7, title: 'not sent' }))
  assert.deepEqual(screenRows('document', rows), {
    visible_document_ids: rows.slice(0, 500).map(row => row.id), visible_document_count: 503,
  })
})

test('Home graph context reports the filters and the selected project within them', () => {
  const projects = [{ id: 7 }, { id: 4 }]
  assert.deepEqual(projectScreenDetails('home', projects, [3], 'release', 'graph', 4), {
    view: 'home', project_label_ids: [3], search: 'release', visible_project_ids: [7, 4],
    visible_project_count: 2, project_display: 'graph', selected_project_id: 4,
  })
  assert.equal(projectScreenDetails('home', projects, [], '', 'graph', 5).selected_project_id, null)
  assert.equal(projectScreenDetails('home', projects, [], '', 'cards', 4).selected_project_id, undefined)
  assert.equal(projectScreenDetails('home', projects, [], '', 'hierarchy').project_display, 'hierarchy')
  assert.equal(projectScreenDetails('dashboard_projects', projects, [], '', 'graph', 4).project_display, undefined)
})

test('a selected graph node outside the first 500 rows remains in the bounded snapshot', () => {
  const projects = Array.from({ length: 501 }, (_, index) => ({ id: index + 1 }))
  const snapshot = projectScreenDetails('home', projects, [], '', 'graph', 501)
  assert.deepEqual(snapshot.visible_project_ids, [...projects.slice(0, 499).map(({ id }) => id), 501])
  assert.equal(snapshot.visible_project_count, 501)
  assert.equal(snapshot.selected_project_id, 501)
})
