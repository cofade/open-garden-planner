"""Dependency governance gates: locked scan, monthly fallback, caps, SBOM release wiring."""

import re
import tomllib
from pathlib import Path

import pytest
from packaging.requirements import Requirement

pytestmark = pytest.mark.guard

ROOT = Path(__file__).resolve().parents[2]
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
CI = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
RELEASE = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
REVIEW = (ROOT / ".github/workflows/dependency-review.yml").read_text(encoding="utf-8")


def _requirement(name: str) -> Requirement:
    for raw in PYPROJECT["project"]["dependencies"]:
        requirement = Requirement(raw)
        if requirement.name.lower() == name.lower():
            return requirement
    raise AssertionError(f"{name} is not a runtime dependency")


def _job_block(name: str) -> str:
    """The body of one ``ci.yml`` job, bounded by the next job key."""
    match = re.search(
        rf"^  {re.escape(name)}:\n(?P<body>.*?)(?=^  [\w-]+:\n|\Z)", CI, re.MULTILINE | re.DOTALL
    )
    assert match, f"ci.yml no longer defines a {name!r} job"
    return match.group("body")


#: The advisories CI's pip-audit step may waive, each justified in §11.2.
#: CVE-2026-137940 (GHSA-rr9w-vmjp-9cg9) is a temporary waiver: OGP never calls
#: PIL.ImageMath, and Pillow 13.0.0 is the latest PyPI release and last affected
#: version (upstream fix merged 2026-11-27, unreleased). When Pillow 13.0.1+ is
#: released, upgrade it and remove the waiver in the same change; a waiver that
#: matches nothing in the lock would hide a widened advisory unreviewed. (The
#: former setuptools waiver PYSEC-2026-3447 ended on 2026-10-24 with 84.1.0,
#: #571/#572.)
WAIVERS: tuple[str, ...] = ("CVE-2026-137940",)


def test_ci_audits_the_locked_closure_on_every_shipped_platform() -> None:
    # the WHOLE command line, so no abbreviated waiver (argparse takes `--ignore`), no
    # `|| true` and no other flag can be added without changing this test
    audit_lines = [line.strip() for line in CI.splitlines()
                   if line.strip().startswith("pip-audit")]
    expected = " ".join(["pip-audit -r locked-requirements.txt --progress-spinner off",
                         *(f"--ignore-vuln {waiver}" for waiver in WAIVERS)])
    assert audit_lines == [expected], (
        "a pip-audit waiver is named in WAIVERS AND justified in §11.2, never added silently"
    )
    assert "uv export --locked --all-extras --group build" in CI, (
        "the audit must run against the committed lock export, not installed state"
    )
    dependencies_job = _job_block("dependencies")
    assert "pip-audit" in dependencies_job, (
        "the audit belongs in the two-OS matrix job: pip-audit evaluates markers for the "
        "running platform, so a Linux-only scan never sees the Windows-only runtime "
        "dependency (pywin32)"
    )
    assert "os: [ubuntu-24.04, windows-latest]" in dependencies_job
    assert "shell: bash" in dependencies_job, (
        "the Windows runner needs bash so the export redirection stays UTF-8"
    )
    docs = (ROOT / "docs/11-risks-and-technical-debt/README.md").read_text(encoding="utf-8")
    for waiver in WAIVERS:
        assert waiver in docs, f"the waiver {waiver} must be justified in the risk register"


def test_pip_audit_is_part_of_the_locked_dev_environment() -> None:
    dev = PYPROJECT["project"]["optional-dependencies"]["dev"]
    assert any(Requirement(raw).name.lower() == "pip-audit" for raw in dev)


def test_the_qt_pair_moves_as_one_and_mcp_stays_on_v1() -> None:
    """The two Qt pins that remain since Phase 17 L1.10 (the Qt 3D wheel pair left with
    the old view; tests/unit/test_qt_runtime_pins.py holds the rest of the rule)."""
    qt = {name: _requirement(name) for name in ("PyQt6", "PyQt6-Qt6")}
    versions = {str(r.specifier) for r in qt.values()}
    assert len(versions) == 1 and versions.pop().startswith("==6.12.0"), (
        "PyQt6 and PyQt6-Qt6 must pin the SAME micro (#277)"
    )
    # Since Qt 6.12 WebEngine moves WITH the pair: the 6.10 wheel next to Qt 6.12
    # failed to import ("procedure not found", Phase 17 L7, ADR-048 addendum). Its
    # 6.12-era release is numbered 6.140; the cap keeps a 6.141 out until it is tried.
    webengine = _requirement("PyQt6-WebEngine")
    assert ">=6.140.0" in str(webengine.specifier) and "<6.141" in str(webengine.specifier)
    mcp = _requirement("mcp")
    # Floor raised to 1.24 for fastmcp-slim 3.4.x (Garden Assistant, ADR-092);
    # stays <2.0 because mcp v2 renames FastMCP -> MCPServer.
    assert "<2.0" in str(mcp.specifier) and ">=1.24" in str(mcp.specifier)


def test_release_publishes_and_attests_the_inventory() -> None:
    assert "dist/ogp-sbom.cdx.json" in RELEASE
    assert "dist/THIRD_PARTY_NOTICES.md" in RELEASE
    subject_block = RELEASE.split("subject-path:", 1)[1]
    assert "ogp-sbom.cdx.json" in subject_block and "THIRD_PARTY_NOTICES.md" in subject_block, (
        "provenance must cover the inventory the release publishes"
    )
    assert "dist/build-evidence.json" in RELEASE


def test_the_monthly_review_never_writes_without_review() -> None:
    assert "schedule:" in REVIEW and "workflow_dispatch:" in REVIEW
    assert "uv lock --upgrade --dry-run" in REVIEW, (
        "--dry-run is the mechanical guarantee that the schedule cannot write the lock"
    )
    assert "if ! uv lock --upgrade --dry-run" in REVIEW, (
        "a failed dry run must fail the workflow; a silent 'up to date' is a lying gate"
    )
    assert "uv lock --upgrade --dry-run > upgrade.txt 2>&1 || true" not in REVIEW, (
        "uv's exit code must never be discarded (the grep's own '|| true' is fine: "
        "no matches is not an error)"
    )
    assert "grep -q '^Resolved '" in REVIEW, (
        "an unrecognized uv output shape must fail loudly, not report 'no updates'"
    )
    assert "grep -E '^(Update|Add|Remove|Lockfile changes detected)'" in REVIEW, (
        "all of uv's change shapes must count as changes; only their absence means the "
        "lock is current"
    )
    assert "git diff --exit-code -- uv.lock" in REVIEW, (
        "the workflow must verify the dry run really wrote nothing"
    )
    for forbidden in ("git push", "gh pr create", "gh pr merge", "--admin", "git commit"):
        assert forbidden not in REVIEW, f"the monthly review must not {forbidden!r}"
    assert "issues: write" in REVIEW


def test_dependency_update_runbook_is_documented() -> None:
    deployment = (ROOT / "docs/07-deployment-view/README.md").read_text(encoding="utf-8")
    assert "Dependency update" in deployment or "dependency update" in deployment
    assert "dependency-review.yml" in deployment
