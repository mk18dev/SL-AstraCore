"""Token counting must be exact when a tokenizer is available, and honest
about which counter it used when one is not.

tiktoken is optional, so the exact path is exercised with a fake module in
sys.modules: the suite must not require the network or a new dependency.
"""

from __future__ import annotations

import subprocess
import sys
import types
from pathlib import Path

import pytest

from astra.context.token_budget import TokenBudget, exact_counter
from astra.ir.models import IRFileNode, NodeType
from astra.runtime.context_builder import build_task_context_pack
from astra.runtime.models import RepoRecord

ROOT = Path(__file__).resolve().parents[1]
HEURISTIC = "conservative-utf8-heuristic"


class _FakeEncoding:
    """One token per character, so the expected counts are obvious."""

    name = "cl100k_base"

    def encode(self, text: str, disallowed_special=()):  # noqa: ARG002 - mirrors tiktoken
        return list(text)


def _install_fake_tiktoken(monkeypatch, *, unknown_model: bool = False) -> None:
    module = types.ModuleType("tiktoken")

    def encoding_for_model(model: str):
        if unknown_model:
            raise KeyError(model)
        return _FakeEncoding()

    def get_encoding(name: str):  # noqa: ARG001 - mirrors tiktoken
        return _FakeEncoding()

    module.encoding_for_model = encoding_for_model
    module.get_encoding = get_encoding
    monkeypatch.setitem(sys.modules, "tiktoken", module)


class _FakeStorage:
    def __init__(self, nodes=(), edges=()):
        self._nodes = list(nodes)
        self._edges = list(edges)

    def get_all_nodes(self):
        return list(self._nodes)

    def get_all_edges(self):
        return list(self._edges)


def _build_pack(root: Path, model: str | None):
    (root / "app.py").write_text(
        "def main():\n    return 1\n", encoding="utf-8"
    )
    node = IRFileNode(
        id="file:app.py",
        type=NodeType.FILE,
        name="app.py",
        source="test",
        file_path="app.py",
        metadata={"file_path": "app.py"},
    )
    record = RepoRecord(
        root_path=str(root),
        name="repo",
        node_count=1,
        edge_count=0,
        last_indexed="2026-01-01T00:00:00",
    )
    return build_task_context_pack(
        record,
        _FakeStorage([node]),
        "explain the app",
        4000,
        graph_cache={},
        frequency_cache={},
        model=model,
    )


def test_without_a_tokenizer_the_default_counter_is_the_heuristic(monkeypatch):
    monkeypatch.setitem(sys.modules, "tiktoken", None)

    assert exact_counter() is None
    budget = TokenBudget(max_budget=100)
    assert budget.counter_name == HEURISTIC
    assert budget.count("a" * 30) == TokenBudget.estimate("a" * 30)


def test_a_fake_tokenizer_is_used_exactly(monkeypatch):
    _install_fake_tiktoken(monkeypatch)

    budget = TokenBudget(max_budget=100, model="gpt-4o")
    assert budget.counter_name == "tiktoken:cl100k_base"
    # One token per character, not the heuristic's three characters per token.
    assert budget.count("a" * 150) == 150


def test_an_unknown_model_falls_back_to_cl100k(monkeypatch):
    _install_fake_tiktoken(monkeypatch, unknown_model=True)

    counter = exact_counter("not-a-real-model")
    assert counter is not None
    assert counter.name == "cl100k_base"


def test_reserve_and_can_fit_charge_the_exact_counts(monkeypatch):
    _install_fake_tiktoken(monkeypatch)
    budget = TokenBudget(max_budget=100)

    assert budget.reserve("first", "a" * 60) is True
    assert budget.used == 60
    assert budget.can_fit("b" * 40) is True
    assert budget.can_fit("c" * 41) is False
    assert budget.reserve("second", "c" * 41) is False
    assert budget.used == 60
    # force still overdraws, as before: it is the escape hatch for seeds.
    assert budget.reserve("third", "d" * 100, force=True) is True
    assert budget.used == 160


def test_the_pack_reports_the_counter_that_counted_it(tmp_path, monkeypatch):
    _install_fake_tiktoken(monkeypatch)

    pack = _build_pack(tmp_path, model="gpt-4o")

    assert pack.metadata["token_estimator"] == "tiktoken:cl100k_base"


def test_the_pack_reports_the_heuristic_without_a_tokenizer(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "tiktoken", None)

    pack = _build_pack(tmp_path, model=None)

    assert pack.metadata["token_estimator"] == HEURISTIC
    assert pack.total_tokens <= pack.token_budget


def test_the_module_imports_without_tiktoken():
    code = (
        "import sys\n"
        "sys.modules['tiktoken'] = None\n"
        "import astra.context.token_budget as tb\n"
        "print(tb.TokenBudget(max_budget=10).counter_name)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == HEURISTIC


def test_a_real_tokenizer_when_installed_counts_the_same_way():
    tiktoken = pytest.importorskip("tiktoken")

    counter = exact_counter("gpt-4o")
    assert counter is not None
    encoding = tiktoken.encoding_for_model("gpt-4o")
    expected = len(encoding.encode("hello world", disallowed_special=()))
    assert counter("hello world") == expected
