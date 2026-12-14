"""Regression tests for the hardening changes made after the audit.

Each test here corresponds to a finding that used to be a real defect, so the
assertion is about the *behaviour* that was missing rather than about the
implementation that happens to exist today.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import dashboard_app as da
from astra.agent.apply import ApplyError, apply_edit
from astra.agent.loop import ProposedEdit, syntax_error
from astra.context.embeddings import HashingEmbedder
from astra.parser.registry import get_parser_registry
from astra.runtime.journal import ExecutionJournal
from astra.runtime.models import RepoRecord, RepoStatus
from astra.runtime.repo_registry import RepoRegistry


# ── language-aware review ──────────────────────────────────────────────────


def test_a_broken_python_edit_is_refused():
    assert syntax_error("m.py", "def broken(:\n") is not None
    assert syntax_error("m.py", "def ok():\n    return 1\n") is None


def test_markdown_has_no_grammar_to_violate():
    assert syntax_error("notes.md", "# any text\n\n- list\n") is None


def test_an_unknown_extension_is_reported_as_unknown_not_invalid():
    """None means "no grammar", not "proven valid"; callers must not confuse them."""
    assert syntax_error("data.zzz", "!!! not code !!!") is None


def test_a_c_header_is_reviewed_as_cpp_first():
    """A .h file may be C or C++; the C++ grammar is tried before the C one."""
    assert get_parser_registry().language_for_path("header.h") == "cpp"


def test_the_registry_lists_its_adapters():
    registry = get_parser_registry()
    assert "python" in registry.supported_languages()
    assert ".py" in registry.supported_extensions()


# ── version ────────────────────────────────────────────────────────────────


def test_the_package_version_has_one_source_of_truth():
    import tomllib

    import astra

    assert astra.__version__.count(".") == 2
    project = tomllib.loads((Path(__file__).resolve().parent.parent / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]
    assert "version" not in project, "the version must not be duplicated"
    assert project["dynamic"] == ["version"]


def test_the_dashboard_package_declares_the_same_version():
    """`web/package.json` repeats the version; the repetition must be checked.

    Nothing reads the npm version at runtime, so drift between it and
    ``astra.__version__`` would never be noticed by a user or by any other test.
    """
    import json

    import astra

    root = Path(__file__).resolve().parent.parent
    package = json.loads((root / "web" / "package.json").read_text(encoding="utf-8"))
    assert package["version"] == astra.__version__


def test_the_distribution_name_is_the_free_one_on_pypi():
    """`astra` and `astra-core` are owned on PyPI; publishing needs our own name.

    The import package stays `astra`; only the distribution name changes. Pinning
    it here keeps the pending trusted publisher and the built metadata aligned.
    """
    import tomllib

    project = tomllib.loads((Path(__file__).resolve().parent.parent / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]
    assert project["name"] == "sl-astracore"


# ── durable apply ──────────────────────────────────────────────────────────


def test_apply_writes_a_recovery_copy_that_outlives_the_call(tmp_path):
    target = tmp_path / "billing.py"
    original = "def charge(amount):\n    return amount - 1\n"
    target.write_text(original, encoding="utf-8")

    apply_edit(
        ProposedEdit(path="billing.py", old_text="return amount - 1", new_text="return amount"),
        str(tmp_path),
    )

    backups = list((tmp_path / ".astra" / "backups").glob("*/billing.py"))
    assert len(backups) == 1, [str(p) for p in backups]
    assert backups[0].read_text(encoding="utf-8") == original
    assert "return amount\n" in target.read_text(encoding="utf-8")


def test_apply_refuses_a_file_that_changed_after_review(tmp_path):
    target = tmp_path / "billing.py"
    target.write_text("return amount - 1\n", encoding="utf-8")
    edit = ProposedEdit(path="billing.py", old_text="amount - 1", new_text="amount")

    with pytest.raises(ApplyError, match="changed since it was reviewed"):
        apply_edit(edit, str(tmp_path), expected_fingerprint="stale")
    assert target.read_text(encoding="utf-8") == "return amount - 1\n"


def test_apply_refuses_an_ambiguous_anchor_without_writing(tmp_path):
    target = tmp_path / "billing.py"
    body = "x = 1\nx = 1\n"
    target.write_text(body, encoding="utf-8")

    with pytest.raises(ApplyError, match="appears 2 times"):
        apply_edit(ProposedEdit(path="billing.py", old_text="x = 1", new_text="x = 2"), str(tmp_path))
    assert target.read_text(encoding="utf-8") == body


def test_only_the_most_recent_backups_are_kept(tmp_path):
    target = tmp_path / "counter.py"
    target.write_text("value = 0\n", encoding="utf-8")
    for step in range(1, 24):
        target.write_text(f"value = {step}\n", encoding="utf-8")
        apply_edit(ProposedEdit(path="counter.py", old_text=f"value = {step}", new_text="value = 0"), str(tmp_path))
    runs = [entry for entry in (tmp_path / ".astra" / "backups").iterdir() if entry.is_dir()]
    assert len(runs) <= 20


# ── patch endpoints ────────────────────────────────────────────────────────


@pytest.fixture
def endpoint_repo(tmp_path):
    (tmp_path / "billing.py").write_text("def charge(amount):\n    return amount - 1\n", encoding="utf-8")
    da._orchestrator.register_repo(str(tmp_path))
    return tmp_path


def test_patch_apply_writes_through_the_safe_path(auth_client, endpoint_repo):
    response = auth_client.post(
        "/api/patch/apply",
        json={
            "path": str(endpoint_repo),
            "file_path": "billing.py",
            "old_text": "return amount - 1",
            "new_text": "return amount",
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "applied"
    assert "return amount\n" in (endpoint_repo / "billing.py").read_text(encoding="utf-8")
    assert list((endpoint_repo / ".astra" / "backups").glob("*/billing.py"))


def test_patch_apply_refuses_an_empty_anchor(auth_client, endpoint_repo):
    before = (endpoint_repo / "billing.py").read_text(encoding="utf-8")
    response = auth_client.post(
        "/api/patch/apply",
        json={
            "path": str(endpoint_repo),
            "file_path": "billing.py",
            "old_text": "",
            "new_text": "everything",
        },
    )
    assert response.status_code == 409
    assert "empty old_text" in response.json()["detail"]
    assert (endpoint_repo / "billing.py").read_text(encoding="utf-8") == before


def test_patch_apply_refuses_an_ambiguous_anchor(auth_client, endpoint_repo):
    (endpoint_repo / "billing.py").write_text("x = 1\nx = 1\n", encoding="utf-8")
    response = auth_client.post(
        "/api/patch/apply",
        json={
            "path": str(endpoint_repo),
            "file_path": "billing.py",
            "old_text": "x = 1",
            "new_text": "x = 2",
        },
    )
    assert response.status_code == 409
    assert "include more surrounding context" in response.json()["detail"]


def test_patch_analyze_rejects_an_edit_that_would_not_parse(auth_client, endpoint_repo):
    response = auth_client.post(
        "/api/patch/analyze",
        json={
            "path": str(endpoint_repo),
            "file_path": "billing.py",
            "old_text": "return amount - 1",
            "new_text": "return amount -",
        },
    )
    assert response.status_code == 400
    assert "does not parse" in response.json()["detail"]


def test_patch_analyze_reports_a_language_aware_diff(auth_client, endpoint_repo):
    response = auth_client.post(
        "/api/patch/analyze",
        json={
            "path": str(endpoint_repo),
            "file_path": "billing.py",
            "old_text": "return amount - 1",
            "new_text": "return amount",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "analyzed"
    assert body["mode"] in ("ast", "line", "symbols")
    assert body["risk_level"] in ("low", "medium", "high")
    assert body["ast_diff"]["removed_lines"] == 1


# ── public surface and response hardening ──────────────────────────────────


def test_security_headers_are_attached_to_api_responses(auth_client):
    headers = auth_client.get("/api/health").headers
    assert "default-src 'self'" in headers["content-security-policy"]
    assert headers["x-frame-options"] == "DENY"
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"]
    assert headers["cross-origin-opener-policy"]


def test_the_dashboard_does_not_fetch_fonts_from_a_third_party(auth_client):
    html = auth_client.get("/").text
    assert "fonts.googleapis.com" not in html
    assert "fonts.gstatic.com" not in html


def test_the_api_docs_state_which_half_needs_a_token(auth_client):
    from fastapi.testclient import TestClient

    docs = auth_client.get("/docs")
    assert docs.status_code == 200
    assert "/api/patch/apply" in docs.text
    assert "<html" in docs.text.lower()
    # The page states the model: GET is public, writes carry the token.
    assert "is public" in docs.text
    assert "Bearer" in docs.text

    # The schema describes the API but carries no data, so it is public too.
    plain = TestClient(da.app, raise_server_exceptions=False)
    schema = plain.get("/openapi.json")
    assert schema.status_code == 200
    assert schema.json()["info"]["title"] == "SL-AstraCore"


def test_status_reports_the_live_parser_registry(auth_client):
    body = auth_client.get("/api/status").json()
    parsers = body["parsers"]
    assert "python" in parsers["languages"]
    assert ".h" in parsers["extensions"]
    # The list comes from the registry, not a constant in the template.
    assert len(parsers["languages"]) == len(set(parsers["languages"]))


def test_context_reports_its_own_token_estimate_and_the_budget_separately(auth_client, endpoint_repo):
    response = auth_client.get(
        "/api/context",
        params={"path": str(endpoint_repo), "query": "billing", "max_tokens": 8000},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["estimated_tokens"] == body["total_tokens"]
    assert body["token_budget"] == 8000
    assert body["truncated"] is False


# ── corrupt journal ────────────────────────────────────────────────────────


def test_a_corrupt_journal_line_does_not_hide_the_valid_ones(tmp_path):
    journal_path = tmp_path / "journal.jsonl"
    journal_path.write_text(
        json.dumps({"type": "A", "data": {}, "sequence": 1})
        + "\n"
        + '{"type": "B", "data": '
        + "\n"
        + json.dumps({"type": "C", "data": {}, "sequence": 3})
        + "\n",
        encoding="utf-8",
    )
    journal = ExecutionJournal(str(journal_path))

    assert [event["type"] for event in journal.read_events()] == ["A", "C"]
    assert journal.skipped_lines == 1


def test_a_json_value_that_is_not_an_object_is_skipped(tmp_path):
    journal_path = tmp_path / "journal.jsonl"
    journal_path.write_text(
        json.dumps({"type": "A", "data": {}, "sequence": 1}) + "\n" + "42\n" + '["not", "an", "object"]\n',
        encoding="utf-8",
    )
    journal = ExecutionJournal(str(journal_path))

    assert [event["type"] for event in journal.read_events()] == ["A"]
    assert journal.skipped_lines == 2


def test_repair_removes_corrupt_lines_and_keeps_the_rest(tmp_path):
    journal_path = tmp_path / "journal.jsonl"
    journal_path.write_text(
        json.dumps({"type": "A", "data": {}, "sequence": 1})
        + "\nnot json\n"
        + json.dumps({"type": "B", "data": {}, "sequence": 2})
        + "\n",
        encoding="utf-8",
    )
    journal = ExecutionJournal(str(journal_path))

    assert journal.repair() == 1
    assert journal.read_events() == [
        {"type": "A", "data": {}, "sequence": 1},
        {"type": "B", "data": {}, "sequence": 2},
    ]
    assert journal.repair() == 0


def test_a_repair_that_cannot_swap_the_file_keeps_the_original_and_no_temp(tmp_path, monkeypatch):
    """A failed repair must leave the journal exactly as it was, corrupt line and all."""
    from astra.runtime import journal as journal_module

    journal_path = tmp_path / "journal.jsonl"
    original = json.dumps({"type": "A", "data": {}, "sequence": 1}) + "\nbroken\n"
    journal_path.write_text(original, encoding="utf-8")
    journal = ExecutionJournal(str(journal_path))

    def fail_replace(_source, _destination):
        raise OSError("simulated journal swap failure")

    monkeypatch.setattr(journal_module.os, "replace", fail_replace)
    with pytest.raises(OSError, match="journal swap failure"):
        journal.repair()

    assert journal_path.read_text(encoding="utf-8") == original
    assert not list(tmp_path.glob(".astra-journal-*.tmp")), "a failed repair leaked its temporary file"


def test_a_journal_path_that_is_a_directory_is_empty_not_fatal(tmp_path):
    journal = ExecutionJournal(str(tmp_path))
    assert journal.read_events() == []


def test_new_events_continue_the_sequence_after_a_corrupt_line(tmp_path):
    journal_path = tmp_path / "journal.jsonl"
    journal_path.write_text(
        json.dumps({"type": "A", "data": {}, "sequence": 4}) + "\nbroken\n",
        encoding="utf-8",
    )
    journal = ExecutionJournal(str(journal_path))
    journal.log_event("B", {})
    events = journal.read_events()
    assert [event["sequence"] for event in events] == [4, 5]


# ── durable registry ───────────────────────────────────────────────────────


def _record(root: Path) -> RepoRecord:
    return RepoRecord(
        root_path=str(root),
        name=root.name,
        status=RepoStatus.ACTIVE,
        storage_backend="duckdb",
        db_path=str(root / ".astra" / "graph.duckdb"),
        file_count=3,
        node_count=10,
        edge_count=4,
        last_indexed="2026-01-01T00:00:00+00:00",
        warnings=["one warning"],
    )


def test_the_registry_round_trips_records(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    registry = RepoRegistry(str(tmp_path / "runtime.db"))
    registry.upsert(_record(root))

    loaded = RepoRegistry(str(tmp_path / "runtime.db")).load()
    assert len(loaded) == 1
    assert loaded[0].root_path == str(root)
    assert loaded[0].status == RepoStatus.ACTIVE
    assert loaded[0].file_count == 3
    assert loaded[0].warnings == ["one warning"]


def test_an_indexing_record_is_not_persisted(tmp_path):
    """A crashed index must not come back claiming to be in progress."""
    root = tmp_path / "repo"
    root.mkdir()
    registry = RepoRegistry(str(tmp_path / "runtime.db"))
    record = _record(root)
    record.status = RepoStatus.INDEXING
    registry.upsert(record)

    assert registry.load() == []


def test_an_unknown_status_falls_back_to_registered(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    registry = RepoRegistry(str(tmp_path / "runtime.db"))
    registry.upsert(_record(root))
    with registry._connect() as connection:
        connection.execute("UPDATE repos SET status = 'time-travelled'")
        connection.execute("UPDATE repos SET warnings = 'not json'")
    loaded = RepoRegistry(str(tmp_path / "runtime.db")).load()
    assert loaded[0].status == RepoStatus.REGISTERED
    assert loaded[0].warnings == []


def test_a_stored_indexing_status_comes_back_as_registered(tmp_path):
    """An older build could leave an INDEXING row behind; a fresh process must
    not report work in progress that no process is doing."""
    root = tmp_path / "repo"
    root.mkdir()
    registry = RepoRegistry(str(tmp_path / "runtime.db"))
    registry.upsert(_record(root))
    with registry._connect() as connection:
        connection.execute("UPDATE repos SET status = 'indexing'")

    loaded = RepoRegistry(str(tmp_path / "runtime.db")).load()
    assert loaded[0].status == RepoStatus.REGISTERED


def test_an_unreadable_registry_reports_nothing_instead_of_raising(tmp_path):
    """The registry is a convenience, not a requirement: a broken file must
    degrade to "no repositories known" so that indexing still starts."""
    db_path = tmp_path / "runtime.db"
    registry = RepoRegistry(str(db_path))
    for suffix in ("", "-wal", "-shm"):
        Path(f"{db_path}{suffix}").unlink(missing_ok=True)
    db_path.mkdir()

    assert registry.load() == []


def test_a_removed_record_is_deleted(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    registry = RepoRegistry(str(tmp_path / "runtime.db"))
    registry.upsert(_record(root))
    registry.delete(str(root))
    assert registry.load() == []
    assert registry.counts() == []


# ── local embeddings ───────────────────────────────────────────────────────


def test_embeddings_bridge_morphology_without_a_model():
    embedder = HashingEmbedder()
    related = embedder.similarity("authenticate the user", "authentication middleware")
    unrelated = embedder.similarity("authenticate the user", "render the billing table")
    assert related > unrelated
    assert related > 0.2


def test_embeddings_survive_a_typo():
    embedder = HashingEmbedder()
    assert embedder.similarity("authentication", "authetication") > 0.4


def test_an_empty_text_has_no_vector():
    assert HashingEmbedder().embed("") == {}
    assert HashingEmbedder().cosine({}, {1: 1.0}) == 0.0


def test_vectors_are_normalised():
    embedder = HashingEmbedder()
    vector = embedder.embed("resolve imports into edges")
    norm = sum(value * value for value in vector.values()) ** 0.5
    assert abs(norm - 1.0) < 1e-6
    assert all(0 <= index < embedder.dimensions for index in vector)
