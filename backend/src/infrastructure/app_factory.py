from contextlib import asynccontextmanager

from fastapi import FastAPI

from src.infrastructure.checkpoint import checkpointer_lifespan
from src.interfaces.api.v1.router import api_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with checkpointer_lifespan() as checkpointer:
        app.state.checkpointer = checkpointer
        yield


def create_app() -> FastAPI:
    app = FastAPI(title="Agentic Feedback System", lifespan=lifespan)
    app.include_router(api_router, prefix="/api/v1")

    @app.middleware("http")
    async def add_security_headers(request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    return app
