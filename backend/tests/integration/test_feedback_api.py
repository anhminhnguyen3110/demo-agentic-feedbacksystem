import json

import pytest
from httpx import ASGITransport, AsyncClient

from src.infrastructure.database.session import get_session
from src.infrastructure.dependencies import get_checkpointer
from src.interfaces.main import app
from src.modules.feedback.seed_data import seed


class _FakeAgent:
    def __init__(self, captured_reports, captured_classifications):
        self._captured_reports = captured_reports
        self._captured_classifications = captured_classifications

    async def astream(self, *args, **kwargs):
        self._captured_classifications.append({"category": "billing_complaint", "urgency": "medium", "confidence": 0.9})
        yield {"type": "updates", "data": {"model": {"messages": []}}}
        yield {"type": "updates", "data": {"__interrupt__": [{"value": {"action_requests": []}}]}}

    async def ainvoke(self, *args, **kwargs):
        self._captured_reports.append(
            {
                "summary": "Customer billed twice",
                "category": "billing_complaint",
                "urgency": "medium",
                "customer_context": "Silver tier",
                "policy_references": ["Billing Dispute Policy"],
                "suggested_actions": ["Refund duplicate charge"],
                "confidence": 0.9,
                "needs_human_review": False,
            }
        )
        return {"messages": []}


@pytest.fixture
def patch_agent(monkeypatch):
    captured_reports = []
    captured_classifications = []

    def _build_agent(session, checkpointer, llm=None):
        return _FakeAgent(captured_reports, captured_classifications), captured_reports, captured_classifications

    monkeypatch.setattr("src.modules.feedback.service.build_agent", _build_agent)


@pytest.fixture
async def client(db_session):
    async def override_get_session():
        yield db_session

    async def override_get_checkpointer():
        return None

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[get_checkpointer] = override_get_checkpointer
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_submit_stream_review_flow(client, db_session, patch_agent):
    await seed(db_session)

    submit_response = await client.post(
        "/api/v1/feedback",
        data={"customer_id": "3", "channel": "email", "text": "I was charged twice"},
        files={"files": ("note.txt", b"extra context", "text/plain")},
    )
    assert submit_response.status_code == 200
    body = submit_response.json()
    assert body["status"] == "processing"
    submission_id = body["id"]

    async with client.stream("GET", f"/api/v1/feedback/{submission_id}/stream") as stream_response:
        assert stream_response.status_code == 200
        chunks = [chunk async for chunk in stream_response.aiter_text()]
    assert any("interrupt" in chunk for chunk in chunks)

    get_response = await client.get(f"/api/v1/feedback/{submission_id}")
    assert get_response.json()["status"] == "awaiting_review"

    review_response = await client.post(f"/api/v1/feedback/{submission_id}/review", json={"type": "approve"})
    assert review_response.status_code == 200
    review_body = review_response.json()
    assert review_body["status"] == "completed"
    assert review_body["report"]["category"] == "billing_complaint"

    missing_response = await client.get("/api/v1/feedback/999999")
    assert missing_response.status_code == 404


@pytest.mark.asyncio
async def test_submit_rejects_unsupported_file_type(client, db_session, patch_agent):
    await seed(db_session)

    response = await client.post(
        "/api/v1/feedback",
        data={"customer_id": "3", "channel": "email", "text": "feedback"},
        files={"files": ("archive.zip", b"PK\x03\x04", "application/zip")},
    )
    assert response.status_code == 400
