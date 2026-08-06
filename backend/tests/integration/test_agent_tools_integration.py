import pytest

from src.modules.feedback.agent.tools import build_tools
from src.modules.feedback.seed_data import seed


class _UnusedLLM:
    def with_structured_output(self, schema):
        raise AssertionError("classify_feedback not exercised in this test")


@pytest.mark.asyncio
async def test_get_customer_profile_tool_found_and_not_found(db_session):
    await seed(db_session)
    tools, _captured_reports = build_tools(session=db_session, classifier_llm=_UnusedLLM())
    tool = next(t for t in tools if t.name == "get_customer_profile")

    found = await tool.ainvoke({"customer_id": 1})
    missing = await tool.ainvoke({"customer_id": 999})

    assert found["found"] is True
    assert missing == {"found": False}


@pytest.mark.asyncio
async def test_get_policy_tool_returns_grounded_content(db_session):
    await seed(db_session)
    tools, _captured_reports = build_tools(session=db_session, classifier_llm=_UnusedLLM())
    tool = next(t for t in tools if t.name == "get_policy")

    result = await tool.ainvoke({"query": "duplicate charge"})

    assert result["found"] is True
    assert len(result["policies"]) >= 1
