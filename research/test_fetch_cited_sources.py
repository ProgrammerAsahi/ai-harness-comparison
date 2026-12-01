"""Tests for the pinned-source restorer, run against fixture records in a temporary directory.

Nothing here touches the network or research/repos/: urlopen and verify_source are always
mocked and RESEARCH is pointed at a throwaway directory.
"""
import contextlib, hashlib, io, pathlib, sys, tempfile, unittest, urllib.request
from unittest import mock
from urllib.parse import quote

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

# source_records reads the manifest on import by design; load it before installing the guards.
import source_records  # noqa: E402

_reads, _writes, _downloads = [], [], []


def _no_read(self, *args, **kwargs):
    _reads.append(self)
    raise RuntimeError('files must not be read on import')


def _no_write(self, *args, **kwargs):
    _writes.append(self)
    raise RuntimeError('files must not be written on import')


def _no_download(*args, **kwargs):
    _downloads.append(args)
    raise RuntimeError('the network must not be used on import')


with mock.patch.object(pathlib.Path, 'read_text', _no_read), \
        mock.patch.object(pathlib.Path, 'write_bytes', _no_write), \
        mock.patch.object(urllib.request, 'urlopen', _no_download), \
        mock.patch.object(sys, 'argv', ['fetch_cited_sources.py', '--not-a-real-option', 'no-such-key']), \
        contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    try:
        import fetch_cited_sources as fcs
        _import_error = None
    except BaseException as error:  # argparse exits with SystemExit when parsing at import time
        fcs, _import_error = None, error


def _record(key, path, data, repository='owner/repo', commit='0123456789abcdef'):
    return {
        'key': key, 'path': path, 'repository': repository, 'commit': commit,
        'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
        'url': f'https://github.com/{repository}/blob/{commit}/{path}',
    }


def _raw_url(record):
    return (f"https://raw.githubusercontent.com/{record['repository']}/{record['commit']}/"
            f"{quote(record['path'], safe='/')}")


def _request_url(request):
    return request.full_url if isinstance(request, urllib.request.Request) else str(request)


class _Response:
    def __init__(self, data):
        self.data = data

    def read(self, size=-1):
        return self.data if size is None or size < 0 else self.data[:size]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class ImportTest(unittest.TestCase):
    def test_import_has_no_side_effects(self):
        self.assertIsNone(_import_error, f'import raised {_import_error!r}')
        self.assertEqual(_reads, [])
        self.assertEqual(_writes, [])
        self.assertEqual(_downloads, [])

    def test_main_entry_point_kept(self):
        self.assertIsNotNone(fcs)
        self.assertTrue(callable(getattr(fcs, 'main', None)))
        source = (pathlib.Path(__file__).resolve().parent / 'fetch_cited_sources.py').read_text()
        self.assertIn('if __name__ == "__main__":', source)


class MainTest(unittest.TestCase):
    """Drive main(argv) with fixture records; served maps raw URL -> bytes returned by urlopen."""

    def setUp(self):
        if fcs is None:
            self.fail(f'module could not be imported without side effects: {_import_error!r}')
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(self._cleanup)
        self.requested = []
        self.served = {}
        self.verified = set()

    def _cleanup(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _fake_urlopen(self, request, *args, **kwargs):
        url = _request_url(request)
        self.requested.append(url)
        if url not in self.served:
            raise AssertionError('unexpected download: ' + url)
        return _Response(self.served[url])

    def _fake_verify(self, key, path, *args, **kwargs):
        return (key, path) in self.verified

    def run_main(self, records, argv):
        table = {(row['key'], row['path']): row for row in records}
        patches = [
            mock.patch.object(urllib.request, 'urlopen', self._fake_urlopen),
            mock.patch.object(source_records, 'verify_source', self._fake_verify),
            mock.patch.object(source_records, 'SOURCE_RECORDS', table),
            mock.patch.object(source_records, 'RESEARCH', self.tmp),
        ]
        for name, value in (('urlopen', self._fake_urlopen), ('verify_source', self._fake_verify),
                            ('SOURCE_RECORDS', table), ('RESEARCH', self.tmp)):
            if hasattr(fcs, name):
                patches.append(mock.patch.object(fcs, name, value))
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            stack.enter_context(contextlib.redirect_stdout(stdout))
            stack.enter_context(contextlib.redirect_stderr(stderr))
            try:
                fcs.main(argv)
            finally:
                self.stdout, self.stderr = stdout.getvalue(), stderr.getvalue()

    def target(self, record):
        return self.tmp / 'repos' / record['key'] / 'files' / record['path']

    def leftover_tmp(self):
        return [path for path in self.tmp.rglob('*') if path.name.endswith('.tmp')]

    def test_unknown_key_errors_with_same_message(self):
        records = [_record('alpha', 'a.md', b'alpha')]
        with self.assertRaises(SystemExit) as caught:
            self.run_main(records, ['zeta', 'alpha', 'omega'])
        self.assertEqual(caught.exception.code, 2)
        self.assertIn('Unknown repository keys: omega, zeta', self.stderr)
        self.assertEqual(self.requested, [])

    def test_absolute_path_rejected(self):
        records = [_record('alpha', '/etc/passwd', b'x')]
        with self.assertRaisesRegex(ValueError, 'Unsafe source path'):
            self.run_main(records, [])
        self.assertEqual(self.requested, [])

    def test_parent_path_rejected(self):
        records = [_record('alpha', 'docs/../../escape.md', b'x')]
        with self.assertRaisesRegex(ValueError, 'Unsafe source path'):
            self.run_main(records, [])
        self.assertEqual(self.requested, [])
        self.assertEqual(list(self.tmp.rglob('*.md')), [])

    def test_url_encodes_space_and_chinese_but_keeps_slash(self):
        data = '正文'.encode()
        record = _record('alpha', 'docs/说明 文件/read me.md', data)
        self.served[_raw_url(record)] = data
        self.run_main([record], [])
        self.assertEqual(len(self.requested), 1)
        url = self.requested[0]
        self.assertTrue(url.startswith('https://raw.githubusercontent.com/owner/repo/0123456789abcdef/'), url)
        tail = url.split('/0123456789abcdef/', 1)[1]
        self.assertEqual(tail, 'docs/%E8%AF%B4%E6%98%8E%20%E6%96%87%E4%BB%B6/read%20me.md')
        self.assertNotIn(' ', url)
        self.assertNotIn('%2F', url)
        self.assertEqual(self.target(record).read_bytes(), data)

    def test_verified_records_are_skipped(self):
        done = _record('alpha', 'a.md', b'alpha')
        todo = _record('beta', 'b.md', b'beta')
        self.verified.add(('alpha', 'a.md'))
        self.served[_raw_url(todo)] = b'beta'
        self.run_main([done, todo], [])
        self.assertEqual(self.requested, [_raw_url(todo)])
        self.assertFalse(self.target(done).exists())
        self.assertIn('Restored 1 pinned source files; no downloaded code executed.', self.stdout)

    def assert_rejected(self, record, served):
        self.served[_raw_url(record)] = served
        with self.assertRaises(ValueError) as caught:
            self.run_main([record], [])
        self.assertEqual(str(caught.exception),
                         'Downloaded source does not match saved evidence: ' + record['url'])
        self.assertFalse(self.target(record).exists())
        self.assertEqual(self.leftover_tmp(), [])

    def test_length_mismatch_rejected(self):
        self.assert_rejected(_record('alpha', 'dir/a.md', b'expected'), b'short')

    def test_longer_download_rejected(self):
        self.assert_rejected(_record('alpha', 'dir/a.md', b'expected'), b'expected-and-more')

    def test_hash_mismatch_rejected(self):
        self.assert_rejected(_record('alpha', 'dir/a.md', b'expected'), b'EXPECTED')

    def test_successful_download_writes_content(self):
        data = b'line one\nline two\n'
        record = _record('alpha', 'nested/deep/file.py', data)
        self.served[_raw_url(record)] = data
        self.run_main([record], [])
        self.assertEqual(self.target(record).read_bytes(), data)
        self.assertEqual(self.leftover_tmp(), [])

    def test_successful_download_replaces_stale_file(self):
        data = b'fresh'
        record = _record('alpha', 'a.md', data)
        self.target(record).parent.mkdir(parents=True)
        self.target(record).write_bytes(b'stale content')
        self.served[_raw_url(record)] = data
        self.run_main([record], [])
        self.assertEqual(self.target(record).read_bytes(), data)
        self.assertEqual(self.leftover_tmp(), [])

    def test_only_requested_keys_processed(self):
        contents = [('alpha', 'a.md', b'a'), ('beta', 'b.md', b'bb'), ('beta', 'c.md', b'ccc'), ('gamma', 'g.md', b'g')]
        records = [_record(*row) for row in contents]
        for record, (_, _, data) in zip(records, contents):
            self.served[_raw_url(record)] = data
        self.run_main(records, ['beta'])
        self.assertEqual(sorted(self.requested), sorted([_raw_url(records[1]), _raw_url(records[2])]))
        self.assertFalse(self.target(records[0]).exists())
        self.assertFalse(self.target(records[3]).exists())
        self.assertEqual(self.target(records[2]).read_bytes(), b'ccc')
        self.assertIn('Restored 2 pinned source files; no downloaded code executed.', self.stdout)

    def test_restored_count_printed_last(self):
        records = [_record('alpha', 'a.md', b'a'), _record('beta', 'b.md', b'bb'),
                   _record('gamma', 'g.md', b'g')]
        self.verified.add(('gamma', 'g.md'))
        self.served[_raw_url(records[0])] = b'a'
        self.served[_raw_url(records[1])] = b'bb'
        self.run_main(records, [])
        lines = self.stdout.strip().splitlines()
        self.assertEqual(lines[-1], 'Restored 2 pinned source files; no downloaded code executed.')

    def test_nothing_to_restore_prints_zero(self):
        record = _record('alpha', 'a.md', b'a')
        self.verified.add(('alpha', 'a.md'))
        self.run_main([record], [])
        self.assertEqual(self.requested, [])
        self.assertEqual(self.stdout.strip().splitlines()[-1],
                         'Restored 0 pinned source files; no downloaded code executed.')


if __name__ == '__main__':
    unittest.main()
