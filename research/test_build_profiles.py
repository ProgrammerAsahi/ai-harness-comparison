"""Tests for the profile assembler, run on made-up profiles (no report/ or figure writes)."""
import contextlib, io, pathlib, re, sys, unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

# Importing must not create directories, write files or print; guard it so a module that
# still assembles every chapter at import time fails these tests instead of touching report/.
_mkdirs, _writes = [], []


def _no_mkdir(self, *args, **kwargs):
    _mkdirs.append(self)
    raise RuntimeError('directories must not be created on import')


def _no_write(self, *args, **kwargs):
    _writes.append(self)
    raise RuntimeError('files must not be written on import')


with mock.patch.object(pathlib.Path, 'mkdir', _no_mkdir), \
     mock.patch.object(pathlib.Path, 'write_text', _no_write), \
     contextlib.redirect_stdout(io.StringIO()) as _import_stdout:
    try:
        import build_profiles as bp
        _import_error = None
    except Exception as error:  # the module still does its work at import time
        bp, _import_error = None, error

import profile_tiers

FOCUS_KEY = profile_tiers.FOCUS[0]
SHORT_KEY = 'Z98'


def fake_profile(**extra):
    p = {
        'kind': 'source',
        'flow': ['a\nb'] * 6,
        'principle': '设计理念段落。',
        'mechanism': '机制说明段落。',
        'rows': [('观察一', '机制一', '意味一')],
        'sources': '[官方文档](https://example.com/docs)',
        'steps': ['第一步', '第二步'],
        'command': 'bash\nfake-tool run',
        'task': '试用任务描述。',
        'acceptance': '验收说明。',
        'tradeoff': '取舍说明。',
    }
    p.update(extra)
    return p


class Base(unittest.TestCase):
    def setUp(self):
        if bp is None:
            self.fail(f'importing build_profiles created directories or wrote files: {_import_error!r}')


class ImportHasNoSideEffects(Base):
    def test_import_creates_no_directory_and_writes_nothing(self):
        self.assertEqual(_mkdirs, [])
        self.assertEqual(_writes, [])
        self.assertEqual(_import_stdout.getvalue(), '')

    def test_main_entry_point_is_kept(self):
        self.assertTrue(callable(bp.main))
        source = pathlib.Path(bp.__file__).read_text(encoding='utf-8')
        self.assertRegex(source, r'''(?m)^if __name__ *== *['"]__main__['"] *:''')


class Clean(Base):
    def test_removes_leading_bold_sentence(self):
        self.assertEqual(bp.clean('**这是要点。** 正文内容'), '正文内容')
        self.assertEqual(bp.clean('**全角句点结尾．**正文'), '正文')

    def test_strips_surrounding_whitespace(self):
        self.assertEqual(bp.clean('  \n正文 **加粗** 尾巴 \n'), '正文 **加粗** 尾巴')

    def test_other_bold_is_kept(self):
        self.assertEqual(bp.clean('**不以句号结尾** 正文'), '**不以句号结尾** 正文')
        self.assertEqual(bp.clean('前文 **中间一句。** 后文'), '前文 **中间一句。** 后文')
        self.assertEqual(bp.clean('**问号结尾？** 正文'), '**问号结尾？** 正文')


class SplitBaseline(Base):
    def split(self, body):
        return bp.split_baseline('X01', body)

    def test_general_path(self):
        body = '\n\n'.join([
            '**定位。** 开头介绍',
            '**架构。** 架构一',
            '架构二',
            '**怎样上手。** 上手一',
            '上手二',
            '**模型选择。** 模型一',
            '模型二',
            '**补充说明** 回到架构',
        ]) + '\n---\n\n丢弃的内容'
        out = self.split(body)
        self.assertEqual(len(out), 5)
        intro, arch, caps, how, model = out
        self.assertEqual(intro, '开头介绍')
        self.assertEqual(arch, '架构一\n\n架构二\n\n**补充说明** 回到架构')
        self.assertEqual(caps, '')
        self.assertEqual(how, '上手一\n\n上手二')
        self.assertEqual(model, '模型一\n\n模型二')
        self.assertNotIn('丢弃', ''.join(out))

    def test_how_prefixes(self):
        for prefix in ('怎样上手', '怎样使用', '使用方式', '架构与使用'):
            with self.subTest(prefix=prefix):
                _, arch, _, how, model = self.split(f'介绍\n\n架构\n\n**{prefix}。** 做法\n\n续写')
                self.assertEqual(arch, '架构')
                self.assertEqual(how, '做法\n\n续写')
                self.assertEqual(model, '')

    def test_model_prefixes(self):
        for prefix in ('模型', '使用与模型', '上手与模型'):
            with self.subTest(prefix=prefix):
                _, arch, _, how, model = self.split(f'介绍\n\n架构\n\n**{prefix}。** 选择\n\n续写')
                self.assertEqual(arch, '架构')
                self.assertEqual(how, '')
                self.assertEqual(model, '选择\n\n续写')

    def test_next_step_paragraphs_are_dropped(self):
        body = '介绍\n\n**怎样上手。** 上手\n\n下一步：去看别的\n\n下一章讲模型\n\n继续上手'
        intro, arch, _, how, model = self.split(body)
        self.assertEqual(intro, '介绍')
        self.assertEqual(how, '上手\n\n继续上手')
        self.assertEqual((arch, model), ('', ''))
        self.assertNotIn('下一', how)

    def test_content_after_rule_is_dropped(self):
        intro, arch, _, how, model = self.split('介绍\n\n架构\n---\n**怎样上手。** 不该出现')
        self.assertEqual((intro, arch, how, model), ('介绍', '架构', '', ''))


class References(Base):
    def refs(self, out):
        return re.findall(r'\]\((https?://[^)]+)\)', out.split('。\n\n')[0])

    def test_duplicates_removed_and_long_lists_trimmed(self):
        body = ' '.join(f'[资料{i}](https://e.com/{i})' for i in (1, 2, 1, 3, 4))
        p = fake_profile(sources='[资料5](https://e.com/5) [又一个](https://e.com/2)')
        out = bp.references(SHORT_KEY, p, body, False)
        self.assertEqual(self.refs(out), [f'https://e.com/{i}' for i in (1, 2, 3, 5)])

    def test_first_label_wins(self):
        body = '[第一名](https://e.com/1) [第二名](https://e.com/1)'
        out = bp.references(SHORT_KEY, fake_profile(sources=''), body, False)
        self.assertIn('[第一名](https://e.com/1)', out)
        self.assertNotIn('第二名', out)

    def test_three_or_fewer_are_all_kept(self):
        for n in (1, 2, 3):
            with self.subTest(n=n):
                body = ' '.join(f'[资料{i}](https://e.com/{i})' for i in range(1, n + 1))
                out = bp.references(SHORT_KEY, fake_profile(sources=''), body, False)
                self.assertEqual(self.refs(out), [f'https://e.com/{i}' for i in range(1, n + 1)])

    def test_scope_follows_kind(self):
        body = '[资料](https://e.com/1)'
        for kind in ('public', 'docs', 'open-client'):
            with self.subTest(kind=kind):
                out = bp.references(SHORT_KEY, fake_profile(kind=kind), body, False)
                self.assertIn(bp.SCOPE[kind], out)
                for other in set(bp.SCOPE) - {kind}:
                    self.assertNotIn(bp.SCOPE[other], out)
        out = bp.references(SHORT_KEY, fake_profile(kind='source'), body, False)
        self.assertIn('源码链接指向固定提交', out)
        for text in bp.SCOPE.values():
            self.assertNotIn(text, out)

    def test_source_note_follows_scope(self):
        out = bp.references(SHORT_KEY, fake_profile(kind='public', source_note='额外说明。'), '', False)
        self.assertIn(bp.SCOPE['public'] + '额外说明。', out)

    def test_focus_and_short_tails_differ(self):
        p, body = fake_profile(), '[资料](https://e.com/1)'
        focus = bp.references(FOCUS_KEY, p, body, True)
        short = bp.references(SHORT_KEY, p, body, False)
        self.assertNotEqual(focus, short)
        self.assertIn('选型判断', focus)
        self.assertNotIn('选型判断', short)
        self.assertIn('官方最新文档为准', short)
        self.assertNotIn('官方最新文档为准', focus)


class InsertAuthored(Base):
    AUTHORED = {
        'B07': ('新工具乙：副题', '正文乙'),
        'B05': ('新工具甲：副题', '正文甲'),
        'C09': ('别组工具', '正文丙'),
    }

    def insert(self, text, letter):
        with mock.patch.dict(bp.AUTHORED_BASE, self.AUTHORED, clear=True):
            return bp.insert_authored(text, letter)

    def test_inserted_after_last_profile_before_rule_in_key_order(self):
        text = '# 章\n\n## B01 旧一\n\n内容一\n\n## B02 旧二\n\n内容二\n\n---\n\n## 结语\n'
        out = self.insert(text, 'B')
        self.assertIn('内容二\n\n## B05 新工具甲：副题\n\n正文甲\n\n## B07 新工具乙：副题\n\n正文乙\n\n---', out)
        self.assertNotIn('C09', out)
        self.assertEqual(out.replace('## B05 新工具甲：副题\n\n正文甲\n\n', '')
                            .replace('## B07 新工具乙：副题\n\n正文乙\n\n', ''), text)

    def test_inserted_before_next_level_two_heading(self):
        text = '## B01 旧一\n\n内容一\n\n## 本组小结\n\n小结\n'
        out = self.insert(text, 'B')
        self.assertLess(out.index('内容一'), out.index('## B05'))
        self.assertLess(out.index('## B05'), out.index('## B07'))
        self.assertLess(out.index('## B07'), out.index('## 本组小结'))

    def test_appended_at_end_without_following_heading(self):
        out = self.insert('## B03 旧三\n\n内容三\n', 'B')
        self.assertTrue(out.endswith('## B07 新工具乙：副题\n\n正文乙\n\n'))

    def test_other_group_untouched(self):
        text = '## C01 旧一\n\n内容\n\n---\n'
        out = self.insert(text, 'C')
        self.assertIn('## C09 别组工具\n\n正文丙', out)
        self.assertNotIn('B05', out)
        self.assertNotIn('B07', out)


class OperationalSections(Base):
    def sections(self, rows):
        with mock.patch.dict(bp.ROUTES, {SHORT_KEY: rows}):
            return bp.operational_sections(SHORT_KEY, fake_profile(), '模型段落。')

    def test_returns_three_sections(self):
        out = self.sections([('原生首选', '固定型号', '按需求')])
        self.assertEqual(len(out), 3)
        self.assertIn('fake-tool run', out[0])
        self.assertIn('试用任务描述。', out[1])
        self.assertIn('模型段落。', out[2])

    def test_footnote_only_with_model_placeholder(self):
        plain = self.sections([('原生首选', '固定型号', '按需求')])
        self.assertNotIn('表中具体型号核实于', plain[2])
        placeholder = self.sections([('原生首选', '{{m:family.top}}', '按需求')])
        self.assertIn('表中具体型号核实于', placeholder[2])

    def test_routes_not_polluted(self):
        self.sections([('a', 'b', 'c')])
        self.assertNotIn(SHORT_KEY, bp.ROUTES)


class Assemble(Base):
    BODY = ('开头介绍 [文档](https://e.com/a)\n\n**架构。** 架构说明\n\n'
            '**怎样上手。** 上手说明\n\n**模型。** 模型说明 [卡片](https://e.com/b)')

    def assemble(self, key):
        p = fake_profile()
        with mock.patch.dict(bp.PROFILES, {key: p}), \
             mock.patch.dict(bp.ROUTES, {key: [('原生首选', '{{m:x}}', '按需求')]}), \
             mock.patch.dict(bp.DEEP, {key: '深入说明段落。'}), \
             mock.patch.object(bp, 'diagram') as diagram, \
             mock.patch.object(bp, 'build_detail') as build_detail, \
             mock.patch.object(bp, 'detail_markdown', return_value='下一层架构说明。'), \
             mock.patch.object(pathlib.Path, 'write_text', _no_write), \
             mock.patch.object(pathlib.Path, 'mkdir', _no_mkdir):
            out = bp.assemble(key, '工具名：副题', self.BODY)
        return out, p, diagram, build_detail

    def test_short_profile(self):
        out, p, diagram, build_detail = self.assemble(SHORT_KEY)
        self.assertTrue(out.startswith(f'<a id="{SHORT_KEY.lower()}"></a>\n\n## {SHORT_KEY} 工具名：副题\n\n'
                                       + bp.SHORT_NOTE + '\n\n### '))
        self.assertEqual(re.findall(r'(?m)^### (.+)$', out), profile_tiers.headings(SHORT_KEY))
        self.assertEqual(len(re.findall(r'(?m)^### ', out)), 4)
        diagram.assert_called_once_with(SHORT_KEY, '工具名', p)
        build_detail.assert_not_called()

    def test_focus_profile(self):
        out, p, diagram, build_detail = self.assemble(FOCUS_KEY)
        self.assertTrue(out.startswith(f'<a id="{FOCUS_KEY.lower()}"></a>\n\n## {FOCUS_KEY} 工具名：副题\n\n### '))
        self.assertNotIn(bp.SHORT_NOTE, out)
        self.assertEqual(re.findall(r'(?m)^### (.+)$', out), profile_tiers.headings(FOCUS_KEY))
        self.assertEqual(len(re.findall(r'(?m)^### ', out)), 7)
        diagram.assert_called_once_with(FOCUS_KEY, '工具名', p)
        build_detail.assert_called_once_with(FOCUS_KEY)

    def test_figure_link_and_globals_restored(self):
        out, _, _, _ = self.assemble(SHORT_KEY)
        self.assertIn(f'(figures/profiles/{SHORT_KEY}.svg)', out)
        self.assertNotIn(SHORT_KEY, bp.PROFILES)
        self.assertNotIn(SHORT_KEY, bp.DEEP)


if __name__ == '__main__':
    unittest.main()
