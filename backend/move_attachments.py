"""Move legacy inline task attachments into object storage: python -m backend.move_attachments [batch]."""
import secrets
import sys

try:
    from . import app as main, document_storage
except ImportError:
    import app as main
    import document_storage


def move(batch=50):
    moved = 0
    while True:
        with main.connect() as db:
            rows = db.execute("""SELECT id,content FROM task_attachments WHERE content IS NOT NULL
                ORDER BY id LIMIT %s""", (batch,)).fetchall()
        if not rows:
            return moved
        for row in rows:
            key = "attachments/" + secrets.token_hex(24)
            with main.connect() as db:
                db.execute("INSERT INTO document_object_cleanup(storage_key,available_at) VALUES(%s,now()+interval '1 hour')", (key,))
            data = bytes(row["content"])
            document_storage.put(key, data)
            with main.connect() as db:
                done = db.execute("""UPDATE task_attachments SET storage_key=%s, head=%s, content=NULL
                    WHERE id=%s AND content=%s""", (key, data[:12], row["id"], data)).rowcount
                if done:
                    db.execute("DELETE FROM document_object_cleanup WHERE storage_key=%s", (key,))
                    moved += 1


if __name__ == "__main__":
    print(f"Moved {move(int(sys.argv[1]) if len(sys.argv) > 1 else 50)} attachments.")
