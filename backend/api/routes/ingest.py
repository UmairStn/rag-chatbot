"""Website ingestion endpoints - async 202 Accepted jobs + job status polling."""

import asyncio
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status

from api.middleware.auth import enforce_tenant_ownership, require_tenant_key
from api.models.schemas import (
    IngestAcceptedResponse,
    IngestJobStatusResponse,
    IngestRequest,
)
from core.config import get_settings
from core.rate_limit import (
    _is_rate_limit_disabled,
    get_api_key_or_ip_rate_key,
    limiter,
)
from core.ssrf import SSRFValidationError, validate_safe_urls
from repositories.rag_repository import AuthenticatedTenant, RAGRepository, get_rag_repository
from services.ingest_runner import run_ingest_job

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/ingest", tags=["Ingestion"])
legacy_router = APIRouter(prefix="/ingest", tags=["Ingestion (Legacy)"], deprecated=True)


def _schedule_background_job(request: Request, coro) -> None:
    task = asyncio.create_task(coro)
    tasks: set[asyncio.Task] | None = getattr(request.app.state, "ingest_tasks", None)
    if tasks is not None:
        tasks.add(task)
        task.add_done_callback(tasks.discard)


async def _handle_async_ingest(
    request: Request,
    body: IngestRequest,
    auth_tenant: AuthenticatedTenant,
    repo: RAGRepository,
) -> IngestAcceptedResponse:
    if not body.url or not body.client_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="url and client_id are required",
        )

    if isinstance(body.url, list) and len(body.url) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="url list cannot be empty",
        )

    tenant_slug = enforce_tenant_ownership(auth_tenant, body.client_id)

    try:
        validated_urls = validate_safe_urls(body.url)
    except SSRFValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    existing_active = await repo.find_active_ingest_job(auth_tenant.tenant_id, validated_urls)
    if existing_active is not None:
        return IngestAcceptedResponse(
            status=existing_active.status,
            job_id=existing_active.id,
            client_id=tenant_slug,
            message="An active ingestion job for these URL(s) is already in progress.",
        )

    job = await repo.create_ingest_job(
        tenant_id=auth_tenant.tenant_id,
        source_urls=validated_urls,
        use_sitemap=bool(body.use_sitemap),
        force_reindex=bool(body.force_reindex),
    )

    # Use overridden repo in offline tests; otherwise run_ingest_job opens a fresh bg AsyncSession
    override = request.app.dependency_overrides.get(get_rag_repository)
    bg_repo = override() if override is not None else None

    _schedule_background_job(
        request,
        run_ingest_job(
            job_id=job.id,
            tenant_id=auth_tenant.tenant_id,
            client_id=tenant_slug,
            url=body.url,
            use_sitemap=bool(body.use_sitemap),
            force_reindex=bool(body.force_reindex),
            resume=True if body.resume is None else bool(body.resume),
            max_urls=int(body.max_urls or 100),
            include_paths=body.include_paths,
            exclude_paths=body.exclude_paths,
            render_js=bool(body.render_js),
            repo=bg_repo,
        ),
    )

    return IngestAcceptedResponse(
        status="pending",
        job_id=job.id,
        client_id=tenant_slug,
        message=f"Ingestion job queued for {tenant_slug}. Poll /api/v1/ingest/{job.id} for progress.",
    )


@router.post(
    "",
    response_model=IngestAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue website ingestion job",
    description=(
        "Validate SSRF rules, enqueue a resumable batch-committed ingestion job, and return 202 Accepted with job_id."
    ),
)
@limiter.limit(
    lambda: get_settings().rate_limit_ingest,
    key_func=get_api_key_or_ip_rate_key,
    exempt_when=_is_rate_limit_disabled,
)
async def ingest_website_v1(
    request: Request,
    body: IngestRequest,
    auth_tenant: AuthenticatedTenant = Depends(require_tenant_key),
    repo: RAGRepository = Depends(get_rag_repository),
):
    """Enqueue background website ingestion for the authenticated tenant."""
    return await _handle_async_ingest(request, body, auth_tenant, repo)


@router.get(
    "/{job_id}",
    response_model=IngestJobStatusResponse,
    summary="Get ingestion job status and progress",
)
async def get_ingest_job_status(
    job_id: uuid.UUID,
    auth_tenant: AuthenticatedTenant = Depends(require_tenant_key),
    repo: RAGRepository = Depends(get_rag_repository),
):
    """Poll progress for an ingestion job owned by the authenticated tenant."""
    job = await repo.get_ingest_job(auth_tenant.tenant_id, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ingestion job not found for this tenant.",
        )
    return IngestJobStatusResponse(
        job_id=job.id,
        client_id=auth_tenant.tenant_slug,
        status=job.status,
        total_urls=job.total_urls,
        pages_scraped=job.pages_scraped,
        pages_skipped=job.pages_skipped,
        chunks_indexed=job.chunks_indexed,
        progress_percent=job.progress_percent,
        error_message=job.error_message,
        started_at=job.started_at,
        completed_at=job.completed_at,
        created_at=job.created_at,
    )


@legacy_router.post(
    "",
    response_model=IngestAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue website ingestion (deprecated; use /api/v1/ingest)",
)
@limiter.limit(
    lambda: get_settings().rate_limit_ingest,
    key_func=get_api_key_or_ip_rate_key,
    exempt_when=_is_rate_limit_disabled,
)
async def ingest_website_legacy(
    request: Request,
    body: IngestRequest,
    auth_tenant: AuthenticatedTenant = Depends(require_tenant_key),
    repo: RAGRepository = Depends(get_rag_repository),
):
    """Deprecated alias for POST /api/v1/ingest."""
    return await _handle_async_ingest(request, body, auth_tenant, repo)
