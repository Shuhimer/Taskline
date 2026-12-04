// A conflict resolution changes only the editor's base and text; it never saves.
export function resolveWikiConflict(latest, choice, local) {
  if (!latest?.draft || latest.archived_at || !Number.isSafeInteger(latest.draft.edit_version) || latest.draft.edit_version < 1) throw new Error('The latest draft is unavailable.')
  if (choice !== 'keep' && choice !== 'replace') throw new Error('Choose how to resolve the conflict.')
  return { page: latest, title: choice === 'keep' ? local.title : latest.draft.title, body: choice === 'keep' ? local.body : latest.draft.body }
}
