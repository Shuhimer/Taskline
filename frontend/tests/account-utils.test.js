import test from 'node:test'
import assert from 'node:assert/strict'
import { eligibleTokenTools, executionQuery } from '../src/account-utils.js'

test('read tokens can select only GET tools without changing the source catalog', () => {
  const tools = [{ name: 'search', method: 'GET' }, { name: 'update', method: 'PATCH' }, { name: 'detail', method: 'get' }]
  assert.deepEqual(eligibleTokenTools(tools, 'read').map(tool => tool.name), ['search', 'detail'])
  assert.equal(eligibleTokenTools(tools, 'write').length, 3)
  assert.equal(tools.length, 3)
})

test('execution filters use bounded pages and only send admin scope when requested', () => {
  assert.equal(executionQuery({ offset: 0, channel: '', allUsers: false }), 'limit=50&offset=0')
  assert.equal(executionQuery({ offset: 50, channel: 'mcp', allUsers: true }), 'limit=50&offset=50&channel=mcp&all_users=true')
})
