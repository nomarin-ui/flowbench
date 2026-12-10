"""Settings, from environment variables with local defaults (no secrets in Phase 1)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    data_dir: Path  # demo.duckdb and uploads.duckdb
    workflows_dir: Path  # workflow YAML files
    max_upload_bytes: int = 100 * 1024 * 1024
    preview_rows: int = 1000
    query_timeout_s: float = 30.0
    static_dir: Path | None = None  # built frontend to serve at / (npm run demo), else none

    @property
    def demo_db(self) -> Path:
        return self.data_dir / "demo.duckdb"

    @property
    def uploads_db(self) -> Path:
        return self.data_dir / "uploads.duckdb"

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            data_dir=Path(os.environ.get("FLOWBENCH_DATA_DIR", REPO_ROOT / "data")),
            workflows_dir=Path(os.environ.get("FLOWBENCH_WORKFLOWS_DIR", REPO_ROOT / "workflows")),
            static_dir=Path(static) if (static := os.environ.get("FLOWBENCH_STATIC_DIR")) else None,
        )
