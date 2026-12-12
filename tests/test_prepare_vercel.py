"""The hosted staging tree must describe what is actually pinned.

`scripts/prepare_vercel.py` used to carry its own copy of the runtime pins, and
that copy drifted: on 2026-12-11 requirements.txt had fastapi 0.165.1,
opentelemetry-api 1.45.3, uvicorn 0.55.0 and tree-sitter-language-pack 1.28.1
while the staged file still said 0.165.0 / 1.45.2 / 0.54.0 / 1.27.4. Nothing
failed, because the staging path is only used by hand. These tests close that
hole: the hosted list is derived, and it is checked against the source of truth.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import prepare_vercel  # noqa: E402


def _pins(text: str) -> dict[str, str]:
    pins = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, _, version = line.partition("==")
        pins[name] = version
    return pins


def test_hosted_pins_match_the_repository_pins():
    hosted = _pins(prepare_vercel.serverless_requirements())
    source = _pins((ROOT / "requirements.txt").read_text(encoding="utf-8"))
    assert hosted == {name: version for name, version in source.items() if name != "duckdb"}


def test_duckdb_is_the_only_omission():
    text = prepare_vercel.serverless_requirements()
    assert "duckdb" not in text
    assert prepare_vercel.HOSTED_OMISSIONS == ("duckdb==",)


def test_every_pinned_name_survives_the_filter():
    source = _pins((ROOT / "requirements.txt").read_text(encoding="utf-8"))
    hosted = _pins(prepare_vercel.serverless_requirements())
    assert set(hosted) == set(source) - {"duckdb"}
    assert len(hosted) >= 8


def test_staging_writes_the_derived_requirements(tmp_path):
    stats = prepare_vercel.prepare(tmp_path / "stage")
    assert stats["files"] > 10
    written = (tmp_path / "stage" / "requirements.txt").read_text(encoding="utf-8")
    assert written == prepare_vercel.serverless_requirements()
    # The static shell must ship: vercel.json rewrites `/` to it.
    assert (tmp_path / "stage" / "dashboard_real.html").is_file()
    assert (tmp_path / "stage" / "vercel.json").is_file()


def test_the_staged_tree_is_the_commit_byte_for_byte(tmp_path):
    """The snapshot records sizes, so CRLF output would break every cold start.

    `git archive` stores what the repository stores (LF, per `.gitattributes`);
    copying the working copy does not. This compares a staged file with the blob
    git would hand a CI runner.
    """
    relative = "astra/runtime/orchestrator.py"
    staged = tmp_path / "stage"
    prepare_vercel.prepare(staged)
    blob = subprocess.run(
        ["git", "cat-file", "blob", f"HEAD:{relative}"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout
    assert (staged / relative).read_bytes() == blob
    assert b"\r\n" not in blob


def test_the_staged_tree_has_no_working_copy_litter(tmp_path):
    stage = tmp_path / "stage"
    prepare_vercel.prepare(stage)
    assert not (stage / "pyproject.toml").exists(), "Vercel installs from it with uv"
    assert not (stage / ".vercelignore").exists()
    assert not any((stage / name).exists() for name in (".venv", "web/node_modules", "web/dist"))


def test_the_staged_file_set_is_the_commit_minus_the_two_documented_drops(tmp_path):
    """The graph snapshot is built from this stage, so a file may not go missing.

    `SKIP_PREFIXES = ("coverage",)` dropped `coverage.py` from the deployed tree
    while the commit still contained it, and the snapshot was refused on every
    cold instance because 333 staged files can never fingerprint like 334.
    """
    stage = tmp_path / "stage"
    prepare_vercel.prepare(stage)
    tracked = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    staged = {path.relative_to(stage).as_posix() for path in stage.rglob("*") if path.is_file()}
    # Generated for the host, not tracked: `/docs` and `/openapi.json` are written
    # by the staging step so the first cold visitor does not pay the import.
    generated = {"api_docs.html", "openapi.json"}
    expected = (set(tracked) - {"pyproject.toml", ".vercelignore"}) | generated
    assert staged == expected, {
        "missing": sorted(expected - staged)[:8],
        "unexpected": sorted(staged - expected)[:8],
    }


def test_the_script_is_importable_without_running_anything():
    result = subprocess.run(
        [sys.executable, "-c", "import prepare_vercel; print(prepare_vercel.ROOT.name)"],
        cwd=ROOT / "scripts",
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "SL-AstraCore"
