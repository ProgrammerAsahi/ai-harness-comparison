"""Tests for the chapter-02 inventory builder, run on hand-written snapshots in temporary directories.

Behaviour is checked by running a copy of the script inside a temporary repository layout
(its ROOT comes from __file__), so no test reads or writes the real research/ or report/ files.
"""
import builtins, contextlib, csv, datetime, io, json, pathlib, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
SCRIPT = HERE / 'build_inventory.py'
CHAPTER = '02-全景清单.md'
MISSING = 'Missing repository-snapshot.json; collect and explicitly refresh the source snapshot first.'
OFFICIAL = '官方产品与文档；使用量未独立核验'

# Importing must not read or write files; record any attempt and refuse it, so a module that
# still does its work at import time fails these tests instead of touching the repository.
_io_calls = []


def _refuse(kind):
    def refuse(*args, **kwargs):
        _io_calls.append((kind, args))
        raise RuntimeError(f'{kind} must not run on import')
    return refuse


_import_stdout = io.StringIO()
with mock.patch.object(pathlib.Path, 'read_text', _refuse('Path.read_text')), \
        mock.patch.object(pathlib.Path, 'write_text', _refuse('Path.write_text')), \
        mock.patch.object(pathlib.Path, 'open', _refuse('Path.open')), \
        mock.patch.object(builtins, 'open', _refuse('open')), \
        contextlib.redirect_stdout(_import_stdout):
    try:
        import build_inventory as bi
        _import_error = None
    except BaseException as error:  # the module still reads/writes (or exits) at import time
        bi, _import_error = None, error


def iso(day, time='T00:00:00Z'):
    return day.isoformat() + time


def snapshot_row(repo_id, stars=1000, pushed='2026-10-01T00:00:00Z', retrieved='2026-10-15T00:00:00Z', archived=False):
    return {'id': repo_id, 'repository': f'org/{repo_id}', 'sha': 'a' * 40, 'retrieved_at': retrieved,
            'stars': stars, 'pushed_at': pushed, 'archived': archived, 'license_metadata': 'MIT',
            'inventory_files': 10, 'captured_files': 3, 'url': f'https://github.com/org/{repo_id}'}


def status_entry(repo_id, stars, pushed, archived=False, url=None):
    return {'id': repo_id, 'url': url or f'https://github.com/status/{repo_id}', 'stars': stars,
            'pushed_at': pushed, 'archived': archived}


class TempRepo:
    """A minimal repository layout holding a copy of the script."""

    def __init__(self, testcase):
        tmp = tempfile.TemporaryDirectory()
        testcase.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.research = self.root / 'research'
        self.research.mkdir()
        (self.root / 'report').mkdir()
        shutil.copy(SCRIPT, self.research / 'build_inventory.py')

    def write_snapshot(self, rows):
        (self.research / 'repository-snapshot.json').write_text(json.dumps(rows, ensure_ascii=False))

    def write_status(self, retrieved, repositories):
        (self.research / 'repository-status.json').write_text(
            json.dumps({'retrieved_at': retrieved, 'repositories': repositories}, ensure_ascii=False))

    def add_repo(self, name, files=('manifest.json', 'metadata.json', 'tree.json'), stars=5, license=None,
                 tree_len=4, captured=2, retrieved='2026-10-20T00:00:00Z'):
        d = self.research / 'repos' / name
        d.mkdir(parents=True)
        content = {
            'manifest.json': {'repo': f'owner/{name}', 'sha': 'b' * 40, 'retrieved_at': retrieved,
                              'files': [f'f{i}' for i in range(captured)]},
            'metadata.json': {'stargazers_count': stars, 'pushed_at': '2026-10-19T00:00:00Z',
                              'archived': False, 'license': license},
            'tree.json': [{'path': f'p{i}'} for i in range(tree_len)],
        }
        for f in files:
            (d / f).write_text(json.dumps(content[f]))
        return d

    def run(self, *args):
        return subprocess.run([sys.executable, str(self.research / 'build_inventory.py'), *args],
                              cwd=self.root, capture_output=True, text=True)

    def build(self, testcase, *args):
        result = self.run(*args)
        testcase.assertEqual(result.returncode, 0, result.stderr)
        return result

    def chapter(self):
        return (self.root / 'report' / CHAPTER).read_text()

    def snapshot_out(self):
        return json.loads((self.research / 'repository-snapshot.json').read_text())

    def catalog_out(self):
        return json.loads((self.research / 'catalog.json').read_text())


def table_cells(chapter, code):
    lines = [line for line in chapter.splitlines() if line.startswith(f'| {code} |')]
    if len(lines) != 1:
        raise AssertionError(f'expected one table row for {code}, found {len(lines)}')
    return [cell.strip() for cell in lines[0].strip().strip('|').split('|')]


def evidence(chapter, code):
    return table_cells(chapter, code)[2]


def status_sentence(chapter):
    lines = [line for line in chapter.splitlines() if line.startswith('以下星数与活动按 GitHub 元数据核实于 ')]
    if len(lines) != 1:
        raise AssertionError(f'expected one status sentence, found {len(lines)}')
    return lines[0].removeprefix('以下星数与活动按 GitHub 元数据核实于 ').split('，“近期”')[0]


class ImportTest(unittest.TestCase):
    def test_import_has_no_file_side_effects(self):
        self.assertIsNone(_import_error, f'importing build_inventory failed: {_import_error!r}')
        self.assertEqual(_io_calls, [])
        self.assertEqual(_import_stdout.getvalue(), '')

    def test_main_and_entry_point(self):
        self.assertIsNotNone(bi, f'importing build_inventory failed: {_import_error!r}')
        self.assertTrue(callable(getattr(bi, 'main', None)))
        self.assertIn('if __name__ == "__main__":', SCRIPT.read_text())

    def test_catalog_is_module_constant(self):
        self.assertIsNotNone(bi, f'importing build_inventory failed: {_import_error!r}')
        catalog = getattr(bi, 'catalog', None) or getattr(bi, 'CATALOG', None)
        self.assertTrue(catalog, 'catalog list must stay a module-level constant')
        self.assertTrue(all(len(entry) == 4 for entry in catalog))
        codes = {code for code, *_ in catalog}
        self.assertIn('A01', codes)


class EvidenceCellTest(unittest.TestCase):
    retrieved = datetime.date(2026, 10, 15)

    def build(self, rows):
        repo = TempRepo(self)
        repo.write_snapshot(rows)
        repo.build(self)
        return repo.chapter()

    def test_ninety_days_is_recent_ninety_one_is_not(self):
        chapter = self.build([
            snapshot_row('claude-code', stars=12345, pushed=iso(self.retrieved - datetime.timedelta(days=90)),
                         retrieved=iso(self.retrieved)),
            snapshot_row('codex', stars=999, pushed=iso(self.retrieved - datetime.timedelta(days=91)),
                         retrieved=iso(self.retrieved)),
        ])
        self.assertEqual(evidence(chapter, 'A01'), '12,345 ★；近期有推送；[来源](https://github.com/org/claude-code)')
        self.assertEqual(evidence(chapter, 'A02'), '999 ★；推送间隔较长；[来源](https://github.com/org/codex)')

    def test_archived_wins_and_thousands_separators(self):
        chapter = self.build([
            snapshot_row('gemini-cli', stars=1234567, archived=True, pushed=iso(self.retrieved),
                         retrieved=iso(self.retrieved)),
            snapshot_row('kimi-code', stars=1000, pushed=iso(self.retrieved), retrieved=iso(self.retrieved)),
            snapshot_row('qwen-code', stars=0, pushed=iso(self.retrieved), retrieved=iso(self.retrieved)),
        ])
        self.assertTrue(evidence(chapter, 'A03').startswith('1,234,567 ★；已归档；'))
        self.assertTrue(evidence(chapter, 'A05').startswith('1,000 ★；近期有推送；'))
        self.assertTrue(evidence(chapter, 'A04').startswith('0 ★；近期有推送；'))

    def test_entries_without_snapshot_row_are_official(self):
        chapter = self.build([snapshot_row('claude-code')])
        # A repository key that has no snapshot row links to the key itself.
        self.assertEqual(evidence(chapter, 'A02'), f'{OFFICIAL}；[来源](codex)')
        # A documentation URL entry keeps its URL.
        self.assertEqual(evidence(chapter, 'B01'), f'{OFFICIAL}；[来源](https://docs.grok.com/build/agents-window/agent/overview)')
        cells = table_cells(chapter, 'B01')
        self.assertEqual(cells[1], '[Cursor（现 Grok Build 桌面应用）](03B-编辑器与托管工作台.md#b01)')


class StatusOverlayTest(unittest.TestCase):
    def test_status_overrides_url_stars_pushed_archived_and_retrieved_at(self):
        repo = TempRepo(self)
        rows = [
            snapshot_row('claude-code', stars=10, archived=True, pushed='2020-01-01T00:00:00Z',
                         retrieved='2026-01-01T00:00:00Z'),
            # Recent relative to its own snapshot date, but 91 days before the status date.
            snapshot_row('codex', stars=20, pushed='2026-07-16T08:00:00Z', retrieved='2026-07-19T08:00:00Z'),
        ]
        repo.write_snapshot(rows)
        repo.write_status('2026-10-15T08:00:00Z', [
            status_entry('claude-code', 54321, '2026-07-17T08:00:00Z', url='https://github.com/new/claude-code'),
            status_entry('codex', 7654, '2026-07-16T08:00:00Z'),
        ])
        repo.build(self)
        chapter = repo.chapter()
        self.assertEqual(evidence(chapter, 'A01'), '54,321 ★；近期有推送；[来源](https://github.com/new/claude-code)')
        self.assertEqual(evidence(chapter, 'A02'), '7,654 ★；推送间隔较长；[来源](https://github.com/status/codex)')
        self.assertEqual(status_sentence(chapter), '2026-10-15')
        # The overlay is for the chapter only; the snapshot files keep the original rows.
        written = {row['id']: row for row in repo.snapshot_out()}
        self.assertEqual(written['claude-code']['stars'], 10)
        self.assertEqual(written['claude-code']['url'], 'https://github.com/org/claude-code')
        self.assertEqual(written['codex']['retrieved_at'], '2026-07-19T08:00:00Z')


class StatusExtraTest(unittest.TestCase):
    def build(self, rows, status_ids=None):
        repo = TempRepo(self)
        repo.write_snapshot(rows)
        if status_ids is not None:
            repo.write_status('2026-10-15T00:00:00Z',
                              [status_entry(i, 100, '2026-10-01T00:00:00Z') for i in status_ids])
        repo.build(self)
        return status_sentence(repo.chapter())

    def test_same_collection_date(self):
        sentence = self.build([
            snapshot_row('claude-code', retrieved='2026-10-20T03:00:00Z'),
            snapshot_row('codex'),
            snapshot_row('kimi-code', retrieved='2026-10-20T09:00:00Z'),
            snapshot_row('not-in-catalog', retrieved='2026-10-25T00:00:00Z'),
        ], status_ids=['codex'])
        self.assertEqual(sentence, '2026-10-15（A01 Claude Code、A05 Kimi Code 不在该次状态记录里，'
                                   '是 2026-10-20 收录时读取的数据）')

    def test_single_entry(self):
        sentence = self.build([snapshot_row('claude-code', retrieved='2026-10-20T00:00:00Z'),
                               snapshot_row('codex')], status_ids=['codex'])
        self.assertEqual(sentence, '2026-10-15（A01 Claude Code 不在该次状态记录里，是 2026-10-20 收录时读取的数据）')

    def test_different_collection_dates(self):
        sentence = self.build([
            snapshot_row('claude-code', retrieved='2026-10-20T00:00:00Z'),
            snapshot_row('codex'),
            snapshot_row('kimi-code', retrieved='2026-10-21T00:00:00Z'),
        ], status_ids=['codex'])
        self.assertEqual(sentence, '2026-10-15（A01 Claude Code、A05 Kimi Code 不在该次状态记录里，是各自收录时读取的数据）')

    def test_all_in_status_is_empty(self):
        sentence = self.build([snapshot_row('claude-code', retrieved='2026-10-20T00:00:00Z'), snapshot_row('codex')],
                              status_ids=['claude-code', 'codex'])
        self.assertEqual(sentence, '2026-10-15')

    def test_without_status_is_empty_and_uses_first_snapshot_row_date(self):
        sentence = self.build([snapshot_row('codex', retrieved='2026-09-01T12:00:00Z'),
                               snapshot_row('claude-code', retrieved='2026-10-20T00:00:00Z')])
        self.assertEqual(sentence, '2026-09-01')


class RefreshSnapshotTest(unittest.TestCase):
    def setUp(self):
        self.repo = TempRepo(self)
        self.repo.write_snapshot([snapshot_row('codex', stars=7), snapshot_row('claude-code', stars=1)])
        self.repo.add_repo('claude-code', stars=4321, license={'spdx_id': 'Apache-2.0'}, tree_len=6, captured=3)
        self.repo.add_repo('aaa-new', license=None, retrieved='2026-10-22T00:00:00Z')
        self.repo.add_repo('broken-tree', files=('manifest.json', 'metadata.json'))
        self.repo.add_repo('broken-manifest', files=('metadata.json', 'tree.json'))
        self.repo.add_repo('broken-metadata', files=('manifest.json', 'tree.json'))
        (self.repo.research / 'repos' / 'README').write_text('not a repository')

    def test_refresh_replaces_adds_sorts_and_skips_incomplete(self):
        self.repo.build(self, '--refresh-local-snapshot')
        rows = self.repo.snapshot_out()
        self.assertEqual([row['id'] for row in rows], ['aaa-new', 'claude-code', 'codex'])
        by_id = {row['id']: row for row in rows}
        self.assertEqual(by_id['claude-code'], {
            'id': 'claude-code', 'repository': 'owner/claude-code', 'sha': 'b' * 40,
            'retrieved_at': '2026-10-20T00:00:00Z', 'stars': 4321, 'pushed_at': '2026-10-19T00:00:00Z',
            'archived': False, 'license_metadata': 'Apache-2.0', 'inventory_files': 6, 'captured_files': 3,
            'url': 'https://github.com/owner/claude-code'})
        self.assertEqual(by_id['aaa-new']['license_metadata'], 'unknown')
        self.assertEqual(by_id['codex']['stars'], 7)
        self.assertTrue(evidence(self.repo.chapter(), 'A01').startswith('4,321 ★；'))
        with (self.repo.research / 'repository-snapshot.csv').open(newline='') as f:
            reader = csv.reader(f)
            header = next(reader)
            self.assertEqual(header, list(rows[0]))
            self.assertEqual([r[0] for r in reader], ['aaa-new', 'claude-code', 'codex'])

    def test_without_flag_repos_are_ignored(self):
        self.repo.build(self)
        rows = self.repo.snapshot_out()
        self.assertEqual([row['id'] for row in rows], ['codex', 'claude-code'])
        self.assertEqual(rows[1]['stars'], 1)

    def test_refresh_without_existing_snapshot(self):
        (self.repo.research / 'repository-snapshot.json').unlink()
        self.repo.build(self, '--refresh-local-snapshot')
        self.assertEqual([row['id'] for row in self.repo.snapshot_out()], ['aaa-new', 'claude-code'])


class MissingSnapshotTest(unittest.TestCase):
    def assert_missing(self, repo, *args):
        result = repo.run(*args)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(MISSING, result.stderr)
        self.assertFalse((repo.root / 'report' / CHAPTER).exists())
        self.assertFalse((repo.research / 'catalog.json').exists())
        self.assertFalse((repo.research / 'repository-snapshot.csv').exists())

    def test_no_snapshot(self):
        self.assert_missing(TempRepo(self))

    def test_refresh_with_only_incomplete_repos(self):
        repo = TempRepo(self)
        repo.add_repo('broken', files=('manifest.json',))
        self.assert_missing(repo, '--refresh-local-snapshot')


class RepositoryDataTest(unittest.TestCase):
    """Run on copies of the repository's own snapshot/status; assert only self-consistency."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = pathlib.Path(cls._tmp.name)
        research = cls.root / 'research'
        research.mkdir()
        (cls.root / 'report').mkdir()
        shutil.copy(SCRIPT, research / 'build_inventory.py')
        for name in ['repository-snapshot.json', 'repository-status.json']:
            if (HERE / name).exists():
                shutil.copy(HERE / name, research / name)
        cls.result = subprocess.run([sys.executable, str(research / 'build_inventory.py')],
                                    cwd=cls.root, capture_output=True, text=True)
        cls.research = research

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def setUp(self):
        if not (HERE / 'repository-snapshot.json').exists():
            self.skipTest('no repository snapshot in this checkout')
        self.assertEqual(self.result.returncode, 0, self.result.stderr)

    def test_catalog_codes_and_chapter_paths(self):
        catalog = json.loads((self.research / 'catalog.json').read_text())
        codes = [entry['id'] for entry in catalog]
        self.assertEqual(len(codes), len(set(codes)))
        paths = {}
        for entry in catalog:
            letter = entry['id'][0]
            self.assertIn(letter, 'ABCDH')
            paths.setdefault(letter, set()).add(entry['chapter'])
        for letter, chapters in paths.items():
            self.assertEqual(len(chapters), 1, letter)
            chapter = next(iter(chapters))
            self.assertTrue(chapter.startswith(f'03{letter}-'), chapter)
            self.assertTrue((HERE.parent / 'report' / chapter).exists(), chapter)
        # The path table has no H group: main() looks chapters up by first letter, so an H entry
        # would raise KeyError when catalog.json is written. H items therefore stay out of catalog.
        self.assertNotIn('H', paths)

    def test_catalog_json_matches_module_constant(self):
        self.assertIsNotNone(bi, f'importing build_inventory failed: {_import_error!r}')
        catalog = getattr(bi, 'catalog', None) or getattr(bi, 'CATALOG', None)
        written = json.loads((self.research / 'catalog.json').read_text())
        self.assertEqual([(e['id'], e['name'], e['source'], e['note']) for e in written],
                         [tuple(entry) for entry in catalog])

    def test_output_matches_repository_files(self):
        for name in ['catalog.json', 'repository-snapshot.json']:
            self.assertEqual((self.research / name).read_text(), (HERE / name).read_text(), name)
        with (self.research / 'repository-snapshot.csv').open(newline='') as a, \
                (HERE / 'repository-snapshot.csv').open(newline='') as b:
            self.assertEqual(list(csv.reader(a)), list(csv.reader(b)))

    def test_chapter_table_and_summary_line(self):
        catalog = json.loads((self.research / 'catalog.json').read_text())
        rows = json.loads((self.research / 'repository-snapshot.json').read_text())
        chapter = (self.root / 'report' / CHAPTER).read_text()
        for entry in catalog:
            table_cells(chapter, entry['id'])
        for group in 'ABCD':
            self.assertEqual(chapter.count(f'\n### {group}｜'), 1)
        status_file = self.research / 'repository-status.json'
        date = (json.loads(status_file.read_text()) if status_file.exists() else rows[0])['retrieved_at'][:10]
        self.assertTrue(status_sentence(chapter).startswith(date))
        self.assertEqual(self.result.stdout.strip(), f'repositories {len(rows)} catalog {len(catalog)}')


if __name__ == '__main__':
    unittest.main()
