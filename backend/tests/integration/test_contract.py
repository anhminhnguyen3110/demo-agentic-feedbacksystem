"""Contract tests: play the API exactly as frontend/src/api/client.ts consumes it and
assert response shapes match the TypeScript types field-for-field (exact key sets, not
just "the fields I expect are present"). Business logic is covered elsewhere
(test_feedback_api.py); this file only exists to catch backend/frontend contract drift.
"""

import pytest
from langgraph.pregel.main import GraphOutput

from src.modules.feedback.seed_data import seed

# Mirrors frontend/src/api/client.ts
SUBMIT_RESPONSE_KEYS = {"id", "status"}
FEEDBACK_DETAIL_KEYS = {
    "id",
    "status",
    "report",
    "created_at",
    "channel",
    "text",
    "customer_id",
    "customer_email",
    "category",
    "urgency",
    "confidence",
    "auto_mode",
}
AGENT_ACTION_KEYS = {"id", "action_type", "detail", "policy_reference", "created_at"}
FEEDBACK_REPORT_KEYS = {
    "summary",
    "category",
    "urgency",
    "customer_context",
    "policy_references",
    "suggested_actions",
    "confidence",
    "needs_human_review",
}
ATTACHMENT_KEYS = {"id", "filename", "mime_type", "extracted_text"}

_REPORT = {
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
    def __init__(
        self,
        captured_reports,
        captured_classifications,
        produce_report_on_resume: bool,
        pause_again_on_resume: bool = False,
    ):
        self._captured_reports = captured_reports
        self._captured_classifications = captured_classifications
        self._produce_report_on_resume = produce_report_on_resume
        self._pause_again_on_resume = pause_again_on_resume

    async def astream(self, *args, **kwargs):
        self._captured_classifications.append({"category": "billing_complaint", "urgency": "medium", "confidence": 0.9})
        yield {"type": "updates", "ns": None, "data": {"__interrupt__": [{"value": {"action_requests": []}}]}}

    async def ainvoke(self, *args, **kwargs):
        if self._produce_report_on_resume:
            self._captured_reports.append(dict(_REPORT))
        # record_action is gated exactly like generate_report: approving the report can
        # resume straight into a second interrupt, which review() must not mistake for
        # "done" - see GraphOutput.interrupts, the real contract for ainvoke(version="v2").
        interrupts = ("record_action-pending",) if self._pause_again_on_resume else ()
        return GraphOutput(value={"messages": []}, interrupts=interrupts)


def _patch_agent(monkeypatch, produce_report_on_resume: bool, pause_again_on_resume: bool = False):
    captured_reports: list[dict] = []
    captured_classifications: list[dict] = []

    def _build_agent(session, checkpointer, **kwargs):
        return (
            _FakeAgent(captured_reports, captured_classifications, produce_report_on_resume, pause_again_on_resume),
            captured_reports,
            captured_classifications,
        )

    monkeypatch.setattr("src.modules.feedback.service.build_agent", _build_agent)


@pytest.fixture
def patch_approve_agent(monkeypatch):
    _patch_agent(monkeypatch, produce_report_on_resume=True)


@pytest.fixture
def patch_reject_agent(monkeypatch):
    _patch_agent(monkeypatch, produce_report_on_resume=False)


@pytest.fixture
def patch_agent_with_pending_action(monkeypatch):
    """generate_report and record_action are both HITL-gated; approving the report can
    resume the graph straight into record_action's own interrupt."""
    _patch_agent(monkeypatch, produce_report_on_resume=True, pause_again_on_resume=True)


async def _submit(client, **overrides):
    data = {"customer_id": "1", "channel": "email", "text": "duplicate charge on my invoice"}
    data.update(overrides)
    response = await client.post("/api/v1/feedback", data=data)
    assert response.status_code == 200
    body = response.json()
    assert set(body.keys()) == SUBMIT_RESPONSE_KEYS
    assert isinstance(body["id"], int)
    assert isinstance(body["status"], str)
    return body["id"]


async def _stream_to_interrupt(client, submission_id):
    async with client.stream("GET", f"/api/v1/feedback/{submission_id}/stream") as stream_response:
        assert stream_response.status_code == 200
        assert stream_response.headers["content-type"].startswith("text/event-stream")
        [chunk async for chunk in stream_response.aiter_text()]


@pytest.mark.asyncio
async def test_contract_happy_path_approve(client, db_session, patch_approve_agent):
    await seed(db_session)
    submission_id = await _submit(client)
    await _stream_to_interrupt(client, submission_id)

    detail = (await client.get(f"/api/v1/feedback/{submission_id}")).json()
    assert set(detail.keys()) == FEEDBACK_DETAIL_KEYS
    assert detail["status"] == "awaiting_review"
    assert detail["report"] is None

    review_response = await client.post(f"/api/v1/feedback/{submission_id}/review", json={"type": "approve"})
    assert review_response.status_code == 200
    review_body = review_response.json()
    assert set(review_body.keys()) == FEEDBACK_DETAIL_KEYS
    assert review_body["status"] == "completed"
    assert set(review_body["report"].keys()) == FEEDBACK_REPORT_KEYS
    assert isinstance(review_body["report"]["policy_references"], list)
    assert isinstance(review_body["report"]["suggested_actions"], list)
    assert isinstance(review_body["report"]["confidence"], float)
    assert isinstance(review_body["report"]["needs_human_review"], bool)

    attachments = await client.get(f"/api/v1/feedback/{submission_id}/attachments")
    assert attachments.status_code == 200
    assert attachments.json() == []


@pytest.mark.asyncio
async def test_contract_approving_report_can_pause_again_for_record_action(
    client, db_session, patch_agent_with_pending_action
):
    """generate_report and record_action are both gated. Approving the first must not be
    mistaken for "done" if the resumed run immediately pauses again at the second - this
    was confirmed live: a second real approval executed record_action correctly (a row
    landed in agent_actions) but the endpoint still reported "failed", because each
    review() call builds a fresh agent closure and the report captured on the first
    resume was never persisted, so the second resume's empty closure looked like a
    no-op reject. The report itself must already be visible at this pause too - the
    officer approving record_action should see what they already signed off on."""
    await seed(db_session)
    submission_id = await _submit(client)
    await _stream_to_interrupt(client, submission_id)

    review_response = await client.post(f"/api/v1/feedback/{submission_id}/review", json={"type": "approve"})
    assert review_response.status_code == 200
    body = review_response.json()
    assert body["status"] == "awaiting_review"
    assert body["report"] == _REPORT

    # and the submission is actually still reviewable, not stuck, with the report
    # persisted where a second review() call (a fresh agent closure) can find it
    detail = (await client.get(f"/api/v1/feedback/{submission_id}")).json()
    assert detail["status"] == "awaiting_review"
    assert detail["report"] == _REPORT


@pytest.mark.asyncio
async def test_contract_second_approval_completes_using_the_persisted_report(client, db_session, monkeypatch):
    """Continuation of the chained-interrupt scenario above: once the run pauses again at
    record_action, a second approval that reaches a real end node (no more interrupts, and
    this resume's own fresh closure produces no new report - record_action isn't
    generate_report) must still complete using the report persisted by the first
    approval, not treat the empty closure as "no report -> reject/fail"."""
    await seed(db_session)
    submission_id = await _submit(client)

    _patch_agent(monkeypatch, produce_report_on_resume=True, pause_again_on_resume=True)
    await _stream_to_interrupt(client, submission_id)
    first = await client.post(f"/api/v1/feedback/{submission_id}/review", json={"type": "approve"})
    assert first.json()["status"] == "awaiting_review"

    _patch_agent(monkeypatch, produce_report_on_resume=False, pause_again_on_resume=False)
    second = await client.post(f"/api/v1/feedback/{submission_id}/review", json={"type": "approve"})
    assert second.status_code == 200
    body = second.json()
    assert body["status"] == "completed"
    assert body["report"] == _REPORT


@pytest.mark.asyncio
async def test_contract_reject_path_report_key_present_but_null(client, db_session, patch_reject_agent):
    """review() must always return a "report" key (never omit it) - the frontend
    type is `FeedbackReport | null`, so an absent key would deserialize as
    `undefined`, not `null`, and break a strict `"report" in body` check."""
    await seed(db_session)
    submission_id = await _submit(client)
    await _stream_to_interrupt(client, submission_id)

    review_response = await client.post(f"/api/v1/feedback/{submission_id}/review", json={"type": "reject"})
    assert review_response.status_code == 200
    body = review_response.json()
    assert set(body.keys()) == FEEDBACK_DETAIL_KEYS
    assert body["status"] == "rejected"
    assert body["report"] is None


@pytest.mark.asyncio
async def test_contract_reviewing_resolved_submission_is_409(client, db_session, patch_approve_agent):
    await seed(db_session)
    submission_id = await _submit(client)
    await _stream_to_interrupt(client, submission_id)
    await client.post(f"/api/v1/feedback/{submission_id}/review", json={"type": "approve"})

    conflict_response = await client.post(f"/api/v1/feedback/{submission_id}/review", json={"type": "approve"})
    assert conflict_response.status_code == 409
    assert isinstance(conflict_response.json()["detail"], str)


@pytest.mark.asyncio
async def test_contract_invalid_review_type_is_422_not_500(client, db_session, patch_approve_agent):
    await seed(db_session)
    submission_id = await _submit(client)
    await _stream_to_interrupt(client, submission_id)

    response = await client.post(f"/api/v1/feedback/{submission_id}/review", json={"type": "bogus"})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_contract_missing_submission_errors_have_string_detail(client, db_session):
    for response in [
        await client.get("/api/v1/feedback/999999"),
        await client.get("/api/v1/feedback/999999/stream"),
        await client.get("/api/v1/feedback/999999/attachments"),
        await client.post("/api/v1/feedback/999999/review", json={"type": "approve"}),
    ]:
        assert response.status_code == 404
        assert isinstance(response.json()["detail"], str)


@pytest.mark.asyncio
async def test_contract_attachment_shape_matches_frontend_type(client, db_session, patch_approve_agent):
    await seed(db_session)
    submit_response = await client.post(
        "/api/v1/feedback",
        data={"customer_id": "1", "channel": "email", "text": "see attached invoice"},
        files={"files": ("invoice.txt", b"duplicate charge, please refund", "text/plain")},
    )
    submission_id = submit_response.json()["id"]

    attachments = (await client.get(f"/api/v1/feedback/{submission_id}/attachments")).json()
    assert len(attachments) == 1
    assert set(attachments[0].keys()) == ATTACHMENT_KEYS
    assert isinstance(attachments[0]["id"], int)
    attachment_id = attachments[0]["id"]

    content_response = await client.get(f"/api/v1/feedback/{submission_id}/attachments/{attachment_id}/content")
    assert content_response.status_code == 200
    assert content_response.content == b"duplicate charge, please refund"


@pytest.mark.asyncio
async def test_contract_list_and_batch_run_shapes(client, db_session, patch_approve_agent):
    await seed(db_session)
    id_a = await _submit(client)
    id_b = await _submit(client)

    list_body = (await client.get("/api/v1/feedback")).json()
    assert isinstance(list_body, list)
    assert set(list_body[0].keys()) == FEEDBACK_DETAIL_KEYS

    batch_response = await client.post("/api/v1/feedback/batch-run", json={"submission_ids": [id_a, id_b]})
    assert batch_response.status_code == 200
    batch_body = batch_response.json()
    assert set(batch_body.keys()) == {"results", "rollup"}
    assert set(batch_body["results"][0].keys()) == {"id", "status"}
    assert isinstance(batch_body["rollup"], dict)
