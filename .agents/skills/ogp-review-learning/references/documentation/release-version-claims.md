+++
id = "release-version-claims"
title = "Keep hand-written release claims on the shipped version"
topic = "documentation"
roles = ["senior","author"]
paths = ["docs/**","README.md","AGENTS.md","CLAUDE.md","pyproject.toml","scripts/prepare_version_sync.py"]
trigger = "Release-close version sync or shipped-version status claim"
source = "PR #1339, https://github.com/cofade/open-garden-planner/pull/1339"
related = "tests/unit/test_docs_truth.py"
+++

## Mechanism

`scripts/prepare_version_sync.py` updates only `pyproject.toml`, `src/open_garden_planner/__init__.py`, `uv.lock`, `pylock.toml` and `README.md`; hand-written release claims in `docs/wiki/Home.md`, `docs/wiki/Roadmap.md`, `AGENTS.md`, `CLAUDE.md` and ADRs are edited manually and can go stale. `scripts/sync_wiki.py --check` validates structure, links and inclusions, not the version text.

## Check

After a release sync, assert that `docs/wiki/Home.md`'s Latest release line and `docs/wiki/Roadmap.md`'s Current release line name the `pyproject.toml` project version, and compare every changed version, date and release-workflow claim with the tag, release assets and workflow run. Probe the guard with a fresh wrong version string in `docs/wiki/Home.md`.

## Expected

Every hand-written release claim equals the shipped tag and version; a stale version string fails an automated test instead of passing the documentation checks.
