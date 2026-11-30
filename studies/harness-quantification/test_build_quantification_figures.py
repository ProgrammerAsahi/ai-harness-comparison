"""Tests for the method-diagram builder: Diagram fragments, figure functions and import without side effects."""
import contextlib
import inspect
import io
import pathlib
import re
import sys
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

STUDY = pathlib.Path(__file__).resolve().parent
REPO = STUDY.parent.parent
FIGURES = STUDY / "figures"
sys.path.insert(0, str(REPO / "research"))

FIGURE_NAMES = {
    "01-three-questions",
    "02-feature-hierarchy",
    "03-missing-range",
    "04-axis-limit",
    "05-joint-system",
    "06-interaction",
}
SVG_NS = "{http://www.w3.org/2000/svg}"

# Importing must not create directories or write files; guard it so a module that still
# draws and saves at import time fails these tests instead of touching figures/.
_import_mkdirs, _import_writes = [], []


def _no_mkdir(self, *args, **kwargs):
    _import_mkdirs.append(self)
    raise RuntimeError("directories must not be created on import")


def _no_write(self, *args, **kwargs):
    _import_writes.append(self)
    raise RuntimeError("files must not be written on import")


with mock.patch.object(pathlib.Path, "mkdir", _no_mkdir), \
        mock.patch.object(pathlib.Path, "write_text", _no_write), \
        contextlib.redirect_stdout(io.StringIO()):
    try:
        import build_quantification_figures as bqf
        _import_error = None
    except Exception as error:  # the module still does its work at import time
        bqf, _import_error = None, error


class _Recorder:
    """Stands in for Path.write_text / Path.mkdir and keeps every call."""

    def __init__(self):
        self.writes, self.mkdirs = [], []

    def write_text(self, path, data, *args, **kwargs):
        self.writes.append((pathlib.Path(path), data, args, kwargs))
        return len(data)

    def mkdir(self, path, *args, **kwargs):
        self.mkdirs.append(pathlib.Path(path))

    @contextlib.contextmanager
    def patched(self):
        recorder = self

        def write_text(path, data, *args, **kwargs):
            return recorder.write_text(path, data, *args, **kwargs)

        def mkdir(path, *args, **kwargs):
            return recorder.mkdir(path, *args, **kwargs)

        with mock.patch.object(pathlib.Path, "write_text", write_text), \
                mock.patch.object(pathlib.Path, "mkdir", mkdir):
            yield self


def _require_module(case):
    if bqf is None:
        case.fail(f"importing build_quantification_figures failed: {_import_error!r}")


def _rendered(diagram):
    """The exact text Diagram.save writes, captured without touching the disk."""
    recorder = _Recorder()
    with recorder.patched():
        diagram.save()
    assert len(recorder.writes) == 1, recorder.writes
    return recorder.writes[0][1]


def _figure_functions():
    """Module-level, argument-free functions (other than main) that return a figure."""
    found = {}
    for attr, value in vars(bqf).items():
        if attr.startswith("_") or attr == "main" or not inspect.isfunction(value):
            continue
        if value.__module__ != bqf.__name__:
            continue
        params = inspect.signature(value).parameters.values()
        if any(p.default is p.empty and p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY)
               for p in params):
            continue
        found[attr] = value
    return found


def _figure_outputs():
    """Call each figure function; return {function name: (svg text, writes, mkdirs)}."""
    outputs = {}
    for attr, function in _figure_functions().items():
        recorder = _Recorder()
        with recorder.patched(), contextlib.redirect_stdout(io.StringIO()):
            result = function()
        if isinstance(result, bqf.Diagram):
            text = _rendered(result)
        elif isinstance(result, str) and result.lstrip().startswith("<svg"):
            text = result
        else:
            continue
        outputs[attr] = (text, recorder.writes, recorder.mkdirs)
    return outputs


def _svg_name(text):
    match = re.search(r'<title id="([^"]+)-title">', text)
    return match.group(1) if match else None


class ImportTests(unittest.TestCase):
    def test_import_does_not_create_directories_or_write_files(self):
        self.assertIsNone(_import_error, f"import raised {_import_error!r}")
        self.assertEqual(_import_mkdirs, [])
        self.assertEqual(_import_writes, [])

    def test_out_points_at_study_figures(self):
        _require_module(self)
        self.assertEqual(pathlib.Path(bqf.OUT).resolve(), FIGURES.resolve())

    def test_main_entry_point_is_kept(self):
        _require_module(self)
        self.assertTrue(callable(getattr(bqf, "main", None)))
        source = pathlib.Path(bqf.__file__).read_text(encoding="utf-8")
        self.assertIn('if __name__ == "__main__":', source)


class DiagramFragmentTests(unittest.TestCase):
    def setUp(self):
        _require_module(self)
        self.d = bqf.Diagram("x-test", "标题 <A & B>", "副标题 \"引号\"", 420)

    def test_header_has_height_escaped_title_and_arrow_marker(self):
        header = self.d.parts[0]
        self.assertIn('viewBox="0 0 1000 420"', header)
        self.assertIn('aria-labelledby="x-test-title x-test-desc"', header)
        self.assertIn('<title id="x-test-title">标题 &lt;A &amp; B&gt;</title>', header)
        self.assertIn('<desc id="x-test-desc">副标题 &quot;引号&quot;</desc>', header)
        self.assertIn('<rect class="bg" width="1000" height="420" rx="18"/>', header)
        self.assertIn('<marker id="x-test-arrow"', header)
        self.assertEqual(
            self.d.parts[1],
            '<text x="34" y="48" font-size="27" class="" text-anchor="start" font-weight="700">'
            '标题 &lt;A &amp; B&gt;</text>')
        self.assertEqual(
            self.d.parts[2],
            '<text x="34" y="82" font-size="17" class="muted" text-anchor="start" font-weight="400">'
            '副标题 &quot;引号&quot;</text>')

    def test_text_defaults(self):
        self.d.text(10, 20, "普通")
        self.assertEqual(
            self.d.parts[-1],
            '<text x="10" y="20" font-size="19" class="" text-anchor="start" font-weight="400">普通</text>')

    def test_text_escapes_and_bold(self):
        self.d.text(5, 6, 'a<b>&"c\'', 15, css="muted", anchor="middle", bold=True)
        self.assertEqual(
            self.d.parts[-1],
            '<text x="5" y="6" font-size="15" class="muted" text-anchor="middle" font-weight="700">'
            'a&lt;b&gt;&amp;&quot;c&#x27;</text>')

    def test_box_plain(self):
        before = len(self.d.parts)
        self.d.box(100, 200, 300, 120, "盒<子>", ["第一行", "第二 & 行"])
        added = self.d.parts[before:]
        self.assertEqual(len(added), 4)
        self.assertEqual(added[0], '<rect x="100" y="200" width="300" height="120" rx="13" class="box"/>')
        self.assertEqual(
            added[1],
            '<text x="118" y="233" font-size="21" class="" text-anchor="start" font-weight="700">盒&lt;子&gt;</text>')
        self.assertEqual(
            added[2],
            '<text x="118" y="265" font-size="17" class="" text-anchor="start" font-weight="400">第一行</text>')
        self.assertEqual(
            added[3],
            '<text x="118" y="293" font-size="17" class="" text-anchor="start" font-weight="400">第二 &amp; 行</text>')

    def test_box_accent_without_lines(self):
        before = len(self.d.parts)
        self.d.box(0, 10, 50, 60, "强调", accent=True)
        added = self.d.parts[before:]
        self.assertEqual(len(added), 2)
        self.assertEqual(added[0], '<rect x="0" y="10" width="50" height="60" rx="13" class="accent"/>')
        self.assertEqual(
            added[1],
            '<text x="18" y="43" font-size="21" class="accent-text" text-anchor="start" font-weight="700">强调</text>')

    def test_box_accent_lines_use_accent_text(self):
        before = len(self.d.parts)
        self.d.box(0, 0, 50, 60, "T", ["L"], accent=True)
        self.assertIn('class="accent-text"', self.d.parts[before + 2])
        self.assertIn('font-weight="400"', self.d.parts[before + 2])

    def test_line_with_arrow_by_default(self):
        self.d.line(1, 2, 3, 4)
        self.assertEqual(self.d.parts[-1], '<path class="line" d="M1 2 L3 4" marker-end="url(#x-test-arrow)"/>')

    def test_line_without_arrow(self):
        self.d.line(1, 2, 3, 4, arrow=False)
        self.assertEqual(self.d.parts[-1], '<path class="line" d="M1 2 L3 4"/>')
        self.assertNotIn("marker-end", self.d.parts[-1])

    def test_dashed_line(self):
        self.d.line(0.5, 2, 3, 4.25, arrow=False, dash=True)
        self.assertEqual(self.d.parts[-1], '<path class="line dash" d="M0.5 2 L3 4.25"/>')

    def test_circle_default_radius_and_label(self):
        before = len(self.d.parts)
        self.d.circle(160, 155, "甲")
        added = self.d.parts[before:]
        self.assertEqual(added, [
            '<circle class="accent" cx="160" cy="155" r="21"/>',
            '<text x="160" y="162" font-size="18" class="accent-text" text-anchor="middle" font-weight="700">甲</text>',
        ])

    def test_circle_custom_radius_empty_label(self):
        self.d.circle(300, 335, "", 7)
        self.assertEqual(self.d.parts[-2], '<circle class="accent" cx="300" cy="335" r="7"/>')
        self.assertTrue(self.d.parts[-1].endswith('font-weight="700"></text>'))

    def test_save_writes_named_svg_under_out(self):
        self.d.line(1, 2, 3, 4)
        expected = "\n".join(self.d.parts) + "\n</svg>\n"
        recorder = _Recorder()
        with recorder.patched():
            self.d.save()
        self.assertEqual(len(recorder.writes), 1)
        path, data, args, kwargs = recorder.writes[0]
        self.assertEqual(path, pathlib.Path(bqf.OUT) / "x-test.svg")
        self.assertEqual(data, expected)
        self.assertEqual(kwargs.get("encoding", args[0] if args else None), "utf-8")

    def test_rendered_diagram_is_well_formed_xml(self):
        self.d.box(0, 0, 10, 10, "<&>", ["\"'"])
        self.d.line(0, 0, 1, 1, dash=True)
        self.d.circle(5, 5, "&")
        root = ET.fromstring(_rendered(self.d))
        self.assertEqual(root.tag, SVG_NS + "svg")


class FigureFunctionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.outputs = _figure_outputs() if bqf is not None else {}

    def setUp(self):
        _require_module(self)

    def test_six_figure_functions_cover_the_six_figures(self):
        names = [_svg_name(text) for text, _, _ in self.outputs.values()]
        self.assertEqual(len(names), 6, f"figure functions found: {sorted(self.outputs)}")
        self.assertEqual(set(names), FIGURE_NAMES)

    def test_figure_functions_do_not_write(self):
        self.assertTrue(self.outputs)
        for attr, (_, writes, mkdirs) in self.outputs.items():
            with self.subTest(function=attr):
                self.assertEqual(writes, [])
                self.assertEqual(mkdirs, [])

    def test_each_figure_is_valid_xml_with_its_title_and_unique_ids(self):
        self.assertTrue(self.outputs)
        for attr, (text, _, _) in self.outputs.items():
            with self.subTest(function=attr):
                name = _svg_name(text)
                root = ET.fromstring(text)
                self.assertEqual(root.tag, SVG_NS + "svg")
                title = root.find(SVG_NS + "title")
                self.assertIsNotNone(title)
                self.assertEqual(title.get("id"), f"{name}-title")
                self.assertTrue((title.text or "").strip())
                heading = [el for el in root.iter(SVG_NS + "text")
                           if el.get("x") == "34" and el.get("y") == "48"]
                self.assertEqual([el.text for el in heading], [title.text])
                ids = [el.get("id") for el in root.iter() if el.get("id") is not None]
                self.assertEqual(len(ids), len(set(ids)), ids)
                self.assertIn(f"{name}-arrow", ids)

    def test_each_figure_matches_committed_svg(self):
        self.assertTrue(self.outputs)
        for attr, (text, _, _) in self.outputs.items():
            with self.subTest(function=attr):
                name = _svg_name(text)
                committed = (FIGURES / f"{name}.svg").read_text(encoding="utf-8")
                self.assertEqual(text, committed)


class MainTests(unittest.TestCase):
    def test_main_saves_six_figures_matching_committed_files(self):
        _require_module(self)
        recorder = _Recorder()
        with recorder.patched(), contextlib.redirect_stdout(io.StringIO()):
            bqf.main()
        out = pathlib.Path(bqf.OUT)
        written = {path.name: data for path, data, _, _ in recorder.writes}
        self.assertEqual(len(recorder.writes), 6)
        self.assertTrue(all(path.parent == out for path, _, _, _ in recorder.writes))
        self.assertEqual(set(written), {f"{name}.svg" for name in FIGURE_NAMES})
        for filename, data in written.items():
            with self.subTest(file=filename):
                self.assertEqual(data, (FIGURES / filename).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
