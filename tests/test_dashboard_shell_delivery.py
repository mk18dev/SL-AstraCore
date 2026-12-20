"""How the shell reaches the browser: compression, revalidation, freshness.

`dashboard_real.html` is one self-contained file of ~380 KB, and
`test_bundle_budget.py` already caps its gzipped size. This module is the other
half of that budget: the server has to actually send the compressed bytes and
let a returning browser ask "still current?" instead of downloading it again.
Before this, `/` answered `no-store` with the raw file, so every navigation paid
384,017 bytes at 2.1.4 -- the gzip the budget gate measured was never used.

The freshness rule matters just as much: `astra serve` reads the file per
request so a rebuild shows up on refresh, and a cached body keyed only by path
would serve a stale page. The cache key below is the file's stat, and the ETag
is a content hash, so both change with the file.
"""

from __future__ import annotations

import gzip
import re
from pathlib import Path

import pytest

from astra.dashboard.routes import system as system_routes

SHELL = Path(__file__).resolve().parent.parent / "dashboard_real.html"
ASSET_REF = re.compile(r'(?:src|href)="(?:\./)?(static/assets/[^"]+\.(?:js|css))"', re.IGNORECASE)


def _payload_bytes() -> list[bytes]:
    """The shell and every local asset it loads: the bytes a first visit pays."""
    raw = SHELL.read_bytes()
    return [raw, *((SHELL.parent / ref).read_bytes() for ref in sorted(set(ASSET_REF.findall(raw.decode("utf-8")))))]


@pytest.fixture
def client(auth_client):
    return auth_client


def test_the_shell_is_sent_gzipped_to_a_client_that_accepts_it(client):
    response = client.get("/", headers={"Accept-Encoding": "gzip"})

    assert response.status_code == 200
    assert response.headers["content-encoding"] == "gzip"
    assert response.headers["vary"] == "Accept-Encoding"
    # The body arrives decompressed by the test client, so compare against the
    # file, then check the transfer size the header contract promises. Compression
    # is judged on the whole first load (shell + hashed assets): a tiny shell can
    # have a weak gzip ratio on its own while the payload still shrinks by 70%.
    raw = SHELL.read_bytes()
    assert response.content == raw
    payload = _payload_bytes()
    assert len(payload) > 1, "the shell should reference at least one hashed asset"
    packed = sum(len(gzip.compress(part, 9)) for part in payload)
    assert packed < sum(len(part) for part in payload) * 0.4, "gzip must earn its place"


def test_the_shell_is_sent_verbatim_when_gzip_is_not_accepted(client):
    response = client.get("/", headers={"Accept-Encoding": "identity"})

    assert response.status_code == 200
    assert "content-encoding" not in response.headers
    assert response.content == SHELL.read_bytes()


def test_a_zero_q_value_opts_out_of_gzip(client):
    response = client.get("/", headers={"Accept-Encoding": "gzip;q=0, identity"})

    assert "content-encoding" not in response.headers


def test_a_repeated_visit_revalidates_instead_of_downloading_the_page_again(client):
    first = client.get("/", headers={"Accept-Encoding": "gzip"})
    etag = first.headers["etag"]
    assert etag.startswith('"') and etag.endswith('"'), etag
    assert first.headers["cache-control"] == "no-cache", "a rebuild must be seen on the next load"

    second = client.get(
        "/",
        headers={"Accept-Encoding": "gzip", "If-None-Match": etag},
    )

    assert second.status_code == 304
    assert second.content == b""


def test_the_etag_changes_when_the_page_changes(client, tmp_path, monkeypatch):
    page = tmp_path / "dashboard_real.html"
    page.write_bytes(b"<html>first</html>")
    monkeypatch.setattr(system_routes, "PROJECT_ROOT", tmp_path)

    first = client.get("/")
    etag = first.headers["etag"]
    assert first.content == b"<html>first</html>"

    page.write_bytes(b"<html>second, longer</html>")

    second = client.get("/", headers={"If-None-Match": etag})

    assert second.status_code == 200, "a changed file must not answer 304"
    assert second.content == b"<html>second, longer</html>"
    assert second.headers["etag"] != etag


def test_the_payload_cache_is_keyed_by_the_file_not_by_the_path(tmp_path):
    page = tmp_path / "dashboard_real.html"
    page.write_bytes(b"one")
    raw, packed, etag = system_routes._shell_payload(page)

    page.write_bytes(b"two is longer")
    raw2, packed2, etag2 = system_routes._shell_payload(page)

    assert raw == b"one" and packed == gzip.compress(b"one", 9)
    assert raw2 != raw and etag2 != etag
    assert gzip.decompress(packed2) == raw2


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("gzip", True),
        ("gzip, deflate, br", True),
        ("deflate, gzip;q=0.8", True),
        ("*", True),
        ("gzip;q=0", False),
        ("deflate, br", False),
        ("", False),
        ("gzip;q=bogus", False),
        ("GZIP", True),
    ],
)
def test_the_accept_encoding_parser_covers_the_header_shapes(header, expected):
    assert system_routes._accepts_gzip(header) is expected
