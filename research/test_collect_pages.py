"""Tests for the documentation page collector, run with a fake opener in a temporary directory.

Nothing here touches the network or research/pages/: the opener passed to fetch is always a
fake, urllib.request.urlopen is replaced by a guard, and output goes to a throwaway directory.
"""
import contextlib, hashlib, inspect, io, json, pathlib, sys, tempfile, unittest, urllib.request
from datetime import datetime
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

# Importing must not read or write files or open URLs; guard it so a module that still does any
# of that fails these tests instead of touching research/pages/ or the network.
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
        mock.patch.object(pathlib.Path, 'write_text', _no_write), \
        mock.patch.object(pathlib.Path, 'mkdir', _no_write), \
        mock.patch.object(urllib.request, 'urlopen', _no_download), \
        mock.patch.object(sys, 'argv', ['collect_pages.py', 'no-such-pages.json']), \
        contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    try:
        import collect_pages as cp
        _import_error = None
    except BaseException as error:  # the module still does its work at import time
        cp, _import_error = None, error

META_KEYS = ['key', 'url', 'final_url', 'retrieved_at', 'content_type', 'sha256', 'chars']


class FakeResponse:
    def __init__(self, body, url, content_type):
        self._body = body
        self.url = url
        self.headers = {'Content-Type': content_type}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_opener(body, final_url='https://example.com/final', content_type='text/html; charset=utf-8'):
    return mock.Mock(side_effect=lambda *args, **kwargs: FakeResponse(body, final_url, content_type))


def _fetch_kwargs(opener, out):
    """Map the injected opener and output directory onto fetch's optional parameter names."""
    names = list(inspect.signature(cp.fetch).parameters)[1:]
    opener_name = next((n for n in names if 'open' in n.lower()), None)
    out_name = next((n for n in names if n != opener_name and
                     any(word in n.lower() for word in ('out', 'dir', 'dest', 'page', 'root', 'path'))), None)
    if opener_name is None or out_name is None:
        raise AssertionError(f'fetch needs optional opener and output-directory parameters, got {names}')
    return {opener_name: opener, out_name: out}


def run_fetch(item, opener, out):
    with mock.patch.object(urllib.request, 'urlopen', _no_download):
        return cp.fetch(item, **_fetch_kwargs(opener, out))


def parse_html(markup):
    parser = cp.TextParser()
    parser.feed(markup)
    return ''.join(parser.parts)


class ModuleTest(unittest.TestCase):
    def test_import_has_no_side_effects(self):
        self.assertIsNone(_import_error)
        self.assertEqual((_reads, _writes, _downloads), ([], [], []))

    def test_entry_points_exist(self):
        self.assertIsNotNone(cp)
        self.assertTrue(callable(getattr(cp, 'TextParser', None)))
        self.assertTrue(callable(getattr(cp, 'fetch', None)))
        self.assertTrue(callable(getattr(cp, 'main', None)))

    def test_script_keeps_main_guard(self):
        source = pathlib.Path(cp.__file__).read_text(encoding='utf-8')
        self.assertRegex(source, r'''if __name__ ?== ?['"]__main__['"]:''')


class TextParserTest(unittest.TestCase):
    def test_hides_script_style_and_svg(self):
        text = parse_html('<p>keep</p><script>var x = 1;</script><style>p{}</style>'
                          '<svg><title>icon</title></svg><p>also</p>')
        self.assertIn('keep', text)
        self.assertIn('also', text)
        for hidden in ('var x', 'p{}', 'icon'):
            self.assertNotIn(hidden, text)

    def test_hides_nested_hidden_tags_until_outermost_closes(self):
        text = parse_html('<svg><g><style>.a{}</style>inner</g><script>s()</script>tail</svg>after')
        for hidden in ('.a{}', 'inner', 's()', 'tail'):
            self.assertNotIn(hidden, text)
        self.assertIn('after', text)

    def test_block_tags_start_new_lines(self):
        text = parse_html('<div>one</div><p>two</p><h2>three</h2><ul><li>four</li></ul>five<br>six')
        lines = [line for line in text.split('\n') if line]
        self.assertEqual(lines, ['one', 'two', 'three', 'four', 'five', 'six'])

    def test_inline_tags_do_not_break_lines(self):
        text = parse_html('<p>a <b>bold</b> and <a href="#">link</a></p>')
        self.assertIn('a bold and link', text)


class FetchTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.out = pathlib.Path(self._tmp.name) / 'pages'

    def tearDown(self):
        self._tmp.cleanup()

    def written(self):
        return sorted(p.name for p in self.out.iterdir()) if self.out.exists() else []

    def test_html_success_writes_text_and_metadata(self):
        body = '<html><head><script>x()</script></head><body><h1>标题</h1><p>正文</p></body></html>'.encode()
        opener = fake_opener(body, final_url='https://example.com/docs/')
        meta = run_fetch(('doc', 'https://example.com/docs'), opener, self.out)

        opener.assert_called_once()
        request = opener.call_args.args[0]
        self.assertEqual(request.full_url, 'https://example.com/docs')
        self.assertIn('harness research', request.get_header('User-agent'))

        text = (self.out / 'doc.txt').read_text(encoding='utf-8')
        self.assertIn('标题', text)
        self.assertIn('正文', text)
        self.assertNotIn('x()', text)

        stored_text = (self.out / 'doc.json').read_text(encoding='utf-8')
        stored = json.loads(stored_text)
        self.assertEqual(list(stored), META_KEYS)
        self.assertEqual(stored, meta)
        self.assertEqual(stored['key'], 'doc')
        self.assertEqual(stored['url'], 'https://example.com/docs')
        self.assertEqual(stored['final_url'], 'https://example.com/docs/')
        self.assertEqual(stored['content_type'], 'text/html; charset=utf-8')
        self.assertEqual(stored['sha256'], hashlib.sha256(body).hexdigest())
        self.assertEqual(stored['chars'], len(text))
        self.assertIsNotNone(datetime.fromisoformat(stored['retrieved_at']).tzinfo)

    def test_html_blank_lines_collapse_to_one(self):
        body = b'<div>a</div>\n\n   \n\n<p>b</p>\n \n\n<section>c</section>'
        run_fetch(('blank', 'https://example.com/b'), fake_opener(body), self.out)
        text = (self.out / 'blank.txt').read_text(encoding='utf-8')
        self.assertNotRegex(text, r'\n[ \t]*\n[ \t]*\n')
        self.assertIn('a\n\nb', text)
        self.assertIn('b\n\nc', text)

    def test_non_html_is_saved_verbatim(self):
        content = 'line 1\n\n\n\n<p>not parsed</p>\n  中文\n'
        body = content.encode()
        meta = run_fetch(('plain', 'https://example.com/p.txt'),
                         fake_opener(body, content_type='text/plain; charset=utf-8'), self.out)
        self.assertEqual((self.out / 'plain.txt').read_text(encoding='utf-8'), content)
        self.assertEqual(meta['chars'], len(content))
        self.assertEqual(meta['sha256'], hashlib.sha256(body).hexdigest())
        self.assertEqual(meta['content_type'], 'text/plain; charset=utf-8')

    def test_existing_metadata_is_cached_without_opening(self):
        self.out.mkdir()
        (self.out / 'old.json').write_text('{"key": "old"}', encoding='utf-8')
        opener = fake_opener(b'unused')
        result = run_fetch(('old', 'https://example.com/old'), opener, self.out)
        self.assertEqual(result, {'key': 'old', 'status': 'cached'})
        opener.assert_not_called()
        self.assertEqual(self.written(), ['old.json'])

    def test_opener_error_returns_only_error_and_writes_nothing(self):
        opener = mock.Mock(side_effect=OSError('boom'))
        result = run_fetch(('bad', 'https://example.com/bad'), opener, self.out)
        self.assertEqual(set(result), {'key', 'url', 'error'})
        self.assertEqual(result['key'], 'bad')
        self.assertEqual(result['url'], 'https://example.com/bad')
        self.assertIn('boom', result['error'])
        self.assertEqual(self.written(), [])


class MainTest(unittest.TestCase):
    def test_prints_one_json_line_per_page_in_order(self):
        pages = {'alpha': 'https://example.com/a', '中文': 'https://example.com/z', 'beta': 'https://example.com/b'}
        seen = []

        def fake_fetch(item, *args, **kwargs):
            seen.append(item)
            key, url = item
            return {'key': key, 'url': url, 'error': f'mock {key}'}

        with tempfile.TemporaryDirectory() as tmp:
            source = pathlib.Path(tmp) / 'pages-test.json'
            source.write_text(json.dumps(pages, ensure_ascii=False), encoding='utf-8')
            stdout = io.StringIO()
            with mock.patch.object(cp, 'fetch', fake_fetch), \
                    mock.patch.object(urllib.request, 'urlopen', _no_download), \
                    contextlib.redirect_stdout(stdout):
                cp.main([str(source)])

        self.assertEqual(sorted(seen), sorted(pages.items()))
        lines = stdout.getvalue().splitlines()
        self.assertEqual([json.loads(line) for line in lines],
                         [{'key': k, 'url': u, 'error': f'mock {k}'} for k, u in pages.items()])
        self.assertIn('"中文"', lines[1])
        self.assertEqual(_downloads, [])


if __name__ == '__main__':
    unittest.main()
