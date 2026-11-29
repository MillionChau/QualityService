import base64
import hashlib
import hmac
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core import auth as auth_module
from app.main import app


def _make_jwt(secret: str, roles=None, user_id="user-123") -> str:
    header = base64.urlsafe_b64encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode()).rstrip(b"=").decode()
    payload_dict = {
        "sub": user_id,
        "user_id": user_id,
        "roles": roles or ["Member"],
        "exp": int(time.time()) + 3600,
    }
    payload = base64.urlsafe_b64encode(json.dumps(payload_dict).encode()).rstrip(b"=").decode()
    signing_input = f"{header}.{payload}".encode("utf-8")
    sig = base64.urlsafe_b64encode(hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()).rstrip(b"=").decode()
    return f"{header}.{payload}.{sig}"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(auth_module, "INTERNAL_API_KEY", "test-internal-key")
    monkeypatch.setattr(auth_module, "JWT_SECRET", "test-jwt-secret-1234567890")
    return TestClient(app)


def test_quality_health_models_and_dictionary_endpoints(client):
    health_res = client.get("/api/v1/quality/health")
    assert health_res.status_code == 200
    assert health_res.json()["status"] == "healthy"

    models_res = client.get("/api/v1/quality/models")
    assert models_res.status_code == 200
    assert "it_classifier" in models_res.json()
    assert "toxic_classifier" in models_res.json()

    dict_res = client.get("/api/v1/quality/dictionary/status")
    assert dict_res.status_code == 200
    assert "automaton_built" in dict_res.json()


def test_analyze_requires_auth_and_rejects_blank_content(client):
    unauth = client.post("/api/v1/quality/analyze", json={"content": "Hello world"})
    assert unauth.status_code == 401

    blank = client.post(
        "/api/v1/quality/analyze",
        headers={"X-Api-Key": "test-internal-key"},
        json={"content": "   "},
    )
    assert blank.status_code == 400


def test_analyze_and_analyze_batch_with_internal_key(client):
    res = client.post(
        "/api/v1/quality/analyze",
        headers={"X-Api-Key": "test-internal-key"},
        json={
            "content": "# FastAPI Docker Guide\n```python\nfrom fastapi import FastAPI\n```\nLink: https://fastapi.tiangolo.com",
            "content_type": "post",
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert "quality_score" in data
    assert "toxicity" in data
    assert data["statistics"]["code_blocks"] >= 1

    batch_res = client.post(
        "/api/v1/quality/analyze-batch",
        headers={"X-Api-Key": "test-internal-key"},
        json={
            "items": [
                {"content_id": "post-1", "content": "Hướng dẫn PostgreSQL indexing chi tiết", "content_type": "post"},
                {"content_id": "post-2", "content": "   ", "content_type": "post"},
            ]
        },
    )
    assert batch_res.status_code == 200
    batch_data = batch_res.json()
    assert batch_data["total"] == 1
    assert batch_data["items"][0]["content_id"] == "post-1"


def test_relabel_requires_admin_role(client):
    member_jwt = _make_jwt("test-jwt-secret-1234567890", roles=["Member"])
    forbidden = client.put(
        "/api/v1/quality/relabel",
        headers={"Authorization": f"Bearer {member_jwt}"},
        json={"content": "Sample text", "new_label": "safe"},
    )
    assert forbidden.status_code == 403


def test_ai_assistant_chat_summarize_and_explain_dashboard(client):
    member_jwt = _make_jwt("test-jwt-secret-1234567890", roles=["Member"])
    headers = {"Authorization": f"Bearer {member_jwt}"}

    with patch("app.api.routes.ai_assistant.llm_client") as mock_llm:
        mock_llm.is_available.return_value = False

        chat_res = client.post(
            "/api/v1/ai/chat",
            headers=headers,
            json={"question": "How to optimize PostgreSQL queries?", "history": []},
        )
        assert chat_res.status_code == 200
        assert chat_res.json()["provider"] == "heuristic_fallback"

        sum_res = client.post(
            "/api/v1/ai/summarize",
            headers=headers,
            json={"content": "PostgreSQL partial indexes reduce index size and improve write throughput on skewed tables."},
        )
        assert sum_res.status_code == 200
        assert "summary" in sum_res.json()

        exp_res = client.post(
            "/api/v1/ai/explain-dashboard",
            headers=headers,
            json={
                "chart_type": "developer_radar",
                "metrics": {"Code": 80, "Consistency": 70, "Architecture": 85},
                "context": {"username": "dev1"},
            },
        )
        assert exp_res.status_code == 200
        assert exp_res.json()["chart_type"] == "developer_radar"
