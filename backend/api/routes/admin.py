"""Admin endpoints for multi-tenant onboarding, allowed domains, API keys, and data lifecycle."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status

from api.middleware.auth import require_admin_key
from api.models.schemas import (
    ApiKeyCreatedResponse,
    ApiKeyCreateRequest,
    ApiKeyInfoResponse,
    TenantDataDeleteResponse,
    TenantResponse,
    TenantSummaryResponse,
    TenantUpdateRequest,
    TenantUpsertRequest,
)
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
        is_active=detail.is_active,
        created_at=detail.created_at,
        updated_at=detail.updated_at,
    )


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
    try:
        validate_client_id(client_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    detail = await repo.get_tenant_detail(client_id)
    if detail is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    return _to_tenant_response(detail)


@router.patch(
    "/tenants/{client_id}",
    response_model=TenantResponse,
    summary="Update tenant domains, widget config, or active status",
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
        is_active=body.is_active,
    )
    if detail is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    return _to_tenant_response(detail)


@router.delete(
    "/tenants/{client_id}/data",
    response_model=TenantDataDeleteResponse,
    summary="Delete all indexed documents, jobs, and sessions for a tenant",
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
    try:
        validate_client_id(client_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    detail = await repo.get_tenant_detail(client_id)
    if detail is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")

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
    try:
        validate_client_id(client_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    detail = await repo.get_tenant_detail(client_id)
    if detail is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")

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
    try:
        validate_client_id(client_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    detail = await repo.get_tenant_detail(client_id)
    if detail is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")

    revoked = await repo.revoke_api_key(detail.id, key_id)
    if not revoked:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active API key not found for this tenant.",
        )
