"""Structured tools for bounded agentic RAG execution."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import re
from typing import Any
import uuid

from repositories.rag_repository import RAGRepository
from services.llm_client import EmbeddingProvider, ToolCall

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

TOOL_DECLARATIONS: list[dict[str, Any]] = [
    {
        "name": "search_knowledge_base",
        "description": (
            "Search the website's indexed pages, FAQs, guides, policies, and general information "
            "using hybrid semantic + keyword search."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": "Standalone search query to look up in the website knowledge base.",
                }
            },
            "required": ["query"],
        },
    },
    {
        "name": "search_products",
        "description": (
            "Search the tenant's structured product catalog by name, SKU, description, "
            "optional max_price, or stock availability."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": "Product name, SKU, category, or keywords.",
                },
                "max_price": {
                    "type": "NUMBER",
                    "description": "Optional maximum price ceiling.",
                },
                "in_stock_only": {
                    "type": "BOOLEAN",
                    "description": "Set true to filter for available / in-stock items.",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_business_info",
        "description": (
            "Get structured business details such as store hours, support email, phone, "
            "location, and shipping/return summaries."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        },
    },
    {
        "name": "capture_lead",
        "description": (
            "Capture a visitor's contact information and inquiry when the website lacks the answer "
            "or the visitor asks to be contacted by the team."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "name": {"type": "STRING", "description": "Visitor's name if provided."},
                "email": {"type": "STRING", "description": "Visitor's email address."},
                "phone": {"type": "STRING", "description": "Visitor's phone number."},
                "inquiry": {"type": "STRING", "description": "Summary of what the visitor needs help with."},
            },
            "required": ["inquiry"],
        },
    },
]


@dataclass
class AgentExecutionContext:
    """Mutable per-turn state tracking grounded tool citations and verified links."""

    tenant_id: uuid.UUID
    client_id: str
    session_id: uuid.UUID | None
    source_query: str
    repo: RAGRepository
    embedder: EmbeddingProvider
    collected_citations: list[dict[str, str]] = field(default_factory=list)
    collected_links: list[str] = field(default_factory=list)
    context_blocks: list[str] = field(default_factory=list)
    _seen_citations: set[tuple[str, str]] = field(default_factory=set)
    _seen_links: set[str] = field(default_factory=set)

    def add_citation(self, title: str, url: str, section_title: str = "") -> None:
        clean_url = (url or "").strip()
        if not clean_url:
            return
        key = (clean_url, section_title or "")
        if key in self._seen_citations:
            return
        self._seen_citations.add(key)
        self.collected_citations.append(
            {
                "title": (title or clean_url)[:200],
                "url": clean_url,
                "section_title": (section_title or "")[:200],
            }
        )

    def add_product_link(self, url: str, max_links: int = 5) -> None:
        clean_url = (url or "").strip()
        if not clean_url or clean_url in self._seen_links or len(self.collected_links) >= max_links:
            return
        self._seen_links.add(clean_url)
        self.collected_links.append(clean_url)


async def _run_knowledge_search(query: str, ctx: AgentExecutionContext) -> dict[str, Any]:
    from services.chatbot import fuse_and_expand_results

    cleaned = (query or "").strip() or ctx.source_query
    query_vec = await asyncio.to_thread(ctx.embedder.embed_query, cleaned)
    candidates = await ctx.repo.hybrid_search_candidates(
        tenant_id=ctx.tenant_id,
        query_text=cleaned,
        query_vector=query_vec,
        limit=40,
    )
    if not candidates:
        return {"results": [], "message": "No matching knowledge base content found."}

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
        query=cleaned,
        top_k=5,
    )
    results_out: list[dict[str, Any]] = []
    for hit in hits:
        url = hit.get("source_url", "")
        page_title = hit.get("page_title", "")
        section_title = hit.get("section_title", "")
        ctx.add_citation(title=page_title or url, url=url, section_title=section_title)
        for plink in hit.get("product_links") or []:
            ctx.add_product_link(plink)

        snippet = str(hit.get("parent_text", ""))
        ctx.context_blocks.append(f"[{page_title or 'Page'} | {section_title} | {url}]\n{snippet}")
        results_out.append(
            {
                "page_title": page_title,
                "section_title": section_title,
                "source_url": url,
                "content": snippet,
                "product_links": hit.get("product_links") or [],
            }
        )
    return {"results": results_out}


async def _run_product_search(
    args: dict[str, Any],
    ctx: AgentExecutionContext,
) -> dict[str, Any]:
    query = str(args.get("query") or ctx.source_query).strip()
    raw_max = args.get("max_price")
    max_price = float(raw_max) if isinstance(raw_max, (int, float)) else None
    in_stock_only = bool(args.get("in_stock_only", False))

    products = await ctx.repo.search_products(
        tenant_id=ctx.tenant_id,
        query=query,
        max_price=max_price,
        in_stock_only=in_stock_only,
        limit=10,
    )
    items: list[dict[str, Any]] = []
    for p in products:
        if p.url:
            ctx.add_citation(title=p.name, url=p.url, section_title="Product Catalog")
            ctx.add_product_link(p.url)
        summary = f"Product: {p.name} | SKU: {p.sku or 'N/A'} | Price: {p.currency} {p.price} | Availability: {p.availability or 'N/A'} | URL: {p.url}"
        ctx.context_blocks.append(summary)
        items.append(
            {
                "name": p.name,
                "sku": p.sku,
                "price": p.price,
                "currency": p.currency,
                "availability": p.availability,
                "url": p.url,
                "description": p.description,
            }
        )

    if items:
        return {"products": items}

    # Fallback to hybrid knowledge base when structured products table has no direct match
    kb_res = await _run_knowledge_search(query, ctx)
    return {"products": [], "fallback_knowledge_results": kb_res.get("results", [])}


async def _run_business_info(ctx: AgentExecutionContext) -> dict[str, Any]:
    info = await ctx.repo.get_tenant_business_info(ctx.tenant_id)
    if info:
        ctx.context_blocks.append(f"Business Info: {info}")
        return {"business_info": info}

    kb_res = await _run_knowledge_search("about contact hours shipping return policy", ctx)
    return {"business_info": {}, "fallback_knowledge_results": kb_res.get("results", [])}


async def _run_capture_lead(args: dict[str, Any], ctx: AgentExecutionContext) -> dict[str, Any]:
    name = str(args.get("name") or "").strip()
    email = str(args.get("email") or "").strip()
    phone = str(args.get("phone") or "").strip()
    inquiry = str(args.get("inquiry") or ctx.source_query).strip()

    has_email = bool(email and EMAIL_RE.match(email))
    has_phone = len(re.sub(r"\D", "", phone)) >= 7
    if not has_email and not has_phone:
        return {
            "status": "needs_contact_info",
            "message": "Please share a valid email address or phone number so our team can follow up.",
        }

    lead = await ctx.repo.create_lead(
        tenant_id=ctx.tenant_id,
        session_id=ctx.session_id,
        name=name,
        email=email if has_email else "",
        phone=phone if has_phone else "",
        inquiry=inquiry,
        source_query=ctx.source_query,
    )
    return {
        "status": "captured",
        "lead_id": str(lead.id),
        "message": "Thank you! Your inquiry and contact details have been saved for follow-up.",
    }


async def execute_tool_call(call: ToolCall, ctx: AgentExecutionContext) -> dict[str, Any]:
    """Execute one structured tool call safely within the tenant's scope."""
    if call.name == "search_knowledge_base":
        return await _run_knowledge_search(str(call.args.get("query") or ctx.source_query), ctx)
    if call.name == "search_products":
        return await _run_product_search(call.args, ctx)
    if call.name == "get_business_info":
        return await _run_business_info(ctx)
    if call.name == "capture_lead":
        return await _run_capture_lead(call.args, ctx)
    return {"error": f"Unknown tool '{call.name}'."}
