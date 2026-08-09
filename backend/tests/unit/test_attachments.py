import base64
import io

import pytest
from langchain_core.messages import AIMessage

from src.modules.feedback.attachments import (
    ALLOWED_MIME_TYPES,
    build_image_content_block,
    describe_image,
    extract_text,
    validate_mime_type,
)


class _FakeVisionModel:
    def __init__(self, content: str):
        self._content = content
        self.messages_seen = None

    async def ainvoke(self, messages):
        self.messages_seen = messages
        return AIMessage(content=self._content)


def test_validate_mime_type_accepts_allowed_and_rejects_others():
    assert validate_mime_type("image/png") is True
    assert validate_mime_type("application/pdf") is True
    assert validate_mime_type("text/plain") is True
    assert validate_mime_type("application/zip") is False
    assert "image/jpeg" in ALLOWED_MIME_TYPES


def test_extract_text_from_plain_text():
    assert extract_text("text/plain", b"hello there") == "hello there"


def test_extract_text_returns_none_for_image():
    assert extract_text("image/png", b"\x89PNG...") is None


def test_build_image_content_block_shape():
    block = build_image_content_block("image/png", b"fakebytes")
    assert block == {"type": "image", "base64": base64.b64encode(b"fakebytes").decode("ascii"), "mime_type": "image/png"}


def test_extract_text_from_real_pdf():
    from pypdf import PdfWriter

    buf = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(buf)
    result = extract_text("application/pdf", buf.getvalue())
    assert result == ""


@pytest.mark.asyncio
async def test_describe_image_returns_the_vision_model_text():
    fake = _FakeVisionModel("Error code ORD-500 is shown in a red banner.")

    result = await describe_image("image/png", b"fakebytes", llm=fake)

    assert result == "Error code ORD-500 is shown in a red banner."


@pytest.mark.asyncio
async def test_describe_image_sends_the_image_as_a_content_block():
    fake = _FakeVisionModel("description")

    await describe_image("image/png", b"fakebytes", llm=fake)

    content = fake.messages_seen[0].content
    assert content[1] == build_image_content_block("image/png", b"fakebytes")
