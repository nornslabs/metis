"""build_feature_flag_provider: builds StaticProvider from settings and environment."""

from __future__ import annotations

import pytest

from metis.adapters.feature_flags import (
    StaticProvider,
    build_feature_flag_provider,
    close_feature_flag_providers,
)
from metis.core.config import Settings
from metis.core.ports import FlagContext


async def test_static_provider_is_fed_from_the_given_environment() -> None:
    provider = build_feature_flag_provider(Settings(), {"FF_LLM_ENABLED": "true"})

    assert isinstance(provider, StaticProvider)
    assert await provider.is_enabled("llm_enabled", FlagContext(environment="test")) is True


async def test_static_provider_reads_the_process_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FF_LLM_ENABLED", "true")

    provider = build_feature_flag_provider(Settings())

    assert isinstance(provider, StaticProvider)
    assert await provider.is_enabled("llm_enabled", FlagContext(environment="test")) is True
    await close_feature_flag_providers()
