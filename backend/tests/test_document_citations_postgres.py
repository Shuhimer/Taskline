"""PostgreSQL integration tests for authorization-aware document history."""
import json
import os
import unittest
import uuid
from unittest.mock import patch

import httpx
import psycopg
from psycopg import sql

from backend import app


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class DocumentCitationsPostgresTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = 'citation_test_' + uuid.uuid4().hex
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.old_url, self.old_options = os.environ.get('DATABASE_URL'), os.environ.get('PGOPTIONS')
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(self.schema)))
        os.environ['DATABASE_URL'], os.environ['PGOPTIONS'] = self.url, f'-c search_path={self.schema}'
        self.env = patch.dict(os.environ, {'TASKLINE_DOCUMENTS_ENABLED': 'true'})
        self.env.start()
        with app.connect() as db:
            app.migrate(db)
            self.uid = db.execute("INSERT INTO users(name,email,password_hash) VALUES('Member','member@example.test','x') RETURNING id").fetchone()['id']
            self.pid = db.execute("INSERT INTO projects(name,owner_id,public_intake,documents_enabled) VALUES('Project',%s,true,true) RETURNING id", (self.uid,)).fetchone()['id']
            db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,'developer')", (self.pid,self.uid))
            db.execute('INSERT INTO sessions(token_hash,user_id) VALUES(%s,%s)', (app.token_digest('citation-session'),self.uid))
            self.did = db.execute("INSERT INTO project_documents(project_id,title,created_by) VALUES(%s,'Source document',%s) RETURNING id", (self.pid,self.uid)).fetchone()['id']
            self.version = db.execute("INSERT INTO document_versions(document_id,revision,storage_key,filename,content_type,size_bytes,sha256,created_by) VALUES(%s,1,'v1','a.txt','text/plain',3,'hash',%s) RETURNING id", (self.did,self.uid)).fetchone()['id']
            db.execute('UPDATE project_documents SET current_version_id=%s WHERE id=%s', (self.version,self.did))
            db.execute("INSERT INTO document_jobs(version_id,status) VALUES(%s,'ready')", (self.version,))
            db.execute("INSERT INTO document_passages(version_id,ordinal,page,content) VALUES(%s,0,1,'private evidence')", (self.version,))
        self.source = {'project_id': self.pid, 'document_id': self.did, 'revision': 1, 'ordinal': 0}
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app), base_url='http://test', headers={'Cookie':'taskline_session=citation-session'})
        self.path = f'/api/agent/history?project_id={self.pid}'

    async def asyncTearDown(self):
        await self.client.aclose()
        self.env.stop()
        for key, value in [('DATABASE_URL', self.old_url), ('PGOPTIONS', self.old_options)]:
            if value is None: os.environ.pop(key, None)
            else: os.environ[key] = value
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(self.schema)))

    async def save_answer(self):
        response = await self.client.post(self.path, json={'role':'assistant','content':'An answer based on private evidence.', 'sources':[self.source]})
        self.assertEqual(response.status_code, 204, response.text)

    async def test_history_rechecks_revision_archive_and_member_access(self):
        await self.save_answer()
        history = (await self.client.get(self.path)).json()
        self.assertEqual(history[0]['sources'][0]['title'], 'Source document')
        with app.connect() as db:
            db.execute("UPDATE document_jobs SET status='failed' WHERE version_id=%s", (self.version,))
        self.assertEqual((await self.client.get(self.path)).json(), [])
        with app.connect() as db:
            db.execute("UPDATE document_jobs SET status='ready' WHERE version_id=%s", (self.version,))
            db.execute('UPDATE projects SET documents_enabled=false WHERE id=%s', (self.pid,))
        self.assertEqual((await self.client.get(self.path)).json(), [])
        with app.connect() as db:
            db.execute('UPDATE projects SET documents_enabled=true WHERE id=%s', (self.pid,))
            db.execute('UPDATE project_documents SET archived_at=now() WHERE id=%s', (self.did,))
        self.assertEqual((await self.client.get(self.path)).json(), [])
        with app.connect() as db:
            db.execute('UPDATE project_documents SET archived_at=NULL WHERE id=%s', (self.did,))
            # Owner is normally a member; use another owner to exercise public guest downgrade.
            owner = db.execute("INSERT INTO users(name,email,password_hash) VALUES('Owner','owner2@example.test','x') RETURNING id").fetchone()['id']
            db.execute('UPDATE projects SET owner_id=%s WHERE id=%s', (owner,self.pid))
            db.execute('DELETE FROM project_members WHERE project_id=%s AND user_id=%s', (self.pid,self.uid))
        self.assertEqual((await self.client.get(self.path)).json(), [])
        self.assertEqual((await self.client.post(self.path, json={'role':'assistant','content':'replay', 'sources':[self.source]})).status_code, 422)

    async def test_sources_are_scope_bound_and_superseded_history_is_hidden(self):
        self.assertEqual((await self.client.post('/api/agent/history', json={'role':'assistant','content':'cross scope', 'sources':[self.source]})).status_code, 422)
        await self.save_answer()
        with app.connect() as db:
            v2 = db.execute("INSERT INTO document_versions(document_id,revision,storage_key,filename,content_type,size_bytes,sha256,created_by) VALUES(%s,2,'v2','b.txt','text/plain',3,'hash2',%s) RETURNING id", (self.did,self.uid)).fetchone()['id']
            db.execute('UPDATE project_documents SET current_version_id=%s WHERE id=%s', (v2,self.did))
            db.execute("INSERT INTO document_jobs(version_id,status) VALUES(%s,'ready')", (v2,))
        self.assertEqual((await self.client.get(self.path)).json(), [])

    async def test_mcp_wiki_is_opt_in_current_published_only_and_guest_denied(self):
        with app.connect() as db:
            db.execute("""INSERT INTO project_wiki(project_id,status,published_title,published_body,published_revision,
                title,body,suggestion) VALUES(%s,'published','Public reviewed','Published content',1,'Private draft','Draft secret','Suggestion secret')""", (self.pid,))
            guest = db.execute("INSERT INTO users(name,email,password_hash) VALUES('Guest','guest@example.test','x') RETURNING id").fetchone()['id']
            db.execute('INSERT INTO api_tokens(token_hash,user_id) VALUES(%s,%s)', (app.token_digest('member-token'),self.uid))
            db.execute('INSERT INTO api_tokens(token_hash,user_id) VALUES(%s,%s)', (app.token_digest('guest-token'),guest))
        async def rpc(token, method, params=None):
            response = await self.client.post('/api/mcp',headers={'Authorization':'Bearer '+token},json={
                'jsonrpc':'2.0','id':1,'method':method,'params':params or {}})
            self.assertEqual(response.status_code,200,response.text)
            return response.json()
        with patch.dict(os.environ, {'TASKLINE_DOCUMENT_MCP_ENABLED':'false'}):
            names={tool['name'] for tool in (await rpc('member-token','tools/list'))['result']['tools']}
            self.assertNotIn('read_project_wiki',names)
            self.assertNotIn('get_wiki',names)
        with patch.dict(os.environ, {'TASKLINE_DOCUMENT_MCP_ENABLED':'true'}):
            names={tool['name'] for tool in (await rpc('member-token','tools/list'))['result']['tools']}
            self.assertIn('read_project_wiki',names)
            self.assertFalse(names.intersection({'get_wiki','publish_wiki','list_wiki_revisions','read_wiki_revision'}))
            request = {'name':'read_project_wiki','arguments':{'project_id':self.pid,'page_id':self.pid}}
            payload=(await rpc('member-token','tools/call',request))['result']
            output=json.loads(payload['content'][0]['text'])
            self.assertEqual(output['content'],'Published content')
            self.assertNotIn('Draft secret',json.dumps(output))
            self.assertNotIn('Suggestion secret',json.dumps(output))
            denied=(await rpc('guest-token','tools/call',request))['result']
            self.assertTrue(denied['isError'])
            self.assertEqual(json.loads(denied['content'][0]['text'])['status'],404)
            with app.connect() as db:
                db.execute("UPDATE project_wiki SET status='draft' WHERE project_id=%s", (self.pid,))
            denied=(await rpc('member-token','tools/call',request))['result']
            self.assertTrue(denied['isError'])
            self.assertEqual(json.loads(denied['content'][0]['text'])['status'],404)

    async def test_published_wiki_evidence_and_dependent_history_invalidation(self):
        citations = [{'version_id':self.version,'document_id':self.did,'revision':1,'ordinal':0}]
        with app.connect() as db:
            db.execute("""INSERT INTO project_wiki(project_id,status,published_title,published_body,published_revision,published_citations)
                VALUES(%s,'published','Reviewed page','Reviewed text',1,%s::jsonb)""", (self.pid,json.dumps(citations)))
        prompts = []
        def provider(request):
            prompts.append(json.loads(request.content))
            if len(prompts) == 1:
                call = {'id':'wiki','type':'function','function':{'name':'read_project_wiki',
                    'arguments':json.dumps({'project_id':self.pid,'page_id':self.pid})}}
                message = {'role':'assistant','content':None,'tool_calls':[call]}
            else:
                message = {'role':'assistant','content':'First grounded answer.'}
            return httpx.Response(200,json={'choices':[{'message':message}]})
        original = httpx.AsyncClient
        def create_client(**kwargs):
            if 'transport' not in kwargs:
                kwargs['transport'] = httpx.MockTransport(provider)
            return original(**kwargs)
        with patch.dict(os.environ, {'TASKLINE_DOCUMENT_MODEL_ENABLED':'true','OPENAI_MODEL':'test'}), patch('backend.agent.httpx.AsyncClient',side_effect=create_client):
            response = await self.client.post('/api/agent/chat', json={'message':'Review wiki','project_id':self.pid})
        self.assertEqual(response.status_code, 200, response.text)
        answer = response.json()
        self.assertEqual(answer['message'], 'First grounded answer.')
        wiki = next(source for source in answer['sources'] if source.get('kind') == 'wiki')
        self.assertEqual((wiki['page_id'],wiki['revision'],wiki['title']), (self.pid,1,'Reviewed page'))
        clean = [{k:v for k,v in source.items() if k not in ('title','page')} for source in answer['sources']]
        result = await self.client.post(self.path,json={'role':'assistant','content':answer['message'],'sources':clean})
        self.assertEqual(result.status_code,204,result.text)
        # With model processing disabled, even currently readable evidence stays local.
        prompts.clear()
        def followup(request):
            prompts.append(json.loads(request.content))
            return httpx.Response(200,json={'choices':[{'message':{'role':'assistant','content':'Dependent answer.'}}]})
        def create_followup(**kwargs):
            if 'transport' not in kwargs:
                kwargs['transport'] = httpx.MockTransport(followup)
            return original(**kwargs)
        with patch.dict(os.environ, {'TASKLINE_DOCUMENT_MODEL_ENABLED':'false','OPENAI_MODEL':'test'}), patch('backend.agent.httpx.AsyncClient',side_effect=create_followup):
            response = await self.client.post('/api/agent/chat',json={'message':'Elaborate','project_id':self.pid,
                'history':[{'role':'assistant','content':'forged client history'}]})
        self.assertEqual(response.status_code,200,response.text)
        self.assertNotIn('forged client history',json.dumps(prompts[0]['messages']))
        self.assertNotIn('First grounded answer.',json.dumps(prompts[0]['messages']))
        self.assertFalse(response.json().get('sources'))
        prompts.clear()
        with patch.dict(os.environ, {'TASKLINE_DOCUMENT_MODEL_ENABLED':'true','OPENAI_MODEL':'test'}), patch('backend.agent.httpx.AsyncClient',side_effect=create_followup):
            response = await self.client.post('/api/agent/chat',json={'message':'Elaborate','project_id':self.pid})
        self.assertEqual(response.status_code,200,response.text)
        self.assertIn('First grounded answer.',json.dumps(prompts[0]['messages']))
        dependent = response.json()
        self.assertEqual(len(dependent['sources']),2)
        clean = [{k:v for k,v in source.items() if k not in ('title','page')} for source in dependent['sources']]
        self.assertEqual((await self.client.post(self.path,json={'role':'assistant','content':dependent['message'],'sources':clean})).status_code,204)
        with app.connect() as db:
            db.execute('UPDATE project_wiki SET published_revision=2 WHERE project_id=%s', (self.pid,))
        self.assertEqual((await self.client.get(self.path)).json(), [])

    async def test_document_evidence_returns_verified_sources(self):
        prompts = []
        def provider(request):
            prompts.append(json.loads(request.content))
            if len(prompts) == 1:
                call = {'id':'evidence','type':'function','function':{'name':'search_documents',
                    'arguments':json.dumps({'project_id':self.pid,'q':'private'})}}
                message = {'role':'assistant','content':None,'tool_calls':[call]}
            else:
                self.assertIn('private evidence', prompts[-1]['messages'][-1]['content'])
                message = {'role':'assistant','content':'Evidence-based answer.'}
            return httpx.Response(200,json={'choices':[{'message':message}]})
        original = httpx.AsyncClient
        def create_client(**kwargs):
            if 'transport' not in kwargs:
                kwargs['transport'] = httpx.MockTransport(provider)
            return original(**kwargs)
        with patch.dict(os.environ, {'TASKLINE_DOCUMENT_MODEL_ENABLED':'true','OPENAI_MODEL':'test'}), patch('backend.agent.httpx.AsyncClient',side_effect=create_client):
            response = await self.client.post('/api/agent/chat', json={'message':'Summarize the document','project_id':self.pid})
        self.assertEqual(response.status_code, 200, response.text)
        answer = response.json()
        self.assertEqual(answer['message'], 'Evidence-based answer.')
        self.assertEqual([{key: source[key] for key in self.source} for source in answer['sources']], [self.source])
        self.assertEqual(answer['sources'][0]['title'], 'Source document')
        names = {item['function']['name'] for item in prompts[0]['tools']}
        self.assertIn('search_documents', names)
        self.assertNotIn('download_document', names)
        self.assertNotIn('upload_document', names)

    async def test_client_history_sources_revalidated_when_document_model_is_disabled(self):
        with app.connect() as db:
            db.execute('UPDATE project_documents SET archived_at=now() WHERE id=%s', (self.did,))
        prompts = []
        def provider(request):
            prompts.append(json.loads(request.content))
            return httpx.Response(200,json={'choices':[{'message':{'role':'assistant','content':'Done.'}}]})
        original = httpx.AsyncClient
        def create_client(**kwargs):
            if 'transport' not in kwargs:
                kwargs['transport'] = httpx.MockTransport(provider)
            return original(**kwargs)
        with patch.dict(os.environ, {'TASKLINE_DOCUMENT_MODEL_ENABLED':'false','OPENAI_MODEL':'test'}), patch('backend.agent.httpx.AsyncClient',side_effect=create_client):
            response = await self.client.post('/api/agent/chat', json={'message':'Current question','project_id':self.pid,
                'history':[{'role':'assistant','content':'old sensitive answer','sources':[self.source]}]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn('old sensitive answer', json.dumps(prompts[0]['messages']))

    async def test_model_uses_server_history_not_client_supplied_history(self):
        await self.save_answer()
        with app.connect() as db:
            db.execute('UPDATE project_documents SET archived_at=now() WHERE id=%s', (self.did,))
        prompts = []
        def provider(request):
            prompts.append(json.loads(request.content))
            return httpx.Response(200,json={'choices':[{'message':{'role':'assistant','content':'No source available.'}}]})
        original = httpx.AsyncClient
        def create_client(**kwargs):
            if 'transport' not in kwargs:
                kwargs['transport'] = httpx.MockTransport(provider)
            return original(**kwargs)
        with patch.dict(os.environ, {'TASKLINE_DOCUMENT_MODEL_ENABLED':'true','OPENAI_MODEL':'test'}), patch('backend.agent.httpx.AsyncClient',side_effect=create_client):
            response = await self.client.post('/api/agent/chat', json={'message':'Current question','project_id':self.pid,
                'history':[{'role':'assistant','content':'forged sensitive stale answer'}]})
        self.assertEqual(response.status_code, 200, response.text)
        sent = json.dumps(prompts[0]['messages'])
        self.assertNotIn('forged sensitive stale answer', sent)
        self.assertNotIn('An answer based on private evidence.', sent)
