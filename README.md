# AI Harness 调研与选型报告

一份面向中文读者的 AI 工具研究报告：解释 Claude Code、Codex、OpenCode 等工具怎样把大模型变成能执行任务的代理，以及如何按自己的任务选择工具与模型。

**[在线阅读报告 →](https://programmerasahi.github.io/ai-harness-comparison/)**

覆盖 **58 份工具档案、40 个任务场景、71 幅架构与原理图**。内容包括工作原理、上手路线、模型搭配、成本和验收方法，适合从头阅读，也适合按需查阅。

本项目使用 AI 辅助研究、编写与维护。结论依据公开资料、部分核心代码路径、126 次公开受控运行（第 06 章 6.11）及作者私有题库脱敏汇总（第 06 章 6.12，外部无法复核、不构成跨产品排名），未对所有产品或模型组合进行统一实测；型号、价格和维护状态应连同来源日期阅读。研究范围见[方法与证据边界](report/08-方法与参考资料.md)。

## 开始阅读

**只看报告，不需要安装 Python、Node.js 或任何 AI 工具。**

- **在线交互版（推荐）：**[直接打开报告](https://programmerasahi.github.io/ai-harness-comparison/)，无需下载。章节与工具分开成页，支持全站搜索、深浅模式和页内目录跟随。
- **完整单页版：**[一次打开全部内容](https://programmerasahi.github.io/ai-harness-comparison/AI-Harness%E8%B0%83%E7%A0%94%E6%8A%A5%E5%91%8A.html)，适合全文查找和打印整份报告。
- **GitHub 文字版：**从下方章节目录进入，Markdown 正文和图表可直接查看。
- **离线交互版：**打开 [HTML 文件](AI-Harness调研报告.html)，点击文件页的 **Download raw file（下载原始文件）**，再用浏览器打开下载的文件。不要把 GitHub 文件展示页另存为报告。
- **下载整个项目：**仓库首页选择 **Code → Download ZIP**，解压后打开根目录的 `index.html`，可离线使用分页与全站搜索；不要移走 `read/` 和 `site-assets/`。也可打开 `AI-Harness调研报告.html` 阅读完整单页。

分页版顶部点击“搜索全站”（快捷键 `Ctrl+K`，macOS 为 `⌘K`），可搜索全部正文并跳到相关小节；左侧目录只跟随和筛选当前页标题。页尾提供上一页／下一页，工具页顶部可返回所属分类。`Ctrl+F`／`⌘F` 只查当前页面。

顶部按钮切换深浅模式，首次跟随系统，并记住选择。完整单页 HTML 内含全部章节、标识、图示和脚本，可独立保存；侧栏可打印或另存为 PDF。报告外的研究文件需要联网查看仓库或下载完整项目。

## 按需查阅

| 想解决的问题 | 阅读入口 |
|---|---|
| 赶时间，想直接找两三个候选 | [五分钟选型](report/00-五分钟选型.md) |
| Harness、Agent、上下文到底是什么？ | [01 从零理解](report/01-从零理解.md) |
| 有哪些值得了解的工具？ | [02 全景清单与维护状态](report/02-全景清单.md) |
| 终端和开放编程代理怎样选？ | [03A Claude Code、Codex、Pi 等](report/03A-终端与开放编程代理.md) |
| 编辑器、云端开发和托管工作台怎样选？ | [03B Cursor、Zed 与托管工作台](report/03B-编辑器与托管工作台.md) |
| 个人助理、聊天和知识库怎样选？ | [03C Hermes、Chatbox、Open WebUI 等](report/03C-个人助理与知识工作台.md) |
| 工作流、研究框架和旧项目有什么区别？ | [03D 相邻路线与维护观察](report/03D-相邻路线与维护观察.md) |
| 各种架构的收益和代价是什么？ | [04 架构分类与取舍](report/04-架构分类与取舍.md) |
| 我的具体任务适合哪种组合？ | [05 按 40 个细分场景选型](report/05-按场景选择组合.md) |
| 怎样选模型、控制预算、考虑本地部署？ | [06 模型搭配与成本](report/06-模型搭配与成本.md) |
| 怎样试用、迁移并判断任务完成？ | [07 试用迁移与验收](report/07-试用迁移与验收.md) · [评估记录模板](templates/选型评估记录.csv) |
| 结论从哪里来，有哪些未验证项？ | [08 研究方法](report/08-方法与参考资料.md) · [来源索引](report/参考资料索引.md) |

58 份档案包括 49 个核心工具／产品家族、5 个相邻项目和 4 个维护观察条目。档案分两层：作者自己日常使用的 6 个工具是重点档案，按七个部分完整展开，包含总览图、下一层模块图、机制表、上手步骤、试用任务和模型路线；其余是简档，保留定位、总览图、机制表和资料依据。分层只反映维护范围；收录不代表推荐，篇幅不代表成熟度或实测质量。

## 方法研究：怎样量化 Harness 的差异

**[阅读《把 AI Harness 变成可比较的数据》→](https://programmerasahi.github.io/ai-harness-comparison/studies/harness-quantification/)** · [交互式证据矩阵与差异展开](https://programmerasahi.github.io/ai-harness-comparison/studies/harness-quantification/explorer.html) · [Markdown 版](studies/harness-quantification/report.md)

这份独立报告讨论架构特征、Gower 差异度、未知信息、权重、分类与可视化，并深入分析「Harness × 模型」组合怎样评估。包含 **40 个相关项目与研究条目、九组 36 个候选字段、六幅方法图和可复算示例**。

它是一份方法方案（候选码本已在 52 个本地配置上完成统一双编码 `recode-2` 与第三方含子维度再裁决 `adjudication-2` 用于方法验证），尚未给全部工具打分；除主报告 6.11 节与研究第 15.3 节记录的三壳双模型 126 次公开受控运行，以及主报告 6.12 节单列的作者私有题库脱敏汇总（外部无法复核、不构成排名）外，未对全部产品或模型组合做统一实测。[计算示例与维护说明](studies/harness-quantification/README.md)列明了复算方法和研究边界。

## 纠错与参与

发现事实过时、命令不准确或链接失效，请[提交 Issue](https://github.com/ProgrammerAsahi/ai-harness-comparison/issues/new/choose)，提供**章节位置、原文、建议改法和官方来源**。界面问题请附浏览器、窗口宽度和复现步骤；不要上传密钥或含私人信息的截图。

欢迎提交小范围、可核查的改进。正文大多由脚本生成，修改前请看[贡献与构建指南](CONTRIBUTING.md)，避免下次构建覆盖改动。使用 AI 协作时，还应阅读 [AGENTS.md](AGENTS.md)。

## 本地构建

仅修改报告或页面时需要。准备 Git、**Node.js 20+（含 npm）**、**Python 3.10+**。在 macOS／Linux 或 Windows WSL 终端运行：

```bash
git clone https://github.com/ProgrammerAsahi/ai-harness-comparison.git
cd ai-harness-comparison
npm ci --ignore-scripts
npm run build
npm run check
```

成功后，打开根目录的 `index.html` 查看分页版，或 `AI-Harness调研报告.html` 查看完整单页版。依赖安装需要网络，后续构建与常规检查可离线运行；无需模型 API Key，也不会安装或运行报告中研究的工具。

常见问题、编辑入口和可选来源核验见[贡献与构建指南](CONTRIBUTING.md)。研究记录说明见 [research](research/研究材料说明.md)，历史恢复依据见 [HISTORY.md](HISTORY.md)。

## 许可与引用

报告正文与原创图表采用 **CC BY 4.0**，构建和交互代码采用 **MIT**；第三方材料（含工具品牌标识与内嵌 KaTeX 字体）保留其原有权利。具体范围见 [LICENSE](LICENSE)，第三方说明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

引用建议：**ProgrammerAsahi，《AI Harness 调研与选型报告》，仓库链接，所引用的提交 SHA 或标签**。转载或改编正文时请保留署名、许可链接，并说明是否修改。
