"""API Gateway per ingestione, consultazione XML e decisioni di review."""

import secrets
from datetime import datetime
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, model_validator

from fluxura.config import settings
from fluxura.domain.models import OutputReviewStatus
from fluxura.ingestion.schemas import InvoiceIn
from fluxura.ingestion.sources import InvoiceNotFound, PostgresInvoiceSource
from fluxura.pipeline.tasks import dispatch_invoice_pipeline, dispatch_invoice_revision
from fluxura.services.output_review import (
    OutputReviewConflict,
    OutputReviewNotFound,
    decide_current_output,
    get_current_output_review,
    get_rejected_output_for_revision,
)

app = FastAPI(title="Fluxura API Gateway")
reviewer_bearer = HTTPBearer(auto_error=False)


class AcceptedResponse(BaseModel):
    invoice_id: int
    task_id: str
    status: str = "accodata"


class ReviewDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    output_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    decision: Literal["approvata", "rifiutata"]
    reason: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def validate_reason(self) -> "ReviewDecisionRequest":
        if self.decision == "rifiutata" and not (self.reason and self.reason.strip()):
            raise ValueError("Il rifiuto richiede una motivazione")
        if self.decision == "approvata" and self.reason is not None:
            raise ValueError("La motivazione è ammessa solo per un rifiuto")
        return self


class OutputReviewResponse(BaseModel):
    invoice_id: int
    output_sha256: str
    decision: OutputReviewStatus
    reviewer_id: str | None
    reviewed_at: datetime | None
    reason: str | None


def authenticated_reviewer(
    credentials: HTTPAuthorizationCredentials | None = Depends(reviewer_bearer),
) -> str:
    """Deriva l'identità dal token configurato, mai da un campo della richiesta."""
    if not settings.reviewer_tokens:
        raise HTTPException(status_code=503, detail="Autenticazione reviewer non configurata")
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail="Token reviewer richiesto",
            headers={"WWW-Authenticate": "Bearer"},
        )

    presented_token = credentials.credentials.encode("utf-8")
    matched_reviewer: str | None = None
    for token, reviewer_id in settings.reviewer_tokens.items():
        if secrets.compare_digest(presented_token, token.encode("utf-8")):
            matched_reviewer = reviewer_id
    if matched_reviewer is None:
        raise HTTPException(
            status_code=401,
            detail="Token reviewer non valido",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return matched_reviewer


@app.post("/invoices", response_model=AcceptedResponse, status_code=202)
def submit_invoice_json(invoice: InvoiceIn) -> AcceptedResponse:
    """Ingestione da messaggio REST/JSON: il payload viaggia nel task."""
    result = dispatch_invoice_pipeline(payload=invoice.to_payload().to_dict())
    return AcceptedResponse(invoice_id=invoice.invoice_id, task_id=result.id)


@app.post("/invoices/{invoice_id}/process", response_model=AcceptedResponse, status_code=202)
def process_invoice_from_db(invoice_id: int) -> AcceptedResponse:
    """Ingestione da Postgres: verifica l'esistenza e accoda per ``invoice_id``."""
    try:
        PostgresInvoiceSource().load(invoice_id)
    except InvoiceNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    result = dispatch_invoice_pipeline(invoice_id=invoice_id)
    return AcceptedResponse(invoice_id=invoice_id, task_id=result.id)


@app.get(
    "/invoices/{invoice_id}/output",
    response_class=Response,
    dependencies=[Depends(authenticated_reviewer)],
)
def get_invoice_output(invoice_id: int) -> Response:
    """Restituisce l'XML corrente al reviewer autenticato per l'esame."""
    try:
        review, content = get_current_output_review(invoice_id)
    except OutputReviewNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OutputReviewConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return Response(
        content=content,
        media_type="application/xml",
        headers={
            "ETag": f'"{review["output_sha256"]}"',
            "X-Output-SHA256": review["output_sha256"],
        },
    )


@app.get(
    "/invoices/{invoice_id}/review",
    response_model=OutputReviewResponse,
    dependencies=[Depends(authenticated_reviewer)],
)
def get_invoice_review(invoice_id: int) -> OutputReviewResponse:
    """Mostra l'esito di revisione legato alla versione XML corrente."""
    try:
        review, _ = get_current_output_review(invoice_id)
    except OutputReviewNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OutputReviewConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return OutputReviewResponse(**review)


@app.post("/invoices/{invoice_id}/review", response_model=OutputReviewResponse)
def review_invoice_output(
    invoice_id: int,
    decision: ReviewDecisionRequest,
    reviewer_id: str = Depends(authenticated_reviewer),
) -> OutputReviewResponse:
    """Registra approvazione o rifiuto del reviewer per l'esatto hash esaminato."""
    review_status = (
        OutputReviewStatus.APPROVATA
        if decision.decision == "approvata"
        else OutputReviewStatus.RIFIUTATA
    )
    try:
        review = decide_current_output(
            invoice_id,
            decision.output_sha256,
            review_status,
            reviewer_id,
            decision.reason,
        )
    except OutputReviewNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OutputReviewConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return OutputReviewResponse(**review)


@app.post(
    "/invoices/{invoice_id}/revisions",
    response_model=AcceptedResponse,
    status_code=202,
    dependencies=[Depends(authenticated_reviewer)],
)
def create_invoice_revision(invoice_id: int, invoice: InvoiceIn) -> AcceptedResponse:
    """Accoda una nuova versione JSON solo dopo il rifiuto dell'output corrente."""
    if invoice.invoice_id != invoice_id:
        raise HTTPException(status_code=422, detail="invoice_id non corrisponde al percorso")
    try:
        rejected_review = get_rejected_output_for_revision(invoice_id)
    except OutputReviewNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OutputReviewConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    result = dispatch_invoice_revision(
        invoice.to_payload().to_dict(),
        rejected_review["output_sha256"],
    )
    return AcceptedResponse(
        invoice_id=invoice_id,
        task_id=result.id,
        status="revisione_accodata",
    )
