"""PostgreSQL integration tests for user-authored wiki pages."""
import os
import sys
import types
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import psycopg
from fastapi import HTTPException
import backend
from backend import app, wiki_pages as wiki


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class WikiPagesTest(unittest.TestCase):
    def setUp(self):
        self.schema = 'wikipages_test_' + uuid.uuid4().hex
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        with psycopg.connect(self.url, autocommit=True) as db: db.execute(f'CREATE SCHEMA {self.schema}')
        self.env = patch.dict(os.environ, {'DATABASE_URL':self.url,'PGOPTIONS':'-c search_path='+self.schema,'TASKLINE_DOCUMENTS_ENABLED':'true'})
        self.env.start()
        self.hooks = types.ModuleType('backend.wiki_images')
        self.hooks.sync_draft_images = lambda *args: None
        self.hooks.sync_revision_images = lambda *args: None
        self.modules = patch.dict(sys.modules, {'backend.wiki_images':self.hooks})
        self.modules.start()
        self.package_module = patch.object(backend, 'wiki_images', self.hooks, create=True)
        self.package_module.start()
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            self.ids = [db.execute('INSERT INTO users(name,email,password_hash) VALUES(%s,%s,%s) RETURNING id',(str(i),f'{i}@test.example','x')).fetchone()['id'] for i in range(4)]
            self.project = db.execute("INSERT INTO projects(name,owner_id,documents_enabled,public_intake) VALUES('P',%s,true,true) RETURNING id", (self.ids[0],)).fetchone()['id']
            for uid, role in zip(self.ids[:3], ('admin','developer','developer')):
                db.execute('INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,%s)', (self.project,uid,role))
        self.users = [{'id':uid,'is_admin':False} for uid in self.ids]
        self.routes = {r.path+':'+next(iter(r.methods)):r.endpoint for r in wiki.router_for(app).routes}

    def tearDown(self):
        self.package_module.stop()
        self.modules.stop()
        self.env.stop()
        with psycopg.connect(self.url, autocommit=True) as db: db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def call(self, path, method, **kwargs):
        return self.routes['/api/projects/{project_id}/wiki'+path+':'+method](self.project, **kwargs)

    def create(self, user, title='Title', body='First'):
        return self.call('/pages','POST',data=wiki.PageContent(title=title,body=body),user=user)['id']

    def publish(self, page, user, expected, visibility):
        return self.call('/pages/{page_id}/publish','POST',page_id=page,user=user,data=wiki.PagePublish(expected_version=expected,visibility=visibility))

    def test_drafts_publication_occ_and_archive(self):
        admin, author, member, guest = self.users
        page = self.create(author)
        self.assertEqual(self.call('/pages/{page_id}','GET',page_id=page,user=author)['draft']['body'],'First')
        for viewer in (member,guest):
            with self.assertRaises(HTTPException): self.call('/pages/{page_id}','GET',page_id=page,user=viewer)
        with self.assertRaises(HTTPException): self.publish(page,author,1,'everyone')
        self.publish(page,author,1,'members')
        self.assertEqual(self.call('/pages/{page_id}/published','GET',page_id=page,user=member)['content'], 'First')
        with self.assertRaises(HTTPException): self.call('/pages/{page_id}/published','GET',page_id=page,user=guest)
        with self.assertRaises(HTTPException): self.call('/pages/{page_id}','PATCH',page_id=page,user=author,data=wiki.PageEdit(title='bad',body='bad',expected_version=1))
        self.call('/pages/{page_id}','PATCH',page_id=page,user=author,data=wiki.PageEdit(title='Draft',body='Private draft',expected_version=2))
        self.assertEqual(self.call('/pages/{page_id}/published','GET',page_id=page,user=member)['content'],'First')
        self.publish(page,admin,3,'everyone')
        self.assertEqual(self.call('/pages/{page_id}/published','GET',page_id=page,user=guest)['content'],'Private draft')
        with self.assertRaises(HTTPException): self.call('/pages/{page_id}/archive','POST',page_id=page,user=author,data=wiki.PageVersion(expected_version=4))
        self.call('/pages/{page_id}/archive','POST',page_id=page,user=admin,data=wiki.PageVersion(expected_version=4))
        with self.assertRaises(HTTPException): self.call('/pages/{page_id}/published','GET',page_id=page,user=guest)
        self.call('/pages/{page_id}/restore','POST',page_id=page,user=admin,data=wiki.PageVersion(expected_version=5))
        self.assertEqual(self.call('/pages/{page_id}/published','GET',page_id=page,user=guest)['revision'],2)

    def test_history_requires_current_and_historical_access(self):
        admin, author, member, guest = self.users
        page = self.create(author)
        self.publish(page,admin,1,'everyone')
        self.call('/pages/{page_id}','PATCH',page_id=page,user=author,data=wiki.PageEdit(title='Members',body='Content',expected_version=2))
        self.publish(page,author,3,'members')
        with self.assertRaises(HTTPException): self.call('/pages/{page_id}/revisions/{revision}','GET',page_id=page,revision=1,user=guest)
        self.assertEqual(self.call('/pages/{page_id}/revisions/{revision}','GET',page_id=page,revision=1,user=member)['body'],'First')
        self.publish(page,author,4,'admin')
        with self.assertRaises(HTTPException): self.call('/pages/{page_id}/revisions','GET',page_id=page,user=member)
        self.assertEqual(len(self.call('/pages/{page_id}/revisions','GET',page_id=page,user=admin)['items']),3)

    def test_discovery_filters_before_pagination_and_excludes_drafts(self):
        admin, author, member, guest = self.users
        page = self.create(admin,title='Needle page')
        self.publish(page,admin,1,'everyone')
        for i in range(30):
            p = self.create(admin,title=f'Hidden {i}')
            self.publish(p,admin,1,'admin')
        self.assertEqual([p['id'] for p in self.call('/published-pages','GET',user=guest,q='Needle')['items']], [page])
        self.assertEqual([p['id'] for p in self.call('/published-pages','GET',user=guest)['items']], [page])
        self.assertEqual([p['id'] for p in self.call('/pages','GET',user=member)['items']], [page])

    def test_image_validation_failure_rolls_back_edit_and_publication(self):
        admin = self.users[0]
        page = self.create(admin)
        def fail(*args): raise HTTPException(422, 'Invalid image reference')
        self.hooks.sync_draft_images = fail
        with self.assertRaises(HTTPException):
            self.call('/pages/{page_id}','PATCH',page_id=page,user=admin,data=wiki.PageEdit(title='New',body='Bad',expected_version=1))
        state = self.call('/pages/{page_id}','GET',page_id=page,user=admin)
        self.assertEqual((state['draft']['title'],state['draft']['edit_version']), ('Title',1))
        self.hooks.sync_revision_images = fail
        with self.assertRaises(HTTPException): self.publish(page,admin,1,'everyone')
        state = self.call('/pages/{page_id}','GET',page_id=page,user=admin)
        self.assertIsNone(state['published'])
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM wiki_page_revisions WHERE page_id=%s',(page,)).fetchone()['n'],0)

    def test_bylines_snapshot_publication_and_hide_later_draft_activity(self):
        admin, author, member, guest = self.users
        page = self.create(author)
        created = self.call('/pages/{page_id}','GET',page_id=page,user=author)
        self.assertEqual((created['author_name'],created['draft']['editor_name']), ('1','1'))
        self.assertIsNotNone(created['draft']['edited_at'])
        self.publish(page,admin,1,'everyone')
        before = self.call('/pages/{page_id}','GET',page_id=page,user=guest)
        self.assertIsNone(before['draft'])
        self.assertEqual((before['author_name'],before['published']['editor_name'],before['published']['publisher_name']), ('1','1','0'))
        self.assertEqual(before['published']['edited_at'],created['draft']['edited_at'])
        self.call('/pages/{page_id}','PATCH',page_id=page,user=admin,data=wiki.PageEdit(title='Private',body='Unpublished',expected_version=2))
        after = self.call('/pages/{page_id}','GET',page_id=page,user=guest)
        self.assertEqual(before,after)
        self.assertEqual(self.call('/pages/{page_id}','GET',page_id=page,user=author)['draft']['editor_name'],'0')
        revision = self.call('/pages/{page_id}/revisions/{revision}','GET',page_id=page,revision=1,user=member)
        self.assertEqual((revision['editor_name'],revision['publisher_name'],revision['edited_at']), ('1','0',created['draft']['edited_at']))
        discovery = self.call('/published-pages','GET',user=guest)['items'][0]
        self.assertEqual((discovery['editor_name'],discovery['publisher_name']), ('1','0'))
