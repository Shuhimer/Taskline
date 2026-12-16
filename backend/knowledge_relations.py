"""Project-scoped, permission-filtered knowledge links and document change analysis."""
from difflib import SequenceMatcher
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query

if __package__:
    from .document_access import read_project, visible_sql
    from .document_wiki import inaccessible
    from .wiki_pages import can_read_revision
else:
    from document_access import read_project, visible_sql
    from document_wiki import inaccessible
    from wiki_pages import can_read_revision


Kind = Literal['document', 'task', 'wiki']
Offset = Annotated[int, Query(ge=0, le=1000000)]
Limit = Annotated[int, Query(ge=1, le=50)]
Revision = Annotated[int, Query(gt=0, le=2147483647)]


def _changes(before, after):
    """Align extracted passages, keeping individual source positions even after insertions."""
    matcher = SequenceMatcher(None, [p['content'] for p in before], [p['content'] for p in after])
    for op, i, end_i, j, end_j in matcher.get_opcodes():
        if op == 'equal':
            continue
        for n in range(max(end_i - i, end_j - j)):
            old = before[i + n] if i + n < end_i else None
            new = after[j + n] if j + n < end_j else None
            yield {'type': 'changed' if old and new else 'removed' if old else 'added',
                   'before': old and old['content'], 'after': new and new['content'],
                   'from_ordinal': old and old['ordinal'], 'to_ordinal': new and new['ordinal']}


def _compare(db, project_id, role, document_id, start, end, offset, limit):
    if role == 'requester':
        raise HTTPException(403, 'Project membership is required to compare versions.')
    if start == end:
        raise HTTPException(422, 'Choose two different revisions.')
    versions = db.execute(f"""SELECT v.id,v.revision,j.status FROM project_documents d
        JOIN document_versions v ON v.document_id=d.id
        LEFT JOIN document_jobs j ON j.version_id=v.id
        WHERE d.project_id=%s AND d.id=%s AND d.archived_at IS NULL AND ({visible_sql(role)})
          AND v.revision IN (%s,%s)""", (project_id, document_id, start, end)).fetchall()
    if len(versions) != 2:
        raise HTTPException(404, 'Document version not found.')
    texts = {}
    for version in versions:
        if version['status'] != 'ready':
            raise HTTPException(409, 'Document is not ready for search.')
        passages = db.execute("""SELECT ordinal,content FROM document_passages
            WHERE version_id=%s ORDER BY ordinal""", (version['id'],)).fetchall()
        if not passages:
            raise HTTPException(409, 'Document is not ready for search.')
        texts[version['revision']] = passages
    changes = list(_changes(texts[start], texts[end]))
    page = changes[offset:offset + limit]
    sources = []
    for revision, key in ((start, 'from_ordinal'), (end, 'to_ordinal')):
        ordinals = [entry[key] for entry in page if entry[key] is not None]
        for ordinal in ordinals or [texts[revision][0]['ordinal']]:
            sources.append({'project_id': project_id, 'document_id': document_id,
                            'revision': revision, 'ordinal': ordinal})
    return {'document_id': document_id, 'from_revision': start, 'to_revision': end,
            'changes': page, 'offset': offset, 'total': len(changes),
            'has_more': offset + limit < len(changes), 'sources': sources}


def _source(project_id, item):
    if item['kind'] == 'wiki':
        return {'kind': 'wiki_page', 'project_id': project_id, 'page_id': item['id'], 'revision': item['revision']}
    if item['kind'] == 'document':
        return {'kind': 'document_metadata', 'project_id': project_id,
                'document_id': item['id'], 'revision': item['revision']}


def _overview_impact(db, project_id, role, document_id):
    empty = {'affected': False, 'outdated': False}
    if role == 'requester':
        return empty
    row = db.execute("""SELECT published_dependencies,published_citations
        FROM project_wiki WHERE project_id=%s AND status='published'""", (project_id,)).fetchone()
    if not row:
        return empty
    deps = row['published_dependencies']
    if not isinstance(deps, list) or not any(isinstance(d, dict) and d.get('document_id') == document_id for d in deps):
        return empty
    stale = inaccessible(db, project_id, deps, row['published_citations'], role)
    if stale and role != 'admin':
        return empty
    return {'affected': True, 'outdated': stale}


def _nodes(main, role):
    """Use the same project and audience predicates for both endpoints of every edge."""
    scope = main.scope_sql() if role == 'requester' else ''
    return {
        'task': f"""SELECT t.id,t.title,NULL::integer AS revision,t.description AS body
            FROM tasks t WHERE t.project_id=%(pid)s {scope}""",
        'wiki': """SELECT w.id,w.published_title AS title,w.published_revision AS revision,w.published_body AS body
            FROM wiki_pages w WHERE w.project_id=%(pid)s AND w.archived_at IS NULL
            AND w.published_revision>0 AND w.published_visibility=ANY(%(audiences)s)""",
        'document': f"""SELECT d.id,d.title,v.revision,d.description AS body,v.id AS version_id
            FROM project_documents d JOIN document_versions v ON v.id=d.current_version_id
            WHERE d.project_id=%(pid)s AND d.archived_at IS NULL AND ({visible_sql(role)})""",
    }


def _image_links(kind, role):
    # A document-backed image belongs to a version. Only the current publication
    # contributes links, and a requester may not follow a historical image.
    edge = "w.id,'incoming'" if kind == 'document' else "i.source_document_id,'outgoing'"
    focus = 'i.source_document_id' if kind == 'document' else 'w.id'
    current = 'AND i.source_version_id=d.current_version_id' if role == 'requester' else ''
    return f"""SELECT {edge} FROM wiki_images i
        JOIN wiki_image_links l ON l.project_id=i.project_id AND l.image_id=i.id
        JOIN wiki_pages w ON w.project_id=l.project_id AND w.id=l.page_id AND w.published_revision=l.revision
        JOIN project_documents d ON d.project_id=i.project_id AND d.id=i.source_document_id
        WHERE i.project_id=%(pid)s AND {focus}=%(id)s {current}"""


def _graph(main, db, project_id, role, kind, item_id, offset, limit, impact=False):
    nodes = _nodes(main, role)
    params = {'pid': project_id, 'id': item_id, 'ref': f'{kind}:{item_id}', 'offset': offset, 'limit': limit,
              'audiences': [a for a in ('everyone', 'members', 'admin') if can_read_revision(role, a)]}
    focus = db.execute(f"""SELECT *,taskline_knowledge_refs(body) AS refs FROM ({nodes[kind]}) n
        WHERE n.id=%(id)s""", params).fetchone()
    if not focus:
        raise HTTPException(404, 'Knowledge item not found.')
    focus['kind'] = kind
    outgoing = set(focus['refs'] or [])
    if kind == 'document' and not impact:
        rows = db.execute("""SELECT DISTINCT unnest(taskline_knowledge_refs(p.content)) AS ref
            FROM document_passages p JOIN document_jobs j ON j.version_id=p.version_id
            WHERE p.version_id=%s AND j.status='ready'""", (focus['version_id'],))
        outgoing.update(row['ref'] for row in rows)
    targets = {'task': [], 'document': [], 'wiki': []}
    if not impact:
        for ref in outgoing:
            target, raw_id = ref.split(':')
            if int(raw_id) <= 9223372036854775807:
                targets[target].append(int(raw_id))

    # Query each reverse index separately, then resolve only candidate IDs against
    # the visible node sets. Combining links with text predicates via OR would scan
    # every task description and passage when only a few contain the target.
    incoming = {
        'task': "SELECT id FROM tasks WHERE project_id=%(pid)s AND taskline_knowledge_refs(description) @> ARRAY[%(ref)s]",
        'wiki': """SELECT id FROM wiki_pages WHERE project_id=%(pid)s
            AND taskline_knowledge_refs(published_body) @> ARRAY[%(ref)s]""",
        'document': """SELECT id FROM project_documents WHERE project_id=%(pid)s
            AND taskline_knowledge_refs(description) @> ARRAY[%(ref)s]
            UNION ALL SELECT d.id FROM document_passages p
            JOIN project_documents d ON d.current_version_id=p.version_id
            JOIN document_jobs j ON j.version_id=p.version_id AND j.status='ready'
            WHERE d.project_id=%(pid)s AND taskline_knowledge_refs(p.content) @> ARRAY[%(ref)s]""",
    }
    branches = []
    for target, select in nodes.items():
        if impact and target == 'document':
            continue
        candidates = [f"SELECT id,'incoming' AS edge FROM ({incoming[target]}) refs"]
        if targets[target]:
            params[target] = targets[target]
            candidates.append(f"SELECT unnest(%({target})s::bigint[]),'outgoing'")
        if kind == 'document' and target == 'task':
            candidates.append("""SELECT task_id,'linked' FROM document_task_links
                WHERE project_id=%(pid)s AND document_id=%(id)s""")
        elif kind == 'task' and target == 'document':
            candidates.append("""SELECT document_id,'linked' FROM document_task_links
                WHERE project_id=%(pid)s AND task_id=%(id)s""")
        elif target == kind == 'task':
            candidates.append("""SELECT CASE WHEN first_id=%(id)s THEN second_id ELSE first_id END,'linked'
                FROM task_relations WHERE project_id=%(pid)s AND %(id)s IN (first_id,second_id)""")
        elif {kind, target} == {'document', 'wiki'}:
            candidates.append(_image_links(kind, role))
        where = 'n.id<>%(id)s' if target == kind else 'TRUE'
        branches.append(f"""SELECT '{target}' AS kind,n.id,n.title,n.revision,
                bool_or(e.edge='incoming') AS incoming,bool_or(e.edge='outgoing') AS outgoing,
                bool_or(e.edge='linked') AS linked
            FROM ({select}) n JOIN ({' UNION ALL '.join(candidates)}) e ON n.id=e.id
            WHERE {where} GROUP BY n.id,n.title,n.revision""")
    partition = 'PARTITION BY kind' if impact else ''
    query = f"""WITH edges AS ({' UNION ALL '.join(branches)}), ranked AS (
        SELECT kind,id,title,revision,
          CASE WHEN linked THEN 'linked' WHEN incoming AND outgoing THEN 'both'
               WHEN incoming THEN 'incoming' ELSE 'outgoing' END AS direction,
          count(*) OVER ({partition}) AS total,
          row_number() OVER ({partition} ORDER BY kind,id) AS pos
        FROM edges)
        SELECT * FROM ranked WHERE pos=1 OR (pos>%(offset)s AND pos<=%(offset)s+%(limit)s)
        ORDER BY kind,id"""
    rows = db.execute(query, params).fetchall()
    counts = {row['kind']: row['total'] for row in rows}
    items = [row for row in rows if row.pop('pos') > offset]
    task_ids = [r['id'] for r in items if r['kind'] == 'task']
    statuses = {task['id']: task['status'] for task in main.lookup_task_rows(db, project_id, task_ids)} if task_ids else {}
    for item in items:
        item.pop('total')
        item['status'] = statuses.get(item['id']) if item['kind'] == 'task' else None
    sources = [source for item in [focus, *items] if (source := _source(project_id, item))]
    total = max(counts.values(), default=0)
    result = {'has_more': offset + limit < total, 'sources': sources, 'offset': offset}
    if not impact:
        return {**result, 'items': items, 'total': total}
    return {**result, 'document_id': item_id, 'revision': focus['revision'],
            'tasks': [{'id': r['id'], 'title': r['title'], 'status': r['status']} for r in items if r['kind'] == 'task'],
            'pages': [{'id': r['id'], 'title': r['title'], 'revision': r['revision']} for r in items if r['kind'] == 'wiki'],
            'task_count': counts.get('task', 0), 'page_count': counts.get('wiki', 0),
            'overview': _overview_impact(db, project_id, role, item_id)}


def router_for(main):
    router = APIRouter()
    base = '/api/projects/{project_id}'

    @router.get(base + '/documents/{document_id}/compare')
    def compare_document_versions(project_id: main.TaskId, document_id: main.TaskId, user: main.User,
                                  from_revision: Revision, to_revision: Revision, offset: Offset = 0,
                                  limit: Annotated[int, Query(ge=1, le=20)] = 10):
        """Compare two retained indexed revisions and return changed text passages with source positions."""
        with main.connect() as db:
            role = read_project(db, project_id, user)['role']
            return _compare(db, project_id, role, document_id, from_revision, to_revision, offset, limit)

    @router.get(base + '/documents/{document_id}/impact')
    def document_impact(project_id: main.TaskId, document_id: main.TaskId, user: main.User,
                        offset: Offset = 0, limit: Limit = 25):
        """Find tasks and published pages referencing a document, plus published overview dependency status."""
        with main.connect() as db:
            role = read_project(db, project_id, user)['role']
            return _graph(main, db, project_id, role, 'document', document_id, offset, limit, impact=True)

    @router.get(base + '/knowledge/relations')
    def knowledge_relations(project_id: main.TaskId, user: main.User, kind: Kind, id: main.TaskId,
                            offset: Offset = 0, limit: Limit = 25):
        """Follow visible links and backlinks in task descriptions, published wiki pages and document text."""
        with main.connect() as db:
            role = read_project(db, project_id, user)['role']
            return _graph(main, db, project_id, role, kind, id, offset, limit)

    return router
