"""Tests for the quantification explorer builder: pure helpers on in-memory/temporary samples and
read-only regression checks of the committed explorer artefacts (no repo writes)."""
import contextlib, hashlib, io, json, pathlib, re, sys, tempfile, types, unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

ROOT = pathlib.Path(__file__).resolve().parent.parent
STUDY = ROOT / 'studies' / 'harness-quantification'
EV_DIR = STUDY / 'explorer-data'

# Importing must not create directories, write files or print; guard it so a module that
# still builds at import time fails these tests instead of rewriting studies/harness-quantification.
_mkdirs, _writes = [], []


def _no_mkdir(self, *args, **kwargs):
    _mkdirs.append(self)
    raise RuntimeError('directories must not be created on import')


def _no_write(self, *args, **kwargs):
    _writes.append(self)
    raise RuntimeError('files must not be written on import')


with mock.patch.object(pathlib.Path, 'mkdir', _no_mkdir), \
     mock.patch.object(pathlib.Path, 'write_text', _no_write), \
     mock.patch.object(pathlib.Path, 'write_bytes', _no_write), \
     contextlib.redirect_stdout(io.StringIO()) as _import_stdout:
    try:
        import build_quantification_explorer as bqe
        _import_error = None
    except BaseException as error:  # the module still does its work at import time
        sys.modules.pop('build_quantification_explorer', None)
        bqe, _import_error = None, error


class Guarded(unittest.TestCase):
    def setUp(self):
        if bqe is None:
            self.fail(f'import failed: {_import_error!r}')


class ImportHasNoSideEffects(unittest.TestCase):
    def test_import_succeeds(self):
        self.assertIsNone(_import_error)

    def test_import_does_not_write_or_mkdir(self):
        self.assertEqual(_mkdirs, [])
        self.assertEqual(_writes, [])

    def test_import_prints_nothing(self):
        self.assertEqual(_import_stdout.getvalue(), '')


# ---------------------------------------------------------------- pure helpers

def sample_schema():
    return {
        'schema_version': 'fields-test',
        'groups': [{'id': 'G1', 'name': 'Group one', 'fields': ['F01', 'F02'], 'extra': 'dropped'}],
        'fields': [
            {'id': 'F01', 'group': 'G1', 'question': 'Q1?', 'type': 'set', 'absent_value': [],
             'coding_hint': 'hint 1', 'internal': 'dropped',
             'vocabulary': [{'id': 'a', 'label': 'Alpha'}, {'id': 'b', 'label': 'Beta'}],
             'facets': [
                 {'id': 'fx', 'label': 'Facet X', 'type': 'enum', 'optional': 1,
                  'vocabulary': [{'id': 'x1', 'label': 'X one'}, {'id': 'x2'}, 'a', 'zz', 7]},
                 {'id': 'fy'},
             ]},
            {'id': 'F02', 'group': 'G1', 'question': 'Q2?', 'type': 'enum'},
        ],
    }


class CompactSchema(Guarded):
    def test_keeps_only_ui_keys(self):
        out = bqe.compact_schema(sample_schema())
        self.assertEqual(out['schema_version'], 'fields-test')
        self.assertEqual(out['groups'], [{'id': 'G1', 'name': 'Group one', 'fields': ['F01', 'F02']}])
        f1 = out['fields'][0]
        self.assertEqual(set(f1), {'id', 'group', 'question', 'type', 'absent_value', 'vocab', 'facets', 'hint'})
        self.assertEqual(f1['vocab'], {'a': 'Alpha', 'b': 'Beta'})
        self.assertEqual(f1['hint'], 'hint 1')
        self.assertEqual(f1['absent_value'], [])

    def test_facet_vocabulary_forms(self):
        fx, fy = bqe.compact_schema(sample_schema())['fields'][0]['facets']
        # dict with label, dict without label, string resolved via field vocab, unknown string, junk skipped
        self.assertEqual(fx['vocab'], {'x1': 'X one', 'x2': 'x2', 'a': 'Alpha', 'zz': 'zz'})
        self.assertEqual((fx['label'], fx['type'], fx['optional']), ('Facet X', 'enum', True))
        # missing label/type/optional/vocabulary fall back to defaults
        self.assertEqual(fy, {'id': 'fy', 'label': 'fy', 'type': 'set', 'optional': False, 'vocab': {}})

    def test_missing_optional_field_keys(self):
        f2 = bqe.compact_schema(sample_schema())['fields'][1]
        self.assertEqual(f2['vocab'], {})
        self.assertEqual(f2['facets'], [])
        self.assertIsNone(f2['absent_value'])
        self.assertEqual(f2['hint'], '')

    def test_adds_static_label_tables(self):
        out = bqe.compact_schema(sample_schema())
        self.assertEqual(out['unknown_reasons'], bqe.UNKNOWN_REASON_LABELS)
        self.assertEqual(out['settled_labels'], bqe.SETTLED_LABELS)
        self.assertEqual(out['focus_facets'], bqe.FOCUS_FACETS)
        self.assertEqual(len(out['related_pairs']), len(bqe.td.RELATED))
        for pair in out['related_pairs']:
            self.assertEqual(set(pair), {'a', 'b', 'why'})

    def test_missing_required_key_raises(self):
        schema = sample_schema()
        del schema['fields'][1]['question']
        with self.assertRaises(KeyError):
            bqe.compact_schema(schema)
        with self.assertRaises(KeyError):
            bqe.compact_schema({'groups': [], 'fields': []})  # no schema_version

    def test_does_not_mutate_input(self):
        schema = sample_schema()
        before = json.dumps(schema, sort_keys=True)
        out = bqe.compact_schema(schema)
        out['groups'][0]['fields'].append('F99')
        self.assertEqual(json.dumps(schema, sort_keys=True), before)


class UnknownReasonLabels(Guarded):
    def test_reason_labels_cover_schema_enum(self):
        schema = json.loads((STUDY / 'data' / 'schema' / 'fields.json').read_text(encoding='utf-8'))
        enums = schema.get('enums', {})
        reasons = next((v for k, v in enums.items() if 'unknown' in k.lower()), None)
        if reasons is None:
            self.skipTest('schema has no unknown-reason enum')
        ids = {r['id'] if isinstance(r, dict) else r for r in reasons}
        self.assertLessEqual(ids, set(bqe.UNKNOWN_REASON_LABELS))
        for label in bqe.UNKNOWN_REASON_LABELS.values():
            self.assertTrue(label.strip())


class Sha256Text(Guarded):
    def test_matches_hashlib_utf8(self):
        for text in ('', 'abc', '证据矩阵\n', 'a\r\nb'):
            self.assertEqual(bqe.sha256_text(text), hashlib.sha256(text.encode('utf-8')).hexdigest())

    def test_known_vector(self):
        self.assertEqual(bqe.sha256_text(''),
                         'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855')


class StripEsmExports(Guarded):
    def test_strips_only_leading_declaration_exports(self):
        src = 'export const a = 1;\nexport function f() {}\n  export let x;\nexport default a;\nconst s = "export const";\n'
        out = bqe.strip_esm_exports(src)
        self.assertIn('\nfunction f() {}', out)
        self.assertTrue(out.startswith('const a = 1;'))
        self.assertIn('  export let x;', out)       # indented: untouched
        self.assertIn('export default a;', out)    # not a declaration: untouched
        self.assertIn('"export const"', out)


# ---------------------------------------------------------------- build_records on temp fixtures

GH = 'https://github.com/org/repo/blob/main/'


def card(url, kind='source_path', **extra):
    return {'evidence_kind': kind, 'source_url': url, 'locator': 'L', 'lines': '1-2',
            'retrieved_at': '2026-01-01', 'note': 'n', **extra}


def coding(fields, rnd='recode-t'):
    return {'round': rnd, 'fields': fields}


class BuildRecords(Guarded):
    """Run build_records against a throw-away study tree; lint is stubbed so only shaping is tested."""

    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.study = self.root / 'studies' / 'harness-quantification'
        for sub in ('configs', 'codings/gpt', 'codings/gemini', 'adjudications'):
            (self.study / 'data' / sub).mkdir(parents=True)
        (self.root / 'read').mkdir()
        self.ctx = types.SimpleNamespace(schema={'schema_version': 'fields-test', 'fields': [
            {'id': f} for f in ('F01', 'F02', 'F03', 'F04')]})
        self.lint = {}
        self.addCleanup(self._tmp.cleanup)
        for patcher in (mock.patch.object(bqe, 'ROOT', self.root),
                        mock.patch.object(bqe, 'STUDY', self.study),
                        mock.patch.object(bqe.vd, 'lint_coding',
                                          side_effect=lambda rec, cfg, code, ctx: self.lint.get(rec['who'], []))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def write(self, rel, obj):
        path = self.study / 'data' / rel
        path.write_text(json.dumps(obj), encoding='utf-8')

    def fixture(self, cid='A01__cli', cfg=None, gpt=None, gem=None, adj=None, profile=True):
        code = cid.split('__')[0]
        self.write(f'configs/{cid}.json', cfg if cfg is not None else {
            'product': 'Tool', 'version_or_commit': 'v1', 'entrypoint': 'cli', 'permission_mode': 'ask',
            'operating_system': 'linux', 'evidence': []})
        g = gpt or {
            'F01': {'status': 'known', 'value': ['a'], 'confidence': 'high', 'value_note': 'g1',
                    'evidence': [card(GH + 'x.py'), card(GH + 'y.py'), card('https://ex.com/a')]},
            'F02': {'status': 'unknown', 'value': None, 'confidence': 'low',
                    'unknown_reason': 'closed_source', 'evidence': []},
            'F03': {'status': 'known', 'value': 'p', 'confidence': 'mid', 'value_note': 'g3', 'evidence': []},
            'F04': {'status': 'known', 'value': 'q', 'confidence': 'mid', 'value_note': 'g4',
                    'evidence': [card('')]},
        }
        m = gem or {
            'F01': {'status': 'known', 'value': ['a'], 'confidence': 'high', 'value_note': 'm1', 'evidence': []},
            'F02': {'status': 'unknown', 'value': None, 'confidence': 'low',
                    'unknown_reason': 'closed_source', 'evidence': None},
            'F03': {'status': 'known_absent', 'value': 'none', 'confidence': 'high', 'value_note': 'm3',
                    'evidence': [card(GH + 'z.py')]},
            'F04': {'status': 'known', 'value': 'r', 'confidence': 'mid', 'value_note': 'm4',
                    'evidence': [card(GH + 'w.py')]},
        }
        self.write(f'codings/gpt/{cid}.json', {**coding(g), 'who': 'gpt'})
        self.write(f'codings/gemini/{cid}.json', {**coding(m), 'who': 'gem'})
        self.write(f'adjudications/{cid}.json', adj if adj is not None else {
            'round': 'adj-t', 'adjudicated_at': '2026-02-02', 'readers': {'r1': 'x'},
            'fields': {
                'F03': {'choice': 'gemini', 'settled_by': 'third_reader', 'status': 'known_absent',
                        'value': 'none', 'rationale': 'why3', 'evidence': 'ae3'},
                'F04': {'choice': 'neither', 'settled_by': 'lead', 'status': 'unknown', 'value': None,
                        'unknown_reason': 'conflicting_sources'},
            }})
        if profile:
            (self.root / 'read' / f'{code.lower()}.html').write_text('<p>', encoding='utf-8')

    def run_build(self):
        return bqe.build_records(self.ctx)

    def test_core_record_and_meta(self):
        self.fixture()
        meta, core, ev = self.run_build()
        self.assertEqual(meta, {'coding_round': 'recode-t', 'adjudication_round': 'adj-t',
                                'adjudicated_at': '2026-02-02', 'codebook_version': 'fields-test',
                                'config_count': 1, 'closed_count': 1, 'synthetic': False})
        rec = core[0]
        self.assertEqual((rec['id'], rec['code'], rec['group'], rec['product']), ('A01__cli', 'A01', 'A', 'Tool'))
        self.assertEqual(rec['profile'], '../../read/a01.html')
        self.assertTrue(rec['closed'])                      # no source_path card on the config
        self.assertEqual(rec['known'], 2)                   # F01 known + F03 known_absent
        self.assertEqual(rec['prem'], {})
        self.assertEqual(rec['readers'], {'r1': 'x'})
        self.assertEqual(set(ev), {'A01'})

    def test_agreed_field(self):
        self.fixture()
        f01 = self.run_build()[1][0]['fields']['F01']
        self.assertEqual(f01, {'s': 'known', 'v': ['a'], 'c': 'agreed', 'sb': 'coders_agree', 'cf': 'high'})

    def test_unknown_reason_mapping(self):
        self.fixture()
        fields = self.run_build()[1][0]['fields']
        self.assertEqual(fields['F02']['s'], 'unknown')
        self.assertEqual(fields['F02']['ur'], 'closed_source')        # agreed: from the GPT entry
        self.assertEqual(fields['F04']['ur'], 'conflicting_sources')  # adjudicated: from the adjudication
        for entry in fields.values():
            if 'ur' in entry:
                self.assertIn(entry['ur'], bqe.UNKNOWN_REASON_LABELS)
        self.assertNotIn('ur', fields['F01'])

    def test_adjudicated_choice_uses_chosen_coder(self):
        self.fixture()
        _, core, ev = self.run_build()
        f03 = core[0]['fields']['F03']
        self.assertEqual((f03['c'], f03['sb'], f03['r'], f03['ae'], f03['cf']),
                         ('gemini', 'third_reader', 'why3', 'ae3', 'high'))
        self.assertEqual(ev['A01']['fields']['F03']['n'], 'm3')

    def test_neither_includes_both_notes(self):
        self.fixture()
        f04 = self.run_build()[2]['A01']['fields']['F04']
        self.assertEqual((f04['n'], f04['n_gpt'], f04['n_gem']), ('g4', 'g4', 'm4'))
        self.assertEqual(len(f04['ev']), 1)
        self.assertEqual(f04['ev'][0]['u'], '')            # empty URL stays empty
        self.assertEqual(len(f04['ev_gem']), 1)

    def test_url_prefix_packing(self):
        self.fixture()
        ev = self.run_build()[2]['A01']
        self.assertEqual(ev['prefixes'][0], GH)
        cards = ev['fields']['F01']['ev']
        self.assertEqual([c['u'] for c in cards], [[0, 'x.py'], [0, 'y.py'], 'https://ex.com/a'])
        self.assertEqual(ev['prefixes'].count(GH), 1)
        self.assertEqual(cards[0], {'k': 'source_path', 'u': [0, 'x.py'], 'l': 'L', 'ln': '1-2',
                                    'dt': '2026-01-01', 'nt': 'n'})
        for c in cards:
            if isinstance(c['u'], list):
                self.assertEqual(ev['prefixes'][c['u'][0]] + c['u'][1], GH + c['u'][1])

    def test_empty_and_null_evidence_lists(self):
        self.fixture()
        ev = self.run_build()[2]['A01']['fields']
        self.assertEqual(ev['F02'], {'n': '', 'ev': []})   # [] evidence and missing value_note
        self.assertEqual(ev['F03']['ev'], [{'k': 'source_path', 'u': [0, 'z.py'], 'l': 'L', 'ln': '1-2',
                                            'dt': '2026-01-01', 'nt': 'n'}])

    def test_card_missing_keys_default_to_empty(self):
        g = {f: {'status': 'known', 'value': 1, 'evidence': [{}]} for f in ('F01', 'F02', 'F03', 'F04')}
        self.fixture(gpt=g, gem=g, adj={'fields': {}})
        meta, core, ev = self.run_build()
        self.assertEqual(ev['A01']['fields']['F01']['ev'], [{'k': '', 'u': '', 'l': '', 'ln': '', 'dt': '', 'nt': ''}])
        self.assertIsNone(core[0]['fields']['F01']['cf'])
        self.assertEqual(core[0]['ver'], 'v1')
        self.assertEqual((meta['coding_round'], meta['adjudication_round'], meta['adjudicated_at']),
                         ('recode-t', None, ''))
        self.assertEqual(ev['A01']['prefixes'], [])

    def test_lint_hits_attached_by_field(self):
        self.lint = {'gpt': ['x.F01.value: odd', 'x.F03: gpt only', 'no field here'],
                     'gem': ['x.F01: gem says', 'x.F03.value: chosen']}
        self.fixture()
        fields = self.run_build()[1][0]['fields']
        self.assertEqual(fields['F01']['ln'], sorted(['x.F01.value: odd', 'x.F01: gem says']))
        self.assertEqual(fields['F03']['ln'], ['x.F03.value: chosen'])  # adjudicated -> chosen coder only
        self.assertNotIn('ln', fields['F04'])                            # neither -> no lint
        self.assertNotIn('ln', fields['F02'])

    def test_facet_meta(self):
        g = {f: {'status': 'known', 'value': 1, 'evidence': []} for f in ('F01', 'F02', 'F03', 'F04')}
        g['F01'] = {**g['F01'], 'facets': {'fx': ['a']}}
        self.fixture(gpt=g, gem=g, adj={'fields': {}, 'facets': {
            'F01': {'fx': {'choice': 'gemini', 'settled_by': 'readers_agree', 'value': ['b']}}}})
        f01 = self.run_build()[1][0]['fields']['F01']
        self.assertEqual(f01['f'], {'fx': ['b']})
        self.assertEqual(f01['fm'], {'fx': {'c': 'gemini', 'sb': 'readers_agree', 'r': '', 'ae': ''}})

    def test_open_config_not_closed(self):
        self.fixture(cfg={'evidence': [card(GH + 'a', kind=bqe.vd.LINT_CLOSED_KIND)]})
        meta, core, _ = self.run_build()
        self.assertFalse(core[0]['closed'])
        self.assertEqual(meta['closed_count'], 0)
        self.assertEqual((core[0]['product'], core[0]['ver']), ('A01', ''))  # missing config keys

    def test_no_configs(self):
        meta, core, ev = self.run_build()
        self.assertEqual((core, ev), ([], {}))
        self.assertEqual((meta['config_count'], meta['closed_count'], meta['coding_round']), (0, 0, None))

    def test_missing_coding_raises(self):
        self.fixture()
        (self.study / 'data' / 'codings' / 'gemini' / 'A01__cli.json').unlink()
        with self.assertRaisesRegex(RuntimeError, 'Missing coding or adjudication'):
            self.run_build()

    def test_missing_profile_page_raises(self):
        self.fixture(profile=False)
        with self.assertRaisesRegex(RuntimeError, 'profile page missing'):
            self.run_build()

    def test_synthetic_records_refused(self):
        self.fixture(cfg={'synthetic': True})
        with self.assertRaisesRegex(RuntimeError, 'synthetic config'):
            self.run_build()
        self.fixture(adj={'synthetic': True, 'fields': {}})
        with self.assertRaisesRegex(RuntimeError, 'synthetic adj record'):
            self.run_build()

    def test_missing_field_in_coding_raises(self):
        g = {'F01': {'status': 'known', 'value': 1}}
        self.fixture(gpt=g, gem=g, adj={'fields': {}})
        with self.assertRaises(KeyError):
            self.run_build()

    def test_does_not_touch_repo(self):
        self.fixture()
        with mock.patch.object(pathlib.Path, 'write_text', _no_write), \
             mock.patch.object(pathlib.Path, 'mkdir', _no_mkdir):
            self.run_build()


class RenderHtml(Guarded):
    def test_embeds_inputs_and_meta(self):
        meta = {'config_count': 3, 'closed_count': 1, 'codebook_version': 'fields-x',
                'coding_round': 'rc', 'adjudication_round': 'ad', 'adjudicated_at': '2026-03-03'}
        html = bqe.render_html('/*CSS*/', '/*THEME*/', '/*MATH*/', '/*APP*/', meta)
        self.assertTrue(html.startswith('<!doctype html>'))
        for token in ('/*CSS*/', '/*THEME*/', '/*MATH*/', '/*APP*/', 'fields-x', '2026-03-03',
                      '3 个本地配置', '开源有源码：2 个'):
            self.assertIn(token, html)

    def test_missing_meta_key_raises(self):
        with self.assertRaises(KeyError):
            bqe.render_html('', '', '', '', {'config_count': 1})


# ---------------------------------------------------------------- committed artefacts (read only)

EXTERNAL_DEP_PATTERNS = [
    re.compile(r'<script[^>]*\bsrc\s*=\s*["\']?(?:https?:)?//', re.I),
    re.compile(r'<link[^>]*\bhref\s*=\s*["\']?(?:https?:)?//', re.I),
    re.compile(r'@import\s+(?:url\()?\s*["\']?(?:https?:)?//', re.I),
    re.compile(r'url\(\s*["\']?(?:https?:)?//', re.I),
    re.compile(r'fonts\.(?:googleapis|gstatic)\.com', re.I),
    re.compile(r'\bimport\s*\(\s*["\'](?:https?:)?//', re.I),
]
# Absolute /home/ or /Users/ paths at a token boundary. Repo-relative paths such as
# src/pages/home/hooks are not absolute; the product-documented in-container paths below are quoted
# from the coded tools' own materials (n8n container user, Dify sandbox home), not this machine's.
PERSONAL_PATH = re.compile(r'(?:^|(?<=[\s"\'`(=:：（，,;；]))(?:file://)?/(?:home|Users)/[^\s"\'`<>)）]*')
DOCUMENTED_PRODUCT_PATHS = ('/home/node/', '/home/dify/')


class CommittedArtefacts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = json.loads((STUDY / 'explorer-manifest.json').read_text(encoding='utf-8'))

    def text(self, path):
        return path.read_bytes().decode('utf-8')

    def test_files_present(self):
        for name in ('explorer-manifest.json', 'explorer-core.js', 'explorer.html'):
            self.assertTrue((STUDY / name).is_file(), name)
        names = sorted(p.name for p in EV_DIR.glob('*.js'))
        self.assertEqual(len(names), 52)
        self.assertEqual(names, sorted(self.manifest['evidence_manifest']))
        self.assertEqual(self.manifest['evidence_files'], 52)
        self.assertEqual(self.manifest['meta']['config_count'], 52)
        self.assertIs(self.manifest['meta']['synthetic'], False)

    def test_hashes_and_sizes_match(self):
        html = (STUDY / 'explorer.html').read_bytes()
        core = (STUDY / 'explorer-core.js').read_bytes()
        self.assertEqual(hashlib.sha256(html).hexdigest(), self.manifest['html_sha256'])
        self.assertEqual(len(html), self.manifest['html_bytes'])
        self.assertEqual(hashlib.sha256(core).hexdigest(), self.manifest['core_sha256'])
        self.assertEqual(len(core), self.manifest['core_bytes'])
        total = 0
        for name, info in sorted(self.manifest['evidence_manifest'].items()):
            data = (EV_DIR / name).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), info['sha256'], name)
            self.assertEqual(len(data), info['bytes'], name)
            total += len(data)
        self.assertEqual(total, self.manifest['evidence_total_bytes'])

    def test_core_payload_consistent(self):
        core = self.text(STUDY / 'explorer-core.js')
        prefix = 'window.__QUANT_CORE__='
        self.assertTrue(core.startswith(prefix) and core.endswith(';\n'))
        payload = json.loads(core[len(prefix):-2])
        self.assertEqual(payload['meta'], self.manifest['meta'])
        records = payload['records']
        self.assertEqual(len(records), 52)
        self.assertEqual(sum(r['closed'] for r in records), self.manifest['meta']['closed_count'])
        self.assertEqual({f"{r['code'].lower()}.js" for r in records}, set(self.manifest['evidence_manifest']))
        reasons = set(payload['schema']['unknown_reasons'])
        for r in records:
            for fid, entry in r['fields'].items():
                if 'ur' in entry:
                    self.assertIn(entry['ur'], reasons, f"{r['id']}.{fid}")

    def test_evidence_files_wrap_their_code(self):
        for path in sorted(EV_DIR.glob('*.js')):
            text = self.text(path)
            code = path.stem.upper()
            head = f'window.__QUANT_EV__=window.__QUANT_EV__||{{}};window.__QUANT_EV__["{code}"]='
            self.assertTrue(text.startswith(head), path.name)
            obj = json.loads(text[len(head):-2])
            self.assertEqual(obj['code'], code)
            for fid, rec in obj['fields'].items():
                for c in rec['ev'] + rec.get('ev_gem', []):
                    if isinstance(c['u'], list):
                        self.assertLess(c['u'][0], len(obj['prefixes']), f'{path.name}.{fid}')

    def all_artefacts(self):
        yield STUDY / 'explorer-manifest.json'
        yield STUDY / 'explorer-core.js'
        yield STUDY / 'explorer.html'
        yield from sorted(EV_DIR.glob('*.js'))

    def test_no_external_script_or_font_dependency(self):
        for path in (STUDY / 'explorer.html', STUDY / 'explorer-core.js'):
            text = self.text(path)
            for pattern in EXTERNAL_DEP_PATTERNS:
                self.assertIsNone(pattern.search(text), f'{path.name}: {pattern.pattern}')
        html = self.text(STUDY / 'explorer.html')
        # Every referenced script/stylesheet/font is a relative file next to the page.
        for tag in re.findall(r'(?i)<(?:script|link)\b[^>]*>', html):
            ref = re.search(r'(?i)\b(?:src|href)\s*=\s*["\']?([^"\'\s>]+)', tag)
            if ref:
                self.assertNotRegex(ref.group(1), r'^(?:[a-z]+:|//|/)', tag)
                if tag.lower().startswith('<script'):
                    self.assertTrue((STUDY / ref.group(1)).is_file(), tag)

    def test_no_personal_absolute_paths(self):
        # This checkout's own paths (the bare root may collide with quoted product paths such as /workspace/<id>).
        own = {f'{ROOT}/studies', f'{ROOT}/research', f'{ROOT}/read'}
        if str(pathlib.Path.home()) not in ('/', ''):
            own.add(f'{pathlib.Path.home()}/')
        for path in self.all_artefacts():
            text = self.text(path)
            for needle in own:
                self.assertNotIn(needle, text, path.name)
            leaks = [m.group(0) for m in PERSONAL_PATH.finditer(text)
                     if not m.group(0).startswith(DOCUMENTED_PRODUCT_PATHS)]
            self.assertEqual(leaks, [], path.name)

    def test_personal_path_pattern(self):
        for leak in ('"/home/alice/repo"', ' /Users/bob/x', 'file:///home/c/d', '（/home/e/f）'):
            self.assertRegex(leak, PERSONAL_PATH)
        for ok in ('src/pages/home/hooks/a.ts', 'features/home/x', 'https://h.com/Users/x'):
            self.assertNotRegex(ok, PERSONAL_PATH)

    def test_explorer_a11y_print_and_safe_href_guards(self):
        html = self.text(STUDY / 'explorer.html')
        self.assertIn('@media print', html)
        self.assertIn('color-scheme:light', html)
        self.assertIn('id="mx-count" role="status" aria-live="polite"', html)
        self.assertIn('id="cmp-diff-count" role="status" aria-live="polite"', html)
        self.assertIn('id="sc-weight-warn" role="alert"', html)
        self.assertIn('id="tab-matrix" role="tab" aria-selected="true" aria-controls="view-matrix" tabindex="0"', html)
        self.assertIn('id="tab-compare" role="tab" aria-selected="false" aria-controls="view-compare" tabindex="-1"', html)
        self.assertIn("s.startsWith('//')", html)


if __name__ == '__main__':
    unittest.main()
