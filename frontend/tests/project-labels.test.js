import assert from 'node:assert/strict'
import test from 'node:test'
import { addLabel, filterIds, visibleFilter, filterPeople, labelOptions, matchesLabels, readFilter, writeFilter } from '../src/project-labels.js'

const web = { id: 1, name: 'Web' }, ops = { id: 2, name: 'Ops' }

test('options are unique across projects and any selected label matches', () => {
  const projects = [{ labels: [web, ops] }, { labels: [web] }, { labels: [] }, {}]
  assert.deepEqual(labelOptions(projects, 'en'), [ops, web])
  assert.deepEqual(labelOptions(null, 'en'), [])
  assert.deepEqual(projects.map(p => matchesLabels(p, [2, 9])), [true, false, false, false])
  assert.ok(projects.every(p => matchesLabels(p, [])))
})

test('typed labels are cleaned, reuse existing spelling and stay unique', () => {
  assert.deepEqual(addLabel([], '  web ', ['Web']), ['Web'])
  assert.deepEqual(addLabel(['Web'], 'WEB'), ['Web'])
  assert.deepEqual(addLabel(['Web'], '  '), ['Web'])
  const ten = Array.from({ length: 10 }, (_, i) => 'l' + i)
  assert.equal(addLabel(ten, 'more'), ten)
})

test('developer workload is recomputed for the filtered projects', () => {
  const task = (id, project, overdue) => ({ id, overdue, project: { id: project } })
  const people = [
    { id: 1, name: 'A', tasks: [task(1, 10, true), task(2, 20, false)], overdue: 1, project_ids: [10, 20], project_count: 2 },
    { id: 2, name: 'B', tasks: [], overdue: 0, project_ids: [20], project_count: 1 },
    { id: 3, name: 'C', tasks: [], overdue: 0, project_ids: [10], project_count: 1 },
    { id: 4, name: 'D', tasks: [task(3, 20, true)], overdue: 1, project_ids: [], project_count: 0 },
  ]
  assert.equal(filterPeople(people, null), people)
  assert.deepEqual(filterPeople(people, new Set([20])).map(p => [p.name, p.tasks.length, p.overdue, p.project_count]),
    [['D', 1, 1, 0], ['A', 1, 0, 1], ['B', 0, 0, 1]])
})

test('the last filter is kept per user and damaged or blocked storage means no filter', () => {
  const store = new Map()
  globalThis.localStorage = { getItem: k => store.get(k) ?? null, setItem: (k, v) => store.set(k, v), removeItem: k => store.delete(k) }
  writeFilter(7, [1, 2])
  assert.deepEqual(readFilter(7), [1, 2])
  assert.deepEqual(readFilter(8), [])
  writeFilter(7, [])
  assert.equal(store.size, 0)
  store.set('taskline.project-filter.7', '{broken')
  assert.deepEqual(readFilter(7), [])
  globalThis.localStorage = { getItem() { throw new Error('blocked') }, setItem() { throw new Error('blocked') } }
  writeFilter(7, [1])
  assert.deepEqual(readFilter(7), [])
  delete globalThis.localStorage
})

test('private tags with matching names filter together only while visible', () => {
  const privateTag = { id: 9, name: 'WEB' }
  const projects = [{ labels: [privateTag] }, { labels: [web] }, { labels: [ops] }]
  const options = labelOptions(projects, 'en')
  assert.equal(options.length, 2)
  const selected = visibleFilter(options, [9])
  const ids = filterIds(options, selected)
  assert.deepEqual(projects.map(project => matchesLabels(project, ids)), [true, true, false])
  const remaining = labelOptions(projects.slice(0, 1), 'en')
  assert.deepEqual(remaining, [privateTag])
  assert.deepEqual(visibleFilter(remaining, ids), [9])
  assert.deepEqual(visibleFilter(remaining, [1]), [])
})
