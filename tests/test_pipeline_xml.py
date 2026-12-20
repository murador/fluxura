from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluxura.config import settings
from fluxura.domain.models import InvoiceLine, InvoicePayload, InvoiceStatus
from fluxura.infrastructure.repository import Base, InvoiceRepository
from fluxura.services import calculation, verification, xml_generation
from fluxura.services import output_review
from fluxura.services.calculation import calculate_totals
from fluxura.services.verification import validate_xml
from fluxura.pipeline import tasks

PARTY = {
    "denominazione": "Azienda Test",
    "piva": "01234567890",
    "indirizzo": "Via 1",
    "cap": "00100",
    "comune": "Roma",
    "provincia": "RM",
}


def _payload(invoice_id: int) -> InvoicePayload:
    return InvoicePayload(
        invoice_id=invoice_id,
        cedente=PARTY,
        destinatario={**PARTY, "codice_destinatario": "ABC1234"},
        numero_fattura=f"{invoice_id}/2026",
        data=date(2026, 1, 15),
        linee=[
            InvoiceLine(
                descrizione="Servizio",
                quantita=Decimal("2"),
                prezzo_unitario=Decimal("100"),
                aliquota_iva=Decimal("22"),
                sconto_percentuale=Decimal("5"),
            )
        ],
    )


def _configure_repositories(monkeypatch, tmp_path, invoice_id: int):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    repo = InvoiceRepository(sessionmaker(bind=engine, expire_on_commit=False))
    repo.set_status(invoice_id, InvoiceStatus.ESTRATTA)
    monkeypatch.setattr(calculation, "repo", repo)
    monkeypatch.setattr(verification, "repo", repo)
    monkeypatch.setattr(output_review, "repo", repo)
    monkeypatch.setattr(xml_generation, "repo", repo)
    monkeypatch.setattr(tasks, "InvoiceRepository", lambda: repo)
    monkeypatch.setattr(settings, "invoice_output_dir", str(tmp_path))
    return repo


def test_generated_xml_uses_calculated_totals_and_passes_xsd(tmp_path, monkeypatch):
    repo = _configure_repositories(monkeypatch, tmp_path, 7)
    ingested = tasks.ingest_json_task.run(_payload(7).to_dict())
    data = tasks.calculation_task.run(ingested)
    path = Path(tasks.generation_task.run(data))

    assert path.name.startswith("fattura_7_")
    assert tasks.verification_task.run(str(path)) == str(path)
    assert data["totali"] == {"imponibile": "190.00", "iva": "41.80", "totale": "231.80"}
    assert repo.get_state(7)["xml_path"] == str(path)
    assert repo.get_state(7)["status"] == InvoiceStatus.XML_GENERATO.value
    review = repo.get_output_review(7, path.stem.rsplit("_", 1)[1])
    assert review["decision"] == "in_attesa"


def test_multiple_vat_rates_and_decimal_boundaries(tmp_path, monkeypatch):
    _configure_repositories(monkeypatch, tmp_path, 8)
    payload = _payload(8)
    payload.linee.extend(
        [
            InvoiceLine("Centesimo arrotondato", Decimal("1"), Decimal("0.335"), Decimal("4")),
            InvoiceLine("Quantità frazionaria", Decimal("1.125"), Decimal("9.99"), Decimal("10")),
        ]
    )
    data = calculate_totals(payload)
    path = xml_generation.generate_fatturapa_xml(data)

    assert data["calcolo"]["linee"][1]["prezzo_totale"] == "0.34"
    assert data["calcolo"]["linee"][2]["quantita"] == "1.125"
    assert data["totali"] == {"imponibile": "201.58", "iva": "42.93", "totale": "244.51"}
    assert validate_xml(path) is True
