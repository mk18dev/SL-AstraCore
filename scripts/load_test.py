"""Measure the production alias under concurrency, not one request at a time.

Every performance claim in this repository was taken serially, which answers
"how long does one request take" but not "what happens when a class opens it".
This drives a fixed number of workers for a fixed number of seconds and reports
the distribution, so a regression on the tail has a number:

    python scripts/load_test.py --path / --concurrency 50 --seconds 30
    python scripts/load_test.py --path /api/status --concurrency 10 --seconds 20
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

DEFAULT_BASE = "https://sl-astracore-eight.vercel.app"
PROXY = "http://127.0.0.1:10808"


def percentile(values: list[float], fraction: float) -> float:
    """Nearest-rank percentile of an already sorted list. 0.0 for an empty one."""
    if not values:
        return 0.0
    index = max(0, min(len(values) - 1, int(round(fraction * len(values) + 0.5)) - 1))
    return values[index]


@dataclass
class Result:
    path: str
    concurrency: int
    seconds: float
    latencies: list[float] = field(default_factory=list)
    statuses: dict[int, int] = field(default_factory=dict)
    errors: dict[str, int] = field(default_factory=dict)

    def summary(self, budget_ms: float) -> dict[str, Any]:
        ordered = sorted(self.latencies)
        total = len(ordered) + sum(self.errors.values())
        failures = sum(count for code, count in self.statuses.items() if code >= 500 or code == 0)
        failures += sum(self.errors.values())
        return {
            "path": self.path,
            "concurrency": self.concurrency,
            "seconds": round(self.seconds, 2),
            "requests": total,
            "requests_per_second": round(total / self.seconds, 1) if self.seconds else 0.0,
            "median_ms": round(statistics.median(ordered) * 1000, 1) if ordered else 0.0,
            "p95_ms": round(percentile(ordered, 0.95) * 1000, 1),
            "p99_ms": round(percentile(ordered, 0.99) * 1000, 1),
            "max_ms": round(ordered[-1] * 1000, 1) if ordered else 0.0,
            "statuses": {str(code): count for code, count in sorted(self.statuses.items())},
            "error_rate": round(failures / total, 4) if total else 0.0,
            "budget_ms": budget_ms,
            "over_budget": round(sum(1 for value in ordered if value * 1000 > budget_ms) / len(ordered), 4)
            if ordered
            else 0.0,
        }


async def _one(opener: urllib.request.OpenerDirector, url: str, timeout: float, result: Result) -> None:
    started = time.perf_counter()
    try:
        with opener.open(url, timeout=timeout) as response:
            response.read()
            result.statuses[response.status] = result.statuses.get(response.status, 0) + 1
    except urllib.error.HTTPError as error:
        result.statuses[error.code] = result.statuses.get(error.code, 0) + 1
    except Exception as error:  # noqa: BLE001 - a failed probe is data, not a crash
        result.errors[type(error).__name__] = result.errors.get(type(error).__name__, 0) + 1
    finally:
        result.latencies.append(time.perf_counter() - started)


async def run(
    base: str,
    path: str,
    concurrency: int,
    seconds: float,
    *,
    proxy: str | None = PROXY,
    timeout: float = 120.0,
) -> Result:
    handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy}) if proxy else urllib.request.ProxyHandler({})
    opener = urllib.request.build_opener(handler)
    url = base + path
    result = Result(path=path, concurrency=concurrency, seconds=seconds)

    async def worker(deadline: float) -> None:
        while time.perf_counter() < deadline:
            await _one(opener, url, timeout, result)

    async def clock(deadline: float) -> None:
        # Run for exactly `seconds` of wall clock, then stop the workers.
        await asyncio.sleep(max(0.0, deadline - time.perf_counter()))

    deadline = time.perf_counter() + seconds
    workers = [asyncio.create_task(worker(deadline)) for _ in range(concurrency)]
    await asyncio.create_task(clock(deadline))
    for task in workers:
        task.cancel()
    await asyncio.gather(*workers, return_exceptions=True)
    result.seconds = min(seconds, max(1e-9, time.perf_counter() - (deadline - seconds)))
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=DEFAULT_BASE)
    parser.add_argument("--path", default="/")
    parser.add_argument("--concurrency", type=int, default=50)
    parser.add_argument("--seconds", type=float, default=30.0)
    parser.add_argument("--proxy", default=PROXY, help="'' to connect directly")
    parser.add_argument("--budget-ms", type=float, default=3000.0)
    args = parser.parse_args(argv)

    result = asyncio.run(run(args.base, args.path, args.concurrency, args.seconds, proxy=args.proxy or None))
    summary = result.summary(args.budget_ms)
    print(json.dumps(summary, indent=2))
    # A load run is data, but a 5xx or a 401 on a public read is a defect.
    return 1 if summary["error_rate"] > 0 or "401" in summary["statuses"] else 0


if __name__ == "__main__":
    sys.exit(main())
