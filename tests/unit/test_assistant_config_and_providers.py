"""Unit tests for assistant config, providers, events and prompts (#1282)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Any, cast

import pytest

from open_garden_planner.assistant import (
    CORE_TOOLS,
    LOCAL_PRESETS,
    PROVIDERS,
    SYSTEM_PROMPT_V1,
    SYSTEM_PROMPT_VERSION,
    AssistantConfig,
    AssistantUsage,
    RunFailedEvent,
    SecretKey,
    TextDeltaEvent,
    ToolCallFinishedEvent,
    ToolCallStartedEvent,
    TurnContext,
    TurnFinishedEvent,
    build_system_prompt,
    extract_affected_item_ids,
    format_turn_input,
    scrub_secret,
    summarize_tool_result,
)
from open_garden_planner.assistant.providers import (
    build_model,
    prepare_pydantic_ai_env,
)


class TestSecretKeyAndConfig:
    def test_secret_key_never_exposes_value(self) -> None:
        key = SecretKey("sk-super-secret-value")
        assert repr(key) == "SecretKey(***)"
        assert str(key) == "SecretKey(***)"
        assert "sk-super-secret-value" not in repr(key)
        assert key.get_secret_value() == "sk-super-secret-value"
        assert bool(key) is True
        assert bool(SecretKey("")) is False

    def test_secret_key_equality_is_value_based(self) -> None:
        assert SecretKey("same-secret") == SecretKey("same-secret")
        assert SecretKey("same-secret") != SecretKey("other-secret")
        assert SecretKey("same-secret") != "same-secret"
        assert SecretKey("caf\u00e9") == SecretKey("caf\u00e9")

    def test_assistant_config_repr_hides_secret_key(self) -> None:
        config = AssistantConfig(
            provider="openai",
            model="gpt-5",
            api_key=SecretKey("sk-secret-xyz"),
            api_key_ref="openai",
        )
        text = repr(config)
        assert "sk-secret-xyz" not in text
        assert "***" in text
        assert "gpt-5" in text

        raw = AssistantConfig(
            provider="openai",
            model="gpt-5",
            api_key=cast(SecretKey, "sk-raw-secret"),
        )
        assert "sk-raw-secret" not in repr(raw)

    def test_config_validate_accepts_defaults_and_valid_urls(self) -> None:
        AssistantConfig(model="gpt-5").validate()
        AssistantConfig(
            provider="openai-compatible",
            model="llama3",
            base_url=LOCAL_PRESETS["ollama"],
        ).validate()
        AssistantConfig(
            provider="openai",
            model="gpt-5",
            base_url="https://example.test/v1",
        ).validate()
        AssistantConfig(provider="openai", model="gpt-5").validate()

    @pytest.mark.parametrize("provider", ["bogus", "", "azure"])
    def test_config_validate_rejects_unknown_provider(self, provider: str) -> None:
        config = AssistantConfig(
            provider=cast(Any, provider), model="gpt-5"
        )
        with pytest.raises(ValueError, match="Unknown assistant provider"):
            config.validate()

    @pytest.mark.parametrize("model", ["", "   ", "\t\n"])
    def test_config_validate_rejects_blank_model(self, model: str) -> None:
        with pytest.raises(ValueError, match="model"):
            AssistantConfig(model=model).validate()

    @pytest.mark.parametrize("base_url", [None, "", "   "])
    def test_config_validate_requires_base_url_for_compatible(
        self, base_url: str | None
    ) -> None:
        config = AssistantConfig(
            provider="openai-compatible", model="local", base_url=base_url
        )
        with pytest.raises(ValueError, match="base_url"):
            config.validate()

    @pytest.mark.parametrize(
        "base_url",
        [
            "ftp://example.test/v1",
            "example.test/v1",
            "http://",
            "https:///path",
            "http://exa mple.test/v1",
            "",
            "   ",
        ],
    )
    def test_config_validate_rejects_invalid_base_urls(self, base_url: str) -> None:
        with pytest.raises(ValueError, match="base_url"):
            AssistantConfig(
                provider="openai-compatible",
                model="local",
                base_url=base_url,
            ).validate()
        with pytest.raises(ValueError, match="base_url"):
            AssistantConfig(
                provider="openai",
                model="gpt-5",
                base_url=base_url,
            ).validate()

    @pytest.mark.parametrize(
        "field,value",
        [
            ("request_limit", 0),
            ("request_limit", -1),
            ("request_limit", True),
            ("tool_calls_limit", 0),
            ("tool_calls_limit", -5),
            ("total_tokens_limit", 0),
            ("total_tokens_limit", -100),
        ],
    )
    def test_config_validate_rejects_non_positive_limits(
        self, field: str, value: Any
    ) -> None:
        config = AssistantConfig(model="gpt-5", **{field: value})
        with pytest.raises(ValueError, match=field):
            config.validate()

    def test_config_validate_error_never_contains_key(self) -> None:
        secret = "sk-do-not-leak-this"
        config = AssistantConfig(
            provider="openai",
            model="",
            api_key=SecretKey(secret),
        )
        with pytest.raises(ValueError) as info:
            config.validate()
        assert secret not in str(info.value)


class TestProviders:
    def test_provider_constants(self) -> None:
        assert PROVIDERS == ("openai", "anthropic", "google", "openai-compatible")
        assert LOCAL_PRESETS == {
            "ollama": "http://localhost:11434/v1",
            "lm_studio": "http://localhost:1234/v1",
        }

    def test_prepare_pydantic_ai_env_sets_defaults(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("PYDANTIC_AI_NO_BANNER", raising=False)
        monkeypatch.delenv("PYDANTIC_AI_NO_VERSION_CHECK", raising=False)
        prepare_pydantic_ai_env()
        assert os.environ["PYDANTIC_AI_NO_BANNER"] == "1"
        assert os.environ["PYDANTIC_AI_NO_VERSION_CHECK"] == "1"

    def test_build_model_openai(self) -> None:
        from pydantic_ai.models.openai import OpenAIChatModel

        model = build_model(
            AssistantConfig(
                provider="openai",
                model="gpt-5",
                api_key=SecretKey("sk-dummy"),
            )
        )
        assert isinstance(model, OpenAIChatModel)
        assert model.model_name == "gpt-5"

    def test_build_model_uses_resolver_without_mutating_config(self) -> None:
        from pydantic_ai.models.openai import OpenAIChatModel

        seen: list[AssistantConfig] = []

        def resolve(config: AssistantConfig) -> str:
            seen.append(config)
            return "sk-resolved"

        config = AssistantConfig(
            provider="openai",
            model="gpt-5",
            base_url="https://example.test/v1",
        )
        before = repr(config)
        model = build_model(config, resolve_api_key=resolve)
        assert isinstance(model, OpenAIChatModel)
        assert seen == [config]
        assert repr(config) == before

    def test_build_model_resolver_not_called_when_secret_present(self) -> None:
        def resolve(config: AssistantConfig) -> str:
            raise AssertionError("resolver should not be called")

        model = build_model(
            AssistantConfig(
                provider="openai",
                model="gpt-5",
                api_key=SecretKey("sk-inline"),
            ),
            resolve_api_key=resolve,
        )
        assert model.model_name == "gpt-5"

    def test_build_model_empty_key_falls_back_to_none_or_local(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        from pydantic_ai.models.openai import OpenAIChatModel

        local = build_model(
            AssistantConfig(
                provider="openai-compatible",
                model="llama3",
                base_url=LOCAL_PRESETS["ollama"],
                api_key=SecretKey(""),
            )
        )
        assert isinstance(local, OpenAIChatModel)
        # A cloud provider with no key raises a clean UserError from PydanticAI.
        from pydantic_ai.exceptions import UserError

        with pytest.raises(UserError):
            build_model(
                AssistantConfig(
                    provider="openai",
                    model="gpt-5",
                    api_key=SecretKey(""),
                )
            )

    def test_build_model_anthropic(self) -> None:
        from pydantic_ai.models.anthropic import AnthropicModel

        model = build_model(
            AssistantConfig(
                provider="anthropic",
                model="claude-sonnet-4-6",
                api_key=SecretKey("sk-ant-dummy"),
            )
        )
        assert isinstance(model, AnthropicModel)
        assert model.model_name == "claude-sonnet-4-6"

    def test_build_model_google(self) -> None:
        from pydantic_ai.models.google import GoogleModel

        model = build_model(
            AssistantConfig(
                provider="google",
                model="gemini-2.5-flash",
                api_key=SecretKey("dummy-google-key"),
            )
        )
        assert isinstance(model, GoogleModel)
        assert model.model_name == "gemini-2.5-flash"

    @pytest.mark.parametrize(
        "preset,model_name",
        [("ollama", "llama3"), ("lm_studio", "local-model")],
    )
    def test_build_model_local_presets(
        self, preset: str, model_name: str
    ) -> None:
        from pydantic_ai.models.openai import OpenAIChatModel

        config = AssistantConfig(
            provider="openai-compatible",
            model=model_name,
            base_url=LOCAL_PRESETS[preset],
        )
        model = build_model(config)
        assert isinstance(model, OpenAIChatModel)
        assert model.model_name == model_name
        assert str(model.provider.base_url).rstrip("/") == LOCAL_PRESETS[preset]

    @pytest.mark.parametrize(
        "provider,model_name,base_url,banned",
        [
            ("openai", "gpt-5", None, ["anthropic", "google.genai"]),
            ("anthropic", "claude-sonnet-4-6", None, ["openai", "google.genai"]),
            ("google", "gemini-2.5-flash", None, ["openai", "anthropic"]),
            (
                "openai-compatible",
                "llama3",
                "http://localhost:11434/v1",
                ["anthropic", "google.genai"],
            ),
        ],
    )
    def test_build_model_does_not_load_other_providers(
        self,
        provider: str,
        model_name: str,
        base_url: str | None,
        banned: list[str],
    ) -> None:
        code = (
            "import json, sys\n"
            "from open_garden_planner.assistant.config import (\n"
            "    AssistantConfig, SecretKey,\n"
            ")\n"
            "from open_garden_planner.assistant.providers import build_model\n"
            f"build_model(AssistantConfig(provider={provider!r}, model={model_name!r}, "
            f"base_url={base_url!r}, api_key=SecretKey('sk-test')))\n"
            f"banned = {banned!r}\n"
            "found = sorted(m for m in sys.modules if any(\n"
            "    m == b or m.startswith(b + '.') for b in banned))\n"
            "print(json.dumps(found))\n"
        )
        env = {**os.environ, "PYTHONPATH": "src"}
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            check=True,
            env=env,
        )
        assert json.loads(result.stdout) == []

    def test_build_model_rejects_invalid_provider_from_bypassed_config(self) -> None:
        class FakeConfig:
            provider = "bogus"
            model = "x"
            base_url = None
            api_key = None

            def validate(self) -> None:
                return None

        with pytest.raises(ValueError, match="Unknown assistant provider"):
            build_model(cast(AssistantConfig, FakeConfig()))


class TestLazyImports:
    @pytest.mark.parametrize(
        "module",
        [
            "open_garden_planner.assistant",
            "open_garden_planner.assistant.config",
            "open_garden_planner.assistant.events",
            "open_garden_planner.assistant.prompts",
        ],
    )
    def test_importing_lightweight_modules_imports_no_optional_runtime(
        self, module: str
    ) -> None:
        banned = [
            "pydantic_ai",
            "pydantic_ai_harness",
            "fastmcp",
            "keyring",
            "openai",
            "anthropic",
            "google.genai",
        ]
        code = (
            "import json, sys\n"
            f"import {module}\n"
            f"banned = {banned!r}\n"
            "found = sorted(m for m in sys.modules if any("
            "m == b or m.startswith(b + '.') for b in banned))\n"
            "print(json.dumps(found))\n"
        )
        env = {**os.environ, "PYTHONPATH": "src"}
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            check=True,
            env=env,
        )
        assert json.loads(result.stdout) == []

    def test_importing_assistant_package_does_not_eagerly_load_heavy_submodules(
        self,
    ) -> None:
        code = (
            "import json, sys\n"
            "import open_garden_planner.assistant\n"
            "heavy = [\n"
            "    'open_garden_planner.assistant.providers',\n"
            "    'open_garden_planner.assistant.toolset',\n"
            "    'open_garden_planner.assistant.engine',\n"
            "    'open_garden_planner.assistant.history',\n"
            "    'open_garden_planner.agent_api',\n"
            "]\n"
            "print(json.dumps(sorted(m for m in heavy if m in sys.modules)))\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            check=True,
            env={**os.environ, "PYTHONPATH": "src"},
        )
        assert json.loads(result.stdout) == []


class TestEvents:
    def test_all_events_serialize_to_json(self) -> None:
        usage = AssistantUsage(
            requests=2,
            tool_calls=3,
            input_tokens=100,
            output_tokens=20,
            total_tokens=120,
        )
        events = [
            TextDeltaEvent(delta="hi"),
            ToolCallStartedEvent(
                call_id="c1",
                tool_name="move_object",
                args={"item_id": "x", "dx": 5, "nested": {1, 2}},
                effect="plan_write",
                toolset="core",
            ),
            ToolCallFinishedEvent(
                call_id="c1",
                tool_name="move_object",
                ok=True,
                summary="moved",
                result_data={"item_id": "x", "raw": object()},
                error=None,
                affected_item_ids=("x",),
            ),
            TurnFinishedEvent(
                final_text="done",
                usage=usage,
                stop_reason="completed",
            ),
            RunFailedEvent(
                message="boom",
                retryable=True,
                error_code="TimeoutError",
            ),
        ]
        for event in events:
            rendered = json.dumps(event.to_dict())
            assert isinstance(rendered, str)
        assert events[0].to_dict() == {"kind": "text_delta", "delta": "hi"}
        assert events[2].to_dict()["affected_item_ids"] == ["x"]
        assert usage.to_dict()["total_tokens"] == 120

    def test_extract_affected_item_ids_common_shapes(self) -> None:
        assert extract_affected_item_ids({"item_id": "a"}) == ("a",)
        assert extract_affected_item_ids({"item_ids": ["a", "b", "a"]}) == ("a", "b")
        assert extract_affected_item_ids(
            {
                "created_ids": ["a"],
                "deleted_ids": ["b"],
                "moved_ids": ["c"],
                "relinked_plant_ids": ["d"],
                "object_id": "e",
                "object_ids": ["f"],
            }
        ) == ("a", "b", "c", "d", "e", "f")
        assert extract_affected_item_ids({"id": "root"}) == ("root",)
        assert extract_affected_item_ids(
            {"result": {"moved_objects": [{"item_id": "a"}, {"item_id": "b"}]}}
        ) == ("a", "b")
        assert extract_affected_item_ids(
            {"item_ids": [{"id": "a"}, {"id": "b"}]}
        ) == ("a", "b")

    def test_extract_affected_item_ids_json_strings_and_edge_cases(self) -> None:
        assert extract_affected_item_ids(
            json.dumps({"item_id": "from-json", "items": [{"id": "nested"}]})
        ) == ("from-json", "nested")
        assert extract_affected_item_ids(
            json.dumps([{"created_ids": ["a"]}, {"item_id": "b"}])
        ) == ("a", "b")
        assert extract_affected_item_ids("not json") == ()
        assert extract_affected_item_ids("[broken json") == ()
        assert extract_affected_item_ids(None) == ()
        assert extract_affected_item_ids(42) == ()
        assert extract_affected_item_ids(["a", "b"]) == ()
        assert extract_affected_item_ids({"id": "   ", "item_id": ""}) == ()
        assert extract_affected_item_ids({1: "non-string-key"}) == ()
        assert extract_affected_item_ids(
            {"id": {"item_id": "nested-under-id"}}
        ) == ("nested-under-id",)
        assert extract_affected_item_ids({"item_id": json.dumps(["a", "b"])}) == (
            "a",
            "b",
        )

    def test_summarize_tool_result_shapes(self) -> None:
        assert summarize_tool_result("t", None, ok=True) == "t: completed"
        assert summarize_tool_result("t", "", ok=True) == "t: completed"
        assert summarize_tool_result("t", "  a\nb  ", ok=True) == "t: a b"
        assert summarize_tool_result("t", True, ok=True) == "t: true"
        assert summarize_tool_result("t", 3, ok=True) == "t: 3"
        assert summarize_tool_result("t", 1.5, ok=True) == "t: 1.5"
        assert summarize_tool_result("t", [1, 2, 3], ok=True) == "t: 3 item(s)"
        assert summarize_tool_result("t", {}, ok=True) == "t: completed"
        assert '{"a": 1}' in summarize_tool_result("t", {"a": 1}, ok=True)
        assert summarize_tool_result("t", object(), ok=True).startswith("t: ")
        assert summarize_tool_result("t", None, ok=False) == "t failed: failed"
        assert (
            summarize_tool_result("t", "bad\nthing", ok=False)
            == "t failed: bad thing"
        )
        assert summarize_tool_result("t", {"error": "x"}, ok=False).startswith(
            "t failed: "
        )
        assert summarize_tool_result("t", object(), ok=False).startswith("t failed: ")

        class Unserializable:
            def __repr__(self) -> str:
                return "unserializable"

        long_text = "x" * 500
        summary = summarize_tool_result("tool", long_text, ok=True, max_len=40)
        assert len(summary) == 40
        assert summary.endswith("...")
        assert "\n" not in summary
        # Explicit fallback when json.dumps fails via default=str is normally
        # avoided, but non-string keys/values still produce a single line.
        assert summarize_tool_result("t", {"k": Unserializable()}, ok=True)

    def test_scrub_secret(self) -> None:
        secret = "sk-very-secret"
        assert scrub_secret(f"error {secret} twice {secret}", secret) == (
            "error *** twice ***"
        )
        assert scrub_secret("unchanged", None) == "unchanged"
        assert scrub_secret("unchanged", "") == "unchanged"
        assert scrub_secret("unchanged", "abc") == "unchanged"
        assert scrub_secret("token abc", "abc") == "token abc"


class TestPrompts:
    def test_prompt_constants(self) -> None:
        assert SYSTEM_PROMPT_VERSION == "1.0"
        assert "Open Garden Planner" in SYSTEM_PROMPT_V1
        assert "centimetres" in SYSTEM_PROMPT_V1
        assert "search_tools" in SYSTEM_PROMPT_V1

    def test_build_system_prompt_modes_and_locale(self) -> None:
        read_only = build_system_prompt("de", writes_enabled=False)
        writes_on = build_system_prompt("fr", writes_enabled=True)
        assert "read-only" in read_only
        assert "locale: de" in read_only
        assert "Plan changes are enabled" in writes_on
        assert "locale: fr" in writes_on
        assert "locale: en" in build_system_prompt("")
        assert CORE_TOOLS  # imported sanity for package exports

    def test_format_turn_input_places_context_in_user_data_only(self) -> None:
        context = TurnContext(
            plan_generation=3,
            plan_name="Secret Plan Name",
            plan_path="/tmp/secret.ogp",
            plan_date="2026-12-23",
            locale="de",
            display_units="imperial",
            active_layer_id="layer-1",
            active_layer_name="Vegetable beds",
            object_count=42,
            selection_ids=("a", "b"),
            selection_count=2,
        )
        prompt = format_turn_input("What is selected?", context)
        assert prompt.endswith("What is selected?")
        for expected in (
            "Secret Plan Name",
            "2026-12-23",
            "imperial",
            "Vegetable beds",
            "42",
            "2",
            "data only",
        ):
            assert expected in prompt

        system = build_system_prompt(context.locale, writes_enabled=True)
        assert "Secret Plan Name" not in system
        assert "Vegetable beds" not in system
        assert "42" not in system

        no_context = format_turn_input("plain text", None)
        assert no_context == "plain text"

        fallback = format_turn_input(
            "hi",
            TurnContext(
                plan_date=None,
                plan_name="",
                active_layer_name=None,
                active_layer_id="layer-9",
            ),
        )
        assert "untitled" in fallback
        assert "unknown" in fallback
        assert "layer-9" in fallback
        assert "none" in format_turn_input("hi", TurnContext())
