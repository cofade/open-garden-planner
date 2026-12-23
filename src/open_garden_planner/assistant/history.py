"""Lazy JSON serialization of PydanticAI message history."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from open_garden_planner.assistant.providers import prepare_pydantic_ai_env


def serialize_history(messages: Sequence[Any]) -> bytes:
    """Serialize PydanticAI messages to JSON bytes."""
    prepare_pydantic_ai_env()
    from pydantic_ai.messages import ModelMessagesTypeAdapter

    raw = ModelMessagesTypeAdapter.dump_json(list(messages))
    if isinstance(raw, bytes):
        return raw
    return bytes(raw)


def deserialize_history(raw: bytes | str) -> list[Any]:
    """Deserialize JSON bytes/str back into PydanticAI messages."""
    prepare_pydantic_ai_env()
    from pydantic_ai.messages import ModelMessagesTypeAdapter

    loaded = ModelMessagesTypeAdapter.validate_json(raw)
    return list(loaded)
