from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response, StreamingResponse

from src.infrastructure.dependencies import (
    AsyncSessionDep,
    CheckpointerDep,
    SessionFactoryDep,
    StoreDep,
)
from src.modules.feedback.attachments import validate_mime_type
from src.modules.feedback.schemas import (
    AgentActionResponse,
    AttachmentResponse,
    BatchRunRequest,
    BatchRunResponse,
    FeedbackDetailResponse,
    FeedbackSubmitResponse,
    ReviewRequest,
)
from src.modules.feedback.service import FeedbackService, SubmissionConflictError

router = APIRouter(prefix="/feedback", tags=["feedback"])

MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB


def get_feedback_service(
    session: AsyncSessionDep,
    checkpointer: CheckpointerDep,
    store: StoreDep,
    session_factory: SessionFactoryDep,
) -> FeedbackService:
    return FeedbackService(session, checkpointer, store, session_factory)


FeedbackServiceDep = Annotated[FeedbackService, Depends(get_feedback_service)]


def _or_404(result):
    if result is None:
        raise HTTPException(status_code=404, detail="not found")
    return result


@router.post("", response_model=FeedbackSubmitResponse)
async def submit_feedback(
    service: FeedbackServiceDep,
    customer_id: Annotated[int | None, Form()] = None,
    channel: Annotated[str, Form()] = "email",
    text: Annotated[str, Form()] = "",
    auto_mode: Annotated[bool, Form()] = False,
    files: Annotated[list[UploadFile | str], File()] = [],  # noqa: B006 - FastAPI never mutates this default
) -> dict:
    parsed_files: list[tuple[str, str, bytes]] = []
    for upload in files:
        # An unselected optional <input type="file"> sends a phantom empty part for
        # this field; Starlette coerces it to a bare "" string (not an UploadFile)
        # rather than failing request validation, so `list[UploadFile]` alone would
        # 422 on every no-attachment submission - accept `str` too and skip it here.
        if isinstance(upload, str) or upload.filename == "":
            continue
        mime_type = upload.content_type or "application/octet-stream"
        if not validate_mime_type(mime_type):
            raise HTTPException(status_code=400, detail=f"unsupported file type: {mime_type}")
        content = await upload.read(MAX_UPLOAD_BYTES + 1)
        if len(content) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail=f"file exceeds {MAX_UPLOAD_BYTES} byte limit")
        parsed_files.append((upload.filename or "file", mime_type, content))
    return await service.create(customer_id, channel, text, parsed_files, auto_mode=auto_mode)


@router.get("", response_model=list[FeedbackDetailResponse])
async def list_feedback(service: FeedbackServiceDep) -> list[dict]:
    return await service.list_submissions()


@router.post("/batch-run", response_model=BatchRunResponse)
async def batch_run_feedback(payload: BatchRunRequest, service: FeedbackServiceDep) -> dict:
    return await service.run_batch(payload.submission_ids)


@router.get("/{submission_id}/stream")
async def stream_feedback(submission_id: int, service: FeedbackServiceDep) -> StreamingResponse:
    _or_404(await service.get(submission_id))
    return StreamingResponse(service.stream_run(submission_id), media_type="text/event-stream")


@router.get("/{submission_id}", response_model=FeedbackDetailResponse)
async def get_feedback(submission_id: int, service: FeedbackServiceDep) -> dict:
    return _or_404(await service.get(submission_id))


@router.post("/{submission_id}/review", response_model=FeedbackDetailResponse)
async def review_feedback(submission_id: int, payload: ReviewRequest, service: FeedbackServiceDep) -> dict:
    decision = payload.model_dump(exclude_none=True)
    try:
        result = await service.review(submission_id, decision)
    except SubmissionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _or_404(result)


@router.get("/{submission_id}/actions", response_model=list[AgentActionResponse])
async def list_agent_actions(submission_id: int, service: FeedbackServiceDep) -> list[dict]:
    return _or_404(await service.list_actions(submission_id))


@router.get("/{submission_id}/attachments", response_model=list[AttachmentResponse])
async def list_attachments(submission_id: int, service: FeedbackServiceDep) -> list[dict]:
    return _or_404(await service.list_attachments(submission_id))


@router.get("/{submission_id}/attachments/{attachment_id}/content")
async def get_attachment_content(submission_id: int, attachment_id: int, service: FeedbackServiceDep) -> Response:
    content, mime_type = _or_404(await service.get_attachment_content(submission_id, attachment_id))
    headers = {"Content-Disposition": "attachment"} if not mime_type.startswith("image/") else None
    return Response(content=content, media_type=mime_type, headers=headers)
