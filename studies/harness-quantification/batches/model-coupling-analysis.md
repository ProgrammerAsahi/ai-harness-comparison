# Harness × 模型耦合链路实证分析与私有题库组合图可识别性诊断

这份研究把方法报告第 12 章（从静态架构走向「Harness × 模型」有效能力链路、五表结构、角色图与组合图可识别性）落到两份已入库的真实数据上：
1. `adjudication-2` 全部 52 个本地配置在模型调用与上下文压缩链路（`F09`、`F10`、`F11`、`F12`、`F14` 及 `F25`）上的实证分布；
2. 公共配置清单 `research/private-bench/configs.json` 的二部图结构诊断（仅读公开配置元数据，不访问私有账本，也不引用合成测试数据）。

- **复算命令**（仓库根目录运行，纯 Python 标准库）：
  ```bash
  python3 studies/harness-quantification/model_coupling_analysis.py
  python3 studies/harness-quantification/model_coupling_analysis.py --json
  ```
- **配套链路预检协议**：`../data/schema/model-link-check-0.1.json`（对应方法报告 §12.2 K 表与 §12.4 十项链路状态机）。
- **证据边界**：本分析基于静态架构实证与公开配置清单，**本脚本本身不访问私有账本，也不引用合成测试数据**（`synthetic-example.json` 仅供脚本测试，严格排除在研究结论之外）。随着作者私有题库 `pilot-2` 脱敏汇总（`research/private-bench/pilot-2.json`）入库，本文件已同步更新公共配置清单扩展至 25 组后的二部图连通性结果。

---

## 核心结论（一页读完）

1. **总体结构相似 ≠ 模型耦合方式相似（§12.1 实证）**：在 1,157 对模型链路覆盖率 ≥ 80% 的配置对上，全 36 字段总体结构距离 `D_structure` 与 5 字段模型耦合子空间距离 `D_model_chain` 的 Spearman 相关仅 **$\rho = 0.4212$**。像 `B02 GitHub Copilot`—`A11 Kilo Code`（总体结构距离 `0.1881`，互为近邻）和 `A01 Claude Code`—`A05 Kimi Code`（`0.2007`，100% 覆盖），在模型耦合子空间上的差异分别高达 **`0.5833`** 与 **`0.5667`**。因此**不能把一个 Harness 上测得的模型适配结论直接套用到总体结构相近的另一个 Harness**。
2. **协议转译、缺失败回退与无内置金额上限是 52 配置的三大普遍风险**：
   - `84.6%`（44/52）的配置存在 `protocol_translation`（如将 MCP／外部协议模式转译进模型工具定义），另有 `4` 个配置仍使用 `text_parsing`（`A04`、`C02`、`C03`、`C06`）；
   - 仅 **`6/52`（11.5%）** 具备模型 `failover`（`A01`、`A03`、`B04`、`B06`、`B11`、`D05`），而 `23/52` 为单一固定模型无回退；
   - 仅 **`2/52`** 具备显式金额硬上限（`D03`、`D04`）、**`2/52`** 具备总 Token 硬上限（`A04`、`C01`），其余产品主要依赖单次输出上限（29）或调用次数（21），`16/52` 为明确无预算硬停（4）或未知（12）；
   - **`22/52`（42.3%）** 同时具备多代理（`F25=present`）与按角色／模型自选委派（`F11`），意味着超四成工具在实测阶段已必须按方法报告 §12.8 记为**角色图**，而不能压成单一 `(H, M)` 二元组。
3. **私有题库公共配置清单（25 组，覆盖 `pilot-2`）出现局部连通分量，但整体仍不可全图分离主效应（§12.7 实证）**：
   - `research/private-bench/configs.json` 扩展至 25 个配置，横跨 8 个 Harness（`A01`/`A02`/`A04`/`A05`/`A06`/`A07`/`A08`/`B12`）和 19 个模型。其中 `Qwen3.8-27B（本机）` 桥接了 `A04`↔`A07`，`Kimi K3（256K）` 与 `Kimi For Coding` 桥接了 `A05`↔`A07`，使 `{A04, A05, A07}` 合并为 **1 个三壳连通分量**（但需注意 `pilot-2` 中 `A05` 的这两组因作废运行较多仅覆盖 10–11 题，真正完整同题同限额的跨壳对照为 `A04` vs `A07` 的 `Qwen3.8-27B（本机）` xhigh）。
   - 其余 5 个 Harness（`A01`、`A02`、`A06`、`A08`、`B12`）仍是彼此隔离的单壳分量，全图共 **6 个连通分量**，按 §12.7 层级模型 $\operatorname{logit}(p_{hmtr}) = \mu + \alpha_h + \beta_m + \gamma_{hm} + \dots$ 仍无法做全图外壳／模型主效应分离，**仍须按组合本身汇报，不排跨产品胜负榜**。
   - 若未来希望打通全部 6 个分量，最少仍需补 **`5` 组跨壳桥接配置**（利用开放多 Provider 壳 `A07 DeepSeek Harness` 或 `A08 OpenCode` 分别接通 `A01`、`A02`、`A06`、`A08`、`B12` 对应模型）。

---

## 一、52 个本地配置的模型耦合与压缩链路画像

### 1. 五个核心耦合字段实证分布

| 字段 | 问题 | 已知 / 已知不存在 / 未知 | 主要取值频次（52 配置） |
|---|---|---|---|
| `F09` | 模型调用抽象放在哪里？ | 51 / 0 / 1 | `adapter_layer` 34 · `protocol_gateway` 13 · `vendor_sdk` 4（`A01`/`A02`/`A03`/`C10`） |
| `F10` | 工具调用如何表达？ | 49 / 3 / 0 | `protocol_translation` 44 · `native_structured` 38 · `script_dispatch` 16 · `text_parsing` 4 |
| `F11` | 模型在任务中如何分配？ | 49 / 0 / 3 | `single_fixed` 23 · `model_selected_delegation` 18 · `per_role` 9 · `per_request_routing` 8 · `failover` 6 |
| `F12` | 怎样管理调用预算？ | 36 / 4 / 12 | `output_limit` 29 · `call_count` 21 · `time` 9 · `money` 2 · `total_tokens` 2 |
| `F14` | 超长内容如何缩减？ | 50 / 0 / 2 | `summarization` 45 · `truncation` 45 · `tool_result_replacement` 22 · `segment_selection` 2 |

### 2. 六类有效能力降级与治理风险分桶（对应 §12.4 预检重点）

| 风险／复杂性类别 | 命中数（/52） | 典型配置 | 对 Harness × 模型适配的具体影响 |
|---|---:|---|---|
| **非纯原生工具通路**（`F10` 含转译 / 脚本 / 文本解析） | 46 | 44 含协议转译；4 含文本解析（`A04`/`C02`/`C03`/`C06`） | MCP 模式转译与文本解析对模型 JSON Schema 遵守度敏感，必须过 `K01`–`K03` 预检 |
| **单一固定无回退**（`F11=['single_fixed']`） | 23 | `A05`/`A09`/`A10`/`A14`/`A15`/`A18`/`B05` 等 | 遇上游 429/5xx 只能重试或中断，无法按渠道降级（需核对 `K09`） |
| **多代理混模角色图**（`F25=present` 且 `F11` 含 `per_role` / `model_selected_delegation`） | 22 | `A01`/`A02`/`A04`/`A06`/`A07`/`A08`/`A11`/`B12`/`D05` 等 | 单次任务账单与表现由多个模型共同决定，实测须按 §12.8 分别记录各角色用量（`K08`） |
| **无内置预算硬停或未知**（`F12` 为 `known_absent` 或 `unknown`） | 16 | 明确无：`A02`/`B06`/`B18`/`C05`；未知：12 个多为闭源 | 长循环易失控烧费，必须由外部编排器或账户硬限额兜底（`K10`） |
| **纯截断无摘要缩减**（`F14=['truncation']`） | 4 | `B07 TRAE`、`D02 n8n`、`D03 mini-SWE-agent`、`D04 SWE-agent` | 长上下文对话容易静默丢弃早期约束与工具错误（需重点查 `K06`） |
| **固定厂商 SDK 绑定**（`F09='vendor_sdk'`） | 4 | `A01`、`A02`、`A03`、`C10` | 难以直接跨厂商换模，在多壳对照实验中属于受约束端 |

---

## 二、总体架构距离与模型耦合距离的解耦实证（§12.1 & §12.5）

在 1,157 对模型耦合覆盖率 ≥ 80% 的配置对上：
- 全 36 字段总体距离中位数 **`0.4074`**，5 字段模型耦合子空间距离中位数 **`0.5208`**；
- 两者秩相关仅 **Spearman $\rho = 0.4212$**，明显低于任意单一删组后的全库相关（`≥ 0.9828`），说明模型耦合维度在总体架构相近的工具之间仍然存在剧烈分化。

下表列出全库覆盖率 ≥ 90%、**总体架构最接近（`d_structure ≤ 0.25`）但模型耦合链路差异最大（`d_model_chain ≥ 0.45`）** 的代表配置对：

| 配置对 | 总体结构距离 `d_structure` | 模型耦合距离 `d_model_chain` | 差值 `Δ` | 共同覆盖（全 / 链） | 差异来源简析 |
|---|---:|---:|---:|---:|---|
| `B01 Cursor` — `B10 Factory Droid` | 0.2152 | **0.7500** | +0.5348 | 94.4% / 80% | 模型分配（路由 vs 单一固定）、工具表达与压缩策略分歧大 |
| `B02 GitHub Copilot` — `B10 Factory Droid` | 0.2157 | **0.6667** | +0.4510 | 94.4% / 80% | 协议网关多路由 vs 适配器层单一固定 |
| `A11 Kilo Code` — `B02 GitHub Copilot` | **0.1881** | **0.5833** | +0.3952 | 97.2% / 80% | 虽为总体结构第一近邻，但模型抽象、工具表达与预算控制截然不同 |
| `A01 Claude Code` — `A05 Kimi Code` | 0.2007 | **0.5667** | +0.3659 | **100% / 100%** | `A01` 为 `vendor_sdk` + 多角色/回退/工具结果替换；`A05` 为 `adapter_layer` + 单一固定 |
| `B03 Devin Desktop` — `B10 Factory Droid` | 0.2357 | **0.6000** | +0.3643 | 97.2% / 100% | 模型路由、预算与上下文缩减路径不同 |

这一结果直接印证了方法报告 §12.5 的分账原则：在联合向量里，**结构距离 $D_{\mathrm{structure}}$ 与接口／耦合距离 $D_{\mathrm{interface}}$ 必须并排呈现，不能互相替代**。

---

## 三、私有题库公共配置清单（`configs.json`）的 §12.7 可识别性诊断

### 1. 八个受测 Harness 的静态模型耦合特征与当前二部图连通性

检查 `research/private-bench/configs.json` 中的 25 项公开配置定义（涵盖 `pilot-2.json` 已入库真实汇总）：

| 连通分量 | Harness（`adjudication-2` 模型链路画像） | 配置数 | 清单内对应模型 |
|---:|---|---:|---|
| 1 | `A01 Claude Code`（`vendor_sdk`、`per_role+failover+delegation`、有硬预算、`trunc+sum+replace`） | 2 | `Claude Opus 5.5`、`Claude Sonnet 5.5` |
| 2 | `A02 Codex`（`vendor_sdk`、`delegation`、**CLI 无内置预算硬停**靠编排器限额兜底、`trunc+sum+replace`） | 4 | `GPT-6 Astra`、`GPT-6.1 Sol`、`GPT-6 Sol`、`GPT-6 Luna` |
| 3 | **`A04 Qwen Code` ＋ `A05 Kimi Code` ＋ `A07 DeepSeek Harness`**（三壳经 3 个共享模型连通：`A04` 含 `total_tokens` 硬停、`A05` 为 `single_fixed`、`A07` 为 `adapter_layer+delegation`） | 11 | 共享桥接：`Qwen3.8-27B（本机）`（`A04`↔`A07`）、`Kimi K3（256K）` 与 `Kimi For Coding`（`A05`↔`A07`）；其余：`Qwen3.8-Max/Flash（Token Plan）`、`Kimi K3.1 Pro`、`Kimi K3` |
| 4 | `A06 MiMo Code`（`adapter_layer`、`delegation`、有硬预算、`trunc+sum+replace`） | 3 | `MiMo V2.6 Pro`（default/low）、`MiMo V2.6 Flash` |
| 5 | `A08 OpenCode`（`adapter_layer`、`delegation`、有硬预算、`trunc+sum` 无工具结果替换） | 2 | `Step 5 Preview（免费通道）`、`MiMo V2.6 Flash（免费通道）` |
| 6 | `B12 Google Antigravity`（`protocol_gateway`、`per_role`、预算未知、`trunc+sum+replace`） | 3 | `Gemini 3.8 Flash`（high/medium）、`Gemini 3.1 Pro` |

**诊断结论**：
- 8 个 Harness × 19 个模型构成 **6 个连通分量**，其中 `{A04, A05, A07}` 已通过 3 个共享模型局部连通（与本仓库独立进行的第三阶段公开受控实验 `A04/A07/A06 × Qwen3.8-Max/Flash` 互为印证），而 `A01`/`A02`/`A06`/`A08`/`B12` 之间依然隔离。
- 值得注意的是，编排器在 `configs.json` 中为 `A02 Codex` 统一施加的外部限额（`steps: 60, minutes: 30, api_usd: 2–5`）恰好补齐了 `A02` 自身 `F12=known_absent` 的缺口；在 `pilot-2` 唯一完整同题同限额的跨壳对照（`Qwen3.8-27B（本机）` xhigh，72 步 / 50 分钟）上，`A04 Qwen Code`（48/61，79%，超时 6 次）显著高于 `A07 DeepSeek Harness`（39/63，62%，超时 13 次），直观验证了同一模型权重在不同外壳下仍会出现两位数百分点差异。

### 2. 打通全图的最小桥接设计（供未来授权实验参考）

在不强迫 `A01`、`A02`、`B12` 脱离各自原生厂商通道的前提下，利用开放多 Provider 壳 **`A07 DeepSeek Harness`**（或 `A08 OpenCode`）补齐其余 **5 组最小桥接配置**，即可把全部 6 个分量连成 1 张全连通图：

| 桥接编号 | 建议桥接组合（壳 × 模型） | 连接的两个分量 | 优先通过的链路预检项（`model-link-check-0.1.json`） |
|---:|---|---|---|
| B-1 | `A07 DeepSeek Harness` × `Claude Sonnet 5.5` | 分量 3 ↔ 分量 1（`A01`） | `K01`、`K02`、`K05`、`K06`（对比 `A01` 与 `A07` 的上下文压缩路径） |
| B-2 | `A07 DeepSeek Harness` × `GPT-6.1 Sol`（或现行 `GPT-6.2 Sol`） | 分量 3 ↔ 分量 2（`A02`） | `K01`、`K03`、`K06`、`K10` |
| B-3 | `A07 DeepSeek Harness` × `MiMo V2.6 Pro`（或 `A06` × `Qwen3.8-Max`） | 分量 3 ↔ 分量 4（`A06`） | 已在第三阶段公开受控实验（`A04/A07/A06 × Qwen3.8-Max/Flash`）中实测贯通 |
| B-4 | `A08 OpenCode` × `Kimi K3`（或 `Kimi For Coding`） | 分量 5 ↔ 分量 3（`A07`） | `K01`、`K02`、`K06`（直接检验 `A07` 与 `A08` 工具结果替换差异） |
| B-5 | `A07 DeepSeek Harness` × `Gemini 3.8 Flash`（或现行 `Gemini 4`） | 分量 3 ↔ 分量 6（`B12`） | `K01`、`K02`、`K07`、`K08` |

> **方法论提醒（§12.7）**：上述 4 组桥接是让线性主效应（$\alpha_h$ 与 $\beta_m$）具备**最低图连通条件**的必要前提，但仅靠单点桥接仍不足以估计任意交互项 $\gamma_{hm}$；若要检验特定壳与模型的交叉交互效应（如某模型是否对 `tool_result_replacement` 或 `script_dispatch` 更敏感），应在通过 `K01–K10` 链路预检后，对目标 2×2 组合在同一批受控任务上做重复运行。
