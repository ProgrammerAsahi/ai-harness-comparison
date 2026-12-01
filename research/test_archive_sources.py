"""Tests for the fact-refresh page archiver, run against fake responses (no network, no repo writes)."""
import contextlib, gzip, hashlib, inspect, io, json, pathlib, sys, tempfile, unittest, urllib.request
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

# Importing must not read round.json, fetch pages or write the log; guard it so a module that
# still works at import time fails these tests instead of touching research/fact-refresh-sources.json.
_reads, _writes, _fetches = [], [], []
_importing = True


def _no_read(self, *args, **kwargs):
    _reads.append(self)
    raise RuntimeError('files must not be read on import')


def _no_write(self, *args, **kwargs):
    _writes.append(self)
    raise RuntimeError('files must not be written on import')


def _no_net(*args, **kwargs):
    if _importing:
        _fetches.append(args)
        raise RuntimeError('the network must not be used on import')
    # A default opener bound while importing still reaches whatever a test patched in.
    return urllib.request.urlopen(*args, **kwargs)


with mock.patch.object(pathlib.Path, 'read_text', _no_read), \
     mock.patch.object(pathlib.Path, 'write_text', _no_write), \
     mock.patch.object(urllib.request, 'urlopen', _no_net), \
     mock.patch.object(sys, 'argv', ['archive_sources.py']):
    try:
        import archive_sources as asrc
        _import_error = None
    except BaseException as error:  # the module still does its work at import time
        asrc, _import_error = None, error
_importing = False

R = pathlib.Path(__file__).resolve().parent
STAMP = '2026-12-01T00:00:00+00:00'


class FakeResponse:
    def __init__(self, raw, headers=None, url='https://example.com/final'):
        self.raw, self.headers, self.url = raw, dict(headers or {}), url

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self.raw

    def geturl(self):
        return self.url


def _no_real_network(*args, **kwargs):
    raise AssertionError('a test reached the real urlopen')


class Base(unittest.TestCase):
    def setUp(self):
        if asrc is None:
            self.fail(f'importing archive_sources read, wrote or fetched something: {_import_error!r}')
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = pathlib.Path(tmp.name)
        self.pages = self.tmp / 'pages'
        self.log = self.tmp / 'fact-refresh-sources.json'
        for patcher in (mock.patch.object(asrc, 'PAGES', self.pages),
                        mock.patch.object(asrc, 'LOG', self.log),
                        mock.patch.object(asrc, 'now', return_value=STAMP),
                        mock.patch.object(urllib.request, 'urlopen', _no_real_network)):
            patcher.start()
            self.addCleanup(patcher.stop)


class ImportAndConstants(Base):
    def test_import_reads_writes_and_fetches_nothing(self):
        self.assertEqual(_reads, [])
        self.assertEqual(_writes, [])
        self.assertEqual(_fetches, [])
        self.assertTrue(callable(asrc.main))

    def test_main_accepts_optional_argv(self):
        param = inspect.signature(asrc.main).parameters.get('argv')
        self.assertIsNotNone(param)
        self.assertIsNone(param.default)

    def test_kept_helpers_still_exist(self):
        for name in ('text_of', 'fetch', 'now'):
            self.assertTrue(callable(getattr(asrc, name)), name)


class OriginalConstants(unittest.TestCase):
    def test_pages_and_log_point_at_research(self):
        if asrc is None:
            self.fail(f'importing archive_sources read, wrote or fetched something: {_import_error!r}')
        self.assertEqual(pathlib.Path(asrc.PAGES), R / 'pages')
        self.assertEqual(pathlib.Path(asrc.LOG), R / 'fact-refresh-sources.json')

    def test_now_is_utc_iso_seconds(self):
        if asrc is None:
            self.fail(f'importing archive_sources read, wrote or fetched something: {_import_error!r}')
        stamp = asrc.now()
        self.assertRegex(stamp, r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$')


class TextOf(Base):
    def test_non_html_is_returned_unchanged(self):
        body = '  plain <b>text</b>\n\n  &amp; more  '
        self.assertEqual(asrc.text_of(body, 'text/plain; charset=utf-8'), body)
        self.assertEqual(asrc.text_of(body, ''), body)

    def test_html_drops_script_style_noscript_and_tags(self):
        body = ('<html><head><STYLE>p{color:red}</STYLE><script type="x">var a = "<p>";</script></head>'
                '<body><noscript>enable js</noscript><h1>Title</h1>\n\n<p>One   <em>two</em>\tthree</p></body></html>')
        out = asrc.text_of(body, 'text/html; charset=utf-8')
        self.assertEqual(out, 'Title One two three')

    def test_html_unescapes_entities_and_strips_edges(self):
        out = asrc.text_of('  <p>A &amp; B &lt;tag&gt; &#20013;&#25991;</p>  ', 'application/xhtml+xml')
        self.assertEqual(out, 'A & B <tag> 中文')


class Fetch(Base):
    SRC = {'key': 'demo', 'url': 'https://example.com/docs', 'supports': 'a claim'}

    def fetch(self, response=None, error=None, src=None):
        calls = []

        def opener(req, *args, **kwargs):
            calls.append((req, args, kwargs))
            if error is not None:
                raise error
            return response

        src = src or self.SRC
        if len(inspect.signature(asrc.fetch).parameters) > 1:
            rec = asrc.fetch(src, opener)
        else:
            with mock.patch.object(urllib.request, 'urlopen', opener):
                rec = asrc.fetch(src)
        return rec, calls

    def test_success_records_hashes_and_final_url(self):
        raw = '<p>Hello &amp; 世界</p>'.encode()
        rec, _ = self.fetch(FakeResponse(raw, {'Content-Type': 'text/html'}, 'https://example.com/docs/'))
        text = 'Hello & 世界'
        self.assertEqual(rec['key'], 'demo')
        self.assertEqual(rec['url'], 'https://example.com/docs')
        self.assertEqual(rec['supports'], 'a claim')
        self.assertEqual(rec['final_url'], 'https://example.com/docs/')
        self.assertEqual(rec['retrieved_at'], STAMP)
        self.assertEqual(rec['content_type'], 'text/html')
        self.assertEqual(rec['sha256'], hashlib.sha256(raw).hexdigest())
        self.assertEqual(rec['chars'], len(text))
        self.assertEqual(rec['text_sha256'], hashlib.sha256(text.encode()).hexdigest())
        self.assertNotIn('error', rec)

    def test_success_writes_txt_and_json_into_pages(self):
        raw = b'plain body\n'
        rec, _ = self.fetch(FakeResponse(raw, {'Content-Type': 'text/plain'}))
        self.assertEqual((self.pages / 'demo.txt').read_text(), 'plain body\n')
        saved = json.loads((self.pages / 'demo.json').read_text())
        self.assertEqual(saved, rec)

    def test_missing_supports_defaults_to_empty(self):
        rec, _ = self.fetch(FakeResponse(b'x', {'Content-Type': 'text/plain'}),
                            src={'key': 'nosup', 'url': 'https://example.com/n'})
        self.assertEqual(rec['supports'], '')

    def test_request_url_user_agent_and_timeout(self):
        _, calls = self.fetch(FakeResponse(b'x', {'Content-Type': 'text/plain'}))
        self.assertEqual(len(calls), 1)
        req, args, kwargs = calls[0]
        self.assertEqual(req.full_url, 'https://example.com/docs')
        self.assertIn('ai-harness-comparison', req.get_header('User-agent'))
        self.assertEqual(kwargs.get('timeout', args[0] if args else None), 40)

    def test_default_opener_is_urllib_urlopen(self):
        raw = b'from default'
        with mock.patch.object(urllib.request, 'urlopen',
                               return_value=FakeResponse(raw, {'Content-Type': 'text/plain'})) as urlopen:
            rec = asrc.fetch(self.SRC)
        self.assertEqual(urlopen.call_count, 1)
        self.assertEqual(rec['sha256'], hashlib.sha256(raw).hexdigest())

    def test_gzip_with_content_encoding_is_decompressed(self):
        plain = b'<p>zipped page</p>'
        rec, _ = self.fetch(FakeResponse(gzip.compress(plain),
                                         {'Content-Type': 'text/html', 'Content-Encoding': 'gzip'}))
        self.assertEqual((self.pages / 'demo.txt').read_text(), 'zipped page')
        self.assertEqual(rec['sha256'], hashlib.sha256(plain).hexdigest())

    def test_gzip_detected_by_magic_number_alone(self):
        plain = b'magic only'
        rec, _ = self.fetch(FakeResponse(gzip.compress(plain), {'Content-Type': 'text/plain'}))
        self.assertEqual((self.pages / 'demo.txt').read_text(), 'magic only')
        self.assertEqual(rec['chars'], len('magic only'))

    def test_error_is_recorded_truncated_and_nothing_written(self):
        rec, _ = self.fetch(error=OSError('x' * 500))
        self.assertEqual(rec['error'], 'x' * 200)
        self.assertEqual(rec['retrieved_at'], STAMP)
        self.assertEqual(rec['key'], 'demo')
        for key in ('sha256', 'chars', 'text_sha256', 'content_type'):
            self.assertNotIn(key, rec)
        self.assertEqual(list(self.pages.glob('*')) if self.pages.exists() else [], [])


def _merge_function():
    known = {'text_of', 'fetch', 'now', 'main'}
    found = []
    for name, fn in inspect.getmembers(asrc, inspect.isfunction):
        if name in known or fn.__module__ != asrc.__name__:
            continue
        params = [p for p in inspect.signature(fn).parameters.values()
                  if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD) and p.default is p.empty]
        if len(params) == 3:
            found.append(fn)
    return found


class MergeRound(Base):
    SPEC = {'round': 'R2', 'scope': 'new scope', 'sources': []}
    RECORDS = [{'key': 'a', 'url': 'https://a'}, {'key': 'b', 'url': 'https://b', 'error': 'boom'}]

    def merge(self, log, spec, records):
        candidates = _merge_function()
        self.assertTrue(candidates, 'no function taking (log, spec, records) was split out')
        errors = []
        for fn in candidates:
            try:
                out = fn(json.loads(json.dumps(log)) if log is not None else None, spec, records)
            except Exception as error:
                errors.append(error)
                continue
            if isinstance(out, dict) and 'rounds' in out:
                return out
        self.fail(f'no candidate merged a round: {errors!r}')

    def test_none_log_starts_fresh(self):
        out = self.merge(None, self.SPEC, self.RECORDS)
        self.assertEqual(out['rounds'], [{'round': 'R2', 'scope': 'new scope', 'sources': self.RECORDS}])

    def test_same_round_replaced_and_others_kept(self):
        log = {'rounds': [{'round': 'R1', 'scope': 'one', 'sources': [{'key': 'old1'}]},
                          {'round': 'R2', 'scope': 'stale', 'sources': [{'key': 'stale'}]},
                          {'round': 'R3', 'scope': 'three', 'sources': []}]}
        out = self.merge(log, self.SPEC, self.RECORDS)
        rounds = out['rounds']
        self.assertEqual([r['round'] for r in rounds], ['R1', 'R3', 'R2'])
        self.assertEqual(rounds[0], log['rounds'][0])
        self.assertEqual(rounds[1], log['rounds'][2])
        self.assertEqual(rounds[-1]['scope'], 'new scope')
        self.assertEqual(rounds[-1]['sources'], self.RECORDS)

    def test_other_top_level_keys_survive(self):
        log = {'note': 'keep me', 'rounds': []}
        out = self.merge(log, self.SPEC, self.RECORDS)
        self.assertEqual(out.get('note'), 'keep me')


class Main(Base):
    def run_main(self, spec, records, existing=None):
        round_path = self.tmp / 'round.json'
        round_path.write_text(json.dumps(spec))
        if existing is not None:
            self.log.write_text(json.dumps(existing))
        by_key = {r['key']: r for r in records}
        with mock.patch.object(sys, 'argv', ['archive_sources.py', str(round_path)]), \
             mock.patch.object(asrc, 'fetch', side_effect=lambda src, *a, **k: by_key[src['key']]) as fetch, \
             contextlib.redirect_stdout(io.StringIO()) as stdout:
            asrc.main()
        return fetch, stdout.getvalue()

    SPEC = {'round': 'R1', 'scope': 'scope one',
            'sources': [{'key': 'ok1', 'url': 'https://a'}, {'key': 'bad1', 'url': 'https://b'},
                        {'key': 'ok2', 'url': 'https://c'}, {'key': 'bad2', 'url': 'https://d'}]}
    RECORDS = [{'key': 'ok1', 'sha256': '1'}, {'key': 'bad1', 'error': 'nope'},
               {'key': 'ok2', 'sha256': '2'}, {'key': 'bad2', 'error': 'timeout'}]

    def test_prints_counts_and_failed_keys(self):
        _, printed = self.run_main(self.SPEC, self.RECORDS)
        self.assertEqual(printed.strip().splitlines()[-1], 'archived 2 failed 2 bad1 bad2')

    def test_all_success_prints_zero_failed(self):
        spec = {'round': 'R9', 'scope': 's', 'sources': [{'key': 'only', 'url': 'https://x'}]}
        _, printed = self.run_main(spec, [{'key': 'only', 'sha256': 'h'}])
        self.assertEqual(printed.strip().splitlines()[-1], 'archived 1 failed 0')

    def test_fetches_every_source_in_order(self):
        fetch, _ = self.run_main(self.SPEC, self.RECORDS)
        self.assertEqual([c.args[0]['key'] for c in fetch.call_args_list], ['ok1', 'bad1', 'ok2', 'bad2'])

    def test_creates_log_when_missing(self):
        self.run_main(self.SPEC, self.RECORDS)
        text = self.log.read_text()
        self.assertTrue(text.endswith('}\n'))
        data = json.loads(text)
        self.assertEqual(data['rounds'], [{'round': 'R1', 'scope': 'scope one', 'sources': self.RECORDS}])
        self.assertEqual(text, json.dumps(data, ensure_ascii=False, indent=2) + '\n')

    def test_replaces_same_round_and_keeps_others(self):
        existing = {'rounds': [{'round': 'R0', 'scope': 'zero', 'sources': [{'key': 'z'}]},
                               {'round': 'R1', 'scope': 'old', 'sources': [{'key': 'gone'}]}]}
        self.run_main(self.SPEC, self.RECORDS, existing)
        rounds = json.loads(self.log.read_text())['rounds']
        self.assertEqual([r['round'] for r in rounds], ['R0', 'R1'])
        self.assertEqual(rounds[0], existing['rounds'][0])
        self.assertEqual(rounds[1]['scope'], 'scope one')
        self.assertNotIn({'key': 'gone'}, rounds[1]['sources'])


if __name__ == '__main__':
    unittest.main()
