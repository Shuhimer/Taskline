"""Private object storage used by project document uploads and extraction workers."""
import os
from functools import lru_cache
from pathlib import Path, PurePosixPath


def enabled():
    return os.getenv("TASKLINE_DOCUMENTS_ENABLED", "").lower() == "true"


def _location(key):
    path = PurePosixPath(key)
    if not key or path.is_absolute() or ".." in path.parts or str(path) != key or "\\" in key:
        raise ValueError("Invalid document object key")
    mode = os.getenv("TASKLINE_DOCUMENT_STORAGE", "s3")
    if mode == "filesystem":
        root = Path(os.getenv("TASKLINE_DOCUMENT_DIR", "/var/lib/taskline/documents")).resolve()
        target = (root / key).resolve()
        if root not in target.parents:
            raise ValueError("Document object must be inside the storage directory")
        return target, None
    if mode != "s3":
        raise ValueError("TASKLINE_DOCUMENT_STORAGE must be s3 or filesystem")
    bucket = os.environ.get("TASKLINE_DOCUMENT_BUCKET")
    if not bucket:
        raise ValueError("TASKLINE_DOCUMENT_BUCKET is required for S3")
    return None, bucket


@lru_cache(maxsize=4)
def _s3(endpoint, region):
    import boto3
    from botocore.config import Config
    return boto3.client("s3", endpoint_url=endpoint or None, region_name=region or None,
                        config=Config(connect_timeout=5, read_timeout=30, retries={"max_attempts": 2}))


def _client():
    return _s3(os.getenv("TASKLINE_DOCUMENT_ENDPOINT"), os.getenv("TASKLINE_DOCUMENT_REGION"))


def put(key, data):
    path, bucket = _location(key)
    if path is None:
        _client().put_object(Bucket=bucket, Key=key, Body=data, ContentType="application/octet-stream")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as output:
        try:
            output.write(data)
        except OSError:
            path.unlink(missing_ok=True)
            raise


def _read(stream):
    data = stream.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024:
        raise ValueError("Stored document exceeds upload limit")
    return data


def get(key):
    path, bucket = _location(key)
    if path is not None:
        with path.open("rb") as stream:
            return _read(stream)
    stream = _client().get_object(Bucket=bucket, Key=key)["Body"]
    try:
        return _read(stream)
    finally:
        stream.close()


def delete(key):
    path, bucket = _location(key)
    if path is None:
        _client().delete_object(Bucket=bucket, Key=key)
    else:
        path.unlink(missing_ok=True)
