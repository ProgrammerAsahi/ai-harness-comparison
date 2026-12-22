"""Tests for the report check, run on hand-written Markdown in temporary directories.

The refactor leaves the function names to the implementer, so the per-file check and the
source-cache check are located by calling each module-level function with a small probe and
keeping the one whose result has the requested shape. Whole-run behaviour (counts, scenarios,
the written JSON, the exit code) goes through main() with the module's ROOT pointed at a
temporary tree. verify_source is always replaced by a fake; no real source cache is read.
"""
import contextlib, inspect, io, json, pathlib, re, sys, tempfile, unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
ROOT = HERE.parent
SCENARIO_FILE = '05-按场景选择组合.md'

# Importing must not read or write files; record any attempt and refuse it, so a module that
# still does its work at import time fails these tests instead of rewriting report-check.json.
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
        import check_report as cr
        _import_error = None
    except BaseException as error:  # the module still reads/writes (or exits) at import time
        cr, _import_error = None, error


def _functions():
    if cr is None:
        return []
    return [fn for name, fn in vars(cr).items()
            if inspect.isfunction(fn) and fn.__module__ == cr.__name__ and name != 'main']


def _try(fn, *args):
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            return True, fn(*args)
    except BaseException:
        return False, None


def _ints(value):
    """Flatten nested tuples/lists of ints (not bools) into a flat list, else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return [value]
    if isinstance(value, (tuple, list)):
        out = []
        for item in value:
            sub = _ints(item)
            if sub is None:
                return None
            out += sub
        return out
    return None


def _source_counts(result):
    """Normalise a source-check result to (issues, cited, cached, manifest_only) or None."""
    if not isinstance(result, (tuple, list)) or not result or not isinstance(result[0], list):
        return None
    issues, rest = result[0], result[1:]
    if len(rest) == 1 and isinstance(rest[0], dict):
        counts = {}
        for key, value in rest[0].items():
            low = key.lower()
            if 'manifest' in low:
                counts['manifest'] = value
            elif 'cached' in low or 'verified' in low:
                counts['cached'] = value
            elif 'cited' in low or 'source' in low:
                counts['cited'] = value
        if set(counts) != {'cited', 'cached', 'manifest'}:
            return None
        return issues, counts['cited'], counts['cached'], counts['manifest']
    numbers = _ints(list(rest))
    if numbers is None or len(numbers) != 3:
        return None
    return (issues, *numbers)


class FakeVerify:
    """Stand-in for source_records.verify_source with a scripted outcome per key."""

    def __init__(self, outcomes=None, default=False):
        self.outcomes, self.default, self.calls = outcomes or {}, default, []

    def __call__(self, key, path, require_cache=False):
        self.calls.append((key, path, require_cache))
        outcome = self.outcomes.get(key, self.default)
        if isinstance(outcome, BaseException):
            raise outcome
        if callable(outcome):
            return outcome(require_cache)
        return outcome


def _find_markdown_check(tmp):
    page = tmp / 'probe.md'
    text = '[缺](missing-probe.md)\n'
    for fn in _functions():
        ok, result = _try(fn, page, text)
        if (ok and isinstance(result, tuple) and len(result) == 2 and isinstance(result[0], list)
                and isinstance(result[1], int) and not isinstance(result[1], bool)
                and result[1] == 1 and any('missing-probe.md' in str(i) for i in result[0])):
            return fn
    return None


def _find_source_check():
    refs = [{'kind': 'pinned-source', 'key': 'probe', 'path': 'a.py', 'url': 'https://x.test/probe'}]
    for fn in _functions():
        ok, result = _try(fn, refs, '见 https://x.test/probe', False, FakeVerify(default=True))
        if ok and _source_counts(result) == ([], 1, 1, 0):
            return fn
    return None


class ImportTest(unittest.TestCase):
    def test_import_has_no_side_effects(self):
        self.assertIsNone(_import_error, f'import check_report failed: {_import_error!r}')
        self.assertEqual(_io_calls, [], 'import must not read or write files')
        self.assertEqual(_import_stdout.getvalue(), '', 'import must not print')

    def test_main_entry_point(self):
        self.assertIsNotNone(cr, 'check_report could not be imported')
        self.assertTrue(callable(getattr(cr, 'main', None)), 'check_report.main is missing')
        params = inspect.signature(cr.main).parameters
        self.assertIn('argv', params)
        self.assertIsNone(params['argv'].default)
        source = (HERE / 'check_report.py').read_text()
        self.assertRegex(source, r'(?m)^if __name__ *== *[\'"]__main__[\'"] *:')


class MarkdownCheckTest(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(cr, f'import check_report failed: {_import_error!r}')
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self.check = _find_markdown_check(self.tmp)
        self.assertIsNotNone(self.check, 'no function (path, text) -> (issues, local_links_checked)')

    def tearDown(self):
        self._tmp.cleanup()

    def run_check(self, text, name='page.md'):
        return self.check(self.tmp / name, text)

    def test_unresolved_placeholders(self):
        for token in ('{{doc:x}}', '{{src:x}}', '{{repo:x}}', '{{m:x}}', '{{date:x}}',
                      '{{table:x}}', '{{bench:pilot-2.totals}}'):
            with self.subTest(token=token):
                page = self.tmp / 'page.md'
                issues, _ = self.check(page, f'正文 {token} 结束\n')
                self.assertIn(f'{page}: unresolved source', issues)
        issues, _ = self.run_check('没有占位符 {{other:x}}\n')
        self.assertFalse(any('unresolved source' in i for i in issues))

    def test_local_links_cannot_leave_root(self):
        for url in ('../../outside.md', '/absolute/outside.md'):
            with self.subTest(url=url):
                issues, checked = self.run_check(f'[越界]({url})\n')
                self.assertEqual(checked, 1)
                self.assertIn(f'page.md: outside root {url}', issues)

    def test_unclosed_code_fence(self):
        page = self.tmp / 'page.md'
        issues, _ = self.check(page, '```\ncode\n```\n```python\nx\n')
        self.assertIn(f'{page}: unclosed code fence', issues)
        issues, _ = self.check(page, '```\ncode\n```\n')
        self.assertNotIn(f'{page}: unclosed code fence', issues)

    def test_missing_and_existing_local_links(self):
        (self.tmp / 'there.md').write_text('## part\n')
        (self.tmp / 'sub').mkdir()
        (self.tmp / 'sub/img.svg').write_text('<svg/>')
        text = '[有](there.md) [图](sub/img.svg) [带锚点](there.md#part) [缺](gone.md)\n'
        issues, checked = self.run_check(text)
        self.assertEqual(checked, 4)
        self.assertIn('page.md: missing gone.md', issues)
        self.assertFalse(any('there.md' in i or 'img.svg' in i for i in issues))

    def test_url_encoded_chinese_file_name(self):
        (self.tmp / '中文 资料.md').write_text('x')
        issues, checked = self.run_check(
            '[中文](%E4%B8%AD%E6%96%87%20%E8%B5%84%E6%96%99.md) [缺](%E7%BC%BA.md)\n')
        self.assertEqual(checked, 2)
        self.assertEqual([i for i in issues if 'missing' in i], ['page.md: missing %E7%BC%BA.md'])

    def test_external_links_and_anchors_not_counted(self):
        text = ('[a](https://example.com/x.md) [b](http://example.com) [c](#section) '
                '[d](mailto:a@example.com)\n')
        issues, checked = self.run_check(text)
        self.assertEqual(checked, 0)
        self.assertEqual(issues, [])

    def test_duplicate_product_ids_in_one_file(self):
        issues, _ = self.run_check('## A01 甲\n\n## B02 乙\n\n## A01 又一个甲\n')
        self.assertIn('page.md: duplicate product ids', issues)
        issues, _ = self.run_check('## A01 甲\n\n## B02 乙\n\n## D01 丁\n')
        self.assertNotIn('page.md: duplicate product ids', issues)


class FragmentTest(unittest.TestCase):
    def test_cross_file_fragments(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            (tmp / 'b.md').write_text('<a id="a03"></a>\n## 6.11 实测\n## 小节 标题\n```\n# 代码注释\n```\n',
                                      encoding='utf-8')
            (tmp / 'c.html').write_text('<h2 id="s1-1">x</h2>', encoding='utf-8')
            good = ['b.md#a03', 'b.md#s6-11', 'b.md#小节-标题', 'c.html#s1-1']
            bad = ['b.md#no-such-id', 'c.html#no-such-id', 'b.md#代码注释']
            text = ' '.join(f'[x]({url})' for url in good + bad)
            issues, checked = cr.check_markdown(tmp / 'a.md', text)
        self.assertEqual(checked, len(good + bad))
        self.assertEqual(issues, [f'a.md: missing anchor {url}' for url in bad])


class SourceCheckTest(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(cr, f'import check_report failed: {_import_error!r}')
        self.check = _find_source_check()
        self.assertIsNotNone(
            self.check, 'no function (refs, alltext, require_cache, verify) -> issues and 3 counts')

    @staticmethod
    def ref(key, kind='pinned-source'):
        return {'kind': kind, 'key': key, 'path': f'{key}/file.py', 'url': f'https://src.test/{key}'}

    def test_counts_and_issues_for_each_outcome(self):
        refs = [self.ref('ok'), self.ref('manifest'), self.ref('unknown'), self.ref('bad')]
        text = ' '.join(r['url'] for r in refs)
        fake = FakeVerify({'ok': True, 'manifest': False, 'unknown': KeyError('unknown'),
                           'bad': ValueError('Local source hash mismatch: bad')})
        issues, cited, cached, manifest_only = _source_counts(self.check(refs, text, False, fake))
        self.assertEqual((cited, cached, manifest_only), (4, 1, 1))
        self.assertEqual(issues, [str(KeyError('unknown')), 'Local source hash mismatch: bad'])
        self.assertEqual([c[:2] for c in fake.calls],
                         [(r['key'], r['path']) for r in refs])

    def test_only_cited_pinned_sources_are_checked(self):
        refs = [self.ref('used'), self.ref('unused'), self.ref('doc', kind='doc')]
        text = '正文引用 https://src.test/used 与 https://src.test/doc'
        fake = FakeVerify(default=True)
        issues, cited, cached, manifest_only = _source_counts(self.check(refs, text, False, fake))
        self.assertEqual((cited, cached, manifest_only), (1, 1, 0))
        self.assertEqual(issues, [])
        self.assertEqual([c[0] for c in fake.calls], ['used'])

    def test_require_cache_is_forwarded(self):
        refs = [self.ref('a'), self.ref('b')]
        text = ' '.join(r['url'] for r in refs)

        def outcome(require_cache):
            if require_cache:
                raise ValueError('Missing local source cache: x')
            return False
        for require_cache in (False, True):
            with self.subTest(require_cache=require_cache):
                fake = FakeVerify(default=outcome)
                issues, cited, cached, manifest_only = _source_counts(
                    self.check(refs, text, require_cache, fake))
                self.assertEqual([c[2] for c in fake.calls], [require_cache] * 2)
                self.assertEqual(cited, 2)
                self.assertEqual(cached, 0)
                if require_cache:
                    self.assertEqual(manifest_only, 0)
                    self.assertEqual(issues, ['Missing local source cache: x'] * 2)
                else:
                    self.assertEqual(manifest_only, 2)
                    self.assertEqual(issues, [])


def _scenario_table(numbers):
    rows = '\n'.join(f'| {n} | 场景{n} | 组合 |' for n in numbers)
    return f'# 第五章\n\n| 编号 | 场景 | 组合 |\n|---|---|---|\n{rows}\n'


FORTY = [f'{n:02d}' for n in range(1, 41)]


class MainTest(unittest.TestCase):
    """main() on a temporary repository tree; writes outside the tree are refused."""

    def setUp(self):
        self.assertIsNotNone(cr, f'import check_report failed: {_import_error!r}')
        self.assertTrue(callable(getattr(cr, 'main', None)), 'check_report.main is missing')
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name).resolve()
        (self.root / 'report').mkdir()
        (self.root / 'research').mkdir()
        self.write('README.md', '# 调研\n\n见[第五章](report/05-%E6%8C%89%E5%9C%BA%E6%99%AF'
                                '%E9%80%89%E6%8B%A9%E7%BB%84%E5%90%88.md)。\n')
        self.write('report/03-档案.md', '## A01 甲\n\n## B01 乙\n\n## D01 丁\n')
        self.write('report/' + SCENARIO_FILE, _scenario_table(FORTY))
        self.write('research/catalog.json', json.dumps([{'id': 'A01'}, {'id': 'B01'}, {'id': 'D01'}]))
        self.write('research/citations.json', '[]')

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, rel, text):
        (self.root / rel).write_text(text)

    def _redirect(self, value):
        """Map module-level paths under the real repository onto the temporary tree."""
        if isinstance(value, pathlib.Path):
            try:
                return self.root / value.resolve().relative_to(ROOT)
            except ValueError:
                return value
        if isinstance(value, (list, tuple)) and value and all(isinstance(v, pathlib.Path) for v in value):
            return type(value)(self._redirect(v) for v in value)
        return value

    def run_main(self, argv=None, verify=None):
        verify = verify or FakeVerify(default=False)
        real_write, root = pathlib.Path.write_text, self.root
        foreign = []

        def guarded_write(path, *args, **kwargs):
            if not pathlib.Path(path).resolve().is_relative_to(root):
                foreign.append(path)
                raise RuntimeError(f'write outside the temporary tree: {path}')
            return real_write(path, *args, **kwargs)

        patches = [mock.patch.object(cr, name, self._redirect(value))
                   for name, value in vars(cr).items()
                   if name != 'ROOT' and self._redirect(value) is not value]
        patches += [mock.patch.object(cr, 'ROOT', self.root, create=True),
                    mock.patch.object(cr, 'verify_source', verify, create=True),
                    mock.patch('source_records.verify_source', verify),
                    mock.patch.object(pathlib.Path, 'write_text', guarded_write)]
        out = io.StringIO()
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            stack.enter_context(contextlib.redirect_stdout(out))
            try:
                code = cr.main(argv if argv is not None else [])
            except SystemExit as stop:
                code = stop.code
        self.assertEqual(foreign, [])
        written = json.loads((self.root / 'research/report-check.json').read_text())
        self.assertEqual(json.loads(out.getvalue()), written, 'stdout must match the written JSON')
        return int(bool(code)), written

    def test_clean_tree_passes(self):
        code, metrics = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(metrics['issues'], [])
        self.assertEqual(metrics['markdown_files'], 3)
        self.assertEqual(metrics['core_profiles'], 2)
        self.assertEqual(metrics['scenarios'], 40)
        self.assertEqual(metrics['local_links_checked'], 1)
        alltext = '\n'.join((self.root / p).read_text() for p in
                            ('README.md', 'report/03-档案.md', 'report/' + SCENARIO_FILE))
        self.assertEqual(metrics['chinese_characters'], len(re.findall(r'[一-鿿]', alltext)))

    def test_output_format(self):
        self.run_main()
        text = (self.root / 'research/report-check.json').read_text()
        self.assertEqual(list(json.loads(text)), [
            'markdown_files', 'core_profiles', 'scenarios', 'local_links_checked',
            'cited_source_files', 'cached_source_hashes_verified', 'manifest_only_source_checks',
            'chinese_characters', 'issues'])
        self.assertEqual(text, json.dumps(json.loads(text), ensure_ascii=False, indent=2))

    def test_scenario_count_not_forty(self):
        self.write('report/' + SCENARIO_FILE, _scenario_table(FORTY[:39]))
        code, metrics = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(metrics['scenarios'], 39)
        self.assertIn('Expected 40 scenarios, got 39', metrics['issues'])

    def test_duplicate_scenario_numbers(self):
        self.write('report/' + SCENARIO_FILE, _scenario_table(FORTY[:39] + ['01']))
        code, metrics = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn('Expected 40 scenarios, got 40', metrics['issues'])

    def test_core_profile_count_must_match_catalog(self):
        self.write('research/catalog.json',
                   json.dumps([{'id': 'A01'}, {'id': 'B01'}, {'id': 'C01'}, {'id': 'D01'}]))
        code, metrics = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn('Expected 3 core profiles, got 2', metrics['issues'])

    def test_require_cache_flag_reaches_verify_source(self):
        url = 'https://github.com/o/r/blob/abc/x.py'
        self.write('research/citations.json', json.dumps(
            [{'kind': 'pinned-source', 'key': 'k', 'path': 'x.py', 'url': url}]))
        self.write('README.md', f'# 调研\n\n源码见 {url}\n')

        def outcome(require_cache):
            if require_cache:
                raise ValueError('Missing local source cache: ' + url)
            return False
        fake = FakeVerify(default=outcome)
        code, metrics = self.run_main([], fake)
        self.assertEqual(code, 0)
        self.assertEqual((metrics['cited_source_files'], metrics['manifest_only_source_checks']), (1, 1))
        fake = FakeVerify(default=outcome)
        code, metrics = self.run_main(['--require-cache'], fake)
        self.assertEqual(code, 1)
        self.assertEqual([c[2] for c in fake.calls], [True])
        self.assertIn('Missing local source cache: ' + url, metrics['issues'])


class DefaultPathsTest(unittest.TestCase):
    """main() on the real repository: reads are real, the write is captured, sources are faked."""

    def test_scan_scope_and_output_are_consistent(self):
        self.assertIsNotNone(cr, f'import check_report failed: {_import_error!r}')
        writes = {}

        def capture(path, data, *args, **kwargs):
            writes[pathlib.Path(path).resolve()] = data
            return len(data)
        fake = FakeVerify(default=False)
        out = io.StringIO()
        with mock.patch.object(pathlib.Path, 'write_text', capture), \
                mock.patch.object(cr, 'verify_source', fake, create=True), \
                mock.patch('source_records.verify_source', fake), \
                contextlib.redirect_stdout(out):
            try:
                code = cr.main([])
            except SystemExit as stop:
                code = stop.code
        target = ROOT / 'research/report-check.json'
        self.assertEqual(list(writes), [target])
        metrics = json.loads(writes[target])
        self.assertEqual(json.loads(out.getvalue()), metrics)
        self.assertEqual(metrics['markdown_files'], 1 + len(list((ROOT / 'report').glob('*.md'))))
        self.assertEqual(metrics['cached_source_hashes_verified'], 0)
        self.assertEqual(metrics['cited_source_files'], metrics['manifest_only_source_checks'])
        self.assertEqual(len(fake.calls), metrics['cited_source_files'])
        self.assertEqual(int(bool(code)), int(bool(metrics['issues'])))


if __name__ == '__main__':
    unittest.main()
