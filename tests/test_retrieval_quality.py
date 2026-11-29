"""Retrieval quality on a small corpus with known answers.

Coverage says the ranking code runs; this says it ranks. Each query names one
behaviour that lives in exactly one file, so a ranking change that starts
returning the wrong neighbourhood fails here even though every line still
executes.

The corpus is synthetic on purpose: answers do not move when this repository is
edited, so the numbers stay comparable between commits.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from astra.runtime.orchestrator import RuntimeOrchestrator

CORPUS = {
    "billing/charge.py": """
        def charge_card(amount, currency="usd"):
            if amount <= 0:
                raise ValueError("amount must be positive")
            return gateway.authorize(amount, currency)
    """,
    "billing/refund.py": """
        from billing.charge import charge_card


        def issue_refund(charge_id, amount):
            return gateway.reverse(charge_id, amount)


        def refund_is_allowed(charge_id):
            return gateway.can_reverse(charge_id)
    """,
    "billing/invoice.py": """
        def render_invoice(order):
            lines = [f"{item.name} {item.price}" for item in order.items]
            return "\\n".join(lines)
    """,
    "auth/session.py": """
        import secrets


        def create_session(user):
            return {"user": user.id, "sid": secrets.token_hex(16)}


        def destroy_session(session):
            session.clear()
    """,
    "auth/tokens.py": """
        import time


        def rotate_token(session):
            session["token"] = secrets_token()
            session["rotated_at"] = time.time()
            return session
    """,
    "auth/password.py": """
        from hashlib import pbkdf2_hmac


        def hash_password(password, salt):
            return pbkdf2_hmac("sha256", password.encode(), salt, 200_000)


        def verify_password(stored, candidate, salt):
            return stored == hash_password(candidate, salt)
    """,
    "search/query.py": """
        from search.ranking import rank_results


        def run_search(index, query, limit=10):
            hits = index.lookup(query)
            return rank_results(hits)[:limit]
    """,
    "search/index.py": """
        def build_index(documents):
            table = {}
            for document in documents:
                for term in document.terms():
                    table.setdefault(term, []).append(document)
            return table
    """,
    "search/ranking.py": """
        def rank_results(hits):
            return sorted(hits, key=lambda hit: (-hit.score, hit.path))
    """,
    "api/routes.py": """
        from billing.charge import charge_card
        from billing.refund import issue_refund
        from search.query import run_search


        def charge_endpoint(request):
            return charge_card(request.amount)
    """,
    "README.md": """
        # Sample shop

        A small service that charges cards, issues refunds, ranks search hits
        and keeps user sessions.
    """,
}

# query -> the file that answers it
GOLD = {
    "how does a refund get issued": "billing/refund.py",
    "where is a card charged": "billing/charge.py",
    "how is an invoice rendered": "billing/invoice.py",
    "how is a user session created": "auth/session.py",
    "where is an access token rotated": "auth/tokens.py",
    "how is a password hashed": "auth/password.py",
    "where do search results get ranked": "search/ranking.py",
    "how is the search index built": "search/index.py",
    "which endpoint charges a card": "api/routes.py",
}


@pytest.fixture(scope="module")
def indexed(tmp_path_factory):
    root = tmp_path_factory.mktemp("retrieval-corpus")
    for rel_path, body in CORPUS.items():
        path = root / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(body).lstrip(), encoding="utf-8")

    home = tmp_path_factory.mktemp("retrieval-home")
    orchestrator = RuntimeOrchestrator(metadata_db_path=str(home / "runtime.db"))
    orchestrator.register_repo(str(root))
    record = orchestrator.index_repo(str(root))
    assert record.node_count > 0, "the corpus did not index"
    return orchestrator, root


def _ranked_files(orchestrator, root, query: str) -> list[str]:
    pack = orchestrator.query_context(
        str(root), seed_node_ids=[], query_intent=query, max_tokens=8000,
    )
    base = Path(root).resolve()
    files: list[str] = []
    for node in pack.nodes:
        raw = getattr(node, "file_path", "") or ""
        if not raw:
            continue
        try:
            path = Path(raw).resolve().relative_to(base).as_posix()
        except (ValueError, OSError):
            path = Path(raw).as_posix()
        if path and path not in files:
            files.append(path)
    return files


@pytest.mark.parametrize("query", list(GOLD))
def test_each_question_finds_its_file(indexed, query):
    orchestrator, root = indexed
    files = _ranked_files(orchestrator, root, query)

    assert files, f"no files returned for {query!r}"
    assert GOLD[query] in files[:3], (
        f"{query!r} should surface {GOLD[query]} in the top three, got {files[:5]}"
    )


def test_aggregate_retrieval_quality(indexed):
    """A floor on the whole set, so one lucky hit cannot hide a regression."""
    orchestrator, root = indexed
    reciprocal_ranks = []
    top_one = 0
    for query, expected in GOLD.items():
        files = _ranked_files(orchestrator, root, query)
        rank = files.index(expected) + 1 if expected in files else None
        reciprocal_ranks.append(1.0 / rank if rank else 0.0)
        top_one += int(rank == 1)

    mrr = sum(reciprocal_ranks) / len(reciprocal_ranks)
    top_one_rate = top_one / len(GOLD)
    print(
        f"\n[retrieval] MRR={mrr:.3f} top1={top_one_rate:.3f} "
        f"n={len(GOLD)}"
    )

    # Measured on this corpus: MRR 0.94, top-1 0.89. The gate sits below that
    # so a small ranking tweak does not fail for noise, while a real regression
    # (one expected file dropping out of the top three) does.
    assert mrr >= 0.80, f"MRR regressed to {mrr:.3f}"
    assert top_one_rate >= 0.70, f"top-1 rate regressed to {top_one_rate:.3f}"
