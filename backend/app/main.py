from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI

from backend.app.adapters.sqlite_repository import SQLiteWorkspaceRepository
from backend.app.api.app import create_app


def build_runtime_app() -> FastAPI:
    db_path = Path(os.environ.get("THESIS_COMPANION_DB_PATH", ".thesis_companion.db"))
    raw_origins = os.environ.get(
        "THESIS_COMPANION_CORS_ORIGINS",
        "http://127.0.0.1:5173,http://localhost:5173",
    )
    origins = [origin.strip() for origin in raw_origins.split(",") if origin.strip()]
    repo = SQLiteWorkspaceRepository(db_path)
    return create_app(repo=repo, cors_origins=origins)


app = build_runtime_app()
