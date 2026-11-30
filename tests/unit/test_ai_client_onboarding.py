"""Unit tests for AI client onboarding (US-D1.6).

Pure/Qt-free: path resolution is tested via ``monkeypatch`` on ``Path.home``/
``sys.platform``/``os.environ`` (mirrors ``tests/unit/test_paths.py``); the
atomic JSON merge is tested directly against ``tmp_path`` files; the Claude
Code CLI path is tested by monkeypatching ``subprocess.run``.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from open_garden_planner.services import ai_client_onboarding as onboarding

_URL = "http://127.0.0.1:8765/mcp"


@pytest.fixture(autouse=True)
def _isolated_home(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Every client config path resolves under ``tmp_path`` — for EVERY test here.

    ``detect_clients()`` asks every client in the registry, whichever one a test
    is about. ``test_claude_desktop_detected_on_windows`` redirected ``APPDATA``
    for the one it is about and nothing else, so the others were looked up — and
    OPENED — in the developer's real home: ``~/.claude.json`` (OAuth and trust),
    ``~/.codex/config.toml``, ``~/.config/opencode/opencode.jsonc`` and
    ``~/.gemini/config/mcp_config.json`` (observed by the L1.1 review, 2026-10-11).
    No test may read another tool's configuration. A test that needs a home of
    its own still sets one; this is the floor under all of them.

    Client CLIs are off by default for the same reason (``detect_clients`` asks
    a CLI it finds on ``PATH`` what it can do — by running it); a test that
    wants one stubs ``onboarding.shutil.which`` itself — and then also what would
    RUN it: no test may start another tool. As a floor under that, the module's
    ``subprocess.run`` raises here; a test that plays a CLI replaces it.
    """
    home = tmp_path_factory.mktemp("isolated-home")  # not in the test's own tmp_path: some list it
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setattr(onboarding.shutil, "which", lambda _cmd: None)

    def no_tool(args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        raise AssertionError(f"a test started another tool: {args!r}")

    monkeypatch.setattr(onboarding.subprocess, "run", no_tool)
    return home


def _no_cli_probe(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """``cli_supported_flags`` answers "nothing" without running anything; returns
    the executables it was asked about. (It stubs ``which`` to a path for EVERY
    client, and ``detect_clients`` probes each CLI it finds: with a real
    ``/usr/local/bin/claude`` on a developer's Mac, the review saw it started.)"""
    asked: list[str] = []

    def supported(exe: str, _probe: tuple[str, ...]) -> frozenset[str]:
        asked.append(exe)
        return frozenset()

    supported.cache_clear = lambda: None  # type: ignore[attr-defined]  # as the real one has
    monkeypatch.setattr(onboarding, "cli_supported_flags", supported)
    return asked


@pytest.fixture(autouse=True)
def _neutralize_claude_config_dir(monkeypatch: pytest.MonkeyPatch) -> None:
    """``_claude_code_user_config_path`` honours ``$CLAUDE_CONFIG_DIR`` ahead of
    ``Path.home()``, so a real value set on the dev/CI machine (common for Claude
    Code users — this project is developed with it) would make the direct-merge
    install/detect tests read, merge, and rewrite the developer's REAL
    ``~/.claude.json`` (OAuth + trust) OUTSIDE the ``tmp_path`` sandbox and drop a
    ``.bak`` beside it. Neutralise it for every test in this module; the one test
    that needs the var sets it explicitly in its own body (fixtures run first)."""
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)


# ---------------------------------------------------------------------------
# _atomic_merge_mcp_server
# ---------------------------------------------------------------------------


class TestAtomicMergeMcpServer:
    def test_creates_file_and_parent_dir(self, tmp_path: Path) -> None:
        path = tmp_path / "nested" / "mcp.json"

        backup = onboarding._atomic_merge_mcp_server(path, name="og", entry={"url": _URL})

        assert backup is None
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data == {"mcpServers": {"og": {"url": _URL}}}

    def test_preserves_other_servers_and_keys(self, tmp_path: Path) -> None:
        path = tmp_path / "mcp.json"
        path.write_text(
            json.dumps({"mcpServers": {"other": {"url": "http://elsewhere"}}, "extra": 1}),
            encoding="utf-8",
        )

        onboarding._atomic_merge_mcp_server(path, name="og", entry={"url": _URL})

        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["extra"] == 1
        assert data["mcpServers"]["other"] == {"url": "http://elsewhere"}
        assert data["mcpServers"]["og"] == {"url": _URL}

    def test_backs_up_existing_file(self, tmp_path: Path) -> None:
        path = tmp_path / "mcp.json"
        original = json.dumps({"mcpServers": {}})
        path.write_text(original, encoding="utf-8")

        backup = onboarding._atomic_merge_mcp_server(path, name="og", entry={"url": _URL})

        assert backup == path.with_name("mcp.json.bak")
        assert backup.read_text(encoding="utf-8") == original

    def test_reinstall_updates_own_entry_not_duplicated(self, tmp_path: Path) -> None:
        path = tmp_path / "mcp.json"

        onboarding._atomic_merge_mcp_server(path, name="og", entry={"url": _URL})
        onboarding._atomic_merge_mcp_server(path, name="og", entry={"url": "http://127.0.0.1:9999/mcp"})

        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["mcpServers"] == {"og": {"url": "http://127.0.0.1:9999/mcp"}}

    def test_corrupted_existing_file_is_replaced_not_fatal(self, tmp_path: Path) -> None:
        path = tmp_path / "mcp.json"
        path.write_text("not valid json {{{", encoding="utf-8")

        backup = onboarding._atomic_merge_mcp_server(path, name="og", entry={"url": _URL})

        assert backup is not None
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["mcpServers"]["og"] == {"url": _URL}

    def test_non_object_existing_file_is_replaced_not_fatal(self, tmp_path: Path) -> None:
        path = tmp_path / "mcp.json"
        path.write_text("[1, 2, 3]", encoding="utf-8")

        onboarding._atomic_merge_mcp_server(path, name="og", entry={"url": _URL})

        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["mcpServers"]["og"] == {"url": _URL}

    def test_no_leftover_temp_file(self, tmp_path: Path) -> None:
        path = tmp_path / "mcp.json"
        onboarding._atomic_merge_mcp_server(path, name="og", entry={"url": _URL})

        assert list(tmp_path.iterdir()) == [path]

    def test_replace_on_parse_error_false_raises_and_leaves_corrupt_untouched(
        self, tmp_path: Path
    ) -> None:
        """Fail-closed mode (used for ~/.claude.json, which also holds OAuth /
        projects / trust): an unparseable file raises and is left byte-for-byte
        untouched — never silently replaced, and not even a .bak, because no
        write is attempted (senior-review round 4)."""
        path = tmp_path / "config.json"
        path.write_text("not json {{{", encoding="utf-8")

        with pytest.raises(onboarding._ConfigMergeError):
            onboarding._atomic_merge_mcp_server(
                path, name="og", entry={"url": _URL}, replace_on_parse_error=False
            )

        assert path.read_text(encoding="utf-8") == "not json {{{"
        # A refusal leaves the directory exactly as it found it. The backup is
        # taken immediately before a write, not before the decision to write.
        assert [p.name for p in tmp_path.iterdir()] == ["config.json"]

    def test_replace_on_parse_error_false_raises_on_non_object(self, tmp_path: Path) -> None:
        path = tmp_path / "config.json"
        path.write_text("[1, 2, 3]", encoding="utf-8")

        with pytest.raises(onboarding._ConfigMergeError):
            onboarding._atomic_merge_mcp_server(
                path, name="og", entry={"url": _URL}, replace_on_parse_error=False
            )

        assert path.read_text(encoding="utf-8") == "[1, 2, 3]"


class TestClaudeCodeConfigPath:
    def test_defaults_to_home_claude_json(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)

        assert onboarding._claude_code_user_config_path() == tmp_path / ".claude.json"

    def test_honors_claude_config_dir_env(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """$CLAUDE_CONFIG_DIR relocates the config (matches the Claude CLI), so
        onboarding must merge into the same file the CLI would."""
        custom = tmp_path / "cfgdir"
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(custom))

        assert onboarding._claude_code_user_config_path() == custom / ".claude.json"


# ---------------------------------------------------------------------------
# detect_clients
# ---------------------------------------------------------------------------


class TestDetectClients:
    def test_cursor_detected_when_dir_exists(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        (tmp_path / ".cursor").mkdir()
        monkeypatch.setattr(Path, "home", lambda: tmp_path)

        clients = {c.client_id: c for c in onboarding.detect_clients()}

        assert clients["cursor"].detected is True
        assert clients["cursor"].install_method == "merge"
        assert clients["cursor"].config_path == tmp_path / ".cursor" / "mcp.json"

    def test_cursor_not_detected_without_dir(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.setattr(Path, "home", lambda: tmp_path)

        clients = {c.client_id: c for c in onboarding.detect_clients()}

        assert clients["cursor"].detected is False

    def test_claude_code_detected_via_cli(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        monkeypatch.setattr(onboarding.shutil, "which", lambda _cmd: "/usr/local/bin/claude")
        probed = _no_cli_probe(monkeypatch)

        clients = {c.client_id: c for c in onboarding.detect_clients()}

        assert clients["claude_code"].detected is True
        assert clients["claude_code"].install_method == "cli"
        # the clients whose CLI must be asked what it can do were "asked" — and nothing ran
        assert probed and set(probed) == {"/usr/local/bin/claude"}

    def test_no_test_of_this_module_can_start_a_tool(self) -> None:
        with pytest.raises(AssertionError, match="started another tool"):
            onboarding.subprocess.run(["claude", "--help"], check=False)

    def test_claude_code_detected_via_config_without_cli(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        monkeypatch.setattr(onboarding.shutil, "which", lambda _cmd: None)
        (tmp_path / ".claude.json").write_text("{}", encoding="utf-8")

        clients = {c.client_id: c for c in onboarding.detect_clients()}

        assert clients["claude_code"].detected is True
        # Without the CLI we register by a direct ~/.claude.json merge, so the
        # one-click path is still available (issue #253) — not "manual".
        assert clients["claude_code"].install_method == "merge"

    def test_claude_code_not_detected_without_cli_or_config(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        monkeypatch.setattr(onboarding.shutil, "which", lambda _cmd: None)

        clients = {c.client_id: c for c in onboarding.detect_clients()}

        assert clients["claude_code"].detected is False

    def test_claude_desktop_detected_on_windows(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, _isolated_home: Path
    ) -> None:
        appdata = tmp_path / "AppData" / "Roaming"
        (appdata / "Claude").mkdir(parents=True)
        monkeypatch.setattr(sys, "platform", "win32")
        monkeypatch.setenv("APPDATA", str(appdata))

        clients = {c.client_id: c for c in onboarding.detect_clients()}

        assert clients["claude_desktop"].detected is True
        assert clients["claude_desktop"].install_method == "manual"
        assert clients["claude_desktop"].config_path == appdata / "Claude" / "claude_desktop_config.json"
        # … and no OTHER client was looked up in the real home while this one was detected
        looked_up = [client.config_path for client in clients.values() if client.config_path]
        assert len(looked_up) >= 4
        assert all(tmp_path in path.parents or _isolated_home in path.parents
                   for path in looked_up), looked_up

    def test_claude_desktop_not_available_on_linux(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setattr(Path, "home", lambda: tmp_path)

        clients = {c.client_id: c for c in onboarding.detect_clients()}

        assert clients["claude_desktop"].detected is False
        assert clients["claude_desktop"].config_path is None


# ---------------------------------------------------------------------------
# install_to_client
# ---------------------------------------------------------------------------


class TestInstallToClient:
    def test_cursor_writes_config(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.setattr(Path, "home", lambda: tmp_path)

        result = onboarding.install_to_client("cursor", url=_URL)

        assert result.success is True
        path = tmp_path / ".cursor" / "mcp.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["mcpServers"][onboarding.SERVER_NAME] == {"url": _URL}

    def test_claude_desktop_is_detection_only_with_honest_detail(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Claude Desktop can't reach a localhost server, so an install attempt
        returns an honest failure that redirects to Claude Code / Cursor rather
        than the old (misleading) "Add custom connector" guidance.

        #764: it also writes NOTHING. Microsoft documents that an MSIX package
        that creates a file under ``AppData`` gets a redirected copy in its
        package ``LocalCache``; the earlier concern assumed OGP wrote Claude
        Desktop's config. It does not - this test holds that even an explicit
        install attempt leaves an existing file byte-for-byte alone and creates
        no backup, so the Store question cannot arise for this client.
        """
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        appdata = tmp_path / "AppData" / "Roaming"
        config_dir = appdata / "Claude"
        config_dir.mkdir(parents=True)
        config = config_dir / "claude_desktop_config.json"
        original = '{"mcpServers": {"someone-elses": {"command": "keep-me"}}}'
        config.write_text(original, encoding="utf-8")
        monkeypatch.setattr(sys, "platform", "win32")
        monkeypatch.setenv("APPDATA", str(appdata))

        result = onboarding.install_to_client("claude_desktop", url=_URL)

        assert result.success is False
        assert "local server" in result.detail.lower()
        assert "claude code or cursor" in result.detail.lower()
        assert config.read_text(encoding="utf-8") == original
        assert not list(config_dir.glob("*.bak"))

    def test_claude_code_direct_merge_when_cli_absent(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """No `claude` CLI on PATH: registration falls back to a direct atomic
        merge into ~/.claude.json's top-level mcpServers (the same user-scope
        location the CLI writes), so a CLI-less machine still gets a working
        one-click (issue #253). The entry MUST carry ``type: "http"`` — a
        url-only entry is parsed as a stdio command server — and every
        pre-existing top-level key (projects / oauth / trust) is preserved."""
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        monkeypatch.setattr(onboarding.shutil, "which", lambda _cmd: None)
        (tmp_path / ".claude.json").write_text(
            json.dumps({"projects": {"/x": {"trust": True}}, "oauthAccount": {"id": 1}}),
            encoding="utf-8",
        )

        result = onboarding.install_to_client("claude_code", url=_URL)

        assert result.success is True
        data = json.loads((tmp_path / ".claude.json").read_text(encoding="utf-8"))
        assert data["mcpServers"][onboarding.SERVER_NAME] == {"type": "http", "url": _URL}
        assert data["projects"] == {"/x": {"trust": True}}
        assert data["oauthAccount"] == {"id": 1}

    def test_claude_code_direct_merge_creates_config_when_absent(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """With neither CLI nor an existing ~/.claude.json, the direct merge
        creates the file (it's the user-scope target) rather than failing."""
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        monkeypatch.setattr(onboarding.shutil, "which", lambda _cmd: None)

        result = onboarding.install_to_client("claude_code", url=_URL)

        assert result.success is True
        data = json.loads((tmp_path / ".claude.json").read_text(encoding="utf-8"))
        assert data["mcpServers"][onboarding.SERVER_NAME] == {"type": "http", "url": _URL}

    def test_claude_code_direct_merge_fail_safe_on_corrupt_config(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """A corrupt ~/.claude.json is left UNTOUCHED (it also holds OAuth /
        projects / trust) — the install reports failure instead of replacing it,
        and takes no .bak, because no write is ever attempted."""
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        monkeypatch.setattr(onboarding.shutil, "which", lambda _cmd: None)
        corrupt = '{"projects": broken not json'
        config = tmp_path / ".claude.json"
        config.write_text(corrupt, encoding="utf-8")

        result = onboarding.install_to_client("claude_code", url=_URL)

        assert result.success is False
        assert config.read_text(encoding="utf-8") == corrupt
        assert [p.name for p in tmp_path.iterdir()] == [".claude.json"]

    def test_claude_code_direct_merge_drops_stale_headers(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """A re-install replaces the whole entry, so a stale `headers` key from an
        old header-based install can't survive with a now-wrong token."""
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        monkeypatch.setattr(onboarding.shutil, "which", lambda _cmd: None)
        (tmp_path / ".claude.json").write_text(
            json.dumps(
                {
                    "mcpServers": {
                        onboarding.SERVER_NAME: {
                            "type": "http",
                            "url": _URL,
                            "headers": {"Authorization": "Bearer stale-old-token"},
                        }
                    }
                }
            ),
            encoding="utf-8",
        )

        onboarding.install_to_client("claude_code", url=_URL, token=_TOKEN)

        entry = json.loads((tmp_path / ".claude.json").read_text(encoding="utf-8"))[
            "mcpServers"
        ][onboarding.SERVER_NAME]
        assert "headers" not in entry
        assert entry == {"type": "http", "url": onboarding.url_with_token(_URL, _TOKEN)}

    def test_claude_code_cli_timeout_does_not_raise(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Regression: a hung `claude` CLI must surface as a failed InstallResult,
        not crash the caller — the module's whole contract is 'never raises into
        the UI', but subprocess.TimeoutExpired isn't an OSError subclass."""
        monkeypatch.setattr(onboarding.shutil, "which", lambda _cmd: "/usr/local/bin/claude")

        def fake_run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            raise subprocess.TimeoutExpired(cmd=args, timeout=kwargs.get("timeout", 15))

        monkeypatch.setattr(onboarding.subprocess, "run", fake_run)

        result = onboarding.install_to_client("claude_code", url=_URL)

        assert result.success is False
        assert result.detail

    def test_claude_code_cli_missing_at_runtime_does_not_raise(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Regression: shutil.which found it, but a TOCTOU removal before the
        actual subprocess.run call raises FileNotFoundError (an OSError)."""
        monkeypatch.setattr(onboarding.shutil, "which", lambda _cmd: "/usr/local/bin/claude")

        def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            raise FileNotFoundError("claude")

        monkeypatch.setattr(onboarding.subprocess, "run", fake_run)

        result = onboarding.install_to_client("claude_code", url=_URL)

        assert result.success is False
        assert result.detail

    def test_claude_code_already_exists_but_readd_fails_reports_removal(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Regression: if remove succeeds but the retry add fails, the user
        must be told the old entry is gone, not just given the raw add error."""
        monkeypatch.setattr(onboarding.shutil, "which", lambda _cmd: "/usr/local/bin/claude")
        responses = iter(
            [
                subprocess.CompletedProcess([], 1, stdout="", stderr="Error: server already exists"),
                subprocess.CompletedProcess([], 0, stdout="removed", stderr=""),
                subprocess.CompletedProcess([], 1, stdout="", stderr="network unreachable"),
            ]
        )

        def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            return next(responses)

        monkeypatch.setattr(onboarding.subprocess, "run", fake_run)

        result = onboarding.install_to_client("claude_code", url=_URL)

        assert result.success is False
        assert "removed" in result.detail.lower()
        assert "network unreachable" in result.detail

    def test_claude_code_already_exists_but_remove_itself_fails(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Regression: if `claude mcp remove` itself fails, the detail must
        say so — not silently repeat the original 'already exists' message,
        which would misleadingly suggest nothing was attempted."""
        monkeypatch.setattr(onboarding.shutil, "which", lambda _cmd: "/usr/local/bin/claude")
        responses = iter(
            [
                subprocess.CompletedProcess([], 1, stdout="", stderr="Error: server already exists"),
                subprocess.CompletedProcess([], 1, stdout="", stderr="permission denied"),
            ]
        )

        def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            return next(responses)

        monkeypatch.setattr(onboarding.subprocess, "run", fake_run)

        result = onboarding.install_to_client("claude_code", url=_URL)

        assert result.success is False
        assert "remove" in result.detail.lower()
        assert "permission denied" in result.detail
        assert "already exists" not in result.detail.lower()

    def test_claude_code_cli_success(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(onboarding.shutil, "which", lambda _cmd: "/usr/local/bin/claude")
        calls: list[list[str]] = []

        def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            calls.append(args)
            return subprocess.CompletedProcess(args, 0, stdout="Added.", stderr="")

        monkeypatch.setattr(onboarding.subprocess, "run", fake_run)

        result = onboarding.install_to_client("claude_code", url=_URL)

        assert result.success is True
        assert calls[0] == [
            "/usr/local/bin/claude",
            "mcp",
            "add",
            "--transport",
            "http",
            "--scope",
            "user",
            onboarding.SERVER_NAME,
            _URL,
        ]

    def test_claude_code_already_exists_self_heals(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(onboarding.shutil, "which", lambda _cmd: "/usr/local/bin/claude")
        responses = iter(
            [
                subprocess.CompletedProcess([], 1, stdout="", stderr="Error: server already exists"),
                subprocess.CompletedProcess([], 0, stdout="removed", stderr=""),
                subprocess.CompletedProcess([], 0, stdout="added", stderr=""),
            ]
        )

        def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            return next(responses)

        monkeypatch.setattr(onboarding.subprocess, "run", fake_run)

        result = onboarding.install_to_client("claude_code", url=_URL)

        assert result.success is True

    def test_claude_code_failure_surfaces_stderr(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The CLI's own words must reach the user.

        The detail is now prefixed with which command failed, and condensed if
        the CLI answered with a help dump rather than a message (senior-review
        round 6, from the owner's manual test). The assertion is therefore on
        the stderr being PRESENT rather than on it being the whole string —
        which is what the test always meant.
        """
        monkeypatch.setattr(onboarding.shutil, "which", lambda _cmd: "/usr/local/bin/claude")

        def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(args, 1, stdout="", stderr="boom")

        monkeypatch.setattr(onboarding.subprocess, "run", fake_run)

        result = onboarding.install_to_client("claude_code", url=_URL)

        assert result.success is False
        assert "boom" in result.detail
        # And a silent failure is still reported as a failure, not as success.
        assert "claude" in result.detail

    def test_unknown_client_raises(self) -> None:
        with pytest.raises(ValueError):
            onboarding.install_to_client("bogus", url=_URL)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# snippet_for_client
# ---------------------------------------------------------------------------


class TestSnippetForClient:
    def test_cursor_snippet_is_valid_json_with_url(self) -> None:
        snippet = onboarding.snippet_for_client("cursor", url=_URL)
        data = json.loads(snippet)
        assert data["mcpServers"][onboarding.SERVER_NAME]["url"] == _URL

    def test_claude_code_snippet_is_json_with_http_entry(self) -> None:
        """The Claude Code snippet is now the ~/.claude.json JSON block (not a
        `claude mcp add` command), so it works whether or not the CLI is on
        PATH. It MUST carry ``type: "http"``."""
        data = json.loads(onboarding.snippet_for_client("claude_code", url=_URL))
        assert data["mcpServers"][onboarding.SERVER_NAME] == {"type": "http", "url": _URL}

    def test_claude_desktop_snippet_is_bare_url(self) -> None:
        assert onboarding.snippet_for_client("claude_desktop", url=_URL) == _URL

    def test_unknown_client_raises(self) -> None:
        with pytest.raises(ValueError):
            onboarding.snippet_for_client("bogus", url=_URL)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# url_with_token (US-D2.0): the write-access token rides the server URL as a
# ``?token=`` query param — the delivery route that reaches clients (notably
# Claude Code) which don't transmit auth headers on tool-call requests.
# ---------------------------------------------------------------------------

_TOKEN = "write-token-abc123"


class TestUrlWithToken:
    def test_appends_token(self) -> None:
        assert onboarding.url_with_token(_URL, _TOKEN) == f"{_URL}?token={_TOKEN}"

    def test_no_token_returns_url_unchanged(self) -> None:
        assert onboarding.url_with_token(_URL, None) == _URL
        assert onboarding.url_with_token(_URL, "") == _URL

    def test_merges_with_existing_query(self) -> None:
        got = onboarding.url_with_token(f"{_URL}?foo=bar", _TOKEN)
        assert got == f"{_URL}?foo=bar&token={_TOKEN}"

    def test_replaces_stale_token_and_is_idempotent(self) -> None:
        once = onboarding.url_with_token(_URL, _TOKEN)
        twice = onboarding.url_with_token(once, _TOKEN)
        # Re-applying the same token doesn't accumulate duplicate params.
        assert twice == once
        assert twice.count("token=") == 1


class TestWriteTokenThreading:
    """The write token must be threaded into each client's config (in the URL)
    so a one-click install can actually reach the D2 write tools."""

    def test_cursor_install_embeds_token_in_url(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(Path, "home", lambda: tmp_path)

        result = onboarding.install_to_client("cursor", url=_URL, token=_TOKEN)

        assert result.success is True
        data = json.loads((tmp_path / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
        entry = data["mcpServers"][onboarding.SERVER_NAME]
        assert entry["url"] == onboarding.url_with_token(_URL, _TOKEN)
        # Token rides the URL now, not a header.
        assert "headers" not in entry

    def test_cursor_reinstall_drops_stale_headers_key(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        # Migration guard: a prior header-based install left a `headers` key. A
        # re-install must replace the entry wholesale so no stale header (which,
        # with a regenerated token, would be a WRONG credential) survives.
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        cursor_dir = tmp_path / ".cursor"
        cursor_dir.mkdir()
        (cursor_dir / "mcp.json").write_text(
            json.dumps(
                {
                    "mcpServers": {
                        onboarding.SERVER_NAME: {
                            "url": _URL,
                            "headers": {"Authorization": "Bearer stale-old-token"},
                        }
                    }
                }
            ),
            encoding="utf-8",
        )

        onboarding.install_to_client("cursor", url=_URL, token=_TOKEN)

        entry = json.loads((cursor_dir / "mcp.json").read_text(encoding="utf-8"))[
            "mcpServers"
        ][onboarding.SERVER_NAME]
        assert "headers" not in entry
        assert entry["url"] == onboarding.url_with_token(_URL, _TOKEN)

    def test_cursor_install_without_token_uses_bare_url(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(Path, "home", lambda: tmp_path)

        onboarding.install_to_client("cursor", url=_URL)

        data = json.loads((tmp_path / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
        assert data["mcpServers"][onboarding.SERVER_NAME] == {"url": _URL}

    def test_cursor_snippet_embeds_token_in_url(self) -> None:
        data = json.loads(
            onboarding.snippet_for_client("cursor", url=_URL, token=_TOKEN)
        )
        entry = data["mcpServers"][onboarding.SERVER_NAME]
        assert entry["url"] == onboarding.url_with_token(_URL, _TOKEN)
        assert "headers" not in entry

    def test_claude_code_add_args_embed_token_in_url(self) -> None:
        args = onboarding._claude_code_add_args(onboarding.SERVER_NAME, _URL, _TOKEN)
        assert args == (
            "add", "--transport", "http", "--scope", "user",
            onboarding.SERVER_NAME, onboarding.url_with_token(_URL, _TOKEN),
        )
        # No --header at all: dropping it removes the variadic-ordering footgun.
        assert "--header" not in args

    def test_claude_code_add_args_bare_url_without_token(self) -> None:
        args = onboarding._claude_code_add_args(onboarding.SERVER_NAME, _URL, None)
        assert "--header" not in args
        assert args == (
            "add", "--transport", "http", "--scope", "user", onboarding.SERVER_NAME, _URL
        )

    def test_claude_code_snippet_embeds_token_in_url(self) -> None:
        snippet = onboarding.snippet_for_client("claude_code", url=_URL, token=_TOKEN)
        assert onboarding.url_with_token(_URL, _TOKEN) in snippet
        assert "--header" not in snippet

    def test_claude_desktop_snippet_embeds_token_in_url(self) -> None:
        snippet = onboarding.snippet_for_client("claude_desktop", url=_URL, token=_TOKEN)
        assert snippet == onboarding.url_with_token(_URL, _TOKEN)

    def test_claude_code_install_passes_token_url_to_cli(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(onboarding.shutil, "which", lambda _cmd: "/usr/local/bin/claude")
        seen: dict[str, list[str]] = {}

        def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            seen["args"] = args
            return subprocess.CompletedProcess(args, 0, stdout="ok", stderr="")

        monkeypatch.setattr(onboarding.subprocess, "run", fake_run)

        result = onboarding.install_to_client("claude_code", url=_URL, token=_TOKEN)

        assert result.success is True
        assert "--header" not in seen["args"]
        assert onboarding.url_with_token(_URL, _TOKEN) in seen["args"]

    def test_cli_remove_argv_pinned_for_every_target(self) -> None:
        """Pin full remove argv for every target that defines cli_remove_argv (#1114)."""
        expected: dict[str, tuple[str, ...]] = {
            "claude_code": ("mcp", "remove", onboarding.SERVER_NAME, "--scope", "user"),
            "codex": ("mcp", "remove", onboarding.SERVER_NAME),
        }
        actual = {
            t.client_id: t.cli_remove_argv(onboarding.SERVER_NAME)
            for t in onboarding.TARGETS
            if t.cli_remove_argv is not None
        }
        assert actual == expected

    def test_cli_add_and_remove_share_subcommand_prefix(self) -> None:
        """Every target with add+remove CLIs must share its leading subcommand (#1114)."""
        for target in onboarding.TARGETS:
            if target.cli_argv is None or target.cli_remove_argv is None:
                continue
            add_argv = target.cli_argv(onboarding.SERVER_NAME, _URL, _TOKEN, False)
            remove_argv = target.cli_remove_argv(onboarding.SERVER_NAME)
            assert add_argv[0] == remove_argv[0], (
                f"{target.client_id}: add starts with {add_argv[0]!r}, "
                f"remove starts with {remove_argv[0]!r}"
            )

    def test_claude_code_update_runs_mcp_remove_with_mcp_prefix(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Updating an existing Claude Code entry invokes `claude mcp remove ...` (#1114)."""
        monkeypatch.setattr(onboarding.shutil, "which", lambda _cmd: "/usr/local/bin/claude")
        calls: list[list[str]] = []

        def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            calls.append(list(args))
            if len(calls) == 1:
                return subprocess.CompletedProcess(
                    args, 1, stdout="", stderr="MCP server already exists"
                )
            return subprocess.CompletedProcess(args, 0, stdout="ok", stderr="")

        monkeypatch.setattr(onboarding.subprocess, "run", fake_run)

        result = onboarding.install_to_client("claude_code", url=_URL, token=_TOKEN)

        assert result.success is True
        assert len(calls) == 3
        assert calls[1] == [
            "/usr/local/bin/claude",
            "mcp",
            "remove",
            onboarding.SERVER_NAME,
            "--scope",
            "user",
        ]
