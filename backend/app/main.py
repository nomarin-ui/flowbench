"""Flowbench API entry point."""

import multiprocessing
import multiprocessing.connection
import os
import threading

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.routes import create_router
from app.settings import Settings


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    app = FastAPI(title="Flowbench API", version="0.1.0")
    app.include_router(create_router(settings))
    if settings.static_dir is not None:
        # npm run demo: the built frontend on the same port as the API. Mounted last, so the
        # API routes (and /docs) come first. The app only uses the URL hash, so / is enough.
        app.mount("/", StaticFiles(directory=settings.static_dir, html=True), name="web")
    return app


def exit_with_parent() -> bool:
    """Stop this process as soon as the process that started it is gone.

    `uvicorn --reload` (npm run dev) serves from a child of the reloader process. On Windows
    that child keeps running, and keeps port 8000, when the reloader is killed (a closed
    terminal, a killed process tree), so an old server keeps answering. Only applies when this
    process was started by multiprocessing; returns whether it is watching.
    """
    parent = multiprocessing.parent_process()
    if parent is None:
        return False

    def watch() -> None:
        multiprocessing.connection.wait([parent.sentinel])
        os._exit(0)

    threading.Thread(target=watch, name="exit-with-parent", daemon=True).start()
    return True


exit_with_parent()
app = create_app()
