import base64
import io

from pypdf import PdfReader

ALLOWED_MIME_TYPES = {"image/png", "image/jpeg", "application/pdf", "text/plain"}


def validate_mime_type(mime_type: str) -> bool:
    return mime_type in ALLOWED_MIME_TYPES


def extract_text(mime_type: str, content: bytes) -> str | None:
    if mime_type == "application/pdf":
        reader = PdfReader(io.BytesIO(content))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    if mime_type == "text/plain":
        return content.decode("utf-8", errors="replace")
    return None


def build_image_content_block(mime_type: str, content: bytes) -> dict:
    return {"type": "image", "base64": base64.b64encode(content).decode("ascii"), "mime_type": mime_type}
