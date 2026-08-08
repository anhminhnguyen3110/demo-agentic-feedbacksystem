import pytest

from src.modules.feedback import crud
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
async def test_record_action_tool_persists_to_the_database(db_session):
    """The write tool must actually land a row - this is the only agent tool with a
    side effect outside its own report, which is why it is HITL-gated."""
    await seed(db_session)
    submission = await crud.create_feedback_submission(
        db_session, customer_id=3, channel="email", text="billed twice"
    )
    tools, _, _ = build_tools(
        session=db_session, classifier_llm=_UnusedLLM(), submission_id=submission.id
    )
    tool = next(t for t in tools if t.name == "record_action")

    result = await tool.ainvoke(
        {
            "action_type": "issue_refund",
            "detail": "Refund the duplicate March charge.",
            "policy_reference": "Billing Dispute Policy",
        }
    )

    assert result["recorded"] is True
    rows = await crud.get_agent_actions(db_session, submission.id)
    assert len(rows) == 1
    assert rows[0].action_type == "issue_refund"
    assert rows[0].policy_reference == "Billing Dispute Policy"


@pytest.mark.asyncio
async def test_record_action_tool_rejects_unknown_action_type(db_session):
    await seed(db_session)
    submission = await crud.create_feedback_submission(
        db_session, customer_id=3, channel="email", text="billed twice"
    )
    tools, _, _ = build_tools(
        session=db_session, classifier_llm=_UnusedLLM(), submission_id=submission.id
    )
    tool = next(t for t in tools if t.name == "record_action")

    result = await tool.ainvoke({"action_type": "wire_money_offshore", "detail": "nope"})

    assert result["recorded"] is False
    assert await crud.get_agent_actions(db_session, submission.id) == []


@pytest.mark.asyncio
async def test_get_policy_tool_returns_grounded_content(db_session):
    await seed(db_session)
    tools, _captured_reports, _captured_classifications = build_tools(session=db_session, classifier_llm=_UnusedLLM())
    tool = next(t for t in tools if t.name == "get_policy")

    result = await tool.ainvoke({"query": "duplicate charge"})

    assert result["found"] is True
    assert len(result["policies"]) >= 1
