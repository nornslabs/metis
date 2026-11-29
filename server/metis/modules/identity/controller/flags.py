"""Runtime feature-flag routes (``/v1/flags``)."""

from __future__ import annotations

from fastapi import APIRouter

from metis.modules.identity import service
from metis.modules.identity.deps import CurrentWorkspaceDep
from metis.modules.identity.dto import FlagsResponse

router = APIRouter(prefix="/flags")


@router.get("", response_model=FlagsResponse)
async def get_flags(workspace: CurrentWorkspaceDep) -> FlagsResponse:
    """Return runtime kill-switch state for the active workspace."""
    return await service.settings.get_runtime_flags(workspace.workspace.id)
