import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { readImport, validateImport, projectSampleCsv } from '../src/api.js'

function csv(text) {
  return { name: 'tasks.csv', size: new TextEncoder().encode(text).length, text: async () => text }
}

test('downloadable Korean template imports with hierarchy and explicit schedules', async () => {
  const text = await readFile(new URL('../public/tasks-example.csv', import.meta.url), 'utf8')
  const { tasks } = await readImport(csv(text))
  validateImport(tasks)
  assert.equal(tasks.length, 3)
  assert.equal(tasks[0].title, '사용자 계정')
  assert.deepEqual(tasks.map(t => t.depth), [0,1,1])
  assert.ok(tasks.every(t => !('key' in t)))
  assert.equal(tasks[1].planned_start,'2026-12-01')
  assert.equal(tasks[1].due_date,'2026-12-04')
})

test('CSV keeps quoted commas, quotes, multiline descriptions and supplied dates', async () => {
  const text = 'key,title,description,planned_start,due_date\r\na,"검토, 배포","첫 줄\r\n""확인""",,2026-12-10\r\n'
  const { tasks: [task] } = await readImport(csv(text))
  assert.equal(task.title, '검토, 배포')
  assert.equal(task.description, '첫 줄\r\n"확인"')
  assert.equal(task.due_date, '2026-12-10')
  assert.ok(!('planned_start' in task))
})

test('project sample caps at five rows and preserves literal titles and quoted descriptions', async () => {
  const records = Array.from({length:7}, (_,id) => ({id,title:'=검토',description:'첫 줄, "확인"\n둘째 줄'}))
  const positions = new Map(records.map(({id}) => [id,{depth:id ? 1 : 0}]))
  const {tasks} = await readImport(csv(projectSampleCsv(records, positions)))
  validateImport(tasks)
  assert.equal(tasks.length,5)
  assert.equal(tasks[1].description,records[1].description)
  assert.equal(tasks[1].title,records[1].title)
  assert.throws(() => validateImport([{title:'검토',due_date:'2026-02-30'}]),/YYYY-MM-DD/)
})
