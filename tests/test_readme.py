"""Two tests that every repository using this palette starts with.

The first holds the pages to the tree. The second proves the first one can
actually fail, so a green run means something.

This is the file the scaffold copies into a target repository: it must run
there unchanged, which is why it resolves the palette from its own folder.
"""

from __future__ import annotations

import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "palette"))

from contract import Contract  # noqa: E402


class ReadmeTests(unittest.TestCase):
    def test_the_repository_passes_every_rule(self):
        self.assertEqual(Contract(root=ROOT).problems(), [])

    def test_a_stale_count_is_reported(self):
        # The copy carries only what the rule needs, so it stays fast; its own
        # tree holds this one test file, and the count below is read from it.
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder)
            for name in ("VERSION", "palette/tokens.json", "README.fa.md", "tests/test_readme.py"):
                (copy / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(ROOT / name, copy / name)
            page = (ROOT / "README.md").read_text(encoding="utf-8")
            actual = Contract(root=copy).counted()
            wrong = re.sub(r"(\|\s*[^|\n]*Tests\s*\|\s*)\d+", rf"\g<1>{actual + 1}", page)
            (copy / "README.md").write_text(wrong, encoding="utf-8")
            problems = Contract(root=copy).problems()
        self.assertTrue(any(f"Status row says {actual + 1} tests" in problem for problem in problems), problems)


if __name__ == "__main__":
    unittest.main()
