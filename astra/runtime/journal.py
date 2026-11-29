from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from typing import Any

from astra.core.logger import get_logger
import contextlib

logger = get_logger("astra.runtime.journal")


class ExecutionJournal:
    """Append-only journal for runtime mutations.

    A crash during a write can leave a half line at the end. That line must
    not make every later read fail, so unparsable entries are skipped and
    counted instead of raised.
    """

    def __init__(self, journal_path: str) -> None:
        self.journal_path = journal_path
        self._next_sequence: int | None = None
        self.skipped_lines = 0

    def log_event(self, event_type: str, data: Any) -> None:
        if self._next_sequence is None:
            seqs = [e.get("sequence", 0) for e in self.read_events()]
            self._next_sequence = (max(seqs) + 1) if seqs else 1
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "type": event_type,
            "data": data,
            "sequence": self._next_sequence,
        }
        self._next_sequence += 1
        directory = os.path.dirname(self.journal_path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        with open(self.journal_path, "a", encoding="utf-8") as stream:
            stream.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def read_events(self) -> list[dict]:
        """Every valid entry, in file order. A bad line is skipped, not fatal."""
        if not os.path.exists(self.journal_path):
            return []
        entries: list[dict] = []
        skipped = 0
        try:
            with open(self.journal_path, "r", encoding="utf-8", errors="replace") as stream:
                for line in stream:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                    except json.JSONDecodeError:
                        skipped += 1
                        continue
                    if not isinstance(entry, dict):
                        skipped += 1
                        continue
                    entries.append(entry)
        except OSError as exc:
            logger.warning("could not read journal %s: %s", self.journal_path, exc)
            return []
        self.skipped_lines = skipped
        if skipped:
            logger.warning(
                "skipped %d corrupt line(s) in journal %s", skipped, self.journal_path
            )
        return entries

    def repair(self) -> int:
        """Drop corrupt lines in place, keeping the valid ones. Returns removed count."""
        removed_before = self.skipped_lines
        entries = self.read_events()
        removed = self.skipped_lines
        if not removed:
            return 0
        directory = os.path.dirname(self.journal_path) or "."
        fd, temporary = tempfile.mkstemp(
            prefix=".astra-journal-", suffix=".tmp", dir=directory
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                for entry in entries:
                    stream.write(json.dumps(entry, ensure_ascii=False) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.journal_path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(temporary)
            raise
        self.skipped_lines = 0
        return max(removed, removed_before)
