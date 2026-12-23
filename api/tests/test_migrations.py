"""The migrations and the models describe the same database."""

import os
import subprocess
import sys
from pathlib import Path

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect

from app import models  # noqa: F401  (registers tables)
from app.db import Base


def _alembic(url: str, *args: str) -> None:
    r = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=Path(__file__).parents[1],
        env={**os.environ, "DATABASE_URL": url},
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr


def test_migrations_match_models(tmp_path: Path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    _alembic(url, "upgrade", "head")
    engine = create_engine(url)
    with engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    wrong = [
        d
        for d in diffs
        if isinstance(d, tuple) and d[0] in ("add_table", "remove_table", "add_column", "remove_column")
    ]
    assert wrong == []

    _alembic(url, "downgrade", "base")
    assert inspect(engine).get_table_names() == ["alembic_version"]
    engine.dispose()
