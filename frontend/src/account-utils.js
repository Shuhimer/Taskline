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

export const tokenPresets = {
  taskRead: ['projects', 'project_capabilities', 'search_tasks', 'get_task_detail', 'project_report'],
  taskWrite: ['projects', 'project_capabilities', 'search_tasks', 'get_task_detail', 'create_task', 'change_task', 'add_comment'],
  knowledge: ['projects', 'project_capabilities', 'search_knowledge', 'document_metadata', 'read_document_passages', 'list_published_wiki_pages', 'read_wiki_page'],
}

export function expandsToken(current, scope, tools) {
  if (!current?.expires_at) return false
  return (current.scope === 'read' && scope === 'write') ||
    (current.allowed_tools != null && (tools == null || tools.some(name => !current.allowed_tools.includes(name))))
}
