"""Servizio di estrazione fatture dalla sorgente PostgreSQL."""

from fluxura.domain.models import InvoicePayload, InvoiceStatus
from fluxura.infrastructure.repository import InvoiceRepository
from fluxura.ingestion.sources import PostgresInvoiceSource

repo = InvoiceRepository()


def extract_invoice(invoice_id: int) -> InvoicePayload:
    """Carica esclusivamente dati reali dalla sorgente e registra l'estrazione riuscita."""
    # Il fallback demo è rimosso: una fattura mancante deve restare un errore esplicito,
    # altrimenti una pipeline apparentemente valida potrebbe produrre un documento inventato.
    payload = PostgresInvoiceSource().load(invoice_id)
    repo.set_status(invoice_id, InvoiceStatus.ESTRATTA)
    return payload
