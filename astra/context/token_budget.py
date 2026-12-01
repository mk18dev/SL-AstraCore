"""Token accounting for context packs.

Counting exactly requires a real tokenizer; counting honestly requires saying
which counter produced the number. tiktoken is optional, so its import stays
inside the function that tries to use it: a missing tokenizer must degrade to
the conservative estimate, never break importing this module.
"""

import importlib
from typing import Any

from astra.core.logger import get_logger

logger = get_logger("astra.context.token_budget")

AVG_CHARS_PER_TOKEN = 3
AVG_BYTES_PER_NON_ASCII_TOKEN = 2
MAX_BUDGET = 32000

HEURISTIC_COUNTER_NAME = "conservative-utf8-heuristic"


class _TiktokenCounter:
    """tiktoken wrapper that remembers its encoding name for honest metadata."""

    def __init__(self, encoding: Any, name: str) -> None:
        self._encoding = encoding
        self.name = name

    def __call__(self, text: str) -> int:
        # Source files occasionally contain text that looks like a special
        # token ("<|endoftext|>"). Counting must never raise mid-pack, so
        # special tokens are counted as ordinary text instead.
        return len(self._encoding.encode(text, disallowed_special=()))


def exact_counter(model: str | None = None) -> _TiktokenCounter | None:
    """Return an exact token counter, or None when no tokenizer is available.

    `model` is a best-effort hint: callers pass whatever model id their
    provider uses, so an unknown id falls back to the widest OpenAI encoding
    instead of turning into an error.
    """
    try:
        tiktoken = importlib.import_module("tiktoken")
    except ImportError:
        return None

    encoding = None
    if model:
        try:
            encoding = tiktoken.encoding_for_model(model)
        except (KeyError, ValueError):
            encoding = None
    if encoding is None:
        try:
            encoding = tiktoken.get_encoding("cl100k_base")
        except (KeyError, ValueError):
            return None

    name = str(getattr(encoding, "name", None) or "cl100k_base")
    return _TiktokenCounter(encoding, name)


class TokenBudget:
    def __init__(self, max_budget: int = MAX_BUDGET, model: str | None = None):
        self._max = max_budget
        self._used = 0
        # Resolve the counter once: the first tiktoken encoding load is slow
        # and reserve() runs for every node in the pack.
        self._exact = exact_counter(model)
        self._counter_name = (
            f"tiktoken:{self._exact.name}"
            if self._exact is not None
            else HEURISTIC_COUNTER_NAME
        )

    @property
    def budget(self):
        return self._max

    @property
    def used(self):
        return self._used

    @property
    def remaining(self):
        return max(0, self._max - self._used)

    @property
    def counter_name(self) -> str:
        """Which counter produced the token counts: exact, or the estimate."""
        return self._counter_name

    def count(self, text: str) -> int:
        """Count text the same way reserve() and can_fit() do."""
        if self._exact is not None:
            return self._exact(text)
        return TokenBudget.estimate(text)

    @staticmethod
    def estimate(text: str) -> int:
        if not text:
            return 1
        ascii_chars = sum(1 for char in text if ord(char) < 128)
        non_ascii_bytes = len(text.encode("utf-8")) - ascii_chars
        ascii_tokens = (
            ascii_chars + AVG_CHARS_PER_TOKEN - 1
        ) // AVG_CHARS_PER_TOKEN
        non_ascii_tokens = (
            non_ascii_bytes + AVG_BYTES_PER_NON_ASCII_TOKEN - 1
        ) // AVG_BYTES_PER_NON_ASCII_TOKEN
        return max(1, ascii_tokens + non_ascii_tokens)

    def reserve(self, _node_id, text, force=False):
        tokens = self.count(text)
        if not force and self._used + tokens > self._max:
            return False
        self._used += tokens
        return True

    def can_fit(self, text):
        return self._used + self.count(text) <= self._max

    def reset(self):
        self._used = 0

    def set_budget(self, budget):
        self._max = budget
        if self._used > self._max:
            self._used = self._max
