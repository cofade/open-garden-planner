"""Streaming events emitted by the Garden Assistant engine (ADR-092, #1282).

The UI facade receives these frozen dataclasses on the Qt main thread through
queued signals; every event carries a ``kind`` literal and knows how to render
itself as a JSON-serializable dictionary (for local session storage and logs).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal

#: The keys that carry affected object ids in Agent API tool results.
_ID_KEYS: frozenset[str] = frozenset(
    {
        "item_id",
        "item_ids",
        "created_ids",
        "deleted_ids",
        "moved_ids",
        "relinked_plant_ids",
        "object_id",
        "object_ids",
    }
)


def _json_safe(value: Any) -> Any:
    """Convert ``value`` into a JSON-serializable structure."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_json_safe(item) for item in value]
    return str(value)


@dataclass(frozen=True)
class AssistantUsage:
    """Token and call usage for one assistant turn."""

    requests: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "requests": self.requests,
            "tool_calls": self.tool_calls,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
        }


@dataclass(frozen=True)
class TextDeltaEvent:
    delta: str
    kind: Literal["text_delta"] = "text_delta"

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "delta": self.delta}


@dataclass(frozen=True)
class ToolCallStartedEvent:
    call_id: str
    tool_name: str
    args: dict[str, Any]
    effect: str | None = None
    toolset: str | None = None
    kind: Literal["tool_call_started"] = "tool_call_started"

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "call_id": self.call_id,
            "tool_name": self.tool_name,
            "args": _json_safe(self.args),
            "effect": self.effect,
            "toolset": self.toolset,
        }


@dataclass(frozen=True)
class ToolCallFinishedEvent:
    call_id: str
    tool_name: str
    ok: bool
    summary: str
    result_data: Any = None
    error: str | None = None
    affected_item_ids: tuple[str, ...] = ()
    kind: Literal["tool_call_finished"] = "tool_call_finished"

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "call_id": self.call_id,
            "tool_name": self.tool_name,
            "ok": self.ok,
            "summary": self.summary,
            "result_data": _json_safe(self.result_data),
            "error": self.error,
            "affected_item_ids": list(self.affected_item_ids),
        }


@dataclass(frozen=True)
class TurnFinishedEvent:
    final_text: str
    usage: AssistantUsage
    stop_reason: Literal["completed", "cancelled", "usage_limit"]
    kind: Literal["turn_finished"] = "turn_finished"

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "final_text": self.final_text,
            "usage": self.usage.to_dict(),
            "stop_reason": self.stop_reason,
        }


@dataclass(frozen=True)
class RunFailedEvent:
    message: str
    retryable: bool
    error_code: str = "error"
    kind: Literal["run_failed"] = "run_failed"

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "message": self.message,
            "retryable": self.retryable,
            "error_code": self.error_code,
        }


AssistantEvent = (
    TextDeltaEvent
    | ToolCallStartedEvent
    | ToolCallFinishedEvent
    | TurnFinishedEvent
    | RunFailedEvent
)


def decode_json_container(value: Any) -> Any:
    """Decode a JSON object/array string, returning the original on failure.

    Non-string values pass through unchanged so callers can apply it uniformly
    to tool-result content.
    """
    if not isinstance(value, str):
        return value
    stripped = value.strip()
    if not stripped or stripped[0] not in "[{":
        return value
    try:
        decoded = json.loads(stripped)
    except (ValueError, TypeError):
        return value
    if isinstance(decoded, (dict, list)):
        return decoded
    return value


def _collect_direct_ids(value: Any, out: list[str], seen: set[str]) -> None:
    """Collect ids from the value of an id-bearing key."""
    if isinstance(value, str):
        decoded = decode_json_container(value)
        if decoded is not value:
            _collect_direct_ids(decoded, out, seen)
        elif value.strip() and value not in seen:
            seen.add(value)
            out.append(value)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            _collect_direct_ids(item, out, seen)
    elif isinstance(value, dict):
        for key in ("item_id", "id", "object_id"):
            if key in value:
                _collect_direct_ids(value[key], out, seen)


def extract_affected_item_ids(result: Any) -> tuple[str, ...]:
    """Extract affected object ids from an Agent API tool result.

    Handles dictionaries, lists, JSON-encoded strings and nested results while
    preserving first-seen order and removing duplicates.
    """
    out: list[str] = []
    seen: set[str] = set()

    def scan(value: Any) -> None:
        if isinstance(value, str):
            decoded = decode_json_container(value)
            if decoded is not value:
                scan(decoded)
            return
        if isinstance(value, (list, tuple, set, frozenset)):
            for item in value:
                scan(item)
            return
        if not isinstance(value, dict):
            return
        for key, item in value.items():
            if not isinstance(key, str):
                continue
            if key in _ID_KEYS:
                _collect_direct_ids(item, out, seen)
            elif key == "id":
                if isinstance(item, str) and item.strip():
                    _collect_direct_ids(item, out, seen)
                else:
                    scan(item)
            else:
                scan(item)

    scan(result)
    return tuple(out)


def _one_line(text: str) -> str:
    return " ".join(text.split())


def summarize_tool_result(
    tool_name: str, result: Any, *, ok: bool, max_len: int = 200
) -> str:
    """Build a concise single-line summary of one tool call for UI and logs."""
    detail: str
    if ok:
        if result is None:
            detail = "completed"
        elif isinstance(result, str):
            detail = _one_line(result) or "completed"
        elif isinstance(result, bool):
            detail = str(result).lower()
        elif isinstance(result, (int, float)):
            detail = str(result)
        elif isinstance(result, (list, tuple)):
            detail = f"{len(result)} item(s)"
        elif isinstance(result, dict):
            if not result:
                detail = "completed"
            else:
                try:
                    detail = _one_line(
                        json.dumps(result, ensure_ascii=False, sort_keys=True, default=str)
                    )
                except (TypeError, ValueError):
                    detail = _one_line(repr(result))
        else:
            detail = _one_line(str(result)) or "completed"
        text = f"{tool_name}: {detail}"
    else:
        if result is None:
            detail = "failed"
        elif isinstance(result, str):
            detail = _one_line(result) or "failed"
        else:
            try:
                detail = _one_line(
                    json.dumps(result, ensure_ascii=False, sort_keys=True, default=str)
                )
            except (TypeError, ValueError):
                detail = _one_line(str(result)) or "failed"
        text = f"{tool_name} failed: {detail}"
    limit = max(4, max_len)
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


def scrub_secret(text: str, secret: str | None) -> str:
    """Replace any occurrence of ``secret`` (length >= 4) with ``***``."""
    if not secret or len(secret) < 4:
        return text
    return text.replace(secret, "***")
