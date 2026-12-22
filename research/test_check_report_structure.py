"""Tests for the static report-structure check, run on hand-written Markdown / HTML / SVG.

The refactor leaves the function names to the implementer; each check is looked up under a short
list of candidate names (see the *_NAMES tuples below). Profile tiers are mocked so the fixtures do
not depend on which tools are currently focus profiles.
"""
import contextlib, inspect, io, json, pathlib, re, sys, tempfile, unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
ROOT = HERE.parent
SCRIPT = HERE / 'check_report_structure.py'
OUTPUT = ROOT / 'research/qa/report-structure-check.json'

PROFILE_NAMES = ('check_profile', 'check_one_profile', 'check_single_profile', 'profile_check')
SCAN_NAMES = ('scan_profiles', 'check_profiles', 'scan_profile_texts', 'collect_profiles')
HTML_NAMES = ('check_html', 'check_page', 'check_reading_html', 'parse_html')
SVG_NAMES = ('check_svgs', 'check_svg', 'check_svg_files', 'check_figures')

# Importing must not read or write files; record any attempt and refuse it, so a module that
# still does its work at import time fails these tests instead of rewriting research/qa/.
_io_calls = []


def _refuse(kind):
    def refuse(*args, **kwargs):
        _io_calls.append((kind, args))
        raise RuntimeError(f'{kind} must not run on import')
    return refuse


_import_stdout = io.StringIO()
with mock.patch.object(pathlib.Path, 'read_text', _refuse('Path.read_text')), \
        mock.patch.object(pathlib.Path, 'write_text', _refuse('Path.write_text')), \
        contextlib.redirect_stdout(_import_stdout):
    try:
        import check_report_structure as crs
        _import_error = None
    except BaseException as error:  # the module still reads/writes (or exits) at import time
        crs, _import_error = None, error

FULL = ['定位与设计理念', '工作原理与架构图', '能力、状态与边界', '从安装到完成第一个任务',
        '典型任务与验收方法', '模型搭配、适用方向与取舍', '资料依据与继续阅读']
SHORT = ['定位与设计理念', '工作原理与架构图', '能力、状态与边界', '资料依据与继续阅读']
FOCUS_KEYS = {'A01'}
FIGURES = {'A01': ['figures/profiles/A01.svg', 'figures/profiles/A01-detail.svg'],
           'B01': ['figures/profiles/B01.svg']}

FOCUS_BODY = '''
### 定位与设计理念

终端里的编码代理，见[官方文档](https://example.com/a01/docs)。

### 工作原理与架构图

![总览](figures/profiles/A01.svg)

![细节](figures/profiles/A01-detail.svg)

#### 深入一层：一次任务的内部

**沿着一次任务看数据怎样走。** 先读仓库，再改文件。

**与相近工具的实质差别。** 权限在本地。

### 能力、状态与边界

| 项 | 说明 |
|---|---|
| 状态 | 活跃 |

| 项 | 说明 |
|---|---|
| 权限 | 逐次确认 |

### 从安装到完成第一个任务

1. 安装：

```bash
npm install -g example-agent
```

2. 登录。
3. 进入仓库。
4. 下达任务。
5. 检查改动。

### 典型任务与验收方法

| 任务 | 验收 |
|---|---|
| 修测试 | 测试通过 |

### 模型搭配、适用方向与取舍

按任务选模型。

### 资料依据与继续阅读

- [发布说明](https://example.com/a01/release)
'''

SHORT_BODY = '''
*简档：只保留定位、原理、边界与资料。*

### 定位与设计理念

一个编辑器插件，见[官方](https://example.com/b01)。

### 工作原理与架构图

![总览](figures/profiles/B01.svg)

### 能力、状态与边界

| 项 | 说明 |
|---|---|
| 状态 | 活跃 |

### 资料依据与继续阅读

- [仓库](https://example.com/b01/repo)
'''

GOOD_SVG = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 400">
<title>示意图</title><text font-size="15">读取仓库</text><text font-size="12">很长很长很长很长很长很长很长很长很长很长</text></svg>'''
UNTITLED_SVG = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><text font-size="15">短</text></svg>'''
OVERFLOW_SVG = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">
<title>溢出</title><text font-size="15">这是一个非常非常非常非常非常长的节点标签文字</text></svg>'''


def _find(names):
    for name in names:
        fn = getattr(crs, name, None)
        if callable(fn):
            return fn
    raise AssertionError(f'check_report_structure has none of {names}')


def _str_lists(value):
    """Lists of strings anywhere in a (tuple) return value; dicts are searched under 'issues'."""
    if isinstance(value, dict):
        return _str_lists(value['issues']) if 'issues' in value else []
    if isinstance(value, list) and all(isinstance(x, str) for x in value):
        return [value]
    if isinstance(value, tuple):
        return [lst for item in value for lst in _str_lists(item)]
    return []


def _issues(value):
    lists = _str_lists(value)
    if len(lists) != 1:
        raise AssertionError(f'cannot tell the issue list apart in {value!r}')
    return lists[0]


def _count(value, name):
    items = value if isinstance(value, tuple) else (value,)
    for item in items:
        if isinstance(item, dict) and name in item:
            return item[name]
        if not isinstance(item, (dict, list, str)) and hasattr(item, name):
            return getattr(item, name)
    raise AssertionError(f'no {name!r} count in {value!r}')


def _call(fn, first, root, directory=None, files=None):
    """Fill the required parameters by name: the first gets `first`, roots/dirs get paths, rest []."""
    args = []
    params = [p for p in inspect.signature(fn).parameters.values()
              if p.default is p.empty and p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
    for i, p in enumerate(params):
        name = p.name.lower()
        if 'root' in name:
            args.append(root)
        elif directory is not None and ('dir' in name or 'folder' in name):
            args.append(directory)
        elif i == 0:
            args.append(first if files is None else files)
        else:
            args.append([])
    return fn(*args)


class Base(unittest.TestCase):
    def setUp(self):
        if crs is None:
            self.fail(f'importing check_report_structure read or wrote files: {_import_error!r}')
        patches = [
            ('is_focus', lambda key: key in FOCUS_KEYS),
            ('expected_headings', lambda key: FULL if key in FOCUS_KEYS else SHORT),
            ('expected_figures', lambda key: FIGURES.get(key, [f'figures/profiles/{key}.svg'])),
        ]
        for name, fake in patches:
            p = mock.patch.object(crs, name, fake, create=True)
            p.start()
            self.addCleanup(p.stop)
        import profile_architecture, profile_tiers
        for module, name, fake in ((profile_tiers, 'is_focus', patches[0][1]),
                                   (profile_tiers, 'headings', patches[1][1]),
                                   (profile_architecture, 'expected_figures', patches[2][1])):
            p = mock.patch.object(module, name, fake)
            p.start()
            self.addCleanup(p.stop)


class ImportAndEntry(Base):
    def test_import_reads_and_writes_nothing(self):
        self.assertEqual(_io_calls, [])
        self.assertEqual(_import_stdout.getvalue(), '')
        self.assertTrue(callable(crs.main))

    def test_script_keeps_main_guard(self):
        source = SCRIPT.read_text(encoding='utf-8')
        guard = re.search(r'''(?m)^if __name__ *== *['"]__main__['"] *:''', source)
        self.assertIsNotNone(guard, 'check_report_structure.py lost its __main__ entry point')

    def test_main_writes_consistent_json_and_exit_code(self):
        writes = []

        def capture(self, data, *args, **kwargs):
            writes.append((self, data))
            return len(data)

        out = io.StringIO()
        with mock.patch.object(pathlib.Path, 'write_text', capture), contextlib.redirect_stdout(out):
            try:
                code = crs.main()
            except SystemExit as stop:
                code = stop.code
        self.assertEqual([path.resolve() for path, _ in writes], [OUTPUT.resolve()])
        result = json.loads(writes[0][1])
        self.assertTrue(writes[0][1].endswith('\n'))
        self.assertEqual(result['profiles'], len(result['profile_coverage']))
        self.assertIsInstance(result['issues'], list)
        printed = json.loads(out.getvalue())
        self.assertNotIn('profile_coverage', printed)
        self.assertNotIn('svg_checks', printed)
        self.assertEqual(printed['issues'], result['issues'])
        self.assertEqual(bool(code), bool(result['issues']))


class FocusProfile(Base):
    def check(self, body, key='A01', title='示例代理'):
        return _find(PROFILE_NAMES)(key, title, body)

    def test_good_focus_profile_has_no_issues_and_full_stats(self):
        result = self.check(FOCUS_BODY)
        self.assertEqual(_issues(result), [])
        stats = next(x for x in result if isinstance(x, dict))
        self.assertEqual(stats['id'], 'A01')
        self.assertEqual(stats['tier'], 'focus')
        self.assertEqual(stats['title'], '示例代理')
        self.assertEqual(stats['sections'], 7)
        self.assertEqual(stats['diagrams'], 2)
        self.assertEqual(stats['tables'], 3)
        self.assertEqual(stats['steps'], 5)
        self.assertEqual(stats['code_blocks'], 1)
        self.assertEqual(stats['cited_sources'], 2)

    def test_heading_order_is_reported(self):
        body = FOCUS_BODY.replace('### 定位与设计理念', '### TMP').replace(
            '### 工作原理与架构图', '### 定位与设计理念').replace('### TMP', '### 工作原理与架构图')
        issues = _issues(self.check(body))
        self.assertTrue(any(i.startswith('A01: inconsistent section structure') for i in issues), issues)

    def test_missing_figure_is_reported(self):
        body = FOCUS_BODY.replace('![细节](figures/profiles/A01-detail.svg)', '')
        self.assertIn('A01: missing diagram/table/steps/example/source', _issues(self.check(body)))

    def test_four_steps_are_reported(self):
        body = FOCUS_BODY.replace('5. 检查改动。\n', '')
        self.assertIn('A01: missing diagram/table/steps/example/source', _issues(self.check(body)))

    def test_each_lower_level_sentence_is_required(self):
        for marker in ('#### 深入一层：', '**沿着一次任务看数据怎样走。**', '**与相近工具的实质差别。**'):
            with self.subTest(marker=marker):
                issues = _issues(self.check(FOCUS_BODY.replace(marker, '')))
                self.assertIn('A01: missing lower-level architecture explanation', issues)
        self.assertNotIn('A01: missing lower-level architecture explanation', _issues(self.check(FOCUS_BODY)))


class ShortProfile(Base):
    def check(self, body):
        return _find(PROFILE_NAMES)('B01', '示例插件', body)

    def test_good_short_profile_has_no_issues(self):
        result = self.check(SHORT_BODY)
        self.assertEqual(_issues(result), [])
        stats = next(x for x in result if isinstance(x, dict))
        self.assertEqual(stats['tier'], 'short')
        self.assertEqual((stats['steps'], stats['code_blocks'], stats['diagrams']), (0, 0, 1))

    def test_missing_scope_note_is_reported(self):
        body = SHORT_BODY.replace('*简档：只保留定位、原理、边界与资料。*\n', '')
        self.assertIn('B01: short profile lacks its scope note', _issues(self.check(body)))

    def test_code_block_is_reported(self):
        body = SHORT_BODY + '\n```bash\nexample run\n```\n'
        self.assertIn('B01: short profile still carries commands or model routes', _issues(self.check(body)))

    def test_model_route_placeholder_is_reported(self):
        body = SHORT_BODY + '\n推荐 {{m:fast}}。\n'
        self.assertIn('B01: short profile still carries commands or model routes', _issues(self.check(body)))


class ScanProfiles(Base):
    TEXT = '# 03 测试章\n\n## A01 示例代理\n' + FOCUS_BODY + '\n## B01 示例插件\n' + SHORT_BODY

    def scan(self, texts):
        return _find(SCAN_NAMES)(texts)

    def test_profiles_are_collected_in_order(self):
        result = self.scan([self.TEXT])
        profiles = next(x for x in result if isinstance(x, list) and x and isinstance(x[0], dict))
        self.assertEqual([(p['id'], p['tier'], p['title']) for p in profiles],
                         [('A01', 'focus', '示例代理'), ('B01', 'short', '示例插件')])
        issues = _issues(result)
        self.assertFalse([i for i in issues if i.startswith(('A01:', 'B01:'))], issues)
        self.assertIn('Expected 58 profiles, found 2', issues)
        self.assertNotIn('Duplicate profile ID', issues)

    def test_profile_issues_and_duplicates_are_reported(self):
        bad = self.TEXT.replace('*简档：只保留定位、原理、边界与资料。*\n', '')
        issues = _issues(self.scan([bad, bad]))
        self.assertIn('B01: short profile lacks its scope note', issues)
        self.assertIn('Duplicate profile ID', issues)


class HtmlChecks(Base):
    ANCHOR_ISSUE = 'Duplicate IDs, broken anchors, or remote asset dependency'

    def check(self, page):
        with tempfile.TemporaryDirectory() as tmp:
            return _call(_find(HTML_NAMES), page, pathlib.Path(tmp))

    def test_clean_page_has_no_anchor_or_placeholder_issue(self):
        page = '<p id="here">x</p><p id="中">y</p><a href="#here">a</a><a href="#%E4%B8%AD">b</a>'
        issues = _issues(self.check(page))
        self.assertNotIn(self.ANCHOR_ISSUE, issues)
        self.assertNotIn('Unresolved source reference', issues)
        self.assertNotIn('Unresolved volatile-fact placeholder', issues)

    def test_duplicate_id_is_reported(self):
        result = self.check('<p id="dup-anchor-x">a</p><p id="dup-anchor-x">b</p>')
        self.assertIn(self.ANCHOR_ISSUE, _issues(result))
        self.assertIn('dup-anchor-x', repr(result))

    def test_broken_anchor_is_reported(self):
        result = self.check('<p id="here">a</p><a href="#nowhere-anchor">b</a>')
        self.assertIn(self.ANCHOR_ISSUE, _issues(result))
        self.assertIn('#nowhere-anchor', repr(result))

    def test_remote_asset_is_reported(self):
        result = self.check('<img src="https://cdn.example.com/remote.png" alt="">')
        self.assertIn(self.ANCHOR_ISSUE, _issues(result))
        self.assertIn('https://cdn.example.com/remote.png', repr(result))

    def test_remote_link_srcset_and_poster_assets_are_reported(self):
        cases = (
            ('<link rel="stylesheet" href="//cdn.example.com/site.css">', '//cdn.example.com/site.css'),
            ('<link rel="preload" href="https://cdn.example.com/font.woff2">', 'https://cdn.example.com/font.woff2'),
            ('<link rel="icon" href="http://cdn.example.com/icon.png">', 'http://cdn.example.com/icon.png'),
            ('<link rel="manifest" href="//cdn.example.com/site.webmanifest">', '//cdn.example.com/site.webmanifest'),
            ('<img srcset="//cdn.example.com/a.png 1x, https://cdn.example.com/b.png 2x">', '//cdn.example.com/a.png'),
            ('<video poster="//cdn.example.com/poster.png"></video>', '//cdn.example.com/poster.png'),
            ('<script src="//cdn.example.com/site.js"></script>', '//cdn.example.com/site.js'),
        )
        for fragment, url in cases:
            with self.subTest(fragment=fragment):
                result = self.check(fragment)
                self.assertIn(self.ANCHOR_ISSUE, _issues(result))
                self.assertIn(url, repr(result))

    def test_canonical_and_local_or_data_resources_are_allowed(self):
        page = ('<link rel="canonical" href="https://example.com/page">'
                '<link rel="stylesheet" href="site.css">'
                '<img src="local.png" srcset="data:image/png;base64,AA== 1x, local@2x.png 2x">'
                '<video poster="poster.png"></video>')
        self.assertNotIn(self.ANCHOR_ISSUE, _issues(self.check(page)))

    def test_unresolved_placeholders_are_reported(self):
        self.assertIn('Unresolved source reference', _issues(self.check('<p>见 {{src:abc}}</p>')))
        self.assertIn('Unresolved volatile-fact placeholder', _issues(self.check('<p>用 {{m:fast}}</p>')))
        self.assertIn('Unresolved volatile-fact placeholder',
                      _issues(self.check('<p>见 {{bench:pilot-2.totals}}</p>')))

    def test_chapters_and_diagrams_are_counted(self):
        page = ('<section class="chapter"><figure class="diagram wide"></figure><table></table></section>'
                '<section class="chapter"></section>')
        result = self.check(page)
        self.assertEqual(_count(result, 'chapters'), 2)
        self.assertEqual(_count(result, 'diagrams'), 1)
        self.assertIn('Unexpected chapter/diagram count', _issues(result))


class SvgChecks(Base):
    def check(self, files):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            directory = root / 'report/figures/profiles'
            directory.mkdir(parents=True)
            paths = []
            for name, text in sorted(files.items()):
                (directory / name).write_text(text, encoding='utf-8')
                paths.append(directory / name)
            return _call(_find(SVG_NAMES), None, root, directory=directory, files=paths)

    def test_good_svg_has_no_issue(self):
        result = self.check({'good.svg': GOOD_SVG})
        self.assertEqual(_issues(result), [])
        checks = next(x for x in result if isinstance(x, list) and x and isinstance(x[0], dict))
        self.assertEqual(checks, [{'file': 'good.svg', 'viewBox': '0 0 800 400', 'accessible_title': True}])

    def test_missing_title_is_reported(self):
        result = self.check({'untitled.svg': UNTITLED_SVG})
        self.assertIn('Missing accessible SVG title: untitled.svg', _issues(result))
        self.assertIn("'accessible_title': False", repr(result))

    def test_long_node_label_is_reported(self):
        issues = _issues(self.check({'long.svg': OVERFLOW_SVG}))
        self.assertTrue(any(re.match(r'long\.svg: node label may overflow \(\d+\.\dpx\): ', i) for i in issues), issues)


if __name__ == '__main__':
    unittest.main()
