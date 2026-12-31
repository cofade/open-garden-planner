"""Read the same validated, immutable configuration for chat and connection tests."""

from __future__ import annotations

from open_garden_planner.assistant.config import PROVIDERS, AssistantConfig, ProviderKind, SecretKey
from open_garden_planner.config.assistant_keys import (
    AssistantKeys,
    CredentialError,
)
from open_garden_planner.config.settings import active_language, environment_key, get_settings


def configuration(provider: ProviderKind, model: str, url: str, key: str) -> AssistantConfig:
    config = AssistantConfig(
        provider=provider,
        model=model.strip(),
        base_url=url.strip() if provider == "openai-compatible" else None,
        locale=active_language(),
        api_key=SecretKey(key) if key else None,
    )
    config.validate()
    return config


def saved_config() -> AssistantConfig | None:
    store = get_settings()
    provider = store.assistant_provider
    if provider not in PROVIDERS:
        return None
    try:
        key = environment_key(provider) or AssistantKeys(store).read(provider)
        if not key and provider != "openai-compatible":
            return None
        return configuration(provider, store.assistant_model, store.assistant_base_url, key)
    except (ValueError, CredentialError):
        return None
