"""Flowbench API entry point."""

from fastapi import FastAPI

from app.api.routes import create_router
from app.settings import Settings


def create_app(settings: Settings | None = None) -> FastAPI:
    app = FastAPI(title="Flowbench API", version="0.1.0")
    app.include_router(create_router(settings or Settings.from_env()))
    return app


app = create_app()
