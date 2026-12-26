"""Offline FastAPI route tests for Part 3 & Part 4 endpoints."""

import time

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from api.main import app
from core.config import get_settings
from core.rate_limit import reset_rate_limiter
from repositories.rag_repository import get_rag_repository
from services.chatbot import ChatTurnOutput
from tests.fakes import InMemoryRAGRepository


@pytest.fixture(autouse=True)
def _reset_env_and_limits(monkeypatch):
    monkeypatch.setenv("API_KEY", "admin-master-secret")
    monkeypatch.setenv("GOOGLE_API_KEY", "test-google")
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "True")
    monkeypatch.setenv("RATE_LIMIT_PUBLIC_CHAT_IP", "20/minute")
    monkeypatch.setenv("RATE_LIMIT_PUBLIC_CHAT_TENANT", "60/minute")
    monkeypatch.setenv("RATE_LIMIT_INGEST", "5/minute")
    monkeypatch.setenv("RATE_LIMIT_CHAT", "60/minute")
    monkeypatch.setenv("RATE_LIMIT_WIDGET_CONFIG", "120/minute")
    get_settings.cache_clear()
    reset_rate_limiter()
    yield
    app.dependency_overrides.clear()
    reset_rate_limiter()
    get_settings.cache_clear()


def test_deep_health_check_200_and_503():
    fake_repo = InMemoryRAGRepository()
    app.dependency_overrides[get_rag_repository] = lambda: fake_repo
    client = TestClient(app)

    ok_resp = client.get("/health")
    assert ok_resp.status_code == 200
    assert ok_resp.json()["database"] == "connected"
    assert ok_resp.json()["pgvector"] == "enabled"

    fake_repo.healthy = (False, False)
    fail_resp = client.get("/health")
    assert fail_resp.status_code == 503
    assert fail_resp.json()["status"] == "unhealthy"


def test_serve_widget_bundle_route():
    client = TestClient(app)
    resp = client.get("/widget/rag-chat-widget.umd.js")
    assert resp.status_code == 200
    assert "javascript" in resp.headers["content-type"]
    assert resp.headers["access-control-allow-origin"] == "*"
    assert "RAGChatWidget" in resp.text


def test_admin_tenant_key_async_ingest_and_lifecycle(monkeypatch):
    fake_repo = InMemoryRAGRepository()
    app.dependency_overrides[get_rag_repository] = lambda: fake_repo

    async def fake_bg_runner(
        *,
        job_id,
        tenant_id,
        client_id,
        url,
        use_sitemap=False,
        force_reindex=False,
        resume=True,
        max_urls=100,
        include_paths=None,
        exclude_paths=None,
        render_js=False,
        repo=None,
    ):
        await repo.update_ingest_job_progress(
            job_id,
            status="completed",
            total_urls=1,
            pages_scraped=1,
            chunks_indexed=5,
        )

    async def fake_chat(query, client_id, session_id=None, repo=None):
        return ChatTurnOutput(
            answer="Here is your answer.",
            product_links=["https://example.com/products/item-1"],
            session_id=session_id or "sess_1",
            citations=[
                {
                    "title": "Item 1",
                    "url": "https://example.com/products/item-1",
                    "section_title": "Catalog",
                }
            ],
        )

    monkeypatch.setattr("api.routes.ingest.run_ingest_job", fake_bg_runner)
    monkeypatch.setattr(
        "api.routes.ingest.validate_safe_urls",
        lambda urls: [urls] if isinstance(urls, str) else urls,
    )
    monkeypatch.setattr("api.routes.chat.chat_with_agent_session", fake_chat)

    with TestClient(app) as client:
        # Admin route rejects wrong master key
        assert (
            client.post(
                "/api/v1/admin/tenants",
                headers={"X-API-Key": "wrong"},
                json={"client_id": "shop_001"},
            ).status_code
            == 401
        )

        # Create two tenants via admin master key
        t1 = client.post(
            "/api/v1/admin/tenants",
            headers={"X-API-Key": "admin-master-secret"},
            json={
                "client_id": "shop_001",
                "name": "Shop One",
                "allowed_domains": ["https://shop1.example.com"],
                "widget_config": {"title": "Shop One Help", "primary_color": "#112233"},
            },
        )
        assert t1.status_code == 201

        t2 = client.post(
            "/api/v1/admin/tenants",
            headers={"X-API-Key": "admin-master-secret"},
            json={"client_id": "shop_002", "name": "Shop Two"},
        )
        assert t2.status_code == 201

        # List tenants endpoint
        tenants_list = client.get(
            "/api/v1/admin/tenants",
            headers={"X-API-Key": "admin-master-secret"},
        )
        assert tenants_list.status_code == 200
        assert len(tenants_list.json()) == 2

        # Mint key for shop_001
        key_resp = client.post(
            "/api/v1/admin/tenants/shop_001/keys",
            headers={"X-API-Key": "admin-master-secret"},
            json={"name": "prod-server"},
        )
        assert key_resp.status_code == 201
        shop1_key = key_resp.json()["api_key"]
        key_id = key_resp.json()["id"]

        # Async POST /api/v1/ingest returns 202 Accepted + job_id
        ingest_ok = client.post(
            "/api/v1/ingest",
            headers={"X-API-Key": shop1_key},
            json={"url": "https://shop1.example.com", "client_id": "shop_001"},
        )
        assert ingest_ok.status_code == 202
        job_id = ingest_ok.json()["job_id"]

        # Poll GET /api/v1/ingest/{job_id}
        for _ in range(10):
            job_status = client.get(
                f"/api/v1/ingest/{job_id}",
                headers={"X-API-Key": shop1_key},
            )
            if job_status.json()["status"] == "completed":
                break
            time.sleep(0.02)
        assert job_status.status_code == 200
        assert job_status.json()["chunks_indexed"] == 5
        assert job_status.json()["progress_percent"] == 100.0

        # Chat returns session_id and grounded citations
        chat_ok = client.post(
            "/api/v1/chat",
            headers={"X-API-Key": shop1_key},
            json={"query": "Tell me about item 1", "client_id": "shop_001"},
        )
        assert chat_ok.status_code == 200
        assert chat_ok.json()["answer"] == "Here is your answer."
        assert chat_ok.json()["session_id"] == "sess_1"
        assert chat_ok.json()["citations"][0]["url"] == "https://example.com/products/item-1"

        # Seed a lead and verify GET /api/v1/admin/tenants/{client_id}/leads
        import asyncio
        asyncio.run(
            fake_repo.create_lead(
                fake_repo.tenants_by_slug["shop_001"].id,
                None,
                name="Sam",
                email="sam@example.com",
                inquiry="Enterprise plan",
            )
        )
        leads_resp = client.get(
            "/api/v1/admin/tenants/shop_001/leads",
            headers={"X-API-Key": "admin-master-secret"},
        )
        assert leads_resp.status_code == 200
        assert len(leads_resp.json()) == 1
        assert leads_resp.json()[0]["email"] == "sam@example.com"

        # Tenant isolation (403)
        assert (
            client.post(
                "/api/v1/chat",
                headers={"X-API-Key": shop1_key},
                json={"query": "Steal info", "client_id": "shop_002"},
            ).status_code
            == 403
        )

        # Delete tenant data endpoint
        del_data = client.delete(
            "/api/v1/admin/tenants/shop_001/data",
            headers={"X-API-Key": "admin-master-secret"},
        )
        assert del_data.status_code == 200
        assert del_data.json()["status"] == "deleted"

        # Revoke shop_001 key -> 401
        assert (
            client.delete(
                f"/api/v1/admin/tenants/shop_001/keys/{key_id}",
                headers={"X-API-Key": "admin-master-secret"},
            ).status_code
            == 204
        )
        assert (
            client.post(
                "/api/v1/chat",
                headers={"X-API-Key": shop1_key},
                json={"query": "hi", "client_id": "shop_001"},
            ).status_code
            == 401
        )


def test_ingest_rejects_ssrf_urls():
    fake_repo = InMemoryRAGRepository()
    app.dependency_overrides[get_rag_repository] = lambda: fake_repo
    client = TestClient(app)

    client.post(
        "/api/v1/admin/tenants",
        headers={"X-API-Key": "admin-master-secret"},
        json={"client_id": "shop_001"},
    )
    key_resp = client.post(
        "/api/v1/admin/tenants/shop_001/keys",
        headers={"X-API-Key": "admin-master-secret"},
        json={"name": "server"},
    )
    shop1_key = key_resp.json()["api_key"]

    resp = client.post(
        "/api/v1/ingest",
        headers={"X-API-Key": shop1_key},
        json={"url": "http://127.0.0.1:8000/docs", "client_id": "shop_001"},
    )
    assert resp.status_code == 400
    assert "Blocked" in resp.json()["message"]


def test_public_widget_origin_guard_streaming_session_clear_and_rate_limits(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PUBLIC_CHAT_IP", "2/minute")
    get_settings.cache_clear()

    fake_repo = InMemoryRAGRepository()
    app.dependency_overrides[get_rag_repository] = lambda: fake_repo

    async def fake_chat(query, client_id, session_id=None, repo=None):
        return ChatTurnOutput(
            answer="Public widget answer.",
            product_links=[],
            session_id=session_id or "pub_sess_1",
        )

    async def fake_stream(query, client_id, session_id=None, repo=None):
        yield {"event": "meta", "data": {"session_id": "pub_sess_1", "product_links": []}}
        yield {"event": "token", "data": {"text": "Hello "}}
        yield {"event": "token", "data": {"text": "there!"}}
        yield {"event": "done", "data": {"session_id": "pub_sess_1", "answer": "Hello there!", "product_links": []}}

    monkeypatch.setattr("api.routes.public.chat_with_agent_session", fake_chat)
    monkeypatch.setattr("api.routes.public.stream_chat_with_session", fake_stream)

    client = TestClient(app)
    client.post(
        "/api/v1/admin/tenants",
        headers={"X-API-Key": "admin-master-secret"},
        json={
            "client_id": "shop_001",
            "name": "Shop One",
            "allowed_domains": ["https://shop1.example.com"],
            "widget_config": {"title": "Shop One Support", "primary_color": "#0055ff"},
        },
    )

    # Disallowed or missing Origin returns 403
    assert client.get("/api/v1/public/widget-config/shop_001").status_code == 403
    assert (
        client.post(
            "/api/v1/public/chat",
            headers={"Origin": "https://evil.com"},
            json={"query": "hello", "client_id": "shop_001"},
        ).status_code
        == 403
    )

    # Preflight OPTIONS
    assert (
        client.options("/api/v1/public/chat", headers={"Origin": "https://evil.com"}).status_code
        == 403
    )
    preflight_ok = client.options(
        "/api/v1/public/chat",
        headers={"Origin": "https://shop1.example.com"},
    )
    assert preflight_ok.status_code == 204
    assert preflight_ok.headers["access-control-allow-origin"] == "https://shop1.example.com"

    # Widget config
    cfg_resp = client.get(
        "/api/v1/public/widget-config/shop_001",
        headers={"Origin": "https://shop1.example.com"},
    )
    assert cfg_resp.status_code == 200
    assert cfg_resp.json()["title"] == "Shop One Support"

    # SSE streaming on public chat
    reset_rate_limiter()
    stream_resp = client.post(
        "/api/v1/public/chat",
        headers={"Origin": "https://shop1.example.com"},
        json={"query": "hi", "client_id": "shop_001", "stream": True},
    )
    assert stream_resp.status_code == 200
    assert "text/event-stream" in stream_resp.headers["content-type"]
    assert "event: meta" in stream_resp.text
    assert "event: token" in stream_resp.text
    assert "event: done" in stream_resp.text

    # Clear session endpoint
    clear_resp = client.delete(
        "/api/v1/public/sessions/pub_sess_1?client_id=shop_001",
        headers={"Origin": "https://shop1.example.com"},
    )
    assert clear_resp.status_code == 200

    # Rate limit (2/minute)
    reset_rate_limiter()
    for _ in range(2):
        ok = client.post(
            "/api/v1/public/chat",
            headers={"Origin": "https://shop1.example.com"},
            json={"query": "hello", "client_id": "shop_001"},
        )
        assert ok.status_code == 200
        assert ok.json()["session_id"] == "pub_sess_1"

    limited = client.post(
        "/api/v1/public/chat",
        headers={"Origin": "https://shop1.example.com"},
        json={"query": "hello again", "client_id": "shop_001"},
    )
    assert limited.status_code == 429


def test_public_feedback_endpoint_persists_rating_and_enforces_origin():
    import asyncio

    fake_repo = InMemoryRAGRepository()
    app.dependency_overrides[get_rag_repository] = lambda: fake_repo

    async def seed():
        t = await fake_repo.upsert_tenant("shop_001", allowed_domains=["https://shop1.example.com"])
        sess = await fake_repo.get_or_create_chat_session(t.id, "sess_fb_1")
        msg_id = await fake_repo.append_chat_turn(
            t.id, sess.id, "Question", "Answer"
        )
        return msg_id

    msg_id = asyncio.run(seed())
    client = TestClient(app)

    # Disallowed origin -> 403
    assert (
        client.post(
            "/api/v1/public/feedback",
            headers={"Origin": "https://evil.com"},
            json={
                "client_id": "shop_001",
                "session_id": "sess_fb_1",
                "message_id": str(msg_id),
                "rating": 1,
            },
        ).status_code
        == 403
    )

    # Valid origin -> 200 and updates feedback_score
    ok = client.post(
        "/api/v1/public/feedback",
        headers={"Origin": "https://shop1.example.com"},
        json={
            "client_id": "shop_001",
            "session_id": "sess_fb_1",
            "message_id": str(msg_id),
            "rating": -1,
        },
    )
    assert ok.status_code == 200
    assert ok.json()["rating"] == -1
    assert fake_repo.chat_messages[-1]["feedback_score"] == -1
