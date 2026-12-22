"""Tests for the enhancements checker, run on hand-written logos, SVG and colours (no repo writes)."""
import contextlib, hashlib, inspect, io, json, pathlib, sys, tempfile, unittest
import xml.etree.ElementTree as ET
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

# Importing must not read or write files; guard it so a module that still does its work at
# import time fails these tests instead of rewriting research/qa/enhancements-check.json.
_reads, _writes = [], []


def _no_read(self, *args, **kwargs):
    _reads.append(self)
    raise RuntimeError('files must not be read on import')


def _no_write(self, *args, **kwargs):
    _writes.append(self)
    raise RuntimeError('files must not be written on import')


with mock.patch.object(pathlib.Path, 'read_text', _no_read), \
        mock.patch.object(pathlib.Path, 'read_bytes', _no_read), \
        mock.patch.object(pathlib.Path, 'write_text', _no_write):
    try:
        import check_enhancements as ce
        _import_error = None
    except BaseException as error:  # the module still runs (and exits) at import time
        sys.modules.pop('check_enhancements', None)
        ce, _import_error = None, error

from profile_architecture import DETAIL

SVG_NS = 'http://www.w3.org/2000/svg'


def svg_text(*edges):
    """Three modules: A (0,0) and B (200,0) side by side, C (0,200) below A."""
    paths = ''.join(f'<path data-edge="{name}" d="{d}"/>' for name, d in edges)
    return (f'<svg xmlns="{SVG_NS}" viewBox="0 0 400 300"><title>t</title><desc>d</desc>'
            '<rect data-node="a" x="0" y="0" width="100" height="50"/>'
            '<rect data-node="b" x="200" y="0" width="100" height="50"/>'
            '<rect data-node="c" x="0" y="200" width="100" height="50"/>'
            '<rect x="-10" y="-10" width="500" height="400"/>'  # background, not a module
            f'{paths}</svg>')


STRAIGHT = [('h', 'M100 25 L200 25'), ('v', 'M50 50 L50 200')]


def module_functions(*keywords):
    """Functions defined in the module, those whose name has a keyword first; main/helpers excluded."""
    found = [f for n, f in vars(ce).items() if inspect.isfunction(f) and f.__module__ == ce.__name__
             and n not in ('main', 'luminance', 'contrast') and not n.startswith('__')]
    return sorted(found, key=lambda f: not any(k in f.__name__.lower() for k in keywords))


def build_args(fn, roles):
    """Fill parameters by name; roles maps (keywords, value). None if a parameter is unknown."""
    kwargs = {}
    for name, param in inspect.signature(fn).parameters.items():
        if param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD):
            continue
        for keywords, value in roles:
            if any(k in name.lower() for k in keywords):
                kwargs[name] = value
                break
        else:
            if param.default is param.empty:
                return None
    return kwargs


def strings(value):
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in strings(v)]
    if isinstance(value, (list, tuple, set)):
        return [s for v in value for s in strings(v)]
    return []


def call_first(keywords, role_sets, normalise):
    """Call the first matching function that accepts one of the role sets and gives a usable result."""
    for fn in module_functions(*keywords):
        for roles in role_sets:
            kwargs = build_args(fn, roles)
            if kwargs is None:
                continue
            try:
                with mock.patch.object(pathlib.Path, 'write_text', _no_write):
                    result = normalise(fn(**kwargs))
            except Exception:
                continue
            if result is not None:
                return result
    raise AssertionError('no function found for ' + '/'.join(keywords))


def normalise_geometry(result):
    if isinstance(result, dict):
        pick = lambda *ks: next((v for k, v in result.items() if any(x in k.lower() for x in ks)), None)
        nodes, edges, issues = pick('node', 'box'), pick('edge', 'path'), pick('issue', 'problem', 'error')
    elif isinstance(result, (tuple, list)) and len(result) == 3:
        ints = [v for v in result if isinstance(v, int) and not isinstance(v, bool)]
        lists = [v for v in result if isinstance(v, (list, tuple))]
        if len(ints) != 2 or len(lists) != 1:
            return None
        (nodes, edges), issues = ints, lists[0]
    else:
        return None
    if not isinstance(nodes, int) or not isinstance(edges, int) or not isinstance(issues, (list, tuple)):
        return None
    return nodes, edges, list(strings(issues))


def check_geometry(text):
    roles = lambda svg: [(('svg', 'root', 'text', 'source', 'content', 'xml', 'tree', 'data', 'doc'), svg),
                         (('file', 'name', 'label', 'path'), 'demo.svg')]
    return call_first(('geom', 'svg', 'diagram', 'figure', 'layout'),
                      [roles(text), roles(ET.fromstring(text))], normalise_geometry)


def normalise_contrast(result):
    if isinstance(result, dict):
        lists = list(result.values())
    elif isinstance(result, (tuple, list)) and len(result) == 2:
        lists = list(result)
    else:
        return None
    records = next((v for v in lists if isinstance(v, list) and v and all(isinstance(x, dict) for x in v)), None)
    issues = next((v for v in lists if isinstance(v, list) and v is not records
                   and all(isinstance(x, str) for x in v)), None)
    if records is None or issues is None:
        return None
    return records, issues


def check_contrast(pairs, css):
    roles = [(('pair', 'color', 'colour'), pairs), (('css', 'theme', 'style', 'text'), css)]
    return call_first(('contrast', 'color', 'colour', 'theme'), [roles], normalise_contrast)


def logo_record(key, payload=b'png'):
    return dict(id=key, file='report/assets/' + key + '.png', sha256=hashlib.sha256(payload).hexdigest(),
                bytes=len(payload), mime_type='image/png', source_page='https://example.com/',
                source_url='https://example.com/logo.png', retrieved_at='2026-01-01', note='n',
                modifications='none')


def check_logos(logos):
    def normalise(result):
        if isinstance(result, (list, tuple, dict)):
            return strings(result)
        return None
    with tempfile.TemporaryDirectory() as tmp, \
            mock.patch.object(pathlib.Path, 'read_bytes', lambda self: b'png'):
        roles = [(('logo', 'record', 'manifest', 'entr'), logos), (('page', 'html'), ''),
                 (('id', 'detail', 'expected', 'profile', 'key'), DETAIL), (('root', 'base', 'dir'), pathlib.Path(tmp))]
        return call_first(('logo', 'record', 'provenance'), [roles], normalise)


class ImportTest(unittest.TestCase):
    def test_import_has_no_side_effects(self):
        self.assertIsNone(_import_error, f'import failed: {_import_error!r}')
        self.assertEqual(_reads, [])
        self.assertEqual(_writes, [])

    def test_keeps_main_and_script_entry(self):
        self.assertIsNotNone(ce, f'import failed: {_import_error!r}')
        self.assertTrue(callable(getattr(ce, 'main', None)))
        source = pathlib.Path(ce.__file__).read_text(encoding='utf-8')
        self.assertIn('if __name__ == "__main__":', source)


@unittest.skipIf(ce is None, f'check_enhancements could not be imported: {_import_error!r}')
class ContrastTest(unittest.TestCase):
    def test_luminance_known_values(self):
        self.assertAlmostEqual(ce.luminance('#000000'), 0.0)
        self.assertAlmostEqual(ce.luminance('#ffffff'), 1.0)

    def test_contrast_known_values(self):
        self.assertAlmostEqual(ce.contrast('#000000', '#ffffff'), 21.0)
        self.assertAlmostEqual(ce.contrast('#ffffff', '#000000'), 21.0)
        self.assertAlmostEqual(ce.contrast('#123456', '#123456'), 1.0)

    def test_theme_roles_are_read_from_their_own_rules(self):
        css = (pathlib.Path(__file__).resolve().parent / 'report-theme.css').read_text(encoding='utf-8')
        self.assertEqual(ce.check_contrast(ce.CONTRAST_PAIRS, css)[1], [])
        for old, new, role in (
                ('--ink:#dce7e3', '--ink:#333f3b', '正文'),
                ('svg text{fill:#d1e8d9}', 'svg text{fill:#40584a}', '图中强调模块')):
            self.assertIn(old, css)
            issues = ce.check_contrast(ce.CONTRAST_PAIRS, css.replace(old, new, 1))[1]
            self.assertIn(role + ': insufficient dark text contrast', issues)
        self.assertIn('color:#dce7e3', css)  # the old --ink colour is still used elsewhere
        dim = ':root[data-theme="dark"] th{color:#25362d}'
        self.assertIn('表头: insufficient dark text contrast', ce.check_contrast(ce.CONTRAST_PAIRS, css + dim)[1])
        self.assertEqual(ce.check_contrast(ce.CONTRAST_PAIRS, css + '@media print{' + dim + '}')[1], [])

    def test_good_pair_in_css_passes(self):
        records, issues = check_contrast([('正文', '#ffffff', '#000000')], 'body{color:#ffffff;background:#000000}')
        self.assertEqual(issues, [])
        self.assertEqual(round(records[0]['ratio'], 2), 21.0)

    def test_low_contrast_is_reported(self):
        records, issues = check_contrast([('暗淡', '#777777', '#666666')], 'a{color:#777777;background:#666666}')
        self.assertTrue(any('insufficient dark text contrast' in i for i in issues), issues)
        self.assertLess(records[0]['ratio'], 4.5)

    def test_colour_missing_from_css_is_reported(self):
        _, issues = check_contrast([('正文', '#ffffff', '#000000')], 'body{color:#ffffff}')
        self.assertTrue(any('differs from theme' in i for i in issues), issues)
        self.assertFalse(any('insufficient' in i for i in issues), issues)


@unittest.skipIf(ce is None, f'check_enhancements could not be imported: {_import_error!r}')
class GeometryTest(unittest.TestCase):
    def test_straight_edges_between_modules_pass(self):
        nodes, edges, issues = check_geometry(svg_text(*STRAIGHT))
        self.assertEqual((nodes, edges), (3, 2))
        self.assertFalse(any('crosses a module' in i or 'diagonal edge' in i for i in issues), issues)

    def test_edge_through_a_module_is_reported(self):
        _, edges, issues = check_geometry(svg_text(*STRAIGHT, ('x', 'M-50 25 L150 25')))
        self.assertEqual(edges, 3)
        self.assertTrue(any('crosses a module' in i for i in issues), issues)
        self.assertFalse(any('diagonal edge' in i for i in issues), issues)

    def test_vertical_edge_through_a_module_is_reported(self):
        _, _, issues = check_geometry(svg_text(('y', 'M250 -40 L250 120')))
        self.assertTrue(any('crosses a module' in i for i in issues), issues)

    def test_diagonal_edge_is_reported(self):
        _, _, issues = check_geometry(svg_text(*STRAIGHT, ('d', 'M300 50 L350 200')))
        self.assertTrue(any('diagonal edge' in i for i in issues), issues)
        self.assertFalse(any('crosses a module' in i for i in issues), issues)


@unittest.skipIf(ce is None, f'check_enhancements could not be imported: {_import_error!r}')
class LogoTest(unittest.TestCase):
    def test_matching_ids_have_no_coverage_issue(self):
        issues = check_logos([logo_record(k) for k in DETAIL])
        self.assertFalse(any('coverage mismatch' in i.lower() for i in issues), issues)

    def test_wrong_count_is_reported(self):
        issues = check_logos([logo_record(k) for k in list(DETAIL)[:-1]])
        self.assertTrue(any('coverage mismatch' in i.lower() for i in issues), issues)

    def test_wrong_id_set_is_reported(self):
        issues = check_logos([logo_record(k) for k in list(DETAIL)[:-1]] + [logo_record('not-a-profile')])
        self.assertTrue(any('coverage mismatch' in i.lower() for i in issues), issues)


@unittest.skipIf(ce is None, f'check_enhancements could not be imported: {_import_error!r}')
class SvgAssetTest(unittest.TestCase):
    def check_style(self, style):
        raw = (f'<svg xmlns="{SVG_NS}"><title>t</title><style>{style}</style></svg>').encode()
        record = logo_record('A01', raw)
        record['mime_type'] = 'image/svg+xml'
        return ce.check_logo_asset(record, raw, '')

    def test_remote_svg_styles_include_protocol_relative_urls(self):
        for style in ('a{fill:url(//cdn.example.com/paint.svg#p)}',
                      'a{fill:url(http://cdn.example.com/paint.svg#p)}',
                      'a{fill:url("https://cdn.example.com/paint.svg#p")}',
                      '@import "//cdn.example.com/style.css";'):
            with self.subTest(style=style):
                self.assertIn('A01: remote SVG style', self.check_style(style))

    def test_local_and_data_svg_styles_are_allowed(self):
        for style in ('a{fill:url(#paint)}', 'a{fill:url(images/paint.svg#p)}',
                      'a{fill:url(data:image/svg+xml;base64,AA==)}'):
            with self.subTest(style=style):
                self.assertNotIn('A01: remote SVG style', self.check_style(style))


@unittest.skipIf(ce is None, f'check_enhancements could not be imported: {_import_error!r}')
class MainTest(unittest.TestCase):
    def test_main_writes_report_and_exit_code_matches_issues(self):
        written = {}

        def capture(self, text, *args, **kwargs):
            written[self] = text
            return len(text)
        code = None
        with mock.patch.object(pathlib.Path, 'write_text', capture), contextlib.redirect_stdout(io.StringIO()) as out:
            try:
                code = ce.main()
            except SystemExit as exit_:
                code = exit_.code
        targets = [p for p in written if p.as_posix().endswith('research/qa/enhancements-check.json')]
        self.assertEqual(len(targets), 1, list(written))
        result = json.loads(written[targets[0]])
        for key in ('logos', 'dark_text_contrast', 'geometry', 'issues'):
            self.assertIn(key, result)
        self.assertEqual(bool(code), bool(result['issues']))
        self.assertIn('"issues"', out.getvalue())


if __name__ == '__main__':
    unittest.main()
