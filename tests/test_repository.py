import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, delete
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluxura.domain.models import InvoiceStatus
from fluxura.infrastructure.repository import (
    Base,
    InvoiceProcessingState,
    InvoiceRepository,
    InvoiceStateTransitionError,
)


@pytest.fixture
def repository():
    engine = create_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return InvoiceRepository(sessionmaker(bind=engine, expire_on_commit=False))


def test_state_persists_across_independent_sessions(repository):
    repository.set_status(42, InvoiceStatus.ESTRATTA)
    repository.set_status(42, InvoiceStatus.CALCOLATA)
    repository.set_status(42, InvoiceStatus.XML_GENERATO, xml_path="artifacts/xml/fattura_42.xml")

    state = repository.get_state(42)
    assert state["status"] == InvoiceStatus.XML_GENERATO.value
    assert state["xml_path"] == "artifacts/xml/fattura_42.xml"
    assert state["created_at"] <= state["updated_at"]
    assert repository.get_state(404) is None


def test_failed_invoice_preserves_error_until_retry_progresses(repository):
    repository.set_status(42, InvoiceStatus.ESTRATTA)
    repository.set_status(42, InvoiceStatus.ERRORE, error="errore temporaneo")
    repository.set_status(42, InvoiceStatus.ESTRATTA)

    state = repository.get_state(42)
    assert state["status"] == InvoiceStatus.ESTRATTA.value
    assert state["error"] == "errore temporaneo"


def test_invalid_transition_is_rejected(repository):
    repository.set_status(42, InvoiceStatus.ESTRATTA)
    with pytest.raises(InvoiceStateTransitionError):
        repository.set_status(42, InvoiceStatus.XML_GENERATO)
    assert repository.get_state(42)["status"] == InvoiceStatus.ESTRATTA.value


def test_error_states_require_a_diagnostic(repository):
    with pytest.raises(ValueError, match="richiede una descrizione"):
        repository.set_status(42, InvoiceStatus.ERRORE)


@pytest.mark.skipif(
    not os.getenv("FLUXURA_TEST_DATABASE_URL"),
    reason="Impostare FLUXURA_TEST_DATABASE_URL verso un database PostgreSQL di test",
)
def test_postgresql_state_is_visible_between_worker_sessions():
    engine = create_engine(os.environ["FLUXURA_TEST_DATABASE_URL"])
    if engine.dialect.name != "postgresql":
        engine.dispose()
        pytest.skip("FLUXURA_TEST_DATABASE_URL deve puntare a PostgreSQL")
    Base.metadata.create_all(engine)
    repo = InvoiceRepository(sessionmaker(bind=engine, expire_on_commit=False))
    invoice_id = int(uuid4().hex[:8], 16)
    try:
        repo.set_status(invoice_id, InvoiceStatus.ESTRATTA)
        repo.set_status(invoice_id, InvoiceStatus.CALCOLATA)
        assert repo.get_state(invoice_id)["status"] == InvoiceStatus.CALCOLATA.value
    finally:
        with engine.begin() as connection:
            connection.execute(
                delete(InvoiceProcessingState).where(InvoiceProcessingState.invoice_id == invoice_id)
            )
        engine.dispose()
