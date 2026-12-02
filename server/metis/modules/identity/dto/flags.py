"""Feature flag response DTOs."""

from __future__ import annotations

from metis.helpers.dto import FrozenModel


class FlagsResponse(FrozenModel):
    """Runtime kill-switch flags evaluated for the current workspace."""

    llm_enabled: bool
    linear_enabled: bool
