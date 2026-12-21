"""Tests for the general-chapter SVG diagrams, checked against the committed figures (read only, no repo writes)."""
import contextlib, inspect, io, pathlib, sys, unittest
import xml.etree.ElementTree as ET
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

FIGURES = pathlib.Path(__file__).resolve().parent.parent / 'report' / 'figures'
NAMES = ['01-task-loop.svg', '02-layers.svg', '03-context.svg', '04-agents.svg', '05-data-flow.svg', '06-cross-harness-qwen.svg']
HELPERS = {'frame', 'box', 'arrow', 'title', 'main'}

# Importing must not create directories, write files or print; guard it so a module that
# still draws at import time fails these tests instead of touching report/figures.
_mkdirs, _writes = [], []


def _no_mkdir(self, *args, **kwargs):
    _mkdirs.append(self)
    raise RuntimeError('directories must not be created on import')


def _no_write(self, *args, **kwargs):
    _writes.append(self)
    raise RuntimeError('files must not be written on import')


with mock.patch.object(pathlib.Path, 'mkdir', _no_mkdir), \
     mock.patch.object(pathlib.Path, 'write_text', _no_write), \
     contextlib.redirect_stdout(io.StringIO()) as _import_stdout:
    try:
        import build_figures as bf
        _import_error = None
    except Exception as error:  # the module still does its work at import time
        bf, _import_error = None, error


def committed(name):
    return (FIGURES / name).read_text(encoding='utf-8')


def figure_functions():
    """Zero-argument functions defined in the module that return a whole SVG document."""
    found = {}
    for name, fn in inspect.getmembers(bf, inspect.isfunction):
        if name in HELPERS or name.startswith('_') or fn.__module__ != bf.__name__:
            continue
        params = inspect.signature(fn).parameters.values()
        if any(p.default is p.empty and p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD) for p in params):
            continue
        with mock.patch.object(pathlib.Path, 'mkdir', _no_mkdir), \
             mock.patch.object(pathlib.Path, 'write_text', _no_write), \
             contextlib.redirect_stdout(io.StringIO()):
            out = fn()
        if isinstance(out, str) and out.startswith('<svg'):
            found[name] = out
    return found


class Guarded(unittest.TestCase):
    def setUp(self):
        if bf is None:
            self.fail(f'importing build_figures created directories or wrote files: {_import_error!r}')


class ImportHasNoSideEffects(Guarded):
    def test_import_creates_no_directory_and_writes_nothing(self):
        self.assertEqual(_mkdirs, [])
        self.assertEqual(_writes, [])
        self.assertEqual(_import_stdout.getvalue(), '')
        self.assertTrue(callable(bf.main))

    def test_script_entry_point_is_kept(self):
        source = pathlib.Path(bf.__file__).read_text(encoding='utf-8')
        self.assertIn('if __name__ == "__main__":', source)


class Box(Guarded):
    def test_plain_box_colours(self):
        out = bf.box(10, 20, 100, 60, ['甲'])
        self.assertTrue(out.startswith('<rect x="10" y="20" width="100" height="60" rx="10" '
                                       'fill="#fff" stroke="#cadbd8"/>'))
        self.assertEqual(bf.box(10, 20, 100, 60, ['甲'], False), out)

    def test_accent_box_colours(self):
        out = bf.box(10, 20, 100, 60, ['甲'], True)
        self.assertTrue(out.startswith('<rect x="10" y="20" width="100" height="60" rx="10" '
                                       'fill="#dceee9" stroke="#85b8aa"/>'))
        self.assertEqual(bf.box(10, 20, 100, 60, ['甲'], accent=True), out)

    def test_single_line_is_vertically_centred(self):
        out = bf.box(10, 20, 100, 60, ['甲'])
        self.assertIn('<text class="label" x="60.0" y="55.0" text-anchor="middle">甲</text>', out)

    def test_multi_line_start_and_spacing(self):
        out = bf.box(10, 20, 100, 60, ['一', '二', '三'])
        # start = y + h/2 - (lines-1)*11 + 5, then 22px per line
        self.assertIn('x="60.0" y="33.0" text-anchor="middle">一</text>', out)
        self.assertIn('x="60.0" y="55.0" text-anchor="middle">二</text>', out)
        self.assertIn('x="60.0" y="77.0" text-anchor="middle">三</text>', out)
        self.assertEqual(out.count('<text '), 3)

    def test_text_is_escaped(self):
        out = bf.box(0, 0, 40, 40, ['<a> & "b"'])
        self.assertIn('>&lt;a&gt; &amp; &quot;b&quot;</text>', out)
        self.assertNotIn('<a>', out)


class Arrow(Guarded):
    def test_without_label_is_only_a_path(self):
        self.assertEqual(bf.arrow('M0 0 H10'), '<path class="edge" d="M0 0 H10"/>')
        self.assertEqual(bf.arrow('M0 0 H10', ''), '<path class="edge" d="M0 0 H10"/>')

    def test_with_label_adds_small_text(self):
        self.assertEqual(bf.arrow('M0 0 V9', '继续 <&>', 5, 6),
                         '<path class="edge" d="M0 0 V9"/>'
                         '<text class="small" x="5" y="6" text-anchor="middle">继续 &lt;&amp;&gt;</text>')


class FrameAndTitle(Guarded):
    def test_frame_viewbox_and_escaped_label(self):
        out = bf.frame('A<B & "C"', 120, 45, '<g/>')
        self.assertTrue(out.startswith('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 45" '
                                       'role="img" aria-label="A&lt;B &amp; &quot;C&quot;">'))
        self.assertIn('<title>A&lt;B &amp; &quot;C&quot;</title>', out)
        self.assertTrue(out.endswith('<g/></svg>'))
        root = ET.fromstring(out)
        self.assertEqual(root.get('viewBox'), '0 0 120 45')
        self.assertEqual(root.get('aria-label'), 'A<B & "C"')

    def test_title(self):
        self.assertEqual(bf.title('标题'), '<text class="title" x="24" y="34">标题</text>')


class Figures(Guarded):
    def test_six_figure_functions_match_the_committed_svgs(self):
        found = figure_functions()
        self.assertEqual(len(found), 6, f'expected six figure functions, found {sorted(found)}')
        texts = {name: committed(name) for name in NAMES}
        matched = {}
        for fn_name, out in found.items():
            hits = [name for name, text in texts.items() if text == out]
            self.assertEqual(len(hits), 1, f'{fn_name}() does not reproduce exactly one committed figure')
            matched[hits[0]] = fn_name
        self.assertEqual(sorted(matched), NAMES)

    def test_each_figure_parses_as_svg(self):
        for fn_name, out in figure_functions().items():
            with self.subTest(fn_name):
                root = ET.fromstring(out)
                self.assertEqual(root.tag, '{http://www.w3.org/2000/svg}svg')
                self.assertTrue(root.get('viewBox').startswith('0 0 '))

    def test_cross_harness_qwen_steps_and_visible_bars(self):
        out = bf.cross_harness_qwen()
        self.assertIn('504.1K · 16.1步 · 11/11', out)
        self.assertNotIn('17.6步', out)
        self.assertIn('fill="#b9cdc7" stroke="#7f9f97"', out)


class Main(Guarded):
    def run_main(self):
        mkdirs, writes = [], []
        with mock.patch.object(pathlib.Path, 'mkdir', lambda self, *a, **k: mkdirs.append(self)), \
             mock.patch.object(pathlib.Path, 'write_text', lambda self, text, *a, **k: writes.append((self, text))), \
             contextlib.redirect_stdout(io.StringIO()) as stdout:
            bf.main()
        return mkdirs, writes, stdout.getvalue()

    def test_main_creates_figures_dir_and_writes_five_files_in_order(self):
        mkdirs, writes, _ = self.run_main()
        self.assertIn(FIGURES, [p.resolve() for p in mkdirs])
        self.assertEqual([p.resolve() for p, _ in writes], [FIGURES / name for name in NAMES])

    def test_main_writes_committed_content(self):
        _, writes, _ = self.run_main()
        for path, text in writes:
            with self.subTest(path.name):
                self.assertEqual(text, committed(path.name))

    def test_main_prints_summary(self):
        _, _, printed = self.run_main()
        self.assertIn('Authored 6 general SVG diagrams', printed)


if __name__ == '__main__':
    unittest.main()
