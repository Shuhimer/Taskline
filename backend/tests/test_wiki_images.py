"""PostgreSQL integration tests for immutable wiki image access."""
import hashlib
import io
import os
import unittest
import uuid
from pathlib import Path
from unittest.mock import Mock, patch

import psycopg
from fastapi.testclient import TestClient
from PIL import Image

from backend import app, wiki_images


def image_bytes(color):
    data=io.BytesIO()
    Image.new('RGB',(4,4),color).save(data,format='PNG')
    return data.getvalue()


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'),'requires PostgreSQL test database')
class WikiImagesTest(unittest.TestCase):
    def setUp(self):
        self.schema='wiki_images_'+uuid.uuid4().hex
        self.url=os.environ['TASKLINE_TEST_DATABASE_URL']
        self.old={k:os.environ.get(k) for k in ('DATABASE_URL','PGOPTIONS','TASKLINE_DOCUMENTS_ENABLED')}
        with psycopg.connect(self.url,autocommit=True) as db: db.execute(f'CREATE SCHEMA {self.schema}')
        os.environ.update(DATABASE_URL=self.url,PGOPTIONS=f'-c search_path={self.schema}',TASKLINE_DOCUMENTS_ENABLED='true')
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            self.admin=db.execute("INSERT INTO users(name,email) VALUES('Admin','admin@example.test') RETURNING id").fetchone()['id']
            self.author=db.execute("INSERT INTO users(name,email) VALUES('Author','author@example.test') RETURNING id").fetchone()['id']
            self.member=db.execute("INSERT INTO users(name,email) VALUES('Member','member@example.test') RETURNING id").fetchone()['id']
            self.guest=db.execute("INSERT INTO users(name,email) VALUES('Guest','guest@example.test') RETURNING id").fetchone()['id']
            self.project=db.execute("INSERT INTO projects(name,owner_id,public_intake,documents_enabled) VALUES('P',%s,true,true) RETURNING id",(self.admin,)).fetchone()['id']
            db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,'admin'),(%s,%s,'developer'),(%s,%s,'developer')",(self.project,self.admin,self.project,self.author,self.project,self.member))
        self.actor={'id':self.author,'is_admin':False}
        app.app.dependency_overrides[app.current_user]=lambda:self.actor
        self.client=TestClient(app.app);self.base=f'/api/projects/{self.project}/wiki';self.docs=f'/api/projects/{self.project}/documents'
        self.objects={}
        self.patches=[patch('backend.document_storage.put',side_effect=lambda k,v:self.objects.__setitem__(k,v)),patch('backend.document_storage.get',side_effect=lambda k:self.objects[k]),patch('backend.document_storage.delete',side_effect=lambda k:self.objects.pop(k,None))]
        for p in self.patches: p.start()

    def tearDown(self):
        for p in self.patches:p.stop()
        app.app.dependency_overrides.pop(app.current_user,None)
        for k,v in self.old.items():
            if v is None: os.environ.pop(k,None)
            else:os.environ[k]=v
        with psycopg.connect(self.url,autocommit=True) as db:db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def upload(self):
        result=self.client.post(self.base+'/images',files={'file':('file.png',image_bytes('red'),'image/png')})
        self.assertEqual(result.status_code,201,result.text)
        return result.json()

    def create_page(self,body):
        return self.client.post(self.base+'/pages',json={'title':'Page','body':body})

    def test_pending_ownership_draft_published_and_historical_access(self):
        image=self.upload();url=image['url'];md=f'![figure]({url})'
        self.assertEqual(self.client.get(url).status_code,404)
        self.actor={'id':self.member,'is_admin':False}
        self.assertEqual(self.create_page(md).status_code,404)  # Cannot adopt another user's pending upload.
        self.actor={'id':self.author,'is_admin':False}
        created=self.create_page(md);self.assertEqual(created.status_code,201,created.text)
        page=created.json()['id'];self.assertEqual(self.client.get(url).content,image_bytes('red'))
        self.actor={'id':self.member,'is_admin':False}
        self.assertEqual(self.client.get(url).status_code,404)
        self.actor={'id':self.author,'is_admin':False}
        self.assertEqual(self.client.post(f'{self.base}/pages/{page}/publish',json={'expected_version':1,'visibility':'members'}).status_code,204)
        self.actor={'id':self.member,'is_admin':False}
        self.assertEqual(self.client.get(url).status_code,200)
        self.actor={'id':self.guest,'is_admin':False}
        self.assertEqual(self.client.get(url).status_code,404)
        self.actor={'id':self.author,'is_admin':False}
        self.assertEqual(self.client.patch(f'{self.base}/pages/{page}',json={'title':'Page','body':'No image','expected_version':2}).status_code,204)
        self.actor={'id':self.admin,'is_admin':False}
        self.assertEqual(self.client.post(f'{self.base}/pages/{page}/publish',json={'expected_version':3,'visibility':'everyone'}).status_code,204)
        self.actor={'id':self.guest,'is_admin':False}
        self.assertEqual(self.client.get(url).status_code,404)  # Historical revision was members-only.
        self.actor={'id':self.member,'is_admin':False}
        self.assertEqual(self.client.get(url).status_code,200)
        self.actor={'id':self.admin,'is_admin':False}
        self.assertEqual(self.client.post(f'{self.base}/pages/{page}/publish',json={'expected_version':4,'visibility':'admin'}).status_code,204)
        self.actor={'id':self.member,'is_admin':False}
        self.assertEqual(self.client.get(url).status_code,404)  # Current visibility constrains history.

    def test_document_image_requires_source_acl_and_current_guest_version(self):
        self.actor={'id':self.admin,'is_admin':False}
        raw=image_bytes('blue')
        doc=self.client.post(self.docs,data={'request_key':'image','title':'Secret','access_level':'admin'},files={'file':('source.png',raw,'image/png')}).json()
        did=doc['id'];version=doc['current_version_id']
        linked=self.client.post(self.base+'/images/from-document',json={'document_id':did,'version_id':version})
        self.assertEqual(linked.status_code,201,linked.text)
        url=linked.json()['url'];created=self.create_page(f'![figure]({url})');page=created.json()['id']
        self.assertEqual(self.client.post(f'{self.base}/pages/{page}/publish',json={'expected_version':1,'visibility':'everyone'}).status_code,204)
        self.assertEqual(self.client.get(url).content,raw)
        self.actor={'id':self.guest,'is_admin':False}
        self.assertEqual(self.client.get(url).status_code,404)
        self.actor={'id':self.admin,'is_admin':False}
        self.assertEqual(self.client.patch(f'{self.docs}/{did}',json={'access_level':'everyone'}).status_code,200)
        self.actor={'id':self.guest,'is_admin':False}
        self.assertEqual(self.client.get(url).content,raw)
        def restrict_during_read(key):
            with app.connect() as db:
                db.execute("UPDATE project_documents SET access_level='admin' WHERE id=%s",(did,))
            return self.objects[key]
        with patch('backend.document_storage.get',side_effect=restrict_during_read):
            response=self.client.get(url)
        self.assertEqual(response.status_code,404)
        self.assertNotEqual(response.content,raw)
        self.actor={'id':self.admin,'is_admin':False}
        self.assertEqual(self.client.patch(f'{self.docs}/{did}',json={'access_level':'everyone'}).status_code,200)
        new=self.client.post(f'{self.docs}/{did}/versions',data={'request_key':'new','expected_current_version':str(version)},files={'file':('source.png',image_bytes('green'),'image/png')})
        self.assertEqual(new.status_code,201,new.text)
        self.assertEqual(self.client.get(url).content,raw)
        self.actor={'id':self.guest,'is_admin':False}
        self.assertEqual(self.client.get(url).status_code,404)

    def test_disallowed_image_decoder_is_never_called(self):
        data = io.BytesIO()
        Image.new('RGB', (4, 4)).save(data, format='TIFF')
        decoder = Mock(side_effect=AssertionError('Unexpected TIFF decoder invocation'))
        with patch.dict(Image.OPEN, {'TIFF': (decoder, None)}):
            response = self.client.post(self.base+'/images', files={'file': ('fake.png', data.getvalue(), 'image/png')})
        self.assertEqual(response.status_code, 422)
        decoder.assert_not_called()

    def test_invalid_images_code_reference_and_cleanup(self):
        self.assertEqual(self.client.post(self.base+'/images',files={'file':('fake.png',b'<svg/>','image/png')}).status_code,422)
        image=self.upload();url=image['url']
        created=self.create_page(f'```\n![not rendered]({url})\n```');self.assertEqual(created.status_code,201,created.text)
        self.assertEqual(self.client.get(url).status_code,404)
        with app.connect() as db: db.execute("UPDATE wiki_images SET created_at=now()-interval '2 days' WHERE id=%s",(image['id'],))
        wiki_images.cleanup_wiki_images()
        with app.connect() as db:
            self.assertIsNone(db.execute('SELECT id FROM wiki_images WHERE id=%s',(image['id'],)).fetchone())
            self.assertEqual(db.execute('SELECT count(*) AS n FROM document_object_cleanup').fetchone()['n'],1)

    def test_image_id_is_bound_to_first_page_even_for_original_uploader(self):
        image=self.upload();url=image['url'];md=f'![figure]({url})'
        first=self.create_page(md);self.assertEqual(first.status_code,201,first.text)
        page=first.json()['id']
        self.actor={'id':self.admin,'is_admin':False}
        self.assertEqual(self.client.post(f'{self.base}/pages/{page}/publish',json={'expected_version':1,'visibility':'admin'}).status_code,204)
        with app.connect() as db:
            db.execute('UPDATE wiki_pages SET author_id=%s WHERE id=%s',(self.admin,page))
        self.actor={'id':self.author,'is_admin':False}
        self.assertEqual(self.client.get(url).status_code,404)
        self.assertEqual(self.create_page(md).status_code,404)
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT bound_page_id FROM wiki_images WHERE id=%s',(image['id'],)).fetchone()['bound_page_id'],page)
            self.assertEqual(db.execute('SELECT count(*) AS n FROM wiki_image_links WHERE image_id=%s',(image['id'],)).fetchone()['n'],2)

    def test_system_admin_revoked_during_upload_is_rechecked(self):
        with app.connect() as db:
            outsider=db.execute("INSERT INTO users(name,email,is_admin) VALUES('Temporary admin','temp@example.test',true) RETURNING id").fetchone()['id']
        self.actor={'id':outsider,'is_admin':True}
        def revoke(key,data):
            self.objects[key]=data
            with app.connect() as db: db.execute('UPDATE users SET is_admin=false WHERE id=%s',(outsider,))
        with patch('backend.document_storage.put',side_effect=revoke):
            response=self.client.post(self.base+'/images',files={'file':('file.png',image_bytes('red'),'image/png')})
        self.assertEqual(response.status_code,404)
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM wiki_images').fetchone()['n'],0)
            self.assertEqual(db.execute('SELECT count(*) AS n FROM document_object_cleanup').fetchone()['n'],1)

    def test_competing_first_bind_has_only_one_winner(self):
        from concurrent.futures import ThreadPoolExecutor
        image=self.upload();md=f"![figure]({image['url']})"
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies=list(pool.map(lambda _:self.create_page(md),range(2)))
        self.assertEqual(sorted(r.status_code for r in replies),[201,404])
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM wiki_pages').fetchone()['n'],1)
            self.assertEqual(db.execute('SELECT count(*) AS n FROM wiki_image_links WHERE image_id=%s',(image['id'],)).fetchone()['n'],1)

    def test_commonmark_references_nested_lists_and_ignores_code_and_comments(self):
        image=self.upload();url=image['url']
        body=f'- Nested item\n  ![reference][photo]\n\n[photo]: {url}\n\n<!-- ![not-image]({url}) -->'
        response=self.create_page(body);self.assertEqual(response.status_code,201,response.text)
        self.assertEqual(self.client.get(url).content,image_bytes('red'))
        self.assertEqual(wiki_images.references(f'<!-- ![x]({url}) -->\n\n```\n![x]({url})\n```',self.project),set())
        self.assertEqual(wiki_images.references(body,self.project),{image['id']})

    def test_pruning_document_revision_removes_image_without_trigger_failure(self):
        self.actor={'id':self.admin,'is_admin':False}
        doc=self.client.post(self.docs,data={'request_key':'image-prune','title':'Image'},files={'file':('source.png',image_bytes('blue'),'image/png')}).json()
        did=doc['id'];version=doc['current_version_id']
        image=self.client.post(self.base+'/images/from-document',json={'document_id':did,'version_id':version}).json()
        created=self.create_page(f"![figure]({image['url']})");self.assertEqual(created.status_code,201,created.text)
        for revision in range(2,5):
            response=self.client.post(f'{self.docs}/{did}/versions',data={'request_key':f'revision-{revision}','expected_current_version':str(version)},files={'file':('source.png',image_bytes('green'),'image/png')})
            self.assertEqual(response.status_code,201,response.text)
            version=response.json()['current_version_id']
        self.assertEqual(self.client.get(image['url']).status_code,404)
        with app.connect() as db:
            self.assertIsNone(db.execute('SELECT id FROM wiki_images WHERE id=%s',(image['id'],)).fetchone())
            self.assertGreaterEqual(db.execute('SELECT count(*) AS n FROM document_object_cleanup').fetchone()['n'],1)

    def test_project_cascade_queues_raw_and_document_image_objects(self):
        self.actor={'id':self.admin,'is_admin':False}
        image=self.upload();self.assertEqual(self.create_page(f"![x]({image['url']})").status_code,201)
        doc=self.client.post(self.docs,data={'request_key':'image-cascade','title':'Image'},files={'file':('source.png',image_bytes('blue'),'image/png')}).json()
        linked=self.client.post(self.base+'/images/from-document',json={'document_id':doc['id'],'version_id':doc['current_version_id']})
        self.assertEqual(linked.status_code,201,linked.text)
        all_keys=set(self.objects)
        with app.connect() as db:
            db.execute('DELETE FROM projects WHERE id=%s',(self.project,))
            queued={r['storage_key'] for r in db.execute('SELECT storage_key FROM document_object_cleanup')}
            self.assertEqual(db.execute('SELECT count(*) AS n FROM wiki_images').fetchone()['n'],0)
        self.assertTrue(all_keys.issubset(queued))
