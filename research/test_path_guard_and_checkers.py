#!/usr/bin/env python3
"""Regression tests for shared personal-path scanning and hardened static QA checkers."""
import pathlib
import sys
import unittest

RESEARCH = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(RESEARCH))

import check_report as cr
import check_report_structure as crs
import check_site as cs
import path_guard as pg


class PathGuardAndCheckersTests(unittest.TestCase):
    def test_personal_path_scanner_catches_variants_and_allows_container_paths(self):
        for bad in (
            "<code>/home/alice/x</code>",
            "cwd=/home/alice/x",
            "file:///home/alice/x",
            '"/home/alice"',
            r"C:\Users\alice\proj",
            "C:/Users/alice/proj",
            "/root/secret.txt",
        ):
            with self.subTest(bad=bad):
                self.assertTrue(pg.find_personal_paths(bad), f"missed personal path: {bad}")

        for ok in (
            "容器内 `/home/node/.n8n` 与 `/home/dify/.snapshots`",
            "handle_submission 读 /root/model.patch",
            "示例路径 `/home/user/workspace`",
        ):
            with self.subTest(ok=ok):
                self.assertEqual(pg.find_personal_paths(ok), [], f"false positive on: {ok}")

    def test_check_site_rejects_empty_index_legacy_chapters_and_remote_assets(self):
        p = cs.Page(
            '<html lang="zh"><head><style>.a{background:url(HTTPS://evil.example/bg.png)}</style></head>'
            '<body><button id="theme-toggle"></button><dialog id="site-search"></dialog>'
            '<script src="navigation.js"></script><iframe src="HTTPS://evil.example/f"></iframe>'
            '<img srcset="https://evil.example/a.png 2x"><h1>Title</h1></body></html>'
        )
        issues, _ = cs.check_pages({"index.html": p}, p, RESEARCH.parent)
        self.assertTrue(any("remote dependency HTTPS://evil.example/f" in i for i in issues), issues)
        self.assertTrue(any("remote dependency https://evil.example/a.png" in i for i in issues), issues)
        self.assertTrue(any("remote CSS dependency" in i for i in issues), issues)

        self.assertTrue(any("Empty search index" in i for i in cs.check_search_records([], {"index.html": p})))
        legacy_issues, _ = cs.check_legacy_anchors({}, {}, "")
        self.assertTrue(any("Empty legacy anchors" in i for i in legacy_issues))
        self.assertTrue(any("No chapter pages" in i for i in cs.check_chapter_pages([], {"index.html": p}, "")))

    def test_check_report_structure_blocks_remote_object_uppercase_and_outside_root(self):
        html = (
            '<html><body><a href="/etc/hostname">x</a>'
            '<object data="HTTPS://evil.example/x.swf"></object>'
            '<p>leaked /home/alice/repo</p></body></html>'
        )
        counts, issues = crs.check_html(html, RESEARCH.parent, ())
        self.assertTrue(counts["remote_assets"])
        self.assertTrue(any("outside root" in i for i in issues), issues)
        self.assertTrue(any("Personal path leaked" in i for i in issues), issues)

    def test_check_report_rejects_unregistered_pinned_source_or_empty_citations(self):
        md = "See [source](https://github.com/org/repo/blob/" + ("a" * 40) + "/src/app.py#L10)."
        issues, cited, _, _ = cr.check_source_cache([], md, False, lambda *a, **k: True)
        self.assertEqual(cited, 0)
        self.assertTrue(any("Unregistered pinned-source URL" in i for i in issues), issues)


if __name__ == "__main__":
    unittest.main()
