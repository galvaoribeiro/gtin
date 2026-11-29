"""
Entrega do Bulk pelo painel admin (/admin/bulk).
================================================

POST /v1/admin/bulk/enrich recebe o CSV do cliente (como texto), consulta a
base só para leitura e devolve o resumo, o orçamento e o CSV enriquecido.
Não grava nada além do registro de auditoria e não envia nada ao cliente.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import require_admin_user
from app.db.models import AdminAuditLog, User
from app.db.session import get_db
from app.services.bulk_enrich import enrich_content
from app.services.bulk_pricing import BULK_SELF_SERVICE_MAX, format_brl

router = APIRouter(prefix="/v1/admin/bulk", tags=["Admin - Bulk"])

# ~10 MB de texto: bem acima de 200 mil GTINs. Acima disso, use o script.
MAX_CONTENT_CHARS = 10_000_000
MAX_UNIQUE_GTINS = 200_000


class BulkEnrichRequest(BaseModel):
    filename: Optional[str] = Field(None, max_length=200)
    content: str = Field(..., description="Conteúdo do CSV do cliente")


class BulkQuoteLine(BaseModel):
    quantity: int
    unit_price: str
    subtotal: str


class BulkEnrichResponse(BaseModel):
    total_rows: int
    unique_valid: int
    duplicates: int
    invalid: int
    invalid_examples: list[str]
    found: int
    not_found: int
    quote_lines: list[BulkQuoteLine]
    quote_total: str
    quote_total_cents: int
    custom_quote: bool
    self_service_max: int
    csv: str


@router.post("/enrich", response_model=BulkEnrichResponse)
def enrich_bulk_order(
    body: BulkEnrichRequest,
    request: Request,
    admin: User = Depends(require_admin_user),
    db: Session = Depends(get_db),
):
    if len(body.content) > MAX_CONTENT_CHARS:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Arquivo grande demais para o painel. Use scripts/bulk_enrich.py.",
        )
    if body.content.count("\n") > MAX_UNIQUE_GTINS * 2:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Arquivo com linhas demais para o painel. Use scripts/bulk_enrich.py.",
        )

    result = enrich_content(db.get_bind(), body.content)
    if result.unique_valid > MAX_UNIQUE_GTINS:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Mais de {MAX_UNIQUE_GTINS:,} GTINs únicos. Use scripts/bulk_enrich.py.".replace(",", "."),
        )

    db.add(
        AdminAuditLog(
            actor_user_id=admin.id,
            action="bulk_enrich",
            payload={
                "filename": body.filename,
                "unique_valid": result.unique_valid,
                "found": result.found,
                "quote_total_cents": result.quote.total_cents,
            },
            ip=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
        )
    )
    db.commit()

    return BulkEnrichResponse(
        total_rows=result.total_rows,
        unique_valid=result.unique_valid,
        duplicates=result.duplicates,
        invalid=result.invalid,
        invalid_examples=result.invalid_examples,
        found=result.found,
        not_found=result.not_found,
        quote_lines=[
            BulkQuoteLine(quantity=qty, unit_price=format_brl(unit), subtotal=format_brl(subtotal))
            for qty, unit, subtotal in result.quote.lines
        ],
        quote_total=result.quote.total_brl,
        quote_total_cents=result.quote.total_cents,
        custom_quote=result.quote.custom_quote,
        self_service_max=BULK_SELF_SERVICE_MAX,
        csv=result.csv_text,
    )
