"""Applying a reviewed edit, and refusing one that no longer holds.

test_agent_roundtrip.py walks this through the CLI, which runs in a
subprocess and so is invisible to coverage — the module measured 40% while
its only real use was tested. These call it directly, and the point of most
of them is the refusals: applying is the one part of the loop that writes.
"""

import os

import pytest

from astra.agent.apply import (
    ApplyError,
    apply_edit,
    apply_review,
    fingerprint_files,
)
from astra.agent.loop import EditReview, ProposedEdit


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "billing.py").write_text("def charge(amount):\n    return amount - 1\n", encoding="utf-8")
    (tmp_path / "tax.py").write_text("TAX = 0.2\n", encoding="utf-8")
    return tmp_path


def an_edit(path="billing.py", old="return amount - 1", new="return amount"):
    return ProposedEdit(path=path, old_text=old, new_text=new, reason="off by one")


# ── the happy path ─────────────────────────────────────────────────────────


def test_a_clean_review_writes_the_file(repo):
    edit = an_edit()
    applied = apply_review(EditReview(edits=(edit,), diffs=()), str(repo))

    assert applied == ["billing.py"]
    assert "return amount" in (repo / "billing.py").read_text(encoding="utf-8")


def test_two_edits_both_land(repo):
    edits = (
        an_edit(),
        ProposedEdit(path="tax.py", old_text="TAX = 0.2", new_text="TAX = 0.25"),
    )
    assert apply_review(EditReview(edits=edits), str(repo)) == ["billing.py", "tax.py"]
    assert "TAX = 0.25" in (repo / "tax.py").read_text(encoding="utf-8")


# ── the refusals ──────────────────────────────────────────────────────────


def test_a_dirty_review_is_not_applied_at_all(repo):
    before = (repo / "billing.py").read_text(encoding="utf-8")
    dirty = EditReview(edits=(an_edit(),), warnings=("the edit was not anchored",))

    with pytest.raises(ApplyError, match="not clean"):
        apply_review(dirty, str(repo))

    assert (repo / "billing.py").read_text(encoding="utf-8") == before


def test_an_edit_whose_anchor_is_gone_is_refused(repo):
    with pytest.raises(ApplyError, match="changes nothing"):
        apply_edit(an_edit(old="def never_existed(): ..."), str(repo))


def test_applying_the_same_edit_twice_fails(repo):
    review = EditReview(edits=(an_edit(),))
    apply_review(review, str(repo))

    with pytest.raises(ApplyError):
        apply_review(review, str(repo))


def test_a_file_that_changed_since_the_review_is_refused(repo):
    """The anchor can still be present and the edit still be wrong."""
    edit = an_edit()
    fingerprints = fingerprint_files(EditReview(edits=(edit,)), str(repo))

    # Someone else edits the same line region after the review.
    (repo / "billing.py").write_text("def charge(amount, currency=None):\n    return amount - 1\n", encoding="utf-8")
    before = (repo / "billing.py").read_text(encoding="utf-8")

    with pytest.raises(ApplyError, match="changed since it was reviewed"):
        apply_edit(edit, str(repo), expected_fingerprint=fingerprints["billing.py"])

    assert (repo / "billing.py").read_text(encoding="utf-8") == before


def test_a_matching_fingerprint_is_accepted(repo):
    edit = an_edit()
    fingerprints = fingerprint_files(EditReview(edits=(edit,)), str(repo))
    apply_edit(edit, str(repo), expected_fingerprint=fingerprints["billing.py"])
    assert "return amount" in (repo / "billing.py").read_text(encoding="utf-8")


def test_an_edit_to_a_missing_file_is_refused(repo):
    with pytest.raises(ApplyError, match="could not be read"):
        apply_edit(ProposedEdit(path="nowhere.py", old_text="", new_text="x = 1\n"), str(repo))


def test_an_edit_that_changes_nothing_is_refused(repo):
    edit = ProposedEdit(path="billing.py", old_text="return amount - 1", new_text="return amount - 1")
    with pytest.raises(ApplyError, match="changes nothing"):
        apply_edit(edit, str(repo))


def test_an_edit_that_would_not_parse_is_refused(repo):
    edit = ProposedEdit(path="billing.py", old_text="return amount - 1", new_text="return amount -")
    with pytest.raises(ApplyError, match="does not parse"):
        apply_edit(edit, str(repo))
    assert "return amount - 1" in (repo / "billing.py").read_text(encoding="utf-8")


def test_a_review_refuses_a_path_outside_the_repository(repo):
    escape = ProposedEdit(path="../outside.py", old_text="x", new_text="y")
    with pytest.raises(ApplyError, match="unsafe repository path"):
        apply_review(EditReview(edits=(escape,)), str(repo))


def test_a_review_refuses_a_missing_target_before_any_write(repo):
    before = (repo / "billing.py").read_text(encoding="utf-8")
    edits = (an_edit(), ProposedEdit(path="gone.py", old_text="x", new_text="y"))
    with pytest.raises(ApplyError, match="could not be read"):
        apply_review(EditReview(edits=edits), str(repo))
    assert (repo / "billing.py").read_text(encoding="utf-8") == before


def test_a_durable_backup_outside_the_repository_is_refused(repo):
    from astra.agent.apply import _durable_backup

    outside = repo.parent / "outside-the-repo.py"
    outside.write_text("x = 1\n", encoding="utf-8")
    try:
        with pytest.raises(ApplyError, match="outside the repository"):
            _durable_backup(str(repo), outside, "x = 1\n", 0o644)
    finally:
        outside.unlink(missing_ok=True)


def test_it_stops_at_the_first_refusal(repo):
    """Two edits where the second is bad must not leave the first applied.

    Continuing would compound a state nobody reviewed, so the order matters:
    the good edit goes first only to prove the check runs before the write.
    """
    bad = ProposedEdit(path="billing.py", old_text="absent", new_text="replaced")
    with pytest.raises(ApplyError):
        apply_review(EditReview(edits=(bad, an_edit())), str(repo))

    assert "return amount - 1" in (repo / "billing.py").read_text(encoding="utf-8"), (
        "a write happened before the refusal"
    )


def test_a_review_with_no_edits_applies_nothing(repo):
    before = (repo / "billing.py").read_text(encoding="utf-8")
    assert apply_review(EditReview(), str(repo)) == []
    assert (repo / "billing.py").read_text(encoding="utf-8") == before


# ── fingerprints ───────────────────────────────────────────────────────────


def test_fingerprints_cover_the_edits_and_skip_unreadable_ones(repo):
    fingerprints = fingerprint_files(
        EditReview(edits=(an_edit(), ProposedEdit(path="gone.py", old_text="", new_text="x"))),
        str(repo),
    )
    assert "billing.py" in fingerprints
    assert "gone.py" not in fingerprints, "an unreadable file must not get a fingerprint"


def test_a_fingerprint_changes_when_the_file_does(repo):
    edit = an_edit()
    before = fingerprint_files(EditReview(edits=(edit,)), str(repo))["billing.py"]
    (repo / "billing.py").write_text("def charge(amount):\n    return 0\n", encoding="utf-8")
    after = fingerprint_files(EditReview(edits=(edit,)), str(repo))["billing.py"]

    assert before != after, "a fingerprint that ignores the content is useless"


def test_a_fingerprint_is_stable_across_reads(repo):
    edit = an_edit()
    first = fingerprint_files(EditReview(edits=(edit,)), str(repo))
    second = fingerprint_files(EditReview(edits=(edit,)), str(repo))
    assert first == second


def test_the_fingerprint_map_is_keyed_by_path(repo):
    """Applying one file's edit must not satisfy another file's check."""
    (repo / "refund.py").write_text("def refund(amount):\n    return -amount\n", encoding="utf-8")
    edit = an_edit()
    other = ProposedEdit(path="refund.py", old_text="return -amount", new_text="return 0")
    prints = fingerprint_files(EditReview(edits=(edit, other)), str(repo))

    assert set(prints) == {"billing.py", "refund.py"}
    assert prints["billing.py"] != prints["refund.py"]

    apply_edit(other, str(repo), expected_fingerprint=prints["refund.py"])
    assert "return 0" in (repo / "refund.py").read_text(encoding="utf-8")
    assert "return amount - 1" in (repo / "billing.py").read_text(encoding="utf-8"), (
        "applying refund.py also touched billing.py"
    )


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))


def test_apply_refuses_parent_directory_traversal(repo):
    outside = repo.parent / "outside.py"
    outside.write_text("SECRET = True\n", encoding="utf-8")
    before = outside.read_text(encoding="utf-8")

    with pytest.raises(ApplyError, match="unsafe repository path"):
        apply_edit(
            ProposedEdit(
                path="../outside.py",
                old_text="SECRET = True",
                new_text="SECRET = False",
            ),
            str(repo),
        )

    assert outside.read_text(encoding="utf-8") == before


def test_apply_review_rolls_back_earlier_files_when_a_later_replace_fails(repo, monkeypatch):
    from astra.agent import apply as apply_module

    before_billing = (repo / "billing.py").read_text(encoding="utf-8")
    before_tax = (repo / "tax.py").read_text(encoding="utf-8")
    edits = (
        an_edit(),
        ProposedEdit(path="tax.py", old_text="TAX = 0.2", new_text="TAX = 0.25"),
    )
    real_replace = os.replace
    failed = False

    def fail_second_stage(source, destination):
        nonlocal failed
        if (
            not failed
            and os.path.basename(source).startswith(".astra-stage-")
            and os.path.abspath(destination) == os.path.abspath(repo / "tax.py")
        ):
            failed = True
            raise OSError("simulated second-file replace failure")
        return real_replace(source, destination)

    monkeypatch.setattr(apply_module.os, "replace", fail_second_stage)

    with pytest.raises(ApplyError, match="earlier files were restored"):
        apply_review(EditReview(edits=edits), str(repo))

    assert failed is True
    assert (repo / "billing.py").read_text(encoding="utf-8") == before_billing
    assert (repo / "tax.py").read_text(encoding="utf-8") == before_tax
    assert not list(repo.glob(".astra-*.tmp"))


def test_apply_review_rejects_missing_fingerprint_before_any_write(repo):
    edit = an_edit()
    before = (repo / "billing.py").read_text(encoding="utf-8")

    with pytest.raises(ApplyError, match="missing its review fingerprint"):
        apply_review(EditReview(edits=(edit,)), str(repo), fingerprints={})

    assert (repo / "billing.py").read_text(encoding="utf-8") == before


def test_temp_file_is_cleaned_up_when_fsync_fails(repo, monkeypatch):
    from astra.agent import apply as apply_module

    def fail_fsync(_fd):
        raise OSError("simulated fsync failure")

    monkeypatch.setattr(apply_module.os, "fsync", fail_fsync)
    with pytest.raises(OSError, match="fsync failure"):
        apply_module._write_temp_file(repo / "billing.py", "new\n", 0o644, "stage")

    assert not list(repo.glob(".astra-*.tmp"))


def test_single_file_apply_is_unchanged_when_atomic_replace_fails(repo, monkeypatch):
    from astra.agent import apply as apply_module

    target = repo / "billing.py"
    before = target.read_text(encoding="utf-8")

    def fail_replace(_source, _destination):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(apply_module.os, "replace", fail_replace)
    with pytest.raises(ApplyError, match="could not be written"):
        apply_edit(an_edit(), str(repo))

    assert target.read_text(encoding="utf-8") == before
    assert not list(repo.glob(".astra-*.tmp"))


def test_apply_review_cleans_staged_files_when_backup_creation_fails(repo, monkeypatch):
    from astra.agent import apply as apply_module

    target = repo / "billing.py"
    before = target.read_text(encoding="utf-8")
    real_write_temp = apply_module._write_temp_file

    def fail_backup(target_path, content, mode, purpose):
        if purpose == "backup":
            raise OSError("simulated backup creation failure")
        return real_write_temp(target_path, content, mode, purpose)

    monkeypatch.setattr(apply_module, "_write_temp_file", fail_backup)
    with pytest.raises(ApplyError, match="could not stage"):
        apply_review(EditReview(edits=(an_edit(),)), str(repo))

    assert target.read_text(encoding="utf-8") == before
    assert not list(repo.glob(".astra-*.tmp"))


def test_apply_review_preserves_backup_when_rollback_itself_fails(repo, monkeypatch):
    from astra.agent import apply as apply_module

    billing = repo / "billing.py"
    tax = repo / "tax.py"
    edits = (
        an_edit(),
        ProposedEdit(path="tax.py", old_text="TAX = 0.2", new_text="TAX = 0.25"),
    )
    real_replace = os.replace

    def fail_second_replace_and_rollback(source, destination):
        source_name = os.path.basename(source)
        destination = os.path.abspath(destination)
        if source_name.startswith(".astra-stage-") and destination == os.path.abspath(tax):
            raise OSError("simulated second-file replace failure")
        if source_name.startswith(".astra-backup-") and destination == os.path.abspath(billing):
            raise OSError("simulated rollback failure")
        return real_replace(source, destination)

    monkeypatch.setattr(apply_module.os, "replace", fail_second_replace_and_rollback)
    with pytest.raises(ApplyError, match="rollback was incomplete"):
        apply_review(EditReview(edits=edits), str(repo))

    assert "return amount" in billing.read_text(encoding="utf-8")
    assert "TAX = 0.2" in tax.read_text(encoding="utf-8")
    backups = list(repo.glob(".astra-backup-*.tmp"))
    assert len(backups) == 1

    # Restore the deliberately preserved recovery copy after checking it.
    monkeypatch.setattr(apply_module.os, "replace", real_replace)
    real_replace(backups[0], billing)


def test_fingerprint_files_ignores_unsafe_paths(repo):
    from astra.agent.apply import fingerprint_files

    reviewed = EditReview(edits=(ProposedEdit(path="../outside.py", old_text="x = 1", new_text="x = 2"),))
    assert fingerprint_files(reviewed, str(repo)) == {}


def test_staged_files_never_gain_group_or_world_permissions(repo):
    if os.name == "nt":
        pytest.skip("Windows does not expose POSIX group/world permission bits")

    from astra.agent import apply as apply_module

    staged = apply_module._write_temp_file(
        repo / "billing.py",
        "staged = True\n",
        0o777,
        "stage",
    )
    try:
        mode = os.stat(staged).st_mode & 0o777
        assert mode & 0o077 == 0
        assert mode & 0o700 == 0o700
    finally:
        staged.unlink()


def test_a_backup_name_collision_is_retried_under_a_per_process_directory(repo, monkeypatch):
    from astra.agent import apply as apply_module

    real_open = os.open
    attempts = {"count": 0}

    def collide_once(path, flags, mode=0o777):
        if flags & os.O_EXCL and attempts["count"] == 0:
            attempts["count"] += 1
            raise FileExistsError(17, "exists", str(path))
        return real_open(path, flags, mode)

    content = "def charge(amount):\n    return amount - 1\n"
    monkeypatch.setattr(apply_module.os, "open", collide_once)
    try:
        backup = apply_module._durable_backup(str(repo), repo / "billing.py", content, 0o644)
    finally:
        monkeypatch.undo()

    assert attempts["count"] == 1, "the collision path was never exercised"
    assert backup.read_text(encoding="utf-8") == content
    assert f"-{os.getpid()}" in backup.parent.name, "a retry must not overwrite another process's backup"


def test_an_unwritable_backup_location_raises_apply_error(repo, monkeypatch):
    from astra.agent import apply as apply_module

    def refuse_open(*_args, **_kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(apply_module.os, "open", refuse_open)
    with pytest.raises(ApplyError, match="could not write a backup"):
        apply_module._durable_backup(str(repo), repo / "billing.py", "x = 1\n", 0o644)


def test_a_backup_that_cannot_be_flushed_raises_apply_error(repo, monkeypatch):
    from astra.agent import apply as apply_module

    def fail_fsync(_fd):
        raise OSError("simulated backup fsync failure")

    monkeypatch.setattr(apply_module.os, "fsync", fail_fsync)
    with pytest.raises(ApplyError, match="could not write a backup"):
        apply_module._durable_backup(str(repo), repo / "billing.py", "x = 1\n", 0o644)


def test_pruning_backups_is_quiet_when_the_directory_cannot_be_listed(repo):
    """A missing or unreadable backup root must not fail the edit that just landed."""
    from astra.agent.apply import _prune_backups

    not_a_directory = repo / "notes.txt"
    not_a_directory.write_text("x\n", encoding="utf-8")

    assert _prune_backups(not_a_directory) is None


def test_a_file_changed_between_staging_and_commit_is_refused(repo, monkeypatch):
    """The staged copy must lose to a change made after the review, not overwrite it."""
    from astra.agent import apply as apply_module

    real_stage = apply_module._stage_replacements
    external = "def charge(amount):\n    return amount\n"

    def stage_then_edit(prepared, root):
        real_stage(prepared, root)
        (repo / "billing.py").write_text(external, encoding="utf-8")

    monkeypatch.setattr(apply_module, "_stage_replacements", stage_then_edit)
    with pytest.raises(ApplyError, match="changed during apply"):
        apply_review(EditReview(edits=(an_edit(),)), str(repo))

    assert (repo / "billing.py").read_text(encoding="utf-8") == external
    assert not list(repo.glob(".astra-*.tmp"))


def test_resolved_paths_do_not_accept_sibling_prefixes(tmp_path):
    from astra.core.paths import UnsafeRepositoryPath, resolve_repo_file

    root = tmp_path / "repo"
    sibling = tmp_path / "repo-backup"
    root.mkdir()
    sibling.mkdir()
    (sibling / "secret.py").write_text("SECRET = True\n", encoding="utf-8")

    # The canonical-prefix check must compare path components, not a raw root
    # prefix that also matches a similarly named sibling directory.
    with pytest.raises(UnsafeRepositoryPath):
        resolve_repo_file(root, "../repo-backup/secret.py")
