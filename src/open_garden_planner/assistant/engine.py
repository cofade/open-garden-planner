"""The Qt-free Garden Assistant turn engine (ADR-092, #1282).

Wraps one PydanticAI ``Agent`` over an in-process Agent API server.  All
PydanticAI and provider imports happen lazily on first initialisation.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from open_garden_planner.agent_api.providers import OperationDispatcher
from open_garden_planner.assistant.catalog import ToolCatalogSplit
from open_garden_planner.assistant.config import AssistantConfig, TurnContext
from open_garden_planner.assistant.events import (
    AssistantEvent,
    AssistantUsage,
    RunFailedEvent,
    TextDeltaEvent,
    ToolCallFinishedEvent,
    ToolCallStartedEvent,
    TurnFinishedEvent,
    decode_json_container,
    extract_affected_item_ids,
    scrub_secret,
    summarize_tool_result,
)
from open_garden_planner.assistant.history import (
    deserialize_history,
    serialize_history,
)
from open_garden_planner.assistant.prompts import (
    build_system_prompt,
    format_turn_input,
)
from open_garden_planner.assistant.providers import build_model, prepare_pydantic_ai_env

if TYPE_CHECKING:
    from open_garden_planner.assistant.toolset import InProcessToolset


def _usage_from_run_usage(raw: Any) -> AssistantUsage:
    if raw is None:
        return AssistantUsage()
    requests = int(getattr(raw, "requests", 0) or 0)
    tool_calls = int(getattr(raw, "tool_calls", 0) or 0)
    input_tokens = int(getattr(raw, "input_tokens", 0) or 0)
    output_tokens = int(getattr(raw, "output_tokens", 0) or 0)
    total_raw = getattr(raw, "total_tokens", None)
    if callable(total_raw):
        total_raw = total_raw()
    total_tokens = (
        input_tokens + output_tokens
        if total_raw is None
        else int(total_raw or 0)
    )
    return AssistantUsage(
        requests=requests,
        tool_calls=tool_calls,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
    )


def _stringify_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if content is None:
        return ""
    try:
        return json.dumps(content, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(content)


def _is_retryable_error(exc: BaseException) -> bool:
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    if isinstance(exc, (ValueError, TypeError, KeyError, PermissionError)):
        return False
    haystack = f"{type(exc).__name__} {exc}".lower()
    if any(
        token in haystack
        for token in ("auth", "api key", "validation", "config", "permission")
    ):
        return False
    return any(
        token in haystack
        for token in (
            "timeout",
            "timed out",
            "connection",
            "connect",
            "network",
            "rate limit",
            "ratelimit",
            "unavailable",
            "temporarily",
            "429",
            "502",
            "503",
            "504",
        )
    )


class AssistantSession:
    """One assistant conversation session over the in-process Agent API."""

    def __init__(
        self,
        providers: OperationDispatcher,
        *,
        config: AssistantConfig | None = None,
        model: Any | None = None,
        writes_enabled: bool | None = None,
        resolve_api_key: Callable[[AssistantConfig], str | None] | None = None,
    ) -> None:
        self._providers = providers
        self._config = config if config is not None else AssistantConfig()
        self._model = model
        self._resolve_api_key = resolve_api_key
        if writes_enabled is not None:
            self._writes_enabled = bool(writes_enabled)
        elif config is not None:
            self._writes_enabled = bool(config.writes_enabled)
        else:
            self._writes_enabled = False
        self._writes_allowed = self._writes_enabled
        self._history: list[Any] = []
        self._in_process: InProcessToolset | None = None
        self._agent: Any | None = None
        self._active_task: asyncio.Task[None] | None = None
        self._secrets: list[str] = []
        if self._config.api_key:
            self._remember_secret(self._config.api_key.get_secret_value())

    # -- configuration / inspection ---------------------------------------

    @property
    def history(self) -> list[Any]:
        """A shallow copy of the current message history."""
        return list(self._history)

    @property
    def writes_enabled(self) -> bool:
        """Whether the session's server/capability mode has write tools."""
        return self._writes_enabled

    @property
    def writes_allowed(self) -> bool:
        """Whether write calls are currently permitted by the auth callback."""
        return self._writes_allowed

    @property
    def catalog(self) -> ToolCatalogSplit:
        self.ensure_initialized()
        assert self._in_process is not None
        return self._in_process.catalog

    @property
    def toolset(self) -> InProcessToolset:
        self.ensure_initialized()
        assert self._in_process is not None
        return self._in_process

    def ensure_initialized(self) -> None:
        """Build the in-process toolset and the PydanticAI agent if needed."""
        if self._in_process is None:
            from open_garden_planner.assistant.toolset import InProcessToolset

            self._in_process = InProcessToolset(
                self._providers, writes_enabled=self._writes_enabled
            )
            self._in_process.set_writes_allowed(self._writes_allowed)
        if self._agent is None:
            prepare_pydantic_ai_env()
            from pydantic_ai import Agent

            model = self._model
            if model is None:
                model = self._build_model()
            instructions = build_system_prompt(
                self._config.locale, writes_enabled=self._writes_enabled
            )
            self._agent = Agent(
                model,
                toolsets=[self._in_process.toolset],
                capabilities=[self._in_process.tool_search],
                instructions=instructions,
            )

    def _build_model(self) -> Any:
        resolver = self._resolve_api_key
        if resolver is not None:
            user_resolver = resolver

            def capturing_resolver(config: AssistantConfig) -> str | None:
                key = user_resolver(config)
                if key:
                    self._remember_secret(key)
                return key

            resolver = capturing_resolver
        return build_model(self._config, resolve_api_key=resolver)

    # -- history ----------------------------------------------------------

    def export_history_json(self) -> bytes:
        return serialize_history(self._history)

    def load_history_json(self, raw: bytes | str) -> None:
        loaded = deserialize_history(raw)
        self._history = loaded

    def clear_history(self) -> None:
        self._history = []

    # -- write switch -----------------------------------------------------

    def set_writes_allowed(self, allowed: bool) -> None:
        """Toggle the write-auth callback on the active toolset, if any."""
        self._writes_allowed = bool(allowed)
        if self._in_process is not None:
            self._in_process.set_writes_allowed(allowed)

    def rebuild_for_write_mode(self, writes_enabled: bool) -> None:
        """Cancel any active turn and rebuild for the new write mode, keeping history."""
        self.cancel()
        self._writes_enabled = bool(writes_enabled)
        self._writes_allowed = bool(writes_enabled)
        self._in_process = None
        self._agent = None
        self.ensure_initialized()

    # -- cancellation / turn execution ------------------------------------

    def cancel(self) -> bool:
        """Cancel the active turn task. Returns True when one was active."""
        task = self._active_task
        if task is not None and not task.done():
            task.cancel()
            return True
        return False

    async def run_turn(
        self,
        text: str,
        *,
        context: TurnContext | None = None,
        on_event: Callable[[AssistantEvent], None] | None = None,
    ) -> list[AssistantEvent]:
        """Run one assistant turn and return every emitted event in order."""
        if self._active_task is not None and not self._active_task.done():
            raise RuntimeError("An assistant turn is already running")
        collected: list[AssistantEvent] = []

        def emit(event: AssistantEvent) -> None:
            collected.append(event)
            if on_event is not None:
                on_event(event)

        inner = asyncio.create_task(
            self._execute_turn(text, context=context, emit=emit)
        )
        self._active_task = inner
        try:
            try:
                await inner
            except asyncio.CancelledError:
                # Cancelling the caller that awaits run_turn() must also stop
                # the inner turn task and wait for it, so no orphan keeps
                # running against the session after this call returns.
                if not inner.done():
                    inner.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await inner
                if not any(
                    isinstance(e, TurnFinishedEvent | RunFailedEvent)
                    for e in collected
                ):
                    emit(
                        TurnFinishedEvent(
                            final_text="",
                            usage=AssistantUsage(),
                            stop_reason="cancelled",
                        )
                    )
            except Exception as exc:
                if not any(
                    isinstance(e, TurnFinishedEvent | RunFailedEvent)
                    for e in collected
                ):
                    emit(
                        RunFailedEvent(
                            message=self._scrub_text(
                                str(exc) or type(exc).__name__
                            ),
                            retryable=_is_retryable_error(exc),
                            error_code=type(exc).__name__,
                        )
                    )
        finally:
            if self._active_task is inner:
                self._active_task = None
        return collected

    async def _execute_turn(
        self,
        text: str,
        *,
        context: TurnContext | None,
        emit: Callable[[AssistantEvent], None],
    ) -> None:
        prepare_pydantic_ai_env()
        from pydantic_ai import AgentRunResultEvent, RunUsage, UsageLimits
        from pydantic_ai.exceptions import UsageLimitExceeded
        from pydantic_ai.messages import (
            FunctionToolCallEvent,
            FunctionToolResultEvent,
            PartDeltaEvent,
            PartStartEvent,
            RetryPromptPart,
            TextPart,
            TextPartDelta,
        )

        run_usage = RunUsage()
        chunks: list[str] = []
        call_names: dict[str, str] = {}
        limits = UsageLimits(
            request_limit=self._config.request_limit,
            tool_calls_limit=self._config.tool_calls_limit,
            total_tokens_limit=self._config.total_tokens_limit,
        )

        try:
            self.ensure_initialized()
            assert self._agent is not None and self._in_process is not None
            agent = self._agent
            in_process = self._in_process
            prompt = format_turn_input(text, context)
            async with agent.run_stream_events(
                prompt,
                message_history=list(self._history),
                usage_limits=limits,
                usage=run_usage,
            ) as events:
                async for ev in events:
                    if isinstance(ev, PartStartEvent):
                        start_part = ev.part
                        if isinstance(start_part, TextPart) and start_part.content:
                            chunks.append(start_part.content)
                            emit(TextDeltaEvent(delta=start_part.content))
                    elif isinstance(ev, PartDeltaEvent):
                        delta = ev.delta
                        if isinstance(delta, TextPartDelta) and delta.content_delta:
                            chunks.append(delta.content_delta)
                            emit(TextDeltaEvent(delta=delta.content_delta))
                    elif isinstance(ev, FunctionToolCallEvent):
                        call_part = ev.part
                        tool_name = str(getattr(call_part, "tool_name", "") or "")
                        call_id = str(getattr(call_part, "tool_call_id", "") or "")
                        try:
                            args = dict(call_part.args_as_dict())
                        except Exception:
                            args = {}
                        call_names[call_id] = tool_name
                        if tool_name == "search_tools":
                            effect: str | None = "read"
                            toolset_name: str | None = "discovery"
                        else:
                            registration = in_process.registration_for(tool_name)
                            effect = registration.effect if registration else None
                            toolset_name = (
                                registration.toolset if registration else None
                            )
                        emit(
                            ToolCallStartedEvent(
                                call_id=call_id,
                                tool_name=tool_name,
                                args=args,
                                effect=effect,
                                toolset=toolset_name,
                            )
                        )
                    elif isinstance(ev, FunctionToolResultEvent):
                        result_part = ev.part
                        call_id = str(
                            getattr(result_part, "tool_call_id", "") or ""
                        )
                        tool_name = str(
                            getattr(result_part, "tool_name", "")
                            or call_names.get(call_id, "")
                            or "tool"
                        )
                        if isinstance(result_part, RetryPromptPart):
                            ok = False
                            decoded: Any = None
                            error: str | None = str(result_part.content)
                            summary_arg: Any = error
                        else:
                            outcome = str(
                                getattr(result_part, "outcome", "success")
                                or "success"
                            )
                            ok = outcome == "success"
                            raw_content = getattr(result_part, "content", None)
                            decoded = decode_json_container(raw_content)
                            if ok:
                                error = None
                                summary_arg = decoded
                            else:
                                error = _stringify_content(
                                    decoded
                                    if decoded is not raw_content
                                    else raw_content
                                )
                                summary_arg = error
                        summary = summarize_tool_result(
                            tool_name, summary_arg, ok=ok
                        )
                        affected = (
                            extract_affected_item_ids(decoded) if ok else ()
                        )
                        emit(
                            ToolCallFinishedEvent(
                                call_id=call_id,
                                tool_name=tool_name,
                                ok=ok,
                                summary=summary,
                                result_data=decoded if ok else None,
                                error=error,
                                affected_item_ids=affected,
                            )
                        )
                    elif isinstance(ev, AgentRunResultEvent):
                        result = ev.result
                        output = result.output
                        if isinstance(output, str):
                            final_text = output
                        elif output is None:
                            final_text = ""
                        else:
                            final_text = str(output)
                        self._history = list(result.all_messages())
                        raw_usage = getattr(result, "usage", None)
                        usage = _usage_from_run_usage(
                            raw_usage if raw_usage is not None else run_usage
                        )
                        emit(
                            TurnFinishedEvent(
                                final_text=final_text,
                                usage=usage,
                                stop_reason="completed",
                            )
                        )
        except asyncio.CancelledError:
            emit(
                TurnFinishedEvent(
                    final_text="".join(chunks),
                    usage=_usage_from_run_usage(run_usage),
                    stop_reason="cancelled",
                )
            )
        except UsageLimitExceeded:
            emit(
                TurnFinishedEvent(
                    final_text="".join(chunks),
                    usage=_usage_from_run_usage(run_usage),
                    stop_reason="usage_limit",
                )
            )
        except Exception as exc:
            message = self._scrub_text(str(exc) or type(exc).__name__)
            emit(
                RunFailedEvent(
                    message=message,
                    retryable=_is_retryable_error(exc),
                    error_code=type(exc).__name__,
                )
            )

    # -- secret handling --------------------------------------------------

    def _remember_secret(self, value: str) -> None:
        if value and value not in self._secrets:
            self._secrets.append(value)

    def _scrub_text(self, text: str) -> str:
        scrubbed = text
        for secret in sorted(self._secrets, key=len, reverse=True):
            scrubbed = scrub_secret(scrubbed, secret)
        return scrubbed
