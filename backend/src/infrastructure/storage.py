import io

from minio import Minio

from src.infrastructure.config.settings import settings

_client = Minio(
    settings.minio_endpoint,
    access_key=settings.minio_access_key,
    secret_key=settings.minio_secret_key,
    secure=False,
)

_bucket_ensured = False


def _ensure_bucket() -> None:
    global _bucket_ensured
    if _bucket_ensured:
        return
    if not _client.bucket_exists(settings.minio_bucket):
        _client.make_bucket(settings.minio_bucket)
    _bucket_ensured = True


def put_object(object_key: str, content: bytes, mime_type: str) -> None:
    _ensure_bucket()
    _client.put_object(settings.minio_bucket, object_key, io.BytesIO(content), length=len(content), content_type=mime_type)


def get_object(object_key: str) -> bytes:
    response = _client.get_object(settings.minio_bucket, object_key)
    try:
        return response.read()
    finally:
        response.close()
        response.release_conn()
