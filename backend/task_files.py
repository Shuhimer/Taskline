"""Task attachment upload, replacement, download and image preview."""
from PIL import Image
from PIL import ImageOps
from PIL import UnidentifiedImageError
from fastapi import File
from fastapi import HTTPException
from fastapi import Response
from fastapi import UploadFile
from typing import Annotated
from typing import Literal
from urllib.parse import quote
import io
import warnings
from fastapi import APIRouter

EXPORTS = ['add_attachment', 'download_attachment', 'preview_attachment', 'replace_attachment']


def router_for(main):
    router = APIRouter()
    @router.put("/api/projects/{project_id}/tasks/{task_id}/attachments/{attachment_id}", status_code=204)
    def replace_attachment(project_id: main.TaskId, task_id: main.TaskId, attachment_id: main.TaskId, user: main.User,
                           file: Annotated[UploadFile, File()]):
        filename, content = main.read_attachment(file)
        main.check_attachment_access(project_id, task_id, user)   # before anything is written to object storage
        stored, key, head = main.stage_attachment(content)
        with main.connect() as db:
            main.require_participant(db, project_id, user)
            main.get_task(db, project_id, task_id)
            if not db.execute("""UPDATE task_attachments SET filename=%s, size_bytes=%s, content=%s, storage_key=%s, head=%s
                                WHERE id=%s AND task_id=%s AND uploaded_by=%s""",
                              (filename, len(content), stored, key, head, attachment_id, task_id, user["id"])).rowcount:
                raise HTTPException(404, "Replaceable attachment not found.")
            main.commit_attachment(db, key)


    @router.post("/api/projects/{project_id}/tasks/{task_id}/attachments", status_code=201)
    def add_attachment(
        project_id: main.TaskId, task_id: main.TaskId, user: main.User, file: Annotated[UploadFile, File()],
    ):
        filename, content = main.read_attachment(file)
        main.check_attachment_access(project_id, task_id, user)   # before anything is written to object storage
        stored, key, head = main.stage_attachment(content)
        with main.connect() as db:
            main.require_participant(db, project_id, user)
            main.get_task(db, project_id, task_id)
            created = db.execute(
                """INSERT INTO task_attachments (task_id, uploaded_by, filename, size_bytes, content, storage_key, head)
                VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                (task_id, user["id"], filename, len(content), stored, key, head),
            ).fetchone()
            main.commit_attachment(db, key)
            return created


    @router.get("/api/projects/{project_id}/tasks/{task_id}/attachments/{attachment_id}")
    def download_attachment(project_id: main.TaskId, task_id: main.TaskId, attachment_id: main.TaskId, user: main.User):
        with main.connect() as db:
            main.get_project(db, project_id, user)
            attachment = db.execute(
                """SELECT a.filename, a.content, a.storage_key FROM task_attachments a JOIN tasks t ON t.id = a.task_id
                WHERE t.project_id = %s AND t.id = %s AND a.id = %s""" + main.scope_sql(),
                (project_id, task_id, attachment_id),
            ).fetchone()
        if attachment is None:
            raise HTTPException(404, "Attachment not found.")
        return Response(
            content=main.attachment_bytes(attachment), media_type="application/octet-stream",
            headers={
                "Content-Disposition": "attachment; filename*=UTF-8''" + quote(attachment["filename"], safe=""),
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
            },
        )


    @router.get("/api/projects/{project_id}/tasks/{task_id}/attachments/{attachment_id}/preview")
    def preview_attachment(project_id: main.TaskId, task_id: main.TaskId, attachment_id: main.TaskId, user: main.User,
                           size: Literal["thumb", "full"] = "full"):
        with main.connect() as db:
            main.get_project(db, project_id, user)
            attachment = db.execute(
                """SELECT a.content, a.storage_key FROM task_attachments a JOIN tasks t ON t.id = a.task_id
                WHERE t.project_id = %s AND t.id = %s AND a.id = %s""" + main.scope_sql(),
                (project_id, task_id, attachment_id),
            ).fetchone()
        if attachment is None:
            raise HTTPException(404, "Attachment not found.")
        try:
            # Decode and re-encode only bounded raster images. Never serve uploaded bytes inline.
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(main.attachment_bytes(attachment)), formats=("PNG", "JPEG", "GIF", "WEBP")) as image:
                    if image.width * image.height > 20_000_000:
                        raise ValueError("Image too large")
                    image.seek(0)
                    image.load()
                    oriented = ImageOps.exif_transpose(image)
                    oriented.thumbnail((240, 160) if size == "thumb" else (2048, 2048))
                    output = io.BytesIO()
                    oriented.convert("RGBA" if "A" in oriented.getbands() or "transparency" in oriented.info else "RGB").save(output, format="PNG")
        except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise HTTPException(404, "Preview unavailable.")
        return Response(content=output.getvalue(), media_type="image/png", headers={
            "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        })

    main.__dict__.update({name: value for name, value in locals().items() if name in EXPORTS})
    return router
