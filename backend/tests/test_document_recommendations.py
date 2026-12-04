"""Real PostgreSQL recommendation-worker tests with a mocked model endpoint."""
import os
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import httpx
import psycopg

from backend import app, document_recommendations as recommender


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class DocumentRecommendationTest(unittest.TestCase):
    def setUp(self):
        self.schema='recommend_test_'+uuid.uuid4().hex
        self.url=os.environ['TASKLINE_TEST_DATABASE_URL']
        keys=('DATABASE_URL','PGOPTIONS','TASKLINE_DOCUMENTS_ENABLED','TASKLINE_DOCUMENT_MODEL_ENABLED','OPENAI_MODEL','OPENAI_BASE_URL','OPENAI_API_KEY')
        self.original={k:os.environ.get(k) for k in keys}
        with psycopg.connect(self.url,autocommit=True) as db:
            db.execute(f'CREATE SCHEMA {self.schema}')
        os.environ.update(DATABASE_URL=self.url,PGOPTIONS=f'-c search_path={self.schema}',TASKLINE_DOCUMENTS_ENABLED='true',TASKLINE_DOCUMENT_MODEL_ENABLED='true',OPENAI_MODEL='fake-model',OPENAI_BASE_URL='https://model.example/v1',OPENAI_API_KEY='fake-key')
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            self.user=db.execute("INSERT INTO users(name,email,password_hash) VALUES('Owner','owner@example.test','x') RETURNING id").fetchone()['id']
            self.project=db.execute("INSERT INTO projects(name,owner_id,documents_enabled) VALUES('P',%s,true) RETURNING id",(self.user,)).fetchone()['id']
            self.document=db.execute("INSERT INTO project_documents(project_id,title,created_by,access_level) VALUES(%s,'Doc',%s,'developer') RETURNING id",(self.project,self.user)).fetchone()['id']
            self.version=self.add_version(db,1)
            db.execute('UPDATE project_documents SET current_version_id=%s WHERE id=%s',(self.version,self.document))

    def add_version(self,db,revision,status='ready'):
        version=db.execute("""INSERT INTO document_versions(document_id,revision,storage_key,filename,content_type,size_bytes,sha256,created_by)
            VALUES(%s,%s,%s,'spec.txt','text/plain',4,%s,%s) RETURNING id""",(self.document,revision,'object-'+uuid.uuid4().hex,'0'*64,self.user)).fetchone()['id']
        db.execute('INSERT INTO document_jobs(version_id,status) VALUES(%s,%s)',(version,status))
        db.execute("INSERT INTO document_passages(version_id,ordinal,content) VALUES(%s,0,'public release overview')",(version,))
        return version

    def tearDown(self):
        for key,value in self.original.items():
            if value is None: os.environ.pop(key,None)
            else: os.environ[key]=value
        with psycopg.connect(self.url,autocommit=True) as db:
            db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    @staticmethod
    def reply(content):
        return httpx.Response(200,request=httpx.Request('POST','https://model.example/v1/chat/completions'),json={'choices':[{'message':{'content':content}}]})

    def state(self):
        with app.connect() as db:
            return db.execute('SELECT access_level,recommended_access_level,current_version_id FROM project_documents WHERE id=%s',(self.document,)).fetchone()

    def test_disabled_modes_never_call_model_or_claim_job(self):
        for key,value in [('TASKLINE_DOCUMENTS_ENABLED','false'),('TASKLINE_DOCUMENT_MODEL_ENABLED','false'),('OPENAI_MODEL','')]:
            with self.subTest(key=key), patch.dict(os.environ,{key:value}), patch.object(recommender.httpx,'post') as post:
                self.assertFalse(recommender.process_one())
                post.assert_not_called()
        with app.connect() as db:
            self.assertIsNone(db.execute('SELECT recommend_after FROM document_versions WHERE id=%s',(self.version,)).fetchone()['recommend_after'])
            db.execute('UPDATE projects SET documents_enabled=false WHERE id=%s',(self.project,))
        with patch.object(recommender.httpx,'post') as post:
            self.assertFalse(recommender.process_one())
            post.assert_not_called()

    def test_success_is_advisory_only_and_stays_bounded(self):
        with app.connect() as db:
            for index in range(1,30):
                db.execute('INSERT INTO document_passages(version_id,ordinal,content) VALUES(%s,%s,%s)',(self.version,index,'x'*1800))
        with patch.object(recommender.httpx,'post',return_value=self.reply(' everyone ')) as post:
            self.assertTrue(recommender.process_one())
        state=self.state()
        self.assertEqual(state['recommended_access_level'],'everyone')
        self.assertEqual(state['access_level'],'developer')
        payload=post.call_args.kwargs['json']
        self.assertEqual(payload['model'],'fake-model')
        self.assertLessEqual(len(payload['messages'][1]['content']),8*1200+14)
        self.assertIn('untrusted document data',payload['messages'][0]['content'])
        with patch.object(recommender.httpx,'post') as post:
            self.assertFalse(recommender.process_one())
            post.assert_not_called()

    def test_malformed_response_waits_for_retry_then_succeeds(self):
        with patch.object(recommender.httpx,'post',return_value=self.reply('developer or admin')) as post, self.assertLogs(recommender.log,level='WARNING'):
            self.assertTrue(recommender.process_one())
        self.assertIsNone(self.state()['recommended_access_level'])
        with patch.object(recommender.httpx,'post') as post:
            self.assertFalse(recommender.process_one())
            post.assert_not_called()
        with app.connect() as db:
            db.execute("UPDATE document_versions SET recommend_after=now()-interval '1 second' WHERE id=%s",(self.version,))
        with patch.object(recommender.httpx,'post',return_value=self.reply('admin')):
            self.assertTrue(recommender.process_one())
        self.assertEqual(self.state()['recommended_access_level'],'admin')
        self.assertEqual(self.state()['access_level'],'developer')

    def test_replacing_current_version_during_model_call_discards_stale_result(self):
        def replace(*args,**kwargs):
            with app.connect() as db:
                new=self.add_version(db,2)
                db.execute('UPDATE project_documents SET current_version_id=%s WHERE id=%s',(new,self.document))
            return self.reply('everyone')
        with patch.object(recommender.httpx,'post',side_effect=replace):
            self.assertTrue(recommender.process_one())
        self.assertIsNone(self.state()['recommended_access_level'])
        with patch.object(recommender.httpx,'post',return_value=self.reply('admin')):
            self.assertTrue(recommender.process_one())
        self.assertEqual(self.state()['recommended_access_level'],'admin')
        self.assertEqual(self.state()['access_level'],'developer')

    def test_backfills_existing_ready_documents_and_skips_unready(self):
        with app.connect() as db:
            another=db.execute("INSERT INTO project_documents(project_id,title,created_by) VALUES(%s,'Second',%s) RETURNING id",(self.project,self.user)).fetchone()['id']
            original=self.document;self.document=another
            version=self.add_version(db,1,status='pending')
            db.execute('UPDATE project_documents SET current_version_id=%s WHERE id=%s',(version,another))
            self.document=original
        with patch.object(recommender.httpx,'post',return_value=self.reply('admin')) as post:
            self.assertTrue(recommender.process_one())
            self.assertFalse(recommender.process_one())
            self.assertEqual(post.call_count,1)
        with app.connect() as db:
            self.assertIsNone(db.execute('SELECT recommended_access_level FROM project_documents WHERE id=%s',(another,)).fetchone()['recommended_access_level'])
            db.execute("UPDATE document_jobs SET status='ready' WHERE version_id=%s",(version,))
        with patch.object(recommender.httpx,'post',return_value=self.reply('developer')):
            self.assertTrue(recommender.process_one())
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT recommended_access_level FROM project_documents WHERE id=%s',(another,)).fetchone()['recommended_access_level'],'developer')

    def test_model_disabled_during_request_discards_response(self):
        def disable(*args,**kwargs):
            os.environ['TASKLINE_DOCUMENT_MODEL_ENABLED']='false'
            return self.reply('everyone')
        with patch.object(recommender.httpx,'post',side_effect=disable):
            self.assertTrue(recommender.process_one())
        self.assertIsNone(self.state()['recommended_access_level'])
        self.assertEqual(self.state()['access_level'],'developer')

    def test_model_timeout_is_deferred_and_retryable(self):
        with patch.object(recommender.httpx,'post',side_effect=httpx.TimeoutException('test timeout')), self.assertLogs(recommender.log,level='WARNING'):
            self.assertTrue(recommender.process_one())
        self.assertIsNone(self.state()['recommended_access_level'])
        with patch.object(recommender.httpx,'post') as post:
            self.assertFalse(recommender.process_one())
            post.assert_not_called()
        with app.connect() as db:
            db.execute("UPDATE document_versions SET recommend_after=now()-interval '1 second' WHERE id=%s",(self.version,))
        with patch.object(recommender.httpx,'post',return_value=self.reply('developer')):
            self.assertTrue(recommender.process_one())
        self.assertEqual(self.state()['recommended_access_level'],'developer')
