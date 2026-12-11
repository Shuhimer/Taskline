// View state shared through the address bar (tab, tag filter, task-list status filter).
export const TABS = ['board', 'tasks', 'tree', 'wbs', 'team', 'insight']

export function readViewParams(search) {
  const params = new URLSearchParams(search)
  const view = {}
  if (TABS.includes(params.get('tab'))) view.tab = params.get('tab')
  const tags = (params.get('tags') || '').split(',').map(Number).filter(id => Number.isInteger(id) && id > 0)
  if (tags.length) view.tagIds = tags
  if (['todo', 'doing', 'done', 'rejected', 'all'].includes(params.get('status'))) view.status = params.get('status')
  if (params.get('leaf') === '1') view.leafOnly = true
  return view
}

// Write the view into the address bar so the link can be shared; defaults are left out to keep links short.
export function writeViewParams(url, { tab, tagIds, status, leafOnly }) {
  const set = (key, value) => value ? url.searchParams.set(key, value) : url.searchParams.delete(key)
  set('tab', TABS.includes(tab) && tab !== 'board' ? tab : '')
  set('tags', tagIds.length ? tagIds.join(',') : '')
  set('status', tab === 'tasks' ? status : '')
  set('leaf', tab === 'tasks' && leafOnly ? '1' : '')
  return url
}

