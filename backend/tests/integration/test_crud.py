import pytest

from src.modules.feedback import crud
from src.modules.feedback.embeddings import embed_text
from src.modules.feedback.seed_data import seed


@pytest.mark.asyncio
async def test_get_customer_profile_found_and_missing(db_session):
    await seed(db_session)

    found = await crud.get_customer_profile(db_session, 1)
    missing = await crud.get_customer_profile(db_session, 999)

    assert found is not None
    assert found.email == "amy.chen@example.com"
    assert len(found.tickets) == 1
    assert found.tickets[0].summary == "Late delivery on order #4821, resolved with partial refund"
    assert len(found.orders) == 1
    assert found.orders[0].product_name == "Pro Plan Annual"
    assert missing is None


@pytest.mark.asyncio
async def test_search_policies_returns_closest_match(db_session):
    await seed(db_session)

    results = await crud.search_policies(db_session, embed_text("duplicate charge refund"), top_k=1)

    assert len(results) == 1
    assert "Duplicate" in results[0].content or "duplicate" in results[0].content.lower()


@pytest.mark.asyncio
async def test_create_and_get_feedback_submission(db_session):
    submission = await crud.create_feedback_submission(db_session, customer_id=None, channel="email", text="test")
    fetched = await crud.get_feedback_submission(db_session, submission.id)

    assert fetched is not None
    assert fetched.text == "test"
    assert fetched.status == "processing"


@pytest.mark.asyncio
async def test_create_and_list_attachments(db_session):
    submission = await crud.create_feedback_submission(db_session, customer_id=None, channel="email", text="test")
    await crud.create_attachment(db_session, submission.id, "receipt.png", "image/png", f"{submission.id}/receipt.png", None)
    await crud.create_attachment(db_session, submission.id, "note.txt", "text/plain", f"{submission.id}/note.txt", "extracted body")

    attachments = await crud.get_attachments_for_submission(db_session, submission.id)

    assert len(attachments) == 2
    assert {a.filename for a in attachments} == {"receipt.png", "note.txt"}
