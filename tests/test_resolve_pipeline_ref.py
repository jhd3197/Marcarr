"""pipeline_ref must default to the reusable workflow SHA and reject drift."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "standalone" / "resolve-pipeline-ref.sh"
SHA = "94527d5cb1b29d4d91a567bcd355a5e8f4a516c2"
OTHER = "06fc6a2c00000000000000000000000000000000"


def _run(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    if sys.platform == "win32":
        pytest.skip("pipeline bash scripts are run on Linux and macOS runners")

    full = os.environ.copy()
    full.update(env)
    return subprocess.run(
        ["bash", str(SCRIPT)],
        check=False,
        text=True,
        capture_output=True,
        env=full,
    )


def test_defaults_to_job_workflow_sha() -> None:
    result = _run({"PIPELINE_REF": "", "JOB_WORKFLOW_SHA": SHA})
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == SHA


def test_explicit_matching_sha_is_ok() -> None:
    result = _run({"PIPELINE_REF": SHA, "JOB_WORKFLOW_SHA": SHA})
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == SHA


def test_short_sha_prefix_matches() -> None:
    result = _run({"PIPELINE_REF": SHA[:12], "JOB_WORKFLOW_SHA": SHA})
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().startswith(SHA[:12])


def test_mismatch_fails_without_override() -> None:
    result = _run({"PIPELINE_REF": OTHER, "JOB_WORKFLOW_SHA": SHA, "ALLOW_OVERRIDE": "false"})
    assert result.returncode != 0
    assert "does not match" in result.stderr


def test_mismatch_allowed_with_override() -> None:
    result = _run({"PIPELINE_REF": OTHER, "JOB_WORKFLOW_SHA": SHA, "ALLOW_OVERRIDE": "true"})
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == OTHER
    assert "allow_pipeline_ref_override" in result.stderr


def test_empty_without_sha_fails() -> None:
    result = _run({"PIPELINE_REF": "", "JOB_WORKFLOW_SHA": "", "WORKFLOW_SHA": "", "CALLER_SHA": ""})
    assert result.returncode != 0
    assert "pipeline_ref is empty" in result.stderr


def test_callers_workflow_sha_is_ignored() -> None:
    # github.workflow_sha is the caller's workflow commit (e.g. a FansCut SHA),
    # not a Marcarr commit, so it must never become the tools ref.
    result = _run({
        "PIPELINE_REF": "",
        "JOB_WORKFLOW_SHA": "",
        "WORKFLOW_SHA": OTHER,
        "CALLER_REPO": "jhd3197/fanscut",
        "CALLER_SHA": OTHER,
    })
    assert result.returncode != 0
    assert OTHER not in result.stdout


def test_marcarr_caller_falls_back_to_its_sha() -> None:
    result = _run({
        "PIPELINE_REF": "",
        "JOB_WORKFLOW_SHA": "",
        "WORKFLOW_SHA": "",
        "CALLER_REPO": "jhd3197/marcarr",
        "CALLER_SHA": SHA,
    })
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == SHA


def test_empty_extras_are_not_turned_into_all() -> None:
    if sys.platform == "win32":
        pytest.skip("pipeline bash scripts are run on Linux and macOS runners")

    """${EXTRAS-all} keeps an explicit empty value; ${EXTRAS:-all} would not."""
    script = r"""
    unset EXTRAS
    unset_default=${EXTRAS-all}
    unset_colon=${EXTRAS:-all}
    EXTRAS=""
    empty_default=${EXTRAS-all}
    empty_colon=${EXTRAS:-all}
    EXTRAS=all
    set_default=${EXTRAS-all}
    printf "%s %s %s %s %s\n" "$unset_default" "$unset_colon" "$empty_default" "$empty_colon" "$set_default"
    """
    result = subprocess.run(["bash", "-c", script], check=True, text=True, capture_output=True)
    assert result.stdout.strip() == "all all  all all"


def test_select_platforms_all_and_subset() -> None:
    script = Path(__file__).resolve().parents[1] / "scripts" / "standalone" / "select-platforms.py"
    import json
    all_legs = json.loads(subprocess.check_output(["python3", str(script), "all"], text=True))
    assert [leg["platform"] for leg in all_legs] == [
        "linux-x64", "linux-arm64", "linux-musl-x64", "linux-musl-arm64", "osx-arm64", "osx-x64",
    ]
    subset = json.loads(subprocess.check_output(
        ["python3", str(script), "linux-x64, linux-musl-x64, osx-arm64"], text=True
    ))
    assert [leg["platform"] for leg in subset] == ["linux-x64", "linux-musl-x64", "osx-arm64"]
    empty = json.loads(subprocess.check_output(["python3", str(script), ""], text=True))
    assert len(empty) == 6
