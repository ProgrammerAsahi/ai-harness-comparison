"""Tests for the reading-site checker, run on a hand-written mini site in a temp directory.

The checker's helper functions are free to be named anything, so the behaviour tests drive
main() on a copy of the script placed in a temporary repo root (ROOT follows __file__) and
look only at the issues relevant to each case.
"""
import contextlib, importlib.util, io, json, pathlib, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# Importing must not read or write files; guard it so a module that still does its checks
# at import fails these tests instead of rewriting research/qa/site-check.json.
_reads, _writes = [], []


def _no_read(self, *args, **kwargs):
    _reads.append(self)
    raise RuntimeError('files must not be read on import')


def _no_write(self, *args, **kwargs):
    _writes.append(self)
    raise RuntimeError('files must not be written on import')


with mock.patch.object(pathlib.Path, 'read_text', _no_read), \
        mock.patch.object(pathlib.Path, 'write_text', _no_write), \
        contextlib.redirect_stdout(io.StringIO()):
    try:
        import check_site as cs
        _import_error = None
    except BaseException as error:  # the module still does its work at import time
        cs, _import_error = None, error

BOOK = 'AI-Harness调研报告.html'
# Generated coverage targets (58 tools / 72 pages) cannot hold for a mini site.
COVERAGE = 'Unexpected page coverage'

TOOL_BODY = '''<h3 id="b01-positioning">定位与设计理念</h3>
<p>定位正文：编辑器里的代理。</p>
<h3 id="b01-architecture">工作原理与架构图</h3>
<p>架构正文。</p>
<h3 id="b01-capabilities">能力、状态与边界</h3>
<table><tr><td>能力表</td></tr></table>
<h3 id="b01-references">资料依据与继续阅读</h3>
<p>资料正文。</p>
'''


def chrome(prefix, body):
    return (f'<!doctype html><html><head><script src="{prefix}site-assets/navigation.js"></script></head><body>'
            '<button id="theme-toggle">主题</button>\n' + body +
            '\n<dialog id="site-search"><h2 id="search-title">搜索</h2></dialog></body></html>\n')


def tool_page(body=TOOL_BODY):
    page_body = body
    for old, new in (('<h3', '<h2'), ('</h3>', '</h2>')):
        page_body = page_body.replace(old, new)
    return chrome('../', '<section class="chapter" data-chapter="b01">\n'
                  '<h1 id="tool-b01" class="tool-heading">B01 示例工具</h1>\n' + page_body + '</section>')


def default_files():
    book = ('<html><body>\n<section class="chapter" data-chapter="chapter-1">\n<h1 id="chapter-1">从零理解</h1>\n'
            '<h2 id="chapter-1-example">先用一个例子讲清楚</h2>\n<p>第一章正文。</p>\n'
            '<a href="b01.html#b01-positioning">工具</a>\n</section>\n'
            '<section class="chapter">\n<p><a id="b01"></a></p>\n'
            '<h2 id="tool-b01">B01 示例工具</h2>\n' + TOOL_BODY + '</section>\n</body></html>\n')
    manifest = {
        'pages': [
            {'file': 'index.html', 'id': 'home', 'title': '首页', 'kind': 'home'},
            {'file': 'read/basics.html', 'id': 'chapter-1', 'title': '从零理解', 'kind': 'chapter'},
            {'file': 'read/b01.html', 'id': 'b01', 'title': 'B01 示例工具', 'kind': 'tool'},
        ],
        'routes': {
            'chapter-1': 'read/basics.html#chapter-1',
            'chapter-1-example': 'read/basics.html#chapter-1-example',
            'b01': 'read/b01.html#tool-b01',
            'tool-b01': 'read/b01.html#tool-b01',
            'b01-positioning': 'read/b01.html#b01-positioning',
            'b01-architecture': 'read/b01.html#b01-architecture',
            'b01-capabilities': 'read/b01.html#b01-capabilities',
            'b01-references': 'read/b01.html#b01-references',
            'chapter-1-h1': 'read/basics.html#chapter-1-example',
        },
    }
    legacy = {'anchors': {
        'chapter-1-h1': {'chapter': 'chapter-1', 'depth': 2, 'tool': None, 'parent': None,
                         'text': '先用一个例子讲清楚', 'source': 'abc1234'},
    }}
    records = [
        {'url': 'read/basics.html#chapter-1-example', 'title': '先用一个例子讲清楚'},
        {'url': 'read/b01.html#b01-capabilities', 'title': '能力、状态与边界'},
    ]
    return {
        BOOK: book,
        'index.html': chrome('', '<h1 id="home-title">首页</h1>\n<a href="read/basics.html#chapter-1">第一章</a>'),
        'read/basics.html': chrome('../', '<section class="chapter">\n<h1 id="chapter-1">从零理解</h1>\n'
                                   '<h2 id="chapter-1-example">先用一个例子讲清楚</h2>\n<p>第一章正文。</p>\n'
                                   '<a href="b01.html#b01-positioning">工具</a>\n</section>'),
        'read/b01.html': tool_page(),
        'research/site-manifest.json': manifest,
        'research/legacy-anchors.json': legacy,
        'site-assets/search-index.js': records,
        'site-assets/navigation.js': '// navigation\n',
        'site-assets/reading.css': ('body{margin:0}\n@media(max-width:740px){body{font-size:16px}}\n'
                                    ':root[data-theme="dark"]{color-scheme:dark}\n'),
    }


def write_site(root, files):
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if name.endswith('search-index.js'):
            content = 'globalThis.HARNESS_SEARCH=' + json.dumps(content, ensure_ascii=False) + ';\n'
        elif not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False, indent=1) + '\n'
        path.write_text(content)
    (root / 'research/qa').mkdir(parents=True, exist_ok=True)
    for script in ('check_site.py', 'profile_tiers.py'):
        shutil.copy(HERE / script, root / 'research' / script)


class ImportHasNoSideEffects(unittest.TestCase):
    def test_import_reads_and_writes_nothing(self):
        self.assertIsNone(_import_error, f'importing check_site did work at import time: {_import_error!r}')
        self.assertEqual(_reads, [])
        self.assertEqual(_writes, [])
        self.assertTrue(callable(cs.main))

    def test_entry_point_kept(self):
        source = (HERE / 'check_site.py').read_text()
        self.assertTrue('if __name__ == "__main__":' in source or "if __name__ == '__main__':" in source,
                        'check_site.py has no __main__ entry point')


class MiniSite(unittest.TestCase):
    """Runs main() of a copy of the checker whose ROOT is a temporary mini repo."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.files = default_files()

    def check(self):
        write_site(self.root, self.files)
        script = self.root / 'research/check_site.py'
        spec = importlib.util.spec_from_file_location(f'check_site_copy_{id(self)}', script)
        module = importlib.util.module_from_spec(spec)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            try:
                spec.loader.exec_module(module)
            except BaseException as error:
                self.fail(f'loading check_site ran the checks at import time: {error!r}')
            self.assertTrue(callable(getattr(module, 'main', None)), 'check_site has no main()')
            try:
                module.main()
            except SystemExit:
                pass
        self.printed = out.getvalue()
        report = self.root / 'research/qa/site-check.json'
        self.assertTrue(report.exists(), 'main() did not write research/qa/site-check.json')
        self.result = json.loads(report.read_text())
        return self.result['issues']

    def relevant(self, issues):
        return [i for i in issues if i != COVERAGE]

    def assertIssue(self, issues, *parts):
        hits = [i for i in issues if all(p in i for p in parts)]
        self.assertTrue(hits, f'no issue mentioning {parts!r} in {issues!r}')

    def test_clean_site_has_no_issues(self):
        self.assertEqual(self.relevant(self.check()), [])

    def test_clean_site_summary_counts(self):
        self.check()
        self.assertEqual(self.result['pages'], 3)
        self.assertEqual(self.result['tool_pages'], 1)
        self.assertEqual(self.result['search_records'], 2)
        self.assertEqual(self.result['old_positional_anchors'], 1)
        self.assertEqual(self.result['tables'], 1)
        self.assertEqual(set(self.result['page_sha256']), {'index.html', 'read/basics.html', 'read/b01.html'})
        printed = json.loads(self.printed)
        self.assertNotIn('page_sha256', printed)
        self.assertEqual(printed['issues'], self.result['issues'])

    def test_route_to_missing_anchor(self):
        self.files['research/site-manifest.json']['routes']['b01-references'] = 'read/b01.html#no-such-id'
        self.assertIssue(self.check(), 'b01-references')

    def test_book_anchor_without_route(self):
        del self.files['research/site-manifest.json']['routes']['b01-architecture']
        issues = self.check()
        self.assertIssue(issues, 'b01-architecture')
        self.assertFalse([i for i in issues if 'b01-positioning' in i])

    def test_book_tool_anchor_without_route(self):
        del self.files['research/site-manifest.json']['routes']['b01']
        self.assertIssue(self.check(), 'b01')

    def test_legacy_anchor_falls_back_by_heading_text(self):
        # The positional ID was renamed but still routes to the heading with the same text.
        self.files['research/legacy-anchors.json']['anchors']['chapter-1-h2'] = {
            'chapter': 'chapter-1', 'depth': 2, 'tool': None, 'parent': None,
            'text': '先用一个例子讲清楚', 'source': 'abc1234'}
        self.files['research/site-manifest.json']['routes']['chapter-1-h2'] = 'read/basics.html#chapter-1-example'
        issues = self.check()
        self.assertFalse([i for i in issues if 'chapter-1-h2' in i], issues)

    def test_legacy_anchor_with_other_heading_text_is_reported(self):
        self.files['research/legacy-anchors.json']['anchors']['chapter-1-h2'] = {
            'chapter': 'chapter-1', 'depth': 2, 'tool': None, 'parent': None,
            'text': '已经删掉的小节', 'source': 'abc1234'}
        self.files['research/site-manifest.json']['routes']['chapter-1-h2'] = 'read/basics.html#chapter-1-example'
        self.assertIssue(self.check(), 'chapter-1-h2')

    def test_legacy_anchor_without_route_is_reported(self):
        self.files['research/legacy-anchors.json']['anchors']['chapter-1-h3'] = {
            'chapter': 'chapter-1', 'depth': 2, 'tool': None, 'parent': None,
            'text': '先用一个例子讲清楚', 'source': 'abc1234'}
        self.assertIssue(self.check(), 'chapter-1-h3')

    def test_tool_page_text_differs_from_book(self):
        self.files['read/b01.html'] = tool_page(TOOL_BODY.replace('架构正文。', '架构正文被改写了。'))
        self.assertIssue(self.check(), 'b01')

    def test_tool_page_text_missing_paragraph(self):
        self.files['read/b01.html'] = tool_page(TOOL_BODY.replace('<p>资料正文。</p>\n', ''))
        self.assertIssue(self.check(), 'b01')

    def test_tool_page_whitespace_only_difference_is_fine(self):
        self.files['read/b01.html'] = tool_page(TOOL_BODY.replace('<p>架构正文。</p>', '<p>架构正文。</p>\n\n   '))
        self.assertEqual(self.relevant(self.check()), [])

    def test_chapter_page_text_missing_paragraph(self):
        self.files['read/basics.html'] = self.files['read/basics.html'].replace('<p>第一章正文。</p>\n', '')
        self.assertIssue(self.check(), 'Chapter text changed/lost', 'chapter-1')

    def test_search_record_to_missing_anchor(self):
        self.files['site-assets/search-index.js'].append({'url': 'read/basics.html#gone', 'title': 'x'})
        self.assertIssue(self.check(), 'read/basics.html#gone')

    def test_search_record_to_missing_page(self):
        self.files['site-assets/search-index.js'].append({'url': 'read/nowhere.html#chapter-1', 'title': 'x'})
        self.assertIssue(self.check(), 'read/nowhere.html#chapter-1')

    def test_local_links_cannot_leave_root(self):
        original = self.files['index.html']
        for url in ('../../outside.md', '/absolute/outside.md'):
            with self.subTest(url=url):
                self.files['index.html'] = original.replace(
                    '<h1 id="home-title">', f'<a href="{url}">越界</a><h1 id="home-title">')
                self.assertIssue(self.check(), 'index.html: outside root', url)

    def test_css_without_mobile_media_query(self):
        self.files['site-assets/reading.css'] = ':root[data-theme="dark"]{color-scheme:dark}\n'
        self.assertIssue(self.check(), 'CSS')

    def test_css_without_dark_theme_rule(self):
        self.files['site-assets/reading.css'] = '@media(max-width:740px){body{font-size:16px}}\n'
        self.assertIssue(self.check(), 'CSS')

    def test_css_remote_dependencies_are_reported(self):
        valid = self.files['site-assets/reading.css']
        for rule in ('@import "local.css";', 'a{background:url(http://cdn.example.com/a.png)}',
                     'a{background:url(https://cdn.example.com/a.png)}',
                     'a{background:url(//cdn.example.com/a.png)}'):
            with self.subTest(rule=rule):
                self.files['site-assets/reading.css'] = valid + rule + '\n'
                self.assertIssue(self.check(), 'Remote CSS dependency')

    def test_css_local_and_data_urls_are_allowed(self):
        self.files['site-assets/reading.css'] += (
            'a{background:url(images/a.png)}\n'
            'b{background:url("data:image/png;base64,AA==")}\n')
        self.assertEqual(self.relevant(self.check()), [])


class RunByFileName(unittest.TestCase):
    """build_project.py and npm run check run the script by file name; keep that working."""

    def test_script_writes_report_and_exits_nonzero_on_issues(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            files = default_files()
            files['site-assets/reading.css'] = 'body{}\n'
            write_site(root, files)
            done = subprocess.run([sys.executable, str(root / 'research/check_site.py')],
                                  capture_output=True, text=True, cwd=tmp)
            self.assertEqual(done.returncode, 1, done.stderr)
            report = json.loads((root / 'research/qa/site-check.json').read_text())
            self.assertTrue(any('CSS' in i for i in report['issues']))
            self.assertEqual(json.loads(done.stdout)['issues'], report['issues'])


if __name__ == '__main__':
    unittest.main()
