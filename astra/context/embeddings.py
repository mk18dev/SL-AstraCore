"""Deterministic local embeddings for ranking, with no model download.

This is the hashing trick, not a neural encoder: words, word pairs, prefixes
and character trigrams are hashed into a fixed-size signed vector. It costs a
few microseconds per node, works offline, and gives a real similarity signal
for the cases keyword matching misses — "auth" against "authentication",
"parse" against "parser", a typo against the intended name.

The API is deliberately the shape a model-backed embedder would need
(`embed(text) -> sparse vector`, `cosine`), so a caller can swap one in
without touching the ranker.
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import Protocol

DEFAULT_DIMENSIONS = 512
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]{1,}")
_MAX_TEXT = 4000


class Embedder(Protocol):
    dimensions: int

    def embed(self, text: str) -> dict[int, float]: ...


def _bucket(feature: str, dimensions: int) -> tuple[int, float]:
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    value = int.from_bytes(digest, "big")
    return value % dimensions, (1.0 if value & 1 else -1.0)


class HashingEmbedder:
    """Signed feature hashing over words, bigrams, prefixes and char trigrams."""

    dimensions = DEFAULT_DIMENSIONS

    def embed(self, text: str) -> dict[int, float]:
        words = _WORD.findall(text[:_MAX_TEXT].casefold())
        if not words:
            return {}
        counts: dict[int, float] = {}

        def add(feature: str, weight: float = 1.0) -> None:
            index, sign = _bucket(feature, self.dimensions)
            counts[index] = counts.get(index, 0.0) + sign * weight

        for index, word in enumerate(words):
            add(f"w:{word}")
            if len(word) >= 5:
                add(f"p:{word[:5]}", 0.5)
            for offset in range(len(word) - 2):
                add(f"c:{word[offset : offset + 3]}", 0.35)
            if index + 1 < len(words):
                add(f"b:{word}_{words[index + 1]}", 0.7)

        norm = math.sqrt(sum(value * value for value in counts.values()))
        if norm == 0:
            return {}
        return {index: value / norm for index, value in counts.items() if value}

    @staticmethod
    def cosine(left: dict[int, float], right: dict[int, float]) -> float:
        if not left or not right:
            return 0.0
        if len(left) > len(right):
            left, right = right, left
        return sum(value * right.get(index, 0.0) for index, value in left.items())

    def similarity(self, left: str, right: str) -> float:
        return max(0.0, min(1.0, self.cosine(self.embed(left), self.embed(right))))
