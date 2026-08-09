import json
from types import SimpleNamespace

from src.modules.feedback.service import (
    _extract_token_text,
    _is_ai_message_chunk,
    _is_middleware_bookkeeping,
    _to_json,
)


class _FakeAIMessage:
    """Stands in for langchain_core.messages.AIMessage without the real dependency -
    the point being tested is that _to_json formats *any* object shaped like a
    message (has .content, maybe .tool_calls), not a specific class."""

    def __init__(self, content, tool_calls=None):
        self.content = content
        self.tool_calls = tool_calls or []
        self.id = "lc_run--irrelevant-internal-id"
        self.response_metadata = {"model_provider": "openai"}


def test_extract_token_text_from_plain_string_content():
    chunk = SimpleNamespace(content="hello")
    assert _extract_token_text(chunk) == "hello"


def test_extract_token_text_from_content_block_list():
    chunk = SimpleNamespace(content=[{"type": "text", "text": "hel"}, {"type": "text", "text": "lo"}])
    assert _extract_token_text(chunk) == "hello"


def test_extract_token_text_ignores_non_text_blocks():
    chunk = SimpleNamespace(content=[{"type": "tool_use", "input": {}}, {"type": "text", "text": "ok"}])
    assert _extract_token_text(chunk) == "ok"


def test_extract_token_text_returns_empty_for_no_content():
    assert _extract_token_text(SimpleNamespace(content=None)) == ""
    assert _extract_token_text(None) == ""


def test_to_json_passes_through_plain_dicts_unchanged():
    assert json.loads(_to_json({"category": "billing"})) == {"category": "billing"}


def test_to_json_formats_a_message_object_instead_of_dumping_its_repr():
    message = _FakeAIMessage(content="drafting the report")
    payload = json.loads(_to_json({"model": {"messages": [message]}}))

    assert payload == {"model": {"messages": [{"role": "_FakeAIMessage", "content": "drafting the report"}]}}
    # the point of the fix: none of the noisy internals leak into the client payload
    assert "response_metadata" not in _to_json({"model": message})
    assert "lc_run--" not in _to_json({"model": message})


def test_to_json_includes_tool_calls_when_present():
    message = _FakeAIMessage(content="", tool_calls=[{"name": "classify_feedback", "args": {"text": "hi"}, "id": "call_1"}])
    payload = json.loads(_to_json({"model": message}))

    assert payload == {"model": {"role": "_FakeAIMessage", "content": "", "tool_calls": [{"name": "classify_feedback", "args": {"text": "hi"}}]}}


def test_is_middleware_bookkeeping_true_for_any_middleware_hook():
    assert _is_middleware_bookkeeping({"SkillsMiddleware.before_agent": {"skills_metadata": []}})
    assert _is_middleware_bookkeeping({"MemoryMiddleware.before_agent": {"memory_contents": {}}})
    assert _is_middleware_bookkeeping({"HumanInTheLoopMiddleware.after_model": None})
    assert _is_middleware_bookkeeping({"PatchToolCallsMiddleware.before_agent": None})


def test_is_middleware_bookkeeping_false_for_real_graph_nodes():
    assert not _is_middleware_bookkeeping({"model": {"messages": []}})
    assert not _is_middleware_bookkeeping({"tools": {"messages": []}})


def test_is_middleware_bookkeeping_false_for_non_dict_or_multi_key_data():
    assert not _is_middleware_bookkeeping({"__interrupt__": [], "model": {}})
    assert not _is_middleware_bookkeeping(None)
    assert not _is_middleware_bookkeeping([])


def test_is_ai_message_chunk_true_only_for_ai_type():
    assert _is_ai_message_chunk(SimpleNamespace(type="ai"))
    assert not _is_ai_message_chunk(SimpleNamespace(type="tool"))
    assert not _is_ai_message_chunk(SimpleNamespace(type="human"))
    assert not _is_ai_message_chunk(None)
