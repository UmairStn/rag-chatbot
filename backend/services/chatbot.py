"""
Hybrid & Bounded Agentic RAG chatbot service.

Pipeline:
1. Validate client_id & load/create expiring encrypted chat session
2. Fast-path simple greetings without wasting embedding/LLM quota
3. When tool-calling is enabled (max_steps <= 3), let Gemini choose among
   search_knowledge_base, search_products, get_business_info, and capture_lead
4. Otherwise run conditional query rewrite + PostgreSQL hybrid search + BM25 RRF
5. Return or stream a grounded response with verified citations, product_links, and message_id
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
import logging
import math
import re
from typing import Any
import uuid

from core.config import Settings, get_settings
from core.validation import validate_client_id
from db.session import get_session_factory
from repositories.rag_repository import (
    ChatHistoryTurn,
    IndexEmbeddingMeta,
    PostgresRAGRepository,
    RAGRepository,
)
from services.agent_tools import (
    TOOL_DECLARATIONS,
    AgentExecutionContext,
    execute_tool_call,
)
from services.llm_client import ChatProvider, EmbeddingProvider, get_llm_client

logger = logging.getLogger(__name__)

GREETING_WORDS = {
    "hi",
    "hello",
    "hey",
    "hola",
    "greetings",
    "good morning",
    "good afternoon",
    "good evening",
    "thanks",
    "thank you",
    "ty",
    "bye",
    "goodbye",
}

REFERENTIAL_TOKENS = frozenset(
    {
        "it",
        "its",
        "that",
        "this",
        "those",
        "these",
        "they",
        "them",
        "their",
        "one",
        "ones",
        "first",
        "second",
        "third",
        "last",
        "former",
        "latter",
        "above",
        "more",
        "else",
        "same",
        "price",
        "cost",
        "warranty",
        "color",
        "colors",
        "size",
        "sizes",
        "spec",
        "specs",
        "shipping",
    }
)

REWRITE_SYSTEM_PROMPT = (
    "Rewrite the follow-up user question into a concise standalone search query using the "
    "conversation history. Preserve exact product names, SKUs, or topics referenced. "
    "Return ONLY the standalone query text with no quotes or explanation."
)

SYSTEM_PROMPT = (
    "You are a helpful, accurate website assistant. Answer the user's question using ONLY "
    "the retrieved website context below.\n"
    "- If the context does not contain enough information to answer, say so clearly without guessing.\n"
    "- Never invent prices, specifications, or URLs.\n"
    "- When recommending products or pages present in the context, include their exact URL from the context if helpful.\n"
    "- Keep responses clear, concise, and well-formatted.\n\n"
    "Retrieved Context:\n{context}"
)

AGENT_SYSTEM_PROMPT = (
    "You are a helpful, accurate website assistant with structured tools.\n"
    "Rules:\n"
    "- Use `search_products` for product catalog, pricing, SKU, or stock questions.\n"
    "- Use `search_knowledge_base` for policies, FAQs, guides, and general website info.\n"
    "- Use `get_business_info` for store hours, contact info, address, or business summary.\n"
    "- Use `capture_lead` when the website lacks the answer and the user asks to be contacted "
    "(or provides their email/phone for follow-up). If they want follow-up without giving contact info, ask for an email or phone number.\n"
    "- Answer using ONLY facts returned by tools. Never invent prices, specifications, or URLs.\n"
    "- Keep responses clear, concise, and well-formatted."
)


@dataclass
class ChatTurnOutput:
    """Structured result returned by chat_with_agent_session."""

    answer: str
    product_links: list[str]
    session_id: str
    message_id: uuid.UUID | None = None
    citations: list[dict[str, str]] = field(default_factory=list)


def _is_simple_greeting(query: str) -> bool:
    normalized = re.sub(r"[^\w\s]", "", (query or "").lower()).strip()
    return normalized in GREETING_WORDS


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def _needs_contextual_rewrite(query: str, history: list[ChatHistoryTurn]) -> bool:
    """Return True only when history exists and query looks like an ambiguous follow-up."""
    if not history:
        return False
    tokens = _tokenize(query)
    if not tokens:
        return False
    if any(tok in REFERENTIAL_TOKENS for tok in tokens):
        return True
    return len(tokens) <= 5


async def _rewrite_followup_query(
    client: ChatProvider,
    history: list[ChatHistoryTurn],
    user_query: str,
) -> str:
    """Rewrite a follow-up query into a standalone search query using recent turns."""
    history_dicts = [{"role": t.role, "content": t.content} for t in history]
    try:
        rewritten = await asyncio.to_thread(
            client.generate,
            REWRITE_SYSTEM_PROMPT,
            f"Follow-up question: {user_query}",
            0.0,
            history_dicts,
            64,
        )
        cleaned = (rewritten or "").strip().strip('"').strip("'")
        return cleaned or user_query
    except Exception as exc:
        logger.warning("Conditional query rewrite failed; using original query: %s", exc)
        return user_query


def compute_bm25_scores(
    query: str,
    documents: list[str],
    k1: float = 1.5,
    b: float = 0.75,
) -> list[float]:
    """Compute BM25 relevance scores across documents using pure Python."""
    if not documents:
        return []

    query_tokens = _tokenize(query)
    if not query_tokens:
        return [0.0] * len(documents)

    tokenized_docs = [_tokenize(doc) for doc in documents]
    doc_count = len(tokenized_docs)
    avg_dl = sum(len(d) for d in tokenized_docs) / max(1, doc_count)
    if avg_dl == 0:
        return [0.0] * doc_count

    df: Counter[str] = Counter()
    tf_list: list[Counter[str]] = []
    for doc_tokens in tokenized_docs:
        counts = Counter(doc_tokens)
        tf_list.append(counts)
        for term in counts.keys():
            df[term] += 1

    scores: list[float] = []
    for doc_tokens, tf in zip(tokenized_docs, tf_list):
        dl = len(doc_tokens)
        score = 0.0
        for term in set(query_tokens):
            term_freq = tf.get(term, 0)
            if term_freq == 0:
                continue
            n_q = df.get(term, 0)
            idf = math.log((doc_count - n_q + 0.5) / (n_q + 0.5) + 1.0)
            denom = term_freq + k1 * (1.0 - b + b * (dl / avg_dl))
            score += idf * ((term_freq * (k1 + 1.0)) / denom)
        scores.append(score)

    return scores


def fuse_and_expand_results(
    all_ids: list[str],
    all_docs: list[str],
    all_metas: list[dict[str, Any]],
    vector_ranked_ids: list[str],
    query: str,
    top_k: int = 5,
    rrf_k: int = 60,
) -> list[dict[str, Any]]:
    """Fuse dense vector ranks and BM25 ranks via RRF, deduplicate, and expand to parent sections."""
    if not all_ids:
        return []

    id_to_idx = {doc_id: idx for idx, doc_id in enumerate(all_ids)}
    rrf_scores: dict[str, float] = {}

    for rank, doc_id in enumerate(vector_ranked_ids, start=1):
        if doc_id in id_to_idx:
            rrf_scores[doc_id] = rrf_scores.get(doc_id, 0.0) + (1.0 / (rrf_k + rank))

    bm25_list = compute_bm25_scores(query, all_docs)
    bm25_ranked = sorted(
        [(idx, score) for idx, score in enumerate(bm25_list) if score > 0.0],
        key=lambda item: item[1],
        reverse=True,
    )
    for rank, (idx, _) in enumerate(bm25_ranked[:15], start=1):
        doc_id = all_ids[idx]
        rrf_scores[doc_id] = rrf_scores.get(doc_id, 0.0) + (1.0 / (rrf_k + rank))

    if not rrf_scores:
        return []

    sorted_ids = sorted(rrf_scores.keys(), key=lambda doc_id: rrf_scores[doc_id], reverse=True)

    selected: list[dict[str, Any]] = []
    seen_parents: set[tuple[str, str, str]] = set()

    for doc_id in sorted_ids:
        idx = id_to_idx[doc_id]
        meta = all_metas[idx] if idx < len(all_metas) and isinstance(all_metas[idx], dict) else {}
        parent_text = str(meta.get("parent_text") or all_docs[idx])
        source_url = str(meta.get("source_url") or "")
        section_title = str(meta.get("section_title") or "")
        page_title = str(meta.get("page_title") or "")
        dedup_key = (source_url, section_title, parent_text[:160])

        if dedup_key in seen_parents:
            continue
        seen_parents.add(dedup_key)

        links_raw = meta.get("product_links") or ""
        if isinstance(links_raw, list):
            links = [str(u).strip() for u in links_raw if str(u).strip()]
        else:
            links = [u.strip() for u in str(links_raw).split("|") if u.strip()]

        selected.append(
            {
                "id": doc_id,
                "score": rrf_scores[doc_id],
                "parent_text": parent_text,
                "source_url": source_url,
                "page_title": page_title,
                "section_title": section_title,
                "product_links": links,
            }
        )
        if len(selected) >= top_k:
            break

    return selected


def _verify_index_compat(
    meta: IndexEmbeddingMeta,
    embedding_provider: EmbeddingProvider,
) -> None:
    if meta.embedding_model != embedding_provider.embedding_model:
        raise ValueError(
            f"Index for this client uses embedding model '{meta.embedding_model}', which does not match "
            f"configured '{embedding_provider.embedding_model}'. Re-index with force_reindex=true."
        )
    if int(meta.embedding_dim) != int(embedding_provider.embedding_dimension):
        raise ValueError(
            f"Index embedding dimension {meta.embedding_dim} does not match configured "
            f"{embedding_provider.embedding_dimension}. Re-index with force_reindex=true."
        )


def _format_context_block(hits: list[dict[str, Any]]) -> str:
    blocks: list[str] = []
    for idx, hit in enumerate(hits, start=1):
        header = (
            f"[Source {idx}] Page: {hit.get('page_title') or 'N/A'} | "
            f"Section: {hit.get('section_title') or 'N/A'} | "
            f"URL: {hit.get('source_url') or 'N/A'}"
        )
        blocks.append(f"{header}\n{hit['parent_text']}")
    return "\n\n---\n\n".join(blocks)


def _collect_verified_product_links(hits: list[dict[str, Any]], max_links: int = 5) -> list[str]:
    links: list[str] = []
    seen: set[str] = set()
    for hit in hits:
        for url in hit.get("product_links") or []:
            if url not in seen:
                seen.add(url)
                links.append(url)
                if len(links) >= max_links:
                    return links
    return links


def _collect_citations_from_hits(hits: list[dict[str, Any]]) -> list[dict[str, str]]:
    citations: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for hit in hits:
        url = str(hit.get("source_url") or "").strip()
        section = str(hit.get("section_title") or "").strip()
        title = str(hit.get("page_title") or url).strip()
        if not url:
            continue
        key = (url, section)
        if key in seen:
            continue
        seen.add(key)
        citations.append(
            {
                "title": title[:200],
                "url": url,
                "section_title": section[:200],
            }
        )
    return citations


async def _prepare_rag_turn(
    user_query: str,
    client_id: str,
    session_id: str | None,
    cfg: Settings,
    client: EmbeddingProvider & ChatProvider,
    repo: RAGRepository,
    *,
    skip_retrieval: bool = False,
) -> dict[str, Any]:
    """Resolve session, load history, and optionally run static hybrid retrieval."""
    ext_session_id = (session_id or "").strip() or uuid.uuid4().hex

    if _is_simple_greeting(user_query):
        tenant = await repo.get_tenant(client_id)
        db_session = None
        if tenant is not None:
            db_session = await repo.get_or_create_chat_session(
                tenant.id, ext_session_id, ttl_hours=cfg.session_ttl_hours
            )
        return {
            "is_greeting": True,
            "tenant": tenant,
            "db_session": db_session,
            "external_session_id": ext_session_id,
            "hits": [],
            "history": [],
            "product_links": [],
            "citations": [],
        }

    tenant = await repo.get_tenant(client_id)
    if tenant is None:
        raise ValueError(
            f"No indexed data found for client '{client_id}'. Please ingest a website first."
        )

    meta = await repo.get_tenant_embedding_meta(tenant.id)
    if meta is None:
        raise ValueError(
            f"No indexed data found for client '{client_id}'. Please ingest a website first."
        )

    _verify_index_compat(meta, client)

    db_session = await repo.get_or_create_chat_session(
        tenant.id,
        ext_session_id,
        ttl_hours=cfg.session_ttl_hours,
    )
    history = await repo.get_recent_chat_messages(
        tenant.id,
        db_session.id,
        limit=cfg.chat_history_window,
        encryption_key=cfg.chat_encryption_key,
    )

    if skip_retrieval:
        return {
            "is_greeting": False,
            "tenant": tenant,
            "db_session": db_session,
            "external_session_id": ext_session_id,
            "hits": [],
            "history": history,
            "product_links": [],
            "citations": [],
        }

    retrieval_query = user_query
    if _needs_contextual_rewrite(user_query, history):
        retrieval_query = await _rewrite_followup_query(client, history, user_query)

    query_vector = await asyncio.to_thread(client.embed_query, retrieval_query)
    candidates = await repo.hybrid_search_candidates(
        tenant_id=tenant.id,
        query_text=retrieval_query,
        query_vector=query_vector,
        limit=40,
    )
    if not candidates:
        return {
            "is_greeting": False,
            "tenant": tenant,
            "db_session": db_session,
            "external_session_id": ext_session_id,
            "hits": [],
            "history": history,
            "product_links": [],
            "citations": [],
        }

    all_ids = [c.id for c in candidates]
    all_docs = [c.enriched_text for c in candidates]
    all_metas = [
        {
            "parent_text": c.parent_text,
            "source_url": c.source_url,
            "page_title": c.page_title,
            "section_title": c.section_title,
            "product_links": c.product_links,
        }
        for c in candidates
    ]
    vector_ranked_ids = [
        c.id
        for c in sorted(
            [c for c in candidates if c.vector_rank is not None],
            key=lambda c: c.vector_rank if c.vector_rank is not None else 999999,
        )
    ]

    hits = fuse_and_expand_results(
        all_ids=all_ids,
        all_docs=all_docs,
        all_metas=all_metas,
        vector_ranked_ids=vector_ranked_ids,
        query=retrieval_query,
        top_k=5,
    )
    product_links = _collect_verified_product_links(hits, max_links=5)
    citations = _collect_citations_from_hits(hits)
    return {
        "is_greeting": False,
        "tenant": tenant,
        "db_session": db_session,
        "external_session_id": ext_session_id,
        "hits": hits,
        "history": history,
        "product_links": product_links,
        "citations": citations,
    }


def _build_agent_contents(
    history: list[ChatHistoryTurn],
    user_query: str,
) -> list[dict[str, Any]]:
    contents: list[dict[str, Any]] = []
    for turn in history:
        role = "model" if turn.role in ("assistant", "model") else "user"
        text = (turn.content or "").strip()
        if text:
            contents.append({"role": role, "parts": [{"text": text}]})
    contents.append({"role": "user", "parts": [{"text": user_query}]})
    return contents


async def _run_bounded_agent(
    user_query: str,
    client_id: str,
    prepared: dict[str, Any],
    cfg: Settings,
    client: EmbeddingProvider & ChatProvider,
    repo: RAGRepository,
    *,
    prefer_stream_synthesis: bool = False,
) -> tuple[str | None, list[str], list[dict[str, str]], list[str]]:
    """
    Execute up to cfg.agent_max_steps (<= 3) bounded tool-calling turns.

    Returns:
        (final_answer_or_none, product_links, citations, collected_context_blocks)
    """
    tenant = prepared["tenant"]
    db_session = prepared["db_session"]
    history: list[ChatHistoryTurn] = prepared["history"]
    max_steps = min(3, max(1, cfg.agent_max_steps))

    ctx = AgentExecutionContext(
        tenant_id=tenant.id,
        client_id=client_id,
        session_id=db_session.id if db_session is not None else None,
        source_query=user_query,
        repo=repo,
        embedder=client,
    )
    contents = _build_agent_contents(history, user_query)

    for step in range(max_steps):
        turn = await asyncio.to_thread(
            client.generate_with_tools,
            AGENT_SYSTEM_PROMPT,
            contents,
            TOOL_DECLARATIONS,
            0.2,
        )
        if not turn.tool_calls:
            return (
                turn.text or "",
                ctx.collected_links,
                ctx.collected_citations,
                ctx.context_blocks,
            )

        contents.append(
            {
                "role": "model",
                "parts": turn.raw_parts
                or [{"functionCall": {"name": tc.name, "args": tc.args}} for tc in turn.tool_calls],
            }
        )

        response_parts: list[dict[str, Any]] = []
        for tc in turn.tool_calls:
            tool_result = await execute_tool_call(tc, ctx)
            response_parts.append(
                {
                    "functionResponse": {
                        "name": tc.name,
                        "response": tool_result,
                    }
                }
            )
        contents.append({"role": "user", "parts": response_parts})

        # For SSE streaming, synthesize after tool results rather than consuming another non-streamed turn
        if prefer_stream_synthesis and step == max_steps - 2:
            return None, ctx.collected_links, ctx.collected_citations, ctx.context_blocks

    # Max steps reached without final text: synthesize one grounded answer from collected context
    if prefer_stream_synthesis:
        return None, ctx.collected_links, ctx.collected_citations, ctx.context_blocks

    context_text = "\n\n---\n\n".join(ctx.context_blocks) or "No additional website context was found."
    history_dicts = [{"role": t.role, "content": t.content} for t in history]
    synthesized = await asyncio.to_thread(
        client.generate,
        SYSTEM_PROMPT.format(context=context_text),
        user_query,
        0.2,
        history_dicts,
    )
    return synthesized, ctx.collected_links, ctx.collected_citations, ctx.context_blocks


async def _persist_turn(
    repo: RAGRepository,
    cfg: Settings,
    prepared: dict[str, Any],
    user_query: str,
    answer: str,
    *,
    citations: list[dict[str, str]] | None = None,
    product_links: list[str] | None = None,
) -> uuid.UUID | None:
    tenant = prepared.get("tenant")
    db_session = prepared.get("db_session")
    if tenant is None or db_session is None:
        return None
    sources = citations if citations is not None else (prepared.get("citations") or [])
    links = product_links if product_links is not None else (prepared.get("product_links") or [])
    return await repo.append_chat_turn(
        tenant_id=tenant.id,
        session_id=db_session.id,
        user_text=user_query,
        assistant_text=answer,
        sources=sources,
        product_links=links,
        encryption_key=cfg.chat_encryption_key,
    )


async def chat_with_agent_session(
    user_query: str,
    client_id: str,
    session_id: str | None = None,
    settings: Settings | None = None,
    llm_client: (EmbeddingProvider & ChatProvider) | None = None,
    repo: RAGRepository | None = None,
) -> ChatTurnOutput:
    """Answer a user query with bounded agentic RAG, citations, and encrypted session memory."""
    validate_client_id(client_id)
    if not user_query or not user_query.strip():
        raise ValueError("Query cannot be empty.")

    cfg = settings or get_settings()
    client = llm_client or get_llm_client(cfg)

    if repo is None:
        session_factory = get_session_factory(cfg)
        async with session_factory() as session:
            return await chat_with_agent_session(
                user_query=user_query,
                client_id=client_id,
                session_id=session_id,
                settings=cfg,
                llm_client=client,
                repo=PostgresRAGRepository(session),
            )

    use_agent = bool(cfg.agentic_rag_enabled and client.supports_tools)
    prepared = await _prepare_rag_turn(
        user_query=user_query,
        client_id=client_id,
        session_id=session_id,
        cfg=cfg,
        client=client,
        repo=repo,
        skip_retrieval=use_agent,
    )
    ext_session_id = prepared["external_session_id"]

    if prepared["is_greeting"]:
        answer = "Hello! How can I help you today?"
        msg_id = await _persist_turn(
            repo, cfg, prepared, user_query, answer, citations=[], product_links=[]
        )
        return ChatTurnOutput(
            answer=answer,
            product_links=[],
            session_id=ext_session_id,
            message_id=msg_id,
            citations=[],
        )

    if use_agent:
        ans, links, citations, _ = await _run_bounded_agent(
            user_query=user_query,
            client_id=client_id,
            prepared=prepared,
            cfg=cfg,
            client=client,
            repo=repo,
            prefer_stream_synthesis=False,
        )
        final_answer = (ans or "").strip() or (
            "I couldn't find relevant information in the indexed website content to answer that."
        )
        msg_id = await _persist_turn(
            repo,
            cfg,
            prepared,
            user_query,
            final_answer,
            citations=citations,
            product_links=links,
        )
        return ChatTurnOutput(
            answer=final_answer,
            product_links=links,
            session_id=ext_session_id,
            message_id=msg_id,
            citations=citations,
        )

    hits = prepared["hits"]
    if not hits:
        answer = "I couldn't find relevant information in the indexed website content to answer that."
        msg_id = await _persist_turn(
            repo, cfg, prepared, user_query, answer, citations=[], product_links=[]
        )
        return ChatTurnOutput(
            answer=answer,
            product_links=[],
            session_id=ext_session_id,
            message_id=msg_id,
            citations=[],
        )

    context_block = _format_context_block(hits)
    system_prompt = SYSTEM_PROMPT.format(context=context_block)
    history_dicts = [{"role": t.role, "content": t.content} for t in prepared["history"]]
    answer = await asyncio.to_thread(
        client.generate,
        system_prompt,
        user_query,
        0.2,
        history_dicts,
    )
    links = prepared["product_links"]
    citations = prepared["citations"]
    msg_id = await _persist_turn(
        repo,
        cfg,
        prepared,
        user_query,
        answer,
        citations=citations,
        product_links=links,
    )
    return ChatTurnOutput(
        answer=answer,
        product_links=links,
        session_id=ext_session_id,
        message_id=msg_id,
        citations=citations,
    )


async def chat_with_session(
    user_query: str,
    client_id: str,
    session_id: str | None = None,
    settings: Settings | None = None,
    llm_client: (EmbeddingProvider & ChatProvider) | None = None,
    repo: RAGRepository | None = None,
) -> tuple[str, list[str], str]:
    """Answer a user query returning (answer, product_links, session_id)."""
    res = await chat_with_agent_session(
        user_query=user_query,
        client_id=client_id,
        session_id=session_id,
        settings=settings,
        llm_client=llm_client,
        repo=repo,
    )
    return res.answer, res.product_links, res.session_id


async def stream_chat_with_session(
    user_query: str,
    client_id: str,
    session_id: str | None = None,
    settings: Settings | None = None,
    llm_client: (EmbeddingProvider & ChatProvider) | None = None,
    repo: RAGRepository | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Yield SSE events ('meta', 'token', 'done') for a grounded multi-turn chat."""
    validate_client_id(client_id)
    if not user_query or not user_query.strip():
        raise ValueError("Query cannot be empty.")

    cfg = settings or get_settings()
    client = llm_client or get_llm_client(cfg)

    if repo is None:
        session_factory = get_session_factory(cfg)
        async with session_factory() as session:
            async for event in stream_chat_with_session(
                user_query=user_query,
                client_id=client_id,
                session_id=session_id,
                settings=cfg,
                llm_client=client,
                repo=PostgresRAGRepository(session),
            ):
                yield event
            return

    use_agent = bool(cfg.agentic_rag_enabled and client.supports_tools)
    prepared = await _prepare_rag_turn(
        user_query=user_query,
        client_id=client_id,
        session_id=session_id,
        cfg=cfg,
        client=client,
        repo=repo,
        skip_retrieval=use_agent,
    )
    ext_session_id = prepared["external_session_id"]

    if prepared["is_greeting"]:
        answer = "Hello! How can I help you today?"
        yield {
            "event": "meta",
            "data": {"session_id": ext_session_id, "product_links": [], "citations": []},
        }
        yield {"event": "token", "data": {"text": answer}}
        msg_id = await _persist_turn(
            repo, cfg, prepared, user_query, answer, citations=[], product_links=[]
        )
        yield {
            "event": "done",
            "data": {
                "session_id": ext_session_id,
                "message_id": str(msg_id) if msg_id else None,
                "answer": answer,
                "product_links": [],
                "citations": [],
            },
        }
        return

    if use_agent:
        direct_answer, links, citations, context_blocks = await _run_bounded_agent(
            user_query=user_query,
            client_id=client_id,
            prepared=prepared,
            cfg=cfg,
            client=client,
            repo=repo,
            prefer_stream_synthesis=True,
        )
        yield {
            "event": "meta",
            "data": {
                "session_id": ext_session_id,
                "product_links": links,
                "citations": citations,
            },
        }

        if direct_answer is not None:
            final_answer = direct_answer or (
                "I couldn't find relevant information in the indexed website content to answer that."
            )
            yield {"event": "token", "data": {"text": final_answer}}
            msg_id = await _persist_turn(
                repo,
                cfg,
                prepared,
                user_query,
                final_answer,
                citations=citations,
                product_links=links,
            )
            yield {
                "event": "done",
                "data": {
                    "session_id": ext_session_id,
                    "message_id": str(msg_id) if msg_id else None,
                    "answer": final_answer,
                    "product_links": links,
                    "citations": citations,
                },
            }
            return

        context_text = "\n\n---\n\n".join(context_blocks) or "No additional website context was found."
        system_prompt = SYSTEM_PROMPT.format(context=context_text)
        history_dicts = [{"role": t.role, "content": t.content} for t in prepared["history"]]
        chunks: list[str] = []
        async for delta in client.stream_generate(
            system_prompt=system_prompt,
            user_message=user_query,
            temperature=0.2,
            history=history_dicts,
        ):
            chunks.append(delta)
            yield {"event": "token", "data": {"text": delta}}

        full_answer = "".join(chunks).strip() or "I couldn't generate a response for that question."
        msg_id = await _persist_turn(
            repo,
            cfg,
            prepared,
            user_query,
            full_answer,
            citations=citations,
            product_links=links,
        )
        yield {
            "event": "done",
            "data": {
                "session_id": ext_session_id,
                "message_id": str(msg_id) if msg_id else None,
                "answer": full_answer,
                "product_links": links,
                "citations": citations,
            },
        }
        return

    product_links = prepared["product_links"]
    citations = prepared["citations"]
    yield {
        "event": "meta",
        "data": {
            "session_id": ext_session_id,
            "product_links": product_links,
            "citations": citations,
        },
    }

    hits = prepared["hits"]
    if not hits:
        answer = "I couldn't find relevant information in the indexed website content to answer that."
        yield {"event": "token", "data": {"text": answer}}
        msg_id = await _persist_turn(
            repo, cfg, prepared, user_query, answer, citations=[], product_links=[]
        )
        yield {
            "event": "done",
            "data": {
                "session_id": ext_session_id,
                "message_id": str(msg_id) if msg_id else None,
                "answer": answer,
                "product_links": [],
                "citations": [],
            },
        }
        return

    context_block = _format_context_block(hits)
    system_prompt = SYSTEM_PROMPT.format(context=context_block)
    history_dicts = [{"role": t.role, "content": t.content} for t in prepared["history"]]

    chunks = []
    async for delta in client.stream_generate(
        system_prompt=system_prompt,
        user_message=user_query,
        temperature=0.2,
        history=history_dicts,
    ):
        chunks.append(delta)
        yield {"event": "token", "data": {"text": delta}}

    full_answer = "".join(chunks).strip()
    if not full_answer:
        full_answer = "I couldn't generate a response for that question."

    msg_id = await _persist_turn(
        repo,
        cfg,
        prepared,
        user_query,
        full_answer,
        citations=citations,
        product_links=product_links,
    )
    yield {
        "event": "done",
        "data": {
            "session_id": ext_session_id,
            "message_id": str(msg_id) if msg_id else None,
            "answer": full_answer,
            "product_links": product_links,
            "citations": citations,
        },
    }


async def get_chatbot_response(
    user_query: str,
    client_id: str,
    settings: Settings | None = None,
    llm_client: (EmbeddingProvider & ChatProvider) | None = None,
    repo: RAGRepository | None = None,
) -> tuple[str, list[str]]:
    """Backward-compatible helper returning (answer, verified_product_links)."""
    res = await chat_with_agent_session(
        user_query=user_query,
        client_id=client_id,
        session_id=None,
        settings=settings,
        llm_client=llm_client,
        repo=repo,
    )
    return res.answer, res.product_links
