"""Task Celery che compongono la pipeline end-to-end di fatturazione."""

import logging
from pathlib import Path
from typing import Callable, TypeVar

from celery import chain

from fluxura.celery_app import celery_app
from fluxura.domain.models import InvoicePayload, InvoiceStatus
from fluxura.infrastructure.repository import InvoiceOutputReviewError, InvoiceRepository
from fluxura.ingestion.sources import JsonInvoiceSource, PostgresInvoiceSource
from fluxura.services.calculation import calculate_totals
from fluxura.services.extraction import extract_invoice
from fluxura.services.output_review import OutputReviewConflict, register_output_for_review
from fluxura.services.verification import XmlValidationError, validate_xml
from fluxura.services.xml_generation import generate_fatturapa_xml

logger = logging.getLogger(__name__)
T = TypeVar("T")


def _run_phase(invoice_id: int | None, operation: Callable[[], T]) -> T:
    """Registra gli errori di fase senza mascherare né l'errore originale né quello DB."""
    try:
        return operation()
    except Exception as phase_error:
        if _contains_validation_failure(phase_error):
            raise
        if isinstance(phase_error, (InvoiceOutputReviewError, OutputReviewConflict)):
            raise
        if invoice_id is None:
            logger.exception("Impossibile associare l'errore di pipeline a una fattura")
            raise
        try:
            InvoiceRepository().set_status(
                invoice_id,
                InvoiceStatus.ERRORE,
                error=f"{type(phase_error).__name__}: {phase_error}",
            )
        except Exception as persistence_error:
            logger.exception("Impossibile persistere lo stato di errore della fattura %s", invoice_id)
            # Un gruppo esplicito conserva entrambe le cause invece di presentare un errore
            # applicativo come se la registrazione diagnostica fosse riuscita.
            raise ExceptionGroup(
                f"Fase fallita e stato di errore non persistito per fattura {invoice_id}",
                [phase_error, persistence_error],
            )
        raise


def _invoice_id(value: object) -> int | None:
    """Accetta solo identificativi interi positivi prima di usarli per la diagnostica."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        invoice_id = value
    elif isinstance(value, str) and value.isdecimal():
        # I payload REST sono già normalizzati da Pydantic; la stringa resta utile
        # per messaggi Celery serializzati da integrazioni esterne.
        invoice_id = int(value)
    else:
        return None
    return invoice_id if invoice_id > 0 else None

'''
descrizione della funzione _contains_validation_failure:
    Restituisce True se l'errore passato è un XmlValidationError o se contiene
    ricorsivamente un XmlValidationError all'interno di un ExceptionGroup.
    Perchè un XmlValidationError indica un problema di validazione XML
    che deve essere gestito separatamente dagli altri errori.
'''
def _contains_validation_failure(error: Exception) -> bool:
    if isinstance(error, XmlValidationError):
        return True
    return isinstance(error, ExceptionGroup) and any(
        _contains_validation_failure(child)
        for child in error.exceptions
        if isinstance(child, Exception)
    )


@celery_app.task(name="fluxura.extract")
def extraction_task(invoice_id: int) -> dict:
    """Estrae una fattura tramite il servizio di estrazione legacy.

    Il task riceve l'identificativo della fattura, delega il caricamento a
    ``extract_invoice`` e converte il ``InvoicePayload`` in un dizionario
    JSON-friendly. Il dizionario è necessario perché Celery deve serializzare
    il risultato per consegnarlo al task successivo.

    Questo task mantiene il punto di ingresso storico della pipeline. I nuovi
    flussi usano invece ``ingest_db_task`` o ``ingest_json_task``, così la
    sorgente (Postgres o REST/JSON) è esplicita già all'avvio della catena.
    """
    return _run_phase(invoice_id, lambda: extract_invoice(invoice_id).to_dict())


@celery_app.task(name="fluxura.calculate")
def calculation_task(payload_data: dict) -> dict:
    """Calcola gli importi fiscali della fattura.

    Celery passa al task il dizionario prodotto dal caricamento precedente.
    ``InvoicePayload.from_dict`` ricostruisce il modello di dominio, incluse
    la data e le righe tipizzate; ``calculate_totals`` calcola imponibile, IVA
    e totale applicando quantità, prezzi e sconti delle righe.

    Il risultato resta un dizionario serializzabile, che diventa l'input del
    task di generazione XML.
    """
    invoice_id = _invoice_id(payload_data.get("invoice_id"))
    return _run_phase(
        invoice_id,
        lambda: calculate_totals(InvoicePayload.from_dict(payload_data)),
    )


@celery_app.task(name="fluxura.generate_xml")
def generation_task(data: dict) -> str:
    """Genera il documento XML FatturaPA.

    Riceve i dati economici calcolati, invoca il servizio che costruisce
    l'XML conforme allo schema FatturaPA e restituisce il percorso del file.
    Il percorso viene convertito in ``str`` perché gli oggetti ``Path`` non
    sono necessariamente serializzabili dal serializer configurato per
    Celery.
    """
    invoice_id = _invoice_id(data.get("payload", {}).get("invoice_id"))
    xml_path = _run_phase(invoice_id, lambda: generate_fatturapa_xml(data))
    return str(xml_path)


@celery_app.task(name="fluxura.verify")
def verification_task(xml_path: str) -> str:
    """Valida tecnicamente l'XML e lo mette in attesa di revisione via API.

    La validazione XSD non assegna ``VERIFICATA``: crea una richiesta di
    revisione associata all'hash dell'XML. La decisione del reviewer via API
    è l'unico passaggio che può completare la verifica.
    """
    path = Path(xml_path)
    parts = path.stem.split("_")
    invoice_id = _invoice_id(parts[1] if len(parts) > 1 else None)

    def verify() -> str:
        if not validate_xml(path):
            raise ValueError("Validazione XSD non superata")
        register_output_for_review(path)
        return xml_path

    return _run_phase(invoice_id, verify)


@celery_app.task(name="fluxura.ingest_db")
def ingest_db_task(invoice_id: int) -> dict:
    """Carica una fattura da Postgres e la prepara per la pipeline.

    Questo è il primo task del flusso avviato con ``invoice_id``. La sorgente
    ``PostgresInvoiceSource`` legge la testata e le righe e restituisce un
    ``InvoicePayload``. Il payload viene quindi serializzato in un dizionario
    per il passaggio attraverso la coda Celery.

    Lo stato viene marcato come ``ESTRATTA`` dopo il caricamento riuscito.
    Se la fattura non esiste o non contiene righe, la sorgente solleva
    ``InvoiceNotFound`` e il task fallisce senza produrre un payload parziale.
    """
    def ingest() -> dict:
        payload = PostgresInvoiceSource().load(invoice_id)
        InvoiceRepository().set_status(invoice_id, InvoiceStatus.ESTRATTA)
        return payload.to_dict()

    return _run_phase(invoice_id, ingest)


@celery_app.task(name="fluxura.ingest_json")
def ingest_json_task(message: dict) -> dict:
    """Valida un messaggio JSON REST e lo prepara per la pipeline.

    Il messaggio è il dizionario ricevuto dall'API Gateway. La sorgente
    ``JsonInvoiceSource`` lo valida tramite ``InvoiceIn`` e costruisce il
    modello di dominio ``InvoicePayload``. La validazione impedisce che dati
    incompleti o fuori dai limiti ammessi entrino nei task fiscali.

    Dopo la validazione riuscita, lo stato della fattura viene marcato come
    ``ESTRATTA`` e il payload viene serializzato per Celery.
    """
    raw_invoice_id = _invoice_id(message.get("invoice_id"))

    def ingest() -> dict:
        payload = JsonInvoiceSource().load(message)
        InvoiceRepository().set_status(payload.invoice_id, InvoiceStatus.ESTRATTA)
        return payload.to_dict()

    return _run_phase(raw_invoice_id, ingest)


@celery_app.task(name="fluxura.ingest_json_revision")
def ingest_json_revision_task(message: dict, rejected_output_sha256: str) -> dict:
    """Accetta una nuova versione solo se il reviewer ha rifiutato l'output corrente."""
    raw_invoice_id = _invoice_id(message.get("invoice_id"))

    def ingest_revision() -> dict:
        payload = JsonInvoiceSource().load(message)
        InvoiceRepository().start_output_revision(
            payload.invoice_id,
            rejected_output_sha256,
        )
        return payload.to_dict()

    return _run_phase(raw_invoice_id, ingest_revision)


def dispatch_invoice_pipeline(invoice_id: int | None = None, payload: dict | None = None):
    """Avvia la pipeline asincrona scegliendo la sorgente della fattura.

    Args:
        invoice_id: Identificativo della fattura da caricare da Postgres.
            Viene usato quando la pipeline deve partire dal database.
        payload: Dizionario JSON già ricevuto dal punto di ingresso REST.
            Viene usato quando i dati della fattura sono già disponibili nel
            messaggio e non devono essere riletti dal database.

    La funzione richiede esattamente uno dei due argomenti. Questa regola
    evita sia una richiesta ambigua, sia l'avvio di una catena senza dati.
    In base alla sorgente seleziona il primo task:

    - ``ingest_db_task`` per ``invoice_id``;
    - ``ingest_json_task`` per ``payload``.

    Dopo il caricamento, ``chain`` collega i task con la firma ``.s()``:
    il risultato del task precedente viene passato automaticamente come
    primo argomento al task successivo. L'ordine effettivo è:

    ``ingest -> calcolo -> generazione XML -> validazione XSD/revisione pendente``.

    ``apply_async`` pubblica la catena sul broker Celery e restituisce
    immediatamente un ``AsyncResult``. La funzione quindi non attende la
    conclusione della pipeline e non esegue direttamente i task nel processo
    dell'API.

    Raises:
        ValueError: se vengono forniti entrambi gli argomenti oppure nessuno.
    """
    if (invoice_id is None) == (payload is None):
        raise ValueError("Specificare esattamente uno tra invoice_id e payload")
    first = ingest_db_task.s(invoice_id) if payload is None else ingest_json_task.s(payload)
    return chain(
        first,
        calculation_task.s(),
        generation_task.s(),
        verification_task.s(),
    ).apply_async()


def dispatch_invoice_revision(payload: dict, rejected_output_sha256: str):
    """Accoda una re-elaborazione JSON associata al rifiuto dell'output precedente."""
    if not rejected_output_sha256:
        raise ValueError("È necessario l'hash della versione rifiutata")
    return chain(
        ingest_json_revision_task.s(payload, rejected_output_sha256),
        calculation_task.s(),
        generation_task.s(),
        verification_task.s(),
    ).apply_async()
