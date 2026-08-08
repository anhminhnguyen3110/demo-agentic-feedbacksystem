import pytest

from src.modules.feedback.agent.tools import build_tools
from src.modules.feedback.seed_data import seed


class _UnusedLLM:
    def with_structured_output(self, schema):
        raise AssertionError("classify_feedback not exercised in this test")


@pytest.mark.asyncio
async def test_get_customer_profile_tool_found_and_not_found(db_session):
    await seed(db_session)
    found_tools, _, _ = build_tools(session=db_session, classifier_llm=_UnusedLLM(), customer_id=1)
    found_tool = next(t for t in found_tools if t.name == "get_customer_profile")
    found = await found_tool.ainvoke({})

    missing_tools, _, _ = build_tools(session=db_session, classifier_llm=_UnusedLLM(), customer_id=999)
    missing_tool = next(t for t in missing_tools if t.name == "get_customer_profile")
    missing = await missing_tool.ainvoke({})

    assert found["found"] is True
    assert len(found["tickets"]) >= 1
    assert len(found["orders"]) >= 1
    assert found["orders"][0]["product_name"] == "Pro Plan Annual"
    assert missing == {"found": False}


@pytest.mark.asyncio
async def test_get_customer_profile_tool_with_no_customer_id_bound(db_session):
    await seed(db_session)
    tools, _, _ = build_tools(session=db_session, classifier_llm=_UnusedLLM())
    tool = next(t for t in tools if t.name == "get_customer_profile")

    result = await tool.ainvoke({})

    assert result == {"found": False}


@pytest.mark.asyncio
async def test_get_policy_tool_returns_grounded_content(db_session):
    await seed(db_session)
    tools, _captured_reports, _captured_classifications = build_tools(session=db_session, classifier_llm=_UnusedLLM())
    tool = next(t for t in tools if t.name == "get_policy")

    result = await tool.ainvoke({"query": "duplicate charge"})

    assert result["found"] is True
    assert len(result["policies"]) >= 1
