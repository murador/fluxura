"""Workflow Prefect equivalente alla pipeline Celery.

Utile quando si desidera orchestrazione osservabile con task/fasi esplicite.
"""

from prefect import flow, task

from fluxura.services.calculation import calculate_totals
from fluxura.services.extraction import extract_invoice
from fluxura.services.output_review import register_output_for_review
from fluxura.services.verification import validate_xml
from fluxura.services.xml_generation import generate_fatturapa_xml


@task
def estrazione(invoice_id: int):
    """Recupera i dati della fattura dal repository."""
    return extract_invoice(invoice_id)


@task
def calcolo(payload):
    """Calcola i totali economici a partire dal payload estratto."""
    return calculate_totals(payload)


@task
def generazione(data):
    """Produce il file XML FatturaPA su filesystem."""
    return generate_fatturapa_xml(data)


@task
def verifica(xml_path):
    """Valida l'XML e lo mette in attesa della decisione via API."""
    if validate_xml(xml_path):
        return register_output_for_review(xml_path)
    raise ValueError("Validazione XSD non superata")


@flow(name="pipeline-fatturapa")
def pipeline_fattura(invoice_id: int):
    """Esegue le fasi tecniche e lascia la revisione all'operatore via API."""
    payload = estrazione(invoice_id)
    data = calcolo(payload)
    xml_path = generazione(data)
    verifica(xml_path)
