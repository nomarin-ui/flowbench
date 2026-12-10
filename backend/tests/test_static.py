"""Serving the built frontend from the API (npm run demo)."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from app.settings import Settings


def make_client(tmp_path: Path, static: bool) -> TestClient:
    web = tmp_path / "web"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<!doctype html><title>Flowbench</title>", encoding="utf-8")
    (web / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    settings = Settings(
        data_dir=tmp_path / "data",
        workflows_dir=tmp_path / "workflows",
        static_dir=web if static else None,
    )
    return TestClient(create_app(settings))


def test_serves_the_frontend_and_the_api_on_one_port(tmp_path: Path) -> None:
    client = make_client(tmp_path, static=True)
    page = client.get("/")
    assert page.status_code == 200
    assert "<title>Flowbench</title>" in page.text
    assert client.get("/assets/app.js").text == "console.log(1)"
    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.get("/docs").status_code == 200


def test_unknown_paths_are_404(tmp_path: Path) -> None:
    client = make_client(tmp_path, static=True)
    assert client.get("/api/nope").status_code == 404
    assert client.get("/nope.js").status_code == 404


def test_no_frontend_without_a_static_dir(tmp_path: Path) -> None:
    client = make_client(tmp_path, static=False)
    assert client.get("/").status_code == 404
    assert client.get("/api/health").status_code == 200


def test_static_dir_from_the_environment(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("FLOWBENCH_STATIC_DIR", raising=False)
    assert Settings.from_env().static_dir is None
    monkeypatch.setenv("FLOWBENCH_STATIC_DIR", str(tmp_path))
    assert Settings.from_env().static_dir == tmp_path
