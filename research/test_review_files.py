"""Tests for the selected-file reviewer, run on throwaway repos in a temp dir (no network, no repo writes)."""
import contextlib, io, json, pathlib, re, sys, tempfile, unittest, urllib.request
from unittest import mock

RESEARCH = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(RESEARCH))

# Importing must not read or write files or reach the network; guard it so a module that
# still works at import time fails these tests instead of downloading into research/repos/.
_reads, _writes, _fetches = [], [], []


def _no_read(self, *args, **kwargs):
    _reads.append(self)
    raise RuntimeError('files must not be read on import')


def _no_write(self, *args, **kwargs):
    _writes.append(self)
    raise RuntimeError('files must not be written on import')


def _no_fetch(*args, **kwargs):
    _fetches.append(args)
    raise RuntimeError('the network must not be used on import')


with mock.patch.object(pathlib.Path, 'read_text', _no_read), \
        mock.patch.object(pathlib.Path, 'write_text', _no_write), \
        mock.patch.object(pathlib.Path, 'write_bytes', _no_write), \
        mock.patch.object(urllib.request, 'urlopen', _no_fetch), \
        mock.patch.object(sys, 'argv', ['review_files.py']):
    try:
        import review_files as rf
        _import_error = None
    except BaseException as error:  # the module still does its work at import time
        rf, _import_error = None, error

KEYWORD = 'sandbox'


class _Response:
    def __init__(self, data):
        self.data = data

    def read(self):
        return self.data


class ImportTest(unittest.TestCase):
    def test_import_has_no_side_effects(self):
        self.assertIsNone(_import_error, f'import failed: {_import_error!r}')
        self.assertEqual(_reads, [])
        self.assertEqual(_writes, [])
        self.assertEqual(_fetches, [])

    def test_keeps_main_entry(self):
        self.assertIsNotNone(rf, 'review_files could not be imported')
        self.assertTrue(callable(getattr(rf, 'main', None)))
        source = (RESEARCH / 'review_files.py').read_text(encoding='utf-8')
        self.assertIn('if __name__ == "__main__":', source)


class ReviewTestCase(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(rf, f'review_files could not be imported: {_import_error!r}')
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name).resolve()
        self.selection = {}

    def add_repo(self, name, files, full_name=None, sha='0123abc', missing=()):
        """Create research/repos/<name>/ with a manifest; files listed in `missing` are selected but not created."""
        base = self.root / 'repos' / name
        base.mkdir(parents=True, exist_ok=True)
        (base / 'manifest.json').write_text(json.dumps({'repo': full_name or f'org/{name}', 'sha': sha}))
        for path, text in files.items():
            target = base / 'files' / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding='utf-8')
        self.selection[name] = list(files) + list(missing)

    def run_main(self, *names, urlopen=None):
        (self.root / 'review-selection.json').write_text(json.dumps(self.selection))
        if urlopen is None:
            urlopen = mock.Mock(side_effect=AssertionError('no download expected'))
        root = self.root

        def guard(original):
            def write(path, *args, **kwargs):
                resolved = pathlib.Path(path).resolve()
                if root not in resolved.parents and resolved != root:
                    raise AssertionError(f'write outside the temp dir: {resolved}')
                return original(path, *args, **kwargs)
            return write

        out = io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(rf, '__file__', str(root / 'review_files.py')))
            for attr, value in list(vars(rf).items()):
                if isinstance(value, pathlib.PurePath):
                    value = pathlib.Path(value)
                    if value == RESEARCH or RESEARCH in value.parents:
                        stack.enter_context(mock.patch.object(rf, attr, root / value.relative_to(RESEARCH)))
            stack.enter_context(mock.patch.object(pathlib.Path, 'write_text', guard(pathlib.Path.write_text)))
            stack.enter_context(mock.patch.object(pathlib.Path, 'write_bytes', guard(pathlib.Path.write_bytes)))
            stack.enter_context(mock.patch.object(urllib.request, 'urlopen', urlopen))
            if hasattr(rf, 'urlopen'):
                stack.enter_context(mock.patch.object(rf, 'urlopen', urlopen))
            stack.enter_context(mock.patch.object(sys, 'argv', ['review_files.py', *names]))
            stack.enter_context(contextlib.redirect_stdout(out))
            rf.main()
        return out.getvalue()

    def read_log(self):
        return json.loads((self.root / 'review-log.json').read_text(encoding='utf-8'))

    @staticmethod
    def section(out, repo, path):
        match = re.search(r'^### ' + re.escape(f'{repo}/{path}') + r' \((\d+) lines\)\n', out, re.M)
        if match is None:
            return None
        rest = out[match.end():]
        end = rest.find('\n### ')
        return rest if end < 0 else rest[:end]

    def printed_numbers(self, out, repo, path):
        body = self.section(out, repo, path)
        self.assertIsNotNone(body, f'no section for {repo}/{path} in output:\n{out[:500]}')
        return [int(m.group(1)) for m in re.finditer(r'^(\d+): ', body, re.M)]


class LineSelectionTest(ReviewTestCase):
    def test_document_shows_first_100_lines(self):
        self.add_repo('alpha', {'docs/guide.md': '\n'.join(f'doc {i}' for i in range(130))})
        out = self.run_main()
        self.assertEqual(self.printed_numbers(out, 'alpha', 'docs/guide.md'), list(range(1, 101)))

    def test_mdx_counts_as_document(self):
        self.add_repo('alpha', {'docs/page.mdx': '\n'.join(f'doc {i}' for i in range(130))})
        out = self.run_main()
        self.assertEqual(self.printed_numbers(out, 'alpha', 'docs/page.mdx'), list(range(1, 101)))

    def test_code_shows_first_65_lines(self):
        self.add_repo('alpha', {'src/main.py': '\n'.join(f'code {i}' for i in range(130))})
        out = self.run_main()
        self.assertEqual(self.printed_numbers(out, 'alpha', 'src/main.py'), list(range(1, 66)))

    def test_short_file_shows_every_line(self):
        self.add_repo('alpha', {'src/tiny.ts': 'a\nb\nc'})
        out = self.run_main()
        self.assertEqual(self.printed_numbers(out, 'alpha', 'src/tiny.ts'), [1, 2, 3])
        self.assertIn('### alpha/src/tiny.ts (3 lines)\n1: a\n2: b\n3: c\n', out)

    def test_keyword_context_one_before_two_after(self):
        lines = [f'code {i}' for i in range(120)]
        lines[10] = f'{KEYWORD} inside the head is not extra'
        lines[90] = f'use {KEYWORD} here'
        self.add_repo('alpha', {'src/main.py': '\n'.join(lines)})
        out = self.run_main()
        self.assertEqual(self.printed_numbers(out, 'alpha', 'src/main.py'), list(range(1, 66)) + [90, 91, 92, 93])
        self.assertIn(f'91: use {KEYWORD} here\n', out)

    def test_keyword_match_is_case_insensitive(self):
        lines = [f'code {i}' for i in range(120)]
        lines[90] = 'class MyAgent:'
        lines[100] = 'SANDBOX'
        self.add_repo('alpha', {'src/main.py': '\n'.join(lines)})
        numbers = self.printed_numbers(self.run_main(), 'alpha', 'src/main.py')
        self.assertEqual(numbers[65:], [90, 91, 92, 93, 100, 101, 102, 103])

    def test_overlapping_context_is_deduplicated_and_sorted(self):
        lines = [f'code {i}' for i in range(120)]
        lines[65] = KEYWORD  # first line past the head: context must not reach back into it
        lines[80] = KEYWORD
        lines[81] = KEYWORD
        lines[119] = KEYWORD  # last line: context clipped at end of file
        self.add_repo('alpha', {'src/main.py': '\n'.join(lines)})
        numbers = self.printed_numbers(self.run_main(), 'alpha', 'src/main.py')
        self.assertEqual(numbers, list(range(1, 66)) + [66, 67, 68, 80, 81, 82, 83, 84, 119, 120])

    def test_stops_after_more_than_150_lines(self):
        lines = [f'{KEYWORD} {i}' for i in range(400)]
        self.add_repo('alpha', {'src/main.py': '\n'.join(lines)})
        numbers = self.printed_numbers(self.run_main(), 'alpha', 'src/main.py')
        self.assertEqual(numbers, list(range(1, 152)))


class ExcerptTest(ReviewTestCase):
    def test_excerpt_is_cut_at_10500_characters(self):
        lines = [f'{i:03d}' + 'x' * 400 for i in range(65)]
        self.add_repo('alpha', {'src/long.py': '\n'.join(lines)})
        out = self.run_main()
        full = '\n'.join(f'{i + 1}: {line}' for i, line in enumerate(lines))
        self.assertGreater(len(full), 10500)
        self.assertIn('### alpha/src/long.py (65 lines)\n' + full[:10500] + '\n', out)
        self.assertNotIn(full[:10501], out)

    def test_short_excerpt_is_not_cut(self):
        lines = [f'line {i}' for i in range(40)]
        self.add_repo('alpha', {'src/short.py': '\n'.join(lines)})
        out = self.run_main()
        full = '\n'.join(f'{i + 1}: {line}' for i, line in enumerate(lines))
        self.assertIn('\n### alpha/src/short.py (40 lines)\n' + full + '\n', out)


class LogTest(ReviewTestCase):
    def test_entry_fields(self):
        self.add_repo('alpha', {'src/a.py': 'one\ntwo\n'}, full_name='acme/alpha', sha='feedbeef')
        self.run_main()
        log = self.read_log()
        self.assertEqual(len(log), 1)
        entry = log[0]
        self.assertEqual(entry['repo'], 'alpha')
        self.assertEqual(entry['path'], 'src/a.py')
        self.assertEqual(entry['url'], 'https://github.com/acme/alpha/blob/feedbeef/src/a.py')
        self.assertEqual(entry['lines'], 2)
        self.assertEqual(entry['review'], 'targeted excerpts and structure')
        self.assertRegex(entry['sha256'], r'^[0-9a-f]{64}$')
        self.assertIn('T', entry['reviewed_at'])
        self.assertTrue(entry['reviewed_at'].endswith('+00:00'))

    def test_log_format(self):
        self.add_repo('alpha', {'src/a.py': '中文\n'})
        self.run_main()
        text = (self.root / 'review-log.json').read_text(encoding='utf-8')
        self.assertEqual(text, json.dumps(json.loads(text), ensure_ascii=False, indent=2))

    def test_replaces_only_same_repo_and_path(self):
        self.add_repo('alpha', {'src/a.py': 'new\ncontent\nhere'})
        self.add_repo('beta', {'src/a.py': 'other'})
        old = [
            {'repo': 'alpha', 'path': 'src/a.py', 'lines': 1, 'note': 'stale'},
            {'repo': 'alpha', 'path': 'src/b.py', 'lines': 7, 'note': 'keep-1'},
            {'repo': 'beta', 'path': 'src/a.py', 'lines': 9, 'note': 'keep-2'},
            {'repo': 'gamma', 'path': 'src/a.py', 'lines': 4, 'note': 'keep-3'},
        ]
        (self.root / 'review-log.json').write_text(json.dumps(old))
        self.run_main('alpha')
        log = self.read_log()
        keys = [(x['repo'], x['path']) for x in log]
        self.assertEqual(keys.count(('alpha', 'src/a.py')), 1)
        self.assertEqual(keys[-1], ('alpha', 'src/a.py'))
        self.assertEqual(log[-1]['lines'], 3)
        self.assertNotIn('note', log[-1])
        self.assertEqual([x.get('note') for x in log[:-1]], ['keep-1', 'keep-2', 'keep-3'])


class SelectionTest(ReviewTestCase):
    def test_named_repos_only(self):
        self.add_repo('alpha', {'src/a.py': 'a'})
        self.add_repo('beta', {'src/b.py': 'b'})
        self.add_repo('gamma', {'src/c.py': 'c'})
        out = self.run_main('alpha', 'gamma')
        self.assertIsNotNone(self.section(out, 'alpha', 'src/a.py'))
        self.assertIsNotNone(self.section(out, 'gamma', 'src/c.py'))
        self.assertNotIn('### beta/', out)
        self.assertEqual(sorted(x['repo'] for x in self.read_log()), ['alpha', 'gamma'])

    def test_no_names_means_every_repo(self):
        self.add_repo('alpha', {'src/a.py': 'a'})
        self.add_repo('beta', {'src/b.py': 'b'})
        out = self.run_main()
        self.assertIn('### alpha/src/a.py (1 lines)', out)
        self.assertIn('### beta/src/b.py (1 lines)', out)
        self.assertEqual(sorted(x['repo'] for x in self.read_log()), ['alpha', 'beta'])


class DownloadTest(ReviewTestCase):
    def test_missing_file_is_downloaded_at_pinned_commit(self):
        self.add_repo('alpha', {}, full_name='acme/alpha', sha='cafe01', missing=['src/new.py'])
        urlopen = mock.Mock(return_value=_Response(b'fetched\nbody'))
        out = self.run_main(urlopen=urlopen)
        url = urlopen.call_args[0][0]
        self.assertEqual(url, 'https://raw.githubusercontent.com/acme/alpha/cafe01/src/new.py')
        stored = self.root / 'repos' / 'alpha' / 'files' / 'src' / 'new.py'
        self.assertEqual(stored.read_bytes(), b'fetched\nbody')
        self.assertIn('### alpha/src/new.py (2 lines)\n1: fetched\n2: body\n', out)
        self.assertEqual([(x['repo'], x['path']) for x in self.read_log()], [('alpha', 'src/new.py')])

    def test_existing_file_is_not_downloaded(self):
        self.add_repo('alpha', {'src/a.py': 'a'})
        urlopen = mock.Mock(side_effect=AssertionError('no download expected'))
        self.run_main(urlopen=urlopen)
        urlopen.assert_not_called()

    def test_failed_download_prints_missing_and_continues(self):
        self.add_repo('alpha', {'src/ok.py': 'fine'}, missing=['src/gone.py'])
        self.selection['alpha'] = ['src/gone.py', 'src/ok.py']
        self.add_repo('beta', {'src/b.py': 'b'})
        urlopen = mock.Mock(side_effect=OSError('offline'))
        out = self.run_main(urlopen=urlopen)
        self.assertIn('MISSING alpha src/gone.py offline\n', out)
        self.assertIsNone(self.section(out, 'alpha', 'src/gone.py'))
        self.assertIsNotNone(self.section(out, 'alpha', 'src/ok.py'))
        self.assertIsNotNone(self.section(out, 'beta', 'src/b.py'))
        self.assertFalse((self.root / 'repos' / 'alpha' / 'files' / 'src' / 'gone.py').exists())
        keys = [(x['repo'], x['path']) for x in self.read_log()]
        self.assertEqual(sorted(keys), [('alpha', 'src/ok.py'), ('beta', 'src/b.py')])


if __name__ == '__main__':
    unittest.main()
