"""
Hybrid RAG chatbot service.

Pipeline:
1. Validate client_id & handle simple greetings without wasting API quota
2. Verify Chroma collection & embedding model/dimension compatibility
3. Run Hybrid Search: dense vector search (RETRIEVAL_QUERY) + local BM25 keyword search
4. Fuse rankings with Reciprocal Rank Fusion (RRF), deduplicate, and expand to parent sections
5. Generate one grounded Gemini response with verified product/source links
"""

from __future__ import annotations

from collections import Counter
import logging
import math
import re
from typing import Any

import chromadb
from chromadb.config import Settings as ChromaSettings

from core.config import Settings, get_settings
from core.validation import validate_client_id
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

SYSTEM_PROMPT = (
    "You are a helpful, accurate website assistant. Answer the user's question using ONLY "
    "the retrieved website context below.\n"
    "- If the context does not contain enough information to answer, say so clearly without guessing.\n"
    "- Never invent prices, specifications, or URLs.\n"
    "- When recommending products or pages present in the context, include their exact URL from the context if helpful.\n"
    "- Keep responses clear, concise, and well-formatted.\n\n"
    "Retrieved Context:\n{context}"
)


def _is_simple_greeting(query: str) -> bool:
    normalized = re.sub(r"[^\w\s]", "", (query or "").lower()).strip()
    return normalized in GREETING_WORDS


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", (text or "").lower())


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

        links_raw = str(meta.get("product_links") or "")
        links = [u.strip() for u in links_raw.split("|") if u.strip()]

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


def _verify_collection_compat(
    collection: chromadb.Collection,
    embedding_provider: EmbeddingProvider,
) -> None:
    meta = collection.metadata or {}
    stored_model = meta.get("embedding_model")
    stored_dim = meta.get("embedding_dim")
    if stored_model and stored_model != embedding_provider.embedding_model:
        raise ValueError(
            f"Index for this client uses embedding model '{stored_model}', which does not match "
            f"configured '{embedding_provider.embedding_model}'. Re-index with force_reindex=true."
        )
    if stored_dim and int(stored_dim) != int(embedding_provider.embedding_dimension):
        raise ValueError(
            f"Index embedding dimension {stored_dim} does not match configured "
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


def get_chatbot_response(
    user_query: str,
    client_id: str,
    settings: Settings | None = None,
    llm_client: (EmbeddingProvider & ChatProvider) | None = None,
    chroma_client: chromadb.ClientAPI | None = None,
) -> tuple[str, list[str]]:
    """
    Answer a user query for a tenant using hybrid Vector + BM25 retrieval and Gemini.

    Returns:
        tuple: (answer, verified_product_links)
    """
    validate_client_id(client_id)
    if not user_query or not user_query.strip():
        raise ValueError("Query cannot be empty.")

    if _is_simple_greeting(user_query):
        return "Hello! How can I help you today?", []

    cfg = settings or get_settings()
    client = llm_client or get_llm_client(cfg)

    if chroma_client is None:
        client_db_path = cfg.resolved_vector_db_path / client_id
        chroma_client = chromadb.PersistentClient(
            path=str(client_db_path),
            settings=ChromaSettings(anonymized_telemetry=False),
        )

    try:
        collection = chroma_client.get_collection(name=client_id)
    except Exception as exc:
        raise ValueError(
            f"No indexed data found for client '{client_id}'. Please ingest a website first."
        ) from exc

    total_docs = collection.count()
    if total_docs == 0:
        raise ValueError(
            f"No indexed data found for client '{client_id}'. Please ingest a website first."
        )

    _verify_collection_compat(collection, client)

    # 1. Embed query with RETRIEVAL_QUERY taskType
    query_vector = client.embed_query(user_query)

    # 2. Dense vector candidates
    n_results = min(15, total_docs)
    vector_res = collection.query(
        query_embeddings=[query_vector],
        n_results=n_results,
        where={"client_id": client_id},
        include=["distances"],
    )
    vector_ranked_ids = (vector_res.get("ids") or [[]])[0]

    # 3. All tenant chunks for local BM25 scoring & parent expansion
    stored = collection.get(
        where={"client_id": client_id},
        include=["documents", "metadatas"],
    )
    all_ids = stored.get("ids") or []
    all_docs = stored.get("documents") or []
    all_metas = stored.get("metadatas") or []

    hits = fuse_and_expand_results(
        all_ids=all_ids,
        all_docs=all_docs,
        all_metas=all_metas,
        vector_ranked_ids=vector_ranked_ids,
        query=user_query,
        top_k=5,
    )

    if not hits:
        return (
            "I couldn't find relevant information in the indexed website content to answer that.",
            [],
        )

    context_block = _format_context_block(hits)
    system_prompt = SYSTEM_PROMPT.format(context=context_block)
    answer = client.generate(system_prompt=system_prompt, user_message=user_query)

    product_links = _collect_verified_product_links(hits, max_links=5)
    return answer, product_links
