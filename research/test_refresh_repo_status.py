"""Tests for the GitHub status refresher; subprocess.run is mocked throughout, so gh never runs."""
import contextlib, inspect, io, json, pathlib, re, subprocess, sys, unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

# Importing must not read the snapshot, write the status file or call gh. Guard all three
# so a module that still works at import time fails these tests without touching the network.
_runs, _reads, _writes = [], [], []


def _no_run(*args, **kwargs):
    _runs.append(args)
    raise RuntimeError('gh must not run on import')


def _no_read(self, *args, **kwargs):
    _reads.append(self)
    raise RuntimeError('files must not be read on import')


def _no_write(self, *args, **kwargs):
    _writes.append(self)
    raise RuntimeError('files must not be written on import')


with mock.patch.object(subprocess, 'run', _no_run), \
        mock.patch.object(pathlib.Path, 'read_text', _no_read), \
        mock.patch.object(pathlib.Path, 'write_text', _no_write):
    try:
        import refresh_repo_status as rrs
        _import_error = None
    except BaseException as error:  # the module still does its work at import time
        rrs, _import_error = None, error

SCOPE = 'GitHub API 元数据（星数、最近推送、归档、最新 Release）。不改变固定提交快照，也不代表重新阅读源码。'
SNAPSHOT = [
    {'id': 'alpha', 'repository': 'old-owner/alpha', 'sha': 'a' * 40, 'stars': 1},
    {'id': 'beta', 'repository': 'owner/beta', 'sha': 'b' * 40, 'stars': 2},
]
REPOS = {
    'old-owner/alpha': {'full_name': 'new-owner/alpha', 'archived': False, 'pushed_at': '2026-11-01T00:00:00Z',
                        'stargazers_count': 10, 'html_url': 'https://github.com/new-owner/alpha'},
    'owner/beta': {'full_name': 'owner/beta', 'archived': True, 'pushed_at': '2026-10-01T00:00:00Z',
                   'stargazers_count': 20, 'html_url': 'https://github.com/owner/beta'},
}
RELEASES = {'old-owner/alpha': {'tag_name': 'v1.2', 'published_at': '2026-10-30T00:00:00Z'}}
ROW_KEYS = ['id', 'snapshot_repository', 'repository', 'url', 'stars', 'pushed_at', 'archived', 'latest_release']


def _completed(returncode=0, stdout=''):
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr='')


def fake_gh_run(repos=REPOS, releases=RELEASES):
    """A subprocess.run stand-in that answers `gh api repos/<name>[/releases/latest]` from dicts."""
    calls = []

    def run(cmd, *args, **kwargs):
        calls.append(list(cmd))
        path = cmd[2]
        if path.endswith('/releases/latest'):
            name = path[len('repos/'):-len('/releases/latest')]
            data = releases.get(name)
        else:
            data = repos.get(path[len('repos/'):])
        if data is None:
            return _completed(1, '')
        return _completed(0, json.dumps(data) + '\n')
    return run, calls


def fake_query(repos=REPOS, releases=RELEASES):
    """A gh(path, jq) stand-in for helpers that accept an injected query function."""
    calls = []

    def query(path, *args, **kwargs):
        calls.append(path)
        if path.endswith('/releases/latest'):
            return releases.get(path[len('repos/'):-len('/releases/latest')])
        return repos.get(path[len('repos/'):])
    return query, calls


class ImportTests(unittest.TestCase):
    def test_import_has_no_side_effects(self):
        self.assertIsNone(_import_error, f'import raised {_import_error!r}')
        self.assertEqual(_runs, [], 'import ran a subprocess')
        self.assertEqual(_reads, [], 'import read a file')
        self.assertEqual(_writes, [], 'import wrote a file')

    def test_entry_points_exist(self):
        self.assertIsNotNone(rrs)
        self.assertTrue(callable(getattr(rrs, 'gh', None)))
        self.assertTrue(callable(getattr(rrs, 'main', None)))
        source = pathlib.Path(rrs.__file__).read_bytes().decode('utf-8')
        self.assertIn('if __name__ == "__main__":', source)

    def test_helpers_are_split_out(self):
        self.assertIsNotNone(rrs)
        own = [name for name, fn in inspect.getmembers(rrs, inspect.isfunction)
               if fn.__module__ == rrs.__name__ and name not in ('gh', 'main')]
        self.assertGreaterEqual(len(own), 3, f'expected row/collect/output helpers, found {own}')


class GhTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(rrs, f'module failed to import: {_import_error!r}')

    def test_nonzero_return_code_gives_none(self):
        with mock.patch.object(rrs.subprocess, 'run', return_value=_completed(1, '{"a": 1}')):
            self.assertIsNone(rrs.gh('repos/x/y', '.'))

    def test_empty_output_gives_none(self):
        with mock.patch.object(rrs.subprocess, 'run', return_value=_completed(0, '  \n')):
            self.assertIsNone(rrs.gh('repos/x/y', '.'))

    def test_success_parses_json_and_passes_arguments(self):
        with mock.patch.object(rrs.subprocess, 'run', return_value=_completed(0, '{"tag_name": "v1"}\n')) as run:
            self.assertEqual(rrs.gh('repos/x/y/releases/latest', '{tag_name}'), {'tag_name': 'v1'})
        self.assertEqual(run.call_args.args[0], ['gh', 'api', 'repos/x/y/releases/latest', '--jq', '{tag_name}'])


class MainTests(unittest.TestCase):
    """Drives main() with the snapshot read and status write intercepted."""

    def setUp(self):
        self.assertIsNotNone(rrs, f'module failed to import: {_import_error!r}')

    def run_main(self, repos=REPOS, releases=RELEASES):
        run, calls = fake_gh_run(repos, releases)
        written = {}
        real_read = pathlib.Path.read_text

        def read_text(path, *args, **kwargs):
            if path.name == 'repository-snapshot.json':
                return json.dumps(SNAPSHOT)
            return real_read(path, *args, **kwargs)

        def write_text(path, text, *args, **kwargs):
            written[path.name] = text
            return len(text)

        out = io.StringIO()
        with mock.patch.object(subprocess, 'run', run), \
                mock.patch.object(pathlib.Path, 'read_text', read_text), \
                mock.patch.object(pathlib.Path, 'write_text', write_text), \
                contextlib.redirect_stdout(out):
            rrs.main()
        return written, calls, out.getvalue()

    def test_writes_status_file_with_ordered_keys(self):
        written, _, printed = self.run_main()
        self.assertEqual(list(written), ['repository-status.json'])
        text = written['repository-status.json']
        self.assertTrue(text.endswith('}\n'))
        self.assertIn('  "retrieved_at"', text)  # indent=2
        self.assertIn(SCOPE, text)  # ensure_ascii=False keeps the Chinese text literal
        data = json.loads(text)
        self.assertEqual(list(data), ['retrieved_at', 'scope', 'repositories'])
        self.assertEqual(data['scope'], SCOPE)
        self.assertEqual([list(row) for row in data['repositories']], [ROW_KEYS, ROW_KEYS])
        self.assertIn('repositories 2 retrieved_at ', printed)

    def test_retrieved_at_is_seconds_with_timezone(self):
        written, _, printed = self.run_main()
        stamp = json.loads(written['repository-status.json'])['retrieved_at']
        self.assertRegex(stamp, r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$')
        self.assertTrue(re.search(r'retrieved_at ' + re.escape(stamp[:10]) + r'\s*$', printed))

    def test_renamed_repository_records_both_names(self):
        written, _, _ = self.run_main()
        alpha = json.loads(written['repository-status.json'])['repositories'][0]
        self.assertEqual(alpha['id'], 'alpha')
        self.assertEqual(alpha['snapshot_repository'], 'old-owner/alpha')
        self.assertEqual(alpha['repository'], 'new-owner/alpha')
        self.assertEqual(alpha['url'], 'https://github.com/new-owner/alpha')
        self.assertEqual(alpha['stars'], 10)
        self.assertEqual(alpha['latest_release'], {'tag_name': 'v1.2', 'published_at': '2026-10-30T00:00:00Z'})

    def test_missing_release_gives_none(self):
        written, _, _ = self.run_main()
        beta = json.loads(written['repository-status.json'])['repositories'][1]
        self.assertEqual(beta['snapshot_repository'], beta['repository'])
        self.assertIs(beta['archived'], True)
        self.assertIsNone(beta['latest_release'])

    def test_queries_use_snapshot_names(self):
        _, calls, _ = self.run_main()
        paths = [cmd[2] for cmd in calls]
        self.assertIn('repos/old-owner/alpha', paths)
        self.assertIn('repos/old-owner/alpha/releases/latest', paths)
        self.assertTrue(all(cmd[:2] == ['gh', 'api'] for cmd in calls))

    def test_lookup_failure_exits_with_name_and_writes_nothing(self):
        repos = {k: v for k, v in REPOS.items() if k != 'owner/beta'}
        with self.assertRaises(SystemExit) as caught:
            self.run_main(repos=repos)
        self.assertEqual(str(caught.exception.code), 'GitHub lookup failed: owner/beta')


class InjectedQueryTests(unittest.TestCase):
    """The snapshot walker takes (rows, query) so tests can swap gh for a stand-in."""

    def setUp(self):
        self.assertIsNotNone(rrs, f'module failed to import: {_import_error!r}')
        self.collect = self.find_collector()

    def find_collector(self):
        for name, fn in inspect.getmembers(rrs, inspect.isfunction):
            if fn.__module__ != rrs.__name__ or name in ('gh', 'main'):
                continue
            required = [p for p in inspect.signature(fn).parameters.values()
                        if p.default is p.empty and p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
            if len(required) != 2:
                continue
            query, calls = fake_query()
            try:
                with mock.patch.object(subprocess, 'run', _no_run):
                    result = fn(SNAPSHOT, query)
            except Exception:
                continue
            if calls and isinstance(result, list) and len(result) == 2 and isinstance(result[0], dict):
                return fn
        self.fail('no helper accepts (snapshot rows, query function) and returns status rows')

    def test_uses_injected_query_without_subprocess(self):
        query, calls = fake_query()
        with mock.patch.object(subprocess, 'run', _no_run):
            rows = self.collect(SNAPSHOT, query)
        self.assertIn('repos/owner/beta', calls)
        self.assertEqual([list(row) for row in rows], [ROW_KEYS, ROW_KEYS])
        self.assertEqual(rows[0]['repository'], 'new-owner/alpha')
        self.assertIsNone(rows[1]['latest_release'])

    def test_failed_lookup_exits_with_name(self):
        query, _ = fake_query(repos={'old-owner/alpha': REPOS['old-owner/alpha']})
        with self.assertRaises(SystemExit) as caught:
            self.collect(SNAPSHOT, query)
        self.assertEqual(str(caught.exception.code), 'GitHub lookup failed: owner/beta')


if __name__ == '__main__':
    unittest.main()
