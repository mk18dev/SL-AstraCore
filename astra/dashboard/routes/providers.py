"""Provider configuration endpoints: read, save and live-test the model."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool

from astra.dashboard.services import provider_store

router = APIRouter()


@router.get("/api/providers/config")
def get_provider_config():
    """Return non-secret provider settings. The API key is never serialized."""
    from astra.providers import ProviderConfigStore

    config = provider_store().load()
    return ProviderConfigStore.public_view(config)


@router.post("/api/providers/config")
def save_provider_config(payload: Optional[dict] = None):
    """Save provider settings locally; a blank key preserves the stored key."""
    from astra.providers import ProviderConfigStore, ProviderConfigurationError

    payload = payload or {}
    try:
        config = provider_store().save(
            provider=str(payload.get("provider", "openai-compatible")),
            base_url=str(payload.get("base_url", "https://api.openai.com/v1")),
            model=str(payload.get("model", "gpt-4o-mini")),
            api_key=payload.get("api_key"),
            clear_api_key=bool(payload.get("clear_api_key", False)),
        )
    except ProviderConfigurationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ProviderConfigStore.public_view(config)


@router.post("/api/providers/test")
async def test_provider_connection():
    """Perform a minimal live request without returning or logging credentials."""
    from astra.providers import (
        ProviderConfigurationError,
        ProviderRequestError,
        build_provider,
    )

    try:
        config = await run_in_threadpool(provider_store().load)
        provider = build_provider(config)
        response = await run_in_threadpool(provider, "Reply with exactly this text and nothing else: ASTRA_PROVIDER_OK")
        if "ASTRA_PROVIDER_OK" not in response:
            raise ProviderRequestError("provider responded, but the test phrase was missing")
        return {"status": "connected", "provider": config.provider, "model": config.model}
    except (ProviderConfigurationError, ProviderRequestError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
