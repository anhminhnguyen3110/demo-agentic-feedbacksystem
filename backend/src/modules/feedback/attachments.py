import base64
import io

from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI
from pypdf import PdfReader

from src.infrastructure.config.settings import settings

ALLOWED_MIME_TYPES = {"image/png", "image/jpeg", "application/pdf", "text/plain"}
MAX_EXTRACTED_TEXT_CHARS = 50_000  # bounds what reaches the LLM context/cost
IMAGE_DESCRIPTION_PROMPT = (
    "Describe this customer-support attachment for an agent: transcribe any visible "
    "error messages, codes, or reference numbers verbatim, and briefly describe "
    "whatever else is shown."
)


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


def _default_vision_model() -> ChatOpenAI:
    return ChatOpenAI(
        model=settings.nvidia_vision_model,
        base_url=settings.nvidia_base_url,
        api_key=settings.nvidia_api_key,
        max_tokens=500,
    )


async def describe_image(mime_type: str, content: bytes, llm: ChatOpenAI | None = None) -> str:
    """The main agent model has no vision support - sending it an image content
    block gets a silent empty/failed response instead of a clean error (confirmed
    live against the NVIDIA endpoint). A separate vision-capable model describes
    the image once, here, at upload time, so the agent only ever sees text -
    the same "extract now, read text later" shape already used for PDFs."""
    vision_model = llm or _default_vision_model()
    message = HumanMessage(
        content=[{"type": "text", "text": IMAGE_DESCRIPTION_PROMPT}, build_image_content_block(mime_type, content)]
    )
    response = await vision_model.ainvoke([message])
    text = response.content if isinstance(response.content, str) else str(response.content)
    return text[:MAX_EXTRACTED_TEXT_CHARS]
