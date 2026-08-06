from fastapi import APIRouter

from src.interfaces.api.v1.feedback import router as feedback_router

api_router = APIRouter()
api_router.include_router(feedback_router)


@api_router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
