export const executionPageSize = 50
export function eligibleTokenTools(tools, scope) {
  return scope === 'read' ? tools.filter(tool => tool.method?.toUpperCase() === 'GET') : tools
}
export function executionQuery({ offset, channel, allUsers }) {
  const params = new URLSearchParams({ limit: String(executionPageSize), offset: String(offset) })
  if (channel) params.set('channel', channel)
  if (allUsers) params.set('all_users', 'true')
  return params.toString()
}
