"""Real PostgreSQL/ASGI tests for mocked OIDC and project-scoped directories."""
import json
import os
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import httpx
import psycopg
from psycopg import sql
from starlette.responses import RedirectResponse

from backend import app, sso


class FakeStateStore:
    async def get_state_data(self, session, state):
        if state and session.get("fake_state") == state:
            return {"nonce": "example-nonce"}
        return None


class FakeOIDCClient:
    framework = FakeStateStore()

    def __init__(self):
        self.claims = {'iss': 'https://id.example.test', 'sub': 'person-1', 'name': 'Person One',
                       'email': 'person@example.test', 'email_verified': True}

    async def load_server_metadata(self):
        return {'issuer': 'https://id.example.test', 'authorization_endpoint': 'https://id.example.test/auth',
                'token_endpoint': 'https://id.example.test/token', 'jwks_uri': 'https://id.example.test/keys'}

    async def authorize_redirect(self, request, redirect_uri):
        request.session['fake_state'] = 'expected-state'
        return RedirectResponse('https://id.example.test/auth?state=expected-state', status_code=302)

    async def authorize_access_token(self, request, leeway=0):
        if request.session.pop('fake_state', None) != request.query_params.get('state'):
            raise ValueError('state mismatch')
        return {'id_token': 'mock-id-token', 'userinfo': {**self.claims, 'nonce': 'example-nonce'}}


class FakeDirectory:
    def search(self, db, *, query, department, cursor):
        return {'people': [{'key': 'ext-1', 'name': 'Person One', 'email': 'person@example.test'}],
                'departments': [], 'next_cursor': None}

    def resolve(self, db, *, key):
        if key != 'ext-1':
            return None
        return {'issuer': 'https://id.example.test', 'subject': 'person-1',
                'name': 'Person One', 'email': 'person@example.test'}


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class SSODirectoryPostgresTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = 'sso_test_' + uuid.uuid4().hex
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.old_url, self.old_options = os.environ.get('DATABASE_URL'), os.environ.get('PGOPTIONS')
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(self.schema)))
        os.environ['DATABASE_URL'], os.environ['PGOPTIONS'] = self.url, f'-c search_path={self.schema}'
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            self.owner = db.execute("INSERT INTO users(name,email,password_hash,can_create) VALUES('Owner','owner@example.test','x',true) RETURNING id").fetchone()['id']
            self.project = db.execute("INSERT INTO projects(name,owner_id) VALUES('Private',%s) RETURNING id", (self.owner,)).fetchone()['id']
            db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,'admin')", (self.project, self.owner))
            db.execute('INSERT INTO sessions(token_hash,user_id) VALUES(%s,%s)', (app.token_digest('owner-session'), self.owner))
            db.execute('INSERT INTO api_tokens(token_hash,user_id) VALUES(%s,%s)', (app.token_digest('owner-token'), self.owner))
        self.old_sso = getattr(app.app.state, 'sso_provider', None)
        self.old_dir = getattr(app.app.state, 'directory_provider', None)
        self.fake_oidc = FakeOIDCClient()
        app.app.state.sso_provider = sso.OIDCProvider(self.fake_oidc, 'https://id.example.test', 'http://localhost/api/auth/sso/callback')
        app.app.state.directory_provider = FakeDirectory()
        self.env = patch.dict(os.environ, {'TASKLINE_AUTH_MODE': 'oidc'})
        self.env.start()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app), base_url='http://test')
        self.owner_headers = {'Cookie': 'taskline_session=owner-session'}

    async def asyncTearDown(self):
        await self.client.aclose()
        self.env.stop()
        app.app.state.sso_provider, app.app.state.directory_provider = self.old_sso, self.old_dir
        for key, value in [('DATABASE_URL', self.old_url), ('PGOPTIONS', self.old_options)]:
            if value is None: os.environ.pop(key, None)
            else: os.environ[key] = value
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(self.schema)))

    async def start(self):
        result = await self.client.get('/api/auth/sso/start')
        self.assertEqual(result.status_code, 302)

    async def test_oidc_state_email_and_identity_mapping(self):
        self.assertEqual((await self.client.get('/api/auth/config')).json()['auth_mode'], 'oidc')
        self.assertEqual((await self.client.post('/api/auth/login', json={'email': 'x@y.test', 'password': 'password'})).status_code, 404)
        await self.start()
        self.assertEqual((await self.client.get('/api/auth/sso/callback?state=wrong')).status_code, 401)
        self.fake_oidc.claims['email_verified'] = False
        await self.start()
        self.assertEqual((await self.client.get('/api/auth/sso/callback?state=expected-state')).status_code, 401)
        self.fake_oidc.claims['email_verified'] = True
        await self.start()
        self.assertEqual((await self.client.get('/api/auth/sso/callback?state=expected-state')).status_code, 303)
        first = (await self.client.get('/api/auth/me')).json()
        self.assertEqual(first['email'], 'person@example.test')
        self.fake_oidc.claims.update(name='Renamed Person', email='renamed@example.test')
        await self.start()
        self.assertEqual((await self.client.get('/api/auth/sso/callback?state=expected-state')).status_code, 303)
        updated = (await self.client.get('/api/auth/me')).json()
        self.assertEqual((updated['id'], updated['name'], updated['email']), (first['id'], 'Renamed Person', 'renamed@example.test'))
        self.fake_oidc.claims.update(sub='person-2')
        await self.start()
        self.assertEqual((await self.client.get('/api/auth/sso/callback?state=expected-state')).status_code, 409)

    async def test_local_login_rejects_external_only_account(self):
        with app.connect() as db:
            db.execute("INSERT INTO users(name,email,password_hash) VALUES('SSO','sso@example.test',NULL)")
        with patch.dict(os.environ, {'TASKLINE_AUTH_MODE': 'local'}):
            response = await self.client.post('/api/auth/login', json={'email': 'sso@example.test', 'password': 'correct-length'})
        self.assertEqual(response.status_code, 401, response.text)

    async def test_directory_provision_and_mcp_scope(self):
        path = f'/api/projects/{self.project}'
        response = await self.client.get(path+'/directory?q=Person', headers=self.owner_headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['people'][0]['key'], 'ext-1')
        response = await self.client.post(path+'/members', headers=self.owner_headers, json={'directory_key': 'ext-1', 'role': 'developer'})
        self.assertEqual(response.status_code, 200, response.text)
        member_id = response.json()['id']
        await self.start()
        self.assertEqual((await self.client.get('/api/auth/sso/callback?state=expected-state')).status_code, 303)
        self.assertEqual((await self.client.get('/api/auth/me')).json()['id'], member_id)
        self.assertEqual((await self.client.get(path)).json()['project']['role'], 'developer')
        self.assertEqual((await self.client.get(path+'/directory')).status_code, 403)
        other = await self.client.post(path+'/members', json={'directory_key': 'ext-1', 'role': 'admin'})
        self.assertEqual(other.status_code, 403)
        token = await self.client.post('/api/auth/token', json={})
        self.assertEqual(token.status_code, 201, token.text)
        headers = {'Authorization': 'Bearer '+token.json()['token']}
        async def call(name, arguments):
            response = await self.client.post('/api/mcp', headers=headers, json={'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': name, 'arguments': arguments}})
            self.assertEqual(response.status_code, 200)
            return response.json()
        data = (await call('project_workspace', {'project_id': self.project}))['result']
        self.assertFalse(data.get('isError', False))
        self.assertEqual(json.loads(data['content'][0]['text'])['project']['role'], 'developer')
        denied = (await call('search_directory', {'project_id': self.project}))['result']
        self.assertTrue(denied['isError'])
        self.assertEqual(json.loads(denied['content'][0]['text'])['status'], 403)


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class ExternalMigrationPostgresTest(unittest.TestCase):
    def test_external_cli_is_repeatable_and_preserves_data(self):
        import subprocess
        import sys
        schema = 'migration_test_' + uuid.uuid4().hex
        url = os.environ['TASKLINE_TEST_DATABASE_URL']
        with psycopg.connect(url, autocommit=True) as db:
            db.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
        self.addCleanup(self.drop_schema, url, schema)
        env = {**os.environ, 'DATABASE_URL': url, 'PGOPTIONS': f'-c search_path={schema}'}
        subprocess.run([sys.executable, '-m', 'backend.migrate'], env=env, check=True, capture_output=True, text=True)
        with psycopg.connect(url, options=f'-c search_path={schema}') as db:
            db.execute("INSERT INTO users(name,email,password_hash) VALUES('Existing','existing@example.test','hash')")
        subprocess.run([sys.executable, '-m', 'backend.migrate'], env=env, check=True, capture_output=True, text=True)
        with psycopg.connect(url, options=f'-c search_path={schema}') as db:
            self.assertEqual(db.execute("SELECT name FROM users WHERE email='existing@example.test'").fetchone()[0], 'Existing')
            self.assertIsNotNone(db.execute("SELECT to_regclass('external_identities')").fetchone()[0])

    @staticmethod
    def drop_schema(url, schema):
        with psycopg.connect(url, autocommit=True) as db:
            db.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
