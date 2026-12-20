"""Flusso di revisione umana delle versioni XML validate."""

import hashlib
from pathlib import Path
from typing import Any

from fluxura.domain.models import InvoiceStatus, OutputReviewStatus
from fluxura.infrastructure.repository import InvoiceRepository
from fluxura.services.verification import invoice_id_from_xml_path

repo = InvoiceRepository()


class OutputReviewNotFound(LookupError):
    """L'XML revisionabile o il relativo stato non esiste."""


class OutputReviewConflict(ValueError):
    """La revisione richiesta è in conflitto con lo stato o la versione corrente."""


def register_output_for_review(xml_path: Path) -> dict[str, Any]:
    """Registra l'XML XSD-valido come versione in attesa di decisione."""
    if not xml_path.is_file():
        raise FileNotFoundError(f"XML fattura non trovato: {xml_path}")
    invoice_id = invoice_id_from_xml_path(xml_path)
    output_sha256 = hashlib.sha256(xml_path.read_bytes()).hexdigest()
    if xml_path.stem.rsplit("_", 1)[-1] != output_sha256:
        raise ValueError("L'hash nel nome file non corrisponde al contenuto XML")
    review = repo.request_output_review(invoice_id, str(xml_path), output_sha256)
    if review["decision"] == OutputReviewStatus.RIFIUTATA.value:
        raise OutputReviewConflict(
            "L'XML è già stato rifiutato; è necessario generare un contenuto diverso"
        )
    return review


def get_current_output_review(invoice_id: int) -> tuple[dict[str, Any], bytes]:
    """Restituisce XML e decisione solo se la revisione è associata all'output corrente."""
    state = repo.get_state(invoice_id)
    if state is None or state["xml_path"] is None:
        raise OutputReviewNotFound(f"Output della fattura {invoice_id} non trovato")
    if state["status"] not in {
        InvoiceStatus.XML_GENERATO.value,
        InvoiceStatus.VERIFICATA.value,
    }:
        raise OutputReviewConflict("La fattura non ha un output disponibile per la revisione")

    xml_path = Path(state["xml_path"])
    try:
        content = xml_path.read_bytes()
    except FileNotFoundError as exc:
        raise OutputReviewNotFound(f"File XML non trovato: {xml_path.name}") from exc
    output_sha256 = hashlib.sha256(content).hexdigest()
    review = repo.get_output_review(invoice_id, output_sha256)
    if review is None or review["xml_path"] != state["xml_path"]:
        raise OutputReviewConflict("La versione XML non è ancora pronta per la revisione")
    return review, content


def get_rejected_output_for_revision(invoice_id: int) -> dict[str, Any]:
    """Conferma che la versione corrente è stata rifiutata prima della revisione."""
    review, _ = get_current_output_review(invoice_id)
    if review["decision"] != OutputReviewStatus.RIFIUTATA.value:
        raise OutputReviewConflict("È possibile creare una revisione solo dopo un rifiuto")
    return review


def decide_current_output(
    invoice_id: int,
    output_sha256: str,
    decision: OutputReviewStatus,
    reviewer_id: str,
    reason: str | None,
) -> dict[str, Any]:
    """Registra la decisione solo se il revisore ha esaminato la versione corrente."""
    review, _ = get_current_output_review(invoice_id)
    if review["output_sha256"] != output_sha256:
        raise OutputReviewConflict("La versione esaminata non coincide con l'output corrente")
    if review["decision"] == OutputReviewStatus.RIFIUTATA.value:
        raise OutputReviewConflict(
            "Questa versione è già stata rifiutata; inviare una nuova versione del documento"
        )
    try:
        return repo.decide_output_review(
            invoice_id,
            output_sha256,
            decision,
            reviewer_id,
            reason,
        )
    except ValueError as exc:
        raise OutputReviewConflict(str(exc)) from exc
