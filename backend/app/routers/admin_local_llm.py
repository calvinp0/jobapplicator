"""Admin diagnostics endpoints for local LLM requests."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from ..local_llm_diagnostics import diagnostics_store


router = APIRouter(prefix="/admin/local-llm", tags=["admin-local-llm"])


@router.get("/diagnostics")
def get_local_llm_diagnostics() -> dict[str, Any]:
    """Return the current in-memory local LLM diagnostic snapshot."""
    return diagnostics_store.snapshot()


@router.get("/diagnostics/requests/{request_id}")
def get_local_llm_request_detail(request_id: str) -> dict[str, Any]:
    """Return sanitized detail for one local LLM request by ID (task 163).

    Never exposes API keys, authorization headers, full raw prompts, or raw
    thinking. Only operational metadata, request options, generation metrics,
    and the bounded content preview are returned.
    """
    record = diagnostics_store.get_request(request_id)
    if record is None:
        raise HTTPException(status_code=404, detail="request not found")
    return record.public_dict()
