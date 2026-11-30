import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { readImport, validateImport, projectSampleCsv } from '../src/api.js'

function csv(text) {
  return { name: 'tasks.csv', size: new TextEncoder().encode(text).length, text: async () => text }
}

for (const [file, title] of [['tasks-example.csv','User accounts'], ['tasks-example.ko.csv','사용자 계정'], ['tasks-example.ja.csv','ユーザーアカウント']]) test(file + ' imports with hierarchy and dates', async () => {
  const text = await readFile(new URL('../public/' + file, import.meta.url), 'utf8')
  const { tasks } = await readImport(csv(text))
  validateImport(tasks)
  assert.equal(tasks.length, 3)
  assert.equal(tasks[0].title, title)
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

test('group deadlines derived before their own start still yield an importable sample', async () => {
  const group = {id:1, title:'그룹', is_leaf:false, planned_start:'2026-12-10', due_date:'2026-12-06'}
  const child = {id:2, title:'작업', is_leaf:true, planned_start:'2026-12-01', due_date:'2026-12-06'}
  const positions = new Map([[1,{depth:0}], [2,{depth:1}]])
  const {tasks} = await readImport(csv(projectSampleCsv([group, child], positions)))
  validateImport(tasks)
  assert.equal(tasks[1].due_date, child.due_date)
  assert.equal(tasks[0].planned_start, group.planned_start)
})
