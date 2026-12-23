"""Repository abstractions and PostgreSQL + pgvector implementations."""

from repositories.rag_repository import (
    ApiKeyRecord,
    AuthenticatedTenant,
    ChatHistoryTurn,
    ChatSessionRecord,
    ChunkRecordInput,
    IndexEmbeddingMeta,
    IngestJobRecord,
    PostgresRAGRepository,
    RAGRepository,
    SearchCandidate,
    TenantDetail,
    TenantRecord,
    TenantSummary,
    build_hybrid_search_statement,
    compute_chunk_hash,
    get_rag_repository,
)

__all__ = [
    "ApiKeyRecord",
    "AuthenticatedTenant",
    "ChatHistoryTurn",
    "ChatSessionRecord",
    "ChunkRecordInput",
    "IndexEmbeddingMeta",
    "IngestJobRecord",
    "PostgresRAGRepository",
    "RAGRepository",
    "SearchCandidate",
    "TenantDetail",
    "TenantRecord",
    "TenantSummary",
    "build_hybrid_search_statement",
    "compute_chunk_hash",
    "get_rag_repository",
]
