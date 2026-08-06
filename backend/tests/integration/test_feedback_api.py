import pytest
from httpx import ASGITransport, AsyncClient

from src.infrastructure.database.session import get_session
from src.interfaces.main import app
from src.modules.feedback.seed_data import seed

_FAKE_REPORT = {
    "summary": "Customer billed twice",
    "category": "billing_complaint",
    "urgency": "medium",
    "customer_context": "Silver tier",
    "policy_references": ["Billing Dispute Policy"],
    "suggested_actions": ["Refund duplicate charge"],
    "confidence": 0.9,
    "needs_human_review": False,
}


class _FakeAgent:
    async def ainvoke(self, payload, config=None):
        return {"messages": []}


@pytest.fixture
def patch_agent(monkeypatch):
    monkeypatch.setattr(
        "src.modules.feedback.service.build_agent",
        lambda session, llm=None: (_FakeAgent(), [_FAKE_REPORT], []),
    )


@pytest.fixture
async def client(db_session):
    async def override_get_session():
        yield db_session

    app.dependency_overrides[get_session] = override_get_session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_submit_get_and_review_feedback(client, db_session, patch_agent):
    await seed(db_session)

    submit_response = await client.post(
        "/api/v1/feedback", json={"customer_id": 3, "channel": "email", "text": "I was charged twice"}
    )
    assert submit_response.status_code == 200
    body = submit_response.json()
    assert body["report"]["category"] == "billing_complaint"
    submission_id = body["id"]

    get_response = await client.get(f"/api/v1/feedback/{submission_id}")
    assert get_response.status_code == 200
    assert get_response.json()["report"]["category"] == "billing_complaint"

    review_response = await client.post(f"/api/v1/feedback/{submission_id}/review", json={"decision": "approved"})
    assert review_response.status_code == 200
    assert review_response.json()["status"] == "approved"

    missing_response = await client.get("/api/v1/feedback/999999")
    assert missing_response.status_code == 404
