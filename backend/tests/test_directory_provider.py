"""Directory configuration unit tests and PostgreSQL endpoint integration tests."""
import os
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import psycopg
from fastapi.testclient import TestClient

from backend import app, directory_provider


class DirectoryConfigTest(unittest.TestCase):
    def test_default_and_invalid_provider_configuration(self):
        with patch.dict(os.environ, {'TASKLINE_DIRECTORY_PROVIDER': ''}):
            self.assertIsInstance(directory_provider.load_provider(), directory_provider.LocalDirectory)
        for spec in ('no_colon', 'not_a_real_module:factory', 'backend.directory_provider:PAGE_SIZE'):
            with self.subTest(spec=spec), patch.dict(os.environ, {'TASKLINE_DIRECTORY_PROVIDER': spec}):
                with self.assertRaises(RuntimeError):
                    directory_provider.load_provider()


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class DirectoryTest(unittest.TestCase):
    def setUp(self):
        self.schema = 'directory_test_' + uuid.uuid4().hex
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.old_url = os.environ.get('DATABASE_URL')
        self.old_options = os.environ.get('PGOPTIONS')
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'CREATE SCHEMA {self.schema}')
        os.environ['DATABASE_URL'] = self.url
        os.environ['PGOPTIONS'] = f'-c search_path={self.schema}'
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            self.uid = db.execute("INSERT INTO users(name,email,password_hash) VALUES('Manager','manager@example.test','x') RETURNING id").fetchone()['id']
            self.project = db.execute("INSERT INTO projects(name,owner_id,public_intake) VALUES('P',%s,true) RETURNING id", (self.uid,)).fetchone()['id']
            db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,'admin')", (self.project, self.uid))
            self.local = db.execute("INSERT INTO users(name,email,password_hash) VALUES('Alice Local','alice@example.test','x') RETURNING id").fetchone()['id']
            self.developer = db.execute("INSERT INTO users(name,email,password_hash) VALUES('Developer','dev@example.test','x') RETURNING id").fetchone()['id']
            db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,'developer')", (self.project, self.developer))
        self.actor = {'id': self.uid, 'is_admin': False}
        app.app.dependency_overrides[app.current_user] = lambda: self.actor
        app.app.state.directory_provider = directory_provider.LocalDirectory()
        self.client = TestClient(app.app)
        self.base = f'/api/projects/{self.project}'

    def tearDown(self):
        app.app.dependency_overrides.pop(app.current_user, None)
        if hasattr(app.app.state, 'directory_provider'):
            del app.app.state.directory_provider
        if self.old_url is None: os.environ.pop('DATABASE_URL', None)
        else: os.environ['DATABASE_URL'] = self.old_url
        if self.old_options is None: os.environ.pop('PGOPTIONS', None)
        else: os.environ['PGOPTIONS'] = self.old_options
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def test_local_search_paging_permission_and_member_add(self):
        response = self.client.get(self.base + '/directory', params={'q':'ALICE'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'people':[{'key':f'local:{self.local}','name':'Alice Local','email':'alice@example.test'}], 'departments':[], 'next_cursor':None})
        with app.connect() as db:
            db.execute("INSERT INTO users(name,email,password_hash) SELECT 'Person '||n,'person'||n||'@example.test','x' FROM generate_series(1,55) n")
        first = self.client.get(self.base + '/directory').json()
        second = self.client.get(self.base + '/directory', params={'cursor':first['next_cursor']}).json()
        self.assertEqual(len(first['people']), 50)
        self.assertFalse({p['key'] for p in first['people']} & {p['key'] for p in second['people']})
        self.assertIsNone(second['next_cursor'])
        self.assertEqual(self.client.get(self.base+'/directory',params={'cursor':'bad'}).status_code,422)
        self.assertEqual(self.client.get(self.base+'/directory',params={'department':'unknown'}).json()['people'],[])
        response = self.client.post(self.base+'/members',json={'directory_key':f'local:{self.local}'})
        self.assertEqual((response.status_code,response.json()['id']),(200,self.local))
        self.assertEqual(self.client.post(self.base+'/members',json={'email':'alice@example.test'}).status_code,200)
        self.assertEqual(self.client.post(self.base+'/members',json={'directory_key':'local:999999'}).status_code,404)
        self.assertEqual(self.client.post(self.base+'/members',json={'email':'alice@example.test','directory_key':f'local:{self.local}'}).status_code,422)
        self.actor = {'id': self.developer, 'is_admin': False}
        self.assertEqual(self.client.get(self.base+'/directory').status_code,403)
        self.assertEqual(self.client.post(self.base+'/members',json={'directory_key':f'local:{self.local}'}).status_code,403)

    def test_external_selection_is_revalidated_and_does_not_link_email(self):
        class Provider:
            calls = []
            def search(self, db, *, query, department, cursor):
                return {'people':[{'key':'alice','name':'External Alice','email':'external@example.test','hidden':'no'}], 'departments':[{'key':'dev','name':'Development'}], 'next_cursor':None}
            def resolve(self, db, *, key):
                self.calls.append(key)
                if key == 'missing': return None
                if key == 'collision':
                    return {'issuer':'https://issuer.example','subject':'other-user','name':'Alice Local','email':'alice@example.test'}
                return {'issuer':'https://issuer.example','subject':'user-1','name':'External Alice','email':'external@example.test'}
        provider = Provider()
        app.app.state.directory_provider = provider
        page = self.client.get(self.base+'/directory',params={'department':'dev'}).json()
        self.assertEqual(page['people'],[{'key':'alice','name':'External Alice','email':'external@example.test'}])
        response = self.client.post(self.base+'/members',json={'directory_key':'alice'})
        self.assertEqual(response.status_code,200,response.text)
        identity_id = response.json()['id']
        self.assertEqual(provider.calls,['alice'])
        self.assertEqual(self.client.post(self.base+'/members',json={'directory_key':'alice'}).json()['id'],identity_id)
        self.assertEqual(self.client.post(self.base+'/members',json={'directory_key':'missing'}).status_code,404)
        self.assertEqual(self.client.post(self.base+'/members',json={'directory_key':'collision'}).status_code,409)
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT user_id FROM external_identities WHERE issuer=%s AND subject=%s', ('https://issuer.example','user-1')).fetchone()['user_id'],identity_id)
        self.actor = {'id': self.developer, 'is_admin': False}
        self.assertEqual(self.client.get(self.base+'/directory').status_code,403)
        self.assertEqual(self.client.post(self.base+'/members',json={'directory_key':'alice'}).status_code,403)
        self.assertEqual(provider.calls,['alice','alice','missing','collision'])
