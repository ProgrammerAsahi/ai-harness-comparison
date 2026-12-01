"""Tests for profile heading order and documented tier rules."""

import json
from pathlib import Path
import re
import sys
import unittest

RESEARCH_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(RESEARCH_DIR))

import profile_tiers


NON_FOCUS_KEY = "Z99"


class ProfileTierTests(unittest.TestCase):
    def test_focus_headings_match_agents_in_order(self):
        rules = (RESEARCH_DIR.parent / "AGENTS.md").read_text(encoding="utf-8")
        intro = re.search(r"^重点档案使用以下七个三级标题.*$", rules, re.MULTILINE)
        self.assertIsNotNone(intro, "Missing focus heading list in AGENTS.md")
        numbered_list = rules[intro.end():].lstrip().split("\n\n", 1)[0]
        documented_headings = re.findall(r"^\d+\.[ \t]+(.+)$", numbered_list, re.MULTILINE)
        self.assertEqual(len(documented_headings), 7)
        self.assertTrue(profile_tiers.FOCUS)

        for key in profile_tiers.FOCUS:
            with self.subTest(key=key):
                self.assertEqual(profile_tiers.headings(key), documented_headings)

    def test_short_headings_are_a_four_heading_subsequence(self):
        short_headings = profile_tiers.headings(NON_FOCUS_KEY)
        self.assertEqual(len(short_headings), 4)

        remaining_full_headings = iter(profile_tiers.headings(profile_tiers.FOCUS[0]))
        for heading in short_headings:
            self.assertIn(heading, remaining_full_headings)

    def test_is_focus_rejects_unknown_and_lowercase_keys(self):
        self.assertIs(profile_tiers.is_focus(NON_FOCUS_KEY), False)
        for key in profile_tiers.FOCUS:
            with self.subTest(key=key):
                self.assertIs(profile_tiers.is_focus(key), True)
                self.assertIs(profile_tiers.is_focus(key.lower()), False)

    def test_focus_keys_exist_in_catalog(self):
        catalog = json.loads((RESEARCH_DIR / "catalog.json").read_text(encoding="utf-8"))
        catalog_keys = {entry["id"] for entry in catalog}
        for key in profile_tiers.FOCUS:
            with self.subTest(key=key):
                self.assertIn(key, catalog_keys)


if __name__ == "__main__":
    unittest.main()
