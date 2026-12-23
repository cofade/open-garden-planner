"""Configuration and turn-context data for the Garden Assistant (ADR-092, #1282).

Pure data types only: no Qt and no provider SDK imports.
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

ProviderKind = Literal["openai", "anthropic", "google", "openai-compatible"]

PROVIDERS: tuple[ProviderKind, ...] = (
    "openai",
    "anthropic",
    "google",
    "openai-compatible",
)

LOCAL_PRESETS: dict[str, str] = {
    "ollama": "http://localhost:11434/v1",
    "lm_studio": "http://localhost:1234/v1",
}

DEFAULT_REQUEST_LIMIT = 30
DEFAULT_TOOL_CALLS_LIMIT = 40
DEFAULT_TOTAL_TOKENS_LIMIT = 200_000


class SecretKey:
    """A small wrapper around a secret string that never shows it in text.

    ``repr`` and ``str`` always return ``"SecretKey(***)"``; only
    :meth:`get_secret_value` reveals the value.  Equality compares the raw UTF-8
    bytes in constant time.
    """

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def __repr__(self) -> str:
        return "SecretKey(***)"

    def __str__(self) -> str:
        return "SecretKey(***)"

    def __bool__(self) -> bool:
        return bool(self._value)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, SecretKey):
            return hmac.compare_digest(
                self._value.encode("utf-8"), other._value.encode("utf-8")
            )
        return NotImplemented

    def get_secret_value(self) -> str:
        """Return the raw secret value."""
        return self._value


def _validate_base_url(value: str) -> None:
    if any(char.isspace() for char in value):
        raise ValueError("Assistant base_url must be an http:// or https:// URL.")
    parsed = urlsplit(value)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Assistant base_url must be an http:// or https:// URL.")


@dataclass(frozen=True, repr=False)
class AssistantConfig:
    """User configuration for one assistant engine session."""

    provider: ProviderKind = "openai"
    model: str = ""
    base_url: str | None = None
    api_key: SecretKey | None = None
    api_key_ref: str | None = None
    locale: str = "en"
    writes_enabled: bool = False
    request_limit: int = DEFAULT_REQUEST_LIMIT
    tool_calls_limit: int = DEFAULT_TOOL_CALLS_LIMIT
    total_tokens_limit: int = DEFAULT_TOTAL_TOKENS_LIMIT

    def __repr__(self) -> str:
        key_repr = "'***'" if self.api_key else None
        return (
            "AssistantConfig("
            f"provider={self.provider!r}, model={self.model!r}, "
            f"base_url={self.base_url!r}, api_key={key_repr}, "
            f"api_key_ref={self.api_key_ref!r}, locale={self.locale!r}, "
            f"writes_enabled={self.writes_enabled!r}, "
            f"request_limit={self.request_limit!r}, "
            f"tool_calls_limit={self.tool_calls_limit!r}, "
            f"total_tokens_limit={self.total_tokens_limit!r})"
        )

    def validate(self) -> None:
        """Validate the configuration, raising ``ValueError`` with a clear message."""
        if self.provider not in PROVIDERS:
            raise ValueError(f"Unknown assistant provider: {self.provider!r}.")
        if not self.model or not self.model.strip():
            raise ValueError("Assistant model must not be blank.")
        if self.provider == "openai-compatible":
            if self.base_url is None or not self.base_url.strip():
                raise ValueError(
                    "The openai-compatible provider requires a base_url."
                )
            _validate_base_url(self.base_url)
        elif self.base_url is not None:
            _validate_base_url(self.base_url)
        if (
            not isinstance(self.request_limit, int)
            or isinstance(self.request_limit, bool)
            or self.request_limit <= 0
        ):
            raise ValueError("Assistant request_limit must be a positive integer.")
        if (
            not isinstance(self.tool_calls_limit, int)
            or isinstance(self.tool_calls_limit, bool)
            or self.tool_calls_limit <= 0
        ):
            raise ValueError("Assistant tool_calls_limit must be a positive integer.")
        if (
            not isinstance(self.total_tokens_limit, int)
            or isinstance(self.total_tokens_limit, bool)
            or self.total_tokens_limit <= 0
        ):
            raise ValueError("Assistant total_tokens_limit must be a positive integer.")


@dataclass(frozen=True)
class TurnContext:
    """Plain plan snapshot sampled on the Qt main thread for one turn."""

    plan_generation: int = 0
    plan_name: str = ""
    plan_path: str | None = None
    plan_date: str | None = None
    locale: str = "en"
    display_units: str = "metric"
    active_layer_id: str | None = None
    active_layer_name: str | None = None
    object_count: int = 0
    selection_ids: tuple[str, ...] = ()
    selection_count: int = 0
