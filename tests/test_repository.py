import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, delete
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluxura.domain.models import InvoiceStatus, OutputReviewStatus
from fluxura.infrastructure.repository import (
    Base,
    InvoiceOutputReviewError,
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


def test_only_human_review_can_set_verificata(repository):
    repository.set_status(42, InvoiceStatus.ESTRATTA)
    repository.set_status(42, InvoiceStatus.CALCOLATA)
    repository.set_status(42, InvoiceStatus.XML_GENERATO, xml_path="artifacts/xml/fattura_42.xml")

    with pytest.raises(InvoiceStateTransitionError, match="decisione approvata"):
        repository.set_status(42, InvoiceStatus.VERIFICATA)

    digest = "a" * 64
    repository.request_output_review(42, "artifacts/xml/fattura_42.xml", digest)
    review = repository.decide_output_review(
        42,
        digest,
        OutputReviewStatus.APPROVATA,
        "reviewer-1",
    )
    assert review["reviewer_id"] == "reviewer-1"
    assert review["reviewed_at"] is not None
    assert repository.get_state(42)["status"] == InvoiceStatus.VERIFICATA.value


def test_rejected_review_requires_reason_and_remains_unverified(repository):
    repository.set_status(43, InvoiceStatus.ESTRATTA)
    repository.set_status(43, InvoiceStatus.CALCOLATA)
    xml_path = "artifacts/xml/fattura_43.xml"
    repository.set_status(43, InvoiceStatus.XML_GENERATO, xml_path=xml_path)
    digest = "b" * 64
    repository.request_output_review(43, xml_path, digest)

    with pytest.raises(ValueError, match="motivazione"):
        repository.decide_output_review(
            43,
            digest,
            OutputReviewStatus.RIFIUTATA,
            "reviewer-1",
        )

    rejected = repository.decide_output_review(
        43,
        digest,
        OutputReviewStatus.RIFIUTATA,
        "reviewer-1",
        "Importo da correggere",
    )
    assert rejected["reason"] == "Importo da correggere"
    assert repository.get_state(43)["status"] == InvoiceStatus.XML_GENERATO.value
    with pytest.raises(InvoiceOutputReviewError, match="già una decisione"):
        repository.decide_output_review(
            43,
            digest,
            OutputReviewStatus.APPROVATA,
            "reviewer-1",
        )
    with pytest.raises(InvoiceOutputReviewError, match="solo dopo il rifiuto"):
        repository.start_output_revision(43, "c" * 64)
    repository.start_output_revision(43, digest)
    assert repository.get_state(43)["status"] == InvoiceStatus.ESTRATTA.value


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
