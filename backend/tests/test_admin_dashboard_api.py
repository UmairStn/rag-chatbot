"""Offline tests for owner-only Admin JWT auth and dashboard endpoints."""

import asyncio
import time

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import pytest

from api.main import app
from core.config import get_settings
from repositories.rag_repository import get_rag_repository
from tests.fakes import InMemoryRAGRepository


@pytest.fixture(autouse=True)
def _admin_env(monkeypatch):
    monkeypatch.setenv("API_KEY", "master-api-key")
    monkeypatch.setenv("GOOGLE_API_KEY", "test-google")
    monkeypatch.setenv("ADMIN_USERNAME", "owner")
    monkeypatch.setenv("ADMIN_PASSWORD", "owner-secret-pass")
    monkeypatch.setenv("JWT_SECRET_KEY", "super-secret-jwt-signing-key-32-chars")
    monkeypatch.setenv("CHAT_ENCRYPTION_KEY", Fernet.generate_key().decode("utf-8"))
    get_settings.cache_clear()
    yield
    app.dependency_overrides.clear()
    get_settings.cache_clear()


def test_admin_login_and_bearer_jwt_access():
    fake_repo = InMemoryRAGRepository()
    app.dependency_overrides[get_rag_repository] = lambda: fake_repo
    client = TestClient(app)

    # Wrong password rejected
    bad = client.post(
        "/api/v1/auth/login",
        json={"username": "owner", "password": "wrong"},
    )
    assert bad.status_code == 401

    # Valid login issues JWT
    ok = client.post(
        "/api/v1/auth/login",
        json={"username": "owner", "password": "owner-secret-pass"},
    )
    assert ok.status_code == 200
    token = ok.json()["access_token"]
    assert ok.json()["token_type"] == "bearer"

    headers = {"Authorization": f"Bearer {token}"}
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json() == {"username": "owner", "role": "admin"}

    # Invalid bearer token rejected
    assert (
        client.get(
            "/api/v1/admin/tenants",
            headers={"Authorization": "Bearer not.a.jwt"},
        ).status_code
        == 401
    )

    # Bearer JWT can manage tenants alongside X-API-Key
    created = client.post(
        "/api/v1/admin/tenants",
        headers=headers,
        json={"client_id": "client_a", "name": "Client A", "allowed_domains": ["https://clienta.com"]},
    )
    assert created.status_code == 201
    assert client.get("/api/v1/admin/tenants", headers=headers).json()[0]["client_id"] == "client_a"


def test_admin_ingest_analytics_and_lead_status(monkeypatch):
    fake_repo = InMemoryRAGRepository()
    app.dependency_overrides[get_rag_repository] = lambda: fake_repo
    cfg = get_settings()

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
            total_urls=3,
            pages_scraped=3,
            chunks_indexed=9,
        )

    monkeypatch.setattr("api.routes.ingest.run_ingest_job", fake_bg_runner)
    monkeypatch.setattr(
        "api.routes.ingest.validate_safe_urls",
        lambda urls: [urls] if isinstance(urls, str) else urls,
    )

    async def seed():
        t = await fake_repo.upsert_tenant("shop_001", name="Shop One")
        sess = await fake_repo.get_or_create_chat_session(t.id, "s1")
        await fake_repo.append_chat_turn(
            t.id,
            sess.id,
            "Do you ship to Mars?",
            "I couldn't find relevant information in the indexed website content to answer that.",
            encryption_key=cfg.chat_encryption_key,
        )
        msg_id = await fake_repo.append_chat_turn(
            t.id,
            sess.id,
            "What is the charger price?",
            "The charger is $49.",
            encryption_key=cfg.chat_encryption_key,
        )
        await fake_repo.record_message_feedback(t.id, "s1", msg_id, 1)
        lead = await fake_repo.create_lead(
            t.id, sess.id, name="Pat", email="pat@example.com", inquiry="Bulk discount"
        )
        return lead.id

    lead_id = asyncio.run(seed())

    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"username": "owner", "password": "owner-secret-pass"},
        )
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        # Admin-triggered ingest
        ing = client.post(
            "/api/v1/admin/tenants/shop_001/ingest",
            headers=headers,
            json={"url": "https://shop1.example.com", "use_sitemap": True},
        )
        assert ing.status_code == 202
        job_id = ing.json()["job_id"]

        for _ in range(10):
            poll = client.get(f"/api/v1/admin/tenants/shop_001/ingest/{job_id}", headers=headers)
            if poll.json()["status"] == "completed":
                break
            time.sleep(0.02)
        assert poll.status_code == 200
        assert poll.json()["progress_percent"] == 100.0

        jobs = client.get("/api/v1/admin/tenants/shop_001/ingest", headers=headers)
        assert jobs.status_code == 200
        assert len(jobs.json()) == 1

        # Analytics returns decrypted unanswered question + feedback counts
        analytics = client.get("/api/v1/admin/tenants/shop_001/analytics", headers=headers)
        assert analytics.status_code == 200
        data = analytics.json()
        assert data["total_sessions"] == 1
        assert data["total_messages"] == 4
        assert data["thumbs_up"] == 1
        assert data["thumbs_down"] == 0
        assert data["total_leads"] == 1
        assert len(data["unanswered_questions"]) == 1
        assert data["unanswered_questions"][0]["question"] == "Do you ship to Mars?"

        # Update lead status -> contacted
        patch_lead = client.patch(
            f"/api/v1/admin/tenants/shop_001/leads/{lead_id}",
            headers=headers,
            json={"status": "contacted"},
        )
        assert patch_lead.status_code == 200
        assert patch_lead.json()["status"] == "contacted"

        # Public widget config defaults to #1e3a8a (no purple) + Cache-Control: no-store
        client.patch(
            "/api/v1/admin/tenants/shop_001",
            headers=headers,
            json={"allowed_domains": ["https://shop1.example.com"]},
        )
        pub_default = client.get(
            "/api/v1/public/widget-config/shop_001",
            headers={"Origin": "https://shop1.example.com"},
        )
        assert pub_default.status_code == 200
        assert pub_default.headers.get("cache-control") == "no-store"
        assert pub_default.json()["primary_color"] == "#1e3a8a"

        # Admin widget_config normalizes bare hex and rejects malformed colors
        bad_color = client.patch(
            "/api/v1/admin/tenants/shop_001",
            headers=headers,
            json={"widget_config": {"primary_color": "not-a-color"}},
        )
        assert bad_color.status_code == 422

        saved_color = client.patch(
            "/api/v1/admin/tenants/shop_001",
            headers=headers,
            json={"widget_config": {"primary_color": "09090B"}},
        )
        assert saved_color.status_code == 200
        assert saved_color.json()["widget_config"]["primary_color"] == "#09090b"

        pub_updated = client.get(
            "/api/v1/public/widget-config/shop_001",
            headers={"Origin": "https://shop1.example.com"},
        )
        assert pub_updated.status_code == 200
        assert pub_updated.json()["primary_color"] == "#09090b"
