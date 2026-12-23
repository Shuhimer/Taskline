import test from 'node:test'
import assert from 'node:assert/strict'
import { proposalExecution, proposalReview } from '../src/proposal-review.js'
const t = en => en

test('schedule review distinguishes clearing dates from unknown original dates', () => {
  const action = { name: 'schedule_task', path: '/api/projects/9/tasks/12/schedule', body: { planned_start: null, due_date: '2026-07-12', has_base: true, base_planned_start: '2026-07-01', base_due_date: null } }
  const result = proposalReview(action, t)
  assert.equal(result.target, 'Project #9 · Task #12')
  assert.deepEqual(result.rows, [{ label: 'Planned start', before: '2026-07-01', after: 'None' }, { label: 'Due date', before: 'None', after: '2026-07-12' }])
  assert.equal(proposalReview({ ...action, body: { due_date: '2026-07-12' } }, t).rows[0].before, 'Not provided')
})

test('business changes require a stored proposal and preserve its original index', () => {
  const action = { name: 'schedule_task', method: 'PUT', path: '/api/projects/1/tasks/2/schedule' }
  assert.deepEqual(proposalExecution(action, 91, 4), { kind: 'stored', path: '/agent/history/91/apply', body: { index: 4 } })
  assert.deepEqual(proposalExecution(action, null, 4), { kind: 'unavailable' })
  assert.deepEqual(proposalExecution({ name: 'export_tasks', method: 'GET' }, null, 0), { kind: 'download' })
  assert.deepEqual(proposalExecution({ name: 'replace_attachment', method: 'PUT' }, null, 0), { kind: 'upload' })
  assert.deepEqual(proposalExecution({ name: 'unknown_read', method: 'GET' }, 91, 0), { kind: 'unavailable' })
})

test('sensitive actions require confirmation and query arguments remain reviewable', () => {
  const result = proposalReview({ name: 'reset_roster_month', method: 'DELETE', path: '/api/projects/3/roster/members/7/month', query: { month: '2026-02-01' } }, t)
  assert.equal(result.confirm, true)
  assert.equal(result.target, 'Project #3 · Member #7')
  assert.deepEqual(result.rows, [{ label: 'Month', value: '2026-02-01' }])
  assert.equal(proposalReview({ name: 'create_task', method: 'POST', path: '/api/projects/3/tasks', body: { title: 'Task' } }, t).confirm, false)
})

test('type conversion requires confirmation and shows the previous and requested kinds', () => {
  const action = {name:'set_task_kind', path:'/api/projects/7/tasks/4/kind', method:'PUT',
    body:{base_kind:'task', task_kind:'group', base_version:2}}
  const review = proposalReview(action, t)
  assert.equal(review.confirm, true)
  assert.deepEqual(review.rows, [{label:'Task type', before:'Regular task', after:'Group'}])
  assert.equal(proposalExecution(action, 12, 0).kind, 'stored')
})
