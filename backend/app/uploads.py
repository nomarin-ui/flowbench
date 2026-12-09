"""CSV uploads: import a CSV file into ``data/uploads.duckdb`` as ``uploads.main.<table>``
(D23). Local DuckDB only; not part of the execution target interface."""

from __future__ import annotations

import re
from pathlib import Path

import duckdb

from app.targets.base import Column, TableInfo
from app.targets.duckdb_target import to_logical_type

UPLOADS_CATALOG = "uploads"
_MAX_TABLE_NAME = 63


class UploadError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def table_name_for(filename: str) -> str:
    """``"My Sales (2026).csv"`` → ``"my_sales_2026"``: lowercase letters, digits and
    underscores, starting with a letter."""
    stem = Path(filename.replace("\\", "/")).name
    stem = re.sub(r"\.csv$", "", stem, flags=re.IGNORECASE)
    name = re.sub(r"[^a-z0-9]+", "_", stem.lower()).strip("_")
    if not name:
        raise UploadError(
            400, f"can't make a table name from {filename!r}: use letters or digits in the name"
        )
    if not name[0].isalpha():
        name = f"t_{name}"
    return name[:_MAX_TABLE_NAME].rstrip("_")


def table_exists(db: Path, table: str) -> bool:
    if not db.exists():
        return False
    con = duckdb.connect(str(db), read_only=True)
    try:
        found = con.execute(
            "SELECT count(*) FROM information_schema.tables "
            "WHERE table_schema = 'main' AND table_name = ?",
            [table],
        ).fetchone()
    finally:
        con.close()
    return bool(found and found[0])


def import_csv(db: Path, csv_path: Path, table: str) -> TableInfo:
    """Create ``main.<table>`` from the CSV. Never replaces an existing table."""
    full_name = f"{UPLOADS_CATALOG}.main.{table}"
    db.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db))
    try:
        try:
            con.execute(
                f'CREATE TABLE main."{table}" AS SELECT * FROM read_csv(?, header = true)',
                [str(csv_path)],
            )
        except duckdb.CatalogException as exc:
            if "already exists" in str(exc):
                raise _exists(full_name) from exc
            raise UploadError(400, f"could not read the CSV: {exc}") from exc
        except duckdb.Error as exc:
            raise UploadError(400, f"could not read the CSV: {exc}") from exc
        columns = con.execute(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = 'main' AND table_name = ? ORDER BY ordinal_position",
            [table],
        ).fetchall()
    finally:
        con.close()

    return TableInfo(full_name, [Column(n, to_logical_type(t)) for n, t in columns])


def _exists(full_name: str) -> UploadError:
    return UploadError(
        409,
        f"a table named {full_name} already exists: rename the file and upload it again",
    )


def exists_error(table: str) -> UploadError:
    return _exists(f"{UPLOADS_CATALOG}.main.{table}")
