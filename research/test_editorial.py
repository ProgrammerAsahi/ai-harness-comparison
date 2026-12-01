"""Tests for applying reviewed revisions to editorial baselines."""

import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

RESEARCH_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(RESEARCH_DIR))

import editorial


class ReadBaselineTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(dir=RESEARCH_DIR)
        self.addCleanup(directory.cleanup)
        self.baseline = Path(directory.name) / "draft.md"

    def test_applies_revisions_in_order(self):
        self.baseline.write_text("原始说法。\n", encoding="utf-8")
        revisions = {
            self.baseline.name: [
                {"before": "原始说法", "after": "过渡说法"},
                {"before": "过渡说法", "after": "最终说法"},
            ]
        }

        with mock.patch.object(editorial, "REVISIONS", revisions):
            self.assertEqual(editorial.read_baseline(self.baseline), "最终说法。\n")

    def test_replaces_every_occurrence(self):
        self.baseline.write_text("旧称和旧称\n", encoding="utf-8")
        revisions = {self.baseline.name: [{"before": "旧称", "after": "新称"}]}

        with mock.patch.object(editorial, "REVISIONS", revisions):
            self.assertEqual(editorial.read_baseline(self.baseline), "新称和新称\n")

    def test_returns_unrevised_file_unchanged(self):
        original = "  原稿内容\n\n"
        self.baseline.write_text(original, encoding="utf-8")
        revisions = {"another.md": [{"before": "原稿", "after": "修订稿"}]}

        with mock.patch.object(editorial, "REVISIONS", revisions):
            self.assertEqual(editorial.read_baseline(self.baseline), original)

    def test_stale_revision_error_names_the_file(self):
        self.baseline.write_text("现有内容\n", encoding="utf-8")
        revisions = {self.baseline.name: [{"before": "已不存在的说法", "after": "修订稿"}]}

        with mock.patch.object(editorial, "REVISIONS", revisions):
            with self.assertRaisesRegex(ValueError, re.escape(self.baseline.name)):
                editorial.read_baseline(self.baseline)


class EditorialRevisionDataTests(unittest.TestCase):
    def test_recorded_revisions_apply_to_their_baselines(self):
        revisions_path = RESEARCH_DIR / "editorial-revisions.json"
        revisions = json.loads(revisions_path.read_text(encoding="utf-8"))
        for filename in revisions:
            with self.subTest(filename=filename):
                editorial.read_baseline(RESEARCH_DIR / "editorial-baseline" / filename)


if __name__ == "__main__":
    unittest.main()
