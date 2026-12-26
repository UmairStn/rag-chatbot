"""Offline schema, SQL compilation, and Alembic migration structure tests."""

from pathlib import Path
import uuid

from alembic.config import Config
from alembic.script import ScriptDirectory
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

from db.models import Base, DocumentChunk
from repositories.rag_repository import build_hybrid_search_statement


def test_orm_metadata_contains_all_required_tables():
    expected_tables = {
        "tenants",
        "api_keys",
        "ingest_jobs",
        "documents",
        "document_chunks",
        "products",
        "chat_sessions",
        "chat_messages",
        "leads",
    }
    assert expected_tables.issubset(set(Base.metadata.tables.keys()))


def test_document_chunk_vector_fts_and_indexes():
    table = Base.metadata.tables["document_chunks"]
    embedding_col = table.c.embedding
    assert isinstance(embedding_col.type, Vector)
    assert embedding_col.type.dim == 768

    search_col = table.c.search_vector
    assert search_col.computed is not None
    assert search_col.computed.persisted is True

    index_names = {idx.name for idx in table.indexes}
    assert "ix_document_chunks_tenant_chunk_hash" in index_names
    assert "ix_document_chunks_search_vector" in index_names
    assert "ix_document_chunks_embedding_hnsw" in index_names


def test_tenant_foreign_keys_cascade_on_delete():
    for table_name in (
        "api_keys",
        "ingest_jobs",
        "documents",
        "document_chunks",
        "products",
        "chat_sessions",
        "chat_messages",
    ):
        table = Base.metadata.tables[table_name]
        tenant_fks = [fk for fk in table.foreign_keys if fk.column.table.name == "tenants"]
        assert tenant_fks, f"{table_name} missing foreign key to tenants"
        assert tenant_fks[0].ondelete == "CASCADE"


def test_hybrid_search_sql_compiles_with_tenant_isolation():
    tenant_id = uuid.uuid4()
    stmt = build_hybrid_search_statement(
        tenant_id=tenant_id,
        query_text="fast charger SKU-900",
        query_vector=[0.1] * 768,
        limit=40,
    )
    sql = str(stmt.compile(dialect=postgresql.dialect()))
    assert "vec_candidates" in sql
    assert "fts_candidates" in sql
    assert "FULL OUTER JOIN" in sql
    assert "document_chunks.tenant_id" in sql
    assert "websearch_to_tsquery" in sql


def test_alembic_migrations_load_cleanly():
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    assert heads == ["003_leads_and_business_info"]
    for rev in script.walk_revisions():
        assert len(rev.revision) <= 32, f"Alembic revision ID exceeds VARCHAR(32): {rev.revision}"


def test_part4_and_part6_columns_and_leads_table():
    sessions_table = Base.metadata.tables["chat_sessions"]
    assert "expires_at" in sessions_table.c
    assert "ix_chat_sessions_expires_at" in {idx.name for idx in sessions_table.indexes}

    jobs_table = Base.metadata.tables["ingest_jobs"]
    assert "total_urls" in jobs_table.c
    assert "pages_skipped" in jobs_table.c

    tenants_table = Base.metadata.tables["tenants"]
    assert "business_info" in tenants_table.c

    leads_table = Base.metadata.tables["leads"]
    assert {"tenant_id", "session_id", "email", "phone", "inquiry", "status"}.issubset(
        set(leads_table.c.keys())
    )
