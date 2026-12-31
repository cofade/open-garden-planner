"""Provider identifiers and validation shared by settings and the Qt-free engine."""

from __future__ import annotations

import ipaddress
import re
from typing import Literal
from urllib.parse import urlsplit

ProviderKind = Literal["openai", "anthropic", "google", "openai-compatible"]
PROVIDERS: tuple[ProviderKind, ...] = ("openai", "anthropic", "google", "openai-compatible")


def validate_model(value: str) -> None:
    if not value or not value.isprintable() or any(char.isspace() for char in value):
        raise ValueError("Assistant model must be a non-empty model ID without spaces.")


def validate_base_url(value: str) -> None:
    """Reject credentials, query secrets, invalid hosts and ambiguous URL syntax."""
    error = "Assistant base_url must be an http:// or https:// URL."
    if not value.isprintable() or any(c.isspace() or c in "\\?#@" for c in value):
        raise ValueError(error)
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port
        if not host or parsed.scheme not in {"http", "https"} or port == 0 or parsed.netloc.endswith(":"):
            raise ValueError
        if ":" in host:
            ipaddress.IPv6Address(host)
        elif all(c in "0123456789." for c in host):
            ipaddress.IPv4Address(host)
        else:
            for label in host.removesuffix(".").encode("idna").decode("ascii").split("."):
                if not re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label):
                    raise ValueError
    except ValueError:
        raise ValueError(error) from None
