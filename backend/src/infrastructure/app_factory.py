from fastapi import FastAPI

from src.interfaces.api.v1.router import api_router


def create_app() -> FastAPI:
    app = FastAPI(title="Agentic Feedback System")
    app.include_router(api_router, prefix="/api/v1")
    return app
