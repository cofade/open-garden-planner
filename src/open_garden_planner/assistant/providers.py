"""Lazy provider model construction for the Garden Assistant (ADR-092, #1282).

Only the branch matching the configured provider imports its PydanticAI model
and provider SDK; no network call happens at construction.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable
from typing import Any

from open_garden_planner.assistant.config import AssistantConfig


def prepare_pydantic_ai_env() -> None:
    """Set PydanticAI's banner/version-check environment guards before first import."""
    os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
    os.environ.setdefault("PYDANTIC_AI_NO_VERSION_CHECK", "1")


async def check_connection(config: AssistantConfig) -> bool:
    """One bounded model request, without tools, plan data or conversation history."""
    try:
        model = build_model(config)
        from pydantic_ai.direct import model_request
        from pydantic_ai.messages import ModelRequest

        async with asyncio.timeout(10):
            await model_request(
                model, [ModelRequest.user_text_prompt("Reply OK.")],
                model_settings={"max_tokens": 16, "timeout": 8},
            )
    except Exception:
        # Even a provider's response body can echo a credential.
        return False
    return True


def build_model(
    config: AssistantConfig,
    *,
    resolve_api_key: Callable[[AssistantConfig], str | None] | None = None,
) -> Any:
    """Construct the PydanticAI model for ``config``.

    The API key comes from ``config.api_key`` when set, otherwise from
    ``resolve_api_key(config)``.  The key is never included in exceptions or
    logs, and ``config`` is never mutated.
    """
    config.validate()
    prepare_pydantic_ai_env()

    key: str | None
    if config.api_key:
        key = config.api_key.get_secret_value()
    elif resolve_api_key is not None:
        key = resolve_api_key(config)
    else:
        key = None
    if key == "":
        key = None

    if config.provider == "openai":
        from pydantic_ai.models.openai import OpenAIChatModel
        from pydantic_ai.providers.openai import OpenAIProvider

        return OpenAIChatModel(
            config.model,
            provider=OpenAIProvider(
                api_key=key,
                base_url=config.base_url or None,
            ),
        )
    if config.provider == "openai-compatible":
        from pydantic_ai.models.openai import OpenAIChatModel
        from pydantic_ai.providers.openai import OpenAIProvider

        return OpenAIChatModel(
            config.model,
            provider=OpenAIProvider(
                api_key=key or "local",
                base_url=config.base_url,
            ),
        )
    if config.provider == "anthropic":
        from pydantic_ai.models.anthropic import AnthropicModel
        from pydantic_ai.providers.anthropic import AnthropicProvider

        return AnthropicModel(
            config.model,
            provider=AnthropicProvider(
                api_key=key,
                base_url=config.base_url or None,
            ),
        )
    if config.provider == "google":
        from pydantic_ai.models.google import GoogleModel
        from pydantic_ai.providers.google import GoogleProvider

        return GoogleModel(
            config.model,
            provider=GoogleProvider(
                api_key=key,
                base_url=config.base_url or None,
            ),
        )
    raise ValueError(f"Unknown assistant provider: {config.provider!r}.")
