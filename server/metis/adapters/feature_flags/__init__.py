"""Feature flag adapter: ``StaticProvider`` (env vars) and the factory."""

from __future__ import annotations

import os
from collections.abc import Mapping

from metis.adapters.feature_flags.static import StaticProvider
from metis.core.config import Settings
from metis.core.ports import FeatureFlagProvider


def build_feature_flag_provider(
    settings: Settings, environ: Mapping[str, str] | None = None
) -> FeatureFlagProvider:
    """Return ``StaticProvider`` reading ``FF_*`` from ``environ`` (process env by default)."""
    del settings
    return StaticProvider(os.environ if environ is None else environ)


async def close_feature_flag_providers() -> None:
    """No-op shutdown hook kept for entrypoint lifecycle symmetry."""


__all__ = [
    "StaticProvider",
    "build_feature_flag_provider",
    "close_feature_flag_providers",
]
