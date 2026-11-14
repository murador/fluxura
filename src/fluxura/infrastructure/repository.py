"""Persistenza transazionale dello stato di elaborazione delle fatture."""

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, Integer, String, Text, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from fluxura.domain.models import InvoiceStatus
from fluxura.infrastructure.db import SessionLocal


class Base(DeclarativeBase):
    """Base ORM usata da Alembic per identificare lo schema applicativo."""


class InvoiceProcessingState(Base):
    """Stato corrente persistente; la chiave fattura rende gli aggiornamenti idempotenti."""

    __tablename__ = "invoice_processing_state"
    __table_args__ = (
        CheckConstraint(
            "status IN ('estratta', 'calcolata', 'xml_generato', 'verificata', "
            "'errore_validazione', 'inviata', 'errore')",
            name="ck_invoice_processing_state_status",
        ),
    )

    invoice_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    xml_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class InvoiceStateTransitionError(ValueError):
    """La transizione richiesta non è valida rispetto allo stato persistito."""


class InvoiceRepository:
    """Repository SQLAlchemy con sessioni brevi e transizioni controllate."""

    def __init__(self, session_factory: sessionmaker[Session] = SessionLocal):
        self._session_factory = session_factory

    def get_state(self, invoice_id: int) -> dict[str, Any] | None:
        """Legge lo stato in una sessione indipendente, visibile a tutti i worker."""
        with self._session_factory() as session:
            row = session.get(InvoiceProcessingState, invoice_id)
            if row is None:
                return None
            return self._to_dict(row)

    def set_status(
        self,
        invoice_id: int,
        status: InvoiceStatus,
        error: str | None = None,
        xml_path: str | None = None,
    ) -> None:
        """Salva una transizione atomica e ritenta una collisione di prima creazione."""
        if status in {InvoiceStatus.ERRORE, InvoiceStatus.ERRORE_VALIDAZIONE} and not error:
            raise ValueError(f"Lo stato {status.value} richiede una descrizione dell'errore")

        # Due worker possono creare la stessa riga contemporaneamente; il retry riparte
        # con una nuova transazione e applica la transizione sul record già creato.
        for attempt in range(2):
            try:
                self._set_status_once(invoice_id, status, error, xml_path)
                return
            except IntegrityError:
                if attempt:
                    raise

    def _set_status_once(
        self, invoice_id: int, status: InvoiceStatus, error: str | None, xml_path: str | None
    ) -> None:
        with self._session_factory() as session, session.begin():
            row = session.scalar(
                select(InvoiceProcessingState)
                .where(InvoiceProcessingState.invoice_id == invoice_id)
                .with_for_update()
            )
            now = datetime.now(timezone.utc)
            if row is None:
                row = InvoiceProcessingState(
                    invoice_id=invoice_id,
                    status=status.value,
                    error=error,
                    xml_path=xml_path,
                    created_at=now,
                    updated_at=now,
                )
                session.add(row)
                session.flush()
                return

            current = InvoiceStatus(row.status)
            if not _transition_allowed(current, status):
                raise InvoiceStateTransitionError(
                    f"Transizione fattura {invoice_id} non valida: {current.value} -> {status.value}"
                )
            row.status = status.value
            # Conserva la causa del tentativo precedente finché una fase della nuova
            # elaborazione non riesce; il primo stato ESTRATTA non cancella la diagnosi.
            if not (
                status == InvoiceStatus.ESTRATTA
                and current in {InvoiceStatus.ERRORE, InvoiceStatus.ERRORE_VALIDAZIONE}
            ):
                row.error = error
            if xml_path is not None:
                row.xml_path = xml_path
            row.updated_at = now

    @staticmethod
    def _to_dict(row: InvoiceProcessingState) -> dict[str, Any]:
        return {
            "invoice_id": row.invoice_id,
            "status": row.status,
            "error": row.error,
            "xml_path": row.xml_path,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }


def _transition_allowed(current: InvoiceStatus, requested: InvoiceStatus) -> bool:
    """Consente retry idempotenti e ripartenza dagli errori, ma non regressioni tardive."""
    if current == requested:
        return True
    if requested in {InvoiceStatus.ERRORE, InvoiceStatus.ERRORE_VALIDAZIONE}:
        return True
    if current in {InvoiceStatus.ERRORE, InvoiceStatus.ERRORE_VALIDAZIONE}:
        return requested == InvoiceStatus.ESTRATTA
    transitions = {
        InvoiceStatus.ESTRATTA: {InvoiceStatus.CALCOLATA},
        InvoiceStatus.CALCOLATA: {InvoiceStatus.XML_GENERATO},
        InvoiceStatus.XML_GENERATO: {InvoiceStatus.VERIFICATA},
        InvoiceStatus.VERIFICATA: {InvoiceStatus.INVIATA},
        InvoiceStatus.INVIATA: set(),
    }
    return requested in transitions[current]
