"""MIT. Acceptance tests for research/check_quantification.py, run on hand-written data.

The checker's function names are the implementer's choice, so the tests locate the content
check, the source-table check and the visual-status function(s) by what they accept and return.
Fixture files live only in temporary directories; validation.json is never written.

  python3 -m unittest studies/harness-quantification/test_check_quantification.py -v
"""
import contextlib
import hashlib
import inspect
import io
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

STUDY = pathlib.Path(__file__).resolve().parent
RESEARCH = STUDY.parent.parent / "research"
sys.path.insert(0, str(RESEARCH))

# Importing must not read or write files; record any attempt and fail it.
_file_calls = []


def _guard(name):
    def blocked(self, *args, **kwargs):
        _file_calls.append((name, str(self)))
        raise RuntimeError(f"Path.{name} must not run on import")
    return blocked


with mock.patch.object(pathlib.Path, "read_text", _guard("read_text")), \
        mock.patch.object(pathlib.Path, "read_bytes", _guard("read_bytes")), \
        mock.patch.object(pathlib.Path, "write_text", _guard("write_text")), \
        contextlib.redirect_stdout(io.StringIO()):
    sys.modules.pop("check_quantification", None)
    try:
        import check_quantification as cq
        _import_error = None
    except BaseException as error:  # the module still does its work at import time
        cq, _import_error = None, error


def sha(data):
    return hashlib.sha256(data).hexdigest()


FIELDS = [f"F{i:02}" for i in range(1, 37)]
BROWSER_MATCH = ("Published page spot-checked in Chrome, desktop light/dark and narrow formula layout; "
                 "see browser-visual-check.json for exact scope")
BROWSER_NONE = "Not performed for this HTML revision"
BROWSER_OLD = BROWSER_NONE + "; an older inspection is retained in browser-visual-check.json"
SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
       '<title>图 {n}</title><rect width="10" height="10"/></svg>')


def make_html(extra="", ids=None):
    sections = "\n".join(f'<section id="ch-{i}"><h2>第 {i} 章</h2></section>' for i in range(1, 19))
    figures = "\n".join(f'<figure id="fig-{i}"><img src="figures/{i:02}.svg" alt="图"></figure>' for i in range(1, 7))
    more_ids = "".join(f'<p id="{i}">x</p>' for i in (ids or []))
    return (
        "<!doctype html><html><head><title>t</title></head><body>\n"
        f"{sections}\n{figures}\n<table><tr><td>a</td></tr></table>\n"
        '<p>示例对象全部为虚构，我们没有运行这些产品。<a href="#ch-1">回到第一章</a></p>\n'
        f"{more_ids}{extra}</body></html>\n"
    )


def make_markdown(fields=FIELDS):
    catalogue = "\n\n".join(f"**{i:02} · 相关工作 {i}**\n\n说明。" for i in range(1, 41))
    table = "| 编号 | 字段 |\n|---|---|\n" + "\n".join(f"| {f} | 字段 {f} |" for f in fields)
    return f"# 报告\n\n{catalogue}\n\n{table}\n\n<!-- REFERENCES:GENERATED -->\n\n| F99 | 参考 |\n"


class Fixture:
    """A study directory in a temp folder plus a manifest whose hashes match the given texts."""

    def __init__(self, root):
        self.root = pathlib.Path(root)
        self.dir = self.root / "studies/harness-quantification"
        (self.dir / "figures").mkdir(parents=True)
        (self.root / "research").mkdir()
        self.sources_bytes = b'{"sources": []}\n'
        (self.dir / "sources.json").write_bytes(self.sources_bytes)
        self.figures = []
        for i in range(1, 7):
            content = SVG.format(n=i).encode()
            (self.dir / "figures" / f"{i:02}.svg").write_bytes(content)
            self.figures.append({"file": f"{i:02}.svg", "sha256": sha(content)})

    def manifest(self, html, markdown):
        return {
            "html_sha256": sha(html.encode()),
            "markdown_sha256": sha(markdown.encode()),
            "sources_sha256": sha(self.sources_bytes),
            "chapter_count": 18,
            "cited_source_count": 0,
            "figures": [dict(record) for record in self.figures],
            "shared_scripts": [],
            "mathematics": {"renderer": "KaTeX", "version": "0", "display": 0, "inline": 0},
        }

    @contextlib.contextmanager
    def active(self):
        """Point the module's study and repo roots at the fixture, if it keeps them as globals."""
        with contextlib.ExitStack() as stack:
            for name, value in (("DIR", self.dir), ("ROOT", self.root)):
                if hasattr(cq, name):
                    stack.enter_context(mock.patch.object(cq, name, value))
            yield


def _candidates():
    for name, func in vars(cq).items():
        if inspect.isfunction(func) and func.__module__ == cq.__name__ and name != "main":
            yield name, func


def _try(func, *args):
    """Call a candidate without letting it write files or print; None if it does not fit."""
    try:
        inspect.signature(func).bind(*args)
    except TypeError:
        return None
    try:
        with mock.patch.object(pathlib.Path, "write_text", _guard("write_text")), \
                contextlib.redirect_stdout(io.StringIO()):
            return func(*args)
    except Exception:
        return None


def _strings(value):
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, (list, tuple)):
        return [item for item in value if isinstance(item, str)]
    return []


def _source_result(value):
    """Normalise a source-check result into (issues, cached, manifest_only, excerpt_only)."""
    if isinstance(value, dict):
        issues = next((v for k, v in value.items() if "issue" in k and isinstance(v, list)), None)
        counts = [next((v for k, v in value.items() if key in k and isinstance(v, int)), None)
                  for key in ("cached", "manifest", "excerpt")]
        if issues is not None and None not in counts:
            return (issues, *counts)
        return None
    if not isinstance(value, (list, tuple)):
        return None
    flat = []
    for item in value:
        if isinstance(item, dict):
            normal = _source_result({**item, "issues": []})
            if normal is None:
                return None
            flat.extend(normal[1:])
        elif isinstance(item, tuple):
            flat.extend(item)
        else:
            flat.append(item)
    lists = [item for item in flat if isinstance(item, list)]
    ints = [item for item in flat if isinstance(item, int) and not isinstance(item, bool)]
    if len(lists) == 1 and len(ints) == 3 and len(flat) == 4:
        return (lists[0], *ints)
    return None


class ImportTest(unittest.TestCase):
    def test_import_has_no_side_effects(self):
        self.assertIsNone(_import_error, f"import failed: {_import_error!r}")
        self.assertEqual(_file_calls, [], "import must not read or write files")

    def test_main_entry_kept(self):
        self.assertIsNotNone(cq, f"import failed: {_import_error!r}")
        self.assertTrue(callable(getattr(cq, "main", None)), "main() is missing")
        source = (RESEARCH / "check_quantification.py").read_text()
        self.assertIn('if __name__ == "__main__":', source)


class Base(unittest.TestCase):
    def setUp(self):
        if cq is None:
            self.fail(f"import failed: {_import_error!r}")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.fx = Fixture(tmp.name)
        self.tmp = pathlib.Path(tmp.name)


class ContentCheckTest(Base):
    def content_issues(self, html, markdown, manifest):
        """Issues from the function that takes (HTML, Markdown, manifest) and returns a list."""
        with self.fx.active():
            results = {name: _try(func, html, markdown, manifest) for name, func in _candidates()}
        lists = {name: r for name, r in results.items() if isinstance(r, list)}
        self.assertTrue(lists, "no function takes (HTML text, Markdown text, manifest) and returns a list")
        return lists

    def assert_found(self, html, markdown, manifest, message):
        clean_html, clean_md = make_html(), make_markdown()
        clean = self.content_issues(clean_html, clean_md, self.fx.manifest(clean_html, clean_md))
        found = self.content_issues(html, markdown, manifest)
        hits = [name for name, issues in found.items()
                if clean.get(name) == [] and any(str(i).startswith(message) for i in issues)]
        self.assertTrue(hits, f"no content check reports {message!r} (clean: {clean}; got: {found})")

    def test_clean_fixture_has_no_issues(self):
        html, md = make_html(), make_markdown()
        lists = self.content_issues(html, md, self.fx.manifest(html, md))
        self.assertIn([], lists.values(), f"clean hand-written report should pass: {lists}")

    def test_html_hash_mismatch(self):
        html, md = make_html(), make_markdown()
        manifest = self.fx.manifest(html, md)
        manifest["html_sha256"] = "0" * 64
        self.assert_found(html, md, manifest, "Stale HTML manifest")

    def test_markdown_hash_mismatch(self):
        html, md = make_html(), make_markdown()
        manifest = self.fx.manifest(html, md)
        manifest["markdown_sha256"] = "0" * 64
        self.assert_found(html, md, manifest, "Stale Markdown manifest")

    def test_remote_image(self):
        html, md = make_html('<img src="https://example.test/x.png" alt="">'), make_markdown()
        self.assert_found(html, md, self.fx.manifest(html, md), "Remote reading dependencies")

    def test_local_stylesheet(self):
        for link in ('<link rel="stylesheet" href="local.css">',
                     '<link rel="preload stylesheet" href="../shared/local.css">'):
            with self.subTest(link=link):
                html, md = make_html(link), make_markdown()
                lists = self.content_issues(html, md, self.fx.manifest(html, md))
                self.assertIn([], lists.values(), f"local stylesheet should pass: {lists}")

    def test_remote_stylesheet(self):
        for rel, href in (("stylesheet", "https://example.test/a.css"),
                          ("stylesheet", "//example.test/a.css"),
                          ("preload stylesheet", "https://example.test/a.css")):
            with self.subTest(rel=rel, href=href):
                html, md = make_html(f'<link rel="{rel}" href="{href}">'), make_markdown()
                self.assert_found(html, md, self.fx.manifest(html, md), "Remote reading dependencies")

    def test_remote_css(self):
        html, md = make_html("<style>@import url(https://example.test/a.css);</style>"), make_markdown()
        self.assert_found(html, md, self.fx.manifest(html, md), "Remote CSS dependency")

    def test_duplicate_id(self):
        html, md = make_html(ids=["dup", "dup"]), make_markdown()
        self.assert_found(html, md, self.fx.manifest(html, md), "Duplicate HTML id")

    def test_missing_field(self):
        html, md = make_html(), make_markdown([f for f in FIELDS if f != "F17"])
        self.assert_found(html, md, self.fx.manifest(html, md), "Candidate field order or coverage mismatch")

    def test_fields_out_of_order(self):
        fields = list(FIELDS)
        fields[1], fields[2] = fields[2], fields[1]
        html, md = make_html(), make_markdown(fields)
        self.assert_found(html, md, self.fx.manifest(html, md), "Candidate field order or coverage mismatch")

    def test_unrendered_source_reference(self):
        html, md = make_html("<p>见 [S01]。</p>"), make_markdown()
        self.assert_found(html, md, self.fx.manifest(html, md), "Unrendered source reference")


class FragmentTest(unittest.TestCase):
    def test_cross_file_fragments(self):
        with tempfile.TemporaryDirectory() as tmp:
            page = pathlib.Path(tmp) / "page.html"
            explorer = pathlib.Path(tmp) / "explorer.html"
            page.write_text('<p id="s6-11">x</p>', encoding="utf-8")
            explorer.write_text("<p>x</p>", encoding="utf-8")
            self.assertTrue(cq.missing_fragment(page, "no-such-id"))
            self.assertTrue(cq.missing_fragment(explorer, "no-such-id"))
            self.assertTrue(cq.missing_fragment(page, "matrix"))
            self.assertFalse(cq.missing_fragment(page, "s6-11"))
            for route in ("matrix", "compare=A01,A02", "scenario&gate=1"):
                self.assertFalse(cq.missing_fragment(explorer, route))


class SourceCheckTest(Base):
    COMMIT = "0123456789abcdef0123456789abcdef01234567"

    def source(self, **overrides):
        record = {"id": "S01", "commit": self.COMMIT, "reading_scope": "README",
                  "status": "indexed_excerpt_only"}
        record.update(overrides)
        return record

    def run_check(self, sources):
        """(issues, cached, manifest_only, excerpt_only) from the (sources, root) function."""
        results = []
        for name, func in _candidates():
            normal = _source_result(_try(func, sources, self.tmp))
            if normal is not None:
                results.append(normal)
        self.assertTrue(results, "no function takes (sources, root) and returns issues plus three counts")
        return results[0]

    def test_valid_excerpt_source(self):
        self.assertEqual(self.run_check([self.source()]), ([], 0, 0, 1))

    def test_bad_commit(self):
        for commit in ("abc123", "z" * 40):
            with self.subTest(commit=commit):
                issues = self.run_check([self.source(commit=commit)])[0]
                self.assertIn("Invalid commit: S01", issues)

    def test_missing_reading_scope(self):
        record = self.source()
        del record["reading_scope"]
        self.assertIn("Missing reading scope: S01", self.run_check([record])[0])

    def test_missing_hash_without_limitation(self):
        record = self.source(status="fetched")
        issues = self.run_check([record])[0]
        self.assertIn("Missing source hash or explicit limitation: S01", issues)

    def cached_source(self, digest):
        (self.tmp / "cache").mkdir(exist_ok=True)
        (self.tmp / "cache/s01.html").write_bytes(b"<p>cached</p>")
        return self.source(status="fetched", sha256=digest, cache_file="cache/s01.html")

    def test_cache_present_and_matching(self):
        issues, cached, manifest_only, excerpt_only = self.run_check([self.cached_source(sha(b"<p>cached</p>"))])
        self.assertEqual((issues, cached, manifest_only, excerpt_only), ([], 1, 0, 0))

    def test_cache_hash_mismatch(self):
        issues, cached, manifest_only, _ = self.run_check([self.cached_source("0" * 64)])
        self.assertIn("Cache hash mismatch: S01", issues)
        self.assertEqual((cached, manifest_only), (1, 0))

    def test_cache_file_absent(self):
        record = self.source(status="fetched", sha256="0" * 64, cache_file="cache/missing.html")
        self.assertEqual(self.run_check([record]), ([], 0, 1, 0))


class VisualStatusTest(Base):
    def statuses(self, *args):
        found = []
        for _, func in _candidates():
            found.extend(_strings(_try(func, *args)))
        return found

    def browser_statuses(self, record, manifest):
        return self.statuses(record, manifest) + self.statuses(None, record, manifest)

    def test_browser_check_matches_manifest(self):
        manifest = {"html_sha256": "a" * 64}
        self.assertIn(BROWSER_MATCH, self.browser_statuses({"html_sha256": "a" * 64}, manifest))

    def test_browser_check_for_older_html(self):
        manifest = {"html_sha256": "a" * 64}
        found = self.browser_statuses({"html_sha256": "b" * 64}, manifest)
        self.assertIn(BROWSER_OLD, found)
        self.assertNotIn(BROWSER_MATCH, found)

    def test_browser_check_absent(self):
        self.assertIn(BROWSER_NONE, self.browser_statuses(None, {"html_sha256": "a" * 64}))

    def test_diagram_check_absent(self):
        manifest = {"html_sha256": "a" * 64}
        found = self.statuses(None, manifest) + self.statuses(None) + self.statuses(None, None, manifest)
        self.assertIn("Not recorded", found)


KEYS = [
    "method", "html_sha256", "markdown_sha256", "chapters", "tables", "figures", "catalogue_entries",
    "candidate_fields", "cited_sources", "registered_sources", "local_links_checked",
    "cached_source_hashes_verified", "manifest_only_source_checks", "indexed_excerpt_only_sources",
    "synthetic_calculation_check", "mathematics", "rendering_regression_checks", "diagram_visual_qa",
    "browser_visual_qa", "product_or_model_tests", "issues",
]


class MainTest(unittest.TestCase):
    def test_quantification_print_resets_dark_theme_specificity(self):
        css = (STUDY.parent.parent / "research" / "quantification.css").read_text(encoding="utf-8")
        print_idx = css.index("@media print")
        print_block = css[print_idx:]
        self.assertIn(":root[data-theme]", print_block)
        self.assertIn("color-scheme:light", print_block)

    def test_main_writes_and_prints_same_report(self):
        self.assertIsNotNone(cq, f"import failed: {_import_error!r}")
        target = STUDY / "validation.json"
        before = target.read_bytes() if target.exists() else None
        self.addCleanup(lambda: before is not None and target.read_bytes() != before
                        and target.write_bytes(before))
        written = {}

        def capture(self, data, *args, **kwargs):
            written[pathlib.Path(self).resolve()] = data
            return len(data)

        out = io.StringIO()
        with mock.patch.object(pathlib.Path, "write_text", capture), contextlib.redirect_stdout(out):
            try:
                cq.main()
                code = 0
            except SystemExit as exit_:
                code = exit_.code
        self.assertEqual(list(written), [target.resolve()])
        report = json.loads(written[target.resolve()])
        self.assertTrue(written[target.resolve()].endswith("\n"))
        self.assertEqual(json.loads(out.getvalue()), report)
        self.assertEqual(list(report), KEYS)
        self.assertEqual(bool(code), bool(report["issues"]))


class PublishedReleaseCheckTest(unittest.TestCase):
    def test_live_release_manifest_passes(self):
        self.assertIsNotNone(cq, f"import failed: {_import_error!r}")
        self.assertEqual(cq.check_published_release(STUDY), [])

    def test_tampered_manifest_hash_and_missing_file_reported(self):
        import shutil
        self.assertIsNotNone(cq, f"import failed: {_import_error!r}")
        with tempfile.TemporaryDirectory() as tmp:
            dst = pathlib.Path(tmp) / "study"
            shutil.copytree(STUDY / "data", dst / "data")
            shutil.copytree(STUDY / "pilot", dst / "pilot")
            self.assertEqual(cq.check_published_release(dst), [])

            manifest_p = dst / "data" / "releases" / "adjudication-2-0.11.json"
            m = json.loads(manifest_p.read_text(encoding="utf-8"))
            m["schema"]["sha256"] = "0" * 64
            manifest_p.write_text(json.dumps(m, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            issues = cq.check_published_release(dst)
            self.assertTrue(issues and any("Frozen release manifest invalid" in x for x in issues), issues)

            # Restore valid manifest, delete one required coding file
            shutil.copy2(STUDY / "data" / "releases" / "adjudication-2-0.11.json", manifest_p)
            next(sorted((dst / "data" / "codings" / "gpt").glob("*.json")).__iter__()).unlink()
            issues2 = cq.check_published_release(dst)
            self.assertTrue(issues2 and any("Frozen release manifest invalid" in x for x in issues2), issues2)

            # Missing manifest itself must fail closed
            manifest_p.unlink()
            issues3 = cq.check_published_release(dst)
            self.assertTrue(issues3 and any("Missing frozen release manifest" in x for x in issues3), issues3)


if __name__ == "__main__":
    unittest.main()
