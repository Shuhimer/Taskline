import { api } from './api.js'

// Conversation state lives outside the panel so navigating between projects never loses
// the draft, the pending answer or restored proposals. Keys are history paths.
const states = new Map()
const listeners = new Set()
const polls = new Map()
const POLL_MS = 2000
const POLL_LIMIT = 600
const empty = { turns: [], ready: false, loadError: '', busy: false, error: '', message: '', autoApply: false }

function storage() { try { return globalThis.sessionStorage } catch { return null } }
const saved = path => { try { return JSON.parse(storage()?.getItem('taskline-agent:' + path) || '{}') } catch { return {} } }

export function getState(path) {
  if (!states.has(path)) {
    const { message = '', autoApply = false } = saved(path)
    states.set(path, { ...empty, message, autoApply })
  }
  return states.get(path)
}

export function update(path, patch) {
  const next = { ...getState(path), ...(typeof patch === 'function' ? patch(getState(path)) : patch) }
  states.set(path, next)
  if ('message' in next || 'autoApply' in next) {
    const { message, autoApply } = next
    try { message || autoApply ? storage()?.setItem('taskline-agent:' + path, JSON.stringify({ message, autoApply })) : storage()?.removeItem('taskline-agent:' + path) } catch { /* storage is optional */ }
  }
  listeners.forEach(listener => listener())
}

export function pendingElsewhere(path) {
  let count = 0
  for (const [key, state] of states) if (key !== path && hasPending(state.turns)) count++
  return count
}

export function subscribe(listener) { listeners.add(listener); return () => listeners.delete(listener) }

export function rowToTurn(row) {
  return { id: row.id, role: row.role, content: row.content || '', sources: row.sources || [], status: row.status || 'done',
    proposals: row.proposals || [], question: row.question || null, tools: row.tools || [], receipts: row.receipts || [],
    applied: row.applied || [], failure: row.error || null }
}

export function hasPending(turns) { return turns.some(turn => turn.status === 'pending') }

export async function loadHistory(path, { force = false } = {}) {
  const current = getState(path)
  if (current.ready && !force) return
  try {
    const rows = await api(path)
    update(path, { turns: rows.map(rowToTurn), ready: true, loadError: '' })
    schedulePoll(path)
  } catch (failure) {
    update(path, { loadError: failure.message })
  }
}

// A reply that is still being generated on the server is re-read until it finishes.
export function schedulePoll(path, attempt = 0) {
  clearTimeout(polls.get(path))
  polls.delete(path)
  const state = getState(path)
  if (!hasPending(state.turns)) { if (state.busy) update(path, { busy: false }); return }
  if (attempt >= POLL_LIMIT) { update(path, { busy: false }); return }
  update(path, { busy: true })
  polls.set(path, setTimeout(async () => {
    try { update(path, { turns: (await api(path)).map(rowToTurn) }) } catch { /* retry on the next tick */ }
    schedulePoll(path, attempt + 1)
  }, POLL_MS))
}

export function newKey() {
  return globalThis.crypto?.randomUUID?.() || Array.from({ length: 4 }, () => Math.random().toString(36).slice(2, 10)).join('')
}

export async function send(path, { text, projectId, screen, applyChanges, onScreenAction, onChanged, failedScreenText }) {
  const question = text.trim()
  const state = getState(path)
  if (!question || state.busy || !state.ready) return
  const key = newKey()
  update(path, { busy: true, error: '', message: '', turns: [...state.turns, { role: 'user', content: question, status: 'done' }, { role: 'assistant', content: '', status: 'pending', local: key }] })
  try {
    const answer = await api('/agent/chat', { method: 'POST', body: { message: question, screen, project_id: projectId, apply_changes: applyChanges, request_key: key } })
    let message = answer.message
    if (answer.screen_action && !onScreenAction(answer.screen_action)) message = failedScreenText
    update(path, current => ({ busy: false, turns: current.turns.map(turn => turn.local === key
      ? rowToTurn({ ...answer, id: answer.history_id, role: 'assistant', content: message, status: 'done' }) : turn) }))
    if (answer.receipts?.length) onChanged()
  } catch (failure) {
    if (failure.status === undefined) {
      // The connection dropped; the server finishes the request on its own, so wait for the stored answer.
      update(path, { error: '' })
      schedulePoll(path)
      return
    }
    update(path, current => ({ busy: false, error: failure.message, message: question, turns: current.turns.filter(turn => turn.local !== key).slice(0, -1) }))
    await loadHistory(path, { force: true })
  }
}

export async function reset(path) {
  try {
    await api(path, { method: 'DELETE' })
  } catch (failure) {
    update(path, { error: failure.message })
    return false
  }
  clearTimeout(polls.get(path))
  polls.delete(path)
  update(path, { turns: [], error: '', loadError: '', busy: false, message: '' })
  return true
}

export async function recordAction(path, content) {
  update(path, current => ({ turns: [...current.turns, { role: 'assistant', content, status: 'done' }] }))
  try { await api(path, { method: 'POST', body: { role: 'assistant', content: content.slice(0, 30000), sources: [] } }) }
  catch (failure) { update(path, { error: failure.message }) }
}

export async function markApplied(path, turn, index) {
  update(path, current => ({ turns: current.turns.map(item => item === turn || (turn.id && item.id === turn.id) ? { ...item, applied: [...new Set([...item.applied, index])] } : item) }))
  if (turn.id) { try { await api('/agent/history/' + turn.id + '/applied', { method: 'POST', body: { index } }) } catch { /* the action itself already succeeded */ } }
}

export function resetAgentStore() {
  polls.forEach(timer => clearTimeout(timer))
  polls.clear()
  states.clear()
  try {
    const s = storage()
    const keys = Array.from({ length: s?.length || 0 }, (_, i) => s.key(i)).filter(k => k?.startsWith('taskline-agent:'))
    keys.forEach(k => s.removeItem(k))
  } catch { /* storage is optional */ }
  listeners.forEach(listener => listener())
}
