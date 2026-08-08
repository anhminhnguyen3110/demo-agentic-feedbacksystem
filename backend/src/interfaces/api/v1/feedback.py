from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel

from src.infrastructure.dependencies import AsyncSessionDep, CheckpointerDep
from src.modules.feedback.attachments import validate_mime_type
from src.modules.feedback.service import FeedbackService

router = APIRouter(prefix="/feedback", tags=["feedback"])

MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB


class ReviewRequest(BaseModel):
    type: str
    edited_action: dict | None = None
    message: str | None = None


def get_feedback_service(session: AsyncSessionDep, checkpointer: CheckpointerDep) -> FeedbackService:
    return FeedbackService(session, checkpointer)


FeedbackServiceDep = Annotated[FeedbackService, Depends(get_feedback_service)]


@router.post("")
async def submit_feedback(
    service: FeedbackServiceDep,
    customer_id: Annotated[int | None, Form()] = None,
    channel: Annotated[str, Form()] = "email",
    text: Annotated[str, Form()] = "",
    files: Annotated[list[UploadFile], File()] = [],  # noqa: B006 - FastAPI never mutates this default
) -> dict:
    parsed_files: list[tuple[str, str, bytes]] = []
    for upload in files:
        mime_type = upload.content_type or "application/octet-stream"
        if not validate_mime_type(mime_type):
            raise HTTPException(status_code=400, detail=f"unsupported file type: {mime_type}")
        content = await upload.read(MAX_UPLOAD_BYTES + 1)
        if len(content) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail=f"file exceeds {MAX_UPLOAD_BYTES} byte limit")
        parsed_files.append((upload.filename or "file", mime_type, content))
    return await service.create(customer_id, channel, text, parsed_files)


@router.get("/{submission_id}/stream")
async def stream_feedback(submission_id: int, service: FeedbackServiceDep) -> StreamingResponse:
    return StreamingResponse(service.stream_run(submission_id), media_type="text/event-stream")


@router.get("/{submission_id}")
async def get_feedback(submission_id: int, service: FeedbackServiceDep) -> dict:
    result = await service.get(submission_id)
    if result is None:
        raise HTTPException(status_code=404, detail="not found")
    return result


@router.post("/{submission_id}/review")
async def review_feedback(submission_id: int, payload: ReviewRequest, service: FeedbackServiceDep) -> dict:
    decision = payload.model_dump(exclude_none=True)
    result = await service.review(submission_id, decision)
    if result is None:
        raise HTTPException(status_code=404, detail="not found")
    return result


@router.get("/{submission_id}/attachments")
async def list_attachments(submission_id: int, service: FeedbackServiceDep) -> list[dict]:
    result = await service.list_attachments(submission_id)
    if result is None:
        raise HTTPException(status_code=404, detail="not found")
    return result


@router.get("/{submission_id}/attachments/{attachment_id}/content")
async def get_attachment_content(submission_id: int, attachment_id: int, service: FeedbackServiceDep) -> Response:
    result = await service.get_attachment_content(submission_id, attachment_id)
    if result is None:
        raise HTTPException(status_code=404, detail="not found")
    content, mime_type = result
    headers = {"Content-Disposition": "attachment"} if not mime_type.startswith("image/") else None
    return Response(content=content, media_type=mime_type, headers=headers)
