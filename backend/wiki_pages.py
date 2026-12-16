"""User-authored, reviewed wiki pages; independent of the generated overview."""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator


if __package__:
    from .document_wiki import overview_entry
else:
    from document_wiki import overview_entry


def can_read_revision(role, visibility):
    return (role == 'admin' or visibility == 'everyone' or
            (role in ('developer', 'viewer') and visibility == 'members'))


def can_read_page(role, row, user_id):
    if row['archived_at'] is not None:
        return role == 'admin'
    if role == 'admin' or (role == 'developer' and row['author_id'] == user_id):
        return True
    return bool(row['published_revision'] and can_read_revision(role, row['published_visibility']))


class PageContent(BaseModel):
    model_config = {'extra': 'forbid'}
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=30000)

    @model_validator(mode='after')
    def nonblank(self):
        if not self.title.strip() or not self.body.strip():
            raise ValueError('Title and body must not be blank.')
        return self


class PageEdit(PageContent):
    expected_version: int = Field(ge=1)


class PageVersion(BaseModel):
    model_config = {'extra': 'forbid'}
    expected_version: int = Field(ge=1)


class PagePublish(PageVersion):
    visibility: Literal['everyone', 'members', 'admin']


def authorize(main, db, project_id, user, *, write=False):
    actor = db.execute('SELECT id,is_admin,name FROM users WHERE id=%s', (user['id'],)).fetchone()
    if not actor:
        raise HTTPException(404, 'Wiki is unavailable.')
    project = main.get_project(db, project_id, actor, lock=write)
    if not (project['documents_enabled'] or project['shared_documents_available']):
        raise HTTPException(404, 'Wiki is unavailable.')
    if write and project['role'] not in ('admin', 'developer'):
        raise HTTPException(403, 'Project member access is required.')
    if project.get('requester_scope'):
        project['role'] = 'requester'
    if project['role'] == 'viewer':
        project['role'] = 'developer'  # Read-only: wiki writes above require editor roles.
    project['_actor_name'] = actor['name']
    return project


def images():
    if __package__:
        from . import wiki_images
    else:
        import wiki_images
    return wiki_images


def insert_wiki_draft(main, db, project_id, data, user):
    project = authorize(main, db, project_id, user, write=True)
    row = db.execute('''INSERT INTO wiki_pages(project_id,author_id,author_name,draft_title,draft_body,draft_editor_name,draft_edited_at)
        VALUES(%s,%s,%s,%s,%s,%s,now()) RETURNING *''',
        (project_id, user['id'], project['_actor_name'], data.title, data.body, project['_actor_name'])).fetchone()
    images().sync_draft_images(db, project_id, row['id'], data.body, project['role'], user['id'])
    return project, row


def load(db, project_id, page_id, lock=False):
    row = db.execute('SELECT * FROM wiki_pages WHERE project_id=%s AND id=%s' + (' FOR UPDATE' if lock else ''), (project_id, page_id)).fetchone()
    if not row:
        raise HTTPException(404, 'Wiki page not found.')
    return row


def editor(project, row, user):
    if project['role'] != 'admin' and row['author_id'] != user['id']:
        raise HTTPException(403, 'Only the author or a project administrator can edit this page.')


def update_draft_in_db(main, db, project_id, page_id, data, user):
    project = authorize(main, db, project_id, user, write=True)
    row = load(db, project_id, page_id, True)
    editor(project, row, user)
    if row['archived_at'] is not None: raise HTTPException(409, 'Restore the page before editing.')
    if row['edit_version'] != data.expected_version: raise HTTPException(409, 'The page changed; reload before editing.')
    db.execute('''UPDATE wiki_pages SET draft_title=%s,draft_body=%s,draft_editor_name=%s,draft_edited_at=now(),
        edit_version=edit_version+1,updated_at=now() WHERE id=%s''', (data.title,data.body,project['_actor_name'],page_id))
    images().sync_draft_images(db, project_id, page_id, data.body, project['role'], user['id'])
    return row['edit_version'] + 1


def router_for(main):
    router = APIRouter()
    User = Depends(main.current_user)
    base = '/api/projects/{project_id}/wiki'

    def visible_published(project, row):
        return bool(row['published_revision'] and row['archived_at'] is None and
                    can_read_revision(project['role'], row['published_visibility']))

    def view(project, row, user, include_body=True):
        draft = None
        if project['role'] == 'admin' or (project['role'] == 'developer' and row['author_id'] == user['id'] and row['archived_at'] is None):
            draft = {'title': row['draft_title'], 'edit_version': row['edit_version'],
                     'editor_name': row['draft_editor_name'], 'edited_at': row['draft_edited_at']}
            if include_body: draft['body'] = row['draft_body']
        published = None
        if visible_published(project, row):
            published = {'revision': row['published_revision'], 'title': row['published_title'],
                         'visibility': row['published_visibility'], 'published_at': row['published_at'],
                         'editor_name': row['published_editor_name'], 'edited_at': row['published_edited_at'],
                         'publisher_name': row['published_publisher_name']}
            if include_body: published['body'] = row['published_body']
        return {'id': row['id'], 'author_id': row['author_id'], 'author_name': row['author_name'], 'draft': draft,
                'published': published, 'archived_at': row['archived_at']}

    @router.get(base + '/pages')
    def list_wiki_pages(project_id: main.TaskId, user: dict = User,
                        include_archived: bool = False, before: Annotated[int | None, Query(gt=0)] = None):
        with main.connect() as db:
            project = authorize(main, db, project_id, user)
            role = project['role']
            rows = db.execute('''SELECT id,author_id,author_name,archived_at,draft_title,edit_version,
                draft_editor_name,draft_edited_at,published_revision,published_title,published_visibility,published_at,
                published_editor_name,published_edited_at,published_publisher_name
                FROM wiki_pages WHERE project_id=%s AND (%s::bigint IS NULL OR id<%s)
                AND (archived_at IS NULL OR (%s AND %s='admin'))
                AND (%s='admin' OR (archived_at IS NULL AND ((%s='developer' AND author_id=%s)
                     OR (published_revision>0 AND (published_visibility='everyone' OR (%s='developer' AND published_visibility='members'))))))
                ORDER BY id DESC LIMIT 51''', (project_id,before,before,include_archived,role,role,role,user['id'],role)).fetchall()
            result = {'items': [view(project, row, user, False) for row in rows[:50]],
                      'next': rows[49]['id'] if len(rows)>50 else None}
            if before is None and project['documents_enabled']:
                entry = overview_entry(db, project_id, role)
                if entry:
                    result['overview'] = entry
            return result

    @router.get(base + '/published-pages')
    def list_published_wiki_pages(project_id: main.TaskId, user: dict = User,
                                  q: Annotated[str, Query(max_length=120)] = '',
                                  before: Annotated[int | None, Query(gt=0)] = None):
        with main.connect() as db:
            project = authorize(main, db, project_id, user)
            rows = db.execute('''SELECT id,author_name,published_revision,published_title,published_visibility,published_at,
                published_editor_name,published_edited_at,published_publisher_name
                FROM wiki_pages WHERE project_id=%s AND archived_at IS NULL AND published_revision>0
                AND (%s::bigint IS NULL OR id<%s)
                AND (%s='admin' OR published_visibility='everyone' OR (%s='developer' AND published_visibility='members'))
                AND (strpos(lower(published_title),lower(%s))>0 OR strpos(lower(published_body),lower(%s))>0)
                ORDER BY id DESC LIMIT 26''', (project_id,before,before,project['role'],project['role'],q,q)).fetchall()
            return {'items': [{'id': row['id'], 'revision': row['published_revision'], 'title': row['published_title'],
                              'visibility': row['published_visibility'], 'published_at': row['published_at'],
                              'author_name': row['author_name'], 'editor_name': row['published_editor_name'],
                              'edited_at': row['published_edited_at'], 'publisher_name': row['published_publisher_name']}
                             for row in rows[:25]], 'next': rows[24]['id'] if len(rows)>25 else None}

    @router.post(base + '/pages', status_code=201)
    def create_wiki_page(project_id: main.TaskId, data: PageContent, user: dict = User):
        with main.connect() as db:
            project, row = insert_wiki_draft(main, db, project_id, data, user)
            return view(project, row, user)

    @router.get(base + '/pages/{page_id}')
    def get_wiki_page(project_id: main.TaskId, page_id: main.TaskId, user: dict = User):
        with main.connect() as db:
            project = authorize(main, db, project_id, user)
            row = load(db, project_id, page_id)
            if not can_read_page(project['role'], row, user['id']): raise HTTPException(404, 'Wiki page not found.')
            return view(project, row, user)

    @router.get(base + '/pages/{page_id}/published')
    def read_wiki_page(project_id: main.TaskId, page_id: main.TaskId, user: dict = User):
        with main.connect() as db:
            project = authorize(main, db, project_id, user)
            row = load(db, project_id, page_id)
            if not visible_published(project, row): raise HTTPException(404, 'Wiki page not found.')
            return {'page_id': row['id'], 'revision': row['published_revision'], 'title': row['published_title'],
                    'content': row['published_body'], 'visibility': row['published_visibility'], 'author_name': row['author_name'],
                    'editor_name': row['published_editor_name'], 'edited_at': row['published_edited_at'],
                    'publisher_name': row['published_publisher_name'], 'published_at': row['published_at']}

    @router.patch(base + '/pages/{page_id}', status_code=204)
    def edit_wiki_page(project_id: main.TaskId, page_id: main.TaskId, data: PageEdit, user: dict = User):
        with main.connect() as db:
            update_draft_in_db(main, db, project_id, page_id, data, user)

    @router.post(base + '/pages/{page_id}/publish', status_code=204)
    def publish_wiki_page(project_id: main.TaskId, page_id: main.TaskId, data: PagePublish, user: dict = User):
        with main.connect() as db:
            project = authorize(main, db, project_id, user, write=True)
            row = load(db, project_id, page_id, True)
            editor(project, row, user)
            if row['archived_at'] is not None: raise HTTPException(409, 'Restore the page before publishing.')
            if row['edit_version'] != data.expected_version: raise HTTPException(409, 'The page changed; reload before publishing.')
            if data.visibility == 'everyone' and project['role'] != 'admin': raise HTTPException(403, 'Only project administrators can publish to everyone.')
            revision = row['published_revision'] + 1
            db.execute('''INSERT INTO wiki_page_revisions(page_id,revision,title,body,visibility,published_by,editor_name,edited_at,publisher_name)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
                (page_id,revision,row['draft_title'],row['draft_body'],data.visibility,user['id'],row['draft_editor_name'],row['draft_edited_at'],project['_actor_name']))
            images().sync_revision_images(db, project_id, page_id, revision, row['draft_body'], project['role'], user['id'])
            db.execute("""UPDATE wiki_pages SET published_revision=%s,published_title=draft_title,published_body=draft_body,
                published_visibility=%s,published_at=now(),published_editor_name=draft_editor_name,published_edited_at=draft_edited_at,
                published_publisher_name=%s,edit_version=edit_version+1,updated_at=now() WHERE id=%s""", (revision,data.visibility,project['_actor_name'],page_id))

    def set_archived(db, project_id, page_id, data, user, archived):
        project = authorize(main, db, project_id, user, write=True)
        if project['role'] != 'admin': raise HTTPException(403, 'Project administrator access is required.')
        row = load(db, project_id, page_id, True)
        if row['edit_version'] != data.expected_version: raise HTTPException(409, 'The page changed; reload before updating.')
        if bool(row['archived_at']) == archived: raise HTTPException(409, 'The page is already in that state.')
        db.execute('UPDATE wiki_pages SET archived_at=' + ('now()' if archived else 'NULL') + ',edit_version=edit_version+1,updated_at=now() WHERE id=%s', (page_id,))

    @router.post(base + '/pages/{page_id}/archive', status_code=204)
    def archive_wiki_page(project_id: main.TaskId, page_id: main.TaskId, data: PageVersion, user: dict = User):
        with main.connect() as db: set_archived(db, project_id, page_id, data, user, True)

    @router.post(base + '/pages/{page_id}/restore', status_code=204)
    def restore_wiki_page(project_id: main.TaskId, page_id: main.TaskId, data: PageVersion, user: dict = User):
        with main.connect() as db: set_archived(db, project_id, page_id, data, user, False)

    @router.get(base + '/pages/{page_id}/revisions')
    def list_wiki_page_revisions(project_id: main.TaskId, page_id: main.TaskId, user: dict = User,
                                 before: Annotated[int | None, Query(gt=0)] = None):
        with main.connect() as db:
            project = authorize(main, db, project_id, user)
            row = load(db, project_id, page_id)
            if not visible_published(project, row): raise HTTPException(404, 'Wiki page not found.')
            rows = db.execute('''SELECT revision,title,visibility,published_at,editor_name,edited_at,publisher_name FROM wiki_page_revisions WHERE page_id=%s
                AND (%s::bigint IS NULL OR revision<%s)
                AND (%s='admin' OR visibility='everyone' OR (%s='developer' AND visibility='members'))
                ORDER BY revision DESC LIMIT 51''', (page_id,before,before,project['role'],project['role'])).fetchall()
            return {'items': [{**item, 'author_name': row['author_name']} for item in rows[:50]],
                    'next': rows[49]['revision'] if len(rows)>50 else None}

    @router.get(base + '/pages/{page_id}/revisions/{revision}')
    def read_wiki_page_revision(project_id: main.TaskId, page_id: main.TaskId, revision: main.TaskId, user: dict = User):
        with main.connect() as db:
            project = authorize(main, db, project_id, user)
            row = load(db, project_id, page_id)
            if not visible_published(project, row): raise HTTPException(404, 'Wiki page not found.')
            version = db.execute('SELECT revision,title,body,visibility,published_at,editor_name,edited_at,publisher_name FROM wiki_page_revisions WHERE page_id=%s AND revision=%s', (page_id,revision)).fetchone()
            if not version or not can_read_revision(project['role'], version['visibility']): raise HTTPException(404, 'Wiki revision not found.')
            version['author_name'] = row['author_name']
            return version

    return router
