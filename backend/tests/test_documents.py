"""PostgreSQL integration for versioned, project-scoped document storage."""
import io
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import psycopg
from PIL import Image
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
            self.project=db.execute("INSERT INTO projects(name,owner_id,public_intake,documents_enabled) VALUES('Project',%s,true,true) RETURNING id",(self.uid,)).fetchone()['id']
            self.other=db.execute("INSERT INTO projects(name,owner_id,documents_enabled) VALUES('Other',%s,true) RETURNING id",(self.uid,)).fetchone()['id']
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
        self.assertEqual(self.client.get(self.base).json()['documents'],[])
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
        self.assertEqual(self.client.get(self.base).status_code,200)
        self.assertEqual(self.client.get(f'{self.base}/{docid}').status_code,200)
        self.assertEqual(self.client.get(f'{self.base}/{docid}/versions/{version}/download').status_code,200)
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

    def test_image_preview_validates_bytes_and_respects_version_permissions(self):
        data = io.BytesIO()
        Image.new('RGB', (3, 3), 'blue').save(data, format='PNG')
        raw = data.getvalue()
        created = self.client.post(self.base, data={'request_key': 'png'},
                                   files={'file': ('blue.png', raw, 'image/png')}).json()
        versions = f"{self.base}/{created['id']}/versions"
        url = f"{versions}/{created['current_version_id']}/download"
        self.assertIn('attachment', self.client.get(url).headers['content-disposition'])
        image = self.client.get(url + '?preview=true')
        self.assertEqual(image.headers['content-type'], 'image/png')
        self.assertIn('no-store', image.headers['cache-control'])
        self.assertEqual(image.content, raw)
        self.actor = {'id': self.guest, 'is_admin': False}
        self.assertEqual(self.client.get(url + '?preview=true').status_code, 404)
        self.actor = {'id': self.uid, 'is_admin': False}
        updated = self.client.post(versions, data={'request_key': 'bad', 'expected_current_version': created['current_version_id']},
                                   files={'file': ('blue.png', b'<svg onload="alert(1)"/>', 'image/png')}).json()
        self.assertEqual(self.client.get(f"{versions}/{updated['current_version_id']}/download?preview=true").status_code, 422)
        self.assertEqual(self.client.get(url + '?preview=true').content, raw)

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

    def test_newest_three_versions_retained_and_cleanup_retries(self):
        doc=self.upload('original',b'v1').json()
        docid=doc['id']; version_ids=[doc['current_version_id']]; storage_keys=[]
        with app.connect() as db:
            storage_keys.append(db.execute('SELECT storage_key FROM document_versions WHERE id=%s',(version_ids[-1],)).fetchone()['storage_key'])
            db.execute("UPDATE document_jobs SET status='ready' WHERE version_id=%s",(version_ids[-1],))
            db.execute("INSERT INTO document_passages(version_id,ordinal,content) VALUES(%s,0,'source v1')",(version_ids[-1],))
        for revision in range(2,6):
            previous=version_ids[-1]
            response=self.client.post(f'{self.base}/{docid}/versions',
                data={'request_key':f'revision-{revision}','expected_current_version':str(previous)},
                files={'file':('spec.txt',f'v{revision}'.encode(),'text/plain')})
            self.assertEqual(response.status_code,201,response.text)
            version_ids.append(response.json()['current_version_id'])
            with app.connect() as db:
                storage_keys.append(db.execute('SELECT storage_key FROM document_versions WHERE id=%s',(version_ids[-1],)).fetchone()['storage_key'])
                db.execute("UPDATE document_jobs SET status='ready' WHERE version_id=%s",(version_ids[-1],))
                db.execute("INSERT INTO document_passages(version_id,ordinal,content) VALUES(%s,0,%s)",(version_ids[-1],f'source v{revision}'))
        result=self.client.get(f'{self.base}/{docid}').json()
        self.assertEqual([v['revision'] for v in result['versions']],[5,4,3])
        self.assertEqual(result['current_version_id'],version_ids[-1])
        for revision in (1,2):
            self.assertEqual(self.client.get(f'{self.base}/{docid}/versions/{version_ids[revision-1]}/download').status_code,404)
            self.assertEqual(self.client.get(f'{self.base}/{docid}/passages',params={'revision':revision}).status_code,404)
        for revision in (3,4,5):
            self.assertEqual(self.client.get(f'{self.base}/{docid}/versions/{version_ids[revision-1]}/download').content,f'v{revision}'.encode())
            self.assertEqual(self.client.get(f'{self.base}/{docid}/passages',params={'revision':revision}).json()['passages'][0]['content'],f'source v{revision}')
        # A replay of a pruned revision remains idempotent and never resurrects it.
        replay=self.client.post(f'{self.base}/{docid}/versions',data={'request_key':'revision-2','expected_current_version':str(version_ids[0])},files={'file':('spec.txt',b'v2','text/plain')})
        self.assertEqual(replay.status_code,201,replay.text)
        self.assertEqual(replay.json()['current_version_id'],version_ids[-1])
        self.assertEqual([v['revision'] for v in replay.json()['versions']],[5,4,3])
        with app.connect() as db:
            queued={row['storage_key'] for row in db.execute('SELECT storage_key FROM document_object_cleanup')}
            self.assertEqual(queued,set(storage_keys[:2]))
            db.execute('UPDATE document_object_cleanup SET available_at=now()')
        with self.assertLogs(documents.log, level='ERROR'), patch('backend.document_storage.delete',side_effect=OSError('temporary outage')):
            self.assertFalse(documents.cleanup_document_storage())
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT max(attempts) AS attempts FROM document_object_cleanup').fetchone()['attempts'],1)
            db.execute('UPDATE document_object_cleanup SET available_at=now()')
        while documents.cleanup_document_storage(): pass
        self.assertFalse(set(storage_keys[:2]) & set(self.objects))
        self.assertTrue(set(storage_keys[2:]).issubset(self.objects))

    def test_cleanup_backfills_legacy_excess_versions(self):
        doc=self.upload('original',b'v1').json();docid=doc['id']
        version_ids=[doc['current_version_id']]
        # Legacy versions are inserted directly to reproduce a pre-retention database.
        with app.connect() as db:
            for revision in range(2,7):
                key=f'legacy-{revision}';self.objects[key]=f'v{revision}'.encode()
                vid=db.execute("""INSERT INTO document_versions(document_id,revision,storage_key,filename,content_type,size_bytes,sha256,created_by)
                    VALUES(%s,%s,%s,'spec.txt','text/plain',2,%s,%s) RETURNING id""",(docid,revision,key,'0'*64,self.dev)).fetchone()['id']
                version_ids.append(vid)
                db.execute("INSERT INTO document_jobs(version_id,status) VALUES(%s,'ready')",(vid,))
                db.execute("INSERT INTO document_passages(version_id,ordinal,content) VALUES(%s,0,%s)",(vid,f'source v{revision}'))
            # Legacy current pointers can precede the newest revision; never prune current.
            db.execute('UPDATE project_documents SET current_version_id=%s WHERE id=%s',(version_ids[0],docid))
        documents.cleanup_document_storage()
        detail=self.client.get(f'{self.base}/{docid}').json()
        self.assertEqual([v['revision'] for v in detail['versions']],[6,5,1])
        self.assertEqual(detail['current_version_id'],version_ids[0])
        self.assertEqual(self.client.get(f'{self.base}/{docid}/versions/{version_ids[0]}/download').content,b'v1')
        self.assertEqual(self.client.get(f'{self.base}/{docid}/versions/{version_ids[1]}/download').status_code,404)
        self.assertEqual(self.client.get(f'{self.base}/{docid}/passages',params={'revision':2}).status_code,404)
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM document_versions WHERE document_id=%s',(docid,)).fetchone()['n'],3)
            self.assertEqual(db.execute('SELECT count(*) AS n FROM document_passages WHERE version_id=ANY(%s)',(version_ids[1:4],)).fetchone()['n'],0)

    def test_everyone_is_administrator_only_and_authors_only_narrow(self):
        def create(level,key,client_actor=None):
            return self.client.post(self.base,data={'request_key':key,'title':level,'access_level':level},
                                    files={'file':('spec.txt',level.encode(),'text/plain')})
        self.assertEqual(create('everyone','dev-everyone').status_code,403)
        mine=create('developer','dev-doc').json()
        self.assertEqual(self.client.patch(f"{self.base}/{mine['id']}",json={'access_level':'everyone'}).status_code,403)
        self.assertEqual(self.client.patch(f"{self.base}/{mine['id']}",json={'access_level':'admin'}).status_code,200)
        self.assertEqual(self.client.patch(f"{self.base}/{mine['id']}",json={'access_level':'developer'}).status_code,403)
        self.actor={'id':self.uid,'is_admin':False}
        public=create('everyone','owner-everyone')
        self.assertEqual(public.status_code,201,public.text)
        public=public.json()
        self.actor={'id':self.dev,'is_admin':False}
        denied=self.client.post(f"{self.base}/{public['id']}/versions",data={'request_key':'dev-replace','expected_current_version':str(public['current_version_id'])},
                                files={'file':('spec.txt',b'swap','text/plain')})
        self.assertEqual(denied.status_code,403)
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM document_versions WHERE document_id=%s',(public['id'],)).fetchone()['n'],1)

    def test_document_audience_filters_reads_writes_and_replay(self):
        def create(level,key):
            data={'request_key':key,'title':level,'access_level':level}
            return self.client.post(self.base,data=data,files={'file':('spec.txt',level.encode(),'text/plain')})
        own_private=create('admin','dev-private')
        self.assertEqual(own_private.status_code,201,own_private.text)
        own_id=own_private.json()['id']
        self.assertEqual(own_private.json()['access_level'],'admin')
        self.assertNotIn('versions',own_private.json())
        self.assertEqual(self.client.get(f'{self.base}/{own_id}').status_code,404)
        settings=self.client.get(self.base+'/my-access-settings').json()['documents']
        self.assertIn(own_id,[d['id'] for d in settings])
        self.assertEqual(self.client.patch(f'{self.base}/{own_id}',json={'title':'Not allowed'}).status_code,403)
        self.assertEqual(self.client.patch(f'{self.base}/{own_id}',json={'access_level':'developer'}).status_code,403)
        self.actor={'id':self.uid,'is_admin':False}
        self.assertEqual(self.client.patch(f'{self.base}/{own_id}',json={'access_level':'developer'}).status_code,200)
        self.actor={'id':self.dev,'is_admin':False}
        self.assertEqual(self.client.get(f'{self.base}/{own_id}').status_code,200)
        dev_doc=self.upload('default').json()
        self.assertEqual(dev_doc['access_level'],'developer')
        self.actor={'id':self.uid,'is_admin':False}
        public=create('everyone','everyone').json()
        restricted=create('admin','admin').json()
        before=public['current_version_id']
        with app.connect() as db:
            db.execute("UPDATE project_documents SET recommended_access_level='admin' WHERE id=%s",(public['id'],))
        replacement=self.client.post(f"{self.base}/{public['id']}/versions",data={'request_key':'public-revision','expected_current_version':str(before)},files={'file':('spec.txt',b'new public','text/plain')})
        self.assertEqual(replacement.status_code,201,replacement.text)
        current=replacement.json()['current_version_id']
        self.assertIsNone(replacement.json()['recommended_access_level'])
        with app.connect() as db:
            db.execute("UPDATE project_documents SET recommended_access_level='admin' WHERE id=%s",(public['id'],))
        self.assertEqual({x['id'] for x in self.client.get(self.base).json()['documents']},{public['id'],restricted['id'],dev_doc['id'],own_id})
        self.actor={'id':self.dev,'is_admin':False}
        developer_docs=self.client.get(self.base).json()['documents']
        self.assertEqual({x['id'] for x in developer_docs},{public['id'],dev_doc['id'],own_id})
        self.assertNotIn('recommended_access_level',next(x for x in developer_docs if x['id']==public['id']))
        for method,path in [('get',f"{self.base}/{restricted['id']}"),('get',f"{self.base}/{restricted['id']}/versions/{restricted['current_version_id']}/download"),('put',f"{self.base}/{restricted['id']}/tasks/{self.task}"),('delete',f"{self.base}/{restricted['id']}/tasks/{self.task}")]:
            self.assertEqual(getattr(self.client,method)(path).status_code,404)
        self.assertEqual(self.client.post(f"{self.base}/{restricted['id']}/versions",data={'request_key':'no','expected_current_version':str(restricted['current_version_id'])},files={'file':('spec.txt',b'no','text/plain')}).status_code,404)
        self.actor={'id':self.guest,'is_admin':False}
        self.assertEqual([x['id'] for x in self.client.get(self.base).json()['documents']],[public['id']])
        detail=self.client.get(f"{self.base}/{public['id']}")
        self.assertEqual(detail.status_code,200)
        self.assertNotIn('versions',detail.json())
        self.assertEqual(self.client.get(f"{self.base}/{public['id']}/versions/{before}/download").status_code,404)
        self.assertEqual(self.client.get(f"{self.base}/{public['id']}/versions/{current}/download").content,b'new public')
        self.assertEqual(self.client.get(f"{self.base}/{dev_doc['id']}").status_code,404)
        self.assertNotEqual(self.client.put(f"{self.base}/{public['id']}/tasks/{self.task}").status_code,204)
        self.actor={'id':self.uid,'is_admin':False}
        with app.connect() as db:
            db.execute('UPDATE project_documents SET shared_version_id=%s WHERE id=%s',(current,public['id']))
        changed=self.client.patch(f"{self.base}/{public['id']}",json={'access_level':'admin'})
        self.assertEqual(changed.status_code,200,changed.text)
        self.assertIsNone(changed.json()['shared_version_id'])
        self.assertEqual(self.client.patch(f"{self.base}/{dev_doc['id']}",json={'access_level':'admin'}).status_code,200)
        self.actor={'id':self.dev,'is_admin':False}
        # An old completed request cannot reveal a document made admin-only later.
        replay=self.upload('default')
        self.assertEqual(replay.status_code,201,replay.text)
        self.assertEqual(replay.json()['id'],dev_doc['id'])
        self.assertNotIn('versions',replay.json())
        self.assertNotIn('description',replay.json())
        self.actor={'id':self.guest,'is_admin':False}
        self.assertEqual(self.client.get(self.base).json()['documents'],[])
        self.assertEqual(self.client.get(f"{self.base}/{public['id']}/versions/{current}/download").status_code,404)

    def test_audience_transitions_and_public_versions_require_manager(self):
        with app.connect() as db:
            dev2=db.execute("INSERT INTO users(name,email,password_hash) VALUES('Developer 2','dev2@example.test','x') RETURNING id").fetchone()['id']
            db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,'developer')",(self.project,dev2))
        def create(level,key,content=b'original'):
            return self.client.post(self.base,data={'request_key':key,'title':key,'access_level':level},files={'file':('spec.txt',content,'text/plain')})
        def change(doc,level):
            return self.client.patch(f'{self.base}/{doc}',json={'access_level':level})
        def replace(doc,version,key,content):
            return self.client.post(f'{self.base}/{doc}/versions',data={'request_key':key,'expected_current_version':str(version)},files={'file':('spec.txt',content,'text/plain')})
        for item in self.patches: item.stop()
        self.patches=[]
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {'TASKLINE_DOCUMENT_STORAGE':'filesystem','TASKLINE_DOCUMENT_DIR':directory}):
                denied_public=create('everyone','dev-public')
                self.assertEqual(denied_public.status_code,403)
                self.assertEqual(denied_public.json()['detail'],'Only project administrators can make a document visible to everyone.')
                own=create('developer','own').json(); own_id=own['id']
                denied_public=change(own_id,'everyone')
                self.assertEqual(denied_public.status_code,403)
                self.assertEqual(denied_public.json()['detail'],'Only project administrators can make a document visible to everyone.')
                self.assertEqual(change(own_id,'admin').status_code,200)
                self.assertEqual(change(own_id,'developer').status_code,403)
                self.assertEqual(change(own_id,'everyone').status_code,403)
                self.actor={'id':self.uid,'is_admin':False}
                public_response=create('everyone','owner-public')
                self.assertEqual(public_response.status_code,201,public_response.text)
                public=public_response.json(); public_id=public['id']; original=public['current_version_id']
                self.actor={'id':dev2,'is_admin':False}
                denied=replace(public_id,original,'unauthorized-version',b'forged')
                self.assertEqual(denied.status_code,403,denied.text)
                self.actor={'id':self.guest,'is_admin':False}
                self.assertEqual(self.client.get(f'{self.base}/{public_id}/versions/{original}/download').content,b'original')
                self.actor={'id':self.uid,'is_admin':False}
                accepted=replace(public_id,original,'owner-version',b'approved')
                self.assertEqual(accepted.status_code,201,accepted.text)
                current=accepted.json()['current_version_id']
                self.actor={'id':self.guest,'is_admin':False}
                self.assertEqual(self.client.get(f'{self.base}/{public_id}/versions/{current}/download').content,b'approved')
                self.actor={'id':self.uid,'is_admin':False}
                self.assertEqual(change(own_id,'everyone').status_code,200)
                self.actor={'id':self.dev,'is_admin':False}
                self.assertEqual(change(own_id,'developer').status_code,200)
                self.actor={'id':self.uid,'is_admin':False}
                self.assertEqual(change(own_id,'admin').status_code,200)
                self.assertEqual(change(public_id,'admin').status_code,200)
                self.actor={'id':self.dev,'is_admin':False}
                self.assertEqual(self.client.get(f'{self.base}/{own_id}').status_code,404)
                self.assertEqual(change(own_id,'developer').status_code,403)
                self.assertEqual(change(own_id,'everyone').status_code,403)
                self.actor={'id':self.guest,'is_admin':False}
                self.assertEqual(self.client.get(self.base).json()['documents'],[])

    def test_upload_rechecks_visibility_before_committing(self):
        doc=self.upload().json();docid=doc['id'];version=doc['current_version_id']
        def restrict(key,data):
            self.objects[key]=data
            with app.connect() as db:
                db.execute("UPDATE project_documents SET access_level='admin' WHERE id=%s",(docid,))
        with patch('backend.document_storage.put',side_effect=restrict):
            response=self.client.post(f'{self.base}/{docid}/versions',data={'request_key':'changed-permission','expected_current_version':str(version)},files={'file':('spec.txt',b'no longer allowed','text/plain')})
        self.assertEqual(response.status_code,404)
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM document_versions WHERE document_id=%s',(docid,)).fetchone()['n'],1)
