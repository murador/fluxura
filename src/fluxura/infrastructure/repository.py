"""Persistenza transazionale dello stato di elaborazione delle fatture."""

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    select,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from fluxura.domain.models import InvoiceStatus, OutputReviewStatus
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


class InvoiceOutputReview(Base):
    """Esito e audit della revisione umana di una versione immutabile dell'XML."""

    __tablename__ = "invoice_output_reviews"
    __table_args__ = (
        UniqueConstraint(
            "invoice_id",
            "output_sha256",
            name="uq_invoice_output_reviews_invoice_sha256",
        ),
        CheckConstraint(
            "decision IN ('in_attesa', 'approvata', 'rifiutata')",
            name="ck_invoice_output_reviews_decision",
        ),
        CheckConstraint(
            "(decision = 'in_attesa' AND reviewer_id IS NULL AND reviewed_at IS NULL AND reason IS NULL) OR "
            "(decision = 'approvata' AND reviewer_id IS NOT NULL AND reviewed_at IS NOT NULL AND reason IS NULL) OR "
            "(decision = 'rifiutata' AND reviewer_id IS NOT NULL AND reviewed_at IS NOT NULL "
            "AND reason IS NOT NULL AND length(trim(reason)) > 0)",
            name="ck_invoice_output_reviews_audit_fields",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    invoice_id: Mapped[int] = mapped_column(
        ForeignKey("invoice_processing_state.invoice_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    xml_path: Mapped[str] = mapped_column(Text, nullable=False)
    output_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    reviewer_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class InvoiceStateTransitionError(ValueError):
    """La transizione richiesta non è valida rispetto allo stato persistito."""


class InvoiceOutputReviewError(ValueError):
    """La revisione richiesta non corrisponde allo stato/versione corrente."""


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
        if status == InvoiceStatus.VERIFICATA:
            raise InvoiceStateTransitionError(
                "VERIFICATA richiede una decisione approvata tramite la revisione output"
            )
        if status == InvoiceStatus.INVIATA:
            raise InvoiceStateTransitionError(
                "INVIATA richiede una conferma autorevole del provider PEC/SDI"
            )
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

    def request_output_review(
        self, invoice_id: int, xml_path: str, output_sha256: str
    ) -> dict[str, Any]:
        """Crea un record di revisione in attesa per l'XML corrente, in modo idempotente."""
        if len(output_sha256) != 64 or any(char not in "0123456789abcdef" for char in output_sha256):
            raise ValueError("SHA-256 XML non valido")
        for attempt in range(2):
            try:
                return self._request_output_review_once(invoice_id, xml_path, output_sha256)
            except IntegrityError:
                if attempt:
                    raise
        raise RuntimeError("Impossibile registrare la revisione dell'output")

    def _request_output_review_once(
        self, invoice_id: int, xml_path: str, output_sha256: str
    ) -> dict[str, Any]:
        with self._session_factory() as session, session.begin():
            state = session.scalar(
                select(InvoiceProcessingState)
                .where(InvoiceProcessingState.invoice_id == invoice_id)
                .with_for_update()
            )
            if state is None:
                raise InvoiceOutputReviewError(f"Stato fattura {invoice_id} non trovato")
            review = session.scalar(
                select(InvoiceOutputReview)
                .where(
                    InvoiceOutputReview.invoice_id == invoice_id,
                    InvoiceOutputReview.output_sha256 == output_sha256,
                )
                .with_for_update()
            )
            if review is not None:
                if review.xml_path != xml_path or state.xml_path != xml_path:
                    raise InvoiceOutputReviewError("La versione XML non è più quella corrente")
                return self._review_to_dict(review)
            if state.status != InvoiceStatus.XML_GENERATO.value or state.xml_path != xml_path:
                raise InvoiceOutputReviewError(
                    f"La fattura {invoice_id} non ha un XML generato corrente da revisionare"
                )

            review = InvoiceOutputReview(
                invoice_id=invoice_id,
                xml_path=xml_path,
                output_sha256=output_sha256,
                decision=OutputReviewStatus.IN_ATTESA.value,
                created_at=datetime.now(timezone.utc),
            )
            session.add(review)
            session.flush()
            return self._review_to_dict(review)

    def get_output_review(
        self, invoice_id: int, output_sha256: str
    ) -> dict[str, Any] | None:
        """Recupera l'esito legato all'esatta versione XML."""
        with self._session_factory() as session:
            row = session.scalar(
                select(InvoiceOutputReview).where(
                    InvoiceOutputReview.invoice_id == invoice_id,
                    InvoiceOutputReview.output_sha256 == output_sha256,
                )
            )
            return None if row is None else self._review_to_dict(row)

    def start_output_revision(self, invoice_id: int, output_sha256: str) -> None:
        """Riavvia la pipeline solo per una versione corrente esplicitamente rifiutata."""
        with self._session_factory() as session, session.begin():
            state = session.scalar(
                select(InvoiceProcessingState)
                .where(InvoiceProcessingState.invoice_id == invoice_id)
                .with_for_update()
            )
            review = session.scalar(
                select(InvoiceOutputReview)
                .where(
                    InvoiceOutputReview.invoice_id == invoice_id,
                    InvoiceOutputReview.output_sha256 == output_sha256,
                )
                .with_for_update()
            )
            if (
                state is None
                or review is None
                or state.status != InvoiceStatus.XML_GENERATO.value
                or state.xml_path != review.xml_path
                or review.decision != OutputReviewStatus.RIFIUTATA.value
            ):
                raise InvoiceOutputReviewError(
                    "Una nuova versione può partire solo dopo il rifiuto dell'output corrente"
                )
            state.status = InvoiceStatus.ESTRATTA.value
            state.error = None
            state.updated_at = datetime.now(timezone.utc)

    def decide_output_review(
        self,
        invoice_id: int,
        output_sha256: str,
        decision: OutputReviewStatus,
        reviewer_id: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Registra una decisione una sola volta e verifica solo l'XML approvato."""
        if decision == OutputReviewStatus.IN_ATTESA:
            raise ValueError("La decisione deve essere approvata o rifiutata")
        if decision == OutputReviewStatus.RIFIUTATA and not (reason and reason.strip()):
            raise ValueError("Il rifiuto richiede una motivazione")
        if decision == OutputReviewStatus.APPROVATA and reason is not None:
            raise ValueError("La motivazione è ammessa solo per un rifiuto")

        with self._session_factory() as session, session.begin():
            state = session.scalar(
                select(InvoiceProcessingState)
                .where(InvoiceProcessingState.invoice_id == invoice_id)
                .with_for_update()
            )
            review = session.scalar(
                select(InvoiceOutputReview)
                .where(
                    InvoiceOutputReview.invoice_id == invoice_id,
                    InvoiceOutputReview.output_sha256 == output_sha256,
                )
                .with_for_update()
            )
            if state is None or review is None:
                raise InvoiceOutputReviewError("Revisione o fattura non trovata")
            if state.xml_path != review.xml_path:
                raise InvoiceOutputReviewError("La revisione riguarda una versione XML superata")
            if review.decision != OutputReviewStatus.IN_ATTESA.value:
                same_decision = (
                    review.decision == decision.value
                    and review.reviewer_id == reviewer_id
                    and review.reason == reason
                )
                if same_decision:
                    return self._review_to_dict(review)
                raise InvoiceOutputReviewError("Questa versione XML ha già una decisione")
            if state.status != InvoiceStatus.XML_GENERATO.value:
                raise InvoiceOutputReviewError("La fattura non è in attesa di revisione")

            now = datetime.now(timezone.utc)
            review.decision = decision.value
            review.reviewer_id = reviewer_id
            review.reviewed_at = now
            review.reason = reason
            if decision == OutputReviewStatus.APPROVATA:
                state.status = InvoiceStatus.VERIFICATA.value
                state.error = None
                state.updated_at = now
            return self._review_to_dict(review)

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

    @staticmethod
    def _review_to_dict(row: InvoiceOutputReview) -> dict[str, Any]:
        return {
            "invoice_id": row.invoice_id,
            "xml_path": row.xml_path,
            "output_sha256": row.output_sha256,
            "decision": row.decision,
            "reviewer_id": row.reviewer_id,
            "reviewed_at": row.reviewed_at,
            "reason": row.reason,
            "created_at": row.created_at,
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
