import { t } from './i18n.js'
import { api } from './api.js'

// Conversation state lives outside the panel so navigating between projects never loses
// the draft, the pending answer or restored proposals. Keys are history paths.
const states = new Map()
const listeners = new Set()
const polls = new Map()
// Only the originating page can apply a screen action from a stored reply.
const requests = new Map()
const loads = new Map()
const POLL_MS = 2000
const POLL_LIMIT = 600
const MISSING_REPLY_LIMIT = 5
const missingReply = t('Could not confirm delivery. Retry the original request.', '전송 여부를 확인하지 못했습니다. 원래 요청을 다시 시도하세요.', '送信を確認できませんでした。元のリクエストを再試行してください。')
const empty = { turns: [], ready: false, loadError: '', busy: false, error: '', message: '', autoApply: false }

function storage() { try { return globalThis.sessionStorage } catch { return null } }
const saved = path => { try { return JSON.parse(storage()?.getItem('taskline-agent:' + path) || '{}') } catch { return {} } }

export function getState(path) {
  if (!states.has(path)) {
    const { message = '', autoApply = false, retry } = saved(path)
    states.set(path, { ...empty, message: message || retry?.body.message || '', autoApply, retry, error: retry ? missingReply : '' })
  }
  return states.get(path)
}

export function update(path, patch) {
  const next = { ...getState(path), ...(typeof patch === 'function' ? patch(getState(path)) : patch) }
  states.set(path, next)
  // A reload can interrupt the POST or the history check. Only persist the body, never callbacks.
  const { message, autoApply } = next
  const body = requests.get(path)?.body ?? next.retry?.body
  const retry = body && { body, access: next.access }
  try {
    if (message || autoApply || retry) storage()?.setItem('taskline-agent:' + path, JSON.stringify({ message, autoApply, retry }))
    else storage()?.removeItem('taskline-agent:' + path)
  } catch { /* storage is optional */ }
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

function completeReply(path, request, row) {
  requests.delete(path)
  if (row.status !== 'done') return row
  if (row.screen_action && !request.onScreenAction(row.screen_action)) {
    row = { ...row, content: request.failedScreenText }
  }
  if (row.receipts?.length) request.onChanged()
  return row
}

// A cached conversation must not outlive its original read permissions.
export function refreshHistory(path, access) {
  const state = getState(path)
  if (state.access !== access) {
    requests.delete(path)
    clearTimeout(polls.get(path))
    polls.delete(path)
    const retry = state.retry?.access === access ? state.retry : null
    const message = !retry && state.retry?.body.message === state.message.trim() ? '' : state.message
    update(path, { access, turns: [], ready: false, busy: false, message, retry, error: retry ? missingReply : '', loadError: '' })
  } else if (state.busy) return
  return loadHistory(path, { force: true })
}

export async function loadHistory(path, { force = false } = {}) {
  const current = getState(path)
  if (current.ready && !force) return
  const load = {}
  loads.set(path, load)
  try {
    const rows = await api(path)
    if (loads.get(path) !== load) return
    const { retry, message } = getState(path)
    const found = retry && rows.some(row => row.role === 'assistant' && row.request_key === retry.body.request_key)
    update(path, { turns: rows.map(rowToTurn), ready: true, loadError: '',
      ...(found ? { retry: null, error: '', message: message.trim() === retry.body.message ? '' : message } : {}) })
    schedulePoll(path)
  } catch (failure) {
    if (loads.get(path) !== load) return
    update(path, { loadError: failure.message, turns: [], ready: false })
  }
}

function recover(path, request, turns) {
  requests.delete(path)
  update(path, current => ({
    turns, busy: false, error: missingReply, message: current.message || request.body.message,
    retry: { body: request.body, access: current.access, onScreenAction: request.onScreenAction },
  }))
}

// A reply that is still being generated on the server is re-read until it finishes.
export function schedulePoll(path, attempt = 0) {
  if (polls.has(path)) return
  const state = getState(path)
  const request = requests.get(path)
  if (request && !request.waiting) return
  if (!hasPending(state.turns)) { if (state.busy) update(path, { busy: false }); return }
  if (attempt >= POLL_LIMIT) {
    if (request && state.turns.some(turn => turn.local === request.key)) recover(path, request, state.turns.slice(0, -2))
    else { requests.delete(path); update(path, { busy: false }) }
    return
  }
  update(path, { busy: true })
  const timer = setTimeout(async () => {
    let rows
    try { rows = await api(path) } catch { /* retry on the next tick */ }
    if (polls.get(path) !== timer) return
    polls.delete(path)
    if (rows) {
      if (request) {
        const index = rows.findIndex(row => row.role === 'assistant' && row.request_key === request.key)
        if (index === -1) {
          // A disconnect can beat the server's insert of the pending history row.
          if (++request.missing < MISSING_REPLY_LIMIT) {
            schedulePoll(path, attempt + 1)
            return
          }
          recover(path, request, rows.map(rowToTurn))
          schedulePoll(path)
          return
        } else if (rows[index].status === 'pending') {
          request.missing = 0
        } else {
          rows[index] = completeReply(path, request, rows[index])
        }
      }
      update(path, { turns: rows.map(rowToTurn) })
    }
    schedulePoll(path, attempt + 1)
  }, POLL_MS)
  polls.set(path, timer)
}

export function newKey() {
  return globalThis.crypto?.randomUUID?.() || Array.from({ length: 4 }, () => Math.random().toString(36).slice(2, 10)).join('')
}

export async function send(path, { text, projectId, screen, applyChanges, onScreenAction, onChanged, failedScreenText }) {
  const question = text.trim()
  const state = getState(path)
  if (!question || state.busy || !state.ready) return
  // The server fingerprints the entire body. Keep the original intent even after navigation.
  const retry = state.retry?.body.message === question ? state.retry : null
  const { document_title, document_status, ...context } = screen || {}
  const body = retry?.body ?? { message: question, screen: context, project_id: projectId, apply_changes: applyChanges, request_key: newKey() }
  const key = body.request_key
  const request = { key, body, onScreenAction: retry ? retry.onScreenAction ?? (() => false) : onScreenAction,
    onChanged, failedScreenText, waiting: false, missing: 0 }
  loads.delete(path)
  requests.set(path, request)
  update(path, {
    busy: true, error: '', retry: null, message: state.message.trim() === question ? '' : state.message,
    turns: [...state.turns, { role: 'user', content: question, status: 'done' }, { role: 'assistant', content: '', status: 'pending', local: key }],
  })
  let answer
  try {
    answer = await api('/agent/chat', { method: 'POST', body })
  } catch (failure) {
    if (requests.get(path) !== request) return
    if (failure.status === undefined || failure.status >= 500 || failure.status < 400) {
      // The connection dropped; the server finishes the request on its own, so wait for the stored answer.
      request.waiting = true
      schedulePoll(path)
      return
    }
    requests.delete(path)
    update(path, current => ({ busy: false, retry, error: failure.message, message: current.message || question, turns: current.turns.filter(turn => turn.local !== key).slice(0, -1) }))
    await loadHistory(path, { force: true })
    return
  }
  if (requests.get(path) !== request) return
  const reply = { ...answer, id: answer.history_id, role: 'assistant', content: answer.message, status: answer.status || 'done' }
  request.waiting = reply.status === 'pending'
  const turn = rowToTurn(request.waiting ? reply : completeReply(path, request, reply))
  update(path, current => ({ busy: request.waiting, turns: current.turns.map(item => item.local === key ? turn : item) }))
  if (request.waiting) schedulePoll(path)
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
  requests.delete(path)
  loads.delete(path)
  update(path, { turns: [], error: '', loadError: '', busy: false, retry: null, message: '' })
  return true
}

export async function recordAction(path, content) {
  update(path, current => ({ turns: [...current.turns, { role: 'assistant', content, status: 'done' }] }))
  try { await api(path, { method: 'POST', body: { role: 'assistant', content: content.slice(0, 30000), sources: [] } }) }
  catch (failure) { update(path, { error: failure.message }) }
}

export async function markApplied(path, turn, index, stored = false) {
  update(path, current => ({ turns: current.turns.map(item => item === turn || (turn.id && item.id === turn.id) ? { ...item, applied: [...new Set([...item.applied, index])] } : item) }))
  if (turn.id && !stored) { try { await api('/agent/history/' + turn.id + '/applied', { method: 'POST', body: { index } }) } catch { /* the action itself already succeeded */ } }
}

export function resetAgentStore() {
  polls.forEach(timer => clearTimeout(timer))
  polls.clear()
  loads.clear()
  requests.clear()
  states.clear()
  try {
    const s = storage()
    const keys = Array.from({ length: s?.length || 0 }, (_, i) => s.key(i)).filter(k => k?.startsWith('taskline-agent:'))
    keys.forEach(k => s.removeItem(k))
  } catch { /* storage is optional */ }
  listeners.forEach(listener => listener())
}
