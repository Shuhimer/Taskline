"""End-to-end checks for document comparison, impact and typed project references."""
import os
import unittest
import uuid
from unittest.mock import patch

import psycopg
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from backend import app
from backend.document_citations import valid_sources


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class KnowledgeRelationsTest(unittest.TestCase):
    def setUp(self):
        schema = 'relations_' + uuid.uuid4().hex
        url = os.environ['TASKLINE_TEST_DATABASE_URL']
        with psycopg.connect(url, autocommit=True) as db:
            db.execute(f'CREATE SCHEMA {schema}')
        self.addCleanup(self.drop, url, schema)
        env = patch.dict(os.environ, DATABASE_URL=url, PGOPTIONS='-c search_path=' + schema,
                         TASKLINE_DOCUMENTS_ENABLED='true')
        env.start()
        self.addCleanup(env.stop)
        with app.connect() as db:
            app.migrate(db)
            self.admin, self.dev, self.guest = [
                db.execute("INSERT INTO users(name,email) VALUES(%s,%s) RETURNING id",
                           (n, n + '@example.test')).fetchone()['id'] for n in ('admin', 'dev', 'guest')]
            self.project = db.execute("""INSERT INTO projects(name,owner_id,public_intake,documents_enabled)
                VALUES('Project',%s,true,true) RETURNING id""", (self.admin,)).fetchone()['id']
            db.execute("""INSERT INTO project_members(project_id,user_id,role)
                VALUES(%s,%s,'admin'),(%s,%s,'developer')""", (self.project, self.admin, self.project, self.dev))
            self.doc = self.document(db, 'Requirements', 'everyone')
            self.old = self.revision(db, self.doc, 1, ['First', 'Old', 'Last'])
            self.new = self.revision(db, self.doc, 2, ['First', 'Updated', 'Last', 'Added'])
        self.actor = {'id': self.dev, 'is_admin': False}
        app.app.dependency_overrides[app.current_user] = lambda: self.actor
        self.addCleanup(app.app.dependency_overrides.pop, app.current_user)
        self.client = TestClient(app.app)
        self.addCleanup(self.client.close)
        self.base = f'/api/projects/{self.project}'
        self.path = f'{self.base}/documents/{self.doc}'

    @staticmethod
    def drop(url, schema):
        with psycopg.connect(url, autocommit=True) as db:
            db.execute(f'DROP SCHEMA {schema} CASCADE')

    def document(self, db, title, audience):
        return db.execute("""INSERT INTO project_documents(project_id,title,created_by,access_level)
            VALUES(%s,%s,%s,%s) RETURNING id""", (self.project, title, self.admin, audience)).fetchone()['id']

    def revision(self, db, doc, number, content):
        version = db.execute("""INSERT INTO document_versions(document_id,revision,storage_key,filename,
            content_type,size_bytes,sha256,created_by) VALUES(%s,%s,%s,'test.md','text/markdown',4,'hash',%s)
            RETURNING id""", (doc, number, f'{doc}_{number}', self.admin)).fetchone()['id']
        db.execute('UPDATE project_documents SET current_version_id=%s WHERE id=%s', (version, doc))
        db.execute("INSERT INTO document_jobs(version_id,status) VALUES(%s,'ready')", (version,))
        for ordinal, text in enumerate(content):
            db.execute('INSERT INTO document_passages(version_id,ordinal,content) VALUES(%s,%s,%s)',
                       (version, ordinal, text))
        return version

    def get(self, path, status=200, **params):
        response = self.client.get(path, params=params)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def test_comparison_retained_ready_only_and_citations(self):
        path = self.path + '/compare'
        args = {'from_revision': 1, 'to_revision': 2, 'limit': 1}
        result = self.get(path, **args)
        self.assertTrue(result['has_more'])
        self.assertEqual(result['changes'], [{'type': 'changed', 'before': 'Old', 'after': 'Updated',
                                              'from_ordinal': 1, 'to_ordinal': 1}])
        self.assertEqual(result['total'], 2)
        last = self.get(path, offset=1, **args)
        self.assertFalse(last['has_more'])
        self.assertEqual(last['changes'][0]['type'], 'added')
        with app.connect() as db:
            self.assertTrue(valid_sources(db, self.dev, self.project, result['sources']))
        self.get(path, 404, from_revision=1, to_revision=3)
        self.get(path, 422, from_revision=1, to_revision=1)
        self.actor['id'] = self.guest
        self.get(path, 403, **args)
        self.actor['id'] = self.dev
        with app.connect() as db:
            db.execute("UPDATE document_jobs SET status='pending' WHERE version_id=%s", (self.old,))
        self.get(path, 409, **args)
        with app.connect() as db:
            db.execute("UPDATE project_documents SET access_level='admin' WHERE id=%s", (self.doc,))
        self.get(path, 404, **args)

    def test_current_references_are_bidirectional_scoped_and_paginated(self):
        path = self.base + '/knowledge/relations'
        with app.connect() as db:
            another = self.document(db, 'Guide', 'developer')
            self.revision(db, another, 1, [f'[[document:{self.doc}]]'])
            restricted = self.document(db, 'Hidden', 'admin')
            self.revision(db, restricted, 1, [f'[[document:{self.doc}]]'])
            db.execute('UPDATE project_documents SET description=%s WHERE id=%s',
                       (f'[[document:{another}]] [[document:{restricted}]] [[wiki:9999999999999999999]]', self.doc))
            page = db.execute("""INSERT INTO wiki_pages(project_id,draft_title,draft_body,published_title,
                published_body,published_visibility,published_revision)
                VALUES(%s,'Draft','Hidden','Guide page',%s,'members',2) RETURNING id""",
                (self.project, f'[[document:{self.doc}]]')).fetchone()['id']
        result = self.get(path, kind='document', id=self.doc, limit=1)
        self.assertEqual(result['total'], 2)
        self.assertTrue(result['has_more'])
        self.assertEqual(result['items'][0]['direction'], 'both')
        second = self.get(path, kind='document', id=self.doc, limit=1, offset=1)
        self.assertEqual(second['items'][0]['direction'], 'incoming')
        self.assertEqual(second['items'][0]['title'], 'Guide page')
        self.assertFalse(second['has_more'])
        self.assertEqual(self.get(path, kind='wiki', id=page)['items'][0]['direction'], 'outgoing')
        self.get(path, 404, kind='document', id=restricted)
        with app.connect() as db:
            self.assertTrue(valid_sources(db, self.dev, self.project, second['sources']))
            self.revision(db, another, 2, ['No link anymore'])
        self.assertEqual(self.get(path, kind='document', id=self.doc)['items'][0]['direction'], 'outgoing')
        self.actor['id'] = self.guest
        self.assertEqual(self.get(path, kind='document', id=self.doc)['items'], [])
        self.get(path, 404, kind='wiki', id=page)

    def test_published_images_follow_version_rules_and_ignore_drafts(self):
        with app.connect() as db:
            page = db.execute("""INSERT INTO wiki_pages(project_id,draft_title,draft_body,published_revision,
                published_title,published_body,published_visibility)
                VALUES(%s,'Draft','Example',1,'Diagram','Example','everyone') RETURNING id""",
                (self.project,)).fetchone()['id']
            db.execute("""INSERT INTO wiki_page_revisions(page_id,revision,title,body,visibility)
                VALUES(%s,1,'Diagram','Example','everyone')""", (page,))
            image = db.execute("""INSERT INTO wiki_images(project_id,created_by,source_document_id,
                source_version_id,media_type,size_bytes,sha256,bound_page_id)
                VALUES(%s,%s,%s,%s,'image/png',4,'hash',%s) RETURNING id""",
                (self.project, self.admin, self.doc, self.old, page)).fetchone()['id']
            db.execute("""INSERT INTO wiki_image_links(project_id,page_id,image_id,revision)
                VALUES(%s,%s,%s,NULL)""", (self.project, page, image))
        self.assertEqual(self.get(self.path + '/impact')['pages'], [])
        with app.connect() as db:
            db.execute('INSERT INTO wiki_image_links(project_id,page_id,image_id,revision) VALUES(%s,%s,%s,1)',
                       (self.project, page, image))
        self.assertEqual(self.get(self.path + '/impact')['pages'][0]['id'], page)
        self.assertEqual(self.get(self.base + '/knowledge/relations', kind='wiki', id=page)['items'][0]['id'], self.doc)
        self.actor['id'] = self.guest
        self.assertEqual(self.get(self.path + '/impact')['pages'], [])
        self.assertEqual(self.get(self.base + '/knowledge/relations', kind='wiki', id=page)['items'], [])

    def test_impact_uses_real_task_status_and_preserves_requester_scope(self):
        path = self.path + '/impact'
        with app.connect() as db:
            parent = db.execute("""INSERT INTO tasks(project_id,title,created_by,sort_position)
                VALUES(%s,'Parent',%s,1) RETURNING id""", (self.project, self.admin)).fetchone()['id']
            db.execute("""INSERT INTO tasks(project_id,title,status,parent_id,sort_position,assignee_id)
                VALUES(%s,'Child','done',%s,2,%s)""", (self.project, parent, self.dev))
            db.execute("""INSERT INTO document_task_links(project_id,document_id,task_id,created_by)
                VALUES(%s,%s,%s,%s)""", (self.project, self.doc, parent, self.admin))
            guest_task = db.execute("""INSERT INTO tasks(project_id,title,description,created_by,sort_position)
                VALUES(%s,'Request',%s,%s,3) RETURNING id""",
                (self.project, f'[[document:{self.doc}]]', self.guest)).fetchone()['id']
            for audience in ('members', 'everyone', 'admin'):
                db.execute("""INSERT INTO wiki_pages(project_id,draft_title,draft_body,published_revision,
                    published_title,published_body,published_visibility)
                    VALUES(%s,'Draft','Hidden',1,%s,%s,%s)""",
                    (self.project, audience, f'[[document:{self.doc}]]', audience))
            source = {'document_id': self.doc, 'version_id': self.new, 'revision': 2, 'ordinal': 0}
            db.execute("""INSERT INTO project_wiki(project_id,status,published_revision,published_dependencies)
                VALUES(%s,'published',1,%s)""", (self.project, Jsonb([source])))
        result = self.get(path, limit=1)
        self.assertEqual((result['task_count'], result['page_count']), (2, 2))
        self.assertEqual(result['tasks'][0]['status'], 'done')
        self.assertEqual(result['overview'], {'affected': True, 'outdated': False})
        self.actor['id'] = self.guest
        guest = self.get(path)
        self.assertEqual([r['id'] for r in guest['tasks']], [guest_task])
        self.assertEqual([r['title'] for r in guest['pages']], ['everyone'])
        self.assertFalse(guest['overview']['affected'])
        self.get(self.base + '/knowledge/relations', 404, kind='task', id=parent)
        self.actor['id'] = self.admin
        with app.connect() as db:
            self.revision(db, self.doc, 3, ['New'])
        self.assertEqual(self.get(path)['overview'], {'affected': True, 'outdated': True})
        with app.connect() as db:
            db.execute('UPDATE project_documents SET archived_at=now() WHERE id=%s', (self.doc,))
        self.get(path, 404)
