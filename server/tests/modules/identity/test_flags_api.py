"""GET /v1/flags: exposes runtime kill-switch state for the current workspace."""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from metis.core.db import get_request_session
from metis.core.redis import get_redis
from metis.entrypoints.api import app
from metis.modules.auth.deps import current_user
from metis.modules.identity import MemberRole
from metis.modules.identity.deps import current_workspace

_TEST_ENV = {
    "ENCRYPTION_MASTER_KEY": "lmnZiTdYDe6qnwh5yiWxEBRCzEcA/VCxuwBHAhzWnok=",
    "DATABASE_URL": "postgresql+asyncpg://metis_app:test@localhost:5432/metis",
    "REDIS_URL": "redis://localhost:6379/0",
    "FEATURE_FLAG_PROVIDER": "static",
}


async def test_get_flags_returns_llm_enabled_state(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in _TEST_ENV.items():
        monkeypatch.setenv(key, value)
    workspace_id = uuid4()
    app.dependency_overrides[current_workspace] = lambda: SimpleNamespace(
        workspace=SimpleNamespace(id=workspace_id),
        role=MemberRole.OWNER,
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            monkeypatch.setenv("FF_LLM_ENABLED", "false")
            monkeypatch.setenv("FF_LINEAR_ENABLED", "false")
            off_res = await client.get("/v1/flags")
            assert off_res.status_code == 200
            assert off_res.json() == {"llm_enabled": False, "linear_enabled": False}

            monkeypatch.setenv("FF_LLM_ENABLED", "true")
            monkeypatch.setenv("FF_LINEAR_ENABLED", "true")
            on_res = await client.get("/v1/flags")
            assert on_res.status_code == 200
            assert on_res.json() == {"llm_enabled": True, "linear_enabled": True}
    finally:
        app.dependency_overrides.pop(current_workspace, None)


async def test_llm_key_save_and_test_reject_when_llm_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key, value in _TEST_ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("FF_LLM_ENABLED", "false")
    workspace_id = uuid4()
    app.dependency_overrides[current_workspace] = lambda: SimpleNamespace(
        workspace=SimpleNamespace(id=workspace_id),
        role=MemberRole.OWNER,
    )
    app.dependency_overrides[get_request_session] = lambda: SimpleNamespace()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            put_res = await client.put(
                "/v1/settings/keys/llm",
                json={
                    "value": "sk-test-1234",
                    "base_url": "https://api.openai.com/v1",
                    "model": "gpt-4o-mini",
                },
            )
            assert put_res.status_code == 403
            assert put_res.json()["code"] == "feature.disabled"
            assert put_res.json()["title"] == "LLM feature is being developed."

            test_res = await client.post("/v1/settings/keys/llm/test")
            assert test_res.status_code == 403
            assert test_res.json()["code"] == "feature.disabled"
            assert test_res.json()["title"] == "LLM feature is being developed."
    finally:
        app.dependency_overrides.pop(current_workspace, None)
        app.dependency_overrides.pop(get_request_session, None)


async def test_linear_connect_rejects_when_linear_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key, value in _TEST_ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("FF_LINEAR_ENABLED", "false")
    workspace_id = uuid4()
    app.dependency_overrides[current_workspace] = lambda: SimpleNamespace(
        workspace=SimpleNamespace(id=workspace_id),
        role=MemberRole.OWNER,
    )
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(
        user=SimpleNamespace(id=uuid4())
    )
    app.dependency_overrides[get_redis] = lambda: SimpleNamespace()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            res = await client.post(
                "/v1/integrations/linear/connect",
                json={"redirect_to": "/?settings=integrations"},
            )
            assert res.status_code == 403
            assert res.json()["code"] == "feature.disabled"
            assert res.json()["detail"] == "Linear export is coming soon."
    finally:
        app.dependency_overrides.pop(current_workspace, None)
        app.dependency_overrides.pop(current_user, None)
        app.dependency_overrides.pop(get_redis, None)
