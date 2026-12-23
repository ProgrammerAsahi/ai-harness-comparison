# Harness 架构量化方法研究

研究怎样用可核验的特征描述 Harness，比较架构差异，并进一步分析场景选型与「Harness × 模型」组合。

**[在线阅读 →](https://programmerasahi.github.io/ai-harness-comparison/studies/harness-quantification/)** · [交互式证据矩阵与差异展开 →](https://programmerasahi.github.io/ai-harness-comparison/studies/harness-quantification/explorer.html) · [Markdown 正文](report.md) · [返回项目](../../README.md)

报告含术语表、40 个相关项目／研究／规范条目、九组 36 个候选字段、距离与权重方法、未知信息处理、可视化建议和组合实验设计。引用与阅读范围见正文末尾；完整采集记录见 [sources.json](sources.json)。这些条目包括研究论文和方法库，不是 40 个同类商业产品。

## 阅读与复算

只读报告无需安装依赖。下载本目录的 `index.html` 后可直接在浏览器打开；正文、图示、数学公式及字体、样式、主题和目录脚本均已内嵌。如需离线浏览 52 个配置的交互式证据矩阵、两工具差异展开与场景硬约束/自定义权重筛选页，保持 `explorer.html`、`explorer-core.js` 与 `explorer-data/` 位于同一目录后直接双击打开 `explorer.html` 即可（无需本地服务器）。外部参考资料仍需联网，数据及源码链接需要下载整个仓库后使用。

计算示例全部为虚构数据，**没有对真实 Harness 或模型打分**。在仓库根目录运行，只需 Python 3.10+：

```bash
python3 studies/harness-quantification/calculate_examples.py
python3 -m unittest discover -s studies/harness-quantification -p 'test_*.py' -v
```

第一条命令重建 [examples.json](examples.json)，包括四字段 Gower 示例、缺失值造成的三角不等式反例、摆幅赋权和组合实验数量。第二条检查手算结果、未知状态、对称性、权重缩放、组预算、上下界和非法输入。

示例实现刻意只支持固定适用字段集，不处理真实产品采集、条件分支、插补、聚类或模型实验。它不能直接充当完整评分系统。

## 修改与构建

需要 Node.js 20+ 与 Python 3.10+。从仓库根目录执行：

```bash
npm ci --ignore-scripts
npm run build:study
npm run check:study
```

安装依赖后，构建与常规检查均可离线执行。检查包括 Markdown 标记、字段表、公式及内嵌字体、计算示例和页面链接。整个过程只生成和核查报告文件。

| 要改什么 | 编辑入口 |
|---|---|
| 正文 | 本目录 `report.md`，末尾 `REFERENCES:GENERATED` 标记前为人工维护内容 |
| 来源与阅读范围 | 本目录 `sources.json`；新增来源前核验一手材料 |
| 图示 | `research/build_quantification_figures.py` |
| HTML 与样式 | `research/build_quantification.mjs`、`research/quantification.css` |
| 交互式证据矩阵与两工具差异展开页 | `research/build_quantification_explorer.py`、`research/quantification-explorer-math.mjs`、`research/quantification-explorer.js`、`research/quantification-explorer.css`（产物为本目录 `explorer.html`、`explorer-core.js`、`explorer-data/*.js` 与 `explorer-manifest.json`） |
| Markdown 与公式解析 | `research/quantification-markdown.mjs`；行内用 `$…$`，独立公式用前后各占一行的 `$$` |
| 计算示例 | 本目录 `calculate_examples.py`、`test_examples.py` |
| 试编码数据格式、校验与分歧比较 | 本目录 `data/`（说明见 [data/README.md](data/README.md)）、`validate_data.py`（含 `is_closed_core_config` 与 `--lint`）、`compare_codings.py`、`test_data_validation.py`；`data/codings/` 放现行复编轮（`recode-2`，`gpt`／`gemini` 各 52 份、`fields-0.11`）的初稿；`data/adjudications/` 放对应的第二轮全量裁决记录（`adjudication-2`，52 份、含子维度、`adjudication-0.2` 格式），旧轮 `adjudication-1`（51 份，对应归档的 `opus`／`gpt`、`fields-0.5`—`0.10` 编码）已归档于 `batches/adjudication-1/adjudications/`，两者均由 `adjudicate.py` 校验、`test_adjudicate.py` 测试 |
| 结构谱系、聚类与四类扰动实证分析 | 本目录 `structural_analysis.py`、`test_structural_analysis.py`；基于 52 配置 `adjudication-2` 的层次聚类、同源与趋同对照、1,000 次权重扰动、删组、门控代价、未知上下界与子维度入距敏感性报告见 `batches/structural-analysis.md`；下一版码本 `fields-0.12` 的缺口分流与校验收口决定草案见 `data/schema/definition-decisions-0.12.md` |
| Harness × 模型耦合链路与组合图诊断 | 本目录 `model_coupling_analysis.py`、`test_model_coupling_analysis.py`；52 配置模型耦合链路画像、总体结构 vs 耦合子空间解耦实证及私有题库公共配置二部图可识别性诊断见 `batches/model-coupling-analysis.md`；§12.3 模型端点规格表（M 表）与跨表校验器见 `data/models/endpoints-0.1.json`、`validate_models.py`、`test_model_endpoints.py`；§12.4 十项链路预检状态机协议见 `data/schema/model-link-check-0.1.json` |
| 第三阶段公开跨壳实验包（方案 A） | 本目录 `experiments/phase3-qwen-cross-harness/`（`protocol.json`、`task_runner.py` 含 `T01–T08` 与 `K01–K10`、`phase3_eval.py`、`run_batch.py`、`results/`）与 `test_phase3_eval.py`；两轮共 126 次真机沙箱实测（`A04/A07/A06` × `qwen3.8-max/flash` 的 45 次 `K01–K10` 链路探针 + 81 次 `T01–T08` 全因子对照）实证报告见 `batches/phase3-qwen-cross-harness.md` |
| 编码任务卡与分段合并 | 本目录 `pilot/coding-card.md`（改动时提升卡首的提示版本）、`pilot/parts.py`；编码者读的源码快照由 `pilot/fetch_sources.py` 按配置记录钉的提交取到本地（没有公开源码的部分另取官方文档页），不入库；三轮编码的做法与一致率见 `pilot/round1.md`（码本 `fields-0.2`，编码文件归档在 `pilot/round1/`）、`pilot/round2.md`（码本 `fields-0.3`，编码文件归档在 `pilot/round2/`）和 `pilot/round3.md`（码本 `fields-0.4`、十个新配置，编码文件和算完一致率后的交叉核对归档在 `pilot/round3/`）；分批做的正式编码每批一页记录，第一批（码本 `fields-0.5`）见 `batches/batch-1.md`，编码文件、当时的码本和交叉核对归档在 `batches/batch-1/`；第二批（码本 `fields-0.6`，第三次试编码那十个配置加 OpenClaw）见 `batches/batch-2.md`，编码文件、当时的码本和交叉核对归档在 `batches/batch-2/`；第三批（码本 `fields-0.7`，十个此前没有编过的工具）见 `batches/batch-3.md`，编码文件、当时的码本和交叉核对归档在 `batches/batch-3/`；第四批（码本 `fields-0.8`，十个此前没有编过的工具）见 `batches/batch-4.md`，范围记录在 `data/rounds/batch-4.json`，编码文件、当时的码本和交叉核对归档在 `batches/batch-4/`；第五批（码本 `fields-0.9`，十二个此前没有编过的工具）见 `batches/batch-5.md`，范围记录在 `data/rounds/batch-5.json`，编码文件、当时的码本和交叉核对归档在 `batches/batch-5/`；按 `fields-0.10` 把第三到第五批里的十个配置重编一次的复编轮见 `batches/recode-1.md`，范围记录在 `data/rounds/recode-1.json`，复编前后的比较由 `pilot/recode_compare.py` 复算；第一轮裁决见 `batches/adjudication-1.md`（数据归档于 `batches/adjudication-1/adjudications/`，用 `trial_distance.py --adjudication adjudication-1` 复算）；各批一致率的汇总和用真实编码试算的结构距离见 `batches/cross-batch.md`，由 `trial_distance.py` 复算（只是试算，不进入报告正文）；现行码本是 `fields-0.11`，决定记录见 `data/schema/definition-decisions-0.11.md`；全部 52 个配置按 `fields-0.11` 统一重编的复编轮见 `batches/recode-2.md`（范围记录在 `data/rounds/recode-2.json`，编码文件放于 `data/codings/`）；对应的含子维度再裁决见 `batches/adjudication-2.md`（记录放于 `data/adjudications/`）；对照主报告逐条检查字段覆盖并按 `adjudication-2` 复算的解释覆盖表见 `batches/explanatory-coverage.md` |

参考资料列表由来源表与正文引用共同生成，不单独修改。修改后提交正文、生成器和对应 SVG／HTML／JSON 产物。`npm run build` 与 `npm run check` 也已包含本研究报告。

## 证据与检查边界

来源表区分原文取得、浏览工具摘录和仅索引摘要；下载并不等于全文阅读。第三方全文缓存位于已忽略的 `research/pages/quantification/`，不随 Git 分发。普通检查核对记录；本地有缓存时同时核对哈希，但不会悄悄重新抓取最新版。

[validation.json](validation.json) 关联本次 HTML 哈希，记录文件结构、计算示例复算与图示检查范围；单元测试由上面的检查命令另行执行。[六幅 SVG 的视觉记录](diagram-visual-check.json)覆盖独立图示；[在线页面抽查记录](browser-visual-check.json)为旧版页面的历史抽查记录（当前 HTML 版本尚未重做浏览器视觉检查，详见 `validation.json`）。每份记录关联对应文件哈希，具体范围以记录为准。

方法本体与 52 配置架构编码不以运行结果打分，也不生成跨产品总排名；仅在作者授权下补充了第 15.3 节（三壳双模型 126 次公开受控运行），并引用主报告 6.12 节的作者私有题库脱敏汇总（`pilot-2`，外部无法复核）作外部参照，不能外推为全部产品或模型测试。36 个字段仍是候选码本；52 个配置按 `fields-0.11` 的统一双编码（`recode-2`）、含子维度第三方再裁决与跨配置复核（`adjudication-2`）及主报告解释覆盖表均已完成，本报告正文仍仅发布方法、合成算例与局部受控实验，不直接公布工具距离榜。

正文与原创图示 CC BY 4.0，程序代码 MIT，第三方材料（含内嵌 KaTeX 字体与第三方标识）保留原权利；完整范围见 [LICENSE](../../LICENSE)。
