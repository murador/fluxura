import hashlib
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluxura.api import app as api_module
from fluxura.config import Settings, settings
from fluxura.domain.models import InvoiceStatus, OutputReviewStatus
from fluxura.infrastructure.repository import Base, InvoiceRepository
from fluxura.services import output_review


def test_reviewer_tokens_are_loaded_from_json_environment(monkeypatch):
    monkeypatch.setenv(
        "FLUXURA_REVIEWER_TOKENS",
        '{"token-from-secret":"reviewer-7"}',
    )
    configured = Settings(_env_file=None)
    assert configured.reviewer_tokens == {"token-from-secret": "reviewer-7"}


def _pending_output(tmp_path: Path, monkeypatch, invoice_id: int = 91):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    repo = InvoiceRepository(sessionmaker(bind=engine, expire_on_commit=False))
    monkeypatch.setattr(output_review, "repo", repo)
    monkeypatch.setattr(settings, "reviewer_tokens", {"review-token": "reviewer-7"})

    content = b'<?xml version="1.0" encoding="UTF-8"?><FatturaElettronica/>'
    digest = hashlib.sha256(content).hexdigest()
    xml_path = tmp_path / f"fattura_{invoice_id}_{digest}.xml"
    xml_path.write_bytes(content)
    repo.set_status(invoice_id, InvoiceStatus.ESTRATTA)
    repo.set_status(invoice_id, InvoiceStatus.CALCOLATA)
    repo.set_status(invoice_id, InvoiceStatus.XML_GENERATO, xml_path=str(xml_path))
    repo.request_output_review(invoice_id, str(xml_path), digest)
    return repo, TestClient(api_module.app), digest


def test_review_api_authenticates_reviewer_and_approves_current_output(tmp_path, monkeypatch):
    repository, client, digest = _pending_output(tmp_path, monkeypatch)
    url = "/invoices/91"

    assert client.get(f"{url}/output").status_code == 401
    headers = {"Authorization": "Bearer review-token"}
    output = client.get(f"{url}/output", headers=headers)
    assert output.status_code == 200
    assert output.headers["etag"] == f'"{digest}"'

    response = client.post(
        f"{url}/review",
        headers=headers,
        json={
            "output_sha256": digest,
            "decision": "approvata",
            "reviewer_id": "forged-reviewer",
        },
    )
    assert response.status_code == 422
    response = client.post(
        f"{url}/review",
        headers=headers,
        json={"output_sha256": digest, "decision": "approvata"},
    )
    assert response.status_code == 200
    assert response.json()["reviewer_id"] == "reviewer-7"
    assert response.json()["decision"] == "approvata"
    assert repository.get_state(91)["status"] == InvoiceStatus.VERIFICATA.value


def test_rejection_requires_reason_and_new_version_needs_its_own_review(tmp_path, monkeypatch):
    repository, client, digest = _pending_output(tmp_path, monkeypatch, invoice_id=92)
    headers = {"Authorization": "Bearer review-token"}
    url = "/invoices/92/review"

    missing_reason = client.post(
        url,
        headers=headers,
        json={"output_sha256": digest, "decision": "rifiutata"},
    )
    assert missing_reason.status_code == 422

    rejected = client.post(
        url,
        headers=headers,
        json={
            "output_sha256": digest,
            "decision": "rifiutata",
            "reason": "Correggere il totale",
        },
    )
    assert rejected.status_code == 200
    assert repository.get_state(92)["status"] == InvoiceStatus.XML_GENERATO.value

    new_content = b'<?xml version="1.0" encoding="UTF-8"?><FatturaElettronica revision="2"/>'
    new_digest = hashlib.sha256(new_content).hexdigest()
    new_path = tmp_path / f"fattura_92_{new_digest}.xml"
    new_path.write_bytes(new_content)
    repository.set_status(92, InvoiceStatus.XML_GENERATO, xml_path=str(new_path))
    repository.request_output_review(92, str(new_path), new_digest)

    stale = client.post(
        url,
        headers=headers,
        json={"output_sha256": digest, "decision": "approvata"},
    )
    assert stale.status_code == 409

    approved = client.post(
        url,
        headers=headers,
        json={"output_sha256": new_digest, "decision": "approvata"},
    )
    assert approved.status_code == 200
    assert repository.get_state(92)["status"] == InvoiceStatus.VERIFICATA.value


def test_review_rejects_stale_output_hash(tmp_path, monkeypatch):
    repository, client, _ = _pending_output(tmp_path, monkeypatch, invoice_id=93)
    response = client.post(
        "/invoices/93/review",
        headers={"Authorization": "Bearer review-token"},
        json={"output_sha256": "0" * 64, "decision": "approvata"},
    )
    assert response.status_code == 409
    assert repository.get_state(93)["status"] == InvoiceStatus.XML_GENERATO.value


def test_revision_endpoint_requires_rejected_version_and_queues_payload(tmp_path, monkeypatch):
    repository, client, digest = _pending_output(tmp_path, monkeypatch, invoice_id=94)
    repository.decide_output_review(
        94,
        digest,
        OutputReviewStatus.RIFIUTATA,
        "reviewer-7",
        "Correggere la descrizione",
    )
    dispatched = []
    monkeypatch.setattr(
        api_module,
        "dispatch_invoice_revision",
        lambda payload, rejected_hash: dispatched.append((payload, rejected_hash))
        or SimpleNamespace(id="revision-task"),
    )
    party = {
        "denominazione": "Azienda Test",
        "piva": "01234567890",
        "indirizzo": "Via Roma 1",
        "cap": "00100",
        "comune": "Roma",
        "provincia": "RM",
    }
    response = client.post(
        "/invoices/94/revisions",
        headers={"Authorization": "Bearer review-token"},
        json={
            "invoice_id": 94,
            "numero_fattura": "94/2026",
            "data": "2026-01-15",
            "cedente": party,
            "destinatario": {**party, "codice_destinatario": "ABC1234"},
            "linee": [
                {
                    "descrizione": "Servizio corretto",
                    "quantita": "1",
                    "prezzo_unitario": "10",
                    "aliquota_iva": "22",
                }
            ],
        },
    )
    assert response.status_code == 202
    assert response.json()["task_id"] == "revision-task"
    assert dispatched[0][0]["invoice_id"] == 94
    assert dispatched[0][1] == digest
