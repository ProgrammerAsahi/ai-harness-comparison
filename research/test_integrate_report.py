"""Tests for the chapter integrator: real baselines are only read, nothing is written to report/."""
import functools, inspect, pathlib, re, sys, unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

# editorial loads its revision table on import; that read belongs to the dependency, not to the
# integrator, so load it first and then require that importing integrate_report touches no file.
from editorial import read_baseline

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = ROOT / 'research/editorial-baseline'
_reads, _writes = [], []


def _no_read(self, *args, **kwargs):
    _reads.append(self)
    raise RuntimeError('files must not be read on import')


def _no_write(self, *args, **kwargs):
    _writes.append(self)
    raise RuntimeError('files must not be written on import')


with mock.patch.object(pathlib.Path, 'read_text', _no_read), mock.patch.object(pathlib.Path, 'write_text', _no_write):
    try:
        import integrate_report as ir
        _import_error = None
    except Exception as error:  # the module still assembles chapters at import time
        ir, _import_error = None, error

CHAPTERS = {
    '00': '00-五分钟选型.md', '01': '01-从零理解.md', '04': '04-架构分类与取舍.md',
    '05': '05-按场景选择组合.md', '06': '06-模型搭配与成本.md', '07': '07-试用迁移与验收.md',
    '08': '08-方法与参考资料.md',
}
# main() writes the chapters in this order today.
WRITE_ORDER = ['00', '04', '05', '06', '07', '01', '08']
# A heading or row that only the chapter's own integration step adds.
SIGNATURES = {
    '01': '| Turn / Step / Run |', '04': '## 4.12 同源核心、不同产品', '05': '## 5.7 同一任务怎样在两个候选之间决定',
    '06': '## 6.8 从规格表到可用能力', '07': '## 7.8 按能力选验收项', '08': '## 8.2 来源分成六种',
}


def baseline(key):
    return read_baseline(BASE / CHAPTERS[key])


def quick_start():
    return (ROOT / 'research/quick-start.md').read_text()


def _no_file_io(self, *args, **kwargs):
    raise AssertionError(f'chapter functions must not touch files: {self}')


def _call_quietly(fn, text):
    """Call fn(text) with file reads and writes forbidden; None if it does not accept this input."""
    with mock.patch.object(pathlib.Path, 'read_text', _no_file_io), \
         mock.patch.object(pathlib.Path, 'write_text', _no_file_io):
        try:
            return fn(text)
        except AssertionError as error:
            if 'must not touch files' in str(error):
                raise
            return None
        except Exception:
            return None


@functools.lru_cache(maxsize=None)
def chapter_functions():
    """Find each chapter's function by what it produces, so the tests do not depend on its name."""
    candidates = []
    for name, fn in vars(ir).items():
        if name == 'main' or not inspect.isfunction(fn) or fn.__module__ != ir.__name__:
            continue
        try:
            inspect.signature(fn).bind('text')
        except TypeError:
            continue
        candidates.append(fn)
    found = {}
    for key, marker in SIGNATURES.items():
        text = baseline(key)
        for fn in candidates:
            out = _call_quietly(fn, text)
            if isinstance(out, str) and marker in out and marker not in text:
                found[key] = fn
                break
    qs = quick_start()
    for fn in candidates:
        if fn not in found.values() and _call_quietly(fn, qs) == qs:
            found['00'] = fn
            break
    return found


class ImportHasNoSideEffects(unittest.TestCase):
    def test_import_reads_and_writes_nothing(self):
        self.assertIsNone(_import_error, f'importing integrate_report touched files: {_import_error!r}')
        self.assertEqual(_reads, [])
        self.assertEqual(_writes, [])

    def test_main_entry_point_is_kept(self):
        self.assertIsNotNone(ir, f'import failed: {_import_error!r}')
        self.assertTrue(callable(getattr(ir, 'main', None)))
        source = (ROOT / 'research/integrate_report.py').read_text()
        self.assertRegex(source, r'''(?m)^if __name__ *== *['"]__main__['"] *:''')

    def test_long_new_text_stays_in_module_level_constants(self):
        self.assertIsNotNone(ir, f'import failed: {_import_error!r}')
        constants = [v for v in vars(ir).values() if isinstance(v, str)]
        for snippet in ['## 4.12 同源核心、不同产品：','\n| Pi → Step Code |',
                        '**开放状态要按型号核对。**', '### 把标价换算成任务费用\n', '| Turn / Step / Run |']:
            with self.subTest(snippet=snippet):
                self.assertTrue(any(snippet in c for c in constants), snippet)


class ChapterCase(unittest.TestCase):
    key = None

    def setUp(self):
        if ir is None:
            self.fail(f'importing integrate_report touched files: {_import_error!r}')
        fn = chapter_functions().get(self.key)
        if fn is None:
            self.fail(f'no module-level function turns the chapter {self.key} input into its integrated text')
        self.fn = fn

    def run_fn(self, text):
        with mock.patch.object(pathlib.Path, 'read_text', _no_file_io), \
             mock.patch.object(pathlib.Path, 'write_text', _no_file_io):
            return self.fn(text)


class Chapter00(ChapterCase):
    key = '00'

    def test_quick_start_is_copied_verbatim(self):
        qs = quick_start()
        self.assertEqual(self.run_fn(qs), qs)

    def test_hand_written_text_is_copied_verbatim(self):
        text = '# 五分钟选型\n\n先看任务，再看工具。\n'
        self.assertEqual(self.run_fn(text), text)


class Chapter04(ChapterCase):
    key = '04'

    def test_real_baseline(self):
        text = baseline('04')
        out = self.run_fn(text)
        self.assertEqual(out[:out.index('## 4.12')], text[:text.index('## 4.12')])
        self.assertNotIn('## 4.12 Step Code 加入后', out)
        self.assertIn('## 4.11 从首要瓶颈出发选择工具', out)
        self.assertIn('\n## 4.12 同源核心、不同产品：怎样判断继承了什么，又改变了什么\n', out)
        self.assertIn('\n## 4.13 任务能保存、能继续、能交付，分别由什么保证\n', out)

    def test_truncates_at_4_12_and_appends_new_sections(self):
        text = '# 04\n\n## 4.11 旧节\n保留的正文。\n\n## 4.12 旧的第十二节\n应删去的旧正文。\n\n## 4.13 更旧\n也删去。\n'
        out = self.run_fn(text)
        self.assertTrue(out.startswith('# 04\n\n## 4.11 旧节\n保留的正文。\n\n## 4.12 同源核心、不同产品'))
        self.assertNotIn('应删去', out)
        self.assertNotIn('也删去', out)
        self.assertEqual(out.count('## 4.12'), 1)
        self.assertTrue(out.endswith('最终应比较同一成果需要的总调用、返工和人工检查。\n'))

    def test_missing_cut_point_is_an_error(self):
        with self.assertRaises(Exception):
            self.run_fn('# 04\n\n## 4.11 只有这一节\n')


class Chapter05(ChapterCase):
    key = '05'
    ROWS = [
        '| 03 中型功能，涉及 API、界面和测试 | Claude Code＋Sonnet 5 | Codex＋GPT-5.6 Terra／Sol |',
        '| 09 只有截图，要还原网页 | Codex＋支持图像的当前 GPT | Antigravity＋Gemini 3.1 Pro |',
        '| 13 单元测试与回归测试补齐 | Claude Code＋Sonnet 5 | Codex＋GPT-5.6 Terra |',
        '| 28 深度行业／竞品研究 | Hermes＋强工具模型＋搜索工具 |',
        '| 30 技术文档随代码更新 | Claude Code＋Sonnet 5 | Codex＋GPT-5.6 Terra |',
    ]
    EXTRA = [
        '| 甲 | Codex＋Terra／Sol | Cline＋Sonnet 5 |',
        '| 乙 | Kiro＋Sonnet 5／GPT-5.6 Sol | Chatbox Chat＋Sonnet 5 |',
        '| 丙 | GPT-5.6 Luna／Terra | GPT-6 Astra／Sol |',
        '| 丁 | GPT-5.6 Sol | GPT-6 Astra |',
        '| 戊 | Gemini 3.8 Flash／3.1 Pro | Gemini 3.8 Flash／Pro |',
    ]

    def sample(self, rows=None):
        rows = self.ROWS if rows is None else rows
        return ('# 05\n\n导言。\n\n## 5.1 日常编程\n\n| 场景 | 首选 | 备选 |\n|---|---|---|\n'
                + '\n'.join(rows + self.EXTRA) + '\n\n原生工具循环省配置；先定接口\n'
                '模型看图只是起点，还要浏览器检查、字体和响应式调整\n\n'
                '## 5.7 旧 Step 专项\n\n旧专项正文 Sonnet 5 GPT-5.6 Terra\n')

    def test_real_baseline(self):
        out = self.run_fn(baseline('05'))
        self.assertNotIn('## 5.7 Step 专项', out)
        self.assertIn('\n## 5.7 同一任务怎样在两个候选之间决定\n', out)
        self.assertIn('Claude Code＋{{m:anthropic.daily}}', out)
        self.assertIn('表中的具体型号取自[第 06 章的集中表](06-模型搭配与成本.md)，核实于 {{date:facts}}', out)
        self.assertIsNone(re.search(r'Sonnet 5|GPT-5\.6|GPT-6 |Gemini 3', out))

    def test_rows_and_model_names_are_replaced(self):
        out = self.run_fn(self.sample())
        for line in [
            '| 03 中型功能，涉及 API、界面和测试 | Claude Code＋{{m:anthropic.daily}} | Codex＋{{m:openai.daily}}；Step Code＋{{m:step.flagship}} |',
            '| 09 截图还原网页、静态原型或交互报告 | Codex＋支持图像的当前 GPT | Antigravity＋付费档的 {{m:google.flagship}}；Step Code＋{{m:step.flagship}}＋所需浏览器／静态发布工具 |',
            '| 28 深度行业／竞品研究 | Hermes＋已适配强工具模型（含可用 {{m:step.flagship}} 路线）＋搜索工具 |',
            '| 甲 | Codex＋{{m:openai.daily}} | Cline＋目录内的 Claude Sonnet |',
            '| 乙 | Kiro＋Auto 或目录内的 Sonnet／GPT 日常档 | Chatbox Chat＋{{m:anthropic.daily}} |',
            '| 丙 | {{m:openai.light}}／{{m:openai.daily}} | {{m:openai.flagship}}／{{m:openai.daily}} |',
            '| 丁 | {{m:openai.daily}} | {{m:openai.flagship}} |',
            '| 戊 | {{m:google.fast}}，或付费档的 {{m:google.flagship}} | {{m:google.cli_fast}}／可用 Pro（如 {{m:google.pro}}） |',
        ]:
            with self.subTest(line=line):
                self.assertIn(line + '\n', out)
        self.assertIn('原生组合是试用起点，非实测胜负；先定接口', out)
        self.assertIn('看图、页面验证和发布是三步；静态托管不包含应用后端与数据库', out)

    def test_truncates_at_5_7_and_adds_note_and_new_section(self):
        out = self.run_fn(self.sample())
        self.assertNotIn('旧专项正文', out)
        self.assertIn('导言。\n\n表中的具体型号取自[第 06 章的集中表](06-模型搭配与成本.md)，核实于 {{date:facts}}；'
                      '型号更新时只改那张表。\n\n## 5.1 日常编程', out)
        self.assertEqual(out.count('## 5.7'), 1)
        self.assertTrue(out.endswith('任何新旗舰都只是模型层的一个候选，不会自动补齐这些条件。\n'))

    def test_missing_expected_row_is_an_error(self):
        with self.assertRaises(Exception):
            self.run_fn(self.sample(self.ROWS[1:]))


class Chapter06(ChapterCase):
    key = '06'
    SAMPLE = '''# 06

模型目录变化很快。原有型号依据 某日 文档。这些型号用于说明当前候选，不是永久有效的安装清单。产品入口另说。

## 6.1 三种搭配证据，强度不同

| 证据 | 含义 | 限制 |
|---|---|---|
| 选型推断 | 根据任务、工具与上下文特征提出 | 必须以自己的任务验证，不能冒充实测结论 |

## 6.2 家族

| 家族与已核实的当前例子 | 关联 | 角色 | 限制 |
|---|---|---|---|
| 某家 | 甲 | 乙 | 丙 |

来源：[OpenAI](https://example.com)、[其他](https://example.org)

表后正文，详见 6.8。

## 6.5 成本要按“完成一项可接受的任务”来算

成本正文。

## 6.6 订阅、API 与网关

订阅正文。

## 6.8 旧 Step 规格

旧规格正文。
'''

    def test_real_baseline(self):
        out = self.run_fn(baseline('06'))
        self.assertNotIn('## 6.8 Step-5-Preview：模型规格', out)
        self.assertIn('\n## 6.1 四种搭配证据，强度不同\n', out)
        self.assertIn('\n{{table:model-families}}\n', out)
        self.assertNotIn('| 家族与已核实的当前例子', out)
        self.assertIn('\n## 6.8 从规格表到可用能力：用同一套问题读所有模型\n', out)
        self.assertIn('\n## 6.10 模型分数怎样还原成一套完整系统\n', out)
        self.assertIn('\n## 6.11 同模型换外壳实测：千问三壳 126 次受控实验观察\n', out)
        self.assertIn('\n## 6.12 作者私有题库运行记录（pilot-2）\n', out)
        self.assertIn('{{bench:pilot-2.totals}}', out)

    def test_truncation_and_replacements(self):
        out = self.run_fn(self.SAMPLE)
        self.assertNotIn('旧规格正文', out)
        self.assertIn('模型目录变化很快。本报告把型号、价格、套餐和维护状态集中在少数几张标有核实日期的表里', out)
        self.assertIn('再按自己的账户、地区和入口核对。产品入口另说。', out)
        self.assertIn('## 6.1 四种搭配证据，强度不同', out)
        self.assertIn('| 必须以自己的任务验证，不能冒充实测结论 |\n| 私有题库运行记录 |', out)
        self.assertIn('## 6.2 家族\n\n{{table:model-families}}\n\n表后正文，按本章规格、协议与成本核对。', out)
        self.assertNotIn('来源：[OpenAI]', out)

    def test_new_sections_are_inserted_in_place(self):
        out = self.run_fn(self.SAMPLE)
        weights, s65 = out.index('**开放状态要按型号核对。**'), out.index('## 6.5 成本要按')
        billing, s66 = out.index('### 把标价换算成任务费用'), out.index('## 6.6 订阅')
        self.assertLess(out.index('## 6.2 家族'), weights)
        self.assertLess(weights, s65)
        self.assertLess(s65, billing)
        self.assertLess(billing, s66)
        self.assertLess(s66, out.index('## 6.8 从规格表到可用能力'))
        self.assertIn('成本正文。\n\n### 把标价换算成任务费用', out)

    def test_missing_evidence_row_is_an_error(self):
        with self.assertRaises(Exception):
            self.run_fn(self.SAMPLE.replace('| 选型推断 |', '| 其他推断 |'))


class Chapter07(ChapterCase):
    key = '07'

    def test_real_baseline(self):
        text = baseline('07')
        out = self.run_fn(text)
        self.assertEqual(out[:out.index('## 7.8')], text[:text.index('## 7.8')])
        self.assertNotIn('## 7.8 Step Code／Step-5-Preview 的专项试用卡', out)
        self.assertIn('\n## 7.7 新版本来了，应该重测什么\n', out)
        self.assertIn('\n## 7.8 按能力选验收项：同一张卡适用于不同产品\n', out)
        self.assertIn('| 版本与有效权限 |', out)

    def test_truncates_at_7_8_and_appends_new_section(self):
        text = '# 07\n\n## 7.7 重测\n保留。\n\n## 7.8 旧专项卡\n旧卡正文。\n'
        out = self.run_fn(text)
        self.assertTrue(out.startswith('# 07\n\n## 7.7 重测\n保留。\n\n## 7.8 按能力选验收项'))
        self.assertNotIn('旧卡正文', out)
        self.assertTrue(out.endswith('两类结果应分开保存。\n'))

    def test_missing_cut_point_is_an_error(self):
        with self.assertRaises(Exception):
            self.run_fn('# 07\n\n## 7.7 只有这一节\n')


class Chapter01(ChapterCase):
    key = '01'
    SAMPLE = '''# 01 从零理解

> 本报告原始观察截面为某日，另有增补。建议先读本章。
正文。

增补条目中还会用到以下几个词：

| 术语 | 解释 | 注意 |
|---|---|---|
| Hook | 钩子 | 不要混淆 |
| JSON Schema | 为数据规定字段、类型和格式的结构说明 | 格式合规不代表字段里的事实正确 |
| Skill | 技能 | 按需 |

## 一次任务究竟经过哪些地方

尾段。
'''

    def test_real_baseline(self):
        out = self.run_fn(baseline('01'))
        self.assertNotIn('> 本报告原始观察截面', out)
        self.assertIn('> 建议先读本章，再看工具地图；已经有使用经验的读者，可以直接查工具档案和场景推荐。资料的采集时间与版本见参考索引。\n', out)
        self.assertNotIn('增补条目中还会用到以下几个词：', out)
        self.assertNotIn('| JSON Schema | 为数据规定字段', out)
        self.assertIn('| 600B 参数约六千亿；Token 数、参数量与文件大小不能混用 |\n\n## 一次任务究竟经过哪些地方', out)

    def test_replacements_and_glossary_rows(self):
        out = self.run_fn(self.SAMPLE)
        self.assertTrue(out.startswith('# 01 从零理解\n\n> 建议先读本章，再看工具地图；'))
        self.assertIn('资料的采集时间与版本见参考索引。\n正文。\n', out)
        self.assertIn('任务控制、部署与资料处理还会用到以下词语：', out)
        self.assertNotIn('| JSON Schema | 为数据规定字段', out)
        self.assertIn('| Hook | 钩子 | 不要混淆 |\n| Skill | 技能 | 按需 |\n| Turn / Step / Run |', out)
        self.assertIn('不能混用 |\n\n## 一次任务究竟经过哪些地方\n\n尾段。\n', out)

    def test_missing_glossary_boundary_is_an_error(self):
        with self.assertRaises(Exception):
            self.run_fn(self.SAMPLE.replace('## 一次任务究竟经过哪些地方', '## 别的标题'))


class Chapter08(ChapterCase):
    key = '08'
    SAMPLE = '''# 08

## 8.1 本报告实际做了什么

原始研究以 **2026 年 9 月 22 日** 的公开材料为时间截面，先做候选发现。

**9 月 23 日增补：** 增补说明。

Codex、OpenCode、Pi、Gemini、Qwen、Kimi、MiMo、DSH 等公开核心

## 8.2 来源分成四种，不混为一种结论

| 来源 | 能说明 | 不能说明 |
|---|---|---|
| 本报告分析 | 架构取舍、潜在适用性、试用方案 | 没有做过的实测结果 |

## 8.3 可复核材料放在哪里

| 文件 | 内容 |
|---|---|
| [catalog.json](../research/catalog.json) | 51 个编号档案的产品分类与章节映射 |
| [external-references.csv](../research/external-references.csv) | 正文中全部外部链接的去重清单，包括手动添加的官方链接 |
| `research/review-core*.txt` | 摘录 |

## 8.4 深度与证据边界

Step 官方发布页的初始 HTML 仅为空壳。

| 对象 | 做了 | 没做 |
|---|---|---|
| Step Code／Step-5-Preview（增补） | 甲 | 乙 |
| 其他 | 丙 | 丁 |
| 终端 | Cline、Kilo、Goose、Crush、Vibe、Grok、OpenHands |
| 助理 | Hermes、OpenClaw、Agent Zero |

## 8.6 适合继续追踪的变化

权限、以及数据与日志实际流向。
'''

    def test_real_baseline(self):
        out = self.run_fn(baseline('08'))
        self.assertNotIn('**9 月 23 日增补：**', out)
        self.assertNotIn('Step 官方发布页的初始 HTML', out)
        self.assertIsNone(re.search(r'(?m)^\| Step Code／Step-5-Preview', out))
        self.assertIn('\n## 8.2 来源分成六种，不混为一种结论\n', out)
        self.assertIn('54 个主要编号档案的产品分类与章节映射；另有 H01—H04 四份维护观察档案', out)

    def test_replacements(self):
        out = self.run_fn(self.SAMPLE)
        self.assertIn('本报告先做候选发现。', out)
        self.assertNotIn('2026 年 9 月 22 日', out)
        self.assertIn('\n\n工具档案分两层。', out)
        self.assertNotIn('增补说明', out)
        self.assertIn('\n\n动态页面可能需要读取实际呈现内容；', out)
        self.assertNotIn('仅为空壳', out)
        self.assertIn('MiMo、DSH、Step 等公开核心', out)
        self.assertIn('| 终端 | Cline、Kilo、Goose、Crush、Vibe、Grok、OpenHands、Paradev |', out)
        self.assertIn('| 助理 | Hermes、OpenClaw、NanoClaw、Agent Zero |', out)
        self.assertIn('以及数据与日志实际流向。近期的例子：Gemini CLI 的个人登录迁往 Antigravity CLI', out)
        self.assertIn('Claude Code 的交互式终端与 VS Code 会话默认改用由分类器审核的 auto 权限模式', out)

    def test_rows_are_removed_and_inserted(self):
        out = self.run_fn(self.SAMPLE)
        self.assertNotIn('| Step Code／Step-5-Preview（增补） |', out)
        self.assertIn('|---|---|---|\n| 其他 | 丙 | 丁 |\n', out)
        self.assertIn('## 8.2 来源分成六种，不混为一种结论', out)
        self.assertIn('| 没有做过的实测结果 |\n| 本报告公开受控运行 |', out)
        self.assertIn('\n| 作者私有题库运行记录 |', out)
        self.assertIn('| [profile-coverage.json](../research/profile-coverage.json) | 58 份档案的结构覆盖与篇幅记录 |\n'
                      '| `research/review-core*.txt`', out)
        self.assertIn('包括手动添加的官方链接 |\n| [volatile-facts.json](../research/volatile-facts.json) |', out)
        self.assertIn('| [repository-status.json](../research/repository-status.json) |', out)

    def test_logo_note_is_appended(self):
        out = self.run_fn(self.SAMPLE)
        self.assertIn('实际流向。近期的例子：', out)
        self.assertRegex(out, r'\n\n\n网页标题旁的标识用于识别工具，点击可查看官方来源。[^\n]*不代表完整内部审计。\n$')

    def test_missing_expected_row_is_an_error(self):
        with self.assertRaises(Exception):
            self.run_fn(self.SAMPLE.replace('| 助理 | Hermes、OpenClaw、Agent Zero |\n', ''))


class Main(unittest.TestCase):
    def setUp(self):
        if ir is None:
            self.fail(f'importing integrate_report touched files: {_import_error!r}')

    def test_main_writes_each_chapter_once_in_order_with_function_output(self):
        functions = chapter_functions()
        self.assertEqual(set(functions), set(CHAPTERS), 'every chapter needs its own function')
        writes = []
        with mock.patch.object(pathlib.Path, 'write_text', lambda self, text, *a, **k: writes.append((self, text))):
            ir.main()
        self.assertEqual([path.name for path, _ in writes], [CHAPTERS[k] for k in WRITE_ORDER])
        for path, text in writes:
            key = path.name[:2]
            with self.subTest(chapter=path.name):
                self.assertEqual(path.resolve().parent, (ROOT / 'report').resolve())
                source = quick_start() if key == '00' else baseline(key)
                self.assertEqual(text, functions[key](source))


if __name__ == '__main__':
    unittest.main()
