"""What happens when the incremental manifest itself is broken.

The manifest is a cache of file fingerprints that decides which files get
re-parsed. It is written by us, but read on the next process start from a file
that an interrupted run, a full disk or a hand edit can leave in any state. Two
properties matter and neither had a test:

  - A manifest that cannot be understood must cost a rebuild, never a failed
    index and never a silent "incremental" claim over files that were skipped.
  - A manifest that cannot be written must fail the index visibly, and must not
    leave a half-written temp file next to the database.

Every case here damages the manifest *after* a successful index and then starts
a fresh runtime, which is the only way the damage is really read: a runtime
that registered the repository keeps the stamps it already loaded.

The distinction is observable: a rejected manifest leaves no stamps, so the run
reports no "incremental:" line at all and rewrites the sidecar from scratch,
while a partially valid one keeps the entries it could read and reports the
real changed count.
"""

import json
import os

import pytest

from astra.runtime.orchestrator import RuntimeOrchestrator
from astra.storage.backend import StorageProvider

FILES = {
    "a.py": "VALUE = 1\n",
    "b.py": "def helper():\n    return 2\n",
}


def _indexed_files(db_path: str) -> set[str]:
    """The file names the graph actually describes, read back from storage."""
    storage = StorageProvider(backend="duckdb", db_path=db_path).create()
    storage.connect()
    try:
        return {node.name for node in storage.get_all_nodes() if "file_path" in getattr(node, "metadata", {})}
    finally:
        storage.close()


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    for name, text in FILES.items():
        (root / name).write_text(text, encoding="utf-8")
    return root


def _runtime(tmp_path) -> RuntimeOrchestrator:
    return RuntimeOrchestrator(metadata_db_path=str(tmp_path / "state" / "runtime.db"))


def _sidecar(record_path: str) -> str:
    return f"{record_path}.manifest.json"


def _incremental_lines(record) -> list[str]:
    return [warning for warning in record.warnings if warning.startswith("incremental:")]


def _indexed_once(repo, tmp_path):
    """Index the repo the first time and return the db path and its sidecar."""
    runtime = _runtime(tmp_path)
    runtime.register_repo(str(repo))
    result = runtime.index_repo(str(repo))
    assert result.status.value == "active", result.error
    return result.db_path, _sidecar(result.db_path)


def _rewrite_sidecar(path: str, mutate) -> None:
    with open(path, encoding="utf-8") as stream:
        payload = json.load(stream)
    mutate(payload)
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(payload, stream)


@pytest.fixture
def prepared(repo, tmp_path):
    """A repo with a healthy manifest, ready to be damaged and re-read."""
    return repo, tmp_path, *_indexed_once(repo, tmp_path)


def test_a_healthy_manifest_skips_every_unchanged_file(prepared):
    """The baseline: without it, "1 of 2 changed" could pass for any reason."""
    repo, tmp_path, _db_path, _path = prepared
    runtime = _runtime(tmp_path)
    runtime.register_repo(str(repo))

    result = runtime.index_repo(str(repo))

    assert result.status.value == "active", result.error
    assert _incremental_lines(result) == ["incremental: 0 of 2 files changed"]


def test_manifest_with_unknown_version_rebuilds_everything(prepared):
    repo, tmp_path, db_path, path = prepared
    _rewrite_sidecar(path, lambda payload: payload.update(version=2))

    runtime = _runtime(tmp_path)
    runtime.register_repo(str(repo))
    result = runtime.index_repo(str(repo))

    assert result.status.value == "active", result.error
    assert _incremental_lines(result) == [], "a manifest it cannot read must not be reported as an incremental base"
    assert _indexed_files(db_path) >= {"a.py", "b.py"}
    with open(path, encoding="utf-8") as stream:
        repaired = json.load(stream)
    assert repaired["version"] == 1, "the unusable sidecar should have been replaced, not left in place"
    assert len(repaired["files"]) == 2


def test_manifest_that_is_not_json_rebuilds_instead_of_failing(prepared):
    repo, tmp_path, db_path, path = prepared
    with open(path, "w", encoding="utf-8") as stream:
        stream.write('{"version": 1, "files": {"a.py": ')

    runtime = _runtime(tmp_path)
    runtime.register_repo(str(repo))
    result = runtime.index_repo(str(repo))

    assert result.status.value == "active", result.error
    assert result.error is None
    assert _incremental_lines(result) == []
    assert _indexed_files(db_path) >= {"a.py", "b.py"}
    with open(path, encoding="utf-8") as stream:
        assert json.load(stream)["version"] == 1


def test_one_unreadable_entry_does_not_throw_away_the_others(prepared):
    repo, tmp_path, _db_path, path = prepared

    def break_one_entry(payload):
        payload["files"][str(repo / "b.py")] = "not-an-object"

    _rewrite_sidecar(path, break_one_entry)

    runtime = _runtime(tmp_path)
    runtime.register_repo(str(repo))
    result = runtime.index_repo(str(repo))

    assert result.status.value == "active", result.error
    assert _incremental_lines(result) == ["incremental: 1 of 2 files changed"], (
        "the valid entry for a.py must still let it be skipped, and the broken one must be re-parsed"
    )


def test_an_entry_missing_its_hash_is_reparsed(prepared):
    repo, tmp_path, _db_path, path = prepared

    def drop_the_hash(payload):
        entry = payload["files"][str(repo / "b.py")]
        del entry["sha256"]

    _rewrite_sidecar(path, drop_the_hash)

    runtime = _runtime(tmp_path)
    runtime.register_repo(str(repo))
    result = runtime.index_repo(str(repo))

    assert result.status.value == "active", result.error
    assert _incremental_lines(result) == ["incremental: 1 of 2 files changed"], (
        "an entry without a content hash cannot prove the file is unchanged"
    )


def test_a_manifest_that_cannot_be_read_or_replaced_fails_loudly(repo, tmp_path):
    """A directory where the sidecar should be: unreadable, and unwritable.

    The index must report the failure rather than claiming a persisted
    fingerprint set, and the temp file the writer made first must be gone.
    """
    runtime = _runtime(tmp_path)
    record = runtime.register_repo(str(repo))
    path = _sidecar(record.db_path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    os.makedirs(path)  # a directory in the sidecar's place

    result = runtime.index_repo(str(repo))

    assert result.status.value == "failed", "a manifest that cannot be written must not be reported as indexed"
    assert result.error, "the failure needs a reason"
    leftovers = [name for name in os.listdir(os.path.dirname(path)) if name.startswith(".astra-manifest-")]
    assert leftovers == [], f"the writer left temp files behind: {leftovers}"


def test_removing_a_repo_survives_a_registry_that_cannot_delete(prepared):
    """The in-memory record is gone either way; a failed registry delete is noise."""
    repo, tmp_path, _db_path, _path = prepared
    runtime = _runtime(tmp_path)
    runtime.register_repo(str(repo))
    runtime.index_repo(str(repo))

    class ExplodingRegistry:
        def delete(self, _key):
            raise RuntimeError("database is locked")

        def upsert(self, _record):
            return None

        def load(self):
            return []

    runtime._registry = ExplodingRegistry()

    assert runtime.remove_repo(str(repo)) is True
    assert runtime.get_repo(str(repo)) is None
    assert _file_stamps_of(runtime) == {}


def _file_stamps_of(runtime) -> dict:
    return dict(runtime._file_stamps)
