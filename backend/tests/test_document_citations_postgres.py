"""PostgreSQL integration tests for authorization-aware document history."""
import json
import os
import tempfile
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

    async def test_unindexed_metadata_history_is_not_passage_evidence_and_follows_access(self):
        with app.connect() as db:
            db.execute("UPDATE document_jobs SET status='pending' WHERE version_id=%s", (self.version,))
        source = {'kind': 'document_metadata', 'project_id': self.pid, 'document_id': self.did, 'revision': 1}
        for evidence, expected in [(self.source, 422), (source, 204)]:
            response = await self.client.post(self.path, json={'role':'assistant', 'content':'Status',
                                                               'sources':[evidence]})
            self.assertEqual(response.status_code, expected)
        history = (await self.client.get(self.path)).json()
        self.assertEqual(history[0]['sources'][0]['title'], 'Source document')
        with app.connect() as db:
            db.execute('UPDATE project_documents SET archived_at=now() WHERE id=%s', (self.did,))
        self.assertEqual((await self.client.get(self.path)).json(), [])

    async def test_history_rechecks_revision_archive_and_member_access(self):
        await self.save_answer()
        history = (await self.client.get(self.path)).json()
        self.assertEqual(history[0]['sources'][0]['title'], 'Source document')
        with app.connect() as db:
            db.execute("UPDATE document_jobs SET status='failed' WHERE version_id=%s", (self.version,))
        self.assertEqual((await self.client.get(self.path)).json(), [])
        with app.connect() as db:
            db.execute("UPDATE document_jobs SET status='ready' WHERE version_id=%s", (self.version,))
            db.execute('DELETE FROM document_passages WHERE version_id=%s AND ordinal=0', (self.version,))
        self.assertEqual((await self.client.get(self.path)).json(), [])
        with app.connect() as db:
            db.execute("INSERT INTO document_passages(version_id,ordinal,page,content) VALUES(%s,0,1,'private evidence')", (self.version,))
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

    async def test_sources_are_scope_bound_and_superseded_history_is_retained_for_members(self):
        self.assertEqual((await self.client.post('/api/agent/history', json={'role':'assistant','content':'cross scope', 'sources':[self.source]})).status_code, 422)
        await self.save_answer()
        with app.connect() as db:
            v2 = db.execute("INSERT INTO document_versions(document_id,revision,storage_key,filename,content_type,size_bytes,sha256,created_by) VALUES(%s,2,'v2','b.txt','text/plain',3,'hash2',%s) RETURNING id", (self.did,self.uid)).fetchone()['id']
            db.execute('UPDATE project_documents SET current_version_id=%s WHERE id=%s', (v2,self.did))
            db.execute("INSERT INTO document_jobs(version_id,status) VALUES(%s,'ready')", (v2,))
        source=(await self.client.get(self.path)).json()[0]['sources'][0]
        self.assertTrue(source['superseded'])
        self.assertEqual(source['revision'],1)

    async def test_retained_history_guest_restriction_and_real_upload_pruning(self):
        await self.save_answer()
        base=f'/api/projects/{self.pid}/documents/{self.did}'
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'TASKLINE_DOCUMENT_STORAGE':'filesystem','TASKLINE_DOCUMENT_DIR':directory}):
            current=self.version
            for revision in (2,3):
                response=await self.client.post(base+'/versions',data={'request_key':f'revision-{revision}',
                    'expected_current_version':str(current)},files={'file':('source.txt',f'version {revision}'.encode(),'text/plain')})
                self.assertEqual(response.status_code,201,response.text)
                current=response.json()['current_version_id']
                with app.connect() as db:
                    db.execute("UPDATE document_jobs SET status='ready' WHERE version_id=%s",(current,))
                    db.execute('INSERT INTO document_passages(version_id,ordinal,page,content) VALUES(%s,0,1,%s)',(current,f'evidence {revision}'))
            old=(await self.client.get(self.path)).json()[0]['sources'][0]
            self.assertEqual((old['revision'],old['superseded']),(1,True))
            self.assertEqual((await self.client.get(base+'/passages',params={'revision':1})).status_code,200)
            new_source={**self.source,'revision':3}
            response=await self.client.post(self.path,json={'role':'assistant','content':'Current answer','sources':[new_source]})
            self.assertEqual(response.status_code,204,response.text)
            self.assertFalse((await self.client.get(self.path)).json()[-1]['sources'][0]['superseded'])
            with app.connect() as db:
                owner=db.execute("INSERT INTO users(name,email,password_hash) VALUES('Owner','new-owner@example.test','x') RETURNING id").fetchone()['id']
                db.execute('UPDATE projects SET owner_id=%s WHERE id=%s',(owner,self.pid))
                db.execute('DELETE FROM project_members WHERE project_id=%s AND user_id=%s',(self.pid,self.uid))
                db.execute("UPDATE project_documents SET access_level='everyone' WHERE id=%s",(self.did,))
            guest_history=(await self.client.get(self.path)).json()
            self.assertEqual([row['content'] for row in guest_history],['Current answer'])
            self.assertFalse(guest_history[0]['sources'][0]['superseded'])
            self.assertEqual((await self.client.get(base+'/passages',params={'revision':1})).status_code,404)
            with app.connect() as db:
                db.execute('UPDATE projects SET owner_id=%s WHERE id=%s',(self.uid,self.pid))
                db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,'developer')",(self.pid,self.uid))
            response=await self.client.post(base+'/versions',data={'request_key':'revision-4',
                'expected_current_version':str(current)},files={'file':('source.txt',b'version 4','text/plain')})
            self.assertEqual(response.status_code,201,response.text)
            self.assertEqual((await self.client.get(base+'/passages',params={'revision':1})).status_code,404)
            history=(await self.client.get(self.path)).json()
            self.assertEqual([row['content'] for row in history],['Current answer'])
            self.assertTrue(history[0]['sources'][0]['superseded'])

    async def test_mcp_wiki_is_opt_in_current_published_only_and_guest_denied(self):
        with app.connect() as db:
            db.execute("""INSERT INTO project_wiki(project_id,status,published_title,published_body,published_revision,
                title,body,suggestion,published_dependencies) VALUES(%s,'published','Public reviewed','Published content',1,'Private draft','Draft secret','Suggestion secret','[]'::jsonb)""", (self.pid,))
            guest = db.execute("INSERT INTO users(name,email,password_hash) VALUES('Guest','guest@example.test','x') RETURNING id").fetchone()['id']
            db.execute('INSERT INTO api_tokens(token_hash,user_id) VALUES(%s,%s)', (app.token_digest('member-token'),self.uid))
            db.execute('INSERT INTO api_tokens(token_hash,user_id) VALUES(%s,%s)', (app.token_digest('guest-token'),guest))
        async def rpc(token, method, params=None):
            response = await self.client.post('/api/mcp',headers={'Authorization':'Bearer '+token},json={
                'jsonrpc':'2.0','id':1,'method':method,'params':params or {}})
            self.assertEqual(response.status_code,200,response.text)
            return response.json()
        with app.connect() as db:
            db.execute("UPDATE service_settings SET document_mcp_enabled=false")
        names={tool['name'] for tool in (await rpc('member-token','tools/list'))['result']['tools']}
        self.assertNotIn('read_project_wiki',names)
        self.assertNotIn('get_wiki',names)
        with app.connect() as db:
            db.execute("UPDATE service_settings SET document_mcp_enabled=true")
            db.execute("UPDATE projects SET document_mcp_enabled=true WHERE id=%s", (self.pid,))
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
            db.execute("""INSERT INTO project_wiki(project_id,status,published_title,published_body,published_revision,published_citations,published_dependencies)
                VALUES(%s,'published','Reviewed page','Reviewed text',1,%s::jsonb,%s::jsonb)""", (self.pid,json.dumps(citations),json.dumps(citations)))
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
        clean = [{k:v for k,v in source.items() if k not in ('title','page','superseded')} for source in answer['sources']]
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
        self.assertEqual(dependent['sources'], [wiki])
        clean = [{k:v for k,v in source.items() if k not in ('title','page','superseded')} for source in dependent['sources']]
        self.assertEqual((await self.client.post(self.path,json={'role':'assistant','content':dependent['message'],'sources':clean})).status_code,204)
        with app.connect() as db:
            db.execute('UPDATE project_wiki SET published_dependencies=NULL WHERE project_id=%s', (self.pid,))
        self.assertEqual((await self.client.get(self.path)).json(), [])
        with app.connect() as db:
            db.execute('UPDATE project_wiki SET published_revision=2,published_dependencies=%s::jsonb WHERE project_id=%s', (json.dumps(citations),self.pid))
        self.assertEqual((await self.client.get(self.path)).json(), [])

    async def test_overview_history_remains_hidden_when_dependency_is_superseded(self):
        citations=[{'version_id':self.version,'document_id':self.did,'revision':1,'ordinal':0}]
        with app.connect() as db:
            db.execute("""INSERT INTO project_wiki(project_id,status,published_title,published_body,published_revision,published_citations,published_dependencies)
                VALUES(%s,'published','Reviewed page','Reviewed text',1,%s::jsonb,%s::jsonb)""",(self.pid,json.dumps(citations),json.dumps(citations)))
        wiki_source={'kind':'wiki','project_id':self.pid,'page_id':self.pid,'revision':1}
        self.assertEqual((await self.client.post(self.path,json={'role':'assistant','content':'Overview answer','sources':[wiki_source]})).status_code,204)
        with app.connect() as db:
            newer=db.execute("""INSERT INTO document_versions(document_id,revision,storage_key,filename,content_type,size_bytes,sha256,created_by)
                VALUES(%s,2,'v2','b.txt','text/plain',3,'hash2',%s) RETURNING id""",(self.did,self.uid)).fetchone()['id']
            db.execute('UPDATE project_documents SET current_version_id=%s WHERE id=%s',(newer,self.did))
        self.assertEqual((await self.client.get(self.path)).json(),[])
        self.assertEqual((await self.client.post(self.path,json={'role':'assistant','content':'Replay overview','sources':[wiki_source]})).status_code,422)

    async def test_live_agent_historical_passage_has_superseded_source(self):
        with app.connect() as db:
            newer=db.execute("""INSERT INTO document_versions(document_id,revision,storage_key,filename,content_type,size_bytes,sha256,created_by)
                VALUES(%s,2,'v2','b.txt','text/plain',3,'hash2',%s) RETURNING id""",(self.did,self.uid)).fetchone()['id']
            db.execute('UPDATE project_documents SET current_version_id=%s WHERE id=%s',(newer,self.did))
        prompts=[]
        def provider(request):
            prompts.append(json.loads(request.content))
            if len(prompts)==1:
                call={'id':'old','type':'function','function':{'name':'read_document_passages',
                    'arguments':json.dumps({'project_id':self.pid,'document_id':self.did,'revision':1})}}
                message={'role':'assistant','content':None,'tool_calls':[call]}
            else:
                self.assertIn('private evidence',prompts[-1]['messages'][-1]['content'])
                message={'role':'assistant','content':'Earlier evidence.'}
            return httpx.Response(200,json={'choices':[{'message':message}]})
        original=httpx.AsyncClient
        def create_client(**kwargs):
            if 'transport' not in kwargs: kwargs['transport']=httpx.MockTransport(provider)
            return original(**kwargs)
        with patch.dict(os.environ, {'TASKLINE_DOCUMENT_MODEL_ENABLED':'true','OPENAI_MODEL':'test'}), patch('backend.agent.httpx.AsyncClient',side_effect=create_client):
            response=await self.client.post('/api/agent/chat',json={'message':'Read revision one','project_id':self.pid})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['message'],'Earlier evidence.')
        self.assertTrue(response.json()['sources'][0]['superseded'])

    async def test_new_wiki_page_agent_discovery_and_screen_context(self):
        with app.connect() as db:
            page = db.execute("""INSERT INTO wiki_pages(project_id,author_id,draft_title,draft_body,published_revision,
                published_title,published_body,published_visibility) VALUES(%s,%s,'Secret draft','Draft only secret',1,
                'Published title','Published factual text','everyone') RETURNING id""", (self.pid,self.uid)).fetchone()['id']
            db.execute("INSERT INTO wiki_pages(project_id,author_id,draft_title,draft_body) VALUES(%s,%s,'Unpublished','Hidden draft')", (self.pid,self.uid))
        prompts=[]
        def provider(request):
            prompts.append(json.loads(request.content))
            if len(prompts) == 1:
                name,args='list_published_wiki_pages',{'project_id':self.pid}
            elif len(prompts) == 2:
                contents=prompts[-1]['messages'][-1]['content']
                self.assertIn('Published title',contents)
                self.assertNotIn('Hidden draft',contents)
                name,args='read_wiki_page',{'project_id':self.pid,'page_id':page}
            elif len(prompts)==3:
                self.assertIn('Published factual text',prompts[-1]['messages'][-1]['content'])
                return httpx.Response(200,json={'choices':[{'message':{'role':'assistant','content':'Published summary.'}}]})
            else:
                raise AssertionError('unexpected provider call')
            call={'id':str(len(prompts)),'type':'function','function':{'name':name,'arguments':json.dumps(args)}}
            return httpx.Response(200,json={'choices':[{'message':{'role':'assistant','content':None,'tool_calls':[call]}}]})
        original=httpx.AsyncClient
        def create_client(**kwargs):
            if 'transport' not in kwargs: kwargs['transport']=httpx.MockTransport(provider)
            return original(**kwargs)
        with patch.dict(os.environ, {'TASKLINE_DOCUMENT_MODEL_ENABLED':'true','OPENAI_MODEL':'test'}), patch('backend.agent.httpx.AsyncClient',side_effect=create_client):
            response=await self.client.post('/api/agent/chat',json={'message':'Summarize page','project_id':self.pid,
                'screen':{'view':'documents','wiki_page_id':page,'wiki_page_revision':1}})
        self.assertEqual(response.status_code,200,response.text)
        result=response.json()
        self.assertEqual(result['message'],'Published summary.')
        self.assertEqual([(source['kind'],source['page_id'],source['revision']) for source in result['sources']],[('wiki_page',page,1)])
        self.assertNotIn('Secret draft',json.dumps(prompts))
        self.assertNotIn('Draft only secret',json.dumps(prompts))
        sources=[{k:v for k,v in x.items() if k not in ('title','page','superseded')} for x in result['sources']]
        self.assertEqual((await self.client.post(self.path,json={'role':'assistant','content':result['message'],'sources':sources})).status_code,204)
        with app.connect() as db:
            db.execute('UPDATE wiki_pages SET published_revision=2 WHERE id=%s',(page,))
        self.assertEqual((await self.client.get(self.path)).json(),[])
        with patch.dict(os.environ, {'TASKLINE_DOCUMENT_MODEL_ENABLED':'true','OPENAI_MODEL':'test'}):
            stale=await self.client.post('/api/agent/chat',json={'message':'Summarize page','project_id':self.pid,
                'screen':{'view':'documents','wiki_page_id':page,'wiki_page_revision':1}})
        self.assertEqual(stale.status_code,404)

    async def test_new_wiki_mcp_discovery_enforces_visibility(self):
        with app.connect() as db:
            owner=db.execute("INSERT INTO users(name,email,password_hash) VALUES('Owner','wiki-discovery-owner@example.test','x') RETURNING id").fetchone()['id']
            db.execute('UPDATE projects SET owner_id=%s WHERE id=%s',(owner,self.pid))
            db.execute('DELETE FROM project_members WHERE project_id=%s AND user_id=%s',(self.pid,self.uid))
            public=db.execute("""INSERT INTO wiki_pages(project_id,author_id,draft_title,draft_body,published_revision,published_title,published_body,published_visibility)
                VALUES(%s,%s,'Private draft','private draft body',1,'Everyone page','Visible published','everyone') RETURNING id""",(self.pid,owner)).fetchone()['id']
            private=db.execute("""INSERT INTO wiki_pages(project_id,author_id,draft_title,draft_body,published_revision,published_title,published_body,published_visibility)
                VALUES(%s,%s,'Draft','secret',1,'Members page','Members secret','members') RETURNING id""",(self.pid,owner)).fetchone()['id']
            db.execute('INSERT INTO api_tokens(user_id,token_hash) VALUES(%s,%s)',(self.uid,app.token_digest('wiki-guest-token')))
        async def rpc(method,params=None):
            response=await self.client.post('/api/mcp',headers={'Authorization':'Bearer wiki-guest-token'},json={'jsonrpc':'2.0','id':1,'method':method,'params':params or {}})
            self.assertEqual(response.status_code,200,response.text)
            return response.json()
        with app.connect() as db:
            db.execute("UPDATE service_settings SET document_mcp_enabled=true")
            db.execute("UPDATE projects SET document_mcp_enabled=true WHERE id=%s", (self.pid,))
        names={x['name'] for x in (await rpc('tools/list'))['result']['tools']}
        self.assertTrue({'list_published_wiki_pages','read_wiki_page'}.issubset(names))
        self.assertNotIn('get_wiki_page',names)
        listed=(await rpc('tools/call',{'name':'list_published_wiki_pages','arguments':{'project_id':self.pid}}))['result']
        items=json.loads(listed['content'][0]['text'])['items']
        self.assertEqual([row['id'] for row in items],[public])
        detail=(await rpc('tools/call',{'name':'read_wiki_page','arguments':{'project_id':self.pid,'page_id':public}}))['result']
        self.assertEqual(json.loads(detail['content'][0]['text'])['content'],'Visible published')
        denied=(await rpc('tools/call',{'name':'read_wiki_page','arguments':{'project_id':self.pid,'page_id':private}}))['result']
        self.assertTrue(denied['isError'])
        self.assertEqual(json.loads(denied['content'][0]['text'])['status'],404)

    async def test_new_wiki_page_sources_revalidate_live_visibility_and_revision(self):
        with app.connect() as db:
            page = db.execute("""INSERT INTO wiki_pages(project_id,author_id,draft_title,draft_body,published_revision,
                published_title,published_body,published_visibility) VALUES(%s,%s,'Draft','draft secret',1,
                'Published title','Published text','admin') RETURNING id""", (self.pid,self.uid)).fetchone()['id']
        source={'kind':'wiki_page','project_id':self.pid,'page_id':page,'revision':1}
        response=await self.client.post(self.path,json={'role':'assistant','content':'Wiki-based answer.','sources':[source]})
        self.assertEqual(response.status_code,204,response.text)
        self.assertEqual((await self.client.get(self.path)).json()[0]['sources'][0]['title'],'Published title')
        with app.connect() as db:
            owner=db.execute("INSERT INTO users(name,email,password_hash) VALUES('Owner','wiki-page-owner@example.test','x') RETURNING id").fetchone()['id']
            db.execute('UPDATE projects SET owner_id=%s WHERE id=%s',(owner,self.pid))
        self.assertEqual((await self.client.get(self.path)).json(), [])  # admin -> developer
        with app.connect() as db:
            db.execute("UPDATE wiki_pages SET published_visibility='members' WHERE id=%s",(page,))
        self.assertEqual(len((await self.client.get(self.path)).json()),1)
        with app.connect() as db:
            db.execute('DELETE FROM project_members WHERE project_id=%s AND user_id=%s',(self.pid,self.uid))
        self.assertEqual((await self.client.get(self.path)).json(), [])  # developer -> guest
        with app.connect() as db:
            db.execute("UPDATE wiki_pages SET published_visibility='everyone' WHERE id=%s",(page,))
        self.assertEqual(len((await self.client.get(self.path)).json()),1)
        with app.connect() as db:
            db.execute('UPDATE wiki_pages SET published_revision=2 WHERE id=%s',(page,))
        self.assertEqual((await self.client.get(self.path)).json(), [])
        self.assertEqual((await self.client.post(self.path,json={'role':'assistant','content':'replay','sources':[source]})).status_code,422)

    async def test_guest_history_visibility_and_legacy_pinned_share(self):
        await self.save_answer()
        with app.connect() as db:
            owner = db.execute("INSERT INTO users(name,email,password_hash) VALUES('Owner','visibility-owner@example.test','x') RETURNING id").fetchone()['id']
            db.execute('UPDATE projects SET owner_id=%s WHERE id=%s', (owner,self.pid))
            db.execute('DELETE FROM project_members WHERE project_id=%s AND user_id=%s', (self.pid,self.uid))
            db.execute("UPDATE project_documents SET access_level='everyone' WHERE id=%s", (self.did,))
        self.assertEqual(len((await self.client.get(self.path)).json()), 1)
        with app.connect() as db:
            db.execute("UPDATE project_documents SET access_level='developer',shared_version_id=current_version_id WHERE id=%s", (self.did,))
        self.assertEqual(len((await self.client.get(self.path)).json()), 1)
        with app.connect() as db:
            db.execute('UPDATE project_documents SET shared_version_id=NULL WHERE id=%s', (self.did,))
        self.assertEqual((await self.client.get(self.path)).json(), [])
        with app.connect() as db:
            db.execute("UPDATE project_documents SET access_level='admin' WHERE id=%s", (self.did,))
            db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,'developer')", (self.pid,self.uid))
        self.assertEqual((await self.client.get(self.path)).json(), [])

    async def test_guest_can_ground_everyone_document_not_wiki(self):
        with app.connect() as db:
            owner = db.execute("INSERT INTO users(name,email,password_hash) VALUES('Owner','guest-owner@example.test','x') RETURNING id").fetchone()['id']
            db.execute('UPDATE projects SET owner_id=%s WHERE id=%s', (owner,self.pid))
            db.execute('DELETE FROM project_members WHERE project_id=%s AND user_id=%s', (self.pid,self.uid))
            db.execute("UPDATE project_documents SET access_level='everyone' WHERE id=%s", (self.did,))
        prompts = []
        def provider(request):
            prompts.append(json.loads(request.content))
            if len(prompts) == 1:
                call = {'id':'evidence','type':'function','function':{'name':'search_documents',
                    'arguments':json.dumps({'project_id':self.pid,'q':'private'})}}
                msg={'role':'assistant','content':None,'tool_calls':[call]}
            else:
                msg={'role':'assistant','content':'Grounded response.'}
            return httpx.Response(200,json={'choices':[{'message':msg}]})
        original = httpx.AsyncClient
        def create_client(**kwargs):
            if 'transport' not in kwargs: kwargs['transport'] = httpx.MockTransport(provider)
            return original(**kwargs)
        with patch.dict(os.environ, {'TASKLINE_DOCUMENT_MODEL_ENABLED':'true','OPENAI_MODEL':'test'}), patch('backend.agent.httpx.AsyncClient',side_effect=create_client):
            result = await self.client.post('/api/agent/chat',json={'message':'Summarize','project_id':self.pid})
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.json()['message'],'Grounded response.')
        self.assertEqual(result.json()['sources'][0]['document_id'],self.did)
        names={entry['function']['name'] for entry in prompts[0]['tools']}
        self.assertIn('search_documents', names)
        self.assertNotIn('read_project_wiki', names)

    async def test_guest_mcp_honors_live_visibility_and_pinned_share(self):
        with app.connect() as db:
            owner = db.execute("INSERT INTO users(name,email,password_hash) VALUES('Owner','mcp-guest-owner@example.test','x') RETURNING id").fetchone()['id']
            db.execute('UPDATE projects SET owner_id=%s WHERE id=%s', (owner,self.pid))
            db.execute('DELETE FROM project_members WHERE project_id=%s AND user_id=%s', (self.pid,self.uid))
            db.execute("UPDATE project_documents SET access_level='everyone' WHERE id=%s", (self.did,))
            db.execute('INSERT INTO api_tokens(user_id,token_hash) VALUES(%s,%s)', (self.uid,app.token_digest('guest-evidence-token')))
        async def call(name, arguments):
            response=await self.client.post('/api/mcp',headers={'Authorization':'Bearer guest-evidence-token'},json={
                'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':name,'arguments':arguments}})
            self.assertEqual(response.status_code,200,response.text)
            payload=response.json()['result']
            return payload.get('isError',False),json.loads(payload['content'][0]['text'])
        with app.connect() as db:
            db.execute("UPDATE service_settings SET document_mcp_enabled=true")
            db.execute("UPDATE projects SET document_mcp_enabled=true WHERE id=%s", (self.pid,))
        args={'project_id':self.pid,'document_id':self.did}
        error, output=await call('read_document_passages',args)
        self.assertFalse(error);self.assertEqual(output['passages'][0]['content'],'private evidence')
        with app.connect() as db:
            db.execute("UPDATE project_documents SET access_level='developer',shared_version_id=NULL WHERE id=%s", (self.did,))
        error, output=await call('read_document_passages',args)
        self.assertTrue(error);self.assertEqual(output['status'],404)
        with app.connect() as db:
            db.execute('UPDATE project_documents SET shared_version_id=current_version_id WHERE id=%s', (self.did,))
        error, output=await call('read_document_passages',args)
        self.assertFalse(error);self.assertEqual(output['passages'][0]['content'],'private evidence')
        error, output=await call('read_project_wiki',{'project_id':self.pid,'page_id':self.pid})
        self.assertTrue(error);self.assertEqual(output['status'],404)

    async def test_downgrade_after_retrieval_blocks_sending_evidence_to_model(self):
        with app.connect() as db:
            owner = db.execute("INSERT INTO users(name,email,password_hash) VALUES('Owner','before-model-owner@example.test','x') RETURNING id").fetchone()['id']
            db.execute('UPDATE projects SET owner_id=%s WHERE id=%s', (owner,self.pid))
        prompts=[]
        def provider(request):
            prompts.append(json.loads(request.content))
            call={'id':'evidence','type':'function','function':{'name':'search_documents',
                'arguments':json.dumps({'project_id':self.pid,'q':'private'})}}
            return httpx.Response(200,json={'choices':[{'message':{'role':'assistant','content':None,'tool_calls':[call]}}]})
        original=httpx.AsyncClient
        def create_client(**kwargs):
            if 'transport' not in kwargs: kwargs['transport']=httpx.MockTransport(provider)
            return original(**kwargs)
        from backend import agent
        validate=agent.valid_sources
        changed=False
        def revoke_before_validation(db,user_id,project_id,sources):
            nonlocal changed
            if sources and not changed:
                changed=True
                with app.connect() as other:
                    other.execute('DELETE FROM project_members WHERE project_id=%s AND user_id=%s', (self.pid,self.uid))
            return validate(db,user_id,project_id,sources)
        with patch.dict(os.environ, {'TASKLINE_DOCUMENT_MODEL_ENABLED':'true','OPENAI_MODEL':'test'}), patch('backend.agent.httpx.AsyncClient',side_effect=create_client), patch('backend.agent.valid_sources',side_effect=revoke_before_validation):
            result=await self.client.post('/api/agent/chat',json={'message':'Summarize','project_id':self.pid})
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(len(prompts),1)
        self.assertNotIn('private evidence',json.dumps(prompts[0]))
        self.assertNotIn('sources',result.json())
        self.assertIn('no longer available',result.json()['message'])

    async def test_downgrade_during_model_call_stops_followup_tool(self):
        with app.connect() as db:
            owner = db.execute("INSERT INTO users(name,email,password_hash) VALUES('Owner','downgrade-owner@example.test','x') RETURNING id").fetchone()['id']
            db.execute('UPDATE projects SET owner_id=%s WHERE id=%s', (owner,self.pid))
            task = db.execute("INSERT INTO tasks(project_id,title,sort_position) VALUES(%s,'Task',1) RETURNING id", (self.pid,)).fetchone()['id']
        prompts=[]
        def provider(request):
            prompts.append(json.loads(request.content))
            if len(prompts)==1:
                name,args='search_documents',{'project_id':self.pid,'q':'private'}
            else:
                self.assertIn('private evidence',prompts[-1]['messages'][-1]['content'])
                with app.connect() as db:
                    db.execute('DELETE FROM project_members WHERE project_id=%s AND user_id=%s', (self.pid,self.uid))
                name,args='add_comment',{'project_id':self.pid,'task_id':task,'body':{'body':'Should not be posted'}}
            call={'id':str(len(prompts)),'type':'function','function':{'name':name,'arguments':json.dumps(args)}}
            return httpx.Response(200,json={'choices':[{'message':{'role':'assistant','content':None,'tool_calls':[call]}}]})
        original=httpx.AsyncClient
        def create_client(**kwargs):
            if 'transport' not in kwargs: kwargs['transport']=httpx.MockTransport(provider)
            return original(**kwargs)
        with patch.dict(os.environ, {'TASKLINE_DOCUMENT_MODEL_ENABLED':'true','OPENAI_MODEL':'test'}), patch('backend.agent.httpx.AsyncClient',side_effect=create_client):
            result=await self.client.post('/api/agent/chat',json={'message':'Summarize and comment','project_id':self.pid,'apply_changes':True})
        self.assertEqual(result.status_code,200,result.text)
        self.assertNotIn('sources',result.json())
        self.assertIn('no longer available',result.json()['message'])
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM task_comments WHERE task_id=%s', (task,)).fetchone()['n'], 0)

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

    async def test_keyed_chat_reauthorizes_stored_evidence_and_binds_screen(self):
        payload = {'message': 'Summarize', 'project_id': self.pid, 'request_key': 'document-retry',
                   'screen': {'view': 'documents', 'document_id': self.did}}
        result = {'message': 'Private answer', 'sources': [{**self.source, 'title': 'Old', 'page': 1, 'superseded': False}]}
        with patch.object(app.agent, 'run_chat', return_value=result) as model:
            async def send(**changes):
                return await self.client.post('/api/agent/chat', json={**payload, **changes})
            self.assertEqual((await send()).status_code, 200)
            rows = (await self.client.get(self.path)).json()
            self.assertEqual(rows[-1]['sources'][0]['title'], 'Source document')
            self.assertEqual((await send()).json()['sources'], rows[-1]['sources'])
            self.assertEqual((await send(apply_changes=True)).status_code, 409)
            self.assertEqual((await send(screen={'view': 'wbs'})).status_code, 409)
            with app.connect() as db:
                db.execute('UPDATE project_documents SET archived_at=now() WHERE id=%s', (self.did,))
            blocked = await send()
            self.assertEqual(blocked.status_code, 409)
            self.assertNotIn('Private answer', blocked.text)
            self.assertEqual(model.call_count, 1)
