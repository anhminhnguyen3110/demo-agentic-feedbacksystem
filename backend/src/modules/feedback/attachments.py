import base64
import io

from pypdf import PdfReader

ALLOWED_MIME_TYPES = {"image/png", "image/jpeg", "application/pdf", "text/plain"}
MAX_EXTRACTED_TEXT_CHARS = 50_000  # bounds what reaches the LLM context/cost


def validate_mime_type(mime_type: str) -> bool:
    return mime_type in ALLOWED_MIME_TYPES


def extract_text(mime_type: str, content: bytes) -> str | None:
    if mime_type == "application/pdf":
        reader = PdfReader(io.BytesIO(content))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    elif mime_type == "text/plain":
        text = content.decode("utf-8", errors="replace")
    else:
        return None
    return text[:MAX_EXTRACTED_TEXT_CHARS]


def build_image_content_block(mime_type: str, content: bytes) -> dict:
    return {"type": "image", "base64": base64.b64encode(content).decode("ascii"), "mime_type": mime_type}
