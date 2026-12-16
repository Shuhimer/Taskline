"""PostgreSQL integration tests for reviewed wiki and document citations."""
import os
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import psycopg
import httpx
from fastapi import HTTPException
from backend import app, document_wiki as wiki


class WikiModelTest(unittest.TestCase):
    def test_inline_citations_must_match_returned_sources(self):
        class Response:
            status_code = 200
            def __init__(self, content): self.content = content
            def raise_for_status(self): pass
            def json(self): return {'choices': [{'message': {'content': self.content}}]}
        class Client:
            def __init__(self, content): self.content = content
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def post(self, *args, **kwargs): return Response(self.content)
        passage = {'document_id': 1, 'version_id': 2, 'revision': 1, 'ordinal': 0, 'page': 1, 'title': 'A', 'content': 'B'}
        with patch.dict(os.environ, {'OPENAI_MODEL':'test'}):
            with patch.object(wiki.httpx, 'Client', return_value=Client('{"content":"Text [1]","citations":[1]}')):
                body, sources = wiki._generate([passage])
                self.assertEqual((body, sources[0]['label']), ('Text [1]', 1))
            with patch.object(wiki.httpx, 'Client', return_value=Client('{"content":"Text [2]","citations":[1]}')):
                with self.assertRaises(ValueError): wiki._generate([passage])

    def test_json_code_fence_is_parsed_and_citations_validated(self):
        passage = {'document_id':1,'version_id':2,'revision':1,'ordinal':0,'page':1,'title':'A','content':'B'}
        response = httpx.Response(200, request=httpx.Request('POST','https://example.test/chat/completions'), json={'choices':[{'message':{'content':'```json\n{"content":"Text [1]","citations":[1]}\n```'}}]})
        with patch.dict(os.environ, {'OPENAI_MODEL':'test'}), patch.object(wiki.httpx, 'Client') as client:
            client.return_value.__enter__.return_value.post.return_value=response
            body, sources=wiki._generate([passage])
        self.assertEqual((body,sources[0]['document_id']),('Text [1]',1))

    def test_unsupported_response_format_retries_once_without_it(self):
        passage = {'document_id':1,'version_id':2,'revision':1,'ordinal':0,'page':1,'title':'A','content':'B'}
        request = httpx.Request('POST','https://example.test/chat/completions')
        failure = httpx.Response(400,request=request,json={'error':{'message':'response_format is not supported'}})
        success = httpx.Response(200,request=request,json={'choices':[{'message':{'content':'{"content":"Text [1]","citations":[1]}'}}]})
        with patch.dict(os.environ, {'OPENAI_MODEL':'test'}), patch.object(wiki.httpx, 'Client') as client:
            post=client.return_value.__enter__.return_value.post
            post.side_effect=[failure,success]
            body,sources=wiki._generate([passage])
        self.assertEqual((body,sources[0]['document_id']),('Text [1]',1))
        self.assertEqual(post.call_count,2)
        self.assertEqual(post.call_args_list[0].kwargs['json']['response_format'],{'type':'json_object'})
        self.assertNotIn('response_format',post.call_args_list[1].kwargs['json'])

    def test_server_failure_does_not_trigger_format_fallback(self):
        passage = {'document_id':1,'version_id':2,'revision':1,'ordinal':0,'page':1,'title':'A','content':'B'}
        response=httpx.Response(503,request=httpx.Request('POST','https://example.test/chat/completions'))
        with patch.dict(os.environ, {'OPENAI_MODEL':'test'}), patch.object(wiki.httpx,'Client') as client:
            post=client.return_value.__enter__.return_value.post
            post.return_value=response
            with self.assertRaises(httpx.HTTPStatusError):
                wiki._generate([passage])
            self.assertEqual(post.call_count,1)


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class WikiTest(unittest.TestCase):
    def setUp(self):
        self.schema = 'wiki_test_' + uuid.uuid4().hex
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.env = patch.dict(os.environ, {'DATABASE_URL': self.url, 'PGOPTIONS': '-c search_path='+self.schema,
            'TASKLINE_DOCUMENTS_ENABLED':'true','TASKLINE_WIKI_ENABLED':'true',
            'TASKLINE_DOCUMENT_MODEL_ENABLED':'true','OPENAI_MODEL':'test'})
        with psycopg.connect(self.url, autocommit=True) as db: db.execute(f'CREATE SCHEMA {self.schema}')
        self.env.start()
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            self.ids = [db.execute('INSERT INTO users(name,email,password_hash) VALUES(%s,%s,%s) RETURNING id', (str(i), f'{i}@test.example', 'x')).fetchone()['id'] for i in range(3)]
            self.project = db.execute("INSERT INTO projects(name,owner_id,documents_enabled) VALUES('P',%s,true) RETURNING id", (self.ids[0],)).fetchone()['id']
            for uid, role in zip(self.ids[:2], ('admin','developer')):
                db.execute('INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,%s)', (self.project, uid, role))
            self.doc = db.execute("INSERT INTO project_documents(project_id,title,created_by) VALUES(%s,'Evidence',%s) RETURNING id", (self.project,self.ids[0])).fetchone()['id']
            self.version = db.execute("""INSERT INTO document_versions(document_id,revision,storage_key,filename,content_type,size_bytes,sha256,created_by)
                VALUES(%s,1,'test-key','test.txt','text/plain',4,'hash',%s) RETURNING id""", (self.doc,self.ids[0])).fetchone()['id']
            db.execute('UPDATE project_documents SET current_version_id=%s WHERE id=%s', (self.version,self.doc))
            db.execute("INSERT INTO document_jobs(version_id,status) VALUES(%s,'ready')", (self.version,))
            db.execute("INSERT INTO document_passages(version_id,ordinal,page,content) VALUES(%s,0,1,'Source evidence')", (self.version,))
        self.users = [{'id': uid, 'is_admin': False} for uid in self.ids]
        self.routes = {r.path+':'+next(iter(r.methods)):r.endpoint for r in wiki.router_for(app).routes}

    def tearDown(self):
        self.env.stop()
        with psycopg.connect(self.url, autocommit=True) as db: db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def call(self, path, method, **kwargs):
        return self.routes['/api/projects/{project_id}/wiki'+path+':'+method](self.project, **kwargs)

    def test_review_publish_and_preserve_existing_publication(self):
        admin, member, outsider = self.users
        self.call('', 'PATCH', data=wiki.WikiEdit(title='Title',body='Original',expected_version=0), user=admin)
        self.call('/publish', 'POST', data=wiki.WikiVersion(expected_version=1), user=admin)
        self.call('', 'PATCH', data=wiki.WikiEdit(title='Draft',body='Unreviewed',expected_version=1), user=admin)
        page = self.call('', 'GET', user=member)['page']
        self.assertEqual((page['title'],page['body']), ('Title','Original'))
        with self.assertRaises(HTTPException): self.call('/publish','POST',data=wiki.WikiVersion(expected_version=1),user=admin)
        with self.assertRaises(HTTPException): self.call('', 'GET', user=outsider)
        with self.assertRaises(HTTPException): self.call('', 'PATCH',data=wiki.WikiEdit(title='x',body='x',expected_version=2),user=member)

    def test_overview_entry_and_reset_preserve_history_and_block_stale_changes(self):
        admin, member, _ = self.users
        self.call('', 'PATCH', data=wiki.WikiEdit(title='Title', body='Original', expected_version=0), user=admin)
        with app.connect() as db:
            self.assertEqual(wiki.overview_entry(db, self.project, 'admin')['state'], 'draft')
            self.assertIsNone(wiki.overview_entry(db, self.project, 'developer'))
        self.call('/publish', 'POST', data=wiki.WikiVersion(expected_version=1), user=admin)
        self.call('/regenerate', 'POST', user=admin)
        data = wiki.WikiReset(expected_version=1, expected_suggestion_version=0,
                              expected_published_revision=1, expected_generation=1)
        with self.assertRaises(HTTPException) as denied:
            self.call('/reset', 'POST', data=data, user=member)
        self.assertEqual(denied.exception.status_code, 403)
        with self.assertRaises(HTTPException) as stale:
            self.call('/reset', 'POST', data=data.model_copy(update={'expected_generation': None}), user=admin)
        self.assertEqual(stale.exception.status_code, 409)
        with app.connect() as db:
            self.assertEqual(wiki.overview_entry(db, self.project, 'developer')['title'], 'Title')
            self.assertIsNone(wiki.overview_entry(db, self.project, 'requester'))

        def reset_during_generation(passages, overview_language):
            self.call('/reset', 'POST', data=data, user=admin)
            return 'Discard me', []

        with patch.object(wiki, '_generate', side_effect=reset_during_generation):
            self.assertTrue(wiki.process_one())
        page = self.call('', 'GET', user=admin)['page']
        for field in ('body', 'suggestion', 'published_body', 'generation_status'):
            self.assertIsNone(page[field])
        self.assertIsNone(self.call('', 'GET', user=member)['page'])
        with app.connect() as db:
            self.assertIsNone(wiki.overview_entry(db, self.project, 'admin'))
            self.assertEqual(db.execute('SELECT count(*) AS n FROM project_documents').fetchone()['n'], 1)
        self.assertEqual(self.call('/revisions/{revision}', 'GET', revision=1, user=admin)['body'], 'Original')
        self.call('', 'PATCH', data=wiki.WikiEdit(title='New', body='New', expected_version=page['edit_version']), user=admin)
        self.call('/publish', 'POST', data=wiki.WikiVersion(expected_version=page['edit_version']+1), user=admin)
        self.assertEqual(self.call('', 'GET', user=admin)['page']['published_revision'], 2)

    def test_first_generation_and_manual_retries_preserve_live_claim(self):
        admin = self.users[0]
        self.call('/regenerate', 'POST', user=admin)
        page = self.call('', 'GET', user=admin)['page']
        self.assertFalse(page['stale'])
        self.assertIsNone(page['body'])
        self.assertEqual(page['generation_status'], 'queued')
        self.call('/regenerate', 'POST', user=admin)
        with app.connect() as db:
            job = db.execute("""UPDATE project_wiki_jobs SET status='running',attempt=1,
                locked_at=now(),claim_token='worker' WHERE project_id=%s RETURNING *""", (self.project,)).fetchone()
            self.assertEqual(job['generation'], 1)
        self.call('/regenerate', 'POST', user=admin)
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT * FROM project_wiki_jobs WHERE project_id=%s',
                                        (self.project,)).fetchone(), job)
            wiki.enqueue_document(db, self.project, self.doc, 2)
            updated = db.execute('SELECT * FROM project_wiki_jobs WHERE project_id=%s', (self.project,)).fetchone()
            self.assertEqual((updated['generation'], updated['status'], updated['claim_token']), (2, 'queued', None))

    def test_request_language_reaches_model_and_survives_duplicate_clicks(self):
        response = httpx.Response(200, request=httpx.Request('POST', 'https://example.test/'),
                                  json={'choices': [{'message': {'content': '{"content":"Text [1]","citations":[1]}'}}]})
        for header, expected, heading in [('ko-KR,en;q=0.8', 'Korean', '개요'),
                                          ('en;q=0.5,ja-JP', 'Japanese', '概要'),
                                          ('fr-FR', 'English', 'Overview')]:
            with self.subTest(header=header), patch.object(wiki.httpx, 'Client') as client:
                post = client.return_value.__enter__.return_value.post
                post.return_value = response
                self.call('/regenerate', 'POST', user=self.users[0], accept_language=header)
                self.call('/regenerate', 'POST', user=self.users[0], accept_language='en')
                self.assertTrue(wiki.process_one())
                prompt = post.call_args.kwargs['json']['messages'][0]['content']
                self.assertIn('in ' + expected, prompt)
                self.assertIn(heading, prompt)
                self.assertEqual(self.call('', 'GET', user=self.users[0])['page']['generation_status'], 'done')

    def test_api_fallback_respects_worker_grace_and_claim(self):
        self.call('/regenerate', 'POST', user=self.users[0])
        self.assertFalse(wiki.process_one(grace_seconds=8))
        with app.connect() as db:
            db.execute("UPDATE project_wiki_jobs SET updated_at=now()-interval '31 seconds' WHERE project_id=%s",
                       (self.project,))
        self.assertTrue(self.call('', 'GET', user=self.users[0])['page']['generation_delayed'])

        def generate(passages, overview_language):
            self.assertFalse(wiki.process_one())
            return 'Generated [1]', [dict(document_id=self.doc, version_id=self.version, revision=1,
                                         ordinal=0, page=1, label=1)]

        with patch.object(wiki, '_generate', side_effect=generate) as model:
            self.assertTrue(wiki.process_one(grace_seconds=8))
            self.assertFalse(wiki.process_one())
            model.assert_called_once()
        self.assertEqual(self.call('', 'GET', user=self.users[0])['page']['generation_status'], 'done')

    def test_no_eligible_sources_explained_without_model_call(self):
        with app.connect() as db:
            db.execute("UPDATE project_documents SET access_level='admin' WHERE id=%s", (self.doc,))
        self.call('/regenerate', 'POST', user=self.users[0])
        with patch.object(wiki, '_generate') as model:
            self.assertTrue(wiki.process_one())
            model.assert_not_called()
        page = self.call('', 'GET', user=self.users[0])['page']
        self.assertEqual((page['generation_status'], page['generation_error']), ('failed', 'no_sources'))

    def test_generation_preserves_edits_and_citations_become_stale(self):
        admin = self.users[0]
        self.call('', 'PATCH', data=wiki.WikiEdit(title='Mine',body='Manual',expected_version=0), user=admin)
        with app.connect() as db: wiki.enqueue_document(db,self.project,self.doc,1)
        citation = {'label':1,'document_id':self.doc,'version_id':self.version,'revision':1,'ordinal':0,'page':1}
        with patch.object(wiki,'_generate',return_value=('Generated [1]',[citation])):
            self.assertTrue(wiki.process_one())
        page = self.call('', 'GET',user=admin)['page']
        self.assertEqual((page['body'],page['suggestion']), ('Manual','Generated [1]'))
        with self.assertRaises(HTTPException):
            self.call('/apply-suggestion','POST',data=wiki.WikiApply(expected_version=1,expected_suggestion_version=0),user=admin)
        self.call('/apply-suggestion','POST',data=wiki.WikiApply(expected_version=1,expected_suggestion_version=page['suggestion_version']),user=admin)
        self.call('/publish','POST',data=wiki.WikiVersion(expected_version=2),user=admin)
        published = self.call('/published/{page_id}', 'GET', page_id=self.project, user=self.users[1])
        self.assertEqual((published['revision'], published['content']), (1, 'Generated [1]'))
        self.assertEqual(published['sources'], [{'project_id':self.project,'document_id':self.doc,'revision':1,'ordinal':0,'label':1}])
        with app.connect() as db: db.execute('UPDATE project_documents SET archived_at=now() WHERE id=%s',(self.doc,))
        self.assertIsNone(self.call('', 'GET',user=self.users[1])['page'])
        self.assertTrue(self.call('', 'GET',user=admin)['page']['published_stale'])
        with self.assertRaises(HTTPException): self.call('/published/{page_id}', 'GET',page_id=self.project,user=self.users[1])
        with self.assertRaises(HTTPException): self.call('/publish','POST',data=wiki.WikiVersion(expected_version=2),user=admin)

    def test_disabled_never_queues_or_calls_model(self):
        with patch.dict(os.environ, {'TASKLINE_DOCUMENT_MODEL_ENABLED':'false'}):
            with app.connect() as db: wiki.enqueue_document(db,self.project,self.doc,1)
            with patch.object(wiki,'_generate') as model:
                self.assertFalse(wiki.process_one())
                model.assert_not_called()

    def test_project_disabled_during_generation_discards_result(self):
        with app.connect() as db: wiki.enqueue_document(db,self.project,self.doc,1)
        def generate(passages, overview_language):
            with app.connect() as db:
                db.execute('UPDATE projects SET documents_enabled=false WHERE id=%s', (self.project,))
            return ('Generated [1]', [{'label':1,'document_id':self.doc,'version_id':self.version,'revision':1,'ordinal':0,'page':1}])
        with patch.object(wiki, '_generate', side_effect=generate):
            self.assertTrue(wiki.process_one())
        with app.connect() as db:
            self.assertIsNone(db.execute('SELECT suggestion FROM project_wiki WHERE project_id=%s', (self.project,)).fetchone()['suggestion'])
            self.assertEqual(db.execute('SELECT status FROM project_wiki_jobs WHERE project_id=%s', (self.project,)).fetchone()['status'], 'failed')

    def test_transient_provider_failures_are_durably_delayed_and_bounded(self):
        with app.connect() as db:
            wiki.enqueue_document(db,self.project,self.doc,1)
        with patch.object(wiki.httpx, 'Client') as client:
            post=client.return_value.__enter__.return_value.post
            post.side_effect=httpx.ConnectError('temporarily unavailable')
            for attempt in (1,2,3):
                self.assertTrue(wiki.process_one())
                with app.connect() as db:
                    job=db.execute("""SELECT status,attempt,claim_token,locked_at,
                        extract(epoch from (updated_at-now())) AS remaining FROM project_wiki_jobs WHERE project_id=%s""", (self.project,)).fetchone()
                page = self.call('', 'GET', user=self.users[0])['page']
                self.assertEqual((page['generation_attempt'], page['generation_error']), (attempt, 'model_connection'))
                self.assertEqual(job['attempt'],attempt)
                self.assertEqual(job['status'],'failed' if attempt==3 else 'queued')
                self.assertIsNone(job['claim_token'])
                self.assertIsNone(job['locked_at'])
                if attempt<3:
                    self.assertGreater(float(job['remaining']), 2**attempt-1)
                    self.assertLessEqual(float(job['remaining']), 2**attempt)
                    self.assertFalse(wiki.process_one())
                    with app.connect() as db:
                        db.execute("UPDATE project_wiki_jobs SET updated_at=now()-interval '1 second' WHERE project_id=%s",(self.project,))
            self.assertFalse(wiki.process_one())
            self.assertEqual(post.call_count,3)

    def test_expired_third_claim_is_failed_without_provider_call(self):
        with app.connect() as db:
            wiki.enqueue_document(db,self.project,self.doc,1)
            db.execute("""UPDATE project_wiki_jobs SET status='running',attempt=3,claim_token='expired',
                locked_at=now()-interval '16 minutes' WHERE project_id=%s""",(self.project,))
        with patch.object(wiki.httpx,'Client') as client:
            wiki.process_one()
            client.assert_not_called()
        with app.connect() as db:
            job=db.execute('SELECT status,attempt,claim_token FROM project_wiki_jobs WHERE project_id=%s',(self.project,)).fetchone()
        self.assertEqual(job['status'],'failed')
        self.assertEqual(job['attempt'],3)
        self.assertIsNone(job['claim_token'])

    def test_successful_retry_and_new_enqueue_resets_attempts(self):
        citation={'label':1,'document_id':self.doc,'version_id':self.version,'revision':1,'ordinal':0,'page':1}
        with app.connect() as db:
            wiki.enqueue_document(db,self.project,self.doc,1)
        with patch.object(wiki,'_generate',side_effect=[httpx.ConnectError('offline'),('Recovered [1]',[citation])]):
            self.assertTrue(wiki.process_one())
            self.assertFalse(wiki.process_one())
            with app.connect() as db:
                db.execute("UPDATE project_wiki_jobs SET updated_at=now()-interval '1 second' WHERE project_id=%s",(self.project,))
            self.assertTrue(wiki.process_one())
        with app.connect() as db:
            job=db.execute('SELECT status,attempt FROM project_wiki_jobs WHERE project_id=%s',(self.project,)).fetchone()
            self.assertEqual((job['status'],job['attempt']),('done',2))
            self.assertEqual(db.execute('SELECT suggestion FROM project_wiki WHERE project_id=%s',(self.project,)).fetchone()['suggestion'],'Recovered [1]')
            wiki.enqueue_document(db,self.project,self.doc,1)
            job=db.execute('SELECT status,attempt FROM project_wiki_jobs WHERE project_id=%s',(self.project,)).fetchone()
            self.assertEqual((job['status'],job['attempt']),('queued',0))

    def test_sources_sampled_fairly_in_recent_document_order(self):
        # Thirty documents with three passages each: first take one per document,
        # then only the six most recently updated may contribute a second.
        with app.connect() as db:
            db.execute("UPDATE project_documents SET updated_at=now()-interval '30 minutes' WHERE id=%s", (self.doc,))
            document_ids = [self.doc]
            for n in range(1, 30):
                doc = db.execute("""INSERT INTO project_documents(project_id,title,created_by,updated_at)
                    VALUES(%s,%s,%s,now()-(%s * interval '1 minute')) RETURNING id""",
                    (self.project, f'Document {n}', self.ids[0], 30-n)).fetchone()['id']
                version = db.execute("""INSERT INTO document_versions(document_id,revision,storage_key,filename,content_type,size_bytes,sha256,created_by)
                    VALUES(%s,1,%s,'other.txt','text/plain',4,'hash',%s) RETURNING id""", (doc,f'key-{n}',self.ids[0])).fetchone()['id']
                db.execute('UPDATE project_documents SET current_version_id=%s WHERE id=%s', (version,doc))
                db.execute("INSERT INTO document_jobs(version_id,status) VALUES(%s,'ready')", (version,))
                for ordinal in range(3):
                    db.execute("INSERT INTO document_passages(version_id,ordinal,content) VALUES(%s,%s,'Passage')", (version,ordinal))
                document_ids.append(doc)
            for ordinal in (1,2):
                db.execute("INSERT INTO document_passages(version_id,ordinal,content) VALUES(%s,%s,'Passage')", (self.version,ordinal))
            wiki.enqueue_document(db,self.project,self.doc,1)
        seen = []
        def generate(passages, overview_language):
            seen.extend(passages)
            source = passages[0]
            citation = {'label':1, **{k:source[k] for k in ('document_id','version_id','revision','ordinal','page')}}
            return ('Overview [1]', [citation])
        with patch.object(wiki,'_generate',side_effect=generate):
            self.assertTrue(wiki.process_one())
        self.assertEqual(len(seen),36)
        self.assertEqual([p['document_id'] for p in seen[:30]], list(reversed(document_ids)))
        self.assertEqual([p['document_id'] for p in seen[30:]], list(reversed(document_ids))[:6])
        from collections import Counter
        self.assertTrue(all(count <= 2 for count in Counter(p['document_id'] for p in seen).values()))

    def test_revision_history_is_immutable_manager_only_and_source_checked(self):
        admin, member, _ = self.users
        self.call('', 'PATCH',data=wiki.WikiEdit(title='First',body='Original',expected_version=0),user=admin)
        self.call('/publish','POST',data=wiki.WikiVersion(expected_version=1),user=admin)
        self.call('', 'PATCH',data=wiki.WikiEdit(title='Second',body='Updated',expected_version=1),user=admin)
        self.call('/publish','POST',data=wiki.WikiVersion(expected_version=2),user=admin)
        history = self.call('/revisions','GET',user=admin)['items']
        self.assertEqual([item['revision'] for item in history], [2,1])
        snapshot = self.call('/revisions/{revision}','GET',revision=1,user=admin)
        self.assertEqual((snapshot['title'],snapshot['body']), ('First','Original'))
        with self.assertRaises(HTTPException): self.call('/revisions','GET',user=member)
        citation = [{'label':1,'document_id':self.doc,'version_id':self.version,'revision':1,'ordinal':0,'page':1}]
        with app.connect() as db:
            from psycopg.types.json import Jsonb
            db.execute('UPDATE project_wiki SET citations=%s WHERE project_id=%s', (Jsonb(citation),self.project))
        self.call('/publish','POST',data=wiki.WikiVersion(expected_version=2),user=admin)
        with app.connect() as db: db.execute('UPDATE project_documents SET archived_at=now() WHERE id=%s',(self.doc,))
        history = self.call('/revisions','GET',user=admin)['items']
        self.assertEqual((history[0]['revision'],history[0]['available'],history[0]['title']), (3,False,None))
        with self.assertRaises(HTTPException): self.call('/revisions/{revision}','GET',revision=3,user=admin)
        self.assertEqual(self.call('/revisions/{revision}','GET',revision=1,user=admin)['body'], 'Original')

    def test_snapshot_failure_rolls_back_publication(self):
        admin = self.users[0]
        self.call('', 'PATCH',data=wiki.WikiEdit(title='Page',body='Text',expected_version=0),user=admin)
        with app.connect() as db:
            db.execute("""CREATE FUNCTION fail_wiki_snapshot() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN RAISE EXCEPTION 'simulated failure'; END $$""")
            db.execute('CREATE TRIGGER fail_wiki_snapshot BEFORE INSERT ON wiki_revisions FOR EACH ROW EXECUTE FUNCTION fail_wiki_snapshot()')
        with self.assertRaises(psycopg.Error): self.call('/publish','POST',data=wiki.WikiVersion(expected_version=1),user=admin)
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT status,published_revision FROM project_wiki WHERE project_id=%s',(self.project,)).fetchone(), {'status':'draft','published_revision':0})
            self.assertEqual(db.execute('SELECT count(*) AS n FROM wiki_revisions').fetchone()['n'],0)

    def test_generation_excludes_admin_sources_and_publishes_for_developers(self):
        admin, member, _ = self.users
        with app.connect() as db:
            secret = db.execute("INSERT INTO project_documents(project_id,title,created_by,access_level) VALUES(%s,'Secret',%s,'admin') RETURNING id", (self.project,self.ids[0])).fetchone()['id']
            version = db.execute("""INSERT INTO document_versions(document_id,revision,storage_key,filename,content_type,size_bytes,sha256,created_by)
                VALUES(%s,1,'secret-key','secret.txt','text/plain',4,'hash',%s) RETURNING id""", (secret,self.ids[0])).fetchone()['id']
            db.execute('UPDATE project_documents SET current_version_id=%s WHERE id=%s', (version,secret))
            db.execute("INSERT INTO document_jobs(version_id,status) VALUES(%s,'ready')", (version,))
            db.execute("INSERT INTO document_passages(version_id,ordinal,content) VALUES(%s,0,'Secret input')", (version,))
            wiki.enqueue_document(db,self.project,secret,1)
        citation = {'label':1,'document_id':self.doc,'version_id':self.version,'revision':1,'ordinal':0,'page':1}
        with patch.object(wiki,'_generate',return_value=('Generated [1]',[citation])) as generate:
            self.assertTrue(wiki.process_one())
        self.assertEqual({row['document_id'] for row in generate.call_args.args[0]}, {self.doc})
        page = self.call('', 'GET',user=admin)['page']
        self.assertEqual({d['document_id'] for d in page['suggestion_dependencies']}, {self.doc})
        self.call('/apply-suggestion','POST',data=wiki.WikiApply(expected_version=0,expected_suggestion_version=page['suggestion_version']),user=admin)
        self.call('/publish','POST',data=wiki.WikiVersion(expected_version=1),user=admin)
        self.assertEqual(self.call('', 'GET',user=member)['page']['body'], 'Generated [1]')
        self.assertEqual(self.call('/published/{page_id}','GET',page_id=self.project,user=member)['content'], 'Generated [1]')

    def test_legacy_restricted_dependencies_warn_and_prevent_publication(self):
        from psycopg.types.json import Jsonb
        admin, member, _ = self.users
        with app.connect() as db:
            db.execute("UPDATE project_documents SET access_level='admin' WHERE id=%s", (self.doc,))
            dep = [{'document_id':self.doc,'version_id':self.version,'revision':1,'ordinal':0,'page':1}]
            db.execute("""INSERT INTO project_wiki(project_id,title,body,edit_version,draft_dependencies,citations)
                VALUES(%s,'Legacy','Sensitive content',1,%s,'[]')""", (self.project,Jsonb(dep)))
        page = self.call('', 'GET',user=admin)['page']
        self.assertTrue(page['audience_warning'])
        with self.assertRaises(HTTPException) as error:
            self.call('/publish','POST',data=wiki.WikiVersion(expected_version=1),user=admin)
        self.assertEqual(error.exception.status_code,409)
        self.assertEqual(error.exception.detail,'The overview depends on administrator-only documents.')
        # A safe new draft must still warn about a previously published copy.
        with app.connect() as db:
            db.execute("""UPDATE project_wiki SET status='published',published_title='Legacy',published_body='Sensitive content',
                published_revision=1,published_dependencies=%s,published_citations='[]',title='Replacement',body='Safe replacement',draft_dependencies='[]',citations='[]'
                WHERE project_id=%s""", (Jsonb(dep),self.project))
        self.assertTrue(self.call('', 'GET',user=admin)['page']['audience_warning'])
        self.assertIsNone(self.call('', 'GET',user=member)['page'])
        self.call('/publish','POST',data=wiki.WikiVersion(expected_version=1),user=admin)
        self.assertFalse(self.call('', 'GET',user=admin)['page']['audience_warning'])
        self.assertEqual(self.call('', 'GET',user=member)['page']['body'], 'Safe replacement')

    def test_malformed_source_ids_fail_closed_and_empty_sources_are_safe(self):
        source = {'document_id':self.doc,'version_id':self.version,'revision':1,'ordinal':0,'page':1}
        with app.connect() as db:
            self.assertFalse(wiki.source_stale(db,self.project,[],'developer'))
            self.assertFalse(wiki.source_stale(db,self.project,[source],'developer'))
            for field in ('document_id','version_id','revision','ordinal'):
                for value in ('1', True, -1, 2**63):
                    with self.subTest(field=field,value=value):
                        self.assertTrue(wiki.source_stale(db,self.project,[dict(source, **{field:value})],'developer'))

    def test_uncited_restricted_input_protects_generated_wiki_everywhere(self):
        admin, member, _ = self.users
        with app.connect() as db:
            secret = db.execute("INSERT INTO project_documents(project_id,title,created_by,access_level) VALUES(%s,'Secret',%s,'developer') RETURNING id", (self.project,self.ids[0])).fetchone()['id']
            version = db.execute("""INSERT INTO document_versions(document_id,revision,storage_key,filename,content_type,size_bytes,sha256,created_by)
                VALUES(%s,1,'secret-key','secret.txt','text/plain',4,'hash',%s) RETURNING id""", (secret,self.ids[0])).fetchone()['id']
            db.execute('UPDATE project_documents SET current_version_id=%s WHERE id=%s', (version,secret))
            db.execute("INSERT INTO document_jobs(version_id,status) VALUES(%s,'ready')", (version,))
            db.execute("INSERT INTO document_passages(version_id,ordinal,content) VALUES(%s,0,'Secret input')", (version,))
            wiki.enqueue_document(db,self.project,secret,1)
        citation = {'label':1,'document_id':self.doc,'version_id':self.version,'revision':1,'ordinal':0,'page':1}
        with patch.object(wiki,'_generate',return_value=('Derived from both [1]',[citation])): wiki.process_one()
        page = self.call('', 'GET',user=admin)['page']
        self.assertEqual(len(page['suggestion_dependencies']),2)
        self.call('/apply-suggestion','POST',data=wiki.WikiApply(expected_version=0,expected_suggestion_version=page['suggestion_version']),user=admin)
        self.call('', 'PATCH',data=wiki.WikiEdit(title='Edited',body='Reviewed derived content [1]',expected_version=1),user=admin)
        self.call('/publish','POST',data=wiki.WikiVersion(expected_version=2),user=admin)
        with app.connect() as db:
            db.execute("UPDATE project_documents SET access_level='admin' WHERE id=%s", (secret,))
        self.assertIsNone(self.call('', 'GET',user=member)['page'])
        with self.assertRaises(HTTPException): self.call('/published/{page_id}','GET',page_id=self.project,user=member)
        with self.assertRaises(HTTPException): self.call('/revisions/{revision}','GET',revision=1,user=member)
        with app.connect() as db:
            db.execute("UPDATE project_documents SET access_level='developer' WHERE id=%s", (secret,))
            db.execute('UPDATE projects SET public_intake=true WHERE id=%s', (self.project,))
        self.assertEqual(self.call('', 'GET',user=member)['page']['body'], 'Reviewed derived content [1]')
        with self.assertRaises(HTTPException): self.call('', 'GET',user=self.users[2])
        sources = self.call('/published/{page_id}','GET',page_id=self.project,user=member)['sources']
        self.assertEqual({item['document_id'] for item in sources}, {self.doc})
        with app.connect() as db:
            db.execute("UPDATE project_documents SET access_level='admin' WHERE id=%s", (secret,))
        self.assertIsNone(self.call('', 'GET',user=member)['page'])
        # The secret is still readable to the manager, but no longer an input to
        # the new suggestion; retaining its old title would drop its protection.
        self.call('', 'PATCH',data=wiki.WikiEdit(title='Sensitive old title',body='Old [1]',expected_version=2),user=admin)
        with app.connect() as db:
            db.execute("UPDATE document_jobs SET status='failed' WHERE version_id=%s", (version,))
        self.call('/regenerate','POST',user=admin)
        with patch.object(wiki,'_generate',return_value=('New public [1]',[citation])): wiki.process_one()
        page = self.call('', 'GET',user=admin)['page']
        self.assertEqual({d['document_id'] for d in page['suggestion_dependencies']}, {self.doc})
        self.call('/apply-suggestion','POST',data=wiki.WikiApply(expected_version=3,expected_suggestion_version=page['suggestion_version']),user=admin)
        self.call('/publish','POST',data=wiki.WikiVersion(expected_version=4),user=admin)
        page = self.call('', 'GET',user=member)['page']
        self.assertEqual((page['title'],page['body']), ('Project overview','New public [1]'))

    def test_legacy_unknown_dependencies_fail_closed(self):
        admin, member, _ = self.users
        with app.connect() as db:
            db.execute("""INSERT INTO project_wiki(project_id,title,body,status,published_title,published_body,published_revision)
                VALUES(%s,'Old','Old draft','published','Old','Old published',1)""", (self.project,))
            db.execute("INSERT INTO wiki_revisions(project_id,revision,title,body,citations) VALUES(%s,1,'Old','Old published','[]')", (self.project,))
        page = self.call('', 'GET',user=admin)['page']
        self.assertIsNone(page['body'])
        self.assertIsNone(page['published_body'])
        self.assertIsNone(self.call('', 'GET',user=member)['page'])
        self.assertFalse(self.call('/revisions','GET',user=admin)['items'][0]['available'])
        with self.assertRaises(HTTPException): self.call('/revisions/{revision}','GET',revision=1,user=admin)
        self.call('/regenerate','POST',user=admin)
        citation = {'label':1,'document_id':self.doc,'version_id':self.version,'revision':1,'ordinal':0,'page':1}
        with patch.object(wiki,'_generate',return_value=('Fresh [1]',[citation])): wiki.process_one()
        page = self.call('', 'GET',user=admin)['page']
        self.call('/apply-suggestion','POST',data=wiki.WikiApply(expected_version=0,expected_suggestion_version=page['suggestion_version']),user=admin)
        page = self.call('', 'GET',user=admin)['page']
        self.assertEqual((page['title'],page['body']), ('Project overview','Fresh [1]'))
