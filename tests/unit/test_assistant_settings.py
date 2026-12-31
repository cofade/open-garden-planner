"""Settings and credential boundaries use isolated stores, including the headless fallback."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from open_garden_planner.assistant import providers
from open_garden_planner.assistant.config import AssistantConfig, SecretKey
from open_garden_planner.config import assistant_keys, settings
from open_garden_planner.config.assistant_keys import AssistantKeys, CredentialError
from open_garden_planner.config.settings import AppSettings, get_settings
from open_garden_planner.ui.assistant.setup import saved_config
from open_garden_planner.ui.operations.settings import configure_assistant

SECRET = "dummy-private-value"


@pytest.mark.parametrize("url", [
    "https://user:password@example.org", "https://:99", "http://host:99999", "http://host:abc",
    "https://localhost:", "https://host?key=sensitive", "https://host/path#anchor",
    "http://example.org..", "http://example.org...",
    "https://[bad", "https://-invalid", "http://999.0.0.1", "http://local host",
])
def test_bad_endpoint_rejected_without_echo(url):
    with pytest.raises(ValueError) as caught:
        get_settings().assistant_base_url = url
    assert url not in str(caught.value)
    assert not get_settings().assistant_base_url


@pytest.mark.parametrize("model", ["one two", "one\ntwo", "one\x00two"])
def test_bad_model_rejected(model):
    with pytest.raises(ValueError):
        get_settings().assistant_model = model


def test_round_trip_vault_and_override(monkeypatch, caplog):
    vault = Mock()
    vault.get_password.return_value = SECRET
    monkeypatch.setattr(assistant_keys, "_backend", lambda: vault)
    monkeypatch.delenv("OGP_ASSISTANT_OPENAI_API_KEY", raising=False)
    store = get_settings()
    keys = AssistantKeys(store)
    assert not store.assistant_onboarded and saved_config() is None
    with pytest.raises(ValueError):
        store.assistant_provider = "unknown"
    config = AssistantConfig(model="demo", api_key=SecretKey(SECRET))
    result = configure_assistant(None, config=config, keys=keys)
    vault.set_password.assert_called_once_with("OpenGardenPlanner", "assistant:openai", SECRET)
    store.sync()
    assert AppSettings().assistant_model == "demo" and AppSettings().assistant_onboarded
    assert saved_config().api_key == config.api_key
    monkeypatch.setenv("OGP_ASSISTANT_OPENAI_API_KEY", "environment-secret")
    assert saved_config().api_key == SecretKey("environment-secret")
    configure_assistant(None, config=saved_config(), keys=keys)
    assert vault.set_password.call_count == 1
    dump = str([store._settings.value(k) for k in store._settings.allKeys()])
    for secret in (SECRET, "environment-secret"):
        assert secret not in dump + caplog.text + repr(keys) + repr(config) + repr(result)
    keys.write("openai", "")
    vault.delete_password.assert_called_once_with("OpenGardenPlanner", "assistant:openai")
    configure_assistant(None, config=None, keys=None)
    assert saved_config() is None and not store.assistant_onboarded


def test_locked_vault_fails_closed(monkeypatch, caplog):
    vault = Mock()
    vault.get_password.side_effect = RuntimeError(SECRET)
    vault.set_password.side_effect = RuntimeError(SECRET)
    monkeypatch.setattr(assistant_keys, "_backend", lambda: vault)
    keys = AssistantKeys(get_settings())
    with pytest.raises(CredentialError) as read:
        keys.read("openai")
    with pytest.raises(CredentialError) as write:
        keys.write("openai", SECRET)
    assert SECRET not in caplog.text + str(read.value) + repr(write.value)
    assert not keys.fallback("openai")


@pytest.mark.parametrize("priority", [0, 1, None])
def test_backend_discovery_including_headless(monkeypatch, priority):
    import keyring

    fake = SimpleNamespace(priority=priority)
    read = Mock(return_value=fake, side_effect=RuntimeError() if priority is None else None)
    monkeypatch.setattr(keyring, "get_keyring", read)
    assert assistant_keys._backend() is None
    read.assert_not_called()
    with monkeypatch.context() as patch:
        patch.setattr(settings, "ORGANIZATION_NAME", settings.PRODUCTION_ORGANIZATION_NAME)
        patch.setattr(settings, "APPLICATION_NAME", settings.PRODUCTION_APPLICATION_NAME)
        assert assistant_keys._backend() is (fake if priority else None)
    read.assert_called_once()


def test_missing_endpoint_cannot_claim_an_orphaned_compatible_key(monkeypatch):
    vault = Mock()
    vault.get_password.return_value = SECRET
    monkeypatch.setattr(assistant_keys, "_backend", lambda: vault)
    loaded = AssistantKeys(get_settings()).read("openai-compatible")
    assert loaded == ""
    vault.get_password.assert_not_called()


def test_bound_key_requires_unlock_for_explicit_deletion(monkeypatch):
    store = get_settings()
    store.assistant_base_url = "https://previous.test/v1"
    vault = Mock()
    vault.get_password.return_value = SECRET
    monkeypatch.setattr(assistant_keys, "_backend", lambda: vault)
    keys = AssistantKeys(store)
    keys.write("openai-compatible", SECRET, endpoint=store.assistant_base_url)
    vault.delete_password.side_effect = RuntimeError("locked")
    with pytest.raises(CredentialError):
        keys.write("openai-compatible", "", endpoint=store.assistant_base_url)
    assert keys.read("openai-compatible") == SECRET
    vault.delete_password.side_effect = None
    keys.write("openai-compatible", "", endpoint="http://localhost:11434/v1")
    assert keys.read("openai-compatible") == ""
    assert vault.delete_password.call_count == 2


def test_empty_fallback_hides_previous_vault_key_without_a_plaintext_warning(monkeypatch):
    store = get_settings()
    AssistantKeys(store).write("openai", "")
    vault = Mock()
    vault.get_password.return_value = SECRET
    monkeypatch.setattr(assistant_keys, "_backend", lambda: vault)
    keys = AssistantKeys(store)
    assert keys.read("openai") == ""
    assert not keys.fallback("openai")
    vault.get_password.assert_not_called()


def test_vault_recovery_never_retargets_a_saved_key(monkeypatch):
    store = get_settings()
    vault = Mock()
    vault.get_password.return_value = SECRET
    monkeypatch.setattr(assistant_keys, "_backend", lambda: vault)
    store.assistant_base_url = "https://first.test/v1"
    AssistantKeys(store).write("openai-compatible", SECRET, endpoint=store.assistant_base_url)
    with monkeypatch.context() as offline:
        offline.setattr(assistant_keys, "_backend", lambda: None)
        store.assistant_base_url = "http://localhost:1234/v1"
        AssistantKeys(store).write("openai-compatible", "", endpoint=store.assistant_base_url)
    restored = AssistantKeys(store).read("openai-compatible")
    assert not restored
    vault.get_password.assert_not_called()


def test_fallback_is_endpoint_specific(monkeypatch):
    monkeypatch.delenv("OGP_ASSISTANT_OPENAI_COMPATIBLE_API_KEY", raising=False)
    store = get_settings()
    keys = AssistantKeys(store)
    assert keys.fallback("openai-compatible")
    config = AssistantConfig(provider="openai-compatible", model="demo", api_key=SecretKey(SECRET),
                             base_url="http://[::1]:11434/v1")
    configure_assistant(None, config=config, keys=keys)
    assert saved_config().api_key == config.api_key
    store.assistant_base_url = "https://another.test/v1"
    assert saved_config().api_key is None
    keys.write("openai-compatible", "")
    assert store._settings.value(store.KEY_ASSISTANT_FALLBACK + "openai-compatible") == ""


@pytest.mark.parametrize("success", [True, False])
def test_probe_one_request_no_plan_or_tool_context(monkeypatch, caplog, success):
    from pydantic_ai import direct

    seen = []
    config = AssistantConfig(model="demo", api_key=SecretKey(SECRET))
    model = object()
    factory = Mock(return_value=model)
    monkeypatch.setattr(providers, "build_model", factory)

    async def request(client, messages, *, model_settings):
        seen.append((client, messages, model_settings))
        if not success:
            raise RuntimeError(SECRET)

    monkeypatch.setattr(direct, "model_request", request)
    assert asyncio.run(providers.check_connection(config)) is success
    factory.assert_called_once_with(config)
    assert len(seen) == 1 and seen[0][0] is model
    assert seen[0][1][0].parts[0].content == "Reply OK."
    assert seen[0][2]["timeout"] <= 10
    assert SECRET not in caplog.text + repr(seen)
