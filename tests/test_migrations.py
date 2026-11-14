from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect


def test_initial_migration_creates_and_drops_only_processing_state(tmp_path, monkeypatch):
    database_path = (tmp_path / "migration-test.db").as_posix()
    database_url = f"sqlite:///{database_path}"
    monkeypatch.setenv("FLUXURA_DATABASE_URL", database_url)
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))

    command.upgrade(config, "head")
    engine = create_engine(database_url)
    tables = set(inspect(engine).get_table_names())
    assert "invoice_processing_state" in tables
    assert "invoices" not in tables
    assert "invoice_lines" not in tables

    command.downgrade(config, "base")
    assert "invoice_processing_state" not in inspect(engine).get_table_names()
