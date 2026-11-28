import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { readImport } from '../src/api.js'

function csv(text) {
  return { name: 'tasks.csv', size: new TextEncoder().encode(text).length, text: async () => text }
}

test('downloadable Korean template imports with hierarchy and default schedules', async () => {
  const text = await readFile(new URL('../public/tasks-example.csv', import.meta.url), 'utf8')
  const { tasks } = await readImport(csv(text))
  assert.equal(tasks.length, 3)
  assert.equal(tasks[0].title, '사용자 계정')
  assert.equal(tasks[1].parent_key, tasks[0].key)
  assert.equal(tasks[2].parent_key, tasks[0].key)
  assert.ok(tasks.every(t => !('planned_start' in t) && !('due_date' in t)))
})

test('CSV keeps quoted commas, quotes, multiline descriptions and supplied dates', async () => {
  const text = 'key,title,description,planned_start,due_date\r\na,"검토, 배포","첫 줄\r\n""확인""",,2026-12-10\r\n'
  const { tasks: [task] } = await readImport(csv(text))
  assert.equal(task.title, '검토, 배포')
  assert.equal(task.description, '첫 줄\r\n"확인"')
  assert.equal(task.due_date, '2026-12-10')
  assert.ok(!('planned_start' in task))
})
