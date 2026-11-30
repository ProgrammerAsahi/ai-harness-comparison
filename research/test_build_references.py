"""Tests for the reference-index builder, run on hand-written chapters (no repo reads or writes)."""
import builtins, collections.abc, contextlib, csv, inspect, io, json, pathlib, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# Importing must not read or write files; guard it so a module that still does its work
# at import time fails these tests instead of touching report/ or research/.
_reads, _writes, _opens = [], [], []


def _no_read(self, *args, **kwargs):
    _reads.append(self)
    raise RuntimeError('files must not be read on import')


def _no_write(self, *args, **kwargs):
    _writes.append(self)
    raise RuntimeError('files must not be written on import')


def _no_open(*args, **kwargs):
    _opens.append(args)
    raise RuntimeError('files must not be opened on import')


@contextlib.contextmanager
def _no_file_io():
    with mock.patch.object(pathlib.Path, 'read_text', _no_read), \
            mock.patch.object(pathlib.Path, 'write_text', _no_write), \
            mock.patch.object(pathlib.Path, 'open', _no_open), \
            mock.patch.object(builtins, 'open', _no_open), \
            mock.patch.object(io, 'open', _no_open):
        yield


_import_stdout = io.StringIO()
with _no_file_io(), contextlib.redirect_stdout(_import_stdout):
    try:
        import build_references as br
        _import_error = None
    except Exception as error:  # the module still does its work at import time
        br, _import_error = None, error

SHA_A = 'a' * 40
SHA_B = 'b' * 40
SHA_SNAPSHOT = '1234567890abcdef1234567890abcdef12345678'

REPOS = [
    {'id': 'demo', 'repository': 'Acme/Demo-Tool', 'sha': SHA_SNAPSHOT, 'url': 'https://github.com/Acme/Demo-Tool'},
    {'id': 'other', 'repository': 'Beta/other', 'sha': SHA_B, 'url': 'https://github.com/Beta/other'},
]

PINNED_URL = f'https://github.com/Acme/Demo-Tool/blob/{SHA_SNAPSHOT}/src/main.py'
CITATIONS = [
    {'kind': 'pinned-source', 'key': 'demo', 'path': 'src/main.py', 'url': PINNED_URL},
    {'kind': 'repository', 'key': 'other', 'path': '', 'url': 'https://github.com/Beta/other'},
]

RAW_CASE = f'https://raw.githubusercontent.com/acme/demo-tool/{SHA_A}/docs/guide.md'
RAW_SHORT = 'https://raw.githubusercontent.com/Acme/Demo-Tool/abcdef12/docs/short.md'
RAW_UNKNOWN = f'https://raw.githubusercontent.com/Nobody/missing/{SHA_A}/README.md'
RAW_OTHER = f'https://raw.githubusercontent.com/Beta/other/{SHA_A}/notes.md'
SHARED = 'https://docs.example.com/shared'

CHAPTERS = {
    '01-从零理解.md': f'看[共享文档]({SHARED})和[主程序]({PINNED_URL})。\n[指南]({RAW_CASE})\n',
    '03A-终端.md': f'再看[共享页]({SHARED})，[短提交]({RAW_SHORT})，[未知仓库]({RAW_UNKNOWN})。\n',
    '05-场景.md': f'[其他仓库文件]({RAW_OTHER}) 与 [仓库首页](https://github.com/Beta/other)，[Zeta](https://a.example.com/z)\n',
    '参考资料索引.md': '[只在索引里](https://index-only.example.com/)\n',
}


def _own_functions():
    if br is None:
        return []
    return [f for name, f in vars(br).items()
            if inspect.isfunction(f) and f.__module__ == br.__name__ and name != 'main' and not name.startswith('test')]


def _try(func, *args):
    with _no_file_io(), contextlib.redirect_stdout(io.StringIO()):
        try:
            return True, func(*args)
        except Exception:
            return False, None


def _entry(value):
    """Return (labels, chapters) from whatever per-URL record the collector uses."""
    if isinstance(value, collections.abc.Mapping):
        return set(value['labels']), set(value['chapters'])
    labels, chapters = value
    return set(labels), set(chapters)


def _find_collector():
    sample = {'01-x.md': '[A](https://probe.example.com/a)'}
    for func in _own_functions():
        ok, result = _try(func, sample)
        if ok and isinstance(result, collections.abc.Mapping) and 'https://probe.example.com/a' in result:
            try:
                labels, chapters = _entry(result['https://probe.example.com/a'])
            except Exception:
                continue
            if labels == {'A'} and chapters == {'01-x.md'}:
                return func
    return None


def _url_of(item):
    if isinstance(item, str):
        return item
    if isinstance(item, collections.abc.Mapping):
        return item['url']
    return next(x for x in item if isinstance(x, str) and x.startswith('http'))


def _find_grouper(refs):
    by_url = {x['url']: x for x in CITATIONS}
    for func in _own_functions():
        for citations in (CITATIONS, by_url):
            ok, result = _try(func, refs, citations, REPOS)
            if ok and isinstance(result, (tuple, list)) and len(result) == 2 \
                    and isinstance(result[0], collections.abc.Mapping):
                return lambda r, f=func, c=citations: f(r, c, REPOS)
    return None


class ImportTest(unittest.TestCase):
    def test_import_has_no_side_effects(self):
        self.assertIsNone(_import_error, f'import failed under file-I/O guard: {_import_error!r}')
        self.assertEqual(_reads, [])
        self.assertEqual(_writes, [])
        self.assertEqual(_opens, [])
        self.assertEqual(_import_stdout.getvalue(), '')

    def test_main_and_entry_point_kept(self):
        self.assertIsNotNone(br, _import_error)
        self.assertTrue(callable(getattr(br, 'main', None)))
        source = (HERE / 'build_references.py').read_text(encoding='utf-8')
        self.assertRegex(source, r'(?m)^if __name__ == ["\']__main__["\']:')


class CollectTest(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(br, _import_error)
        self.collect = _find_collector()
        self.assertIsNotNone(self.collect, 'no function collects links from {file name: text}')

    def test_same_url_in_two_chapters_merges_labels_and_chapters(self):
        refs = self.collect(CHAPTERS)
        labels, chapters = _entry(refs[SHARED])
        self.assertEqual(labels, {'共享文档', '共享页'})
        self.assertEqual(chapters, {'01-从零理解.md', '03A-终端.md'})

    def test_reference_index_itself_is_skipped(self):
        refs = self.collect(CHAPTERS)
        self.assertNotIn('https://index-only.example.com/', refs)
        for value in refs.values():
            self.assertNotIn('参考资料索引.md', _entry(value)[1])


class GroupTest(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(br, _import_error)
        collect = _find_collector()
        self.assertIsNotNone(collect, 'no function collects links from {file name: text}')
        self.refs = collect(CHAPTERS)
        group = _find_grouper(self.refs)
        self.assertIsNotNone(group, 'no function groups (refs, citations, repository rows) into (groups, docs)')
        groups, docs = group(self.refs)
        self.groups = {k: [_url_of(x) for x in v] for k, v in groups.items()}
        self.docs = [_url_of(x) for x in docs]

    def _group(self, repo):
        for key in (repo['id'], repo['repository']):
            if key in self.groups:
                return self.groups[key]
        return []

    def test_pinned_source_citation_goes_to_its_repository(self):
        self.assertIn(PINNED_URL, self._group(REPOS[0]))
        self.assertNotIn(PINNED_URL, self.docs)

    def test_raw_link_with_full_sha_groups_case_insensitively(self):
        self.assertIn(RAW_CASE, self._group(REPOS[0]))
        self.assertIn(RAW_OTHER, self._group(REPOS[1]))
        self.assertNotIn(RAW_CASE, self.docs)

    def test_short_sha_or_unknown_repository_goes_to_web_pages(self):
        self.assertIn(RAW_SHORT, self.docs)
        self.assertIn(RAW_UNKNOWN, self.docs)
        for urls in self.groups.values():
            self.assertNotIn(RAW_SHORT, urls)
            self.assertNotIn(RAW_UNKNOWN, urls)

    def test_non_pinned_citation_and_plain_pages_are_web_pages(self):
        self.assertIn('https://github.com/Beta/other', self.docs)
        self.assertIn(SHARED, self.docs)


class ScriptRunTest(unittest.TestCase):
    """Run a copy of the script against a hand-made repository in a temporary directory."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(cls.tmp.name)
        (root / 'report').mkdir()
        research = root / 'research'
        research.mkdir()
        for script in HERE.glob('*.py'):
            if not script.name.startswith('test_'):
                shutil.copy(script, research / script.name)
        for name, text in CHAPTERS.items():
            (root / 'report' / name).write_text(text, encoding='utf-8')
        (research / 'citations.json').write_text(json.dumps(CITATIONS), encoding='utf-8')
        (research / 'repository-snapshot.json').write_text(json.dumps(REPOS), encoding='utf-8')
        cls.run_result = subprocess.run([sys.executable, str(research / 'build_references.py')],
                                        cwd=root, capture_output=True, text=True, timeout=60)
        cls.index, cls.csv_rows = '', []
        if cls.run_result.returncode == 0:
            cls.index = (root / 'report' / '参考资料索引.md').read_text(encoding='utf-8')
            with (research / 'external-references.csv').open(encoding='utf-8', newline='') as f:
                cls.csv_rows = list(csv.DictReader(f))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.assertEqual(self.run_result.returncode, 0, self.run_result.stderr)

    def _section(self, heading):
        start = self.index.index(heading)
        end = self.index.find('\n## ', start + 1)
        return self.index[start:end if end != -1 else None]

    def _repo_block(self, repository):
        start = self.index.index(f'\n### {repository}\n')
        end = min(i for i in (self.index.find('\n### ', start + 1), self.index.find('\n## ', start + 1), len(self.index)) if i != -1)
        return self.index[start:end]

    def test_csv_merges_labels_and_skips_index(self):
        rows = {r['url']: r for r in self.csv_rows}
        self.assertEqual(rows[SHARED]['labels'], '共享文档 / 共享页')
        self.assertEqual(rows[SHARED]['chapters'], '01-从零理解.md / 03A-终端.md')
        self.assertNotIn('https://index-only.example.com/', rows)

    def test_mixed_repository_group_mentions_other_commits(self):
        block = self._repo_block('Acme/Demo-Tool')
        self.assertIn(f'固定提交：`{SHA_SNAPSHOT}`', block)
        self.assertIn('另有按其他固定提交引用的文件，提交号标在条目后。', block)
        self.assertIn(f'- [src/main.py]({PINNED_URL})\n', block)

    def test_raw_entries_show_first_eight_sha_chars(self):
        block = self._repo_block('Acme/Demo-Tool')
        self.assertIn(f'- [docs/guide.md]({RAW_CASE})（提交 `{SHA_A[:8]}`）\n', block)
        self.assertNotIn(f'`{SHA_A}`', block)

    def test_repository_with_only_other_commits(self):
        block = self._repo_block('Beta/other')
        self.assertIn(f'仓库快照的固定提交为 `{SHA_B}`，正文现按另行固定的提交引用，提交号标在条目后。', block)
        self.assertNotIn('另有按其他固定提交引用的文件', block)

    def test_web_table_sorted_by_url_with_chapter_prefixes(self):
        table = self._section('## 二、官方网页与项目入口')
        lines = [l for l in table.splitlines() if l.startswith('| [')]
        urls = [l.split('](', 1)[1].split(') |', 1)[0] for l in lines]
        self.assertEqual(urls, sorted(urls))
        self.assertIn(f'| [共享文档 / 共享页]({SHARED}) | 01、03A |', lines)
        self.assertIn(f'| [短提交]({RAW_SHORT}) | 03A |', lines)
        self.assertIn(f'| [未知仓库]({RAW_UNKNOWN}) | 03A |', lines)
        self.assertNotIn(PINNED_URL, table)
        self.assertNotIn(RAW_CASE, table)


if __name__ == '__main__':
    unittest.main()
