"""Immutable private wiki images with page- and document-scoped authorization."""
import hashlib
import io
import re
import secrets
import warnings

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from PIL import Image, UnidentifiedImageError
from markdown_it import MarkdownIt
from pydantic import BaseModel, Field

MAX_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 20_000_000
MEDIA = {'PNG':'image/png', 'JPEG':'image/jpeg', 'GIF':'image/gif', 'WEBP':'image/webp'}
MARKDOWN = MarkdownIt('commonmark')


def _modules():
    if __package__:
        from . import document_access, document_storage, documents, wiki_pages
    else:
        import document_access, document_storage, documents, wiki_pages
    return document_access, document_storage, documents, wiki_pages


def live_actor(db, user):
    actor=db.execute('SELECT id,is_admin FROM users WHERE id=%s', (user['id'],)).fetchone()
    if not actor:
        raise HTTPException(404,'Wiki is unavailable.')
    return actor


def references(body, project_id):
    """Recognize rendered CommonMark image nodes, excluding literal code/HTML."""
    ids=set()
    for block in MARKDOWN.parse(body):
        for token in block.children or ():
            if token.type != 'image':
                continue
            url=token.attrGet('src') or ''
            if '/wiki/images/' not in url:
                continue
            path=re.fullmatch(r'/api/projects/([1-9][0-9]*)/wiki/images/([1-9][0-9]*)',url)
            if not path or int(path.group(1)) != project_id or int(path.group(2)) > 9223372036854775807:
                raise HTTPException(422,'Invalid wiki image reference.')
            ids.add(int(path.group(2)))
    return ids


def validate_image(data):
    if not data or len(data)>MAX_BYTES:
        raise HTTPException(422,'Wiki images must be between 1 byte and 10 MB.')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error',Image.DecompressionBombWarning)
            image=Image.open(io.BytesIO(data), formats=tuple(MEDIA))
            media_type=MEDIA.get(image.format)
            if not media_type or image.width * image.height > MAX_PIXELS:
                raise ValueError('Invalid image format or size')
            image.verify()
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise HTTPException(422,'Unsupported or invalid wiki image.') from None
    return media_type


def image_row(db, project_id, image_id, *, lock=False):
    row=db.execute('SELECT * FROM wiki_images WHERE project_id=%s AND id=%s' + (' FOR UPDATE' if lock else ''),(project_id,image_id)).fetchone()
    if not row:
        raise HTTPException(404,'Wiki image not found.')
    return row


def source_key(db, image, role):
    if image['storage_key']:
        return image['storage_key']
    access,_,_,_=_modules()
    condition=access.visible_sql(role,'d')
    row=db.execute('''SELECT v.storage_key,d.current_version_id FROM project_documents d JOIN document_versions v ON v.document_id=d.id
        WHERE d.project_id=%s AND d.id=%s AND d.archived_at IS NULL AND v.id=%s AND (''' + condition + ')',
        (image['project_id'],image['source_document_id'],image['source_version_id'])).fetchone()
    if not row or (role=='requester' and row['current_version_id'] != image['source_version_id']):
        raise HTTPException(404,'Wiki image not found.')
    return row['storage_key']


def may_read_image(db, project_id, image_id, role, user_id):
    """Only a real image reference in an authorized saved body grants access."""
    *_, wiki_pages = _modules()
    rows=db.execute('''SELECT p.*,l.revision AS image_revision,r.body AS revision_body,r.visibility AS revision_visibility
        FROM wiki_image_links l JOIN wiki_pages p ON p.id=l.page_id AND p.project_id=l.project_id
        LEFT JOIN wiki_page_revisions r ON r.page_id=l.page_id AND r.revision=l.revision
        WHERE l.project_id=%s AND l.image_id=%s''',(project_id,image_id)).fetchall()
    for row in rows:
        revision=row['image_revision']
        if revision is None:
            allowed=(role=='admin' or (role=='developer' and row['author_id']==user_id and row['archived_at'] is None))
            body=row['draft_body']
        else:
            allowed=(row['archived_at'] is None and row['published_revision']>0 and
                     wiki_pages.can_read_revision(role,row['published_visibility']) and
                     wiki_pages.can_read_revision(role,row['revision_visibility']))
            body=row['revision_body']
        if allowed and body and image_id in references(body,project_id):
            return True
    return False


def _sync(db,project_id,page_id,body,role,user_id,revision):
    ids=references(body,project_id)
    for image_id in ids:
        image=image_row(db,project_id,image_id,lock=True)
        source_key(db,image,role)
        if image['bound_page_id'] is None:
            if image['created_by'] != user_id:
                raise HTTPException(404,'Wiki image not found.')
            db.execute('UPDATE wiki_images SET bound_page_id=%s WHERE project_id=%s AND id=%s',
                       (page_id,project_id,image_id))
        elif image['bound_page_id'] != page_id:
            raise HTTPException(404,'Wiki image not found.')
    if revision is None:
        db.execute('DELETE FROM wiki_image_links WHERE project_id=%s AND page_id=%s AND revision IS NULL',(project_id,page_id))
    for image_id in ids:
        db.execute('INSERT INTO wiki_image_links(project_id,page_id,image_id,revision) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING',
                   (project_id,page_id,image_id,revision))


def sync_draft_images(db,project_id,page_id,body,role,user_id):
    _sync(db,project_id,page_id,body,role,user_id,None)


def sync_revision_images(db,project_id,page_id,revision,body,role,user_id):
    _sync(db,project_id,page_id,body,role,user_id,revision)


def cleanup_wiki_images():
    """Expire abandoned uploads; object deletion is handled by the durable queue."""
    if __package__:
        from .app import connect
    else:
        from app import connect
    with connect() as db:
        db.execute("DELETE FROM wiki_image_intents WHERE state='pending' AND lease_until<now()")
        db.execute("DELETE FROM wiki_image_intents WHERE state IN ('complete','failed') AND updated_at<now()-interval '1 day'")
        db.execute('''DELETE FROM wiki_images i WHERE i.created_at<now()-interval '1 day'
            AND NOT EXISTS (SELECT 1 FROM wiki_image_links l WHERE l.project_id=i.project_id AND l.image_id=i.id)''')


class DocumentImage(BaseModel):
    model_config={'extra':'forbid'}
    document_id: int = Field(gt=0)
    version_id: int = Field(gt=0)


def router_for(main):
    router=APIRouter()
    User=Depends(main.current_user)
    base='/api/projects/{project_id}/wiki/images'

    @router.post(base, status_code=201)
    def upload_wiki_image(project_id: main.TaskId, file: UploadFile=File(), user: dict=User):
        access,storage,docs,_=_modules()
        with main.connect() as db:
            docs.require_document_access(db,project_id,live_actor(db,user),write=True)
        data=file.file.read(MAX_BYTES+1)
        media_type=validate_image(data)
        token=secrets.token_urlsafe(24); key='wiki-images/'+secrets.token_urlsafe(32)
        with main.connect() as db:
            docs.require_document_access(db,project_id,live_actor(db,user),write=True)
            db.execute('''INSERT INTO wiki_image_intents(id,project_id,created_by,storage_key,state,lease_until)
                VALUES(%s,%s,%s,%s,'pending',now()+interval '10 minutes')''',(token,project_id,user['id'],key))
        try:
            storage.put(key,data)
            with main.connect() as db:
                docs.require_document_access(db,project_id,live_actor(db,user),write=True)
                intent=db.execute('SELECT * FROM wiki_image_intents WHERE id=%s FOR UPDATE',(token,)).fetchone()
                if not intent or intent['state']!='pending':
                    raise HTTPException(409,'The wiki image upload was superseded.')
                ident=db.execute('''INSERT INTO wiki_images(project_id,created_by,storage_key,media_type,size_bytes,sha256)
                    VALUES(%s,%s,%s,%s,%s,%s) RETURNING id''',(project_id,user['id'],key,media_type,len(data),hashlib.sha256(data).hexdigest())).fetchone()['id']
                db.execute("UPDATE wiki_image_intents SET state='complete',image_id=%s,lease_until=NULL,updated_at=now() WHERE id=%s",(ident,token))
                return {'id':ident,'url':f'/api/projects/{project_id}/wiki/images/{ident}'}
        except Exception:
            try:
                with main.connect() as db:
                    intent=db.execute('SELECT * FROM wiki_image_intents WHERE id=%s FOR UPDATE',(token,)).fetchone()
                    if intent and intent['state']=='complete' and intent['image_id']:
                        docs.require_document_access(db,project_id,live_actor(db,user))
                        ident=intent['image_id']
                        return {'id':ident,'url':f'/api/projects/{project_id}/wiki/images/{ident}'}
                    db.execute("UPDATE wiki_image_intents SET state='failed',lease_until=NULL,updated_at=now() WHERE id=%s AND state='pending'",(token,))
                    db.execute("INSERT INTO document_object_cleanup(storage_key,available_at) VALUES(%s,now()+interval '1 hour') ON CONFLICT(storage_key) DO NOTHING",(key,))
            except Exception:
                # A pending intent is reconciled after its lease expires.
                pass
            raise

    @router.post(base+'/from-document',status_code=201)
    def link_document_image(project_id: main.TaskId, data: DocumentImage, user: dict=User):
        access,storage,docs,_=_modules()
        with main.connect() as db:
            project=docs.require_document_access(db,project_id,live_actor(db,user),write=True)
            condition=access.visible_sql(project['role'],'d')
            version=db.execute('''SELECT v.storage_key,v.sha256 FROM project_documents d JOIN document_versions v ON v.document_id=d.id
                WHERE d.project_id=%s AND d.id=%s AND d.archived_at IS NULL AND v.id=%s AND ('''+condition+')',
                (project_id,data.document_id,data.version_id)).fetchone()
            if not version: raise HTTPException(404,'Document version not found.')
        raw=storage.get(version['storage_key'])
        media_type=validate_image(raw)
        if hashlib.sha256(raw).hexdigest()!=version['sha256']:
            raise HTTPException(422,'Document image integrity check failed.')
        with main.connect() as db:
            project=docs.require_document_access(db,project_id,live_actor(db,user),write=True)
            condition=access.visible_sql(project['role'],'d')
            if not db.execute('''SELECT 1 FROM project_documents d JOIN document_versions v ON v.document_id=d.id
                WHERE d.project_id=%s AND d.id=%s AND d.archived_at IS NULL AND v.id=%s AND ('''+condition+')',
                (project_id,data.document_id,data.version_id)).fetchone():
                raise HTTPException(404,'Document version not found.')
            ident=db.execute('''INSERT INTO wiki_images(project_id,created_by,source_document_id,source_version_id,media_type,size_bytes,sha256)
                VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id''',(project_id,user['id'],data.document_id,data.version_id,media_type,len(raw),version['sha256'])).fetchone()['id']
            return {'id':ident,'url':f'/api/projects/{project_id}/wiki/images/{ident}'}

    @router.get(base+'/{image_id}')
    def read_wiki_image(project_id: main.TaskId, image_id: main.TaskId, user: dict=User):
        access,storage,_,_=_modules()
        def authorize():
            with main.connect() as db:
                project=access.read_project(db,project_id,live_actor(db,user))
                image=image_row(db,project_id,image_id)
                key=source_key(db,image,project['role'])
                if not may_read_image(db,project_id,image_id,project['role'],user['id']):
                    raise HTTPException(404,'Wiki image not found.')
                return image,key
        image,key=authorize()
        raw=storage.get(key)
        if len(raw)!=image['size_bytes'] or hashlib.sha256(raw).hexdigest()!=image['sha256']:
            raise HTTPException(404,'Wiki image not found.')
        authorize()
        return Response(raw,media_type=image['media_type'],headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; sandbox"})
    return router
