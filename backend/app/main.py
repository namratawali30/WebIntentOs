from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.auth import router as auth_router
from app.api.executions import router as execution_router
from app.api.intents import router as intent_router
from app.api.workflows import router as workflow_router


app = FastAPI(
    title="WebIntentOS API",
    description="Intent-based workflow execution platform",
    version="1.1.0",
)

MOCK_SITE_DIRECTORY = (
    Path(__file__).resolve().parent / "mock_site"
)

app.mount(
    "/mock-operations",
    StaticFiles(
        directory=str(MOCK_SITE_DIRECTORY),
        html=True,
    ),
    name="mock-operations",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"],
)

app.include_router(auth_router)
app.include_router(intent_router)
app.include_router(workflow_router)
app.include_router(execution_router)


@app.get("/api/health")
async def health_check() -> dict[str, str]:
    return {
        "status": "healthy",
        "application": "WebIntentOS",
    }


@app.get("/")
async def root() -> dict[str, str]:
    return {
        "message": "Welcome to WebIntentOS"
    }