import assert from 'node:assert/strict'
import test from 'node:test'
import { withAncestors, inheritedAdministrators, linkCandidates, projectHierarchyRows, scopedDashboardProjects } from '../src/project-hierarchy.js'

const root = { id: 1, direct_admin: true }
const left = { id: 2, parent_ids: [1], direct_admin: true }
const right = { id: 3, parent_ids: [1], direct_admin: true }
const shared = { id: 4, parent_ids: [2, 3], direct_admin: true }
const bottom = { id: 5, parent_ids: [4], direct_admin: true }

test('hierarchy keeps both incoming relationships but expands the shared branch once', () => {
  const projects = [root, left, right, shared, bottom]
  assert.deepEqual(projectHierarchyRows(projects).map(row => [row.project.id, row.parentId, row.depth, row.reference]), [
    [1, null, 0, false], [2, 1, 1, false], [4, 2, 2, false],
    [5, 4, 3, false], [3, 1, 1, false], [4, 3, 2, true],
  ])
})

test('a filtered or inaccessible parent does not hide a visible matching project', () => {
  assert.deepEqual(projectHierarchyRows([right, shared]).map(row => [row.project.id, row.parentId]), [[3, null], [4, 3]])
  assert.deepEqual(projectHierarchyRows([shared]).map(row => [row.project.id, row.parentId, row.shared]), [[4, null, true]])
})

test('closing the first parent moves the shared subtree to the open parent', () => {
  const projects = [root, left, right, shared, bottom]
  const rows = projectHierarchyRows(projects, new Set([left.id]))
  assert.deepEqual(rows.map(row => [row.project.id, row.parentId, row.hasChildren, row.open, row.shared]), [
    [1, null, true, true, false], [2, 1, true, false, false], [3, 1, true, true, false],
    [4, 3, true, true, true], [5, 4, false, false, false],
  ])
  assert.deepEqual(projectHierarchyRows(projects, new Set([root.id, left.id, right.id, shared.id]))
    .map(row => row.project.id), [root.id])
})

test('branch guides continue through the descendants of a row with a following sibling', () => {
  const rows = projectHierarchyRows([root, left, right, shared, bottom])
  assert.deepEqual(rows.map(row => row.guides), [[], [true], [true, false], [true, false, false], [false], [false, false]])
})

test('dashboard includes each visible project once even with repeated descendant IDs', () => {
  const visible = [root, left, right, shared, bottom]
  assert.deepEqual(scopedDashboardProjects(visible, null), visible)
  assert.deepEqual(scopedDashboardProjects(visible, left), [left])
  assert.deepEqual(scopedDashboardProjects(visible, root, [left, right, shared, shared, bottom, { id: 99 }]), visible)
})

test('link suggestions exclude existing edges, reverse paths, archived and inherited-only projects', () => {
  const archived = { id: 6, direct_admin: true, archived_at: '2026-12-01' }
  const inherited = { id: 7, direct_admin: false }
  const candidate = { id: 8, direct_admin: true }
  const projects = [root, left, right, shared, bottom, archived, inherited, candidate]
  const data = { parents: [root], children: [shared], ancestors: [root], descendants: [shared, bottom] }
  assert.deepEqual(linkCandidates(projects, left.id, data, 'parents'), [right, candidate])
  assert.deepEqual(linkCandidates(projects, left.id, data, 'children'), [right, bottom, candidate])
})

test('inherited access lists one person with each visible or private source', () => {
  const rows = [
    { id: 1, name: 'Alex', source_id: 2, source_name: 'Planning' },
    { id: 1, name: 'Alex', source_id: 3, source_name: 'Operations' },
    { id: 1, name: 'Alex', source_id: null, source_name: null },
    { id: 2, name: 'Lee', source_id: 3, source_name: 'Operations' },
  ]
  assert.deepEqual(inheritedAdministrators(rows), [
    { id: 1, name: 'Alex', sources: ['Planning', 'Operations', null] },
    { id: 2, name: 'Lee', sources: ['Operations'] },
  ])
})

test('parent paths stop at hidden intermediates and deduplicate shared ancestors', () => {
  const visible = [root, left, right, shared, bottom]
  assert.deepEqual(withAncestors(visible, [bottom]), visible)
  assert.deepEqual(withAncestors([root, left, bottom], [bottom]), [bottom])
})
