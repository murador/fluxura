import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluxura.domain.models import InvoiceStatus
from fluxura.infrastructure.repository import Base, InvoiceRepository
from fluxura.pipeline import tasks


def _repository():
    engine = create_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return InvoiceRepository(sessionmaker(bind=engine, expire_on_commit=False))


def test_phase_failure_is_persisted_and_original_exception_is_raised(monkeypatch):
    repo = _repository()
    monkeypatch.setattr(tasks, "InvoiceRepository", lambda: repo)

    def fail() -> None:
        raise ValueError("calcolo non valido")

    with pytest.raises(ValueError, match="calcolo non valido"):
        tasks._run_phase(73, fail)

    state = repo.get_state(73)
    assert state["status"] == InvoiceStatus.ERRORE.value
    assert state["error"] == "ValueError: calcolo non valido"


def test_failure_to_persist_diagnostic_is_not_silenced(monkeypatch):
    class BrokenRepository:
        def set_status(self, *args, **kwargs):
            raise OSError("database non disponibile")

    monkeypatch.setattr(tasks, "InvoiceRepository", BrokenRepository)
    def fail() -> None:
        raise ValueError("errore fase")

    with pytest.raises(ExceptionGroup) as exc:
        tasks._run_phase(74, fail)

    assert len(exc.value.exceptions) == 2
