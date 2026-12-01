"""Tests for the GitHub repository collector, run on in-memory tarballs (no network, no git, no repo writes)."""
import contextlib, hashlib, inspect, io, json, pathlib, re, shutil, subprocess, sys, tarfile, tempfile, unittest, urllib.request
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# Importing must not touch the network, run git or write files; guard it so a module that still
# does work at import time fails these tests instead of reaching GitHub or research/repos/.
_import_calls = []


def _forbidden(label):
    def fail(*args, **kwargs):
        _import_calls.append((label, args))
        raise RuntimeError(label + ' must not run on import')
    return fail


with contextlib.ExitStack() as _stack:
    _stack.enter_context(mock.patch.object(subprocess, 'run', _forbidden('subprocess.run')))
    _stack.enter_context(mock.patch.object(subprocess, 'check_output', _forbidden('subprocess.check_output')))
    _stack.enter_context(mock.patch.object(subprocess, 'Popen', _forbidden('subprocess.Popen')))
    _stack.enter_context(mock.patch.object(urllib.request, 'urlopen', _forbidden('urlopen')))
    _stack.enter_context(mock.patch.object(pathlib.Path, 'write_text', _forbidden('write_text')))
    _stack.enter_context(mock.patch.object(pathlib.Path, 'write_bytes', _forbidden('write_bytes')))
    _stack.enter_context(mock.patch.object(pathlib.Path, 'mkdir', _forbidden('mkdir')))
    try:
        import collect_repos as cr
        _import_error = None
    except Exception as error:  # the module still does its work at import time
        cr, _import_error = None, error

FAKE_NAME = 'acceptance-fake-repo'
REAL_REPOS_DIR = HERE / 'repos'
LIMIT = 700000


def _find_filter():
    """Locate the pure "keep this tar member?" helper without depending on its name."""
    if cr is None:
        return None
    found = []
    for name, fn in inspect.getmembers(cr, inspect.isfunction):
        if fn.__module__ != cr.__name__ or name in ('get', 'collect', 'main'):
            continue
        try:
            required = [p for p in inspect.signature(fn).parameters.values()
                        if p.default is inspect.Parameter.empty
                        and p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
        except (TypeError, ValueError):
            continue
        if len(required) != 2:
            continue
        try:
            if fn('docs/guide.md', 10) == 'doc':
                found.append((name, fn))
        except Exception:
            continue
    return found[0] if found else None


class FakeOutput(str):
    """Works both as subprocess.check_output text and as a CompletedProcess."""
    returncode = 0
    stderr = ''

    @property
    def stdout(self):
        return str(self)

    def check_returncode(self):
        return None


def _tarball(members):
    """members: list of (name, bytes or None for a directory)."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w:gz') as tf:
        for name, data in members:
            info = tarfile.TarInfo(name)
            if data is None:
                info.type = tarfile.DIRTYPE
                tf.addfile(info)
            else:
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


BIG_DOC = b'x' * (LIMIT + 1)
TOP = 'owner-real-abc123/'
MEMBERS = [
    (TOP, None),
    (TOP + 'README.md', b'# Readme\n'),
    (TOP + 'src', None),
    (TOP + 'src/agent.py', b'print("agent")\n'),
    (TOP + 'src/util.py', b'x = 1\n'),
    (TOP + 'src/agent.test.ts', b'test()\n'),
    (TOP + 'node_modules/pkg/agent.js', b'module.exports = 1\n'),
    (TOP + 'docs/testing.md', b'# Testing\n'),
    (TOP + 'docs/big.md', BIG_DOC),
    (TOP + 'src/locales/zh/agent.json', b'{}\n'),
]
EXPECTED_TREE = ['README.md', 'src/agent.py', 'src/util.py', 'src/agent.test.ts',
                 'node_modules/pkg/agent.js', 'docs/testing.md', 'docs/big.md',
                 'src/locales/zh/agent.json']
EXPECTED_SAVED = {
    'README.md': (b'# Readme\n', 'doc'),
    'src/agent.py': (b'print("agent")\n', 'source'),
    'docs/testing.md': (b'# Testing\n', 'doc'),
}
META = {'full_name': 'owner/real', 'stargazers_count': 42, 'pushed_at': '2026-01-01T00:00:00Z', 'archived': False}


class Fakes:
    def __init__(self, tar_bytes=None, get_error=None):
        self.tar_bytes = tar_bytes if tar_bytes is not None else _tarball(MEMBERS)
        self.get_error = get_error
        self.urls, self.commands = [], []

    def get(self, url, *args, **kwargs):
        self.urls.append(url)
        if self.get_error is not None:
            raise self.get_error
        if url.startswith('https://api.github.com/'):
            return io.BytesIO(json.dumps(META).encode())
        if url.startswith('https://codeload.github.com/'):
            return io.BytesIO(self.tar_bytes)
        raise AssertionError('unexpected url ' + url)

    def run(self, *args, **kwargs):
        self.commands.append(args[0] if args else kwargs.get('args'))
        return FakeOutput('abc123\tHEAD\n')


def _classify(param):
    lowered = param.lower()
    if any(k in lowered for k in ('root', 'dir', 'base', 'dest', 'path', 'out')):
        return 'root'
    if any(k in lowered for k in ('get', 'fetch', 'open', 'http', 'url', 'request')):
        return 'get'
    if any(k in lowered for k in ('run', 'sub', 'proc', 'git', 'check', 'cmd', 'exec', 'ls', 'shell')):
        return 'run'
    return None


@unittest.skipIf(cr is None, f'collect_repos failed to import: {_import_error!r}')
class CollectorCase(unittest.TestCase):
    def setUp(self):
        self._repos_existed = REAL_REPOS_DIR.exists()
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(self._cleanup_real_repos)
        # Belt and braces: nothing in these tests may reach the network or run git.
        for target, attr in ((urllib.request, 'urlopen'), (subprocess, 'run'),
                             (subprocess, 'check_output'), (subprocess, 'Popen')):
            patcher = mock.patch.object(target, attr, side_effect=AssertionError(attr + ' must be mocked'))
            patcher.start()
            self.addCleanup(patcher.stop)

    def _cleanup_real_repos(self):
        leaked = REAL_REPOS_DIR / FAKE_NAME
        if leaked.exists():
            shutil.rmtree(leaked, True)
        if not self._repos_existed and REAL_REPOS_DIR.exists() and not any(REAL_REPOS_DIR.iterdir()):
            REAL_REPOS_DIR.rmdir()

    def run_collect(self, fakes, item=(FAKE_NAME, 'owner/req')):
        kwargs = {}
        params = list(inspect.signature(cr.collect).parameters)[1:]
        for param in params:
            kind = _classify(param)
            if kind == 'root':
                kwargs[param] = self.tmp
            elif kind == 'get':
                kwargs[param] = fakes.get
            elif kind == 'run':
                kwargs[param] = fakes.run
        with mock.patch.object(cr, 'ROOT', self.tmp), \
                mock.patch.object(cr, 'get', fakes.get), \
                mock.patch.object(cr.subprocess, 'check_output', fakes.run), \
                mock.patch.object(cr.subprocess, 'run', fakes.run):
            result = cr.collect(item, **kwargs)
        self.assertFalse((REAL_REPOS_DIR / FAKE_NAME).exists(), 'collect wrote into research/repos/')
        return result

    def find_output(self, filename):
        hits = [p for p in self.tmp.rglob(filename) if p.parent.name == FAKE_NAME]
        self.assertEqual(len(hits), 1, f'expected exactly one {filename}, got {hits}')
        return hits[0]


class ImportTests(unittest.TestCase):
    def test_import_has_no_side_effects(self):
        self.assertIsNone(_import_error, f'importing collect_repos failed: {_import_error!r}')
        self.assertEqual(_import_calls, [])

    def test_public_names_kept(self):
        self.assertIsNotNone(cr)
        self.assertEqual(cr.REPOS['codex'], 'openai/codex')
        self.assertEqual(cr.REPOS['claude-code'], 'anthropics/claude-code')
        self.assertEqual(cr.HEADERS['Accept'], 'application/vnd.github+json')
        self.assertTrue(callable(cr.get) and callable(cr.collect))
        self.assertTrue(callable(getattr(cr, 'main', None)), 'main(argv=None) is required')

    def test_get_uses_headers_and_urlopen(self):
        self.assertIsNotNone(cr)
        with mock.patch.object(cr.urllib.request, 'urlopen', return_value='resp') as urlopen:
            self.assertEqual(cr.get('https://example.invalid/x'), 'resp')
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, 'https://example.invalid/x')
        self.assertEqual(request.get_header('Accept'), 'application/vnd.github+json')

    def test_main_entry_kept(self):
        source = (HERE / 'collect_repos.py').read_text(encoding='utf-8')
        self.assertTrue(re.search(r"^if __name__ ?== ?['\"]__main__['\"]:", source, re.M), 'entry point missing')
        self.assertTrue(re.search(r'^def main\(argv=None\)', source, re.M), 'main(argv=None) missing')


class FilterTests(unittest.TestCase):
    def setUp(self):
        found = _find_filter()
        self.assertIsNotNone(found, 'no pure function (rel, size) -> None/"doc"/"source" found in collect_repos')
        self.decide = found[1]

    def test_docs_always_kept(self):
        self.assertEqual(self.decide('docs/guide.md', 10), 'doc')
        self.assertEqual(self.decide('README.MD', 10), 'doc')
        self.assertEqual(self.decide('docs/page.mdx', 10), 'doc')
        self.assertEqual(self.decide('docs/index.rst', 10), 'doc')
        self.assertEqual(self.decide('docs/testing.md', 10), 'doc', 'test keyword must not drop docs')
        self.assertEqual(self.decide('CHANGELOG-snapshot.md', 10), 'doc')

    def test_skipped_directories(self):
        for rel in ('node_modules/pkg/agent.ts', 'packages/a/node_modules/x/README.md',
                    'src/locales/zh/agent.json', 'locales/en/README.md', 'vendor/agent.go',
                    'third_party/tool.py', 'tests/fixtures/agent.py', 'src/__snapshots__/agent.ts',
                    'translations/README.md'):
            with self.subTest(rel=rel):
                self.assertIsNone(self.decide(rel, 10))

    def test_source_needs_keyword(self):
        self.assertIsNone(self.decide('src/utils.py', 10))
        self.assertIsNone(self.decide('src/helpers/strings.ts', 10))
        self.assertEqual(self.decide('src/agent/loop.ts', 10), 'source')
        self.assertEqual(self.decide('src/Agent.PY', 10), 'source')
        self.assertEqual(self.decide('config/settings.toml', 10), 'source')
        self.assertIsNone(self.decide('assets/agent.png', 10), 'unknown extensions are not source')

    def test_source_with_test_like_words_dropped(self):
        for rel in ('src/agent_test.py', 'src/agent.spec.ts', 'tool/Cargo.lock.json', 'src/agentSnapshot.ts',
                    'tests/session.py'):
            with self.subTest(rel=rel):
                self.assertIsNone(self.decide(rel, 10))

    def test_size_limit(self):
        self.assertEqual(self.decide('docs/big.md', LIMIT), 'doc')
        self.assertIsNone(self.decide('docs/big.md', LIMIT + 1))
        self.assertEqual(self.decide('src/agent.py', LIMIT), 'source')
        self.assertIsNone(self.decide('src/agent.py', LIMIT + 1))

    def test_parent_segments_rejected(self):
        self.assertIsNone(self.decide('../evil.md', 10))
        self.assertIsNone(self.decide('docs/../agent.py', 10))
        self.assertEqual(self.decide('docs/a..b.md', 10), 'doc', 'only whole ".." segments are rejected')

    def test_pure(self):
        with mock.patch.object(pathlib.Path, 'exists', side_effect=AssertionError('filesystem access')), \
                mock.patch.object(pathlib.Path, 'write_text', side_effect=AssertionError('write')):
            self.assertEqual(self.decide('src/agent.py', 1), 'source')


class CollectTests(CollectorCase):
    def test_collect_from_tarball(self):
        fakes = Fakes()
        found = _find_filter()
        calls = []
        patches = contextlib.ExitStack()
        if found:
            name, original = found

            def spy(*args, **kwargs):
                calls.append(args)
                return original(*args, **kwargs)
            patches.enter_context(mock.patch.object(cr, name, spy))
        with patches:
            result = self.run_collect(fakes)

        self.assertNotIn('error', result, result)
        self.assertEqual(result['name'], FAKE_NAME)
        self.assertEqual(result['repo'], 'owner/real')
        self.assertEqual(result['sha'], 'abc123')
        self.assertEqual(result['stars'], 42)
        self.assertEqual(result['tree_files'], len(EXPECTED_TREE))
        self.assertEqual(result['saved_files'], len(EXPECTED_SAVED))
        self.assertEqual(list(result), ['name', 'repo', 'sha', 'stars', 'pushed_at', 'archived', 'tree_files', 'saved_files'])

        self.assertEqual(fakes.urls, ['https://api.github.com/repos/owner/req',
                                      'https://codeload.github.com/owner/real/tar.gz/abc123'])
        self.assertEqual(len(fakes.commands), 1)
        self.assertEqual(list(fakes.commands[0]), ['git', 'ls-remote', 'https://github.com/owner/real.git', 'HEAD'])

        dest = self.find_output('manifest.json').parent
        manifest = json.loads((dest / 'manifest.json').read_text())
        self.assertEqual(list(manifest), ['repo', 'sha', 'retrieved_at', 'files'])
        self.assertEqual(manifest['repo'], 'owner/real')
        self.assertEqual(manifest['sha'], 'abc123')
        by_path = {f['path']: f for f in manifest['files']}
        self.assertEqual(set(by_path), set(EXPECTED_SAVED))
        for rel, (data, kind) in EXPECTED_SAVED.items():
            with self.subTest(rel=rel):
                entry = by_path[rel]
                self.assertEqual(list(entry), ['path', 'bytes', 'sha256', 'kind'])
                self.assertEqual(entry['bytes'], len(data))
                self.assertEqual(entry['sha256'], hashlib.sha256(data).hexdigest())
                self.assertEqual(entry['kind'], kind)
                self.assertEqual((dest / 'files' / rel).read_bytes(), data)
        self.assertFalse((dest / 'files' / 'src' / 'util.py').exists())
        self.assertFalse((dest / 'files' / 'docs' / 'big.md').exists())
        self.assertFalse((dest / 'files' / 'node_modules').exists())

        self.assertEqual((dest / 'tree.txt').read_text().split('\n'), EXPECTED_TREE)
        tree = json.loads((dest / 'tree.json').read_text())
        self.assertEqual([x['path'] for x in tree], EXPECTED_TREE)
        self.assertEqual({x['path']: x['size'] for x in tree}['docs/big.md'], LIMIT + 1)
        self.assertEqual(json.loads((dest / 'metadata.json').read_text())['full_name'], 'owner/real')
        self.assertFalse((dest / 'error.txt').exists())

        self.assertIsNotNone(found, 'collect must use the extracted filter function')
        called = {args[0] for args in calls}
        self.assertTrue(set(EXPECTED_TREE) <= called, called)

    def test_parent_segments_never_written(self):
        fakes = Fakes(_tarball([(TOP + 'README.md', b'ok\n'), (TOP + '../escape.md', b'bad\n')]))
        result = self.run_collect(fakes)
        self.assertNotIn('error', result, result)
        dest = self.find_output('manifest.json').parent
        self.assertEqual((dest / 'tree.txt').read_text().split('\n'), ['README.md'])
        self.assertEqual(list(self.tmp.rglob('escape.md')), [])

    def test_cached_manifest_skips_requests(self):
        for dest in (self.tmp / 'repos' / FAKE_NAME, self.tmp / FAKE_NAME):
            dest.mkdir(parents=True)
            (dest / 'manifest.json').write_text('{}')
        fakes = Fakes()
        result = self.run_collect(fakes)
        self.assertEqual(result, {'name': FAKE_NAME, 'status': 'cached'})
        self.assertEqual(fakes.urls, [])
        self.assertEqual(fakes.commands, [])

    def test_network_error_writes_error_txt(self):
        fakes = Fakes(get_error=OSError('network down'))
        result = self.run_collect(fakes)
        self.assertEqual(result, {'name': FAKE_NAME, 'error': 'network down'})
        self.assertEqual(self.find_output('error.txt').read_text(), 'network down')
        self.assertEqual(fakes.commands, [])
        self.assertEqual(list(self.tmp.rglob('manifest.json')), [])


@unittest.skipIf(cr is None, f'collect_repos failed to import: {_import_error!r}')
class MainTests(unittest.TestCase):
    def run_main(self, argv):
        self.assertTrue(callable(getattr(cr, 'main', None)), 'main(argv=None) is required')
        seen = []

        def fake_collect(item, *args, **kwargs):
            seen.append(tuple(item))
            return {'name': item[0], 'status': 'cached'}
        out = io.StringIO()
        with mock.patch.object(cr, 'collect', fake_collect), \
                mock.patch.object(urllib.request, 'urlopen', side_effect=AssertionError('network')), \
                mock.patch.object(subprocess, 'run', side_effect=AssertionError('subprocess')), \
                mock.patch.object(subprocess, 'check_output', side_effect=AssertionError('subprocess')), \
                contextlib.redirect_stdout(out):
            cr.main(argv)
        return seen, out.getvalue()

    def test_only_named_repos(self):
        seen, out = self.run_main(['aider', 'codex', 'no-such-repo'])
        self.assertEqual(sorted(seen), [('aider', 'Aider-AI/aider'), ('codex', 'openai/codex')])
        lines = [json.loads(line) for line in out.splitlines() if line.strip()]
        self.assertEqual([x['name'] for x in lines], [k for k in cr.REPOS if k in ('aider', 'codex')])
        self.assertEqual(lines[0], {'name': 'codex', 'status': 'cached'})

    def test_single_repo(self):
        seen, out = self.run_main(['pi'])
        self.assertEqual(seen, [('pi', 'earendil-works/pi')])
        self.assertEqual(out, json.dumps({'name': 'pi', 'status': 'cached'}) + '\n')

    def test_no_names_means_all(self):
        seen, _ = self.run_main([])
        self.assertEqual(sorted(seen), sorted(cr.REPOS.items()))


if __name__ == '__main__':
    unittest.main()
