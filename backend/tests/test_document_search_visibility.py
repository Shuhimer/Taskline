"""Role-aware search checks; set TASKLINE_TEST_DATABASE_URL for PostgreSQL."""
import os
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import psycopg
from fastapi.testclient import TestClient

from backend import app


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class DocumentSearchVisibilityTest(unittest.TestCase):
    def setUp(self):
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.schema = 'doc_search_' + uuid.uuid4().hex
        self.previous = {key: os.environ.get(key) for key in ('DATABASE_URL', 'PGOPTIONS', 'TASKLINE_DOCUMENTS_ENABLED')}
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'CREATE SCHEMA {self.schema}')
        os.environ.update(DATABASE_URL=self.url, PGOPTIONS=f'-c search_path={self.schema}', TASKLINE_DOCUMENTS_ENABLED='true')
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            self.admin = db.execute("INSERT INTO users(name,email) VALUES('Owner','owner@example.test') RETURNING id").fetchone()['id']
            self.developer = db.execute("INSERT INTO users(name,email) VALUES('Developer','dev@example.test') RETURNING id").fetchone()['id']
            self.guest = db.execute("INSERT INTO users(name,email) VALUES('Guest','guest@example.test') RETURNING id").fetchone()['id']
            self.project = db.execute("INSERT INTO projects(name,owner_id,public_intake,documents_enabled) VALUES('Project',%s,true,true) RETURNING id", (self.admin,)).fetchone()['id']
            db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,'admin'),(%s,%s,'developer')", (self.project,self.admin,self.project,self.developer))
            self.docs = {}
            for level in ('admin', 'developer', 'everyone'):
                doc = db.execute('INSERT INTO project_documents(project_id,title,created_by,access_level) VALUES(%s,%s,%s,%s) RETURNING id', (self.project, level, self.developer if level == 'admin' else self.admin, level)).fetchone()['id']
                version = db.execute("""INSERT INTO document_versions(document_id,revision,storage_key,filename,content_type,size_bytes,sha256,created_by)
                    VALUES(%s,1,%s,'notes.txt','text/plain',5,%s,%s) RETURNING id""", (doc, level, 'a'*64, self.admin)).fetchone()['id']
                db.execute('UPDATE project_documents SET current_version_id=%s WHERE id=%s', (version,doc))
                db.execute("INSERT INTO document_jobs(version_id,status) VALUES(%s,'ready')", (version,))
                db.execute("INSERT INTO document_passages(version_id,ordinal,content) VALUES(%s,0,'unique common term')", (version,))
                self.docs[level] = (doc, version)
        self.actor = {'id': self.guest, 'is_admin': False}
        app.app.dependency_overrides[app.current_user] = lambda: self.actor
        self.client = TestClient(app.app)
        self.base = f'/api/projects/{self.project}/documents'

    def tearDown(self):
        app.app.dependency_overrides.pop(app.current_user, None)
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def test_recent_uploads_and_index_counts_follow_visibility(self):
        with app.connect() as db:
            db.execute("UPDATE document_jobs SET status='failed' WHERE version_id=%s", (self.docs['admin'][1],))
            db.execute("UPDATE document_jobs SET status='processing' WHERE version_id=%s", (self.docs['developer'][1],))
        for actor, counts in [(self.guest, (0, 0)), (self.developer, (1, 0)), (self.admin, (1, 1))]:
            self.actor = {'id': actor, 'is_admin': False}
            result = self.client.get(self.base+'/recent').json()
            self.assertEqual((result['pending_count'], result['failed_count']), counts)
            self.assertEqual([r['title'] for r in result['results']], ['everyone'])
            self.assertEqual(result['results'][0]['content'], 'unique common term')

    def test_manager_index_counts_and_worker_heartbeat(self):
        from backend import document_search, ops
        settings = f'/api/projects/{self.project}/ai-settings'
        app.app.dependency_overrides[app.session_user] = lambda: self.actor
        self.addCleanup(app.app.dependency_overrides.pop, app.session_user)
        self.assertEqual(self.client.get(settings).status_code, 403)
        self.actor = {'id': self.admin, 'is_admin': False}
        self.assertIsNone(self.client.get(settings).json()['worker_last_seen'])
        with app.connect() as db:
            db.execute("UPDATE document_jobs SET status='failed',error='unsupported_format' WHERE version_id=%s",
                       (self.docs['developer'][1],))
            db.execute("UPDATE document_jobs SET status='failed',error='invalid_document' WHERE version_id=%s",
                       (self.docs['admin'][1],))
        with patch.dict(os.environ, TASKLINE_DOCUMENT_MCP_ENABLED='true', TASKLINE_DOCUMENT_MODEL_ENABLED='false'), patch.dict(ops._beat_written, clear=True):
            document_search.worker(once=True)
            state = self.client.get(settings).json()
            self.assertTrue(state['mcp_enabled'])
            self.assertIsNotNone(state['worker_last_seen'])
            self.assertEqual(state['index_counts'], {'ready': 1, 'storage_only': 1, 'failed': 1, 'pending': 0})
            recent = self.client.get(self.base+'/recent').json()
            self.assertEqual((recent['failed_count'], recent['storage_only_count']), (1, 1))

    def test_project_ai_consent_and_suggestion_worker(self):
        from backend import document_wiki
        path = f'/api/projects/{self.project}'
        settings = path + '/ai-settings'
        app.app.dependency_overrides[app.session_user] = lambda: self.actor
        self.addCleanup(app.app.dependency_overrides.pop, app.session_user)
        with patch.dict(os.environ, TASKLINE_WIKI_ENABLED='false', TASKLINE_DOCUMENT_MODEL_ENABLED='false',
                        OPENAI_MODEL='test'):
            for actor in (self.guest, self.developer):
                self.actor = {'id': actor, 'is_admin': False}
                self.assertEqual(self.client.put(settings, json={'wiki_enabled': True}).status_code, 403)
            self.actor = {'id': self.admin, 'is_admin': False}
            self.assertFalse(self.client.get(settings).json()['document_ai_enabled'])
            self.assertEqual(self.client.put(settings, json={'document_ai_enabled': True}).status_code, 403)
            self.assertTrue(self.client.put(settings, json={'wiki_enabled': True}).json()['wiki_enabled'])
            self.assertEqual(self.client.post(path+'/wiki/regenerate').status_code, 503)
            with app.connect() as db:
                db.execute('UPDATE users SET is_admin=true WHERE id=%s', (self.admin,))
                other = db.execute("INSERT INTO projects(name,owner_id,documents_enabled) VALUES('Other',%s,true) RETURNING id", (self.admin,)).fetchone()['id']
            self.actor['is_admin'] = True
            self.assertTrue(self.client.put(settings, json={'document_ai_enabled': True}).json()['document_ai_enabled'])
            self.assertTrue(self.client.get(path+'/capabilities').json()['document_ai_enabled'])
            self.assertFalse(self.client.get(f'/api/projects/{other}/ai-settings').json()['document_ai_enabled'])
            self.assertEqual(self.client.post(path+'/wiki/regenerate').status_code, 204)
            with patch.object(document_wiki, '_generate', return_value=('Overview', [])) as generate:
                self.assertTrue(document_wiki.process_one())
                self.assertEqual({p['title'] for p in generate.call_args.args[0]}, {'developer', 'everyone'})
            self.assertEqual(self.client.get(path+'/wiki').json()['page']['suggestion'], 'Overview')
            self.assertEqual(self.client.post(path+'/wiki/regenerate').status_code, 204)
            self.assertFalse(self.client.put(settings, json={'document_ai_enabled': False}).json()['document_ai_enabled'])
            self.assertFalse(document_wiki.process_one())
            self.assertFalse(self.client.get(path+'/capabilities').json()['document_ai_enabled'])

    def test_role_visibility_before_limit_and_guest_history(self):
        result = self.client.get(self.base+'/search', params={'q': 'common', 'limit': 1})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual([r['document_id'] for r in result.json()['results']], [self.docs['everyone'][0]])
        for role, expected in [(self.developer, {'developer','everyone'}), (self.admin, {'admin','developer','everyone'})]:
            self.actor = {'id': role, 'is_admin': False}
            result = self.client.get(self.base+'/search', params={'q': 'common'})
            self.assertEqual({r['title'] for r in result.json()['results']}, expected)
        self.actor = {'id': self.guest, 'is_admin': False}
        for level in ('developer', 'admin'):
            self.assertEqual(self.client.get(self.base+f'/{self.docs[level][0]}/passages').status_code, 404)
        self.assertEqual(self.client.get(self.base+f'/{self.docs["everyone"][0]}/passages', params={'revision': 1}).status_code, 200)
        shared_doc, shared_version = self.docs['developer']
        with app.connect() as db:
            db.execute('UPDATE project_documents SET shared_version_id=%s WHERE id=%s', (shared_version, shared_doc))
        self.assertEqual(self.client.get(self.base+f'/{shared_doc}/passages').status_code, 200)
        with app.connect() as db:
            new_shared_version = db.execute("""INSERT INTO document_versions(document_id,revision,storage_key,filename,content_type,size_bytes,sha256,created_by)
                VALUES(%s,2,'developer-second','new.txt','text/plain',5,%s,%s) RETURNING id""", (shared_doc, 'c'*64, self.admin)).fetchone()['id']
            db.execute("INSERT INTO document_jobs(version_id,status) VALUES(%s,'ready')", (new_shared_version,))
            db.execute("INSERT INTO document_passages(version_id,ordinal,content) VALUES(%s,0,'new developer text')", (new_shared_version,))
            db.execute('UPDATE project_documents SET current_version_id=%s WHERE id=%s', (new_shared_version, shared_doc))
        self.assertEqual(self.client.get(self.base+f'/{shared_doc}/passages').status_code, 404)
        self.assertEqual(self.client.get(self.base+f'/{shared_doc}/passages', params={'revision': 1}).status_code, 404)
        everyone_doc, _ = self.docs['everyone']
        with app.connect() as db:
            second = db.execute("""INSERT INTO document_versions(document_id,revision,storage_key,filename,content_type,size_bytes,sha256,created_by)
                VALUES(%s,2,'everyone-second','new.txt','text/plain',5,%s,%s) RETURNING id""", (everyone_doc, 'b'*64, self.admin)).fetchone()['id']
            db.execute("INSERT INTO document_jobs(version_id,status) VALUES(%s,'ready')", (second,))
            db.execute("INSERT INTO document_passages(version_id,ordinal,content) VALUES(%s,0,'new current text')", (second,))
            db.execute('UPDATE project_documents SET current_version_id=%s WHERE id=%s', (second, everyone_doc))
        self.assertEqual(self.client.get(self.base+f'/{everyone_doc}/passages', params={'revision': 1}).status_code, 404)
        self.actor = {'id': self.developer, 'is_admin': False}
        self.assertEqual(self.client.get(self.base+f'/{everyone_doc}/passages', params={'revision': 1}).status_code, 200)
        self.actor = {'id': self.guest, 'is_admin': False}
        self.assertIn(self.client.post(self.base+f'/{self.docs["everyone"][0]}/versions/{self.docs["everyone"][1]}/retry').status_code, (403,404))

    def test_recheck_removes_revoked_access_during_semantic_io(self):
        self.actor = {'id': self.developer, 'is_admin': False}
        doc, version = self.docs['developer']
        def revoke(*args, **kwargs):
            with app.connect() as db:
                db.execute("UPDATE project_documents SET access_level='admin' WHERE id=%s", (doc,))
            return [{'document_id': doc, 'version_id': version, 'ordinal': 0}]
        with patch('backend.document_semantic.search_vector', side_effect=revoke):
            result = self.client.get(self.base+'/search', params={'q':'common'})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertNotIn(doc, [r['document_id'] for r in result.json()['results']])

    def assert_literal_substring_search(self):
        with app.connect() as db:
            db.execute("UPDATE document_passages SET content=%s", ('한국어 핵심요구사항 사례와 perc%sign under_score path\\name rankneedle',))
            db.execute("INSERT INTO document_passages(version_id,ordinal,content) VALUES(%s,1,'unrelated percXsign underXscore pathname')", (self.docs['everyone'][1],))
            db.execute("UPDATE project_documents SET title='rankneedle' WHERE id=%s", (self.docs['everyone'][0],))
            db.execute("UPDATE document_versions SET filename='rankneedle.txt' WHERE id=%s", (self.docs['developer'][1],))
        for user, levels in ((self.guest, ('everyone',)), (self.developer, ('developer','everyone')),
                             (self.admin, ('admin','developer','everyone'))):
            self.actor={'id':user,'is_admin':False}
            expected={self.docs[level][0] for level in levels}
            for query in ('심요구', '%', '_', '\\'):
                with self.subTest(user=user,query=query):
                    response=self.client.get(self.base+'/search',params={'q':query})
                    self.assertEqual(response.status_code,200,response.text)
                    rows=response.json()['results']
                    self.assertEqual({row['document_id'] for row in rows},expected)
                    self.assertTrue(all(row['ordinal']==0 for row in rows))
        self.actor={'id':self.admin,'is_admin':False}
        rows=self.client.get(self.base+'/search',params={'q':'rankneedle'}).json()['results']
        self.assertEqual({row['document_id'] for row in rows[:3]}, {self.docs['everyone'][0],self.docs['developer'][0]})
        self.assertEqual(rows[-1]['document_id'],self.docs['admin'][0])
        self.assertEqual(len(rows),4)
        self.assertEqual(len({(row['version_id'],row['ordinal']) for row in rows}),4)

    def test_literal_substrings_without_trigram_index(self):
        with app.connect() as db:
            db.execute('DROP INDEX IF EXISTS document_passages_content_trgm')
        self.assert_literal_substring_search()

    def test_literal_substrings_with_trigram_index(self):
        with app.connect() as db:
            installed=db.execute("SELECT to_regclass('document_passages_content_trgm') IS NOT NULL AS installed").fetchone()['installed']
            available=db.execute("SELECT EXISTS(SELECT 1 FROM pg_available_extensions WHERE name='pg_trgm') AS available").fetchone()['available']
            can_install=db.execute("SELECT has_database_privilege(current_database(),'CREATE') AS allowed").fetchone()['allowed']
            if not installed and (not available or not can_install):
                self.skipTest('pg_trgm extension unavailable or database CREATE not permitted')
            self.assertTrue(installed, 'Available pg_trgm should be installed with its search index')
        self.assert_literal_substring_search()
