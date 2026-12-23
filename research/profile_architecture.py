"""Authored lower-level architecture notes. Sources refer to the saved evidence set.

Each diagram follows a real responsibility/data path. Layouts are visual grammar,
not a claim that products sharing a layout have identical implementations.
"""
from pathlib import Path
import html, json, re, unicodedata
from profile_tiers import is_focus
ROOT=Path(__file__).resolve().parent.parent
DETAIL={}
def add(key, focus, layout, nodes, explanation, rows, trace, distinction, sources):
    assert len(nodes)==8, (key,len(nodes))
    DETAIL[key]=dict(focus=focus,layout=layout,nodes=nodes,explanation=explanation,rows=rows,trace=trace,distinction=distinction,sources=sources)

# Actual module / interface names are retained where the pinned evidence supports them.
# Claude Code links point at 2.1.334 (7b7ce75) and 2026-12-02 docs; the 36-field adjudication-2 coding pins an older snapshot (6e1e44f), and repository-snapshot.csv still pins September.
add('A01','上下文、执行权限与独立子任务怎样衔接','loop',
['用户需求\nCLI／编辑器入口','当前会话\n消息、规则与工具结果','Claude 模型\n选择下一步行动','Hook 与权限检查\nmod、规则、分类器或询问','工具执行或委派子代理\n独立／fork 子上下文','工具结果与子代理摘要\n回填主会话上下文','完成答复与变更\n仍需项目验收','上下文装配\nCLAUDE.md／技能'],
'Claude Code 的循环可以拆成“准备材料、让模型决策、执行工具、把观察送回去”。CLAUDE.md 与技能提供行为背景，工具结果提供新事实，两者不能互相代替。子代理有自己的上下文窗口，主代理把范围明确的调查交出去，收到摘要后再决定下一步。普通子代理从空白开始，只拿到交接说明；fork 子代理则复制一份当前对话再开始。不论哪种，子代理的工具调用都不进入主对话。\n\n模型提出的工具调用要过几道关，插件里的 mod 能在其中两处介入。mod 是在会话进程内运行的 JS／TS 事件处理器。第一处是改写或接管调用：这一步只有组织托管设置里的 PreToolUse Hook 排在 mod 前面；用户、项目设置和插件自带的 PreToolUse Hook 排在最后一个 mod 之后，mod 直接给出答复、不往下传时，这些 Hook 根本不运行。第二处是审批：PreToolUse Hook 跑完以后，mod 在询问用户之前作答，可以批准或拦下调用；之后才轮到权限规则、auto 模式的分类器或人工询问。mod 还能改写子代理的生成和合并后的设置。auto 是终端和 VS Code 会话的默认模式；`claude -p` 和 Agent SDK 默认是手动模式，需要审批的调用直接被拒绝，除非事先用允许规则、Hook 或回调放行。\n\nmod 的批准有多大分量要看环境：机器上有组织托管的设置或托管的 MCP 配置（managed-mcp.json），或者会话用 Team／Enterprise 账户登录时，内置守卫 sec-default 最先加载，拒绝规则和询问规则仍然优先；这些都不具备时（例如个人订阅或 API Key 用户，机器上也没有托管设置），用户自装的 mod 可以批准一部分本会被拒绝规则挡下的调用，也能让调用跳过询问和分类器。mod 自己发起的工具调用不弹询问，也不经分类器，包括拒绝规则在内的权限规则都拦不住它，组织托管的拒绝规则也一样；它直接读写文件、启动程序时，权限规则和 PreToolUse Hook 也管不到。要限制这类调用，只能不让用户的 mod 加载（组织可以设 allowManagedModsOnly），或者交给组织自己的策略 mod 去拦。以上依据 2026-12-02 的官方文档与 2.1.334 的发行说明和插件接口类型文件，没有运行验证。',
[('上下文入口','项目规则、会话与按需技能参与请求','规则文件不是执行权限；材料过多也会占上下文。'),('插件拦截点','mod 在会话进程内拦截工具调用、提示和模型请求：改写或接管调用时，只有托管设置里的 PreToolUse Hook 排在它前面，用户和项目的 Hook 排在它后面；审批时在 Hook 之后、询问之前作答；随程序发布的[内置 mod](https://raw.githubusercontent.com/anthropics/claude-code/7b7ce75d2c64d7ec3d4119baaefa92e85bb5b38e/mods/README.md)（如改读 AGENTS.md 的 agents-md）[默认开启](https://code.claude.com/docs/en/plugins/mods/overview#turn-mods-on-or-off)','第三方代码能直接参与权限判断；启用插件前，要像审查权限规则一样审查它。内置 mod 不用另装，`/plugin` 能列出当前生效的 mod。`disableAllHooks`、`--bare`、`--safe-mode` 停掉的 mod 只限用户自装的；内置 mod 要在 `/plugin` 里逐个停用，内置守卫 sec-default 则不能由用户关闭。'),('动作出口','权限判断与可选沙箱限制工具行为','终端和 VS Code 默认的 auto 模式由分类器替用户审核大多数动作，拦下有风险的；手动模式才逐项询问。无论谁批准，回答的都是“准不准做”，沙箱管的是“能碰到什么”，两者是两层控制。沙箱只隔离 Claude 运行的命令：mod 在 Claude Code 进程里运行，它读写的文件、发出的网络请求和启动的程序都在沙箱之外。默认关闭的实验功能 Code Mode 打开后，auto 模式下分类器在运行前审一次 Claude 写的整段脚本，不再逐个审其中的工具调用；拒绝、询问规则和 PreToolUse Hook 仍对脚本里的每个工具调用生效。'),('子任务交接','子代理在自己的上下文中工作（普通子代理从空白开始，fork 复制当前对话），完成后交回摘要','交接要包含目标与验收标准；团队协作另有生命周期。')],
'例如修复解析器：先读规则和测试，模型提出读取实现，工具返回代码；需要独立调查时委派子代理，主会话汇总后修改并运行测试。压缩发生时应保留已确认结论、失败测试和待办，不能把摘要当成原文件备份。压缩也不只在上下文快满时发生：在终端、VS Code 和桌面端的 Code 页里，超过 20 万 token 的对话空闲将近一小时，会在提示缓存过期前被提前压缩（终端里可在 `/config` 关掉，也可在设置文件里关），回来时接着用的已经是摘要。',
'与 Pi 的最小核心相比，Claude Code 把较多现成的上下文、权限与委派体验纳入产品。代价是不能仅凭公开 CLI 包确认商业内部所有实现；图表示官方描述的职责。',
['page:claude-how','page:claude-subagents','page:cc-1202-sandboxing','page:cc-1202-permission-modes','page:cc-1202-permissions','page:cc-1202-mods-overview','page:cc-1202-mods-admin','page:cc-1202-mods-events','page:cc-1202-code-mode','page:cc-334-changelog','page:cc-334-mods-readme','page:cc-334-mods-types'])
# Codex links point at rust-v0.172.0 (3d86e43), the source this profile now follows; the manifest still pins A02's September snapshot.
CODEX='https://raw.githubusercontent.com/openai/codex/3d86e43b075adeba2193ec5c22ac92f55afd82e6/'
add('A02','客户端、会话协议与执行边界','host',
['用户与客户端\nCLI／App／IDE','会话与 turn 请求\n提交、插话、打断、恢复','终端与 exec 入口\n终端默认连后台服务\nexec 进程内或 --remote','App Server 协议\n请求／通知／审批\nstdio、套接字或 WS（实验）','codex-core\n上下文与工具调度\n可接自动审阅','客户端交互桥\n展示事件\n人工审批与确认点','执行与文件变更\n本地或远端执行器\n平台沙箱后端','会话事件与结果\n恢复、审阅、验收'],
f'Codex 要把同一任务呈现给不同客户端，因此“界面”与“运行中的会话”分开理解更清楚。App Server 用请求和通知传递线程、轮次与条目；一次 turn 内可产生多个工具条目（[App Server 文档](https://learn.chatgpt.com/docs/app-server.md)）。core 负责实际代理逻辑，界面消费进度，并在协议要求时处理审批。终端界面和 `codex exec` 也不直接调用 core，都经 App Server 的请求和通知与 core 交互，只是连接方式不同。按 0.172.0 的源码，交互终端默认启动或复用一个脱离终端的共享后台 App Server（[`daemon_auto_start` 默认开启]({CODEX}codex-rs/features/src/lib.rs)），经本机套接字连接它，退出界面后这个后台服务仍在运行；加 `--no-daemon`、在配置里关掉这一项，或遇到不兼容的启动参数等情况时，[退回本进程内启动]({CODEX}codex-rs/tui/src/startup_orchestration.rs)。在 Windows 上以管理员身份启动时，终端也会自动改为进程内启动并给出提示。`--no-daemon` 和 `--remote` 不能同时给，同时给会直接报错。`codex exec` 默认仍在[本进程里启动 App Server]({CODEX}codex-rs/exec/src/lib.rs)；0.171.0 起可以加 [`--remote <地址>`]({CODEX}codex-rs/exec/src/cli.rs)，改连一个已经在运行的 App Server。IDE、桌面 App 等外部客户端可以通过标准输入输出（默认）、本机 Unix 套接字，或实验性、官方不提供支持的 WebSocket 连接；`--remote` 的地址相应地写成 `ws://`、`wss://` 或 `unix://`（[地址解析]({CODEX}codex-rs/app-server-client/src/remote_addr.rs)）。几种入口背后是同一套会话协议。',
[('协议层','客户端发起请求，服务端持续报告条目状态；进行中的 turn 可以用 `turn/steer` 追加输入，不必另开一轮','一次请求返回不代表整个任务已经完成。'),('执行层',f'工具请求经过策略与具体沙箱后端：macOS 用系统自带的 Seatbelt，Linux 和 WSL2 用 bubblewrap 管文件限制，原生 Windows 有自己的沙箱（[沙箱文档](https://learn.chatgpt.com/docs/sandboxing.md)、[core 说明]({CODEX}codex-rs/core/README.md)）','各平台的实现和前置条件不同：Linux 上官方建议先用包管理器装 bubblewrap，找不到时退回随附的 bwrap 并给出启动警告，WSL1 不支持；不能拿一种平台的隔离承诺套用全部。'),('历史与分工','会话历史、压缩和子代理控制是不同职责','恢复聊天不等于恢复文件系统；并行任务仍需管理工作目录。')],
f'例如改 API：客户端创建轮次，core 组织上下文并请求模型；命令需要审批时，决定可能由坐在客户端前的人来做，也可能来自配置的自动审阅者：设了 `approvals_reviewer = "auto_review"`（并配合 `on-request` 等交互式审批策略），审批请求就交给另一个审阅代理判断，不再停下来等人（[Auto-review](https://learn.chatgpt.com/docs/sandboxing/auto-review.md)）。组织在 `requirements.toml` 里设成 `prompt-user` 的命令规则例外：每次都要人重新确认，自动审阅、会话内的批准和持久批准都不能代替（[人工确认点]({CODEX}codex-rs/app-server/README.md)）。允许后才进入相应执行路径，输出再作为工具条目回到会话。用户看到的“正在运行”表示任务仍处于执行阶段，其中也可能包含等待工具返回的时间。',
'与仅把 HTTP 模型接口包在聊天窗口里的工具相比，Codex 的客户端协议还要承载工具、审批和持续会话。与云端远程工作机相比，本地 core 的边界不自动等于云产品全部实现。',
['page:codex172-app-server-readme','page:codex172-core-readme','page:codex172-sandboxing','page:codex172-compact-task','page:codex172-session-turn','page:codex172-compact','page:codex172-child-config','page:codex172-tui-startup','page:codex172-exec-cli','page:codex172-app-server-client-readme','page:codex172-tui-cargo','page:codex172-core-cargo'])
add('A03','模型客户端与工具调度器之间的状态交接','loop',
['终端输入\n任务与附件','GeminiClient\n会话历史与请求','模型响应流\n文本／函数调用','Scheduler 状态机\n排队、确认、取消','ToolExecutor\n实际执行工具','CompletedToolCall\n按调用 ID 返回','终端显示与续轮\n继续或结束','AgentLoopContext\n配置／MessageBus'],
'Gemini CLI 把“生成下一步”与“把工具执行好”拆开。GeminiClient 管理模型会话；Scheduler 接收工具请求队列，用状态管理器、执行器与消息总线协调确认、执行和取消。这样终端可以随工具状态变化及时显示进度。',
[('请求标识','工具结果关联调用 ID','多个结果不能按完成先后随意拼接。'),('调度状态','排队、等待确认、执行和完成各有状态','等待用户不是执行失败，取消也不应留下悬挂任务。'),('共享运行背景','AgentLoopContext 向调度器提供配置与消息总线','界面进度和模型可见结果职责不同。')],
'假设模型同时提出读文件与运行测试：调度器接收这一批调用，分别处理确认与执行，组装完成结果后让会话继续。若用户中止，应沿取消信号停止相应工作；不能仅清空终端输出就算取消。',
'与 Qwen Code 相比，二者可见共同的客户端与工具循环思路，但模型服务、产品配置和扩展演进需要分别核对。源码血缘只能解释结构相似，不能证明当前能力相同。',
['gemini-cli:packages/core/src/core/client.ts','gemini-cli:packages/core/src/scheduler/scheduler.ts'])
add('A04','主会话与专用 Agent 工具如何分工','tree',
['主任务会话\nGeminiClient 演进路线','Agent 工具定义\n任务、配置与边界','主会话模型\n上下文和执行决策','专用 Agent 调用\n给定任务范围','文件／命令工具\n执行环境中的动作','子任务结果\n交回主会话','主会话历史\n保留需要的结论','统一审查\n修改与测试结果'],
'Qwen Code 不只是替换了模型名称。主会话客户端组织持续交互，Agent 工具把一个范围较明确的任务交给另外的代理执行，再把结果作为主任务的观察。这里最关键的是输入输出边界：子任务需要哪些文件、可用哪些工具、交付什么证据，应在委派时说清。图中并列分支表示不同职责，不承诺每条都会同时运行。',
[('会话客户端','管理请求与会话继续','模型渠道和认证配置仍须单独核对。'),('Agent 工具','把任务包装为可委派的调用','委派结果是结论和证据，不自动合并所有思考历史。'),('项目状态','工具最终作用于实际工作环境','多个任务修改相同文件时需要明确所有权。')],
'例如排查构建失败：主会话保留用户目标，一条专用调查分析依赖错误，主任务检查构建配置；返回结果后再决定修改。验收应检查导致失败的命令是否恢复，而不只检查子代理是否返回“已找到原因”。',
'与 Gemini CLI 比较时，重点检查各自的工具实现与模型适配。与重型团队编排器相比，单个 Agent 工具也不自动具备共享任务板和全队调度。',
['qwen-code:packages/core/src/core/client.ts','qwen-code:packages/core/src/tools/agent/agent.ts'])
# Kimi Code links point at the CLI 2.8.1 commit read for this rewrite; the manifest still pins A05's older snapshot.
KIMI='https://raw.githubusercontent.com/MoonshotAI/kimi-code/62402f173c5a838a1c1f8fa263b637a22486fa39/'
add('A05','模型请求、工具执行与上下文压缩怎样分工','loop',
['用户与客户端\nCLI／ACP／Web 界面','AgentLoopService\nagent-core-v2 宿主\n每步组装历史与工具','ProtocolAdapterRegistry\n宿主侧，按模型配置选协议\n每轮初始化请求器','core llm 请求\n协议流水线、Provider 补丁\n重试与恢复策略','core 循环\n收下回复，取出工具调用','工具执行器（宿主侧）\n权限策略逐条判定\n编辑前备份文件','会话历史（core 循环状态）\n调用与结果成对记录\n宿主经事件同步界面','Full Compaction（宿主侧）\n每步开始前检查用量\n超过阈值才整理'],
f'按 CLI 2.8.1（提交 62402f1）的源码，Kimi Code 把“向模型发一次请求”单独做成内部包 `@moonshot-ai/core` 里的 llm 模块；2.0.2 时期放在 `agent-core-v2` 里的 `llmRequester.ts` 已经删除（[请求器]({KIMI}packages/core/src/llm/requester.ts)、[设计说明]({KIMI}packages/agent-core-v2/docs/en/llm.md)、[core 包说明]({KIMI}packages/core/package.json)）。轮次循环也在这个包里：一步的模型回复收齐后，循环从中取出工具调用，排进这一步要执行的一批（[轮次循环]({KIMI}packages/core/src/loop/turn/create-turn.ts)）；执行这些调用的执行器由宿主传入（[循环接口]({KIMI}packages/core/src/loop/create-loop.ts)）。`agent-core-v2` 是宿主：它为每个代理建好循环，把系统提示、工具表和自己的工具执行器交给循环，并负责权限判定、文件备份、事件记录和上下文压缩（[循环组装]({KIMI}packages/agent-core-v2/src/agent/loop/loopService.ts)）。对话消息存在 core 循环的状态里，宿主从那里读取历史，再通过事件同步给界面。\n\n一次请求是这样拼出来的：每一轮（或压缩这类附带操作）开始时，宿主侧的 `ProtocolAdapterRegistry` 按模型配置选定协议（Anthropic、OpenAI、OpenAI Responses、Google GenAI 四种之一），填好端点、凭据和超时，得到一个初始化好的请求器（[协议种类]({KIMI}packages/agent-core-v2/src/llm-adapter/protocol/protocol.ts)、[协议适配]({KIMI}packages/agent-core-v2/src/llm-adapter/protocol/protocolAdapterRegistry.ts)）；这一轮里循环每走一步，宿主再补上消息、系统提示、工具表和策略，调用一次 `generate`。细图为了画成一圈，让每一步都经过 Registry；实际上请求器每轮初始化一次，同一轮的各步沿用。请求器按固定的流水线把通用消息编成具体接口的格式，各家接口的差异写成协议上的补丁；Kimi 自己的接口也是一组（三份）补丁，分别叠在 OpenAI、Anthropic 和 OpenAI Responses 三种协议上（[Kimi 协议补丁]({KIMI}packages/core/src/llm/builtin/provider/kimi/protocol.ts)）。重试、凭据恢复和图片视频的处理，都作为策略挂在请求外面。设计说明还定下一条原则：配置按原样使用，模型不支持的功能直接报错，不悄悄换一种行为。\n\n压缩不在请求库里，仍由 `agent-core-v2` 的 fullCompaction 负责：它挂在宿主循环“每步开始前”的钩子上检查用量（[压缩服务]({KIMI}packages/agent-core-v2/src/agent/fullCompaction/fullCompactionService.ts)），默认在用量达到模型输入上限的 85%，或剩余空间不足 5 万 token 时整理历史，切分点避开还没收到结果的工具调用（[压缩策略]({KIMI}packages/agent-core-v2/src/agent/fullCompaction/strategy.ts)）。两者都影响模型看到什么，但解决的问题不同：协议适配处理格式，压缩处理容量。换一个兼容接口，不能据此保证原有长任务行为也完全一致。',
[('core 请求（协议与 Provider 补丁）','一次请求由协议、端点、模型、系统提示与工具表、内容和策略几部分组合而成，流式返回事件和最终结果；重试、凭据恢复和媒体处理作为策略挂在外面','认证成功只证明一层可用；配置按原样使用，不支持的功能直接报错，不会悄悄改用别的行为。'),('Full Compaction',f'每步开始前[检查用量]({KIMI}packages/agent-core-v2/src/agent/fullCompaction/fullCompactionService.ts)，超过阈值才整理历史；为模型输出预留的空间可在配置文件 `[loop_control]` 的 `reserved_context_size` 里调整（[配置说明]({KIMI}docs/en/configuration/config-files.md)）','旧细节可能不再逐字存在，关键约束要有稳定载体。'),('工具执行与权限',f'循环取出的工具调用交给 agent-core-v2 的执行器，[权限策略]({KIMI}packages/agent-core-v2/src/agent/permissionPolicy/permissionPolicyService.ts)按固定顺序逐条判定；编辑文件前（子代理的编辑也算进主代理这一轮）和每轮结束时[备份被改的文件]({KIMI}packages/agent-core-v2/src/features/fileHistory/fileHistoryService.ts)，执行结果作为观察写回历史','摘要与聊天记录不能代替仓库里的实际补丁；备份不等于回退，回退代码仍靠 Git。')],
'在大规模重命名中，前几轮找到调用点，后几轮修改并检查。每一步，宿主把当前历史和工具表交给请求器；模型提出读文件或改文件，执行器先过权限策略再动手，结果和对应的调用成对写回历史。下一步开始前先查用量：没到阈值，历史原样进入；到了阈值才压缩。发生压缩后，仍需知道哪些目录已完成、哪些测试失败、哪些公开接口不能变。若漏掉一个范围限制，应先检查输入和摘要，再断言模型理解能力不足。',
'与单轮聊天客户端相比，Kimi Code 的关键是持续的请求—观察过程。与其他编码代理比较时，固定任务长度，记录首次回答及压缩前后约束的保留情况。图中把 core 与 agent-core-v2 画成两层，依据的是包的划分和循环组装代码，标“宿主侧”的节点属于 agent-core-v2；进程怎样划分、Web 与桌面界面怎样连到同一核心，本报告没有读服务端源码，图中不作表示。',
['page:kimi-62402-loop-service','page:kimi-62402-create-turn','page:kimi-62402-create-loop','page:kimi-62402-protocol-adapter','page:kimi-62402-protocol-registry','page:kimi-62402-kimi-protocol','page:kimi-62402-core-requester','page:kimi-62402-llm-guide','page:kimi-62402-compaction','page:kimi-62402-compaction-service','page:kimi-62402-permission-service','page:kimi-62402-file-history','page:kimi-62402-providers'])
# MiMo Code links point at v0.1.18 (c76be68), the commit read for this profile; the manifest still pins A06's older snapshot.
MIMO='https://raw.githubusercontent.com/XiaomiMiMo/MiMo-Code/c76be68bc47877aa923f20953328c97db731623d/'
add('A06','同一 Session 内，默认工具路线、Codex 模式与脚本执行怎样分层','switch',
['Session 循环\n首条用户消息\n可带 harness 参数','路线判定\n提示与工具表共用\n不看模型型号','默认路线（所有型号）\n统一提示，直接调用\nbash、read、edit 等','Codex 模式（手动开启）\n换一份提示\n默认只公布 exec','原始 Tool.Def\n路径与权限检查','QuickJS 脚本\ntools.* 调宿主工具\nfiles 通道读写受限','真实副作用与结果\n文件／Shell／MCP\n结果写回会话','环境变量\nMIMOCODE_CODEX_MODE\n未设置时看 harness 参数'],
f'按 v0.1.18（提交 c76be68）的源码，MiMo Code 有两条工具路线，走哪条与模型型号无关。默认路线对所有型号一样：系统提示用同一份通用模板，模型直接看到 bash、read、edit、write、grep、glob 等工具。另一条是 Codex 模式：提示换成另一份讲脚本写法的模板，模型默认看到的顶层工具只剩一个 exec（配置里声明始终直接公布的 MCP 工具除外），读文件、打补丁、跑命令都写进一小段脚本，由 exec 代为调用。提示和工具表用的是同一个判定（[路线判定]({MIMO}packages/cli/src/tool/gpt.ts)、[提示选择]({MIMO}packages/cli/src/session/system.ts)、[工具筛选]({MIMO}packages/cli/src/tool/registry.ts)）。判定只看两样东西，按先后顺序是：环境变量 `MIMOCODE_CODEX_MODE=false` 一律关闭；否则看会话的 harness 参数（发起会话时可以附带的一个路线选项），`codex` 打开，`default` 关闭；参数没给或是 `auto` 时，只有 `MIMOCODE_CODEX_MODE=true` 才打开（[开关]({MIMO}packages/cli/src/flag/flag.ts)、[环境变量说明]({MIMO}packages/cli/src/skill/builtin/.bundle/mimocode-docs/reference/config.md)）。图里的虚线表示 Codex 模式打开后才走的路径（单独打开 exec 工具的情形没有画）。\n\nharness 参数取自会话的第一条用户消息，之后不再变，模型自己也选不了（[会话记录]({MIMO}packages/cli/src/session/session.ts)、[会话循环]({MIMO}packages/cli/src/session/prompt.ts)）。这个参数出现在 SDK 的请求类型里；本报告读到的 `mimo run` 命令和终端界面提交输入的代码都没有传它，官方设计说明也把“加命令行或界面入口”列在范围之外。按这些材料推断，在终端里实际只能靠环境变量，而环境变量管的是整个进程；经 SDK 或 HTTP 接口发起会话时才能逐个指定（[SDK 请求类型]({MIMO}packages/sdk/src/v2/gen/types.gen.ts)、[run 命令]({MIMO}packages/cli/src/cli/cmd/run.ts)、[界面输入]({MIMO}packages/cli/src/cli/cmd/tui/component/prompt/index.tsx)、[设计说明]({MIMO}docs/compose/spec/unify-default-harness.md)）。子代理的会话是否沿用父会话的参数，本报告没有追到。代码里的 codex 只是一个路线名：两条路线由同一个 Session 循环处理，没有另启一套 Codex 引擎。\n\n两条路线的工具表差别不只是多一个 exec。Codex 模式下，read、edit、write、grep、glob 这几个文件工具（连同 multiedit、notebook_edit）和读图片、音频、视频的三个工具不进本轮工具集，改由 apply_patch、view_image 和脚本的文件通道承担；bash 等其余已授权工具只是不向模型公布，运行时仍保留它们的定义，模型照旧直接调用时也能执行（[工具筛选]({MIMO}packages/cli/src/tool/registry.ts)、[工具集合与别名]({MIMO}packages/cli/src/tool/tool-script-ref.ts)、[会话循环]({MIMO}packages/cli/src/session/prompt.ts)）。MCP 工具在 Codex 模式下一律不直接公布给模型（配置里声明始终直接公布的除外），默认路线上按需查找 MCP 工具用的搜索工具也不出现；脚本里从工具清单查名字，再按名字直接调用本轮已授权的 MCP 工具（[开关]({MIMO}packages/cli/src/flag/flag.ts)、[会话循环]({MIMO}packages/cli/src/session/prompt.ts)、[脚本宿主]({MIMO}packages/cli/src/tool/tool-script.ts)）。默认路线下，读图片、音频、视频各有一个工具（v0.1.18 从 read 里拆出），只在当前模型声明能接收这类输入时才出现（[媒体工具]({MIMO}packages/cli/src/tool/read-media.ts)）。\n\nexec 的脚本跑在 QuickJS 里，这是一个体积很小的 JavaScript 引擎，脚本里没有 Node 的文件、进程和网络接口（[脚本引擎]({MIMO}packages/cli/src/workflow/sandbox.ts)）。脚本能做的事都由宿主明确交给它：一是 `tools.*`，按名字调用本轮已经筛出的工具，跑命令用别名 `exec_command` 转给 bash，改项目文件走 apply_patch；二是 `files.readText`／`files.writeText`，可以直接读工作目录和系统临时目录里的文件，写只能写到临时目录（[脚本宿主]({MIMO}packages/cli/src/tool/tool-script.ts)）。图里从脚本直接连到副作用的那条线，指的就是不经过工具定义的 files 通道。以上依据 c76be68 的源码阅读，没有运行验证。',
[('工具表','提示模板和 ToolRegistry 用同一个判定决定走哪条路线，判定规则见上文。Codex 模式默认只向模型公布 exec（配置里声明始终直接公布的 MCP 工具除外），其余已授权工具的定义留在运行时','在终端里用环境变量打开 Codex 模式后，这个进程里没有另行指定的会话都会跟着变；比较时记下版本和实际走的路线。'),('脚本隔离','QuickJS 里没有 Node 和网络接口，宿主另外交给脚本工具调用和受限的文件读写','脚本沙箱不等于 bash 运行在容器里：命令仍由宿主启动子进程执行。'),('副作用控制','直接调用和脚本里的 tools.* 都走原来的工具定义与权限规则；脚本的 files 通道不经过工具，只按路径限制读写范围','脚本只能调用本轮已筛出的工具，不会扩大授权。多文件写入也不等于数据库事务，失败不会自动回滚。')],
'例如打开 Codex 模式后读取三个文件并比较：模型写一段 exec 脚本，用 files.readText 取出内容（这条路线上没有 read 工具，也可以经 exec_command 让 bash 去读），在脚本里整理后只回传比较结果，用意是少走几次模型与工具之间的往返，实际能省多少本报告没有测过。脚本里要改项目文件，仍得调用 apply_patch，经过原来的权限和路径检查。脚本失败时，exec 会返回失败状态、日志和已执行调用的记录；按这份记录核对失败前已经生效的动作，不能假定全部自动回滚。',
'与 DeepSeek Harness 的全插件能力接缝相比，这里的重点是同一个 Session 循环上可以切换的两套工具契约。与 Pi 相比，脚本宿主和可选的 Codex 模式承担了更多产品策略；按型号自动分流这一层已在 v0.1.17 撤掉。',
['page:mimo-c76-gpt','page:mimo-c76-system','page:mimo-c76-registry','page:mimo-c76-flag','page:mimo-c76-bundled-config','page:mimo-c76-session','page:mimo-c76-prompt','page:mimo-c76-sdk-types','page:mimo-c76-run','page:mimo-c76-tui-prompt','page:mimo-c76-spec-unify-default-harness','page:mimo-c76-tool-script-ref','page:mimo-c76-read-media','page:mimo-c76-sandbox','page:mimo-c76-tool-script'])
# DeepSeek Harness links point at 0.2.2-rc.5 (npm latest at the 2026-12 check); the manifest still pins A07's older snapshot.
DSH='https://raw.githubusercontent.com/deepseek-ai/deepseek-harness/9c2670d3bce5275e0d1610272958121af87787bb/'
add('A07','插件树、事件日志与模型可见历史','plugin',
['Profile 与有序补丁\n决定启动哪些插件','模型适配插件\nctx.llm','Cordis 共享上下文\n服务、事件、生命周期','Web／SDK／ACP\n消费运行事件','提示与工具注册\nctx.systemPrompt／tools','AgentLoop 驱动\n领取输入、执行 step','执行能力提供者\n文件／沙箱／子代理','SessionEvent 日志\n投影历史与恢复'],
f'DeepSeek Harness 通过 Profile、Bundle 和有序补丁装配插件树，核心服务也参与这套组合机制。启动时补丁按固定顺序叠加：先是所选 Bundle 自带的补丁，再是 Profile 自己的补丁、DSH 主目录（`DSH_HOME`）里的全局补丁，最后是命令行传入的覆盖；设了环境变量 `DSH_TELEMETRY_DISABLED`、装配里又带着遥测插件时，末尾还会追加一条关闭遥测的补丁（[补丁顺序]({DSH}packages/boot/app-boot/src/profile-context.ts)）。模型、工具、日志与循环都通过共享上下文协作。\n\n另一条重要边界在实时显示和持久记录之间。模型的回复一边生成，一边以实时帧推给界面；这一步结束后，完整的回复流才随一条“助手消息”或“失败尝试”事件写进会话日志（[流的结算]({DSH}packages/core/agent-loop/src/agent.ts)）。事件先进入内存里的日志，再由默认的 JSONL 存储插件在后台排队写盘（[后台写盘]({DSH}packages/session/session-persistence-jsonl/src/storage.ts)），跨进程恢复只能依靠已经写进磁盘的部分。日志也不会全部变成模型历史：只有带可见标记（源码里叫 surfaceOp）的消息事件才投影成模型看到的消息，轮次边界、失败尝试这类事件只留在日志里（[历史投影]({DSH}packages/core/session/src/index.ts)）。以上按 0.2.2-rc.5（提交 9c2670d）的源码阅读，没有运行验证。',
[('启动组合','依次叠加 Bundle、Profile、DSH 主目录与命令行补丁，遥测开关可再追加一条',f'替换服务时，核对依赖它的模块及相应配置。默认预设里的插件管理工具还能在会话中改变插件集；它的每次操作，包括只列出插件，都要先经审批，除非会话已处在 danger-full-access 下（[插件管理工具]({DSH}packages/boot/plugin-manager/src/tools.ts)）。'),('能力接缝','接口定义、提供者和消费者分别承担职责','换远程文件系统时，相关进程环境也应一致。'),('历史投影','从日志里带可见标记（surfaceOp）的消息事件投影模型消息；自动压缩产生摘要并经 replace 替换历史区间，超长工具输出可先截短或在超限时由 spill-policy 转为文件引用','日志同时参与决定下一轮模型输入；失败的模型请求尝试只留在日志里，不进入模型历史。')],
f'比如模型要求调用两个工具：工具服务的执行流水线先为每个调用记下调用事件，工具执行完再按模型给出的顺序写入结果事件（[工具批次]({DSH}packages/core/tools/src/batch.ts)）；循环拿到结果后进入下一步，Session 再由投影生成后续模型历史。这一步中途失败时，循环会为还没有结果的调用补写错误结果。Web 同时可以接收实时流更新。若进程在回复流结算之前、或在日志排队写盘完成之前退出，不能保证每个屏幕片段都能恢复。调查问题时要区分即时显示、已写盘的事件和重建后的上下文。',
'与 OpenCode 由内置执行器推进会话、插件在固定钩子上介入的做法相比，DSH 把替换点推进到共享服务与事件层。自由度更高，也意味着插件组合、生命周期及日志不变量需要共同维护。',
['page:dsh-rc5-architecture','page:dsh-rc5-profile-context','page:dsh-rc5-plugin-tools','page:dsh-rc5-agent','page:dsh-rc5-batch','page:dsh-rc5-session','page:dsh-rc5-storage'])
# OpenCode 2 links point at 2.4.3 (4e517ca); the manifest still pins A08's September snapshot.
OC2='https://raw.githubusercontent.com/anomalyco/opencode/4e517ca4987fd57daffef1b47dd16c31c165b114/'
add('A08','终端界面、后台服务与逐步执行的分工','host',
['终端界面 TUI\n前台进程\n显示进度、回答审批','本机后台服务\nopencode serve --service\nHTTP 收输入，SSE 推事件','会话收件箱\nSession.prompt\n接纳输入并唤醒执行','事件总线\n增量只推给界面\n完整事件交给投影','SessionRunner\n逐步循环；每步前\n检查压缩、重装历史','SQLite opencode.db\n会话、消息、分段与收件箱\n只写完整事件','模型流 steps.attempt\n文字、推理、工具调用\n分段到达','工具执行与后台作业\n逐个检查权限\n子代理、超时命令转后台'],
f'OpenCode 2 把“显示界面”和“真正干活”分给两个进程。在终端输入 `opencode` 后，前台只运行终端界面（TUI）；它先找本机已经在运行、版本相符的后台服务，找不到或版本不符时，另起一个脱离终端的 `opencode serve --service`（[默认入口]({OC2}packages/cli/src/commands/handlers/default.ts)、[服务启动]({OC2}packages/client/src/effect/service.ts)）。服务默认只监听本机地址 127.0.0.1，模型请求、工具执行和会话记录都归它管；界面用 HTTP 提交输入，再从 SSE 事件流接收进度。服务会一直运行，直到被停止、重启或被新版本替换，默认关掉界面不会顺带停掉它（仅加 `--standalone` 启动随前端结束的私有服务时例外）（[服务进程]({OC2}packages/cli/src/server-process.ts)）。\n\n一次输入进了服务，先由 `Session.prompt` 记入这个会话的收件箱，再唤醒执行；任务进行中又发来的输入，默认插进当前这一轮（steer），也可以改成排到下一轮（queue）（[会话入口]({OC2}packages/core/src/session/session.ts)）。执行器 SessionRunner 一步一步推进：每一步先估算要发给模型的内容有多大，快到上限就先压缩，再把历史重新整理成模型能读的消息发出去（[逐步循环]({OC2}packages/core/src/session/runner/llm.ts)）。模型的回复以流的形式分段到达，文字、推理和工具调用各成一段；某个工具调用的参数一到齐，对应工具就开始执行，不等整段回复结束（[单步执行]({OC2}packages/core/src/session/runner/step.ts)）。这一步只要执行过本地工具，下一步就带着工具结果再请求一次模型；模型直接作答、又没有新的输入时，会话回到空闲。子代理和转入后台的命令不拦住这一轮：它们作为后台作业继续跑，完成或空闲时以一条后台结果消息回到发起它们的会话。图中“工具执行 → 会话收件箱”这条线同时表示给子会话投递任务和这类回报，是简化画法。2.4 起加入的自动化在到点或收到 MCP 事件时运行一段提示、脚本或 shell 命令（提示发给指定的会话或子代理），图中没有单独画出（[发行说明](https://opencode.ai/changelog/v2.4.0)、[自动化工具]({OC2}packages/core/src/tool/plugin/automation.ts)）。\n\n写进磁盘的内容有明确分界。流式的文字片段只推给界面，大约每 100 毫秒合并发送一次，不写库；一段文字或一组工具参数结束时，带完整内容的结束事件才经投影写进本机 SQLite 文件 opencode.db 的会话、消息、消息分段和收件箱表；2.4.3 默认把助手消息的每一段单独存成一行，可用 `experimental.part_rows: false` 退回整条消息一起改写的旧写法（[事件定义]({OC2}packages/schema/src/session-event.ts)、[合批发布]({OC2}packages/core/src/session/runner/publish-llm-event.ts)、[投影]({OC2}packages/core/src/session/projector.ts)、[表结构]({OC2}packages/core/src/session/sql.ts)）。所以重新打开会话时看到的，是已经结束并写入的内容；进程在一段文字结束前意外退出，屏幕上出现过的半段话不保证留在记录里。以上依据固定提交 4e517ca（2.4.3）的源码阅读，没有运行验证。',
[('后台服务与中断恢复',f'一轮执行开始时，服务在数据库里留下一条“执行中”的记录，执行结束才清掉；服务重启后会找出没清掉的会话，提醒模型“从中断处继续、不要重复已完成的工作”，自动续跑，同一轮默认最多续 10 次。重启恢复还接管上一个服务留下的后台作业：命令仍在跑的 shell 作业重新接上，找不到的报告为丢失；子代理和视频生成也各有恢复路径（[重启恢复]({OC2}packages/core/src/session/execution/restart.ts)）。','源码注释说明这种恢复是“至少一次”：能防止同一会话被两处同时执行，防不住崩溃后外部副作用重复发生。命令或改动在中途被打断后，先查它是否已经执行、结果是否已记录，再决定续跑还是重试。'),('上下文压缩',f'默认自动开启。每一步请求模型前估算输入量，超过“模型窗口减去预留量”就先压缩，预留量取窗口的 15%，窗口够大时至少 16000 token；模型报告上下文超长时，也先压缩再重试。普通压缩由模型写一份结构化摘要，并原样保留最近约 15000 token 的内容；支持原生压缩的模型改用供应商自己的方式。离压缩线还有约 60000 token 时（上次压缩后留下的余量不到 12 万 token 的，提前量取余量的一半），默认先在后台写好摘要，真正到线时直接换上，下一条输入不必等；用原生压缩的模型不走这一步（[压缩]({OC2}packages/core/src/session/compaction.ts)）；[2.3.1 起](https://opencode.ai/changelog/v2.3.1)默认如此，可用 `compaction.background: false` 关闭。',f'压缩只改变之后发给模型的内容：模型从最近一次压缩开始读历史，数据库里的旧消息还在（[历史读取]({OC2}packages/core/src/session/history.ts)）。后台写好的摘要若因历史变化等原因没用上，那次模型调用的费用照样产生（[2.3.1 发行说明](https://opencode.ai/changelog/v2.3.1)）。单个工具输出超过 2000 行或 50 KiB 时会当场截断，只保留开头一段，全文另存为文件（保留 7 天）并在结果里给出路径（[输出截断]({OC2}packages/core/src/tool-output.ts)），这一步和压缩是两回事。'),('subagent 子会话',f'模型调用 subagent 工具时，服务新建一个记着父会话 ID 的子会话，把任务说明当作它的第一条输入，走和普通输入相同的 `Session.prompt` 流程；父会话的聊天记录不会复制过去。工具立即返回子会话 ID，子会话在后台运行，每次空闲时向父会话发一条后台结果消息；父会话可以凭这个 ID 继续给它派活，子会话还在跑时，追加的指令并进它当前这一轮（[subagent 工具]({OC2}packages/core/src/tool/plugin/subagent.ts)）。',f'子会话继承父会话的工作位置、元数据和会话级权限（[建会话]({OC2}packages/core/src/session.ts)），不会另开工作目录。几个子代理可以同时跑，主会话也在继续工作，改到同一批文件的风险比一次只跑一个时更大。默认只允许一层子代理（[深度限制]({OC2}packages/core/src/session/subagent-depth.ts)），子会话里不能再开子会话。')],
'例如让它“修复登录接口的报错，并让子代理查一下前端哪里调用了这个接口”。界面把这句话交给后台服务，服务记入收件箱并唤醒执行。第一步模型决定先读代码、跑测试，工具参数一到齐就开始执行，结果写进消息，下一步连同历史再发给模型。模型调用 subagent 后，服务新建子会话，立即把子会话 ID 告诉主会话；主会话接着修改后端，子会话在后台查找，空闲时把结论作为一条后台结果消息送回主会话。中途关掉终端，后台服务仍在执行；再次运行 `opencode` 会连上同一个服务，界面向服务取回会话和消息，再接上实时事件。服务本身意外中断时，重启后会自动续跑这一轮并接管还在跑的后台作业，这时先核对测试命令和改动是否已经做过，避免重复执行有副作用的操作。',
'OpenCode 1.x 以 SessionProcessor 处理模型流、以 task 工具委派子会话；2.x 换成收件箱、逐步执行器和事件投影这一套，源码里没有逐个模块的迁移对照，两者不能按名称一一对应。比较不同版本或从 OpenCode 衍生的产品时，要分别看进程划分、工具注册、压缩策略和存储方式。和界面、执行同在一个进程里的命令行代理相比，OpenCode 2 关掉界面后任务还能继续跑，代价是多了一个要管版本和端口的常驻进程，排查问题时也要分清界面、服务和数据库三处状态；子代理全部转到后台以后，还要多分清一类状态：哪些后台作业仍在运行。',
['page:opencode243-cli-default','page:opencode243-session-prompt','page:opencode243-runner-llm','page:opencode243-runner-step','page:opencode243-projector','page:opencode243-compaction','page:opencode243-subagent','page:opencode243-restart'])
add('A09','小型代理循环与树状会话如何组合','state',
['prompt／继续运行\nAgentMessage 输入','Agent 循环\n内层工具、外层跟进','模型边界转换\nconvertToLlm','工具结果\n加入当前消息','SessionManager\n条目与父子关系','当前分支\n选中的上下文路径','其他历史分支\n仍可回看','扩展与界面\n订阅事件、添加能力'],
'Pi 在代理内部使用 AgentMessage，到调用模型时才转换成模型接口消息。循环内层处理工具与插入的指令，外层接续排队的后续任务；会话管理器则用带父子关系的条目表达历史分支。这样“继续当前工作”“在旧节点另开一条思路”“扩展工具”不必全部硬编码进一个庞大工作流。',
[('循环边界','核心发出 agent、turn、message 等事件','界面可订阅事件，不能把显示层当成执行引擎。'),('消息转换','调用模型前才转成 Provider 可接受格式','自定义消息不是天然都能直接发送给模型。'),('历史树','当前节点决定选取哪条祖先路径','切换分支改变对话上下文，不自动回滚项目文件。')],
'试想你在修复方案 A 的一半返回旧节点，尝试方案 B。Pi 可以从历史树取出新的上下文路径，但文件仍可能含有方案 A 的改动。因此要配合 Git 或独立工作目录验证，而不是把对话分叉当成代码分支。',
'与 Step Code 相比，Pi 展示了更小的核心和可扩展的会话底座；调度、目标追踪等上层产品语义应以各自实际实现为准，不能从共同血缘反推。',
['pi:packages/agent/src/agent-loop.ts','pi:packages/coding-agent/src/core/session-manager.ts','pi:packages/coding-agent/docs/extensions.md'])
add('A10','运行时、上下文扩展与委派任务','tree',
['用户与任务入口\n编辑器／CLI／SDK','Agent Runtime\n协调任务生命周期','上下文扩展\n装配与 compaction','工具执行\n文件、命令与连接','子代理／团队入口\n按相应功能契约','结果与任务状态\n返回主代理','会话上下文\n保留后续所需信息','代码审阅与验收\n检查真实项目结果'],
'Cline 的可见实现已经包含运行时与上下文扩展，不宜只用“编辑器里一个聊天窗口”描述。运行时组织代理生命周期，上下文压缩作为独立能力参与长任务，子代理和团队功能再负责不同范围的协作。单个子代理调用与具有任务协调语义的团队不是同一层机制。',
[('Runtime','接收任务并协调代理执行','不同入口如何提供宿主能力，需要按发行版核对。'),('Context extension','在上下文容量约束下维持任务连续','压缩后仍需保留约束与尚未验证的结果。'),('Delegation','子任务与团队有各自生命周期','存在委派入口不等于每个模型都适配相同协作行为。')],
'例如修复跨前后端问题：先确认主任务目标，再给调查者明确代码范围；实现者提交改动后由主任务跑集成检查。看到多个代理已结束，只说明子任务生命周期结束，不能取代端到端验收。',
'与 Roo 的历史多模式相比，这里需要区分“同一个代理换职责”和“另一个执行实体接任务”。与 Kilo 的共同历史也不能替代对当前运行时的逐项比较。',
['cline:sdk/packages/agents/src/agent-runtime.ts','cline:sdk/packages/core/src/extensions/context/compaction.ts','cline:docs/features/subagents.mdx','cline:docs/cli/agent-teams.mdx'])
add('A11','产品配置怎样进入会话处理与压缩','loop',
['用户与 Kilo 入口\n任务及项目','会话与产品配置\n模型、工具与规则','模型响应流\n按所选渠道适配','Kilo SessionProcessor\n推进消息与工具状态','可用工具\n项目与外部服务','工具观察与消息\n持续更新会话','交付与审查\n实际 diff 和检查','Kilo Compaction\n处理过长上下文'],
'Kilo 的当前固定快照含有自身目录下的 SessionProcessor 与 compaction 实现。对使用者来说，这意味着不能只拿早期编辑器扩展的印象理解所有入口；应该追踪当前入口究竟把任务交给哪条运行路径。模型渠道决定如何调用模型，会话处理决定工具和消息怎样延续，两者分别影响任务结果。',
[('入口到运行时','产品可能有多个交互入口','此图聚焦所引 Session 实现，不声明覆盖全部商业后端。'),('流事件处理','消息和工具状态随响应推进','工具完成与文本完成应分别观察。'),('压缩策略','持续任务需要裁剪或概括历史','换模型后要重新验收窗口与工具结果兼容。')],
'当一项修复跨越多轮时，检查会话中是否保留最后一次失败测试、已修改文件和待办；若某工具执行成功却没有进入后续上下文，模型就可能重复操作。这类问题应沿会话处理链排查，定位工具结果是否进入后续输入。',
'与 OpenCode 比较时，看当前固定快照的差异；与 Roo 比较时，还要考虑维护状态与入口演变。这里保留实现血缘作为解释线索，不把它当作能力等价证明。',
['kilo:packages/opencode/src/kilocode/session/processor.ts','kilo:packages/opencode/src/kilocode/session/compaction.ts','kilo:README.md'])
add('A12','Agent、扩展工具与上下文预算','plugin',
['启动配置\nProvider 与扩展','Provider 适配\n具体模型请求','Agent\n组织消息和执行','桌面／CLI\n显示会话与进度','扩展工具清单\n模型可调用的能力','工具调用循环\n选择、调用、回填','扩展服务／MCP\n实际工具后端','会话与上下文管理\n保留、裁剪与压缩'],
'Goose 的扩展既是“增加功能”的入口，也是模型能接触到哪些工具的边界。Agent 把 Provider、消息与工具能力组合起来；上下文管理需要处理越积越多的历史与工具输出。工具描述本身也消耗输入空间，因此接入更多扩展并非没有代价。',
[('扩展注册','把宿主或外部能力暴露为工具','工具所在服务的授权与本地权限仍需单独核对。'),('Agent 组织','围绕会话反复请求模型与执行动作','模型替换后要验证调用参数和结果处理。'),('上下文管理','按容量处理历史与较长输出','细节被概括后，应能回到原文件或产物复查。')],
'例如从代码库和工单系统整理修复计划：先启用必要的代码与工单能力，Agent 收集观察并生成方案。若大量工单内容淹没上下文，可以缩小查询范围，或先整理成带来源的材料供后续引用。',
'与固定编辑器工具集相比，Goose 更强调可组合扩展；与通用工作流相比，具体调查顺序更多由代理动态决定。可组合性换来灵活性，也带来工具契约与预算管理工作。',
['goose:crates/goose/src/agents/agent.rs','goose:documentation/docs/guides/sessions/smart-context-management.md','goose:README.md'])
add('A13','协调器怎样管理主代理、模型与子任务','tree',
['终端输入\n会话 ID 与任务','Coordinator\n装配模型和工具','当前主代理\nSessionAgent','按配置构建的工具\n主任务可用能力','子代理执行\n独立任务调用','返回结果与用量\n汇入父任务信息','会话与排队提示\n取消、摘要和继续','终端交付\n检查文件与命令结果'],
'Crush 的 Coordinator 把 Provider、工具、主代理与子代理组合起来，而 SessionAgent 承担会话级执行。源码中可见排队提示、取消、摘要、子代理输出和父任务成本更新等职责。这说明漂亮的终端界面下面仍需要一套任务状态管理，不能把“界面不卡”理解成工具已经停止。',
[('Coordinator','构建模型和工具，并选择当前代理','配置错误可能发生在调用模型之前。'),('SessionAgent','在特定会话上运行任务','取消和排队以会话为边界，需要确认目标。'),('子代理汇总','返回子任务输出并处理用量关联','应统计整体成本，而非只看主代理响应。')],
'例如调查测试失败时，一条子任务阅读相关包，主任务处理复现环境。终端可以显示进度，但真正的交接是子代理返回的结论及证据。需要中止时，应区分取消当前会话与清除后续排队任务。',
'与 Pi 的可扩展小核心相比，Crush 的协调器集中承担更多终端产品所需的装配与管理；与云端代理工作台相比，实际开发环境仍需按本地配置维护。',
['crush:internal/agent/coordinator.go','crush:internal/agent/agent.go','crush:README.md'])
add('A14','代理循环如何把模型输出变成可执行动作','loop',
['终端任务\n项目与用户目标','AgentLoop 状态\n消息与运行配置','Mistral／所配模型\n响应与工具请求','工具请求处理\n校验和执行策略','工具运行\n文件与命令环境','观察返回\n继续下一轮','结束或中止\n检查最终项目状态','上下文与限制\n控制长任务成本'],
'Mistral Vibe 的重点是让终端任务经过一个可追踪的 AgentLoop：组织输入、获得模型响应、处理工具请求、加入观察，再判断是否继续。模型给出的行动建议要经过工具层才产生实际效果；文字里写“已修改”不等于磁盘上的文件已改变。',
[('循环状态','消息和配置决定下一轮请求','恢复时需要确认历史与实际工作目录对应。'),('工具调用','把结构化请求交给工具实现','工具参数、权限和环境是不同失败来源。'),('退出条件','结束、取消与限制触发应分别理解','达到预算上限不能算任务成功。')],
'在“修改配置并跑测试”的任务中，先读配置，再生成编辑动作，随后读取测试退出码与输出；若测试失败，就把具体错误带回下一轮。验收时将模型总结与文件差异、测试结果相互核对。',
'与围绕大量第三方扩展构建的平台相比，Vibe 的终端编码路线更集中；这种集中能减少配置分叉，但跨渠道模型适配仍应独立验证。图不推断未公开服务内部。',
['vibe:vibe/core/agent_loop/_loop.py','vibe:README.md'])
add('A15','会话控制与远程工作环境如何分开','remote',
['用户任务\nCanvas／其他入口','仓库与初始配置\n待处理代码','工作环境准备\n依赖、权限和运行位置','Agent 会话\n组织行动与观察','SDK／代理执行\n模型和工具接口','工作环境中的工具\nShell、文件与验证','事件和代码产物\n补丁、日志与状态','用户审阅\n接受、继续或退回'],
'OpenHands 的理解重点是把代理逻辑、运行环境与产品界面分开。用户可以在工作台里看到一个任务，但代码与命令必须在某个真实环境中执行；SDK 提供可编程的代理能力，界面负责呈现和操作任务。当前产品与 SDK 分仓后，旧单仓架构说明不能自动覆盖所有部署。',
[('会话控制','记录行动、观察与任务生命周期','关闭界面、停止会话和销毁环境不是同一个动作。'),('执行环境','提供仓库、依赖与工具副作用发生的位置','代理失败可能是环境准备失败，而非模型无法修复代码。'),('SDK 边界','让代理能力被其他宿主调用','SDK 开源不证明托管平台所有服务都公开。')],
'例如接手一个 issue：先准备指定提交与依赖，再启动会话；代理读代码、改文件并运行测试，工作台显示事件与变更。交付时应保留环境条件和补丁，才能解释为什么同一任务在另一台机器上表现不同。',
'与在当前终端直接改文件的代理相比，环境生命周期是这里的一等问题；与 Devin 相比，可读的 SDK 提供更多实现证据，但托管产品仍需按公开边界描述。',
['openhands:README.md','openhands-sdk:README.md'])
add('A16','编码动作与平台隔离后端的责任边界','host',
['任务与 Grok Build\nCLI 项目入口','代理运行配置\n模型、工具及策略','模型与上下文\n决定下一步动作','沙箱接口\nxai-grok-sandbox','工具请求\n命令与项目操作','平台执行约束\n按操作系统落实','文件及进程结果\n实际工作环境','任务观察与交付\n日志、变更与验收'],
'Grok Build 的开源路径中可以看到独立的沙箱库。它的价值是把“模型要求执行什么”与“宿主允许怎么执行”分开。图中的两条路径并非各自无约束运行：代理选择动作，隔离接口为受控执行提供环境边界，最终工具结果再回到任务。',
[('模型决策','输出待执行的动作','模型愿意遵守规则不能取代技术限制。'),('沙箱库','抽象并落实平台相关执行约束','不同系统、配置和启动方式需要分别确认。'),('工作结果','文件变更和进程输出反馈给代理','中止任务后仍应检查已经产生的副作用。')],
'例如请求运行项目测试：模型提出命令，工具路径结合执行配置启动进程，再把退出状态和输出送回会话。若因隔离条件被拒绝，应检查被限制的路径或能力，不应把拒绝解释成代码测试失败。',
'与只提供命令确认弹窗的包装器相比，独立沙箱实现给了更具体的边界证据；与 Codex 相比，也不能因为都使用平台沙箱，就认为策略与默认权限完全相同。',
['grok-build:crates/codegen/xai-grok-sandbox/src/lib.rs','grok-build:README.md'])
add('A17','会话宿主、工具档案与有限编排','tree',
['用户任务与目标\nTUI／RPC','AgentSession 宿主\n运行、取消与持久化','agent-core 循环\n模型与工具往返','workflow VM\n受限脚本编排','RPC 子代理\n继承 cwd 与信任','子任务结果与用量\n回到前台调用','会话／编排日志\n恢复与观察','宿主续轮决策\n目标、停止与预算'],
'Step Code 在代理循环之上增加了产品宿主与编排语义：AgentSession 管理运行、压缩和取消，工具档案决定模型可见能力，workflow 在独立 VM 中组织子调用。子进程虽然有自己的代理轨迹，却继承父任务工作目录和项目信任，因此“进程分开”并不等于“文件天然隔离”。',
[('工具档案','按模型和运行方式选择暴露能力','模型能调用的工具受具体档案约束。'),('有限扇出','宿主启动的子代理禁止再次启动子代理、workflow、cron 或 goal','限制递归与后台任务逃逸；不等于禁止对子任务继续发消息。'),('目标与预算','宿主在一轮落定后决定是否安排续轮','预算阻止新调用，已在运行的一批仍可能超出剩余额度。')],
'例如主任务用 workflow 并行调查三个模块：每个子调用先进入进度记录，再等待并发槽位；结果回到当前编排。用户取消时，请求需要沿宿主取消路径传递到正在运行的任务。需要持续目标时由宿主管理下一轮，不能让子代理自行留下无人接管的定时任务。',
'与 Pi 的差异落在宿主、模型工具档案和编排生命周期。与 MiMo 的 exec 相比，workflow 会管理子代理任务；二者虽然都执行脚本，却不是相同职责的脚本工具。',
['page:step-code-agent-session','page:step-code-tool-profile','page:step-code-orchestration-lifecycle','page:step-code-goal-lifecycle'])

add('B01','编辑器现场、模型适配与专用子代理','tree',
['用户与 Agent 面板\n目标、选择内容与规则','主 Agent\n模型专用提示与工具','代码／网页检索\n补充当前任务背景','终端与编辑工具\n执行并收集观察','专用子代理\n独立窗口与工具配置','结果回到主任务\n结论与必要证据','会话及项目变更\n两类状态分别检查','用户审阅\n接受改动、运行验收'],
'Cursor 的公开说明强调，Agent 会围绕支持的模型调整提示和工具；具体请求会随模型路线与产品策略调整。编辑器提供当前代码现场，检索补充未知部分，子代理则在自己的上下文中完成较窄的任务。这里的架构图是公开职责拆解，未推断其索引服务或服务端调度的内部实现。',
[('编辑现场','选区、文件与项目规则提供初始上下文','当前打开的文件不等于任务涉及的全部代码。'),('模型适配','模型与提示、工具一起形成工作方式','同型号在其他 Harness 上未必表现相同。'),('子代理','独立上下文处理调查或专门工作','减少主窗口负担，但需要准确交接证据。')],
'例如改认证流程：主任务掌握需求，检索定位入口，子代理调查测试约束，主任务实施并跑检查。若调查结论缺少文件位置，主任务仍需重新核实；委派节省的是上下文与分工成本，不是免除验收。',
'与纯模型聊天窗口相比，Cursor 的价值来自编辑现场与模型适配；与 Zed 承载外部代理的路线相比，这里许多策略由产品整体决定。',
['page:cursor-agent','page:cursor-subagents'])
add('B02','本地编辑器代理与云端分支任务的交接','remote',
['用户或集成入口\n描述仓库任务','仓库与项目指令\n当前分支和目标','云端任务准备\n研究／计划／执行','Copilot 云端会话\n持续迭代任务','代理与可用工具\n阅读、修改和测试','云端仓库分支\n提交及运行日志','差异与可审查产物\n需要时创建 PR','开发者审阅\n继续迭代或合并'],
'Copilot 是产品家族，不能用一张图混同编辑器 Agent 与云端 Agent。这里把更容易被误解的云端路径展开：任务在 GitHub 侧研究、规划并修改分支，用户可先迭代，之后再创建 PR。不同集成入口支持的阶段并不完全相同；本地编辑器任务则作用于开发者环境，不能套用云端执行位置。',
[('入口差异','GitHub 页面与其他集成可提供不同任务步骤','先核对所选入口支持的研究、计划与建 PR 步骤。'),('状态载体','云端分支、提交和日志承载工作结果','聊天总结不是唯一证据，应检查实际 diff。'),('交付门槛','生成修改、创建 PR 与合并是不同阶段','代理完成任务不代表变更已进入主分支。')],
'例如让云端代理修一个 issue：先限定仓库与预期行为，审查计划和改动，必要时继续追问，确认后形成 PR。验收要包含运行日志与回归测试，也要检查改动是否只落在目标分支。',
'与本地终端代理相比，云端路线减少占用当前工作区，但依赖远程环境和仓库集成。与 Jules 相比，主要区别应查入口、计划交互与交付契约，而非都叫“云代理”就视为同一种产品。',
['page:copilot-agent','page:copilot-models'])
add('B03','远程工作机、会话控制与知识材料','remote',
['任务入口\nWeb／集成／API','仓库与知识背景\n项目文档和约束','工作环境准备\n托管或相应部署','Devin 会话\n计划、操作与观察','代理控制的工作机\n开发所需工具','终端／编辑／浏览\n真实环境中的动作','过程与代码产物\n日志、补丁与交付','用户检查与接续\n反馈、验收和合并'],
'Devin 路线把一台能够开发的软件环境交给代理，工作台负责把它的操作过程呈现给人。代码知识材料帮助定位和理解，但不替代运行环境中的真实文件。Devin Desktop、旧 Windsurf 路线与云端 Devin 的入口和交付方式需要分别判断；图只展开远程任务路径。',
[('环境状态','依赖、进程和文件在工作环境内持续变化','恢复聊天不保证缺失依赖或失效凭据自动恢复。'),('任务状态','计划、观察、暂停与接续围绕会话组织','远程任务可能在浏览器关闭后继续，须看实际部署契约。'),('知识背景','代码知识与仓库资料辅助理解','知识索引与当前分支可能不同步，关键结论应回到代码。')],
'例如委派版本升级：准备仓库与升级约束，代理在工作机上改依赖并运行检查。若构建因私有包认证失败，应先解决环境问题；让模型重新规划无法凭空补齐访问条件。',
'与编辑器里的短任务助手相比，远程工作机承载更多环境生命周期。与 OpenHands 相比，Devin 商业运行时的可见证据较少，因此不能画成已经审计过的内部服务图。',
['page:devin-index','page:devin-index-a-repository','page:devin-devin-outposts-self-hosted-infrastructure'])
add('B04','共享 Harness、界面工具与配置作用域','host',
['IDE／CLI／Web／移动\n不同交互入口','共享 Harness\n循环与配置规则','本地会话\n开发者机器','云端会话\n托管沙箱','编辑器／本地工具\n可由客户端提供实现','云端仓库与工具\n克隆、构建与修改','项目配置 .kiro\nsteering／specs／hooks','会话与审阅\n本地变更或 PR'],
'Kiro 官方把多入口描述为共享同一 Harness，但执行地点随入口变化。IDE 还可以用编辑器自身 API 替代部分内置文件操作，说明界面并非完全没有执行职责。项目级配置跟随仓库，用户级配置跟随本机账户，工作区信任另存于机器侧；三者分开，是为了避免仓库自行给自己授予信任。',
[('项目配置','规则、规格、代理和 Hooks 可随仓库分发','团队共享行为材料，不等于共享每个人的授权。'),('客户端工具','IDE 可贡献编辑器原生能力','同一循环在不同入口可能调用不同工具实现。'),('本地与云端','相同逻辑在不同机器执行','依赖、凭据、网络与交付方式需要重新确认。')],
'例如按规格增加一个接口：项目中的规格与设计约束引导实施；本地会话改当前工作区，云端会话则在克隆环境中完成并交付。迁移入口时，同时核对对话、项目配置和所需依赖。',
'与以自由聊天为中心的工具相比，Kiro 把规格与共享配置放在显眼位置；与 ACP 宿主相比，它公开强调的是共享自身 Harness，而非任意外部代理都由界面统一接管。',
['page:kiro-how','page:kiro-specs'])
add('B05','计划、IDE 项目理解与开发者检查点','workflow',
['用户开发目标\nJetBrains 工作环境','计划／设计阶段\n明确实施范围','用户确认或调整\n按可见产品流程','项目阅读与代码分析\nIDE 提供开发现场','Junie 任务执行\n多步修改与验证','编辑与运行检查\n使用可用项目工具','过程与代码变化\n可审阅的工作结果','开发者验收\n继续、纠正或接受'],
'Junie 的公开产品流程强调先整理需求、设计和交付阶段，再进行代码工作。理解它时要把 IDE 提供的项目现场、代理的任务判断以及用户检查点分开：代码分析帮助代理定位，计划帮助人确认方向，实际正确性仍由修改和验证结果决定。闭源内部如何建立索引与安排模型请求并未在此得到源码证明。',
[('计划材料','把目标转为可检查的实施路径','计划合理不代表生成代码已经正确。'),('IDE 现场','项目结构、编辑和运行工具提供执行背景','能力与具体 IDE、版本和配置有关。'),('用户接续','审阅与反馈影响后续任务','按任务影响安排必要的审阅与反馈。')],
'例如给服务增加字段校验：先确认校验位置与兼容要求，再在 IDE 中定位实现，修改并运行相关测试。若计划与现有项目结构不符，应在实施前纠正背景；若测试配置失败，则需要单独处理环境。',
'与终端代理相比，Junie 直接服务于现有 IDE 工作方式；与规格文件驱动的路线相比，是否把计划长期保存为项目资产，需要依具体产品功能判断。',
['page:junie-home'])
add('B06','宿主编辑器与外部代理之间的 ACP 边界','host',
['Zed Agent Panel\n线程与用户交互','入口选择\nZed Agent 或外部代理','Zed 自身模型路线\nZed 管理的 AI 功能','ACP 会话连接\n与外部进程通信','Zed 管理的工具\n对应入口能力','外部 Agent 运行时\n认证、模型与工具','编辑器文件与审阅\n开发者工作区','线程事件与结果\n宿主展示、用户检查'],
'Zed 承载外部 Agent 时，ACP 是编辑器和独立代理之间的通信协议。Zed 管线程界面，外部代理通常管自己的运行时、登录、模型和工具。另一条 Zed 自身模型路线有自己的配置；在其中填入 API Key，并不自动完成外部 Claude、Codex 或 Cursor 的认证。',
[('宿主界面','展示线程、消息和编辑结果','统一界面不等于统一计费、数据留存或权限实现。'),('ACP 连接','把任务与事件传给代理进程','协议兼容要连同工具和会话恢复一起验证。'),('外部运行时','拥有其原生配置及 Provider 关系','切换代理可能改变工具语义与账单归属。')],
'例如在 Zed 内使用 Codex：从外部代理入口启动并按其流程登录，随后由 Codex 的运行时处理任务；Zed 呈现交互与变更。排错时先判断是编辑器连接失败，还是代理认证、模型调用或工具执行失败。',
'与自带完整代理策略的 IDE 相比，Zed 更明确地保留宿主与外部代理边界。与 CodeCompanion 的双路线相似，但原生界面与协议集成细节仍不同。',
['zed:docs/src/ai/external-agents.md'])
add('B07','任务工作台、项目上下文与交付检查','workflow',
['用户目标\nTRAE Agent／IDE Mode','项目与任务背景\n需求、代码及规则','计划与用户反馈\n确认工作方向','资料和项目调查\n补足缺失背景','产品代理执行\n按入口支持的能力','开发与预览工具\n编辑、运行和检查','可见变更与结果\n产物及执行过程','用户验收\n行为、范围与可维护性'],
'合并后的 TRAE（Agent Mode 与 IDE Mode）的公开产品定位围绕任务工作台与开发流程。较细一层应追踪“需求怎样进入项目、代理从哪里取得背景、改动在哪里执行、用户怎样验收”。这些是公开可见的责任边界，并非已经确认的服务端模块。尤其不能拿 bytedance/trae-agent 的研究代码直接给商业产品画内部实现图。',
[('任务输入','需求和项目材料影响执行范围','模糊目标容易得到能演示但不符合约束的结果。'),('开发现场','编辑、运行和预览能力依产品入口开放','浏览器预览成功不证明后端和异常路径正确。'),('结果接收','过程、文件与实际行为共同构成交付','研究仓库的日志字段不能套到商业界面。')],
'例如制作带登录的原型：先给出真实角色与权限规则，再让代理实现并预览；验收应包含未登录、无权限和异常数据。遇到问题时区分需求遗漏、工具执行失败和产品能力边界。此路径是试用分析，不是运行实测。',
'与 H04 的研究框架相比，这里评估的是商业工作流与交付体验；与 Replit 相比，是否包含完整托管部署链应按所选产品和入口确认。',
['page:trae-home'])
add('B08','代码上下文引擎与执行代理的分离','retrieval',
['仓库与工作资料\n允许访问的代码','上下文引擎\n理解与组织项目材料','可供检索的项目知识\n与源代码保持关联','用户问题／任务\n来自 Auggie 或宿主','相关代码检索\n取得任务所需片段','带背景的任务输入\n代码位置与证据','执行代理与模型\nAuggie 或外部 Harness','行动及验收结果\n仍回到真实项目'],
'Augment 的 Context Engine 可以通过 MCP 为其他工具提供代码背景，因此“检索层”和“执行代理”不能画成同一个盒子。Auggie 可以消费背景并行动，其他 Harness 也可通过连接取得上下文。检索服务帮助回答“该看哪里”，具体编辑、权限与长任务循环仍由执行宿主承担。',
[('项目知识','组织仓库信息以便相关检索','索引状态、可见范围和源分支需要核对。'),('MCP 接口','向其他 Harness 暴露上下文能力','接入 Context Engine 不会自动替换对方的整个运行时。'),('执行宿主','模型决策与工具动作发生在相应代理中','一项结果可能同时受检索质量和执行策略影响。')],
'例如排查跨仓库接口不一致：上下文引擎帮助找出调用关系，代理再读取关键实现、形成修改并测试。如果返回的是旧分支材料，再强的执行模型也可能改错方向，应先确认资料时效和出处。',
'与单纯增加上下文窗口相比，相关性筛选更重要；与 Open WebUI 的文档检索相比，这里重点是代码项目关系，并不据此推断两者使用相同索引算法。',
['page:augment-context-engine-mcp','page:augment-auggie','page:augment-using-agent'])
add('B09','主模式、专用子代理与模型角色','tree',
['用户任务\nAmp 会话','模式选择\n模型、提示、工具组合','主 Agent\n推进任务并作决策','专用子代理\n处理范围明确的工作','Oracle 等辅助角色\n分析与规划支持','结果交接\n返回结论及证据','主会话上下文\n整合必要信息','实施与验收\n检查真实修改结果'],
'Amp 官方把模式描述为模型、推理强度、系统提示、工具与辅助角色的组合。主代理推进任务，专用子代理在自己的窗口处理一部分工作，Oracle 等角色承担困难推理或规划。因此选择模式不等于只在下拉框换一个模型，辅助调用也属于整项任务的运行路径。',
[('模式组合','角色和工具策略随模式一起变化','比较模式时不能把结果差异全部归因于模型。'),('独立窗口','子代理隔离其长调查上下文','交接遗漏仍会影响主任务判断。'),('辅助角色','支持性模型处理特定工作','总成本应包含这些调用与重试。')],
'例如复杂迁移：主代理协调实施，专用调查找出旧 API 使用点，困难设计问题交给分析角色。最终仍由任务验收检查是否遗漏调用方；多个角色给出一致意见并不构成正确性证明。',
'与用户逐个配置 Provider 的开放终端工具相比，Amp 更强调产品化的角色配方。它降低搭配成本，同时减少使用者对每次内部模型分配的控制。',
['page:amp-modes-models','page:amp-agent-to-agent'])
add('B10','主 Droid、专用子任务与较长任务的组织','tree',
['用户目标\nDroid 任务入口','任务组织\n说明、计划与边界','主 Droid\n推进当前工作','自定义子 Droid\n专门职责与模型','可用工具与连接\n具体开发操作','子任务与工具结果\n返回主任务','会话及任务材料\n供接续与审查','交付与验证\n文件、测试和审阅'],
'Factory 的 Droid 路线把执行代理与可配置的专门角色组合起来。公开资料中的子代理、模型选择与 Missions 等任务组织方式应分层理解：角色配置回答“谁擅长哪一段”，长任务组织回答“怎样推进和验收整个目标”。图只表达这些可见职责，不推断其商业调度服务内部。',
[('主任务','保留目标、范围与最终交付责任','不能因为子任务完成就跳过集成验证。'),('子 Droid','以专用说明、工具和模型承担一段工作','角色名称应落实为输入输出与工具边界。'),('模型渠道','产品支持的模型或 BYOK 路线','渠道可用不等于所有任务功能完全等价。')],
'例如把一个旧模块迁到新接口：先建立整体验收条件，再分别调查依赖、修改实现与检查回归，主任务汇总差异。对于长任务，保留计划、完成状态与失败证据，比不断扩充角色数量更有价值。',
'与 Amp 相比，两者都有角色分工，但可配置维度和任务组织契约应分别查证。与固定工作流相比，Droid 的具体执行仍有较多代理动态决策。',
['page:factory-subagents','page:factory-factory-missions','page:factory-byok'])
add('B11','真实终端、代理会话与云端自动化','host',
['Warp App／CLI\n交互式用户入口','Warp Agent\n任务、规则与技能','本地终端环境\n开发者机器或 SSH','Automation Platform\n云任务与触发入口','Shell／交互式程序\n实时终端输入输出','云端运行环境\n相应任务与工具','执行观察和代码变更\n代理据此调整行动','会话审阅与交付\n检查结果、接续任务'],
'Warp 的终端不是只用来显示文本的窗口。代理可以在真实终端中运行命令并读取动态输出，这与一次性执行命令后收集字符串的工具有区别。App、CLI 与云端自动化提供不同入口；规则、技能和上下文可以共享，但本地与云端的进程、凭据及环境仍然不同。',
[('终端状态','交互程序可能等待输入而非已经退出','提示符、退出状态和实时输出都影响后续动作。'),('代理入口','App 与 CLI 承载同一产品路线','终端模拟器和代理运行时仍是不同概念。'),('云自动化','触发、环境与运行观察由平台承担','计划触发不等于当前本地会话一直在线。')],
'例如在数据库 Shell 中排查问题，代理需要理解当前程序状态再发送下一步输入。若改为云端定时任务，应重新准备连接和运行环境；复制聊天记录不能搬走仍在本机运行的进程。',
'与纯聊天终端界面相比，Warp 的差异在真实终端交互；与 n8n 相比，其自动化更围绕代理运行环境，而非首先围绕显式业务节点图。',
['page:warp-agents','page:warp-cli'])
add('B12','任务、可检查产物与浏览器观察','workflow',
['用户开发目标\n编辑器／Agent Manager','任务规划\n拆分工作和验证步骤','用户反馈\n围绕任务与产物','项目和资料调查\n取得实施背景','Agent 多步执行\n推理与工具调用','编辑／终端／浏览器\n执行并观察结果','Artifacts 可检查产物\n计划、说明与结果证据','开发者审查\n对照需求与实际行为'],
'Antigravity 的公开 Agent 说明把任务、产物和工具放在一起：代理不仅写代码，也能通过浏览器观察运行结果，并用产物与用户沟通。这里的产物是可检查的工作材料，不应理解为模型内部记忆的完整镜像。多会话并行增加工作容量，也增加工作区和结果归属管理的需求。',
[('任务组织','把目标拆成可跟进的工作','状态显示完成仍须对照验收条件。'),('浏览器工具','观察界面和运行反馈','看见页面不代表已经验证所有权限与异常路径。'),('Artifacts','向人展示计划、结果及证据','产物有解释价值，但应能对应当前代码版本。')],
'例如修复表单交互：代理先修改前端，再用浏览器触发流程，记录可检查结果。若用户随后改了代码，旧截图与旧报告不能为新版本背书；应把证据和当前实现对应起来。',
'与只在终端里运行测试的代理相比，浏览器观察扩展了反馈范围；与远程工作机路线相比，具体工具运行位置和账户权限仍需按当前入口确认。',
['page:antigravity-agent','page:antigravity-index'])
add('B13','从需求到可运行应用的环境链','remote',
['自然语言目标\n应用、页面或其他产物','项目与产品需求\n数据、角色及约束','开发环境准备\n依赖和可用服务','Replit Agent\n计划与多轮实施','代码与项目工具\n生成、编辑和运行','应用预览与测试\n反馈真实运行状态','项目与部署材料\n文件、配置及产物','用户验收与发布选择\n确认行为和运行成本'],
'Replit Agent 的路线把开发环境、运行预览与产品交付紧密结合。对外行用户，这降低了从想法到能打开页面的门槛；对架构理解，则必须区分“代码生成完成”“应用测试通过”和“应用已经发布”。三者依赖的环境、数据与操作并不完全相同。',
[('项目环境','代码与依赖在产品环境中组织','迁出时要带走配置和数据依赖，而不只下载源文件。'),('运行反馈','预览和应用测试参与迭代','演示路径可用不等于生产异常路径可靠。'),('交付阶段','开发、发布与持续运行有不同成本','Agent 使用费不能代表应用上线后的总费用。')],
'例如生成预约系统：先明确用户身份、时区和重复预约规则，再实现并测试。预览成功后，仍需核对真实数据、认证、部署配置和回滚方式，才能判断它是否适合长期使用。',
'与现有仓库中的编码代理相比，Replit 更强调完整应用起步；与 Dify 的业务流程应用相比，交付的是可运行软件项目，其维护责任也随之增加。',
['page:replit-agent','page:replit-build-with-agent','page:replit-autonomy'])
add('B14','Quest 任务、知识背景与代码审阅','workflow',
['Quest 任务创建\n场景与执行模式','Spec／目标与上下文\n确认需求和约束','任务状态与交互\n运行、等待或完成','知识背景\nRepo Wiki／卡片／记忆','Agent／Experts 执行\n按创建时的策略','终端／浏览器／文件\n实际开发操作','Summary 与 Review\n规格、引用和 diff','审查与提交\n接受、拒绝、commit／PR'],
'Qoder 的 Quest 把任务作为较完整的工作单元：创建时选择场景和模式，执行中可以查看步骤与资料引用，之后在 Review 中审查文件差异。Repo Wiki、知识卡片和记忆帮助提供背景，但最终修改仍需对照当前仓库。官方文档还区分对话编辑触发的回滚与普通持续追问，不能把所有“返回上一条”都理解成相同操作。',
[('任务配置','场景与 Agent／Experts 策略在创建时确定','运行后并非所有设置都可随意切换。'),('知识与引用','资料进入执行，并可在 Summary 中查看','知识背景需要核对当前版本，不能替代实际代码。'),('审阅与回滚','Review 支持检查或拒绝改动；编辑消息有其回滚语义','操作前确认影响的是对话、文件还是两者。')],
'例如按 Spec 新增 API：先确认接口约束，执行时查看所引用的仓库知识，完成后逐文件审查，再提交。若重写旧消息，应先理解文档中的工作区回滚行为，避免把已经手工修改的内容当成普通聊天重试。',
'与 ZCode 的会话分叉相比，文件是否回滚是实质差异；与一般编辑器聊天相比，Quest 把任务状态和审阅面板连接得更紧密。',
['page:qoder-quest','page:qoder-overview'])
add('B15','产品入口、项目工具与模型渠道','loop',
['用户与 CodeBuddy\n按所选入口发起任务','项目规则与上下文\n文件、需求和当前状态','所选模型渠道\n依版本与账户支持','代理工具请求\n读写和执行意图','开发工具与连接\n作用于相应环境','观察与任务进度\n回到会话继续判断','变更与结果审阅\n验证项目真实行为','上下文组织\n持续任务所需材料'],
'CodeBuddy 的公开能力应按具体入口、地区和账户理解。较细一层可以确定的是：用户资料要进入上下文，模型产生工具意图，工具在相应环境执行，再把观察送回任务。图采用这种公开接口级拆解，不给尚未公开的内部调度器、存储引擎或压缩算法杜撰名称。',
[('入口与环境','IDE、其他客户端或服务对应不同使用条件','先确认当前入口支持的工具与执行位置。'),('模型渠道','模型选择经过产品提供的接入方式','一个渠道能聊天，不证明所有 Agent 功能等价。'),('结果检查','任务输出应与代码变更和运行结果对应','界面成功提示不能代替具体行为验收。')],
'例如修复业务规则：提供受影响模块与不能改变的行为，让代理读取实现、修改并检查。若想换模型，应在同一入口、相同初始代码和权限下重做任务，才能更清楚地比较差异。',
'与能够逐文件分析的开源循环相比，这里的内部证据较有限；与其他商业开发工作台相比，入口、渠道及实际执行边界比模型列表长度更有选型价值。',
['page:codebuddy-cn','page:codebuddy-index'])
add('B16','主会话、侧边讨论与分叉历史的不同语义','state',
['用户与工作区\n项目或无项目任务','主 Agent 会话\n目标与执行模式','模型与可用工具\n按产品配置执行','工作区文件\n实际变更与运行结果','已完成消息节点\n可作为分叉起点','新的对话分支\n继承允许的历史','原会话继续保留\n两者共享工作区','侧边讨论与记忆\n另按各自契约使用'],
'ZCode 的会话分叉有明确的产品语义：从干净完成的助手消息处分出历史，而不是复制所有后台运行状态；排队输入、在途工作和后台任务不会一并复制。更重要的是，分叉不回滚磁盘文件，两个会话仍面对同一个工作区。侧边讨论与分叉分别具有自己的状态语义，使用前核对各自的隔离范围。',
[('分叉起点','已完成的助手消息才可作为起点','失败的半条回复或工具结果不能随意当恢复点。'),('共享文件','两条会话操作相同工作区','同时实施不同方案可能互相覆盖。'),('接续状态','队列与后台工作不随历史复制','新会话需要重新确认正在运行的操作。')],
'例如在方案 A 后分叉讨论方案 B：新对话有继承的历史，但文件仍含当前改动。应先查看 diff，再决定只讨论、创建代码分支或实施；不能以为“新分支”已经自动给你一份干净仓库。',
'与 Qoder 编辑旧消息触发的回滚不同，ZCode 明确把对话分叉和文件回滚分开。与 Pi 的树状历史相似之处在于上下文分支，具体宿主状态仍各自管理。',
['page:zcode-agent'])
add('B17','Neovim 上下文、模型适配与委派工具','tree',
['Neovim 中的需求\n选区、缓冲区与项目','Avante 交互与 LLM 层\n组织请求及模型输出','Provider 适配\n按配置访问模型','编辑器与项目工具\n文件和开发操作','dispatch_agent\n独立范围的调查／工作','工具与委派结果\n回到当前请求流程','缓冲区和磁盘状态\n接受修改、保存文件','开发者检查\ndiff 与项目测试'],
'Avante 把 Neovim 的编辑现场接到模型与工具流程中，LLM 层和 dispatch_agent 说明它并非只生成待复制的代码。理解编辑器插件时，还应单独看缓冲区：屏幕中已改的内容、磁盘文件和 Git 差异可能处于不同阶段。图聚焦所引直接请求与委派路径，不宣称覆盖所有可选外部 Agent 接法。',
[('LLM 层','处理请求、输出及工具衔接','模型格式与工具契约需要一起适配。'),('dispatch_agent','把明确范围交给另一个任务执行实体','返回结论必须能支撑主任务继续。'),('编辑器状态','修改可能先体现在缓冲区','验收前确认保存状态与实际测试读取的文件一致。')],
'例如修改 Lua 插件配置：先提供目标选区，再让代理调查相关模块，审查生成修改并保存，最后运行对应检查。若测试仍读到旧文件，问题可能出在未保存的缓冲区，而非代理忽略了改动。',
'与独立终端代理相比，编辑器现场是优势也是额外状态；与 CodeCompanion 相比，两者都需理解适配路径，但交互设计和工具实现不能混为一谈。',
['avante:lua/avante/llm.lua','avante:lua/avante/llm_tools/dispatch_agent.lua','avante:README.md'])
add('B18','HTTP 模型适配与 ACP 代理适配的双路线','host',
['Neovim 中的任务\n聊天、选区与代码','CodeCompanion\n交互和适配配置','HTTP Adapter\n直连模型服务','ACP Adapter\n连接外部代理进程','插件侧请求与工具\n当前入口的执行职责','外部 Agent\n自身认证、工具与会话','开发者工作区\n缓冲区、文件与命令','结果呈现与审阅\n按实际路线检查'],
'CodeCompanion 的 HTTP 与 ACP 适配层连接的对象不同。HTTP 连接的是模型接口，宿主需要组织工具调用；ACP 连接的是已经带有自身工具和会话逻辑的代理进程。两种配置都可能显示为聊天，但执行权、认证和恢复责任的位置不同。',
[('HTTP 路线','模型服务返回生成内容与工具意图','插件和配置需承担相应执行组织。'),('ACP 路线','独立代理通过协议与编辑器沟通','模型和原生设置可能由外部代理管理。'),('共享界面','同一编辑器呈现不同运行路线','不能因为 UI 一样就沿用另一条路线的权限结论。')],
'例如同样让它修改一份配置：HTTP 路线要检查插件工具是否开放，ACP 路线要检查外部代理是否登录、是否有访问工作区的权限。排错从适配入口开始，能避免反复修改无关的模型字段。',
'与 Avante 的直接代理能力相比，CodeCompanion 的双适配边界尤其值得单列；与 Zed 类似，编辑器可以是代理宿主，而不必拥有对方完整运行时。',
['codecompanion:lua/codecompanion/adapters/http/init.lua','codecompanion:lua/codecompanion/acp/init.lua','codecompanion:README.md'])
add('B19','企业配置、任务自治与开发者反馈','workflow',
['开发者目标\nTabnine Agent 入口','项目背景与配置\n组织允许的模型和能力','检查点与反馈\n复杂任务请求接续','代码调查与计划\n解释任务处理方向','自主任务执行\n按所配开发环境行动','开发工具\n重构、测试与文档操作','结果和变化说明\n让用户判断进展','开发者验收\n正确性及组织要求'],
'Tabnine Agent 的公开说明强调面向目标的自主工作，同时保留与开发者紧密的反馈循环。它与补全、即时问答的区别在于会主动推进多步任务；与无人值守的批处理相比，又会在需要时请求输入或继续执行。企业可选模型和部署条件应结合组织实际配置理解，图不推断私有实现。',
[('组织配置','模型、服务和功能受组织条件影响','公开型号列表不能代表每个账户可用。'),('任务检查点','复杂工作可要求用户提供反馈或接续','等待确认不是模型没有能力继续。'),('项目交付','结果包含修改、测试或文档','合规与代码正确性需要分别验收。')],
'例如按公司约定补全测试：先给出测试框架和禁止改动范围，代理调查并实施，开发者在检查点确认方向，最后查看测试行为和代码差异。不能仅因为工具属于企业产品就跳过项目验证。',
'与独立个人 CLI 相比，组织配置和开发者反馈是重要维度；与云端分支任务相比，实际执行位置仍需按部署和入口核对。',
['page:tabnine-agent','page:tabnine-settings','page:tabnine-models'])
add('B20','计划审批、云端工作区与异步交付','remote',
['用户提交任务\n仓库与目标','仓库指令\nAGENTS.md 等背景','云端环境准备\n项目依赖和执行条件','任务计划\n用户审阅与批准','Jules 执行任务\n修改并检查代码','工作环境工具\n测试与命令反馈','代码结果与过程\n查看修改及状态','用户接收交付\n审查后继续或合并'],
'Jules 的公开流程把任务提交、计划审查和代码执行分开。它读取仓库中的项目指令以改善计划，然后在云端环境中完成工作。异步的价值是不用一直占着本地会话，但前提是任务能被完整描述，环境能独立复现，结果也能通过明确条件验收。',
[('计划阶段','代码变化前可审阅并批准计划','计划描述遗漏限制时，应在实施前补充。'),('仓库背景','AGENTS.md 等材料进入理解过程','仓库指令不能替代真实依赖与运行配置。'),('异步结果','执行完成后接收代码及过程信息','等待完成与代码已合并是两回事。')],
'例如委派补一组单元测试：任务中说明目标模块、框架和覆盖要求，审阅计划后让云端执行。拿到结果后检查是否真正触发目标行为；只增加几个始终通过的断言不算完成需求。',
'与当前编辑器内的即时协作相比，Jules 更依赖清楚的交接和可复现环境；与 Copilot 云端任务相比，应比较计划、集成和交付契约，而不只比较最终生成多少文件。',
['page:jules-docs','page:jules-api'])

add('C01','当前对话、持久记忆与委派的三种状态','tree',
['用户消息\n终端或相应消息入口','Conversation Loop\n一轮请求与工具调度','当前会话历史\n含压缩与重试处理','Memory Manager\n可跨任务保留的资料','delegate 工具\n范围明确的子任务','工具观察和子结果\n回到本轮会话','会话记录与记忆更新\n职责分别管理','答复与任务成果\n核验后再复用'],
'Hermes 将单轮对话的请求、工具调度、重试与压缩放在 conversation loop 中，持久记忆则由专门模块管理。二者最容易被混淆：对话中出现过一件事，不代表它已经成为长期可用的记忆；记忆中保存了一个结论，也不代表它对今天的任务仍然正确。委派又是第三种状态，应带着明确输入返回结果。',
[('当前会话','保持正在进行的任务与观察','压缩改变输入组织，不能代替重要成果归档。'),('持久记忆','为后续任务保留可复用背景','需要核对适用范围、来源和过期信息。'),('委派','把一部分工作交给子任务','子结果应经过主任务核验再进入长期资料。')],
'例如持续整理个人知识库：当前会话处理这批材料，委派只调查指定主题，最终确认的偏好或事实才作为长期背景。若把一次猜测长期记住，后续任务会反复沿用错误，因此验收应包含“写入了什么记忆”。',
'与以仓库为中心的 CLI 相比，Hermes 更突出跨任务持续性；与 OpenClaw 相比，长期记忆与常驻消息网关仍是不同架构维度。',
['hermes:agent/conversation_loop.py','hermes:agent/memory_manager.py','hermes:tools/delegate_tool.py'])
add('C02','常驻网关、控制客户端与设备节点','plugin',
['消息渠道\n用户从各入口发消息','控制客户端\nApp／CLI／Web 管理','Gateway 常驻进程\n会话路由与连接管理','设备 Nodes\n声明身份及能力','会话队列与路由\n选择任务处理上下文','Agent Loop\n模型与工具运行','设备／宿主能力\n执行获准的操作','会话与记忆资料\n记录、恢复及检索'],
'OpenClaw 以常驻 Gateway 为中心，连接不同渠道与运行组件。消息渠道、控制客户端和设备节点都是连接方，但职责不同：客户端管理与查看，节点声明设备能力，代理循环负责具体推理与工具往返。官方说明要求同一宿主的消息连接由网关统一拥有，避免多个进程争抢同一个渠道会话。',
[('控制平面','客户端通过 WebSocket 与 Gateway 通信','关闭一个客户端不等于网关和代理已停止。'),('设备节点','以 node 角色连接并声明能力','能连上设备不代表任何任务都可无条件使用全部能力。'),('会话与记忆','路由、排队、转录和持久材料各有职责','多个消息入口需要避免同时写坏同一任务状态。')],
'例如从手机发来任务，网关识别渠道和会话，安排代理运行；需要设备能力时通过对应节点执行，结果再回到原消息入口。排错时先区分连接、路由、代理与设备执行环节，再处理对应问题。',
'与 Hermes 的持续个人助理目标有交集，但网关所有权、连接与设备能力是 OpenClaw 特别值得理解的一层；它也不等同于给 CLI 加一个定时器。',
['openclaw:docs/concepts/architecture.md','openclaw:docs/concepts/agent-loop.md','openclaw:docs/concepts/memory.md'])
add('C03','AgentContext、上下级代理与执行环境','tree',
['用户请求\n界面与任务上下文','AgentContext\n共享任务级管理','主 Agent\n自己的对话与判断','下级 Agent\ncall_subordinate 交接','工具与运行环境\n执行代码及系统操作','下级回复／工具观察\n返回上级继续判断','上下文与历史管理\n保存可接续工作','用户交付\n核对文件和真实结果'],
'Agent Zero 中，AgentContext 管理任务级状态，Agent 则有自己的推理和对话过程；call_subordinate 建立上下级工作关系。层级分工能把复杂目标拆小，但不能把每个子代理都看成天然独立的机器。实际文件、工具环境和资源的共享范围，仍要按部署及调用方式判断。',
[('Context 与 Agent','任务级管理和单个代理职责分开','重置或移除上下文的影响可能超出一条消息。'),('上下级交接','上级给任务，下级返回可用结论','任务范围不清会增加重复调查和无效层级。'),('系统工具','代理通过环境完成实际动作','启用代码执行时，同时检查运行环境与工具权限。')],
'例如汇总多个目录的数据：主代理确定格式与验收，下级分别调查数据结构，再回传结论；主代理执行合并并检查输出。若下级也改同一份产物，应先分配写入责任，否则层级结构并不会防止冲突。',
'与固定角色团队相比，递归式上下级结构更灵活，也更需要控制任务深度、预算和状态共享；与 mini-SWE-agent 相比，任务管理层明显更厚。',
['agent-zero:agent.py','agent-zero:tools/call_subordinate.py','agent-zero:README.md'])
add('C04','Provider、技能和个人资料怎样进入桌面会话','plugin',
['桌面用户与会话\n任务、附件与设置','AI Provider 配置\n具体模型服务','Chatbox 会话组织\n消息与能力装配','界面与本地资料\n可见对话和操作','Skills 技能材料\n按需使用的工作方法','模型与工具流程\n按入口支持的能力','可用外部工具\n各自的数据与权限','Soul／Memories\n持久背景与偏好'],
'Chatbox 的技术资料将模型 Provider、Agent Skills 与 Soul／Memories 分开说明。Provider 解决“请求发给谁”，技能提供“怎样做这类任务”，个人资料与记忆提供“跨会话要知道什么”。把这些都塞进一个系统提示虽然表面相似，却失去了按需加载和独立维护的边界。',
[('Provider','统一不同模型渠道的接入','模型回复正常不等于所有工具调用能力都适配。'),('Skills','可复用工作方法参与当前任务','技能是说明材料，不自动带来新的执行权限。'),('Soul／Memories','保留个人背景与持续性资料','需要避免把临时假设固化为长期事实。')],
'例如写月度工作报告：会话接收本月材料，技能提供报告方法，个人资料约束语气与岗位背景，模型通过所配 Provider 生成。验收时分别检查数据来源、方法是否适用以及旧偏好是否仍有效。',
'与纯粹多模型聊天器相比，技能和记忆增加了代理持续性；与面向代码执行的 CLI 相比，桌面交互和资料管理仍是主要入口。',
['chatbox:docs/technical/ai-providers.md','chatbox:docs/technical/agent-skills.md','chatbox:docs/technical/agent-soul-memories.md'])
add('C05','稳定会话宿主与可替换运行时驱动','host',
['Agent Chat UI\n消息与跟进输入','Runtime Service\n每会话一个运行入口','统一提示材料\n身份、工作区与记忆','Runtime Driver\n发送、协调、关闭','UI 轮次与队列\n持久化和接续','Claude Code／Pi\n各自原生运行机制','工具和审批\n由驱动映射实际能力','恢复令牌与事件\n归一化后返回宿主'],
'Cherry Studio 的 AgentSessionRuntimeService 管 UI 轮次、队列、持久化和恢复令牌；Driver 管具体代理如何运行。Claude Code 与 Pi 两个内置驱动的传输、工具、审批和恢复格式被藏在各自驱动后面；早先的 DSH 驱动已在 v2.1.7 移除，旧 DSH 代理会自动转为 Pi。统一提示材料由宿主组织，再映射到各运行时，因此一致的个人背景不意味着底层机制完全相同。',
[('宿主所有权','会话入口、UI 队列与恢复信息由 Runtime Service 管理','界面刷新不应被理解成重新创建底层任务。'),('驱动所有权','send、reconcile、close 等接口映射原生运行时','同一个按钮背后可能是长进程、流或 SDK 调用。'),('统一政策材料','身份、工作区、记忆和语言等由共同入口生成','原生工具与具体审批仍取决于 Driver。')],
'例如把旧 DSH 代理迁到 Pi 驱动，或在 Claude Code 与 Pi 之间切换：用户希望保留同样的角色与工作区约束，但恢复令牌、工具表和运行事件不能简单照搬。验收应分别检查宿主资料是否一致、驱动是否能正常继续以及权限请求是否正确呈现。',
'与普通 Provider 切换相比，这里替换的是代理运行时；与 Zed 的外部代理宿主类似，但 Cherry 还拥有更明确的统一个人资料与桌面会话层。',
['cherry-studio:docs/references/ai/agent-session-runtime.md','cherry-studio:docs/references/ai/core-architecture.md'])
add('C06','文档导入与回答生成的两条流水线','retrieval',
['上传或接入文档\n原始资料与权限','解析、分块与嵌入\n把资料变成可检索片段','知识索引\n片段与来源关联','用户聊天问题\n所选知识与模型','检索／过滤／工具\n查找相关证据','请求中间层\n整合消息与检索结果','模型生成\n依据带入的材料回答','回复与引用\n用户核对原文'],
'Open WebUI 的知识问答要拆成导入链和回答链。导入时解析文档、切分并建立检索表示；回答时按问题找相关片段，经消息处理中间层进入模型请求。工具还可能在生成过程中补充信息。资料存在于知识库，并不意味着每段内容都已进入本次上下文。',
[('导入质量','解析和分块决定可检索的基本单位','表格、扫描件或标题结构丢失，会影响后续回答。'),('请求中间层','合并消息、资料及工具相关处理','同一模型因送入证据不同，可能得到完全不同结果。'),('引用检查','来源关联让人回到原文','有引用不代表结论与引用内容一致。')],
'例如问一份政策手册里的例外条件：先确认例外条款被正确解析，再检查检索是否找到它，最后检查模型是否忠实解释。回答错时按这三层排查，比直接换最大模型更有效。',
'与编码代理相比，主要难点是证据管线；与 AnythingLLM 相比，两者都有知识问答，但具体工具循环、工作区组织和流程能力要分别评估。',
['open-webui:backend/open_webui/utils/middleware.py','open-webui:backend/open_webui/utils/tools.py','open-webui:README.md'])
add('C07','聊天 API、Agent 图与工具审批的连接','workflow',
['浏览器用户\n对话与 Agent 选择','API 客户端层\n请求、身份与消息','工具策略与审批\n按运行配置处理','Agent 图配置\n单代理／协作路径','运行与事件流\n模型和工具的多轮工作','工具及子任务\n实际操作与结果','消息和运行记录\n返回前端并持久化','用户继续或停止\n检查结果及副作用'],
'LibreChat 的 Agent 运行路径在服务端组织图配置、工具与事件流。界面中的一条对话可能触发多轮模型和工具交互，不能只看成一次聊天 HTTP 请求。审批、后台任务与子代理相关能力也需要在运行配置中落实，不能因为界面可以选择 Agent 就认定所有工具已开放。',
[('客户端层','把用户请求和消息送入运行流程','用户身份与会话上下文需要正确关联。'),('图与工具','运行图组织代理行为及工具调用','图中的角色与实际工具范围共同决定能力。'),('事件与中止','前端消费流，服务端承担实际执行','停止显示与取消已经发出的操作不能混同。')],
'例如让 Agent 查资料后生成文件：先确认知识和工具可用，再观察资料调用、文件生成与结果返回。若浏览器断开，先根据服务端记录确认任务状态，再决定是否需要重新提交，避免重复操作。',
'与本地桌面会话工具相比，LibreChat 增加了服务端用户、运行与持久化边界；与 Dify 相比，其入口更偏对话，而非首先要求用户画出完整业务流程。',
['librechat:packages/api/src/agents/run.ts','librechat:packages/api/src/agents/client.ts','librechat:README.md'])
add('C08','代理运行核心与服务端状态协调','state',
['用户消息与任务\n前端交互','Agent Runtime\n执行一步并产生结果','模型与工具动作\n当前步骤的实际工作','StepResult\n状态和可见输出','Runtime Coordinator\n保存状态、发布事件','State Manager\n运行状态记录','Stream Event Manager\n前端收到进度与终态','后续步骤或结束\n按状态继续或交付'],
'LobeHub 把运行核心与服务端协调器分开：Runtime 推进代理步骤，Coordinator 保存状态并发布流事件。源码中特别区分可见输出结束与权威的运行结束事件，这说明“文字停止增长”不等于整个代理任务已经终结。前端需要依赖完整生命周期来清理队列和对齐最终状态。',
[('运行步骤','模型和工具动作产生 StepResult','单步完成后仍可能有后续工作。'),('状态保存','Coordinator 与 State Manager 协调运行事实','存储暂时失败与模型失败属于不同故障层。'),('流事件','进度与终态通知供界面更新','以服务端保存的最终运行状态核对界面提示。')],
'例如一次多工具调查：每步返回结果并更新运行状态，界面收到阶段进度，最终再收到结束事件。若输出已经停止而任务仍显示运行，可以沿状态保存与事件发布链检查，确认任务停在哪一步。',
'与仅在单机内维护循环的工具相比，服务端状态和 UI 流的一致性是额外难点；与其他多用户工作台比较，也应关注断线后的接续与状态对齐。',
['lobehub:packages/agent-runtime/src/core/runtime.ts','lobehub:apps/server/src/modules/AgentRuntime/AgentRuntimeCoordinator.ts'])
add('C09','知识问答、代理工具与 Agent Flow 的交汇','retrieval',
['工作区资料\n文档及可用知识','导入和索引\n建立可检索内容','工作区知识背景\n片段与来源','聊天问题／任务\n选择工作区和能力','检索与工具入口\n取得证据或调用动作','代理上下文\n模型使用资料与工具','Aibitat／Agent Flow\n动态调用或显式步骤','回答与流程产物\n核对来源及副作用'],
'AnythingLLM 同时涉及知识工作区、代理循环和 Agent Flow。Aibitat 组织代理交互，FlowExecutor 按步骤执行流程并维护变量。动态代理决定下一步调用什么，显式流程则预先规定一部分顺序；二者都能用模型，但不属于同一种控制方式。',
[('知识工作区','组织资料与任务可见范围','文档是否进入本轮请求仍取决于检索和配置。'),('代理循环','模型按工具契约选择行动','工具错误应作为观察处理，不能伪装成成功。'),('FlowExecutor','替换变量、执行步骤并保存输出字段','字段丢失或格式不符会传递到下一步。')],
'例如把资料摘要写入业务系统：先检索证据，再用流程校验字段、生成摘要和调用接口。若接口已写入而后续步骤失败，重跑前应确认重复写入风险；模型记得“不要重复”不能替代业务唯一标识。',
'与纯文档聊天相比，流程带来外部副作用；与 n8n 相比，AnythingLLM 更围绕知识工作区组织体验，连接器与运行管理应另行比较。',
['anythingllm:server/utils/agents/aibitat/index.js','anythingllm:server/utils/agentFlows/executor.js','anythingllm:README.md'])

add('D01','外层工作流图与内层 Agent 策略节点','workflow',
['应用输入／API\n用户数据与问题','Workflow Entry\n图、系统变量与上下文','条件与分支\n由流程定义决定','知识／普通模型节点\n固定职责的数据处理','Agent Strategy 节点\n插件驱动多轮决策','工具调用与观察\n回到当前 Agent 节点','变量池与运行状态\n跨节点传递结果','应用输出／错误路径\n交付、记录或转人工'],
'Dify 的外层工作流决定节点顺序与分支，工作流中的 Agent 节点由 Agent Strategy 插件驱动多轮工具调用（旧版 agent-chat 才走 fc_agent_runner；另提供默认开启、在沙箱容器里免逐条审批的新 Agent beta）。Workflow Entry 准备图、变量池和运行状态，并把引擎事件变为应用可消费的输出。因此要区分“整个流程下一步去哪里”和“某个 Agent 节点下一次用什么工具”，两个决定由不同层承担。',
[('外层图','显式节点和连线组织业务顺序','连错分支时，换强模型不能修复流程。'),('变量池','保存系统和节点产生的数据','字段名称、类型与空值决定交接是否正确。'),('内层 Agent','工作流节点由 Agent Strategy 插件反复请求模型和工具','应配置预算、工具范围与可观察的退出条件。')],
'例如政策问答先分类，再检索，再判断证据是否充分。只有需要开放式调查的那一步用 Agent；最终回答节点读取确定的证据字段。排查错误时先看分类和变量，再看检索，最后看生成，避免把所有问题归给模型。',
'与自主编码代理相比，Dify 把可预设部分交给图；与 n8n 相比，AI 应用、知识和节点内部模型运行更居于中心。',
['dify:api/core/workflow/workflow_entry.py','dify:api/core/agent/fc_agent_runner.py'])
add('D02','工作流引擎如何接管 Agent 的工具执行','workflow',
['事件／Webhook／计划\n结构化输入 items','工作流引擎\n节点调度和执行记录','字段校验与分支\n过滤、转换、去重','模型与 Memory 连接\nAgent 的输入能力','Tools Agent V3\n批次、迭代和工具意图','引擎执行工具请求\nactionResponses 回传','节点结果与追踪信息\n调用、迭代及记忆读写','后续业务节点\n审阅、写入或错误处理'],
'n8n 的 Tools Agent V3 将代理决策与工具执行分开衔接。代码会组织批次和模型／记忆输入，把工具请求交给引擎执行，再消费返回的 actionResponses；同时记录迭代、调用和记忆读写等信息。这样 Agent 的自主判断仍嵌在可观察的工作流执行体系中。',
[('数据批次','输入以 items 进入，按批次处理','一个输入与多个输入的字段处理可能不同。'),('工具交接','Agent 提出请求，引擎执行后回传结果','超时和重试要考虑已经发生的业务动作。'),('执行记录','节点结果与追踪信息帮助定位失败','模型 Token 少不代表整个流程运行成本低。')],
'例如每周工单汇总：校验节点确定时间范围，Agent 整理语义，后续节点存储审阅后的报告。若重复触发，先按周期标识查已处理记录；否则流程重试可能重复创建报告，即便生成内容完全正确。',
'与 Dify 相比，两者都有外层流程与内层 Agent，n8n 更突出事件、业务数据和应用连接；与纯代理循环相比，它要求提前设计字段与失败路径。',
['n8n:packages/@n8n/nodes-langchain/nodes/agents/Agent/agents/ToolsAgent/V3/execute.ts','n8n:README.md'])
add('D03','极简循环中每一步到底保存了什么','loop',
['任务与固定环境\n仓库、问题和预算','DefaultAgent 消息\n当前提示和历史','query 模型\n提出下一步动作','动作解析与限制\n格式、成本和终止','环境 execute\n命令和真实文件','observation\n输出回填历史','终止原因与补丁\n交给独立评测','消息与轨迹\n解释每一步变化'],
'mini-SWE-agent 把模型查询、动作执行和观察回填保持在很短的核心路径内，方便研究者定位实验变量。消息历史记录模型看过什么，执行环境决定命令实际上做了什么，终止判断决定为何停止。这三件事一起才构成一条可解释轨迹。',
[('消息状态','问题、动作和观察连续累积','核对摘要保留了哪些信息，并保存原始材料供追溯。'),('执行环境','命令在指定环境运行并返回观察','依赖失败应与代码推理失败分别统计。'),('终止与评测','预算、格式和完成信号影响退出','正常退出也不能代替补丁验收。')],
'例如比较两种工具提示：固定仓库、模型和预算，只改提示，保存每轮动作与输出，再用同一测试验证补丁。若同时换环境和模型，就无法把结果差异可靠地归给提示设计。',
'与 SWE-agent 较丰富的接口与轨迹处理相比，mini 路线强调少量核心代码；与产品型工具相比，它不会自动提供完整组织治理和个人助理体验。',
['mini-swe-agent:src/minisweagent/agents/default.py','mini-swe-agent:README.md'])
add('D04','模型行动接口、环境观察与轨迹处理','loop',
['软件工程任务\n问题与仓库环境','Agent 配置与历史\n提示、工具及限制','模型请求\n生成行动或答复','解析与运行控制\n检查格式及结束条件','执行环境与工具\n作用于待修复项目','观察处理\n整理结果供下一步','补丁与轨迹交付\n独立验证是否解决问题','历史和轨迹管理\n分析失败发生在哪轮'],
'SWE-agent 将模型和开发环境之间的交互界面作为研究对象：模型能看到哪些操作、输出怎样整理、错误怎样回到下一轮，都会影响问题解决能力。Agent 类组织运行、历史与轨迹，工具及环境则执行实际动作。因此“模型相同”并不足以保证与另一 Harness 的实验条件相同。',
[('行动接口','提示、动作格式和工具构成模型的操作面板','接口难用会增加格式失败与无效步骤。'),('观察处理','把环境返回内容送回后续决策','输出过长或缺失关键信息会改变任务难度。'),('轨迹证据','保留动作序列及终止原因','成功率之外还应报告环境和预算条件。')],
'例如修复一个已知 issue：先确认失败测试，代理在环境中逐步调查和编辑；评测端再检查最终补丁。分析失败时，从完整轨迹中定位第一次错误假设及其后续影响。',
'与 mini-SWE-agent 相比，更丰富的接口与处理提供研究控制点，也增加实验配置复杂度；与日常 IDE 产品相比，重点是可分析、可复现的软件工程任务执行。',
['swe-agent:sweagent/agent/agents.py','swe-agent:README.md'])
add('D05','主代理、分类工作者与审查门槛','tree',
['用户目标与工作流选择\n直接任务／规划／执行','主 Agent\n保持目标与协调责任','category 工作者\n按类别选择模型和技能','命名专用 Agent\n调查、咨询或审查','计划与执行材料\n草稿、计划、任务状态','子结果与审查反馈\n汇回主任务继续推进','记忆侧车 Kibitzer\n受限只读召回提示','交付及最终验收\n按约定成功条件检查'],
'OmO 的固定快照将主要工作流交给同一主 Agent，通过技能进入规划或执行，而不是必须切换成互不相干的规划者和执行者。task 调用要在 category 与 subagent_type 两种路由中二选一：前者按类别配置工作者，后者调用命名专门代理。只读记忆侧车又是另一条辅助路径，不承担实施任务。',
[('路由规则','类别任务的模型来自类别配置','不能把临时 model 参数与类别配置任意混用。'),('规划门槛','某些咨询和审查角色只在特定规划条件下开放','角色存在不代表主代理随时可调用。'),('记忆侧车','观察有限事件并提供只读召回提示','提醒不等于自动写入记忆，也不应唤醒空闲主任务。')],
'例如大型重构：先形成可执行计划与验收条件，再按类别委派实现和检查；主代理汇总结果，必要时按审查意见修正。若工作者都完成而集成仍失败，整个目标仍未完成，不能用角色数量代替验收。',
'与一般子代理工具相比，OmO 在路由、规划契约和审查流程上更厚；与 Dify 的节点图相比，许多步骤仍由主代理根据工作流材料动态推进。',
['oh-my-openagent:docs/guide/orchestration.md','oh-my-openagent:README.md'])

add('H01','历史入口、可移植配置与迁移边界','host',
['历史 CLI／编辑器\n记录具体发行版本','Continue 配置\n模型与项目背景','编辑器辅助路线\n上下文与代码交互','CLI／Agent 路线\n按版本支持的执行','模型服务适配\n旧配置与当前接口','工具和运行环境\n需要分别核对','可迁移项目资产\n规则、提示与验收任务','新的维护中入口\n重建并对照验证'],
'Continue 的历史架构价值在于把模型配置、项目上下文与编辑器入口组合起来。当前条目处于维护观察，因此细图采用迁移边界图，而不把某个旧版内部实现冒充最终发行架构。先拆出通用资料与入口专属机制，才能判断哪些资产能直接带走、哪些必须重建。',
[('通用资产','规则、提示、代码与验收任务可独立保存','优先导出可读材料，避免只保存插件私有状态。'),('接口配置','Provider、模型 ID 和工具格式随版本变化','旧配置文件可解析不代表新服务兼容。'),('入口专属能力','编辑器和 CLI 曾有各自集成职责','迁移时用完整任务验证上下文、工具、恢复与交付。')],
'例如迁移自动补测试工作流：保留同一仓库和验收，导出规则，重配新入口的模型与工具，再重做任务。若原模型不可用，应明确改变了实验条件，不能把全部差异归给新 Harness。',
'与活跃工具档案不同，这张图服务于既有部署盘点和迁移，不鼓励依据过时教程新建长期依赖。可配置路线的经验仍可用于评估当前产品。',
['continue:README.md'])
add('H02','工作模式、工具范围与迁移后的权限重建','workflow',
['历史用户任务\nRoo 扩展与项目','模式选择\nCode／Architect 等','模式提示与工具范围\n职责和配置约束','项目上下文\n规则及当前代码','模式下的代理执行\n使用所配 Provider','文件／命令／MCP\n实际动作与授权','结果与历史资产\n规则、变更和证据','迁移后重新验收\n确认模式与权限等价'],
'Roo 的模式首先是工作职责与配置的组合，不自动代表一个独立进程或一台隔离机器。同一个代理从规划切换到实施，与生成多个并行工作者是不同机制。项目关闭之后，细化这层边界的实际用途，是把旧模式的真实意图迁移到新工具，而非机械复制名称。',
[('模式提示','改变角色与工作方法','叫 Architect 不能证明没有写入能力。'),('工具范围','配置决定允许哪些具体操作','迁移后要重新核对权限，不能沿用旧印象。'),('资产导出','保存规则和代表性任务','旧服务状态与新工具维护状态须分开判断。')],
'例如迁移先规划后编码模式：把规划阶段的输入、输出和允许工具写清，再在新工具重建，检查其是否真的限制写入。随后验证实施阶段能否读取计划，并将其用于实际修改。',
'与 Cline 当前子代理／团队能力相比，历史模式切换不是同一层协作机制；共同代码历史也不保证当前权限或可用性相同。',
['roo-code:README.md'])
add('H03','RepoMap、编辑协议与 Git 的完整链条','retrieval',
['代码仓库\n文件与符号关系','RepoMap\n在预算内挑选结构','相关结构摘要\n帮助定位重要代码','用户任务与选中文件\n完整内容和约束','上下文组合\n地图加实际文件','规划／编辑模型输入\n按相应角色准备','编辑协议解析\n把输出应用为修改','Git 差异与测试\n确认补丁和行为'],
'Aider 的 RepoMap 在预算内选取重要的仓库结构，帮助模型定位相关代码。真正编辑还需要实际文件内容与适合模型的编辑协议。Architect 路线可以让一个模型提出方案，另一个负责按协议实施；节省多少要连同交接和补丁失败一起算。',
[('结构地图','提供符号和文件关系线索','地图帮助找位置，不替代关键代码阅读。'),('编辑协议','解析模型返回的修改格式并应用','模型理解正确也可能因格式不匹配而编辑失败。'),('Git 与验证','保存和审查实际差异','格式应用成功不等于语义正确。')],
'例如提取重复校验：地图帮助定位调用方，模型读取相关文件后给出修改，编辑核心尝试应用，最后通过 diff 和测试核查。若补丁应用失败，应先检查格式与目标文件状态，再决定是否需要更强的规划模型。',
'与检索知识库的路线相比，RepoMap 更偏代码结构与预算；与多代理编排相比，Aider 说明上下文选择和编辑契约本身也能构成重要架构差异。',
['aider:aider/repomap.py','aider:aider/coders/base_coder.py'])
add('H04','可配置研究循环与双层过程记录','loop',
['任务与 YAML\n模型、工具和步数','研究 Agent 配置\n装配当前实验条件','多 Provider 接口\n按配置请求模型','动作与完成判断\n工具请求及限制','Bash／文件等工具\n研究任务的执行环境','原始工具观察\n回填下一轮决策','补丁与完整轨迹\n供独立复现和验收','Lakeview 步骤摘要\n辅助人阅读过程'],
'TRAE Agent 研究仓库把模型 Provider、工具、最大步数与轨迹记录作为可调整的研究条件。Lakeview 提供简短步骤摘要，完整轨迹则保留分析失败所需的细节。摘要是阅读辅助层，不应覆盖原始工具输出，更不能从这套研究实现推断商业 TRAE／SOLO 的内部运行时。',
[('YAML 配置','模型定义与 Agent 工具清单分开配置','复现时要保存解析后的实际条件，而不只保存模板。'),('执行循环','多轮模型动作在固定环境中运行','改变工具或环境时应作为实验变量记录。'),('两层记录','步骤摘要易读，完整轨迹可排错','排查错误时结合摘要与完整轨迹定位发生轮次。')],
'例如比较两种文件编辑工具提示：固定模型和初始仓库，分别保存完整轨迹，再对照编辑失败的位置。若 Lakeview 总结省略了一次工具报错，应回到原始记录，不能据此把失败算成模型没有尝试。',
'与商业 TRAE 的任务工作台相比，这是研究可修改性与轨迹可解释性的路线；与 mini-SWE-agent 相比，可配置工具和额外摘要层带来更多实验维度。',
['trae-agent:README.md'])
add('A18','父代理拆分任务，子代理按请求使用工作树并行改动','tree',
['用户任务\n桌面应用或 CLI','父代理\n拆分与汇总','并发上限\n超出时排队','可写子代理 A\n按需开工作树','可写子代理 B\n按需开工作树','事件日志\nJSONL 会话记录','续跑\nmuse resume','审阅与合并\n由用户决定'],
'官方资料说明，父代理可派生可写子代理并行处理任务，超出并发上限的任务排队；默认启动不施加工作树隔离，需按子代理显式请求才在 .muse/worktrees/ 下分配独立 Git 工作树，且请求可能被拒。会话事件写入本地 JSONL 日志，muse resume 据此续跑。闭源运行时的调度规则、模型分工和审阅接入位置没有公开，图中只画公开描述的职责。',
[('父子代理','父代理派生可写子代理并汇总结果','具体拆分策略未公开，以实际会话记录为准。'),('工作树','按子代理显式请求分配，默认不隔离','分支隔离不等于进程或网络沙箱。'),('事件日志','本地 JSONL 记录会话事件','续跑依赖日志完整；中断后先核对工作树状态。')],
'例如同时修两个互不相关的缺陷：父代理派生两个子代理并请求独立工作树，各自改动并运行测试，父代理汇总说明。用户逐个审阅分支再合并；若一个子代理中断，用 muse resume 从日志续跑，而不是在主分支上重做。',
'与 Claude Code 的子代理相比，Muse Code 将可写子代理与按需工作树作为核心并行能力；与 Paradev（原 Superset）相比，它是单一厂商的代理本身，而不是调度第三方代理的工作台。',
['page:muse-code-blog','page:muse-code-product'])
add('B21','桌面界面、宿主服务与第三方代理的分工','host',
['用户\n创建工作区与任务','Paradev 桌面应用\n列表、终端与审阅界面','宿主服务\n工作区、终端与 Git 状态','生命周期钩子\n代理状态回报','任务工作树\n每个任务一个分支','第三方代理 CLI\n自带认证与模型连接','差异与 PR\n审阅后集成','状态与通知\n回到桌面列表'],
'Paradev（原 Superset）的架构文档把桌面应用和宿主服务分开：宿主服务负责工作区、终端会话和 Git 操作，桌面应用负责界面。代理本身是用户安装的第三方 CLI；Paradev 包装启动命令、在代理配置里安装生命周期钩子，用钩子事件显示“运行中／等待输入／完成”等状态，但不代理模型请求。',
[('宿主服务','持有工作区、终端与 Git 状态','桌面界面关闭不一定结束代理进程，以文档说明为准。'),('任务工作树','每个任务一个工作树和分支','只隔离分支，不隔离进程，也不防止合并冲突。'),('状态钩子','写入代理自己的配置，只在 Paradev 终端里生效','自定义代理只得到工作区、工作树和终端，没有状态与续跑。')],
'例如同时让 Claude Code 修测试、让 Codex 更新文档：在两个工作区各建工作树，分别启动代理，用状态列表看哪个在等输入；完成后在差异视图审阅，再开 PR。两个代理若改到同一文件，冲突仍要在合并时处理。',
'与 Oh My OpenAgent 相比，Paradev 不改代理内部的提示和工具；与 Orchestrator.inc 相比，二者都按工作树并行并汇总状态，支持的桌面平台不同。',
['superset:apps/desktop/docs/HOST_SERVICE_ARCHITECTURE.md','superset:apps/docs/content/docs/superset-model.mdx','superset:apps/docs/content/docs/agent-status.mdx'])
add('C10','宿主路由、会话数据库与代理组容器','state',
['聊天渠道\n消息进入','宿主路由\n用户→群组→代理组→会话','inbound.db\n宿主写入','代理组容器\n非 root、显式挂载','代理运行器\n默认 Claude Agent SDK','outbound.db\n容器写入','凭据网关\n出站时注入密钥','宿主投递\n回到原渠道'],
'消息进入宿主后，路由按用户、消息群组、代理组和会话找到归属，把消息写入该会话的 inbound.db；容器中的代理运行器读取消息、调用模型和工具，再把回复写入 outbound.db，由宿主投递。每个数据库只有一个写入方。代理组决定容器、目录和记忆的边界，几个渠道共享会话或共享代理时，彼此能看到相同内容。',
[('会话数据库','inbound 由宿主写、outbound 由容器写','排查时分路由、容器运行和投递三段看。'),('代理组容器','非 root 运行，只见组目录、会话目录和白名单挂载','额外挂载要经白名单；共享代理组的渠道共用目录与记忆。'),('凭据网关','出站请求时注入密钥','网关是独立的安全组件，需要跟随更新说明升级。')],
'例如把工作群和家人群接到同一台机器：若两边共享一个代理组，工作资料和家庭记忆会在同一目录；改成两个代理组后，各有容器和记忆。发一条只在工作群出现的信息，再在家人群询问，即可检验隔离是否按预期生效。',
'与 OpenClaw 相比，NanoClaw 把容器隔离和凭据网关作为默认，功能面更窄；与 Hermes 相比，它更强调访问范围而不是记忆与技能积累。',
['nanoclaw:src/session-manager.ts','nanoclaw:docs/isolation-model.md','nanoclaw:docs/SECURITY.md'])

# A diagram is a focused slice, not a replacement for the complete implementation.
# Positions are diagram grammar; edges below are reviewed for each product's labels.
LAYOUTS={
 'loop':([(0,0),(1,0),(2,0),(2,1),(2,2),(1,2),(0,2),(1,1)],[(0,1),(1,2),(2,3),(3,4),(4,5),(5,7),(7,2),(5,6)]),
 'host':([(1,0),(1,1),(0,2),(2,2),(0,3),(2,3),(0,4),(2,4)],[(0,1),(1,2),(1,3),(2,4),(3,5),(4,6),(5,6),(6,7)]),
 'plugin':([(1,0),(0,1),(1,1),(2,1),(0,2),(1,2),(2,2),(1,3)],[(0,2),(1,2),(3,2),(2,5),(4,5),(5,6),(5,7)]),
 'tree':([(1,0),(1,1),(0,2),(1,2),(2,2),(1,3),(0,3),(1,4)],[(0,1),(1,2),(1,3),(1,4),(2,5),(3,5),(4,5),(5,6),(5,7)]),
 'state':([(0,0),(1,0),(2,0),(2,1),(1,1),(0,2),(1,2),(2,2)],[(0,1),(1,2),(2,3),(3,4),(4,5),(4,6),(4,7)]),
 'retrieval':([(0,0),(1,0),(2,0),(0,1),(1,1),(2,1),(1,2),(2,2)],[(0,1),(1,2),(3,4),(2,4),(4,5),(5,6),(6,7)]),
 'workflow':([(0,0),(1,0),(2,0),(0,1),(1,1),(2,1),(1,2),(2,2)],[(0,1),(1,2),(2,3),(3,4),(4,5),(5,4),(4,6),(6,7)]),
 'remote':([(0,0),(1,0),(2,0),(0,1),(1,1),(2,1),(1,2),(2,2)],[(0,1),(1,2),(2,3),(3,4),(4,5),(5,4),(4,6),(6,7)]),
 # Two inputs feed one decision that forks into a default branch and an opt-in branch; both end in one sink.
 'switch':([(1,0),(1,1),(0,2),(2,2),(0,3),(2,3),(1,4),(2,0)],[(0,1),(7,1),(1,2),(1,3),(2,4),(3,5),(5,4),(5,6),(4,6)]),
}
EDGES={
 'A02':[(0,1),(1,2),(1,3),(2,3),(3,4),(3,5),(5,3),(4,6),(6,7),(7,5)],
 'A05':[(0,1),(1,2),(2,3),(3,4),(4,5),(5,6),(6,7),(7,1),(6,0)],
 'A07':[(0,2),(1,2),(2,3),(2,5),(4,5),(5,6),(5,7)],
 'A08':[(0,1),(1,0),(1,2),(2,4),(4,6),(6,7),(7,6),(6,3),(3,5),(5,4),(3,1),(7,2)],
 'A04':[(0,2),(2,1),(1,3),(2,4),(3,5),(4,5),(5,6),(6,7)],
 'A09':[(0,1),(1,2),(2,3),(3,1),(1,4),(4,5),(4,6),(7,1)],
 'A10':[(0,1),(2,1),(1,3),(1,4),(3,5),(4,5),(5,6),(6,1),(5,7)],
 'A14':[(0,1),(7,1),(1,2),(2,3),(3,4),(4,5),(5,1),(5,6)],
 'A16':[(0,1),(1,2),(2,4),(1,3),(3,5),(4,5),(5,6),(6,7),(7,2)],
 'A17':[(0,1),(1,2),(2,3),(3,4),(4,5),(5,2),(1,6),(6,7),(7,1)],
 'B01':[(0,1),(1,2),(1,3),(1,4),(2,5),(3,5),(4,5),(5,6),(6,7)],
 'B04':[(0,1),(1,2),(1,3),(2,4),(3,5),(6,1),(4,7),(5,7)],
 'B05':[(0,1),(1,2),(2,3),(3,4),(4,5),(5,4),(4,6),(6,7)],
 'B11':[(0,1),(1,2),(3,1),(2,4),(3,5),(4,6),(5,6),(6,1),(6,7)],
 'B14':[(0,1),(1,2),(3,4),(2,4),(4,5),(5,4),(4,6),(6,7)],
 'B16':[(0,1),(1,2),(2,3),(1,4),(4,5),(4,6),(5,3),(6,3),(7,1)],
 'B17':[(0,1),(1,2),(2,3),(2,4),(3,5),(4,5),(5,6),(6,7)],
 'C01':[(0,1),(2,1),(3,1),(1,4),(4,5),(5,1),(1,6),(6,7)],
 'C02':[(0,2),(1,2),(3,2),(2,4),(4,5),(5,6),(6,3),(5,7),(7,5)],
 'C03':[(0,1),(1,2),(2,3),(2,4),(3,5),(4,5),(5,2),(1,6),(2,7)],
 'C04':[(0,2),(1,5),(2,5),(3,2),(4,5),(5,6),(7,5),(5,2)],
 'C05':[(0,1),(2,3),(1,3),(1,4),(3,5),(5,6),(5,7),(7,1)],
 'C08':[(0,1),(1,2),(2,3),(3,4),(4,5),(4,6),(5,7),(7,1)],
 'C09':[(0,1),(1,2),(3,4),(2,4),(4,5),(5,6),(6,4),(6,7)],
 'D01':[(0,1),(1,2),(2,3),(2,4),(3,6),(4,5),(5,4),(4,6),(6,7)],
 'D02':[(0,1),(1,2),(2,4),(3,4),(4,5),(5,4),(4,6),(6,7)],
 'D05':[(0,1),(1,2),(1,3),(4,1),(2,5),(3,5),(5,1),(6,1),(1,7)],
 'H01':[(0,1),(1,2),(1,3),(2,4),(3,5),(4,6),(5,6),(6,7)],
 'H03':[(0,1),(1,2),(3,4),(2,4),(4,5),(5,6),(6,7)],
 'H04':[(0,1),(1,2),(2,3),(3,4),(4,5),(5,1),(5,7),(5,6)],
}
# Edges drawn dashed: paths that exist in the source but are off unless the user opts in.
DASHED={
 'A06':{(1,3),(3,5),(5,4),(5,6)},
}
# Hand-drawn routes for edges the router would lay too close to a neighbour.
# Points are exact pixel coordinates in render_diagram's 960-wide grid.
ROUTES={
 # App Server → codex-core leaves from App Server's bottom and enters core's top,
 # so it no longer runs 20 px beside "终端与 exec 入口 → App Server".
 'A02':{(3,4):[(770,540),(770,570),(170,570),(170,610)]},
}

def sources_for(p):
    manifest=json.loads((ROOT/'research/source-manifest.json').read_text())['files']
    out=[]
    for s in p['sources']:
        key,item=s.split(':',1)
        if key=='page':
            m=json.loads((ROOT/f'research/pages/{item}.json').read_text())
            # Page caches are optional in clean builds; metadata is frozen below.
            out.append(dict(label=item,url=m['url'],retrieved_at=m['retrieved_at'],sha256=m['sha256']))
        else:
            m=next(x for x in manifest if x['key']==key and x['path']==item)
            out.append(dict(label=item,url=m['url'],retrieved_at=m['repository_retrieved_at'],sha256=m['sha256']))
    return out

# This snapshot is checked in: clean builds never depend on downloaded page bodies.
def evidence():
    return json.loads((ROOT/'research/architecture-evidence.json').read_text())

def detail_markdown(key):
    p=DETAIL[key];refs=evidence()[key]
    diagram=f'![{key} 深入一层：{p["focus"]}](figures/profiles/{key}-detail.svg)'
    table='| 模块／交接点 | 怎样工作 | 状态与边界 |\n|---|---|---|\n'+'\n'.join('| '+' | '.join(r)+' |' for r in p['rows'])
    citations='、'.join(f'[{r["label"].split("/")[-1]}]({r["url"]})' for r in refs)
    text='\n\n'.join(['#### 深入一层：'+p['focus'],p['explanation'],diagram,table,'**沿着一次任务看数据怎样走。** '+p['trace'],'**与相近工具的实质差别。** '+p['distinction'],'本节细图与机制依据：'+citations+'。图中选取主要模块与交接路径，完整结构及并行条件请结合所引材料阅读。'])
    if key in SUPPLEMENTS:
        part=SUPPLEMENTS[key]
        text+='\n\n#### 局部放大：'+part['focus']+'\n\n'+part['text']+f'\n\n![{key} 局部放大：{part["focus"]}](figures/profiles/{key}-{part["suffix"]}.svg)\n\n本图依据同节列出的固定源码与官方文档，表示所选子系统的主要路径。'
    return text


def wrap(text, max_width=228, size=16):
    lines=[]
    for part in text.split('\n'):
        line='';width=0
        for c in part:
            w=size if unicodedata.east_asian_width(c) in 'WF' else size*.56
            if width+w>max_width and line:lines.append(line);line='';width=0
            line+=c;width+=w
        if line:lines.append(line)
    return lines


def render_diagram(key,p):
    """Orthogonal edges avoid node boxes; per-tool edge sets carry the semantics."""
    import heapq
    positions,default_edges=LAYOUTS[p['layout']]
    # Node geometry is shared for consistent type size, not shared architecture.
    boxes=[(40+310*c,100+170*r,260,100) for c,r in positions]
    width=960;height=max(y+h for x,y,w,h in boxes)+90
    occupied=set()
    for x,y,w,h in boxes:
        for gx in range((x-10)//10,(x+w+10)//10+1):
            for gy in range((y-10)//10,(y+h+10)//10+1):occupied.add((gx,gy))
    used={};used_ports={};edges=p.get('edges',EDGES.get(key,default_edges));paths=[]
    def ports(b):
        x,y,w,h=b
        return [port for delta in [0,-20,20] for port in [((x+w//2+delta,y),(0,-1)),((x+w,y+h//2+delta),(1,0)),((x+w//2+delta,y+h),(0,1)),((x,y+h//2+delta),(-1,0))]]
    def route(a,b):
        best=None
        pairs=sorted([(abs(pa[0][0]-pb[0][0])+abs(pa[0][1]-pb[0][1])+500*(used_ports.get(pa[0],0)+used_ports.get(pb[0],0)),pa,pb) for pa in ports(a) for pb in ports(b)],key=lambda v:v[0])
        for _,(sp,sd),(tp,td) in pairs[:12]:
            start=(sp[0]//10+sd[0]*2,sp[1]//10+sd[1]*2)
            end=(tp[0]//10+td[0]*2,tp[1]//10+td[1]*2)
            q=[(0,0,start,sd)];cost={(start,sd):0};prev={};finish=None
            while q:
                _,g,xy,d=heapq.heappop(q)
                if g!=cost.get((xy,d)):continue
                if xy==end:finish=(xy,d);break
                for nd in [(1,0),(-1,0),(0,1),(0,-1)]:
                    nxt=(xy[0]+nd[0],xy[1]+nd[1])
                    if nxt in occupied or not(1<=nxt[0]<=95 and 7<=nxt[1]<=(height-55)//10):continue
                    ng=g+1+(3 if nd!=d else 0)+used.get(nxt,0)*8
                    state=(nxt,nd)
                    if ng<cost.get(state,1e9):
                        cost[state]=ng;prev[state]=(xy,d)
                        heapq.heappush(q,(ng+abs(nxt[0]-end[0])+abs(nxt[1]-end[1]),ng,nxt,nd))
            if finish:
                score=cost[finish]+4+50*(used_ports.get(sp,0)+used_ports.get(tp,0))
                if best is None or score<best[0]:
                    chain=[];s=finish
                    while s in prev:chain.append(s[0]);s=prev[s]
                    chain.append(start);chain.reverse()
                    best=(score,[sp]+[(x*10,y*10) for x,y in chain]+[tp])
        assert best,(key,a,b)
        pts=best[1]
        for endpoint in [pts[0],pts[-1]]:used_ports[endpoint]=used_ports.get(endpoint,0)+1
        for x,y in pts[1:-1]:used[(x//10,y//10)]=used.get((x//10,y//10),0)+1
        simple=[pts[0]]
        for i in range(1,len(pts)-1):
            x,y=pts[i];px,py=simple[-1];nx,ny=pts[i+1]
            if (x==px==nx) or (y==py==ny):continue
            simple.append((x,y))
        simple.append(pts[-1]);return simple
    manual=ROUTES.get(key,{});dashed=DASHED.get(key,())
    for a,b in edges:
        if (a,b) in manual:
            pts=manual[(a,b)]
            for endpoint in [pts[0],pts[-1]]:used_ports[endpoint]=used_ports.get(endpoint,0)+1
            for (x0,y0),(x1,y1) in zip(pts,pts[1:]):
                for gx in range(min(x0,x1)//10,max(x0,x1)//10+1):
                    for gy in range(min(y0,y1)//10,max(y0,y1)//10+1):used[(gx,gy)]=used.get((gx,gy),0)+1
        else:pts=route(boxes[a],boxes[b])
        d='M'+' L'.join(f'{x} {y}' for x,y in pts)
        paths.append(f'<path class="edge-halo" d="{d}" fill="none" stroke="#f3f7f6" stroke-width="6"/>')
        paths.append(f'<path data-edge="{a+1}-{b+1}" d="{d}" fill="none" stroke="#508984" stroke-width="1.7"'+(' stroke-dasharray="7 5"' if (a,b) in dashed else '')+' marker-end="url(#arrow)"/>')
    nodes=[]
    for i,((x,y,w,h),label) in enumerate(zip(boxes,p['nodes'])):
        lines=wrap(label);assert len(lines)<=4,(key,label,lines)
        nodes.append(f'<rect data-node="{i+1}" x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="'+('#dceee9' if i in [1,4] else '#ffffff')+'" stroke="#adc9bf"/>')
        base=y+h/2-(len(lines)-1)*12+6
        for j,line in enumerate(lines):nodes.append(f'<text x="{x+w/2}" y="{base+j*24}" font-size="16" text-anchor="middle" fill="#24453c">{html.escape(line)}</text>')
    title=html.escape(key.split('-')[0]+' · '+p['focus'])
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-label="{title}"><title>{title}</title><desc>本图为相邻正文所述的架构切面。箭头表示主要信息或控制交接{'；虚线表示默认关闭、需手动开启的路径' if dashed else ''}；具体证据和省略范围见正文。</desc><defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0 0 L8 4 L0 8" fill="none" stroke="#508984" stroke-width="1.3"/></marker></defs><style>text{{font-family:system-ui,-apple-system,'PingFang SC','Microsoft YaHei',sans-serif}}</style><rect width="{width}" height="{height}" rx="16" fill="#f3f7f6"/><text x="40" y="38" font-size="20" font-weight="600" fill="#163d34">{title}</text><text x="40" y="66" font-size="14" fill="#576f64">深入一层 · 模块、交接与状态；配合图下的机制表阅读</text>{''.join(paths)}{''.join(nodes)}<text x="40" y="{height-30}" font-size="14" fill="#576f64">主路径经过裁剪；同色框仅用于突出阅读重点，不代表相同进程或权限。{'虚线为默认关闭、需手动开启的路径。' if dashed else ''}</text></svg>'''


def build_detail(key):
    (ROOT/f'report/figures/profiles/{key}-detail.svg').write_text(render_diagram(key,DETAIL[key]))
    if key in SUPPLEMENTS:
        part=SUPPLEMENTS[key];diagram_key=key+'-'+part['suffix']
        (ROOT/f'report/figures/profiles/{diagram_key}.svg').write_text(render_diagram(diagram_key,part))


SUPPLEMENTS={
 'A02':dict(suffix='execution',focus='一次命令：策略判断、审批与操作系统限制',layout='workflow',
  nodes=['模型提出命令\n尚未产生副作用','执行策略与权限配置\n决定允许的执行方式\n组织规则可强制人工确认','审批（如需要）\n人或自动审阅者决定\n强制确认点只认人','拒绝／取消\n返回明确状态','沙箱请求已准备\n命令、目录及权限','本地启动器或远端执行器\n按平台沙箱落实限制','进程输出与退出状态\n形成工具观察','会话继续或结束\n根据真实结果判断'],
  edges=[(0,1),(1,2),(1,3),(2,3),(2,4),(1,4),(4,5),(5,6),(6,7)],
  text=f'这幅图单独拆开命令出口。策略判断决定该走哪条路径；需要审批时，决定可能来自用户，也可能来自配置的自动审阅者。组织在 `requirements.toml` 里设的人工确认点只接受人的决定：自动审阅、会话内的批准和持久批准都不算数；通过 App Server 接入时，如果请求那一刻没有能回答这类确认的客户端连着，命令直接被拒绝（这部分接口仍是实验性的）。获准的命令先由沙箱组件选定策略、包装成受限的形式，再交给本地启动器运行；远端执行时，路径和权限随请求一起发给远端执行器（[沙箱模块]({CODEX}codex-rs/core/src/sandboxing/mod.rs)）；远端这条路径依据的是源码里的模块说明，公开发行版里怎样启用，本报告没有核对。具体策略可能无需交互，也可能拒绝执行。审批回答的是“是否准许”，沙箱回答的是“运行时能碰到什么”，两者不能互相替代。恢复会话后，仍要检查命令是否已经执行及其退出状态，避免把缺少结果的调用直接重复一次。0.172.0 起，`codex exec resume` 会恢复保存的沙箱权限、工作目录和工作区根目录，命令行另行指定的除外（[0.172.0 发行说明](https://learn.chatgpt.com/docs/changelog)）；恢复的是这些设置，命令是否执行过仍要自己核对。'),
 'A17':dict(suffix='continuation',focus='一轮结束之后：目标、编排与日历触发',layout='workflow',
  nodes=['用户任务与显式目标\n宿主持有会话状态','当前 run\n可能含重试和压缩','取消／清除目标\n先持久化权威状态','workflow 调用\n有边界的一次编排','agent_settled\n本轮真正落定','目标与预算检查\n决定是否允许续轮','宿主安排下一轮\n重新检查取消状态','cron 日历触发\n独立的时间调度入口'],
  edges=[(0,1),(1,3),(3,4),(1,4),(2,4),(4,5),(5,6),(6,1),(7,1)],
  text='workflow 管当前编排中的子调用，goal 管同一会话是否继续推进显式目标，cron 管何时触发工作。三者不能用一个“自动执行”开关概括。取消或清除目标必须影响宿主后续调度，不能只修改显示文字；如果持久化失败，就不能声称目标已经清除。图中的续轮只有在目标状态、预算和取消条件允许时发生，子代理没有自行注册这些持续调度能力。'),
 'C02':dict(suffix='routing',focus='从一条渠道消息到一次有归属的运行',layout='workflow',
  nodes=['渠道收到消息\n带来源和用户身份','Gateway 接收与路由\n确定目标会话','控制端或设备连接\n不同角色与能力','会话队列\n避免同会话无序并发','Agent Run\n装配上下文并执行','工具与设备调用\n按可用能力工作','转录与运行结果\n供恢复和后续轮次','回复原渠道\n保持会话归属'],
  edges=[(0,1),(2,1),(1,3),(3,4),(4,5),(5,4),(4,6),(6,7)],
  text='入口统一之后仍要解决归属：这条消息属于哪个会话、由谁推进、结果发回哪里。会话队列帮助同一任务按秩序运行；设备节点连接说明能力在哪里，并不直接决定消息属于哪个任务。若多个入口同时更新一个目标，首先应检查路由与排队，再检查代理逻辑。这里只展示正常消息路径，渠道配对、断线重连及各类授权细节仍以相应文档为准。'),
 'C09':dict(suffix='flow',focus='Agent Flow：变量如何穿过显式步骤',layout='workflow',
  nodes=['流程开始\n接收调用输入','初始变量\nFlowExecutor.variables','步骤配置\n引用上游字段','变量替换\n生成本步实际参数','executeStep\n按 step.type 分派','API／LLM／抓取\n执行具体操作','保存结果到变量\n供后续步骤引用','后续步骤或结束\n检查产物及错误'],
  edges=[(0,1),(1,3),(2,3),(3,4),(4,5),(5,6),(6,3),(6,7)],
  text='这条路径与“让模型随时决定下一步”不同：流程步骤先写好配置，执行器把变量占位替换成当前值，再按步骤类型调用实际操作。上游结果要以正确字段进入变量，后续步骤才能使用。若 API 调用已经产生外部写入，而结果保存或下一步失败，重跑不一定安全；应按业务唯一标识判断是否已处理。图中的错误处理是需要设计和验收的边界，不宣称框架能自动撤销全部副作用。'),
 'D01':dict(suffix='agent-node',focus='放大一个 Agent 节点：循环与流程的出口',layout='loop',
  nodes=['外层流程输入\n节点变量与任务','Agent Strategy 插件\n准备消息和工具','模型生成\n答复或工具调用','函数调用解析\n识别工具及参数','工具执行\n具体环境中的动作','工具观察回填\n供下一轮模型判断','节点输出\n交还外层工作流','循环条件与限制\n继续、完成或退出'],
  edges=[(0,1),(1,2),(2,3),(3,4),(4,5),(5,7),(7,2),(2,6),(7,6)],
  text='外层工作流进入 Agent 节点后，不一定马上得到一个结果：Agent Strategy 插件驱动的循环可能多次请求模型和工具（旧版 agent-chat 才使用 fc_agent_runner）。只有节点形成输出或结束状态，外层流程才能按自己的规则继续。Agent 内部思路再灵活，也必须遵守节点输入输出契约。比如调查节点最终必须返回 evidence 字段，后续回答节点才知道哪些是已取得的证据；仅输出一段“我查好了”的说明可能无法完成结构化交接。')
}


def expected_figures(key):
    if not is_focus(key):return [f'figures/profiles/{key}.svg']
    return [f'figures/profiles/{key}.svg',f'figures/profiles/{key}-detail.svg']+([f'figures/profiles/{key}-{SUPPLEMENTS[key]["suffix"]}.svg'] if key in SUPPLEMENTS else [])


if __name__=='__main__':
    # Explicit maintenance action after reading evidence; never run in default build.
    import sys
    if sys.argv[1:]==['--freeze-evidence']:
        snapshot={k:sources_for(v) for k,v in DETAIL.items()}
        (ROOT/'research/architecture-evidence.json').write_text(json.dumps(snapshot,ensure_ascii=False,indent=2)+'\n')
        print('Frozen architecture evidence for',len(snapshot),'profiles')
    else:raise SystemExit('Use --freeze-evidence only when intentionally recording sources.')
