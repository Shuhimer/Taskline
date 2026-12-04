"""PostgreSQL integration for versioned, project-scoped document storage."""
import os
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import psycopg
from fastapi.testclient import TestClient

from backend import app, documents


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class DocumentTest(unittest.TestCase):
    def setUp(self):
        self.schema = 'docs_test_' + uuid.uuid4().hex
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.original = {k: os.environ.get(k) for k in ('DATABASE_URL','PGOPTIONS','TASKLINE_DOCUMENTS_ENABLED')}
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'CREATE SCHEMA {self.schema}')
        os.environ.update(DATABASE_URL=self.url,PGOPTIONS=f'-c search_path={self.schema}',TASKLINE_DOCUMENTS_ENABLED='true')
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            self.uid=db.execute("INSERT INTO users(name,email,password_hash) VALUES('Owner','owner@example.test','x') RETURNING id").fetchone()['id']
            self.dev=db.execute("INSERT INTO users(name,email,password_hash) VALUES('Developer','dev@example.test','x') RETURNING id").fetchone()['id']
            self.guest=db.execute("INSERT INTO users(name,email,password_hash) VALUES('Guest','guest@example.test','x') RETURNING id").fetchone()['id']
            self.project=db.execute("INSERT INTO projects(name,owner_id,public_intake) VALUES('Project',%s,true) RETURNING id",(self.uid,)).fetchone()['id']
            self.other=db.execute("INSERT INTO projects(name,owner_id) VALUES('Other',%s) RETURNING id",(self.uid,)).fetchone()['id']
            db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,'admin'),(%s,%s,'developer'),(%s,%s,'admin')",(self.project,self.uid,self.project,self.dev,self.other,self.uid))
        self.task=app.create_task(self.project,app.TaskInput(title='Task'),{'id':self.uid,'is_admin':False})['id']
        self.actor={'id':self.dev,'is_admin':False}
        app.app.dependency_overrides[app.current_user]=lambda:self.actor
        self.client=TestClient(app.app)
        self.base=f'/api/projects/{self.project}/documents'
        self.objects={}
        self.patches=[patch('backend.document_storage.put',side_effect=lambda key,data:self.objects.__setitem__(key,data)),
                      patch('backend.document_storage.get',side_effect=lambda key:self.objects[key]),
                      patch('backend.document_storage.delete',side_effect=lambda key:self.objects.pop(key,None))]
        for item in self.patches: item.start()

    def tearDown(self):
        for item in self.patches: item.stop()
        app.app.dependency_overrides.pop(app.current_user,None)
        for key,val in self.original.items():
            if val is None: os.environ.pop(key,None)
            else: os.environ[key]=val
        with psycopg.connect(self.url,autocommit=True) as db: db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def upload(self,key='one',contents=b'Version one',task_id=None):
        data={'request_key':key,'title':'Spec'}
        if task_id is not None: data['task_id']=str(task_id)
        return self.client.post(self.base,data=data,files={'file':('spec.txt',contents,'text/plain')})

    def test_upload_version_permission_transfer_and_archive(self):
        created=self.upload(task_id=self.task)
        self.assertEqual(created.status_code,201,created.text)
        doc=created.json();docid=doc['id'];v1=doc['current_version_id']
        self.assertEqual(doc['task_ids'],[self.task]);self.assertEqual(doc['versions'][0]['processing_status'],'pending')
        with app.connect() as db:
            db.execute("UPDATE document_jobs SET status='failed',error='no_text' WHERE version_id=%s",(v1,))
        self.assertEqual(self.client.get(f'{self.base}/{docid}').json()['processing_error'],'no_text')
        self.assertNotIn('storage_key',str(doc))
        self.assertEqual(self.upload(task_id=self.task).json()['id'],docid)
        self.assertEqual(self.upload(task_id=self.task,contents=b'different').status_code,409)
        download=f'{self.base}/{docid}/versions/{v1}/download'
        self.assertEqual(self.client.get(download).content,b'Version one')
        data={'request_key':'revision','expected_current_version':str(v1)}
        replaced=self.client.post(f'{self.base}/{docid}/versions',data=data,files={'file':('spec.txt',b'Version two','text/plain')})
        self.assertEqual(replaced.status_code,201,replaced.text)
        v2=replaced.json()['current_version_id'];self.assertNotEqual(v1,v2)
        self.assertEqual(self.client.post(f'{self.base}/{docid}/versions',data=data,files={'file':('spec.txt',b'Version two','text/plain')}).json()['current_version_id'],v2)
        self.assertEqual(self.client.get(download).content,b'Version one')
        self.assertEqual(self.client.post(f'{self.base}/{docid}/versions',data={'request_key':'stale','expected_current_version':str(v1)},files={'file':('spec.txt',b'stale','text/plain')}).status_code,409)
        listing=self.client.get(self.base,params={'task_id':self.task}).json()
        self.assertEqual(len(listing['documents']),1);self.assertNotIn('versions',listing['documents'][0])
        self.assertEqual(self.client.patch(f'{self.base}/{docid}',json={'title':'New'}).status_code,403)
        self.assertEqual(self.client.delete(f'{self.base}/{docid}').status_code,403)
        self.actor={'id':self.guest,'is_admin':False}
        self.assertEqual(self.client.get(self.base).status_code,404)
        self.assertEqual(self.client.get(download).status_code,404)
        self.actor={'id':self.uid,'is_admin':False}
        self.assertEqual(self.client.patch(f'{self.base}/{docid}',json={'title':'Renamed'}).json()['title'],'Renamed')
        preview=app.preview_task_transfer(self.project,self.other,[self.task],self.actor)
        self.assertEqual(preview['removed_document_links'],1)
        app.transfer_tasks(self.project,app.TaskTransfer(destination_project_id=self.other,task_ids=[self.task]),self.actor)
        self.assertEqual(self.client.get(f'{self.base}/{docid}').json()['task_ids'],[])
        self.assertEqual(self.client.delete(f'{self.base}/{docid}').status_code,204)
        self.assertEqual(self.client.get(download).status_code,404)
        with app.connect() as db:
            db.execute("UPDATE project_documents SET archived_at=now()-interval '31 days' WHERE id=%s",(docid,))
            db.execute('UPDATE document_object_cleanup SET available_at=now()')
        while documents.cleanup_document_storage(): pass
        with app.connect() as db:
            self.assertIsNone(db.execute('SELECT id FROM project_documents WHERE id=%s',(docid,)).fetchone())
        self.assertEqual(self.objects,{})

    def test_disabled_feature_and_retry_failed_storage(self):
        os.environ['TASKLINE_DOCUMENTS_ENABLED']='false'
        self.assertEqual(self.client.get(self.base).status_code,404)
        self.assertEqual(self.upload().status_code,404)
        os.environ['TASKLINE_DOCUMENTS_ENABLED']='true'
        with patch('backend.document_storage.put',side_effect=RuntimeError('offline')):
            with self.assertRaises(RuntimeError): self.upload()
        with app.connect() as db:
            self.assertEqual(db.execute("SELECT state FROM document_upload_intents").fetchone()['state'],'failed')
        self.assertEqual(self.upload().status_code,201)

    def test_guest_sees_only_explicitly_shared_current_version(self):
        created=self.upload().json();docid=created['id'];version=created['current_version_id']
        self.actor={'id':self.uid,'is_admin':False}
        shared=self.client.put(f'{self.base}/{docid}/share',json={'version_id':version})
        self.assertLess(shared.status_code,300,shared.text)
        self.actor={'id':self.guest,'is_admin':False}
        listing=self.client.get(self.base+'/shared')
        self.assertEqual(listing.status_code,200,listing.text)
        self.assertEqual([d['id'] for d in listing.json()['items']],[docid])
        shared_download=f'{self.base}/shared/{docid}/versions/{version}/download'
        self.assertEqual(self.client.get(shared_download).content,b'Version one')
        self.assertEqual(self.client.get(self.base).status_code,404)
        self.assertEqual(self.client.get(f'{self.base}/{docid}').status_code,404)
        self.assertEqual(self.client.get(f'{self.base}/{docid}/versions/{version}/download').status_code,404)
        self.actor={'id':self.uid,'is_admin':False}
        self.assertLess(self.client.delete(f'{self.base}/{docid}/share').status_code,300)
        self.actor={'id':self.guest,'is_admin':False}
        self.assertEqual(self.client.get(self.base+'/shared').json()['items'],[])
        self.assertEqual(self.client.get(shared_download).status_code,404)
        self.actor={'id':self.uid,'is_admin':False}
        self.assertLess(self.client.put(f'{self.base}/{docid}/share',json={'version_id':version}).status_code,300)
        new=self.client.post(f'{self.base}/{docid}/versions',data={'request_key':'revision','expected_current_version':str(version)},files={'file':('spec.txt',b'Version two','text/plain')})
        self.assertEqual(new.status_code,201,new.text)
        newer=new.json()['current_version_id']
        self.actor={'id':self.guest,'is_admin':False}
        self.assertEqual(self.client.get(self.base+'/shared').json()['items'],[])
        self.assertEqual(self.client.get(shared_download).status_code,404)
        self.actor={'id':self.uid,'is_admin':False}
        self.assertLess(self.client.put(f'{self.base}/{docid}/share',json={'version_id':newer}).status_code,300)
        self.actor={'id':self.guest,'is_admin':False}
        self.assertEqual(len(self.client.get(self.base+'/shared').json()['items']),1)
        with app.connect() as db:
            db.execute('UPDATE projects SET public_intake=false WHERE id=%s',(self.project,))
        self.assertEqual(self.client.get(self.base+'/shared').status_code,404)

    def test_concurrent_identical_upload_has_one_accepted_version(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor
        began=threading.Event(); resume=threading.Event()
        def delayed_put(key, data):
            began.set()
            if not resume.wait(5): raise RuntimeError('test timed out')
            self.objects[key]=data
        with patch('backend.document_storage.put',side_effect=delayed_put), ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(self.upload,'parallel')
            self.assertTrue(began.wait(5))
            try:
                self.assertEqual(self.upload('parallel').status_code,409)
            finally:
                resume.set()
            self.assertEqual(future.result(timeout=5).status_code,201)
        self.assertEqual(len(self.objects),1)
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM document_versions').fetchone()['n'],1)
            self.assertEqual(db.execute('SELECT count(*) AS n FROM document_jobs').fetchone()['n'],1)

    def test_lost_commit_ack_never_deletes_accepted_object(self):
        from io import BytesIO
        from fastapi import UploadFile
        raw_connect=app.connect
        count=0
        class Connection:
            def __init__(self, raw, fail): self.raw,self.fail=raw,fail
            def __enter__(self): return self.raw.__enter__()
            def __exit__(self,*args):
                result=self.raw.__exit__(*args)
                if self.fail and args[0] is None: raise psycopg.OperationalError('simulated lost commit acknowledgement')
                return result
        def unreliable_connect():
            nonlocal count
            count+=1
            return Connection(raw_connect(),count==3)
        upload=UploadFile(filename='one.txt',file=BytesIO(b'accepted'))
        result=documents.upload_document(unreliable_connect,self.project,self.actor,upload,'lost-ack',title='Spec')
        self.assertEqual(len(self.objects),1)
        self.assertEqual(next(iter(self.objects.values())),b'accepted')
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM document_versions').fetchone()['n'],1)
            self.assertIsNone(db.execute('SELECT storage_key FROM document_object_cleanup').fetchone())
            self.assertEqual(db.execute('SELECT current_version_id FROM project_documents WHERE id=%s',(result['id'],)).fetchone()['current_version_id'],result['current_version_id'])

    def test_disabled_project_transfer_hides_document_count_but_unlinks(self):
        doc=self.upload(task_id=self.task).json()
        self.actor={'id':self.uid,'is_admin':False}
        os.environ['TASKLINE_DOCUMENTS_ENABLED']='false'
        preview=app.preview_task_transfer(self.project,self.other,[self.task],self.actor)
        self.assertNotIn('removed_document_links',preview)
        app.transfer_tasks(self.project,app.TaskTransfer(destination_project_id=self.other,task_ids=[self.task]),self.actor)
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM document_task_links WHERE document_id=%s',(doc['id'],)).fetchone()['n'],0)

    def test_download_rechecks_permission_after_storage_read(self):
        doc=self.upload().json()
        def revoke(key):
            with app.connect() as db:
                db.execute('DELETE FROM project_members WHERE project_id=%s AND user_id=%s',(self.project,self.dev))
            return self.objects[key]
        with patch('backend.document_storage.get',side_effect=revoke):
            response=self.client.get(f"{self.base}/{doc['id']}/versions/{doc['current_version_id']}/download")
        self.assertEqual(response.status_code,404)
        self.assertNotIn(b'Version one',response.content)

    def test_concurrent_revisions_preserve_single_winner(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor
        doc=self.upload().json();docid=doc['id'];base_version=doc['current_version_id']
        barrier=threading.Barrier(2)
        def simultaneous_put(key,data):
            barrier.wait(timeout=5)
            self.objects[key]=data
        def revision(key,data):
            return self.client.post(f'{self.base}/{docid}/versions',
                data={'request_key':key,'expected_current_version':str(base_version)},files={'file':('spec.txt',data,'text/plain')})
        with patch('backend.document_storage.put',side_effect=simultaneous_put), ThreadPoolExecutor(max_workers=2) as pool:
            responses=list(pool.map(lambda pair: revision(*pair), [('r1',b'new one'),('r2',b'new two')]))
        self.assertEqual(sorted(r.status_code for r in responses),[201,409])
        with app.connect() as db:
            versions=db.execute('SELECT id,storage_key FROM document_versions WHERE document_id=%s ORDER BY revision',(docid,)).fetchall()
            self.assertEqual(len(versions),2)
            self.assertEqual(db.execute('SELECT current_version_id FROM project_documents WHERE id=%s',(docid,)).fetchone()['current_version_id'],versions[-1]['id'])
            queued={r['storage_key'] for r in db.execute('SELECT storage_key FROM document_object_cleanup')}
            self.assertNotIn(versions[-1]['storage_key'],queued)
            self.assertEqual(len(queued),1)
