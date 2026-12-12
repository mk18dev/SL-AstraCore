"""The load report must summarise a run correctly, with no network involved."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.load_test import Result, percentile  # noqa: E402


def test_percentile_is_nearest_rank_and_handles_an_empty_list():
    values = [0.1, 0.2, 0.3, 0.4, 0.5]

    assert percentile([], 0.95) == 0.0
    assert percentile(values, 0.5) == 0.3
    assert percentile(values, 0.95) == 0.5


def test_a_clean_run_reports_its_distribution():
    result = Result(path="/", concurrency=2, seconds=2.0)
    result.latencies = [0.10, 0.20, 0.30, 0.40]
    result.statuses = {200: 4}

    summary = result.summary(budget_ms=1000)

    assert summary["requests"] == 4
    assert summary["requests_per_second"] == 2.0
    assert summary["median_ms"] == 250.0
    assert summary["error_rate"] == 0.0
    assert summary["over_budget"] == 0.0


def test_a_server_error_and_a_timeout_both_count_as_failures():
    result = Result(path="/api/status", concurrency=3, seconds=1.0)
    result.latencies = [0.5, 0.5, 4.0]
    result.statuses = {200: 2, 500: 1}
    result.errors = {"TimeoutError": 1}

    summary = result.summary(budget_ms=3000)

    assert summary["requests"] == 4
    assert summary["error_rate"] == 0.5
    assert summary["over_budget"] == 0.3333
