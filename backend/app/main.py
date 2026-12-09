"""Flowbench API entry point."""

from fastapi import FastAPI

app = FastAPI(title="Flowbench API", version="0.1.0")


@app.get("/api/health")
def health() -> dict[str, str]:
    """Liveness check used by the frontend and by tests."""
    return {"status": "ok"}
