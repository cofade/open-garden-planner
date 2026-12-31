"""Credential boundary for the Garden Assistant (ADR-092, decision 8)."""

from __future__ import annotations

from typing import Any

from open_garden_planner.config import settings
from open_garden_planner.config.assistant_values import ProviderKind

_SERVICE = "OpenGardenPlanner"


def _backend() -> Any:
    # Redirected settings (tests and probes) must never touch the user's vault.
    if (settings.ORGANIZATION_NAME, settings.APPLICATION_NAME) != (
        settings.PRODUCTION_ORGANIZATION_NAME, settings.PRODUCTION_APPLICATION_NAME,
    ):
        return None
    try:
        import keyring

        backend = keyring.get_keyring()
        return backend if backend.priority > 0 else None
    except Exception:
        return None


class CredentialError(Exception):
    """No exception text from an OS backend may reach the UI or logs."""


class AssistantKeys:
    def __init__(self, store: settings.AppSettings) -> None:
        self._settings = store._settings
        self._backend = _backend()

    def _path(self, provider: ProviderKind) -> str:
        return settings.AppSettings.KEY_ASSISTANT_FALLBACK + provider

    def fallback(self, provider: ProviderKind) -> bool:
        """Warn if a key is in plaintext or a new key would be saved that way."""
        return self._backend is None or bool(self._settings.value(self._path(provider), "", type=str))

    def _bound_endpoint(self) -> str:
        return str(self._settings.value(settings.AppSettings.KEY_ASSISTANT_KEY_ENDPOINT, "", type=str))

    def read(self, provider: ProviderKind) -> str:
        if provider == "openai-compatible":
            endpoint = self._bound_endpoint()
            if not endpoint or endpoint != self._settings.value(settings.AppSettings.KEY_ASSISTANT_BASE_URL):
                return ""
        if self._backend is None or self._settings.contains(self._path(provider)):
            return str(self._settings.value(self._path(provider), "", type=str))
        try:
            return self._backend.get_password(_SERVICE, f"assistant:{provider}") or ""
        except Exception:
            raise CredentialError from None

    def write(self, provider: ProviderKind, value: str, *, endpoint: str | None = None) -> None:
        path = self._path(provider)
        # A local model with no bound credential needs no access to the OS vault.
        if provider == "openai-compatible" and not value and not self._bound_endpoint():
            self._settings.remove(path)
            return
        offline = self._backend is None
        if not offline:
            account = f"assistant:{provider}"
            try:
                if value:
                    self._backend.set_password(_SERVICE, account, value)
                elif self._backend.get_password(_SERVICE, account):
                    self._backend.delete_password(_SERVICE, account)
            except Exception:
                # A switch to a different keyless endpoint can safely revoke
                # the binding locally. Never report an explicit deletion on
                # the same endpoint as successful if the vault is locked.
                if provider != "openai-compatible" or value or not endpoint or endpoint == self._bound_endpoint():
                    raise CredentialError from None
                offline = True
        if offline:
            # Even an empty choice supersedes an inaccessible vault entry. Without
            # this marker its old secret could reappear at a different endpoint.
            self._settings.setValue(path, value)
        else:
            self._settings.remove(path)
        if provider == "openai-compatible":
            self._settings.setValue(settings.AppSettings.KEY_ASSISTANT_KEY_ENDPOINT, endpoint if value else "")
