# Publishing a release

Two artifacts come out of a release: a GitHub Release and, optionally, a PyPI
upload. Both are produced by `.github/workflows/release.yml`; the workflow is
started manually on a `v*` tag and refuses to publish when the tag does not
match `astra.__version__`.

## 0. Tags are immutable

Once `v2.0.0` is pushed, the commit it points at never changes. Moving a
published tag gives two different trees the same version, breaks every lock
file and image digest that pinned it, and makes the GitHub Release body a
description of something else. If a release is wrong, bump the version
(`2.0.1`) and tag that; do not re-point the old tag.

A tag may only be corrected before anyone has consumed it, and that exception
must be recorded in the changelog entry for that release.

## 1. Bump the version

The single source of truth is `astra/__init__.py`:

```python
__version__ = "1.2.0"
```

`pyproject.toml` reads it through `setuptools`' `attr:`, so there is no second
place to edit. Then update the `Unreleased` section of `CHANGELOG.md`, commit,
and merge to `main`. Wait for CI to be green on that commit.

## 2. Tag the commit

```bash
git tag -a v1.2.0 -m "v1.2.0"
git push origin v1.2.0
```

The tag must be `v` + the exact version string, or the workflow stops at the
version check.

## 3. Run the workflow

Actions → **Release** → *Run workflow* → pick the `v1.2.0` tag, then choose:

| `publish_release` | `publish_pypi` | Result |
| --- | --- | --- |
| true | false | GitHub Release only (default) |
| true | true | GitHub Release + PyPI upload |
| false | true | PyPI upload only |

The build job always runs first: it builds the sdist and wheel, runs
`twine check`, writes `SHA256SUMS.txt`, and installs the wheel into a clean
virtual environment outside the source tree.

## 4. One-time PyPI setup (required before the first `publish_pypi`)

Nothing about PyPI can be configured from this repository, so these steps have
to be done once by the account owner:

1. **Distribution name.** `pyproject.toml` declares `name = "sl-astracore"`
   (the import package stays `astra`). Checked against PyPI on 2026-12-03:
   `astra` (1.3.0) and `astra-core` (0.1.0) are taken, while `sl-astracore`,
   `astracore`, `slastra` and `astra-core-platform` are free. A test
   (`tests/test_hardening.py`) pins the declared name, so the pending publisher
   cannot drift from `pyproject.toml`.
2. **Create a pending trusted publisher** on PyPI: *Your projects* → *Publishing*
   → *Add a new pending publisher*, with:
   - PyPI Project Name: the `name` from `pyproject.toml`
   - Owner: `mk18dev`
   - Repository name: `SL-AstraCore`
   - Workflow name: `release.yml`
   - Environment name: `pypi`
3. **Create the `pypi` environment** in GitHub: Settings → Environments → *New
   environment* → `pypi`. Adding required reviewers here is a good idea: it
   turns every future PyPI upload into an approval.
4. No secret is needed. The job requests an OIDC token with
   `permissions: id-token: write`, and PyPI verifies the workflow identity. Do
   not add a `PYPI_API_TOKEN` secret; it would only weaken this.

A version can be uploaded to PyPI exactly once. If the upload succeeds and the
release is later found broken, bump the version (for example `1.2.1`) rather
than re-tagging `1.2.0`.

## 5. If the PyPI step fails

| Symptom | Cause |
| --- | --- |
| `403` / "not allowed to upload" | name owned by someone else, or publisher not configured |
| `400 File already exists` | that version was already uploaded |
| `invalid-publisher` | owner/repository/workflow/environment do not match PyPI exactly |

The GitHub Release job is independent: a PyPI failure does not remove or block
an already-created GitHub Release.
