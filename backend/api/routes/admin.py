"""Admin endpoints for multi-tenant onboarding, ingestion, analytics, API keys, and leads."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from api.middleware.auth import require_admin_key
from api.models.schemas import (
    AdminIngestRequest,
    ApiKeyCreatedResponse,
    ApiKeyCreateRequest,
    ApiKeyInfoResponse,
    IngestAcceptedResponse,
    IngestJobStatusResponse,
    LeadResponse,
    LeadStatusUpdateRequest,
    TenantAnalyticsResponse,
    TenantDataDeleteResponse,
    TenantResponse,
    TenantSummaryResponse,
    TenantUpdateRequest,
    TenantUpsertRequest,
    UnansweredQuestionResponse,
)
from api.routes.ingest import enqueue_ingest_job, to_ingest_job_status_response
from core.config import get_settings
from core.security import generate_tenant_api_key
from core.validation import validate_client_id
from repositories.rag_repository import RAGRepository, TenantDetail, get_rag_repository

router = APIRouter(
    prefix="/api/v1/admin",
    tags=["Admin"],
    dependencies=[Depends(require_admin_key)],
)


def _to_tenant_response(detail: TenantDetail) -> TenantResponse:
    return TenantResponse(
        id=detail.id,
        client_id=detail.slug,
        name=detail.name,
        allowed_domains=list(detail.allowed_domains),
        widget_config=dict(detail.widget_config),
        business_info=dict(detail.business_info),
        is_active=detail.is_active,
        created_at=detail.created_at,
        updated_at=detail.updated_at,
    )


async def _require_tenant_detail(client_id: str, repo: RAGRepository) -> TenantDetail:
    try:
        validate_client_id(client_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    detail = await repo.get_tenant_detail(client_id)
    if detail is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    return detail


@router.post(
    "/tenants",
    response_model=TenantResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create or update a tenant",
)
async def upsert_tenant(
    body: TenantUpsertRequest,
    repo: RAGRepository = Depends(get_rag_repository),
):
    try:
        validate_client_id(body.client_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    detail = await repo.upsert_tenant(
        client_id=body.client_id,
        name=body.name,
        allowed_domains=body.allowed_domains,
        widget_config=body.widget_config,
        business_info=body.business_info,
        is_active=body.is_active,
    )
    return _to_tenant_response(detail)


@router.get(
    "/tenants",
    response_model=list[TenantSummaryResponse],
    summary="List tenants with document and chunk counts",
)
async def list_tenants(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    repo: RAGRepository = Depends(get_rag_repository),
):
    items = await repo.list_tenants(limit=limit, offset=offset)
    return [
        TenantSummaryResponse(
            id=item.id,
            client_id=item.client_id,
            name=item.name,
            is_active=item.is_active,
            allowed_domains=item.allowed_domains,
            document_count=item.document_count,
            chunk_count=item.chunk_count,
            created_at=item.created_at,
        )
        for item in items
    ]


@router.get(
    "/tenants/{client_id}",
    response_model=TenantResponse,
    summary="Get tenant configuration",
)
async def get_tenant(
    client_id: str,
    repo: RAGRepository = Depends(get_rag_repository),
):
    detail = await _require_tenant_detail(client_id, repo)
    return _to_tenant_response(detail)


@router.patch(
    "/tenants/{client_id}",
    response_model=TenantResponse,
    summary="Update tenant domains, widget config, business info, or active status",
)
async def update_tenant(
    client_id: str,
    body: TenantUpdateRequest,
    repo: RAGRepository = Depends(get_rag_repository),
):
    try:
        validate_client_id(client_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    detail = await repo.update_tenant_settings(
        client_id=client_id,
        name=body.name,
        allowed_domains=body.allowed_domains,
        widget_config=body.widget_config,
        business_info=body.business_info,
        is_active=body.is_active,
    )
    if detail is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    return _to_tenant_response(detail)


@router.post(
    "/tenants/{client_id}/ingest",
    response_model=IngestAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Trigger website ingestion for a tenant (admin)",
)
async def admin_trigger_ingest(
    request: Request,
    client_id: str,
    body: AdminIngestRequest,
    repo: RAGRepository = Depends(get_rag_repository),
):
    detail = await _require_tenant_detail(client_id, repo)
    return await enqueue_ingest_job(
        request=request,
        tenant_id=detail.id,
        tenant_slug=detail.slug,
        url=body.url,
        use_sitemap=bool(body.use_sitemap),
        force_reindex=bool(body.force_reindex),
        resume=True if body.resume is None else bool(body.resume),
        max_urls=int(body.max_urls or 100),
        include_paths=body.include_paths,
        exclude_paths=body.exclude_paths,
        render_js=bool(body.render_js),
        repo=repo,
    )


@router.get(
    "/tenants/{client_id}/ingest",
    response_model=list[IngestJobStatusResponse],
    summary="List recent ingestion jobs for a tenant",
)
async def admin_list_ingest_jobs(
    client_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    repo: RAGRepository = Depends(get_rag_repository),
):
    detail = await _require_tenant_detail(client_id, repo)
    jobs = await repo.list_ingest_jobs(detail.id, limit=limit)
    return [to_ingest_job_status_response(job, detail.slug) for job in jobs]


@router.get(
    "/tenants/{client_id}/ingest/{job_id}",
    response_model=IngestJobStatusResponse,
    summary="Poll a specific ingestion job for a tenant",
)
async def admin_get_ingest_job(
    client_id: str,
    job_id: uuid.UUID,
    repo: RAGRepository = Depends(get_rag_repository),
):
    detail = await _require_tenant_detail(client_id, repo)
    job = await repo.get_ingest_job(detail.id, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ingestion job not found for this tenant.",
        )
    return to_ingest_job_status_response(job, detail.slug)


@router.get(
    "/tenants/{client_id}/analytics",
    response_model=TenantAnalyticsResponse,
    summary="Get usage metrics, feedback counts, and unanswered questions",
)
async def admin_get_tenant_analytics(
    client_id: str,
    repo: RAGRepository = Depends(get_rag_repository),
):
    detail = await _require_tenant_detail(client_id, repo)
    cfg = get_settings()
    analytics = await repo.get_tenant_analytics(
        detail.id,
        encryption_key=cfg.chat_encryption_key,
    )
    return TenantAnalyticsResponse(
        client_id=detail.slug,
        total_documents=analytics.total_documents,
        total_chunks=analytics.total_chunks,
        total_products=analytics.total_products,
        total_sessions=analytics.total_sessions,
        total_messages=analytics.total_messages,
        thumbs_up=analytics.thumbs_up,
        thumbs_down=analytics.thumbs_down,
        total_leads=analytics.total_leads,
        unanswered_questions=[
            UnansweredQuestionResponse(
                id=item.id,
                question=item.question,
                answer=item.answer,
                feedback_score=item.feedback_score,
                created_at=item.created_at,
            )
            for item in analytics.unanswered_questions
        ],
    )


@router.get(
    "/tenants/{client_id}/leads",
    response_model=list[LeadResponse],
    summary="List captured leads for a tenant",
)
async def list_tenant_leads(
    client_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    repo: RAGRepository = Depends(get_rag_repository),
):
    detail = await _require_tenant_detail(client_id, repo)
    leads = await repo.list_leads(detail.id, limit=limit, offset=offset)
    return [
        LeadResponse(
            id=lead.id,
            session_id=lead.session_id,
            name=lead.name,
            email=lead.email,
            phone=lead.phone,
            inquiry=lead.inquiry,
            source_query=lead.source_query,
            status=lead.status,
            created_at=lead.created_at,
        )
        for lead in leads
    ]


@router.patch(
    "/tenants/{client_id}/leads/{lead_id}",
    response_model=LeadResponse,
    summary="Update lead status (new / contacted)",
)
async def update_tenant_lead_status(
    client_id: str,
    lead_id: uuid.UUID,
    body: LeadStatusUpdateRequest,
    repo: RAGRepository = Depends(get_rag_repository),
):
    detail = await _require_tenant_detail(client_id, repo)
    lead = await repo.update_lead_status(detail.id, lead_id, body.status)
    if lead is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lead not found.")
    return LeadResponse(
        id=lead.id,
        session_id=lead.session_id,
        name=lead.name,
        email=lead.email,
        phone=lead.phone,
        inquiry=lead.inquiry,
        source_query=lead.source_query,
        status=lead.status,
        created_at=lead.created_at,
    )


@router.delete(
    "/tenants/{client_id}/data",
    response_model=TenantDataDeleteResponse,
    summary="Delete all indexed documents, jobs, sessions, and leads for a tenant",
)
async def delete_tenant_data(
    client_id: str,
    repo: RAGRepository = Depends(get_rag_repository),
):
    try:
        validate_client_id(client_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    counts = await repo.delete_tenant_data(client_id)
    if counts is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    return TenantDataDeleteResponse(
        status="deleted",
        client_id=client_id,
        documents_deleted=counts["documents_deleted"],
        ingest_jobs_deleted=counts["ingest_jobs_deleted"],
        chat_sessions_deleted=counts["chat_sessions_deleted"],
        leads_deleted=counts.get("leads_deleted", 0),
    )


@router.post(
    "/tenants/{client_id}/keys",
    response_model=ApiKeyCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Mint a new per-tenant API key",
)
async def create_tenant_api_key(
    client_id: str,
    body: ApiKeyCreateRequest,
    repo: RAGRepository = Depends(get_rag_repository),
):
    detail = await _require_tenant_detail(client_id, repo)
    raw_key, key_prefix, key_hash = generate_tenant_api_key()
    created = await repo.create_api_key(
        tenant_id=detail.id,
        key_prefix=key_prefix,
        key_hash=key_hash,
        name=body.name,
    )
    return ApiKeyCreatedResponse(
        id=created.id,
        client_id=detail.slug,
        name=created.name,
        key_prefix=created.key_prefix,
        api_key=raw_key,
        created_at=created.created_at,
    )


@router.get(
    "/tenants/{client_id}/keys",
    response_model=list[ApiKeyInfoResponse],
    summary="List tenant API keys",
)
async def list_tenant_api_keys(
    client_id: str,
    repo: RAGRepository = Depends(get_rag_repository),
):
    detail = await _require_tenant_detail(client_id, repo)
    keys = await repo.list_api_keys(detail.id)
    return [
        ApiKeyInfoResponse(
            id=k.id,
            key_prefix=k.key_prefix,
            name=k.name,
            is_active=k.is_active,
            last_used_at=k.last_used_at,
            created_at=k.created_at,
        )
        for k in keys
    ]


@router.delete(
    "/tenants/{client_id}/keys/{key_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke a tenant API key",
)
async def revoke_tenant_api_key(
    client_id: str,
    key_id: uuid.UUID,
    repo: RAGRepository = Depends(get_rag_repository),
):
    detail = await _require_tenant_detail(client_id, repo)
    revoked = await repo.revoke_api_key(detail.id, key_id)
    if not revoked:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active API key not found for this tenant.",
        )
