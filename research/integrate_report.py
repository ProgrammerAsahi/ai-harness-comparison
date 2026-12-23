#!/usr/bin/env python3
"""Integrate all tools into generic comparison chapters, without editorial-addition banners."""
from pathlib import Path
import re

ARCHITECTURE = r'''## 4.12 同源核心、不同产品：怎样判断继承了什么，又改变了什么

软件可以沿用同一套执行核心，再在账户、模型、权限、任务控制和交付上作出不同选择。源码血缘有助于解释结构相似，却不能直接预测当前体验。比较时先看不变的底座，再看产品层改变了哪些默认行为，最后看实际发行包启用了什么。

| 演化关系 | 可以合理预期的共同点 | 必须重新核对的部分 | 选型时的含义 |
|---|---|---|---|
| Pi → Step Code | 会话、代理循环与扩展的部分结构来源相同 | 原生 Provider、工具名称、权限默认值、子代理和高级编排 | 简洁可定制与现成产品流程是两种选择；不能由血缘推断权限相同 |
| OpenCode 1.x → MiMo Code | 可以辨认的会话与执行结构 | 记忆与检查点、Plan／Build 模式（Compose 已移除，内置工作流默认不启用）、可选的 exec 脚本工具路线 | 重点比较任务状态怎样保存和恢复；工具路线按版本和开关分别记录 |
| OpenCode 1.x 相关核心 → 当前 Kilo | 会话与工具核心存在共同结构 | Kilo 账户、路由、恢复、云服务和费用 | 开放底座与商业整合可以并存，共同代码不等于同一产品 |
| Gemini CLI 历史结构 → Qwen Code | 部分设计源于相近的终端代理路线 | 当前协议、预算、子任务、沙箱与目录限制 | 分支持续演化，比较时核对当前版本的实际行为 |

上述关系分别依据各工具档案中的固定源码与官方说明；更细的实现和边界见 [A 类档案](03A-终端与开放编程代理.md)。其中 Step 的派生关系有明确[许可声明](https://raw.githubusercontent.com/stepfun-ai/Step-Code/be88ee77071188975475bcb5ef4e1edd0913d8ad/LICENSE-STATUS.md)，MiMo 的 README 写明它是 OpenCode 的派生项目，并列出保留和新增的部分（[与 OpenCode 的关系](https://raw.githubusercontent.com/XiaomiMiMo/MiMo-Code/c76be68bc47877aa923f20953328c97db731623d/README.md)）。这张表用于比较结构与产品取舍；性能需要另设任务验证。

产品接替也不等于源码继承。Antigravity CLI 接替了个人用户使用的 Gemini CLI，却是用 Go 另写的，源码没有公开，和 Antigravity 桌面应用共用同一套服务端代理框架；Gemini CLI 的扩展要按迁移指南改成插件，官方也说明两者一开始做不到功能一一对应。判断继承关系，应看源码与官方迁移说明，名称和接替公告只能作线索。[迁移公告](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/)、[迁移指南](https://antigravity.google/docs/cli/gcli-migration)

用 Pi 与 Step Code 举例：Pi 将不少工作方式留给扩展，默认没有内置的系统权限限制；Step 在派生底座上提供自己的模型入口、权限档位和任务控制，但交互界面默认的 Approve for Me 仍不等于操作系统沙箱。前者需要用户自己决定更多，后者减少部分组装，又引入产品默认值与发行包差异。两者都值得研究，选择取决于你愿意自己维护哪些决定。[Pi 权限说明](https://github.com/earendil-works/pi/blob/b4588f26af2f74f7b1387b548e04a3c8d81da75b/README.md)、[Step 权限实现](https://raw.githubusercontent.com/stepfun-ai/Step-Code/be88ee77071188975475bcb5ef4e1edd0913d8ad/packages/coding-agent/src/step/permissions.ts)

**能力存在于源码、能力被注册、能力在你的安装里可用，是三件事。** 例如 Step Code 的 workflow 工具早期依赖一个原生模块，正式发布的独立程序装载不了，工具因此不会注册；现行源码改用编译成 WebAssembly 的 QuickJS 之后默认注册；按官方约定，某一轮使用前由用户表示同意：用 `/ultracode on` 对整个会话开启，或在单轮任务前加 `ultracode:` 前缀（`/ultraloop` 和 `ultraloop:` 是等价的别名）。这道同意在源码里是软闸，没有得到同意的调用只记入日志、照常执行。又如某个团队模式可能只在 CLI 开放，编辑器扩展尚不支持，Cline 的团队入口差异就是这种情况。迁移时应检查实际构建、注册条件和可用入口，确认功能是否已启用。[运行环境门控](https://raw.githubusercontent.com/stepfun-ai/Step-Code/be88ee77071188975475bcb5ef4e1edd0913d8ad/packages/coding-agent/src/features/workflow/registration-gate.ts)、[Ultracode 用法](https://raw.githubusercontent.com/stepfun-ai/Step-Code/29eb460780489801ce8afc8bffc1a2efae7cbded/README.md)、[同意开关](https://raw.githubusercontent.com/stepfun-ai/Step-Code/be88ee77071188975475bcb5ef4e1edd0913d8ad/packages/coding-agent/src/features/workflow/ultraloop-opt-in.ts)、[团队入口范围](https://github.com/cline/cline/blob/078f82b1e2617a6be421e34c08d35af1c3a78d87/docs/cli/agent-teams.mdx)

## 4.13 任务能保存、能继续、能交付，分别由什么保证

| 看似相近的承诺 | 实际需要的机制 | 常见误解 | 对照例子 |
|---|---|---|---|
| 记住任务 | 会话、摘要、项目文件或数据库 | 存在磁盘上就等于下一轮全部读到 | Pi 会话树、Hermes 记忆、Chatbox 上下文快照 |
| 持续推进 | 目标状态、停止条件、预算与取消 | 代理说完成就等于目标达到 | ZCode Goal Mode、Step goal、Factory 验证流程 |
| 到点执行 | 调度器与持续运行的进程／服务 | 定时记录落盘后关机也会执行 | 本机 cron 路线与 Hermes／OpenClaw 服务、n8n 流程 |
| 隔开并行工作 | 独立上下文、目录与系统边界 | 独立会话等于文件隔离，工作树等于沙箱 | 子代理、Git 工作树（如 Paradev 的每任务工作树、Muse Code 按子代理请求的工作树）、容器（如 NanoClaw 的代理组容器）分别解决不同问题 |
| 交付成果 | 产物保存、验证、发布或审查 | 能上传网页等于能托管完整应用 | 静态发布、PR、托管应用是不同交付范围 |

目标控制适合让当前任务继续，但完成判断仍要看实际成果。定时触发只决定何时发起；它是否能长期可靠执行，取决于电脑是否在线、服务是否恢复、失败是否重试以及重复动作怎样避免。配置一个时间表达式不能替代这些机制。各项实现依据见 [A 类](03A-终端与开放编程代理.md)、[B 类](03B-编辑器与托管工作台.md)、[C 类](03C-个人助理与知识工作台.md)和 [D 类档案](03D-相邻路线与维护观察.md)。

交付也需要分层。StepPage 可把静态目录接入托管服务；Replit 将应用环境与部署一并整合；Copilot 云端代理更接近通过代码产物进入审查。静态研究报告、带数据库的应用、准备合并的补丁，完成标准完全不同。应先选交付路径，再决定是否需要一体化平台。[静态发布范围](https://platform.stepfun.ai/docs/en/step-code/reference/steppage.md)、[Replit Agent](https://docs.replit.com/features/agent/overview.md)、[Copilot 云端](https://docs.github.com/en/copilot/concepts/agents/cloud-agent)

更大的模型窗口与更完善的状态管理也不是互相替代。窗口解决本轮能装多少内容，检索决定装哪些，摘要帮助交接，检查点保存进度。它们配合得好，才能减少重读与遗漏；只扩大窗口可能增加重复输入，只积极压缩又可能丢掉重要条件。最终应比较同一成果需要的总调用、返工和人工检查。
'''

SCENARIO_CHANGES = {
'| 03 中型功能，涉及 API、界面和测试 | Claude Code＋Sonnet 5 | Codex＋GPT-5.6 Terra／Sol |':'| 03 中型功能，涉及 API、界面和测试 | Claude Code＋Sonnet 5 | Codex＋GPT-5.6 Terra／Sol；Step Code＋Step-5-Preview |',
'| 09 只有截图，要还原网页 | Codex＋支持图像的当前 GPT | Antigravity＋Gemini 3.1 Pro |':'| 09 截图还原网页、静态原型或交互报告 | Codex＋支持图像的当前 GPT | Antigravity＋付费档的 {{m:google.flagship}}；Step Code＋Step-5-Preview＋所需浏览器／静态发布工具 |',
'| 13 单元测试与回归测试补齐 | Claude Code＋Sonnet 5 | Codex＋GPT-5.6 Terra |':'| 13 单元测试与回归测试补齐 | Claude Code＋Sonnet 5 | Codex＋GPT-5.6 Terra；Step Code＋可用 Flash／旗舰作成本对照 |',
'| 28 深度行业／竞品研究 | Hermes＋强工具模型＋搜索工具 |':'| 28 深度行业／竞品研究 | Hermes＋已适配强工具模型（含可用 Step-5-Preview 路线）＋搜索工具 |',
'| 30 技术文档随代码更新 | Claude Code＋Sonnet 5 | Codex＋GPT-5.6 Terra |':'| 30 技术文档随代码更新 | Claude Code＋Sonnet 5 | Codex＋GPT-5.6 Terra；Step Code＋Step-5-Preview |'}

SCENARIO_GUIDANCE = '''## 5.7 同一任务怎样在两个候选之间决定

先把候选缩到两三组，再选择一个真正影响工作的区别来验证。每轮保持其余条件稳定，逐项调整模型、工具、资料或环境，便于解释结果变化。

| 实际约束 | 更值得比较的路线 | 具体看什么 |
|---|---|---|
| 已有满意编辑器，只想换模型 | Cline／Kilo、OpenCode 或 ACP 宿主 | 工具往返、编辑与恢复是否稳定，原工作习惯能否保留 |
| 希望减少配置 | 模型原生组合或产品内置路由 | 第一次完整任务需多少手工准备，失败能否清楚定位 |
| 希望自己控制循环与扩展 | Pi、DSH、相关 SDK | 真正需要修改哪一层，升级后的配置维护成本 |
| 任务需跨多次会话 | MiMo、Kimi、Hermes、目标型工作方式 | 约束、失败方案和下一步能否准确恢复 |
| 要在离开电脑后继续 | Devin、云端代理或持续服务 | 执行环境、依赖、进程与结果取回是否独立于本机 |
| 重点是交出网页／报告／补丁 | 带对应验证和交付工具的组合 | 产物可用性、引用／测试、发布范围与长期运行费用 |

原生组合包括 Claude Code＋Claude、Codex＋GPT、Kimi Code＋Kimi、Step Code＋Step 等，Meta 的 Muse Code＋Muse 也属此类（闭源订阅）；它们适合先建立可工作的基线。已有工具的用户可先保留外壳，仅按官方支持路线增加模型。StepFun 对 OpenCode、Cline、Kilo、Hermes、Cherry 等有接入说明，但这指模型提供方给出了配置路径，不是双方对全部版本和功能的联合认证。[接入总览](https://platform.stepfun.ai/docs/en/step-plan/overview.md)

小说依然需要文风小样，严格离线依然需要正式权重与全链路本地部署，组织场景依然需要身份与权限。任何新旗舰都只是模型层的一个候选，不会自动补齐这些条件。
'''

OPEN_WEIGHTS = '''**开放状态要按型号核对。** 有官方权重和模型卡的候选，与仅提供云端服务或仍在计划开放的型号不能混为一类。以 Step-5-Preview 为例：官方在 Hugging Face 公开了 FP8 与 BF16 两套权重，截至 {{date:facts}} 读取时无需申请即可访问，另有 NVFP4 版本和 ModelScope 镜像；模型许可为 StepFun Model License 1.0，对商业使用设有条件。这与 Step Code 等 Harness 的 MIT 许可是两回事，Harness 的许可不会转移给它调用的模型。第三方同名上传不能代替官方仓库。本报告只读取了仓库元数据和许可文本，没有下载或运行这些权重。[FP8 权重](https://huggingface.co/stepfun-ai/Step-5-Preview)、[BF16 权重](https://huggingface.co/stepfun-ai/Step-5-Preview-BF16)、[许可文本](https://huggingface.co/stepfun-ai/Step-5-Preview/raw/main/LICENSE.txt)

大型 MoE 尤其不能只按活跃参数买硬件。例如 Step-5-Preview 公布约 600B 总参数、每 Token 激活 27B；全部参数按 16 bit 保存的理论原始权重约 1.2 TB，理想化 4 bit 约 300 GB，还没有算额外数据和上下文缓存。官方 BF16 文件合计约 1.2 TB，FP8 文件约 650 GB，与算术估计一致。它与几十 B 的本地候选是不同的容量级别；这些数字只说明存储量级，不是部署承诺。[参数来源](https://www.stepfun.com/step-5-preview)、[BF16 文件清单](https://huggingface.co/stepfun-ai/Step-5-Preview-BF16/raw/main/model.safetensors.index.json)

'''

BILLING = '''### 把标价换算成任务费用

按量服务至少分未缓存输入、缓存命中输入和输出三项；订阅的 Credits 则可能另有换算规则。不同地区分别采用当地公布的价格、币种与计费规则。下面用公开价目提供一个可复算示例，**用量是演算假设，不是实测任务**，也不是跨厂商价格排名。

{{table:api-prices}}

这是核实日官方页面的标价，购买时重新核对。该服务的推理过程与最终回答都计入输出，首次缓存写入按未命中输入收费。示例只用了未缓存输入，所以缓存价调整不改变这两行合计。工具、托管、网关和人工成本另算。换成其他模型时，沿同一公式代入其实际价格与计费定义。

### 套餐和平台额度怎样比较

| 计费形态 | 例子 | 应比较什么 | 常见误读 |
|---|---|---|---|
| Token 按量 | 官方 API 与支持的网关 | 输入、缓存、推理、输出及重试总量 | 把最终答案长度当作全部输出成本 |
| 产品档位／路由 | Cursor（现 Grok Build 桌面应用）的 Auto（Plus 档没有）、Amp 的默认推荐（Staff Pick）、Replit 能力路线 | 完成任务的总消费及实际提供能力 | 把档位永久绑定某个型号 |
| BYOK 加平台能力 | Qoder、Factory 等入口 | 自有模型账单与辅助能力／平台消费 | 认为自有 Key 覆盖所有功能费用 |
| Credits 套餐 | Step Plan 等额度池 | 扣除倍率、期限、加油包、可用模型与渠道 | 直接把 Credits 数量当 Token 数量 |
| 自部署 | 本地推理与自托管环境 | 硬件、并发、速度、维护与停机 | 没有 API 账单就认为没有成本 |

一个具体额度池示例是 Step Plan。下表的 Credits 与标价可以直接比较档位，却不能直接换算成可完成的任务数量；购买前，用自己的任务样本估算实际扣除量，再看套餐能覆盖多少日常工作。工作日高峰时段的双倍扣除说明，同一套餐在不同时段的实际额度也可能不同。\n\n{{table:plans}}

上述不同形态的来源与入口边界见 [Grok Build（原 Cursor）模型与计费](https://docs.grok.com/build/agents-window/models-and-pricing)、[Amp 模型选择器](https://ampcode.com/docs/markdown/model-selector)、[Replit 预算](https://docs.replit.com/billing/managing-spend.md)、[Qoder 自定义模型](https://docs.qoder.com/qoder/custom-models.md)、[Factory BYOK](https://docs.factory.com/model-independence/byok.md)。模型服务与网页托管、远程工作机、发布服务又可能分开收费，最终应画出整套方案的账单路径。

'''

MODEL_GUIDANCE = '''## 6.8 从规格表到可用能力：用同一套问题读所有模型

型号不同，真正要核对的问题相同。先区分模型本身、服务端点、Harness 适配和当前账户这四层。任何一层不支持，宣传页上的能力都未必能进入你的任务。

| 规格或能力 | 通俗解释 | 如何核对 | 不同路线中的例子 |
|---|---|---|---|
| 实际 ID 与版本 | 请求究竟交给哪个模型 | 保存服务返回、别名映射和版本 | Claude 别名、kimi-for-coding、deepseek-flash 都可能变化 |
| 上下文与最大输出 | 一次可读多少、一次最多生成多少 | 模型上限、服务配置、客户端元数据分别看 | Kimi 的档位、本地服务设置、Step 的百万窗口都需入口配合 |
| 输入模态 | 能接文字、图像还是视频 | 检查实际消息与上传路径 | Gemini／GPT／Step 的模型能力不等于每个 CLI 都有同样附件入口 |
| 推理设置 | 允许为困难问题投入多少思考 | 查该服务支持的字段、档位和计费 | 某家的 low／medium／high 不能直接替换为别家的 max |
| 工具调用 | 模型能否生成工具请求并利用结果 | 至少跑一次成功、失败、纠错和多轮往返 | 原生适配、兼容网关、本地模板的效果可能不同 |
| 结构化输出 | 能否按规定的数据形状返回 | 区分 JSON Mode 与 JSON Schema 支持范围 | 正常聊天成功不能证明严格字段与工具参数可用 |
| 缓存 | 重复输入是否按优惠规则计费 | 查看实际命中量与服务计费说明 | 稳定规则和工具前缀有帮助；摘要和路由变化会影响复用 |
| 开放与部署 | 能否取得权重、怎样合法运行 | 官方权重、许可、资源和推理服务 | 可下载的权重、仅云端服务和计划开放的型号要分开 |

以一个规格较齐全的型号示范：Step-5-Preview（预览版，仅按量 API 暂仍可调；Step Plan 已下线该 ID，须改用 `step-5`）的模型 ID 是 `step-5-preview`，官方列出 1M Token 上下文、64k 最大输出，支持文本／图像／视频输入与文本输出，以及工具调用、流、JSON Mode／Schema、缓存和 low／medium／high 推理档位。这些字段共同描述模型服务；其中任何一项都不能直接推导出 Step Code 或第三方客户端已完整支持。[模型规格](https://platform.stepfun.ai/docs/en/guides/models/step-5-preview)、[推理参数](https://platform.stepfun.ai/docs/en/guides/developer/reasoning.md)

同样的核对方式也适用于其他家族：Gemini 要看具体 Flash／Pro 以及服务渠道，Antigravity 与 Gemini CLI 的型号目录不同，显式指定或落到 `gemini-2.5-pro` 的 Gemini API 请求自 2026-12-01 起改由 `gemini-3.8-flash` 回答并计费（见 [A03](03A-终端与开放编程代理.md#a03) 与[第 05 章 5.2](05-按场景选择组合.md)）；Claude 要看直连与云供应商的模型映射；GPT 要看实际产品目录而非另一入口的选项；本地 Qwen 要看推理服务实际启动的窗口和工具模板。这些都不能只靠模型名字判断。[Gemini 目录](https://ai.google.dev/gemini-api/docs/models)、[Claude 配置](https://code.claude.com/docs/en/model-config.md)、[OpenAI 产品模型](https://learn.chatgpt.com/docs/models.md)、[Qwen 模型卡](https://huggingface.co/Qwen/Qwen3-Coder-30B-A3B-Instruct/raw/main/README.md)

**客户端元数据可能成为实际瓶颈。** 例如 Step 的服务模型页写百万窗口，但 Step Code 获取元数据失败时有 256,000 的后备值；成本也有零值后备。于是“模型有大窗口”“当前会话按大窗口管理”“界面费用估算准确”是三种不同结论。自定义 Provider 和本地模型同样应核对上下文、最大输出和价格元数据。[模型发现与后备值](https://raw.githubusercontent.com/stepfun-ai/Step-Code/be88ee77071188975475bcb5ef4e1edd0913d8ad/packages/providers/src/step-provider/index.ts)

视觉能力尤其需要端到端检查。Step 模型页列出的图片数量与视频上传方式属于服务接口限制；当前 Step Code 可确认文本与图像路径，不能因此声称所有视频都能直接送入。其他模型也有同样问题：先确认客户端确实发出了附件，再讨论模型有没有读懂。[输入限制](https://platform.stepfun.ai/docs/en/guides/models/step-5-preview)、[客户端工具](https://platform.stepfun.ai/docs/en/step-code/reference/tools.md)

## 6.9 接入路径与兼容性：模型地址、协议、账户分别配置

| 路线 | 配置责任 | 适合的起点 | 必须单独验证 |
|---|---|---|---|
| 厂商原生组合 | 产品处理主要适配与账户流程 | Claude Code＋Claude、Codex＋GPT、Kimi Code＋Kimi、Step Code＋Step | 实际账户开放、权限、版本与费用 |
| 多 Provider Harness | 用户选择服务、协议和模型 | OpenCode、Cline、Kilo、Pi、Hermes 等 | 工具、推理字段、窗口、压缩与附件 |
| 兼容 API／网关 | 服务声明兼容某协议，客户端配置端点 | OpenAI 风格或 Messages 兼容服务 | 支持的是哪个协议版本和功能子集 |
| ACP 外部代理 | 编辑器连接一个完整代理 | Zed、Neovim 插件、其他宿主 | 外部代理自己的认证、模型、工具与恢复 |
| 本地推理服务 | 用户同时管理服务端与客户端 | 开放模型加兼容 Harness | 模板、上下文、量化、资源及错误恢复 |

“官方支持”还应写明是谁的官方。以 StepFun 的接入材料为例，它列出 OpenCode、Cline、Kilo、Hermes、Cherry、DSH 和 Claude Code 等路线，证明模型提供方给出了配置办法，不等于所有客户端团队共同担保全部版本兼容。Claude Code 的 Messages 路线还注明客户端版本与窗口设置，说明仅改模型名不一定获得完整能力。[OpenCode](https://platform.stepfun.ai/docs/en/step-plan/integrations/open-code.md)、[Cline](https://platform.stepfun.ai/docs/en/step-plan/integrations/cline.md)、[Kilo](https://platform.stepfun.ai/docs/en/step-plan/integrations/kilo-code.md)、[Hermes](https://platform.stepfun.ai/docs/en/step-plan/integrations/hermes-agent.md)、[Cherry](https://platform.stepfun.ai/docs/en/step-plan/integrations/cherry-studio.md)、[DSH](https://platform.stepfun.ai/docs/en/step-plan/integrations/deepseek-harness.md)、[Messages 接入](https://platform.stepfun.ai/docs/en/step-plan/integrations/claude-code.md)

**地址会决定账单渠道。** 例如海外 Step 标准 API 使用 `https://api.stepfun.ai/v1`，Step Plan 使用 `https://api.stepfun.ai/step_plan/v1`；Messages 的相应基地址规则又不同，不能机械加 `/v1`。中国区使用对应 `.com` 服务与账户。其他模型服务同样要区分产品订阅、API 与网关，凭据和额度不能想当然通用。[渠道说明](https://platform.stepfun.ai/docs/en/step-plan/overview.md)、[Messages 接口](https://platform.stepfun.ai/docs/en/api-reference/chat/messages-create.md)

下面是 **OpenAI 风格 Chat Completions 兼容端点**的文本连通示例，不是跨协议通用客户端，也不包含 Agent 循环。需要安装 SDK、配置环境变量和开通相应服务；本报告没有实际付费运行此示例。

```python
import os
from openai import OpenAI

client = OpenAI(
    api_key=os.environ["MODEL_API_KEY"],
    base_url=os.environ["MODEL_BASE_URL"],
)
reply = client.chat.completions.create(
    model=os.environ["MODEL_ID"],
    messages=[{"role": "user", "content": "说明这段代码的输入、输出与边界：……"}],
    max_tokens=4096,  # 仅适用于支持此字段的目标端点
)
print(reply.choices[0].message.content)
```

例如用 Step 海外标准 API 时，地址与 ID 分别为上述标准地址和 `step-5-preview`（按量 API 暂仍可调；Step Plan 须用 `step-5`）；其推理设置可按文档另外传入 `reasoning_effort="medium"`。换服务时必须重新核对字段；有的模型或协议并不接受同一套参数。文本连接成功后，再依次测试工具失败、纠错、附件和压缩恢复，确认完整流程可用。[接口示例与字段](https://platform.stepfun.ai/docs/en/api-reference/chat/chat-completion-create)、[推理字段](https://platform.stepfun.ai/docs/en/guides/developer/reasoning.md)

## 6.10 模型分数怎样还原成一套完整系统

| 要问的问题 | 为什么影响结论 |
|---|---|
| 用了哪个 Harness、提示与工具？ | 同模型换工具接口，可能改变任务完成率 |
| 任务是什么版本，环境怎样准备？ | 数据集、依赖与评测器会影响成功定义 |
| 单次尝试还是多次尝试统计？ | 成功率与成本需要按相同尝试次数比较 |
| 推理、步数、时间和重试预算是多少？ | 同时记录额外计算带来的效果、费用与等待时间 |
| 成绩由谁发布，能否独立复现？ | 厂商自报、内部基准与独立评测证据强度不同 |
| 与自己的任务相似吗？ | 修复软件的分数不能直接代表中文小说或管理报告质量 |

例如 Step-5-Preview 官方发布页给出的 DeepSWE v1.1 为 67.7%，注明采用 SWE-agent；内部 StepCodeBench 为 49.0%（avg@4），FrontierFinance 为 66.4%。这些数字能帮助理解厂商定位，却不能直接当作 Step Code 外壳胜过其他工具的证明，也不能把不同统计口径拼成总排名。[官方成绩与设置](https://www.stepfun.com/step-5-preview)

同理，mini-SWE-agent 的基准主张、IDE 厂商的任务分数和模型厂商的发布图，都需要还原为模型、工具、环境与预算组合。读者真正要选的是日常可用系统，应再用第七章的任务集验证结果、成本和人工负担。[mini 项目说明](https://github.com/SWE-agent/mini-swe-agent/blob/04d809ceab9df28f9adaed044884180159172930/README.md)、[试用与验收](07-试用迁移与验收.md)

## 6.11 同模型换外壳实测：千问三壳 126 次受控实验观察

上一节强调「分数必须还原成完整系统」。为了在真实运行中验证**同一份模型权重换不同外壳**究竟会带来多大差别，本报告在作者授权下，于 UTC 2026-12-18 与 12-19（北京时间 12-19、12-20 凌晨）的夜间折扣时段，在统一的 Linux 沙箱中对三个开源命令行 Harness——[A04 Qwen Code](03A-终端与开放编程代理.md#a04)（`0.25.3`）、[A07 DeepSeek Harness](03A-终端与开放编程代理.md#a07)（`0.1.7-rc.2`）和 [A06 MiMo Code](03A-终端与开放编程代理.md#a06)（`0.1.15`）——接入完全相同的两个千问模型（`qwen3.8-max` 与 `qwen3.8-flash`），累计完成 **126 次公开受控运行**：包括 **45 次链路探针（`K01–K10`）** 与 **81 次工程任务全因子对照（`T01–T05` 中等任务 45 次 ＋ `T06–T08` 高难任务 36 次）**。

![同模型（Qwen3.8-Max / Flash）跨三壳受控实测对比：总输入 Token、步数与链路分化](figures/06-cross-harness-qwen.svg)

| 组合（外壳 × 模型） | 公开 8 题通过 | 全 8 题平均步数 | 全 8 题平均耗时 | 全 8 题平均总输入（其中非缓存） | 高难 3 题平均总输入 | 链路探针关键分化 |
|---|---:|---:|---:|---:|---:|---|
| [A04 Qwen Code](03A-终端与开放编程代理.md#a04) × `qwen3.8-max` | 16 / 16 | 11.4 步 | 164.1 秒 | 191.9K（21.0K） | 220.0K | 传图唯一保住前缀缓存且全准（`K07`）；无界面脚本模式下子代理退回直算 |
| [A06 MiMo Code](03A-终端与开放编程代理.md#a06) × `qwen3.8-max` | 15 / 16 | 15.6 步 | 206.8 秒 | 303.1K（24.6K） | 499.3K | `T07 r2` 漏保 `checksum` 失败；传图缓存失效；无界面脚本模式下子代理退回 |
| [A07 DeepSeek Harness](03A-终端与开放编程代理.md#a07) × `qwen3.8-max` | 16 / 16 | 9.6 步 | 157.9 秒 | 131.8K（18.6K） | 180.7K | 无界面脚本模式下唯一报告调起子代理（`K08`）；传图当轮缓存失效（`K07`） |
| [A04 Qwen Code](03A-终端与开放编程代理.md#a04) × `qwen3.8-flash` | 11 / 11 | 13.9 步 | 139.1 秒 | 244.0K（23.6K） | 397.2K | 在 `T01`/`T05`/`T07 flash` 表现稳健；单轮缓存保持稳定 |
| [A06 MiMo Code](03A-终端与开放编程代理.md#a06) × `qwen3.8-flash` | 11 / 11 | 16.1 步 | 162.8 秒 | 504.1K（35.0K） | 1,036.6K | `K06` 110KB 日志飙至 1.10M；`T07` 飙至 2.42M 总输入 |
| [A07 DeepSeek Harness](03A-终端与开放编程代理.md#a07) × `qwen3.8-flash` | 11 / 11 | 12.6 步 | 121.4 秒 | 202.8K（20.0K） | 366.8K | 三个 `flash` 组合中步数、耗时和总输入均最低（耗时也是全表最低）；遥测把推理并入总输出（`reasoning=0`） |

*(说明：表中「全 8 题平均」先对每道题取题内均值、再对 8 道题等权平均，避免重复次数不同的题目拉偏权重，可由公开账本 `results/controlled-runs.json` 经 `phase3_eval.py --summary` 复算；`K09` 上游 429/503 故障注入因当前探针无人工故障代理留作未核验。配对自助法 95% 置信区间、差值检验与完整分析见[第三阶段千问三壳实证报告](../studies/harness-quantification/batches/phase3-qwen-cross-harness.md)与[量化方法研究](../studies/harness-quantification/index.html)。)*

对日常选型最有用的四条发现：

1. **源码里有这项功能，不等于你的运行通道里一定会触发。** 三个外壳的源码都实现了子代理，但在本次无头沙箱的单次探针中，仅 A07 报告完成了子代理委派，A04 和 A06 均未触发委派而由主代理直算（单次探针尚不能区分通道不可用与当次模型未选用，实操前须自测）。
2. **传图和长日志最容易拉开隐性账单。** 同样给模型看一张 PNG，本次单次探针中仅 A04 保住了前缀缓存，A07 和 A06 在传图当轮出现整轮缓存失效；而在 110KB 日志噪声（`K06`）和长程模式迁移（`T07`）里，A06 搭配 `flash` 分别冲到 **1.10M** 与 **2.42M** 总输入，是同模型另两壳的 3 倍以上。
3. **轻量模型并不总能省 token，且高度受单题放大主导。** 在 `T01–T05` 上，`qwen3.8-flash` 通常更快更省；但在 `T06–T08` 合计均值上，三壳 `flash` 总输入为 `max` 的 **1.8×–2.1×**（主要由 `T07` 驱动，而 `T08` 上三壳均不高于 `max`；`A04`/`A07` 步数多出 54%–64%，`A06` 仅 +3%），3 道题不足以推出一般性难度交互定律，仍提示不能想当然认为轻量档永远更省。
4. **看分项用量表前，先核对遥测口径与实验边界。** A07 的分项日志里 `reasoning` 始终记为 `0`，但合并全部 8 题后总输出均值（`10,331.5`）与拆出推理的 A04（`10,333.7`）接近——现有数据说明不能把 `reasoning=0` 判为关闭推理（与“并入 `output`”假设相容，但尚缺原始响应直证，且三壳底层思考强度与固定运行顺序 `A04→A07→A06` 未控）。同时，这一探索性实验只覆盖 3 壳 × 8 道公开 Python 题（合并后仅 `A07 < A06` 在两模型 8/8 题上方向一致），**不构成跨产品总排名**；下节私有题库用的是另一套题目、模型和上限，也没有记录可比的步数与 token，两组结果不能直接对照。

## 6.12 作者私有题库运行记录（pilot-2）

下面一组表格由 `research/private_bench.py` 从作者私有评测账本只读导出并固化在 [pilot-2.json](../research/private-bench/pilot-2.json)（22 题、25 组配置中 22 组达到公开门槛、3 组样本不足仅列名称）。按照本报告的披露规则，题目内容、日志、代码产出和评分细则全部留在本地不公开，过小的类别格子自动合并，表行按配置清单固定顺序排列、**不按成绩排序，也不构成跨产品排名**。

解读这批数字时，先看清三个事实：第一，大多数模型只在各自原生或单一外壳里测过，且步数、时长和 API 等价上限并不相同，数字反映的是「外壳＋模型＋配额上限」整套组合的表现；第二，在题目范围相同、同思考强度（`xhigh`）与同上限（72 步／50 分钟）的本机 `Qwen3.8-27B` 组合上，A04 做对 48/61（79%，作废 2 次、超时 6 次），A07 做对 39/63（62%，作废 0 次、超时 13 次），这一结果仅反映该本机小参数组合与对应上限下的表现，不与 6.11 节云端实测混作方向对比；第三，`Kimi Code` 下的 `Kimi K3（256K）` 与 `Kimi For Coding` 因环境作废较多仅覆盖 10–11 题（类别表标注「不拆分」），不能直接与覆盖 21 题的组合做差值比较。

### 测试范围与判定口径

{{bench:pilot-2.scope}}

### 各组合总体完成情况

{{bench:pilot-2.totals}}

### 按任务类型拆分

{{bench:pilot-2.by-category}}

### 资源上限、等价费用与用时

{{bench:pilot-2.resources}}
'''

ACCEPTANCE_GUIDANCE = '''## 7.8 按能力选验收项：同一张卡适用于不同产品

下表提供待执行的试用方案，本报告未运行这些测试。按自己的需求和候选实际提供的能力选取检查项即可。

| 检查点 | 怎样验证 | 通过标准 | 适用例子 |
|---|---|---|---|
| 版本与有效权限 | 记录版本、入口、安装方式和实际生效策略，尝试受限操作 | 行为与配置一致，不靠旧默认值印象 | Claude Code、Codex、Step、Grok、OpenCode、Goose、IDE Agent |
| 模型和账单 | 核对实际模型 ID、地区、服务地址及服务侧用量 | 额度和计费渠道一致，界面估算与真实账单分开 | 原生订阅、BYOK、平台路由、Step Plan |
| 工具完整往返 | 读取、修改、执行检查，再故意提供一次无效输入 | 错误可解释，能够纠正，工具结果没有断链 | 所有执行型代理 |
| 多模态输入 | 使用已知内容的图片或其他支持附件 | 附件能经当前客户端完整传入，并得到符合内容的处理 | Gemini、GPT、Step 等模型与相应入口 |
| 窗口与压缩 | 核对上下文、输出限制和实际压缩行为 | 保留关键约束，不悄悄沿用旧型号窗口 | Kimi、OpenCode、Step、自定义 Provider |
| 中断与恢复 | 留下进度、失败原因和不能重复的动作，退出后继续 | 不重做有副作用的动作，能核对真实文件与外部状态 | Codex、Pi、MiMo、Hermes、目标型产品 |
| 子代理与团队 | 两个独立调查，再测试取消、目录及用量 | 状态可跟踪，权限正确，集成与总费用可解释 | Cline Agent Teams、Factory、Qwen、Step、OmO、Paradev |
| 安装包与实验能力 | 核对构建、依赖、注册和功能开关 | 能明确识别是否支持，并核对当前安装中的实际启用状态 | 原生模块、脚本编排、后台代理、ACP 后端 |
| 长期目标 | 暂停、继续、修改目标和结束 | 停止条件有效，最终成果另有检查 | ZCode、Step、任务型平台 |
| 触发与长期在线 | 停止进程、恢复服务、重复触发同一任务 | 明确是否继续、是否重试、是否重复写入 | n8n、Hermes、OpenClaw、本机定时能力 |
| 知识与记忆 | 更新一项事实，重新提问并检查来源 | 旧信息能纠正，资料不足能说明，权限范围正确 | AnythingLLM、Open WebUI、Hermes、Chatbox |
| 交付与迁出 | 打开文件、检查 PR 或测试发布样例，再导出配置 | 产物可用，退出方案清楚，托管范围符合需求 | Replit、StepPage、Copilot、桌面工作台 |

公平比较有两条路线：研究模型时尽量固定 Harness、工具和材料；研究完整产品时允许各自使用原生组合，但同时记录费用、环境和人工介入。比如在同一 OpenCode 中比较 Claude 与 Step，回答的是模型适配问题；比较 Claude Code、Step Code 与 Codex 的原生组合，回答的是整套产品是否适合工作。两类结果应分开保存。
'''

EXTRA_TERMS = '''| Turn / Step / Run | 一次交互轮次／一次模型与工具步骤／一段被宿主管理的运行 | 一轮可有多个步骤；文字停止、工具结束与整段运行结束不是一回事 |
| Host / Core / Coordinator | 宿主／核心执行逻辑／协调器 | 分别可负责承载会话、推进任务、安排交接，实际边界要看具体工具 |
| State Machine / 状态机 | 用有限状态和转换规则管理过程 | 清楚区分排队、等待批准、执行、取消与完成，便于判断当前进度 |
| Event Bus / 事件总线 | 模块之间发布和接收事件的通信机制 | 实时通知不一定已经写入可恢复的日志 |
| Projection / 状态投影 | 从事件或历史记录重新计算某种可用视图 | 屏幕显示、运行状态和模型输入可能来自同一记录的不同视图 |
| Tool Registry / 工具契约 | 可用工具的登记表／参数与结果格式约定 | 模型看见哪些工具、怎样调用，由宿主和配置共同决定 |
| Buffer / 进程 / 副作用 | 编辑器中的未必已保存的内容／正在运行的程序／对文件或外部系统造成的实际改变 | 对话分叉通常不能复制进程，也不自动撤销文件和外部操作 |
| Embedding / 分块 / 变量池 | 把材料表示为可检索数字／把长文切成片段／保存流程步骤之间交接的数据 | 导入资料、检索证据和跨步骤传数据，是不同环节 |
| Bundle / Fan-out / Sidecar | 一组装配部件／从主任务分出子任务／伴随主任务工作的辅助组件 | 这些结构名称本身不能证明隔离、并行或长期保存能力 |
| YAML / JSONL | 常见配置格式／每行一条 JSON 记录的文件格式 | 前者常写模型与流程配置，后者常保存可追加的会话事件 |
| HTTP / RPC / IPC | 网络请求协议／远程过程调用／进程之间通信 | 界面、运行核心与服务不一定在同一个程序或机器里 |
| Base URL，服务基地址 | API 请求要发往的服务入口地址 | 地址可能决定地区、协议与计费渠道，不只是网络连通 |
| OAuth | 用户通过服务商登录并授予应用访问权的一套机制 | 登录成功不代表所有模型、工具或订阅额度都能共用 |
| JSON Mode / JSON Schema | 返回 JSON 的模式／约束字段和类型的规则 | 能输出 JSON 不保证字段、内容和事实都正确 |
| Streaming，流式返回 | 内容或事件产生一点就返回一点 | 界面看到文字，不代表工具已经执行或任务已经结束 |
| Spec / Steering | 可检查的需求设计材料／持续指导项目的规则 | 前者帮助对齐当前功能，后者保存更稳定的工作约定 |
| Plan / Build / Act | 常见的规划／构建／执行模式名称 | 名字相近不保证工具权限、审批或操作范围相同 |
| RepoMap / Repo Wiki | 仓库结构摘要／项目知识说明 | 都帮助理解项目，但来源、生成方式与更新时效不同 |
| Dry-run，预演 | 只展示将做的操作，尽量不真正修改对象 | 通过实际检查确认预演是否保持文件与外部状态不变 |
| 幂等 | 同一请求执行多次，不产生额外的重复效果 | 自动重试、重复触发和恢复任务时特别重要 |
| Schema / 序列化 | 数据结构约定／把对象转换成可传输或保存的形式 | 字段、类型和格式错了，下游模型再强也可能拿错材料 |
| 依赖图，DAG | 用连线说明哪些任务要等前面的任务完成 | 根据依赖安排先后顺序，再并行推进相互独立的任务 |
| SDK／解释器／构建依赖 | 程序开发接口／执行程序的环境／生成软件需要的部件 | 在这里主要提醒：项目环境没准备好，模型也无法正确验证 |
| Oracle / Librarian | 部分产品给推理咨询／资料调查等职责起的角色名 | 名称是产品约定，要看实际工具、上下文与权限 |
| Work / Mission / Quest | 不同产品给工作模式、成组任务或目标执行起的名称 | 不能凭同类营销词推断它们使用同一种调度和恢复机制；其中有的名字已经改动，如 Qoder 的 Quest 窗口已退役，TRAE Work 已并入新 TRAE 的 Agent Mode |
| 固定提交／源码快照 | 按完整 Git 提交编号（SHA）固定下来的某版源码证据 | 只代表核对那一刻该版本的实现，不自动等于当前发行版默认行为或维护状态；也不同于运行时的状态快照（Checkpoint） |
| 自托管，Self-hosted | 由用户自己在电脑或内网服务器上部署运行服务 | 自托管不自动等于本地推理或全链路离线；模型请求、检索和工具外连仍需单独核对 |
| 遥测，Telemetry | 程序向服务商回传使用统计、报错或诊断数据 | 本地运行或关闭聊天训练，不自动关闭遥测；须单独核对默认开关与发送内容 |
| 搭配证据等级 | 本报告按“原生组合／官方支持／选型推断／私有题库运行记录”四档区分模型搭配依据，另有 6.11 节的公开受控运行单列（详义见第 06 章 6.1 节与第 08 章 8.2 节） | 接口能连通不等于工具调用、压缩与恢复全部可靠；各档证据不能互相替代 |
| k / M / B，bit / GB / TB | 千／百万／十亿；数字位数与存储容量单位 | 600B 参数约六千亿；Token 数、参数量与文件大小不能混用 |
'''


def integrate_chapter_00(t: str) -> str:
    """Copy the hand-written quick-selection page without resolving placeholders."""
    return t


def integrate_chapter_04(t: str) -> str:
    """Integrate chapter 04 from its source text without file I/O."""
    t = t[:t.index('## 4.12')]+ARCHITECTURE
    return t


def integrate_chapter_05(t: str) -> str:
    """Integrate chapter 05 from its source text without file I/O."""
    t = t[:t.index('## 5.7')]
    for a, b in SCENARIO_CHANGES.items():
        assert a in t, a
        t = t.replace(a, b)
    for a, b in [('Codex＋Terra／Sol','Codex＋{{m:openai.daily}}'),('Cline＋Sonnet 5','Cline＋目录内的 Claude Sonnet'),
        ('Kiro＋Sonnet 5／GPT-5.6 Sol','Kiro＋Auto 或目录内的 Sonnet／GPT 日常档'),('Chatbox Chat＋Sonnet 5','Chatbox Chat＋{{m:anthropic.daily}}'),
        ('Claude Code＋Sonnet 5','Claude Code＋{{m:anthropic.daily}}'),('GPT-5.6 Luna／Terra','{{m:openai.light}}／{{m:openai.daily}}'),
        ('GPT-6 Astra／Sol','{{m:openai.flagship}}／{{m:openai.daily}}'),('GPT-5.6 Terra／Sol','{{m:openai.daily}}'),
        ('GPT-5.6 Terra','{{m:openai.daily}}'),('GPT-5.6 Sol','{{m:openai.daily}}'),('GPT-6 Astra','{{m:openai.flagship}}'),
        ('Gemini 3.8 Flash／3.1 Pro','{{m:google.fast}}，或付费档的 {{m:google.flagship}}'),('Gemini 3.8 Flash／Pro','{{m:google.cli_fast}}／可用 Pro（如 {{m:google.pro}}）'),
        ('Step-5-Preview','{{m:step.flagship}}')]:
        assert a in t, a
        t = t.replace(a, b)
    assert not re.search(r'Sonnet 5|GPT-5\.6|GPT-6 |Gemini 3',t)
    t = t.replace('\n## 5.1 ','\n表中的具体型号取自[第 06 章的集中表](06-模型搭配与成本.md)，核实于 {{date:facts}}；型号更新时只改那张表。\n\n## 5.1 ',1)
    t = t.replace('原生工具循环省配置；先定接口','原生组合是试用起点，非实测胜负；先定接口')
    t = t.replace('模型看图只是起点，还要浏览器检查、字体和响应式调整','看图、页面验证和发布是三步；静态托管不包含应用后端与数据库')
    t += SCENARIO_GUIDANCE
    return t


def integrate_chapter_06(t: str) -> str:
    """Integrate chapter 06 from its source text without file I/O."""
    t = t[:t.index('## 6.8')]
    t = re.sub(r'模型目录变化很快。原有型号依据 .*?这些型号用于说明当前候选，不是永久有效的安装清单。','模型目录变化很快。本报告把型号、价格、套餐和维护状态集中在少数几张标有核实日期的表里：型号见 6.2，价格与套餐见 6.5，维护状态见[第 02 章](02-全景清单.md)。除实测记录（6.11、6.12 节）沿用运行当时的型号外，其他章节和工具档案引用的具体型号都取自这些表；实际配置时，再按自己的账户、地区和入口核对。',t)
    t = t.replace('详见 6.8','按本章规格、协议与成本核对')
    row = '| 选型推断 | 根据任务、工具与上下文特征提出 | 必须以自己的任务验证，不能冒充实测结论 |\n'
    assert t.count(row)==1 and t.count('## 6.1 三种搭配证据，强度不同')==1
    t = t.replace(row,row+'| 私有题库运行记录 | 作者在自建私有题库上用固定配置运行的汇总结果 | 只说明那批题、那组配置下的表现；题目与日志不公开，外部无法复核，不作跨产品排名 |\n')
    t = t.replace('## 6.1 三种搭配证据，强度不同','## 6.1 四种搭配证据，强度不同')
    t = re.sub(r'^\| 家族与已核实的当前例子.*?\n\n来源：\[OpenAI\].*?\n',lambda m:'{{table:model-families}}\n',t,count=1,flags=re.M|re.S)
    assert '{{table:model-families}}' in t
    t = t.replace('## 6.5 成本要按',OPEN_WEIGHTS+'## 6.5 成本要按')
    t = t.replace('## 6.6 订阅',BILLING+'## 6.6 订阅')
    t += MODEL_GUIDANCE
    return t


def integrate_chapter_07(t: str) -> str:
    """Integrate chapter 07 from its source text without file I/O."""
    t = t[:t.index('## 7.8')]+ACCEPTANCE_GUIDANCE
    return t


def integrate_chapter_01(t: str) -> str:
    """Integrate chapter 01 from its source text without file I/O."""
    t = re.sub(r'> 本报告原始观察截面.*?\n','> 建议先读本章，再看工具地图；已经有使用经验的读者，可以直接查工具档案和场景推荐。资料的采集时间与版本见参考索引。\n',t)
    t = t.replace('增补条目中还会用到以下几个词：','任务控制、部署与资料处理还会用到以下词语：')
    t = t.replace('| JSON Schema | 为数据规定字段、类型和格式的结构说明 | 格式合规不代表字段里的事实正确 |\n','')
    # Append rows without a blank line: a blank line ends the Markdown table.
    glossary_end = '\n\n## 一次任务究竟经过哪些地方'
    assert t.count(glossary_end)==1, 'Expected a single glossary insertion boundary'
    t = t.replace(glossary_end,'\n'+EXTRA_TERMS+'\n## 一次任务究竟经过哪些地方')
    return t


def integrate_chapter_08(t: str) -> str:
    """Integrate chapter 08 from its source text without file I/O."""
    t = t.replace('原始研究以 **2026 年 9 月 22 日** 的公开材料为时间截面，先做','本报告先做')
    t = re.sub(r'\*\*9 月 23 日增补：\*\*[\s\S]*?\n\n','工具档案分两层。作者自己日常使用的 6 个工具是重点档案，按七个维度完整展开，配有责任分工图、下一层架构图、能力表、操作步骤、任务卡和模型路线；其余是简档，保留定位、总体结构图、能力表和资料依据。分层只反映维护范围，不代表产品优劣。可见源码和商业公开资料的证据深度不同，图示明确区分依据；文字长度不作为审计深度或产品质量的评分。\n\n',t)
    t = re.sub(r'Step 官方发布页的初始 HTML[\s\S]*?\n\n','动态页面可能需要读取实际呈现内容；网页、公开源码与发行二进制也可能不同步。报告按证据分别判断，不将抓到网页、找到源码或绘出概念图当作实际运行验证。各来源保留自己的采集时间，本报告没有将所有项目伪装成同一天全面重验。源码快照多数在 2026 年 9 月下旬采集，个别仓库后来补采；型号、价格、套餐和维护状态这类变化快的事实，在固定快照之外另做过几轮集中复查，最近一次核实于 {{date:facts}}。每轮的范围、读取的官方页面和内容哈希都记在 [fact-refresh-sources.json](../research/fact-refresh-sources.json)。\n\n',t)
    t = t.replace('Codex、OpenCode、Pi、Gemini、Qwen、Kimi、MiMo、DSH 等公开核心','Codex、OpenCode、Pi、Gemini、Qwen、Kimi、MiMo、DSH、Step 等公开核心')
    t = re.sub(r'^\| Step Code／Step-5-Preview.*?\n','',t,flags=re.M)
    t += '\n\n网页标题旁的标识用于识别工具，点击可查看官方来源。部分产品沿用厂商品牌或关联品牌，具体说明见[标识来源记录](../research/logo-sources.json)。标识保留原有权利，不代表厂商背书。重点档案的下一层架构图及局部放大图均有相邻证据；它们是针对关键路径的解释，不代表完整内部审计。\n'
    t = t.replace('51 个编号档案的产品分类与章节映射','54 个主要编号档案的产品分类与章节映射；另有 H01—H04 四份维护观察档案')
    t = t.replace('| `research/review-core*.txt`','| [profile-coverage.json](../research/profile-coverage.json) | 58 份档案的结构覆盖与篇幅记录 |\n| `research/review-core*.txt`')
    ext_row = '| [external-references.csv](../research/external-references.csv) | 正文中全部外部链接的去重清单，包括手动添加的官方链接 |\n'
    assert t.count(ext_row)==1
    t = t.replace(ext_row,ext_row+'| [volatile-facts.json](../research/volatile-facts.json) | 型号、价格、套餐、维护状态与近期变化的集中表，正文通过占位符引用，并附核实日期 |\n'
     '| [fact-refresh-sources.json](../research/fact-refresh-sources.json) | 各轮易变事实复查读取的官方页面、读取时间与内容哈希，按轮次分组 |\n'
     '| [repository-status.json](../research/repository-status.json) | GitHub 当前星数、最近推送、归档与最新发行版；不改变上面的固定提交快照 |\n'
     '| [pilot-2.json](../research/private-bench/pilot-2.json) | 作者私有题库 `pilot-2` 脱敏汇总（第 06 章 6.12 节数据来源；不含题目、日志与评分细则） |\n')
    for old, new in [('| Cline、Kilo、Goose、Crush、Vibe、Grok、OpenHands |','| Cline、Kilo、Goose、Crush、Vibe、Grok、OpenHands、Paradev |'),('| Hermes、OpenClaw、Agent Zero |','| Hermes、OpenClaw、NanoClaw、Agent Zero |')]:
        assert t.count(old) == 1, old
        t = t.replace(old, new)
    track = '以及数据与日志实际流向。'
    assert t.count(track)==1
    t = t.replace(track,track+'近期的例子：Gemini CLI 的个人登录迁往 Antigravity CLI（迁移声明与订阅范围，见 [A03](03A-终端与开放编程代理.md#a03)）；Claude Code 的交互式终端与 VS Code 会话默认改用由分类器审核的 auto 权限模式（默认权限变化，见 [A01](03A-终端与开放编程代理.md#a01)）；MiMo 先把 V2.5 旧型号 ID 路由到 V2.6、随后停用旧 ID，MiniMax 的旧型号先停止接受新用户、随后如期退役（模型别名映射与型号退役，见[第 06 章](06-模型搭配与成本.md)与[第 02 章的近期产品变动表](02-全景清单.md)）。')

    row = '| 本报告分析 | 架构取舍、潜在适用性、试用方案 | 没有做过的实测结果 |\n'
    assert t.count(row)==1 and t.count('## 8.2 来源分成四种，不混为一种结论')==1
    t = t.replace(row,row+'| 本报告公开受控运行 | 指定公开任务、同一模型与固定沙箱下的三壳行为与消耗对比（可按公开脚本与协议复算；见第 06 章 6.11 节） | 跨产品总排名、其他模型或其他任务类型上的外推表现 |\n| 作者私有题库运行记录 | 那批题、那组配置下的脱敏汇总表现（见第 06 章 6.12 节 `pilot-2` 汇总） | 跨产品排名、其他任务上的表现；题目与日志不公开，外部无法复核 |\n')
    t = t.replace('## 8.2 来源分成四种，不混为一种结论','## 8.2 来源分成六种，不混为一种结论')
    return t


def main():
    # editorial loads revisions on import; keep that file I/O in the CLI entry point.
    from editorial import read_baseline

    root = Path(__file__).resolve().parent.parent
    base = root / 'research/editorial-baseline'
    out = root / 'report'
    # Copy quick-start so resolve_volatile never edits the hand-written source.
    (out / '00-五分钟选型.md').write_text(
        integrate_chapter_00((root / 'research/quick-start.md').read_text()))
    (out / '04-架构分类与取舍.md').write_text(
        integrate_chapter_04(read_baseline(base / '04-架构分类与取舍.md')))
    (out / '05-按场景选择组合.md').write_text(
        integrate_chapter_05(read_baseline(base / '05-按场景选择组合.md')))
    (out / '06-模型搭配与成本.md').write_text(
        integrate_chapter_06(read_baseline(base / '06-模型搭配与成本.md')))
    (out / '07-试用迁移与验收.md').write_text(
        integrate_chapter_07(read_baseline(base / '07-试用迁移与验收.md')))
    (out / '01-从零理解.md').write_text(
        integrate_chapter_01(read_baseline(base / '01-从零理解.md')))
    (out / '08-方法与参考资料.md').write_text(
        integrate_chapter_08(read_baseline(base / '08-方法与参考资料.md')))


if __name__ == "__main__":
    main()
