from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_returns_ok() -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_dev_server_child_exits_when_its_parent_is_gone(monkeypatch) -> None:
    """The uvicorn --reload child must not outlive the reloader (it would keep the port)."""
    import multiprocessing
    import threading

    import app.main as main

    assert main.exit_with_parent() is False  # not started by multiprocessing: nothing to do

    reader, writer = multiprocessing.Pipe(duplex=False)
    exited = threading.Event()
    monkeypatch.setattr(
        main.multiprocessing, "parent_process", lambda: type("P", (), {"sentinel": reader})()
    )
    monkeypatch.setattr(main.os, "_exit", lambda code: exited.set())
    assert main.exit_with_parent() is True
    assert not exited.wait(0.3)  # parent still there
    writer.close()  # parent gone
    assert exited.wait(5)
