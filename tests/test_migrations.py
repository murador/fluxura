from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect


def test_migrations_create_and_drop_only_application_tables(tmp_path, monkeypatch):
    database_path = (tmp_path / "migration-test.db").as_posix()
    database_url = f"sqlite:///{database_path}"
    monkeypatch.setenv("FLUXURA_DATABASE_URL", database_url)
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))

    command.upgrade(config, "head")
    engine = create_engine(database_url)
    tables = set(inspect(engine).get_table_names())
    assert "invoice_processing_state" in tables
    assert "invoice_output_reviews" in tables
    assert "invoices" not in tables
    assert "invoice_lines" not in tables

    command.downgrade(config, "base")
    remaining_tables = set(inspect(engine).get_table_names())
    assert "invoice_processing_state" not in remaining_tables
    assert "invoice_output_reviews" not in remaining_tables
