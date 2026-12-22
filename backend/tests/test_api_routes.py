"""Offline FastAPI route tests (requires fastapi installed)."""

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from api.main import app
from core.config import get_settings


def test_api_routes_auth_and_responses(monkeypatch):
    monkeypatch.setenv("API_KEY", "test-secret")
    monkeypatch.setenv("GOOGLE_API_KEY", "test-google")
    get_settings.cache_clear()

    monkeypatch.setattr(
        "api.routes.ingest.index_website_data",
        lambda url, client_id, use_sitemap=False, force_reindex=False: {
            "status": "success",
            "chunks_indexed": 5,
            "message": f"Indexed 5 chunks for {client_id}",
        },
    )
    monkeypatch.setattr(
        "api.routes.chat.get_chatbot_response",
        lambda query, client_id: ("Here is your answer.", ["https://example.com/products/item-1"]),
    )

    client = TestClient(app)

    assert client.get("/health").status_code == 200

    # Unauthorized without valid X-API-Key
    bad = client.post(
        "/chat",
        headers={"X-API-Key": "wrong"},
        json={"query": "hi", "client_id": "shop_001"},
    )
    assert bad.status_code == 401

    ingest_ok = client.post(
        "/ingest",
        headers={"X-API-Key": "test-secret"},
        json={"url": "https://example.com", "client_id": "shop_001"},
    )
    assert ingest_ok.status_code == 200
    assert ingest_ok.json()["chunks_indexed"] == 5

    chat_ok = client.post(
        "/chat",
        headers={"X-API-Key": "test-secret"},
        json={"query": "Tell me about item 1", "client_id": "shop_001"},
    )
    assert chat_ok.status_code == 200
    assert chat_ok.json()["answer"] == "Here is your answer."
    assert chat_ok.json()["product_links"] == ["https://example.com/products/item-1"]

    get_settings.cache_clear()
