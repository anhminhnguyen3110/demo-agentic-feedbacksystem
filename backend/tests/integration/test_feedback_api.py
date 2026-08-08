import asyncio

import pytest
from langgraph.pregel.main import GraphOutput

from src.modules.feedback.seed_data import seed


class _FakeAgent:
    def __init__(self, captured_reports, captured_classifications):
        self._captured_reports = captured_reports
        self._captured_classifications = captured_classifications
        self.astream_calls = 0
        self.ainvoke_calls = 0

    async def astream(self, *args, **kwargs):
        self.astream_calls += 1
        self._captured_classifications.append({"category": "billing_complaint", "urgency": "medium", "confidence": 0.9})
        yield {"type": "updates", "ns": None, "data": {"model": {"messages": []}}}
        yield {"type": "updates", "ns": None, "data": {"__interrupt__": [{"value": {"action_requests": []}}]}}

    async def ainvoke(self, *args, **kwargs):
        self.ainvoke_calls += 1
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
        return GraphOutput(value={"messages": []}, interrupts=())


class _FailingAgent:
    async def astream(self, *args, **kwargs):
        raise RuntimeError("LLM provider unavailable")
        yield  # pragma: no cover - makes this an async generator


@pytest.fixture
def patch_failing_agent(monkeypatch):
    def _build_agent(session, checkpointer, **kwargs):
        return _FailingAgent(), [], []

    monkeypatch.setattr("src.modules.feedback.service.build_agent", _build_agent)


@pytest.fixture
def patch_agent(monkeypatch):
    captured_reports = []
    captured_classifications = []
    fakes = []

    def _build_agent(session, checkpointer, **kwargs):
        fake = _FakeAgent(captured_reports, captured_classifications)
        fakes.append(fake)
        return fake, captured_reports, captured_classifications

    monkeypatch.setattr("src.modules.feedback.service.build_agent", _build_agent)
    return fakes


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
    assert body["status"] == "queued"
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
async def test_stream_marks_submission_failed_when_agent_raises(client, db_session, patch_failing_agent):
    await seed(db_session)

    submit_response = await client.post(
        "/api/v1/feedback",
        data={"customer_id": "3", "channel": "email", "text": "I was charged twice"},
    )
    submission_id = submit_response.json()["id"]

    async with client.stream("GET", f"/api/v1/feedback/{submission_id}/stream") as stream_response:
        assert stream_response.status_code == 200
        chunks = [chunk async for chunk in stream_response.aiter_text()]
    assert any("event: error" in chunk for chunk in chunks)

    get_response = await client.get(f"/api/v1/feedback/{submission_id}")
    assert get_response.json()["status"] == "failed"


@pytest.mark.asyncio
async def test_submit_with_empty_file_part_is_not_rejected(client, db_session, patch_agent):
    await seed(db_session)

    # Browsers send a phantom empty file part (empty filename, empty bytes) for an
    # unselected optional <input type="file">; the server must treat it as "no file".
    response = await client.post(
        "/api/v1/feedback",
        data={"customer_id": "3", "channel": "email", "text": "feedback with no attachment"},
        files={"files": ("", b"", "application/octet-stream")},
    )
    assert response.status_code == 200, response.json()


@pytest.mark.asyncio
async def test_submit_with_nonexistent_customer_id_is_not_a_server_error(client, db_session, patch_agent):
    """customer_id is the id the SUBMITTER claims, not a verified reference - the
    assessment explicitly requires handling a submission whose customer_id matches no
    real customer (get_customer_profile returns found=false). A stray FK constraint on
    the column previously 500'd on exactly this, before the agent ever got to run -
    confirmed live, and it's also the frontend's own "missing customer record" sample."""
    await seed(db_session)

    response = await client.post(
        "/api/v1/feedback",
        data={"customer_id": "87", "channel": "web_form", "text": "the export button throws a 500 error"},
    )

    assert response.status_code == 200, response.json()


@pytest.mark.asyncio
async def test_submit_records_auto_mode_flag(client, db_session, patch_agent):
    await seed(db_session)

    auto = await client.post(
        "/api/v1/feedback",
        data={"customer_id": "3", "channel": "email", "text": "auto", "auto_mode": "true"},
    )
    reviewed = await client.post(
        "/api/v1/feedback",
        data={"customer_id": "3", "channel": "email", "text": "reviewed"},
    )

    by_id = {item["id"]: item for item in (await client.get("/api/v1/feedback")).json()}
    assert by_id[auto.json()["id"]]["auto_mode"] is True
    assert by_id[reviewed.json()["id"]]["auto_mode"] is False


@pytest.mark.asyncio
async def test_agent_actions_endpoint_returns_recorded_actions(client, db_session, patch_agent):
    from src.modules.feedback import crud

    await seed(db_session)
    submit = await client.post(
        "/api/v1/feedback",
        data={"customer_id": "3", "channel": "email", "text": "billed twice"},
    )
    submission_id = submit.json()["id"]
    await crud.create_agent_action(
        db_session, submission_id, "issue_refund", "Refund the duplicate charge.", "Refund Policy"
    )

    response = await client.get(f"/api/v1/feedback/{submission_id}/actions")

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 1
    assert body[0]["action_type"] == "issue_refund"
    assert body[0]["policy_reference"] == "Refund Policy"

    assert (await client.get("/api/v1/feedback/999999/actions")).status_code == 404


@pytest.mark.asyncio
async def test_stream_missing_submission_returns_404(client, db_session):
    response = await client.get("/api/v1/feedback/999999/stream")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_submit_rejects_unsupported_file_type(client, db_session, patch_agent):
    await seed(db_session)

    response = await client.post(
        "/api/v1/feedback",
        data={"customer_id": "3", "channel": "email", "text": "feedback"},
        files={"files": ("archive.zip", b"PK\x03\x04", "application/zip")},
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_review_twice_does_not_resume_completed_thread(client, db_session, patch_agent):
    fakes = patch_agent
    await seed(db_session)

    submit_response = await client.post(
        "/api/v1/feedback",
        data={"customer_id": "3", "channel": "email", "text": "I was charged twice"},
        files={"files": ("note.txt", b"extra context", "text/plain")},
    )
    submission_id = submit_response.json()["id"]

    async with client.stream("GET", f"/api/v1/feedback/{submission_id}/stream") as stream_response:
        [chunk async for chunk in stream_response.aiter_text()]

    first_review = await client.post(f"/api/v1/feedback/{submission_id}/review", json={"type": "approve"})
    assert first_review.status_code == 200
    assert first_review.json()["status"] == "completed"

    # stream_run built one fake agent, the first review built a second one.
    assert len(fakes) == 2
    review_fake = fakes[1]
    assert review_fake.ainvoke_calls == 1

    second_review = await client.post(f"/api/v1/feedback/{submission_id}/review", json={"type": "approve"})
    assert second_review.status_code == 409

    # guard must stop the second call before it ever builds/resumes a new agent
    assert len(fakes) == 2
    assert review_fake.ainvoke_calls == 1


@pytest.mark.asyncio
async def test_stream_twice_after_interrupt_does_not_rerun_agent(client, db_session, patch_agent):
    fakes = patch_agent
    await seed(db_session)

    submit_response = await client.post(
        "/api/v1/feedback",
        data={"customer_id": "3", "channel": "email", "text": "I was charged twice"},
        files={"files": ("note.txt", b"extra context", "text/plain")},
    )
    submission_id = submit_response.json()["id"]

    async with client.stream("GET", f"/api/v1/feedback/{submission_id}/stream") as stream_response:
        [chunk async for chunk in stream_response.aiter_text()]

    async with client.stream("GET", f"/api/v1/feedback/{submission_id}/stream") as stream_response:
        assert stream_response.status_code == 200
        chunks = [chunk async for chunk in stream_response.aiter_text()]

    assert any("awaiting_review" in chunk for chunk in chunks)
    assert len(fakes) == 1
    assert fakes[0].astream_calls == 1


@pytest.mark.asyncio
async def test_stream_reconnect_while_in_flight_does_not_rerun_agent(client, db_session, patch_agent):
    """A reload/duplicate-tab reconnect while status is still "processing" (not yet
    awaiting_review) must not start a second concurrent agent run against the same
    checkpoint thread - this was reproduced live against a real LLM run (a browser
    navigating away and back got a submission stuck in a tool-call retry loop). The
    fix: the agent run is a detached asyncio.Task (service._RUNNING_TASKS) that a
    reconnect attaches to as an extra subscriber rather than restarting - simulate an
    already-running task directly and confirm build_agent is never reached by the
    reconnecting stream_run() call, and that it still receives that task's output."""
    fakes = patch_agent
    await seed(db_session)

    submit_response = await client.post(
        "/api/v1/feedback",
        data={"customer_id": "3", "channel": "email", "text": "I was charged twice"},
    )
    submission_id = submit_response.json()["id"]

    from src.modules.feedback import service as service_module

    async def _fake_already_running_task():
        # Long enough that stream_run's "is a task already running" check (below) sees
        # this task mid-flight rather than already .done() - a real agent run takes
        # seconds to minutes, so this is nowhere close to a realistic race.
        await asyncio.sleep(0.2)
        service_module._broadcast(submission_id, "event: updates\ndata: {}\n\n")
        service_module._broadcast(submission_id, None)

    service_module._RUNNING_TASKS[submission_id] = asyncio.create_task(_fake_already_running_task())
    try:
        async with client.stream("GET", f"/api/v1/feedback/{submission_id}/stream") as stream_response:
            chunks = [chunk async for chunk in stream_response.aiter_text()]
    finally:
        service_module._RUNNING_TASKS.pop(submission_id, None)

    assert any("event: updates" in chunk for chunk in chunks)
    assert len(fakes) == 0  # build_agent must never be reached while already in flight


@pytest.mark.asyncio
async def test_list_and_fetch_attachment_content(client, db_session, patch_agent):
    await seed(db_session)

    submit_response = await client.post(
        "/api/v1/feedback",
        data={"customer_id": "3", "channel": "email", "text": "see attached"},
        files={"files": ("note.txt", b"extra context", "text/plain")},
    )
    submission_id = submit_response.json()["id"]

    list_response = await client.get(f"/api/v1/feedback/{submission_id}/attachments")
    assert list_response.status_code == 200
    attachments = list_response.json()
    assert len(attachments) == 1
    assert attachments[0]["filename"] == "note.txt"
    assert attachments[0]["extracted_text"] == "extra context"
    attachment_id = attachments[0]["id"]

    content_response = await client.get(f"/api/v1/feedback/{submission_id}/attachments/{attachment_id}/content")
    assert content_response.status_code == 200
    assert content_response.content == b"extra context"
    assert content_response.headers["content-type"].startswith("text/plain")

    missing_response = await client.get(f"/api/v1/feedback/{submission_id}/attachments/999999/content")
    assert missing_response.status_code == 404


@pytest.mark.asyncio
async def test_list_feedback_returns_summary_fields_for_all_submissions(client, db_session, patch_agent):
    await seed(db_session)

    submit_response = await client.post(
        "/api/v1/feedback",
        data={"customer_id": "3", "channel": "email", "text": "I was charged twice"},
    )
    submission_id = submit_response.json()["id"]

    list_response = await client.get("/api/v1/feedback")
    assert list_response.status_code == 200
    items = list_response.json()
    assert len(items) == 1
    item = items[0]
    assert item["id"] == submission_id
    assert item["status"] == "queued"
    assert item["customer_email"] == "carla.reyes@example.com"
    assert item["category"] is None  # not yet triaged


@pytest.mark.asyncio
async def test_batch_run_processes_queued_submissions_and_returns_rollup(client, db_session, patch_agent):
    await seed(db_session)

    ids = []
    for _ in range(2):
        response = await client.post(
            "/api/v1/feedback",
            data={"customer_id": "3", "channel": "email", "text": "I was charged twice"},
        )
        ids.append(response.json()["id"])

    batch_response = await client.post("/api/v1/feedback/batch-run", json={"submission_ids": ids})
    assert batch_response.status_code == 200
    body = batch_response.json()
    assert {r["id"] for r in body["results"]} == set(ids)
    assert all(r["status"] == "awaiting_review" for r in body["results"])
    assert body["rollup"] == {"awaiting_review": 2}

    list_response = await client.get("/api/v1/feedback")
    statuses = {item["id"]: item["status"] for item in list_response.json()}
    assert all(statuses[i] == "awaiting_review" for i in ids)


@pytest.mark.asyncio
async def test_review_survives_caller_cancellation(client, db_session, postgres_container, patch_agent, monkeypatch):
    """review() must not be cancelled by whatever HTTP request triggered it - resuming
    through record_action's own interrupt can take minutes, and a client
    timeout/disconnect must not corrupt the resume mid-flight. Reproduced live: this
    repo's own demo-seeding script's 60s client timeout left a submission "failed" while
    the resume had made further checkpointed progress in the background."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from src.modules.feedback import service as service_module

    await seed(db_session)
    submit_response = await client.post(
        "/api/v1/feedback",
        data={"customer_id": "3", "channel": "email", "text": "I was charged twice"},
    )
    submission_id = submit_response.json()["id"]
    async with client.stream("GET", f"/api/v1/feedback/{submission_id}/stream") as stream_response:
        [chunk async for chunk in stream_response.aiter_text()]

    proceed = asyncio.Event()
    captured_reports: list[dict] = []

    class _SlowFakeAgent:
        async def ainvoke(self, *args, **kwargs):
            await proceed.wait()  # simulates the minutes-long real resume
            captured_reports.append(dict(_REPORT_STUB))
            return GraphOutput(value={"messages": []}, interrupts=())

    monkeypatch.setattr(
        "src.modules.feedback.service.build_agent",
        lambda session, checkpointer, **kwargs: (_SlowFakeAgent(), captured_reports, []),
    )

    background_engine = create_async_engine(postgres_container.get_connection_url())
    service = service_module.FeedbackService(
        db_session, checkpointer=None, store=None,
        session_factory=async_sessionmaker(background_engine, expire_on_commit=False),
    )
    try:
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(service.review(submission_id, {"type": "approve"}), timeout=1.0)

        # the caller was cancelled, but the resume must still be running server-side
        task = service_module._RUNNING_TASKS.get(submission_id)
        assert task is not None and not task.done()

        proceed.set()
        result = await task
        assert result["status"] == "completed"

        detail = await client.get(f"/api/v1/feedback/{submission_id}")
        assert detail.json()["status"] == "completed"
    finally:
        await background_engine.dispose()


_REPORT_STUB = {
    "summary": "s",
    "category": "billing_complaint",
    "urgency": "medium",
    "customer_context": "cc",
    "policy_references": [],
    "suggested_actions": [],
    "confidence": 0.9,
    "needs_human_review": False,
}
