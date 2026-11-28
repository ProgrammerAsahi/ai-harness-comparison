"""Tests for the legacy-anchor freezer, run on hand-written HTML (no Git history, no repo writes)."""
import contextlib, io, json, pathlib, subprocess, sys, unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

# Importing must not run git or write files; guard it so a module that still does both
# fails these tests instead of touching research/legacy-anchors.json.
_git_calls, _writes = [], []


def _no_git(*args, **kwargs):
    _git_calls.append(args)
    raise RuntimeError('git must not run on import')


def _no_write(self, *args, **kwargs):
    _writes.append(self)
    raise RuntimeError('files must not be written on import')


with mock.patch.object(subprocess, 'run', _no_git), mock.patch.object(pathlib.Path, 'write_text', _no_write):
    try:
        import build_legacy_anchors as bla
        _import_error = None
    except Exception as error:  # the module still does its work at import time
        bla, _import_error = None, error

TOOL_HTML = '''
<h1 id="chapter-3">第三章</h1>
<h2 id="chapter-3-h1" class="x">A01  <code>Claude</code>   Code</h2>
<h3 id="chapter-3-h2">架构 <em>概览</em></h3>
<h4 id="chapter-3-h3">权限
  模型</h4>
<h2 id="chapter-3-h4">选型建议</h2>
<h3 id="chapter-3-h5">先看场景</h3>
<h4 id="chapter-3-h6">细节</h4>
<h2 id="chapter-3-h7">A1 不算编号</h2>
<h2 id="chapter-3-h8">B12不带空格</h2>
'''


class ParseHeadings(unittest.TestCase):
    def setUp(self):
        if bla is None:
            self.fail(f'importing build_legacy_anchors ran git or wrote files: {_import_error!r}')

    def parse(self, html, source='src'):
        return bla.parse_headings(html, source)

    def test_import_runs_no_git_and_writes_nothing(self):
        self.assertEqual(_git_calls, [])
        self.assertEqual(_writes, [])
        self.assertTrue(callable(bla.main))

    def test_entry_has_inventory_keys_and_source(self):
        entry = self.parse(TOOL_HTML, 'abc1234')['chapter-3-h1']
        self.assertEqual(set(entry), {'chapter', 'depth', 'tool', 'parent', 'text', 'source'})
        self.assertEqual(entry['chapter'], 'chapter-3')
        self.assertEqual(entry['depth'], 2)
        self.assertEqual(entry['source'], 'abc1234')

    def test_numbered_h2_records_tool(self):
        out = self.parse(TOOL_HTML)
        self.assertEqual(out['chapter-3-h1']['tool'], 'A01')
        self.assertIsNone(out['chapter-3-h1']['parent'])
        self.assertEqual(out['chapter-3-h2']['tool'], 'A01')

    def test_unnumbered_h2_has_no_tool(self):
        out = self.parse(TOOL_HTML)
        self.assertIsNone(out['chapter-3-h4']['tool'])
        self.assertIsNone(out['chapter-3-h7']['tool'])
        self.assertIsNone(out['chapter-3-h8']['tool'])

    def test_h3_parent_none_in_tool_profile_and_h2_in_chapter(self):
        out = self.parse(TOOL_HTML)
        self.assertIsNone(out['chapter-3-h2']['parent'])
        self.assertEqual(out['chapter-3-h5']['parent'], '选型建议')

    def test_h4_parent_is_its_h3(self):
        out = self.parse(TOOL_HTML)
        self.assertEqual(out['chapter-3-h3']['parent'], '架构 概览')
        self.assertEqual(out['chapter-3-h3']['tool'], 'A01')
        self.assertEqual(out['chapter-3-h6']['parent'], '先看场景')

    def test_tags_and_extra_whitespace_are_stripped(self):
        out = self.parse(TOOL_HTML)
        self.assertEqual(out['chapter-3-h1']['text'], 'A01 Claude Code')
        self.assertEqual(out['chapter-3-h3']['text'], '权限 模型')

    def test_h1_clears_h2_h3_and_tool(self):
        html = ('<h2 id="chapter-2-h1">C03 某工具</h2><h3 id="chapter-2-h2">旧小节</h3>'
                '<h1 id="chapter-2">下一章</h1>'
                '<h3 id="chapter-2-h3">无主小节</h3><h4 id="chapter-2-h4">更细</h4>'
                '<h4 id="chapter-2-h5">还是更细</h4>')
        out = self.parse(html)
        self.assertIsNone(out['chapter-2-h3']['tool'])
        self.assertIsNone(out['chapter-2-h3']['parent'])
        self.assertIsNone(out['chapter-2-h4']['tool'])
        # h1 resets h3 too, but the h3 that follows becomes the new current h3.
        self.assertEqual(out['chapter-2-h4']['parent'], '无主小节')
        self.assertEqual(out['chapter-2-h5']['parent'], '无主小节')

    def test_h4_right_after_h1_has_no_parent(self):
        html = ('<h2 id="chapter-4-h1">A02 工具</h2><h3 id="chapter-4-h2">小节</h3>'
                '<h1 id="chapter-4">新章</h1><h4 id="chapter-4-h3">孤立</h4>')
        entry = self.parse(html)['chapter-4-h3']
        self.assertIsNone(entry['parent'])
        self.assertIsNone(entry['tool'])

    def test_h4_after_a_new_h2_does_not_inherit_the_old_h3(self):
        html = ('<h2 id="chapter-8-h1">第一节</h2><h3 id="chapter-8-h2">旧小节</h3>'
                '<h2 id="chapter-8-h3">第二节</h2><h4 id="chapter-8-h4">直属细目</h4>')
        self.assertIsNone(self.parse(html)['chapter-8-h4']['parent'])

    def test_h1_itself_is_never_recorded(self):
        out = self.parse('<h1 id="chapter-5-h1">标题</h1><h2 id="chapter-5-h2">正文</h2>')
        self.assertNotIn('chapter-5-h1', out)
        self.assertIn('chapter-5-h2', out)

    def test_non_positional_ids_are_ignored_but_still_set_context(self):
        html = ('<h2 id="claude-code">A05 别名工具</h2><h3 id="chapter-6-h1">小节</h3>'
                '<h2 id="chapter-6-intro">引言</h2><h3 id="chapter-6-h2">再一节</h3>'
                '<h2 id="chapter-x-h3">坏编号</h2><h2 id="chapter-6-h4a">尾巴</h2>'
                '<h2 id="quick-start-h7">快速上手</h2><h3 id="quick-start-h8">第一步</h3>')
        out = self.parse(html)
        self.assertEqual(set(out), {'chapter-6-h1', 'chapter-6-h2', 'quick-start-h7', 'quick-start-h8'})
        self.assertEqual(out['chapter-6-h1']['tool'], 'A05')
        self.assertIsNone(out['chapter-6-h1']['parent'])
        self.assertEqual(out['chapter-6-h2']['parent'], '引言')
        self.assertEqual(out['quick-start-h8']['chapter'], 'quick-start')
        self.assertEqual(out['quick-start-h8']['parent'], '快速上手')

    def test_h5_is_ignored(self):
        out = self.parse('<h5 id="chapter-7-h1">五级</h5><h2 id="chapter-7-h2">二级</h2>')
        self.assertEqual(set(out), {'chapter-7-h2'})


class MergeAndMain(unittest.TestCase):
    def setUp(self):
        if bla is None:
            self.fail(f'importing build_legacy_anchors ran git or wrote files: {_import_error!r}')

    def inventories(self):
        v1, v2, v3 = bla.VERSIONS
        return {
            v1: bla.parse_headings('<h2 id="chapter-2-h10">十</h2><h2 id="chapter-2-h9">九</h2>', v1),
            v2: bla.parse_headings('<h2 id="chapter-2-h9">后来的九</h2><h2 id="chapter-10-h1">十章</h2>'
                                   '<h2 id="quick-start-h2">上手</h2>', v2),
            v3: bla.parse_headings('<h2 id="chapter-2-h10">更晚的十</h2><h2 id="chapter-2-h2">二</h2>', v3),
        }

    def test_merge_keeps_first_version(self):
        inv = self.inventories()
        merged = bla.merge([inv[v] for v in bla.VERSIONS])
        v1, v2, v3 = bla.VERSIONS
        self.assertEqual(merged['chapter-2-h9']['text'], '九')
        self.assertEqual(merged['chapter-2-h9']['source'], v1)
        self.assertEqual(merged['chapter-2-h10']['source'], v1)
        self.assertEqual(merged['chapter-10-h1']['source'], v2)
        self.assertEqual(merged['chapter-2-h2']['source'], v3)

    def test_inventory_runs_git_show_and_parses(self):
        html = '<h2 id="chapter-1-h1">A03 工具</h2><h3 id="chapter-1-h2">小节</h3>'
        done = subprocess.CompletedProcess([], 0, stdout=html, stderr='')
        with mock.patch.object(bla.subprocess, 'run', return_value=done) as run:
            out = bla.inventory('deadbee')
        cmd = run.call_args[0][0]
        self.assertEqual(cmd[:2], ['git', 'show'])
        self.assertEqual(cmd[2], 'deadbee:AI-Harness调研报告.html')
        self.assertEqual(out, bla.parse_headings(html, 'deadbee'))

    def run_main(self):
        inv = self.inventories()
        writes = []
        with mock.patch.object(bla, 'inventory', side_effect=lambda c: inv[c]), \
             mock.patch.object(pathlib.Path, 'write_text', lambda self, text, *a, **k: writes.append((self, text))), \
             contextlib.redirect_stdout(io.StringIO()) as stdout:
            bla.main()
        return writes, stdout.getvalue()

    def test_main_writes_sorted_anchors(self):
        writes, _ = self.run_main()
        self.assertEqual(len(writes), 1)
        path, text = writes[0]
        self.assertEqual(path.parts[-2:], ('research', 'legacy-anchors.json'))
        self.assertTrue(text.endswith('}\n'))
        data = json.loads(text)
        self.assertEqual(data['versions'], bla.VERSIONS)
        self.assertEqual(data['note'], bla.__doc__.strip().splitlines()[0])
        self.assertEqual(list(data['anchors']),
                         ['chapter-10-h1', 'chapter-2-h2', 'chapter-2-h9', 'chapter-2-h10', 'quick-start-h2'])
        self.assertEqual(text, json.dumps(data, ensure_ascii=False, indent=1) + '\n')

    def test_main_prints_counts_by_version(self):
        _, printed = self.run_main()
        v1, v2, v3 = bla.VERSIONS
        summary = json.loads(printed.strip().splitlines()[-1])
        self.assertEqual(summary['legacy_anchors'], 5)
        self.assertEqual(summary['by_version'], {v1: 2, v2: 2, v3: 1})
        self.assertEqual(list(summary['by_version']), bla.VERSIONS)

    def test_real_versions_reproduce_the_committed_file(self):
        root = pathlib.Path(bla.__file__).resolve().parents[1]
        has = lambda v: subprocess.run(['git', 'cat-file', '-e', f'{v}:AI-Harness调研报告.html'],
                                       cwd=root, capture_output=True).returncode == 0
        if not all(has(v) for v in bla.VERSIONS):
            self.skipTest('the published versions are not in this clone')
        target = root / 'research' / 'legacy-anchors.json'
        writes = []
        with mock.patch.object(pathlib.Path, 'write_text', lambda self, text, *a, **k: writes.append((self, text))), \
             contextlib.redirect_stdout(io.StringIO()):
            bla.main()
        self.assertEqual([p for p, _ in writes], [target])
        self.assertEqual(writes[0][1], target.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
