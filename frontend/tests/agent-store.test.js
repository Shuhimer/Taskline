import test from 'node:test'
import assert from 'node:assert/strict'

globalThis.sessionStorage = (() => { const m = new Map(); return { getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), removeItem: k => m.delete(k), get length() { return m.size }, key: i => [...m.keys()][i] } })()
const calls = []
globalThis.fetch = async (url, options = {}) => {
  calls.push([url, options.method || 'GET', options.body && JSON.parse(options.body)])
  const reply = globalThis.nextReply
  if (reply instanceof Error) throw reply
  return { status: reply.status || 200, ok: (reply.status || 200) < 400, json: async () => reply.body }
}
const store = await import('../src/agent-store.js')

test('drafts survive switching conversations and reload from storage', () => {
  store.update('/agent/history', { message: 'draft', autoApply: true })
  store.update('/agent/history?project_id=2', { message: 'other' })
  assert.equal(store.getState('/agent/history').message, 'draft')
  assert.deepEqual(JSON.parse(sessionStorage.getItem('taskline-agent:/agent/history')), { message: 'draft', autoApply: true })
  store.resetAgentStore()
  assert.equal(store.getState('/agent/history').message, '')
})

test('send stores an idempotent key and swaps the placeholder for the answer', async () => {
  store.resetAgentStore()
  const path = '/agent/history?project_id=3'
  globalThis.nextReply = { body: [] }
  await store.loadHistory(path)
  globalThis.nextReply = { body: { message: 'Hello', history_id: 9, proposals: [{ name: 'create_task', method: 'POST' }], receipts: [], tools: [], question: null, sources: [] } }
  await store.send(path, { text: 'Hi', projectId: 3, screen: {}, applyChanges: false, onScreenAction: () => true, onChanged() {}, failedScreenText: 'x' })
  const chat = calls.at(-1)
  assert.equal(chat[0], '/api/agent/chat')
  assert.match(chat[2].request_key, /^[A-Za-z0-9_-]{8,64}$/)
  const turns = store.getState(path).turns
  assert.deepEqual(turns.map(t => [t.role, t.status]), [['user', 'done'], ['assistant', 'done']])
  assert.equal(turns[1].id, 9)
  assert.equal(turns[1].proposals[0].name, 'create_task')
})

test('applied proposals are restored from history and marked once applied', async () => {
  store.resetAgentStore()
  const path = '/agent/history'
  globalThis.nextReply = { body: [{ id: 4, role: 'assistant', content: 'x', status: 'done', proposals: [{ name: 'a' }], applied: [0] }] }
  await store.loadHistory(path)
  assert.deepEqual(store.getState(path).turns[0].applied, [0])
})

test('a pending answer is re-read until the server finishes it', async () => {
  store.resetAgentStore()
  const path = '/agent/history'
  globalThis.nextReply = { body: [{ id: 1, role: 'user', content: 'q', status: 'done' }, { id: 2, role: 'assistant', content: '', status: 'pending' }] }
  await store.loadHistory(path)
  assert.equal(store.getState(path).busy, true)
  assert.equal(store.pendingElsewhere('/agent/history?project_id=1'), 1)
  globalThis.nextReply = { body: [{ id: 1, role: 'user', content: 'q', status: 'done' }, { id: 2, role: 'assistant', content: 'a', status: 'done' }] }
  await new Promise(resolve => setTimeout(resolve, 2300))
  assert.equal(store.getState(path).busy, false)
  assert.equal(store.getState(path).turns[1].content, 'a')
  store.resetAgentStore()
})

const wbsAction = { type: 'set_wbs_view', period_mode: 'auto' }
const poll = async t => {
  t.mock.timers.tick(2000)
  await new Promise(resolve => setImmediate(resolve))
}

async function sendWbs(reply, onScreenAction) {
  store.resetAgentStore()
  const path = '/agent/history?project_id=4'
  globalThis.nextReply = { body: [] }
  await store.loadHistory(path)
  globalThis.nextReply = reply
  await store.send(path, { text: 'Show the WBS automatically', projectId: 4, screen: { view: 'wbs' }, applyChanges: false,
    onScreenAction, onChanged() {}, failedScreenText: 'The requested view is unavailable.' })
  return { path, key: calls.at(-1)[2].request_key }
}

function wbsReply(key, status = 'done') {
  return { id: 19, role: 'assistant', request_key: key, status, content: 'WBS updated', screen_action: wbsAction }
}

test('a disconnected request applies only its own completed WBS action, once', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const actions = []
  const { path, key } = await sendWbs(new Error('Disconnected'), action => { actions.push(action); return true })
  globalThis.nextReply = { body: [] }
  await poll(t)
  assert.equal(store.getState(path).busy, true)
  globalThis.nextReply = { body: [wbsReply('another-request'), wbsReply(key, 'pending')] }
  await poll(t)
  assert.deepEqual(actions, [])
  globalThis.nextReply = { body: [wbsReply('another-request'), wbsReply(key)] }
  await poll(t)
  assert.equal(store.getState(path).busy, false)
  assert.deepEqual(actions, [wbsAction])
  await store.loadHistory(path, { force: true })
  assert.deepEqual(actions, [wbsAction])
})

test('a pending POST reply waits for completion and reports an unavailable originating screen', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  let calls = 0
  const { path, key } = await sendWbs({ body: { status: 'pending', history_id: 19, screen_action: wbsAction } }, () => { calls++; return false })
  assert.equal(store.getState(path).turns.at(-1).status, 'pending')
  assert.equal(calls, 0)
  globalThis.nextReply = { body: [wbsReply(key)] }
  await poll(t)
  assert.equal(calls, 1)
  assert.equal(store.getState(path).turns.at(-1).content, 'The requested view is unavailable.')
})

test('reloading a pending conversation restores its answer without replaying a WBS action', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const actions = []
  const { path, key } = await sendWbs(new Error('Disconnected'), action => { actions.push(action); return true })
  store.resetAgentStore()
  globalThis.nextReply = { body: [wbsReply(key, 'pending')] }
  await store.loadHistory(path)
  globalThis.nextReply = { body: [wbsReply(key)] }
  await poll(t)
  assert.deepEqual(actions, [])
  assert.equal(store.getState(path).busy, false)
  assert.equal(store.getState(path).turns.at(-1).content, 'WBS updated')
})

test('reset deletes the stored conversation and keeps it on failure', async () => {
  store.resetAgentStore()
  const path = '/agent/history?project_id=5'
  globalThis.nextReply = { body: [{ id: 1, role: 'user', content: 'Hi', status: 'done' }] }
  await store.loadHistory(path)
  store.update(path, { message: 'draft' })
  globalThis.nextReply = { status: 409, body: { detail: 'Wait for the current answer to finish before starting a new conversation.' } }
  assert.equal(await store.reset(path), false)
  assert.equal(store.getState(path).turns.length, 1)
  assert.match(store.getState(path).error, /Wait/)
  globalThis.nextReply = { status: 204, body: null }
  assert.equal(await store.reset(path), true)
  assert.deepEqual(calls.at(-1).slice(0, 2), ['/api' + path, 'DELETE'])
  assert.equal(store.getState(path).turns.length, 0)
  assert.equal(store.getState(path).message, '')
})

test('a role change discards cached turns before authorized history is restored', async () => {
  store.resetAgentStore()
  const path = '/agent/history?project_id=16'
  globalThis.nextReply = { body: [{ role: 'assistant', content: 'Member task' }] }
  await store.refreshHistory(path, 'developer')
  assert.equal(store.getState(path).turns.length, 1)
  globalThis.nextReply = { body: [] }
  const refresh = store.refreshHistory(path, 'requester')
  assert.equal(store.getState(path).turns.length, 0)
  await refresh
  assert.equal(store.getState(path).turns.length, 0)
})

test('five missing replies restore the prompt and retry with the original key, context and intent', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  store.resetAgentStore()
  const path = '/agent/history?project_id=7'
  globalThis.nextReply = { body: [] }
  await store.refreshHistory(path, 'developer')
  const text = 'Summarize'
  store.update(path, { message: text, autoApply: true })
  globalThis.nextReply = new Error('Disconnected')
  const screen = { view: 'documents', document_id: 5, document_revision: 2, document_title: 'Plan', document_filename: 'plan.md', document_status: 'ready' }
  await store.send(path, { text, projectId: 7, screen, target: "Plan · plan.md · Version 2", applyChanges: true })
  const original = calls.at(-1)[2]
  assert.deepEqual(original.screen, { view: 'documents', document_id: 5, document_revision: 2 })
  globalThis.nextReply = { body: [] }
  for (let i = 0; i < 4; i++) await poll(t)
  assert.equal(store.getState(path).busy, true)
  await poll(t)
  const recovered = store.getState(path)
  assert.equal(recovered.busy, false)
  assert.deepEqual(recovered.turns, [])
  assert.equal(recovered.message, text)
  assert.ok(recovered.error)
  const saved = JSON.parse(sessionStorage.getItem('taskline-agent:' + path)).retry
  assert.deepEqual(saved.body, original)
  assert.equal(saved.target, 'Plan · plan.md · Version 2')
  globalThis.nextReply = { body: { message: 'Answer', history_id: 9 } }
  await store.send(path, { text, retryOriginal: true, projectId: 7, screen: { view: 'board' }, applyChanges: false })
  assert.deepEqual(calls.at(-1)[2], original)
  assert.equal(store.getState(path).message, '')
  assert.equal(store.getState(path).retry, null)
  assert.equal(store.getState(path).error, '')
})

test('retry preserves a new draft and does not redirect an old screen action', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  let originalActions = 0
  const { path, key } = await sendWbs(new Error('Disconnected'), () => { originalActions++; return false })
  store.update(path, { message: 'New draft' })
  globalThis.nextReply = { body: [] }
  for (let i = 0; i < 5; i++) await poll(t)
  assert.equal(store.getState(path).message, 'New draft')
  globalThis.nextReply = { body: { message: 'Answer', history_id: 10, screen_action: wbsAction } }
  await store.send(path, { text: store.getState(path).retry.body.message, retryOriginal: true, screen: { view: 'board' },
    onScreenAction: () => assert.fail(), failedScreenText: 'View unavailable' })
  assert.equal(calls.at(-1)[2].request_key, key)
  assert.equal(originalActions, 1)
  assert.equal(store.getState(path).message, 'New draft')
  assert.equal(store.getState(path).turns.at(-1).content, 'View unavailable')
})

test('late history resolves an uncertain request without replaying actions or losing edits', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const { path, key } = await sendWbs(new Error('Disconnected'), () => assert.fail())
  globalThis.nextReply = { body: [] }
  for (let i = 0; i < 5; i++) await poll(t)
  store.update(path, { message: 'Edited' })
  globalThis.nextReply = { body: [wbsReply(key)] }
  await store.loadHistory(path, { force: true })
  assert.equal(store.getState(path).retry, null)
  assert.equal(store.getState(path).message, 'Edited')
  assert.equal(store.getState(path).error, '')
})

test('sending the same text as a new request uses a new key and current scope', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const { path, key } = await sendWbs(new Error('Disconnected'), () => assert.fail())
  globalThis.nextReply = { body: [] }
  for (let i = 0; i < 5; i++) await poll(t)
  globalThis.nextReply = { body: { message: 'Done', history_id: 13 } }
  await store.send(path, { text: store.getState(path).message, projectId: 4, screen: { view: 'board' }, applyChanges: true })
  const body = calls.at(-1)[2]
  assert.notEqual(body.request_key, key)
  assert.equal(body.screen.view, 'board')
  assert.equal(body.apply_changes, true)
  assert.equal(body.answer_to, null)
})

test('dismissal keeps history and the separate message draft, including on failure', async () => {
  store.resetAgentStore()
  const path = '/agent/history'
  globalThis.nextReply = { body: [{ id: 11, role: 'assistant', content: 'Which?', question: { question: 'Which?' } }] }
  await store.loadHistory(path)
  store.update(path, { message: 'Separate' })
  globalThis.nextReply = { status: 409, body: { detail: 'Changed' } }
  await store.dismissQuestion(path, 11)
  assert.ok(store.getState(path).turns[0].question)
  assert.equal(store.getState(path).error, 'Changed')
  globalThis.nextReply = { status: 204 }
  await store.dismissQuestion(path, 11)
  assert.deepEqual(calls.at(-1).slice(0, 2), ['/api/agent/history/11/dismiss', 'POST'])
  assert.equal(store.getState(path).turns[0].question, null)
  assert.equal(store.getState(path).turns[0].content, 'Which?')
  assert.equal(store.getState(path).message, 'Separate')
})

test('answering a clarification targets its turn and leaves an identical new draft alone', async () => {
  store.resetAgentStore()
  const path = '/agent/history'
  globalThis.nextReply = { body: [{ id: 12, role: 'assistant', question: { question: 'Which?' } }] }
  await store.loadHistory(path)
  store.update(path, { message: 'First' })
  globalThis.nextReply = { body: { message: 'Done', history_id: 14 } }
  await store.send(path, { text: 'First', answerTo: 12, screen: {} })
  assert.equal(calls.at(-1)[2].answer_to, 12)
  assert.equal(store.getState(path).message, 'First')
  const count = calls.length
  await store.send(path, { text: 'Second', answerTo: 12, screen: {} })
  assert.equal(calls.length, count)
})
