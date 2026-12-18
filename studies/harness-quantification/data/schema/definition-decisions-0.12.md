# 码本 fields-0.12 修订与校验收口决定草案

这份文档汇总 `recode-2`（52 配置、`fields-0.11` 双编码）、`adjudication-2`（含 170 项子维度裁决与 34 处 `lead` 跨配置统一）、`batches/explanatory-coverage.md`（解释覆盖表）及 `validate_data.py --lint` 运行结果，作为下一版小修 `fields-0.12` 的规则与工程收口记录。它只作方法与维护记录，**不发给编码者**；已冻结的 `recode-2` 与 `adjudication-2` 数据保持在 `fields-0.11` 口径，不回改。

- **定位**：**小修不破主干**。保持九组 36 个主字段编号、问题、主类型与基线距离公式不变；将解释覆盖表查出的 5 项结构缺口分流处理，收口 `F06`/`F23` 容器边界与 `adjudication-2` 残留口径，并以码本版本号门控把 `L1–L3` 闭源合规从 advisory `--lint` 升级为新轮次硬校验。
- **状态**：设计与收口草案（2026-12-18 落盘）；其中不破坏历史的只读校验盲区修复（`validate_data.py` 的 `is_closed_core_config`）与子维度敏感性实证（`structural_analysis.py`）已同步落地，其余码本条文待启动新一轮编码或 `fields-0.12` 正式切版时启用。

---

## 一、解释覆盖表 5 项结构缺口的分流方案

依据 `batches/explanatory-coverage.md`，主报告核心章节和重点档案中的 31 条关键区分维度有 5 条属于 36 主字段未覆盖的结构缺口。全部塞进主字段会引入极端低方差或与“执行架构”正交的噪声，按以下三路分流：

| 缺口项（覆盖表编号） | 分流去向 | 建议挂接与词表／字段草案 | 向后兼容与方法边界 |
|---|---|---|---|
| **1. 编辑契约形态**（#9：整文件重写 / 补丁 / 符号编辑 / 仅 shell） | `fields-0.12` 可选子维度试行 | 挂 `F10` 新增 `facets.edit_contract`（`type: "set"`、`in_distance: false`、`optional: true`），词表：`whole_file`、`text_patch`、`symbol_ast`、`shell_only`。同一循环按模型切换多套契约（如 `A06`）多选并在 `value_note` 注明。 | `optional: true` 且不进距离，对 `fields-0.11` 历史数据零破坏；`F10=known_absent` 时为 `null`；闭源配置常仅称 “Edit tool”，不纳入通用距离。 |
| **2. 前缀缓存冻结策略**（#13：会话级冻结 vs 每轮动态重读） | 留至 `fields-0.2`（或开源专项观察） | 预留挂 `F13.prompt_stability`（`nominal`、`in_distance: false`、`optional: true`）：`session_frozen` / `per_turn_dynamic` / `hybrid_checkpoint`。 | 属深层请求拼接细节，闭源配置几乎 100% 不可观测；`fields-0.12` 不设必填以免放大缺失。 |
| **3. 执行循环可替换深度**（#21：外围钩子 vs 循环/调度器本身可替换） | 留至 `fields-0.2` | 暂不动主字段；后续若扩充“自研底座”专题，可在 `F29` 增设 `optional` 子维度 `replaceable_core`（`hooks_only` / `pluggable_loop`）。 | 当前 52 配置中仅极少数（如 `A07` DSH）公开循环工厂接缝，单列主字段将产生 51/52 极端低方差。 |
| **4. 数据流与默认遥测／外连**（#24：默认遥测、推理位置与完全离线能力） | **明确排除出 36 结构字段**，外置至配置元数据（`config-0.2`） | 在 `data/configs/*.json` 新增可选 `dataflow_profile`：`default_telemetry`（`off`/`opt_out`/`opt_in`/`unknown`）、`model_inference_locality`、`builtin_outbound_services`、`full_offline_capable`。 | 属隐私与离线合规硬约束，与“代理执行架构”正交；外置后可直接供场景硬约束筛选，避免相同架构因默认遥测产生虚假结构距离。 |
| **5. 多用户组织治理**（#25：RBAC / 多用户隔离 / 组织策略下发） | `fields-0.12` 排除出单机结构主字段；留至 `fields-0.2` 与云端／团队配置一并设计 | 短期仅在配置元数据记 `deployment_tenancy`（`single_user` / `multi_user_local` / `org_managed`），不进距离；待放开 `mode == "local"` 范围、纳入云端工作台与团队版时统一设计。 | 当前 52 样本全为单人本地配置，强行加入 F 组会造成 45+ 配置全为 `known_absent` 并稀释权限权重。 |

---

## 二、`L4` 容器运行边界收口（`C07` / `C08` / `D02`：`F06` vs `F23`）

在 `recode-2` 上共触发 4 条 `L4`（`L4a=1`、`L4b=3`），且 `D02` 是全库 52 配置经 `adjudication-2` 定稿后唯一残留 `F06`/`F23` 容器不对称的条目：

1. **`C07`（LibreChat，`gemini` 触发 `L4b`，裁决取 `F06=known_absent`、`F23=known_absent`）**：默认聊天不注册任何工具，Docker Compose 只限定 Web 应用部署边界，不应计 `F23[container_policy]`。
   - **条文修订建议**：在 `fields[F23].vocabulary[container_policy].criterion` 追加——“仅因产品以 Docker/Compose 方式安装部署、而默认路径下（含按总则 R2 添加内容后）模型没有任何本地工具或外部动作可在容器内执行的，容器只限定应用部署边界，不计本项，在 `value_note` 写‘可选：’。”
2. **`C08`（LobeHub，`gemini` 触发 `L4a`，裁决取 `F06` 含 `container`、`F23` 含 `container_policy`）**：内置工具运行在应用容器内且受非 root / 卷挂载约束，但两位编码者对“同容器部署隔离”是否计入 `F23` 读法不一。
   - **条文修订建议（不破已裁决数据）**：维持 `C03`/`C06`/`C08`/`C10`/`D01`/`D04` 一致的现行口径——只要有本地工具代码在容器内执行且存在非 root／挂载／网络限制，即同步记 `F06=container` 与 `F23=container_policy`，并要求在 `F23.value_note` 注明“同容器部署隔离”或“独立工具容器”（可选加 `F23.container_scope` 展示子维度）。
3. **`D02`（n8n，双编码均触发 `L4b`，裁决取 `F06=known_absent`、`F23` 含 `container_policy`）**：这是 `F06` 与 `F23` 对总则 R2 的**合法结构不对称**——`F06.scope_rule` 明确不按 R2（默认画布未接线工具节点故记 `known_absent`），而 `F23` 按 R2 计入接入自带工具节点后的容器与受限运行时隔离。
   - **条文与校验收口**：在 `F06.scope_rule` 与 `F23.scope_rule` 互相注明此合法不对称；`validate_data.py` 中 `L4a` 保持告警以防 `C08` 类漏判，`L4b` 维持 advisory `--lint` 不升为硬错误。

---

## 三、`L1–L3` 闭源合规、校验盲区修复与新轮次升级策略

1. **已定位并修复的代码盲区（`is_closed_core_config`）**：
   - 原 `validate_data.is_closed_config(cfg)` 仅检查配置证据卡是否含任意 `source_path`。实查发现 `A01__claude-code__cli-default` 执行核心闭源（36/36 字段均走 R6 `推断：`），但因配置记录引用了公开仓库的 `CHANGELOG.md` 与 `mods/README.md` 并标为 `source_path`，导致 `is_closed_config(A01)` 返回 `False`、完全绕过 `L1/L2`。
   - 现已在 `validate_data.py` 新增 `is_closed_core_config(cfg)`（用于 `lint_coding`）：显式支持未来配置字段 `core_source_visibility == "closed"`，同时将所有 `source_path` 证据卡全部指向 `README`/`CHANGELOG`/`*.md` 等纯文档文件的配置识别为闭源核心配置（实测全库 52 配置仅精准命中 `A01`，37 个开源代码配置零误判）；原 `is_closed_config(cfg)` 保持不变以兼容已发布统计口径（14 个无任何 `source_path` 的纯文档配置）。
2. **`fields-0.12` 新轮次版本门控升级方案**：
   - 不回改冻结的 `fields-0.11`（`recode-2` / `adjudication-2`）。
   - 在 `fields-0.12` 启用时，于 `validate_data.py` 按 `codebook_version >= "fields-0.12"` 将 `L1`、`L2`、`L3`（及 `L5`/`L6`/`L7`）升级为硬错误，并在单段验收入口 `pilot/parts.py check` 前置读取配置记录拦截违规单段，防止像 `recode-2` 中 `gemini` 漏写 `推断：` 前缀进而连带绕过第 316 行置信度检查的逃逸现象重演。
   - `coding-card` 升为 `coding-card-v13` 时置顶提示：闭源核心配置（含仅公开 `CHANGELOG.md`/说明仓库的配置）凡无代码 `source_path` 证据卡的 `known`/`known_absent` 条目，必须同时满足 `confidence: "low"` 与严格全角 `推断：` 开头（借证统一写作 `推断：……借自：……`）。
3. **待同步审定的 3 条 `adjudication-2` 口径判句与 6 条词表建议**：
   - 口径判句：`A01 F24` 的 `ExitPlanMode` 审批落盘门槛、闭源配置 `F10 native_structured` 统一推断门槛、内嵌闭源核心（`B02`、`B21`）的借证边界。
   - 词表建议：`recode-2.md` 记录的 6 条 `vocabulary_proposals`（`F02`/`F03`×2/`F04`/`F30`/`F32`），原则上能归入现有词表或 `value_note` 的不扩词表。

---

## 四、重点子维度是否进入距离公式的结论

基于 `adjudication-2` 52 配置实测覆盖率与 `batches/structural-analysis.md` 中的 `--with-facets` 敏感性对照：

| 子维度 | 开源覆盖 | 闭源覆盖 | `fields-0.12` 建议 |
|---|---:|---:|---|
| `F21.default_*`（4 项） | 37–38/38 (97–100%) | 11–14/14 (79–100%) | 区分度最高、覆盖最均衡；`fields-0.12` 暂保持展示层，作为未来字段内拆分（不增 F 组总权）的第一候选，需继续观察与 `F22` 的共变。 |
| `F01.secondary_modes` | 38/38 (100%) | 14/14 (100%) | 覆盖 100%，可缓解 `F01` 主取值高度集中于 `model_loop` 的低方差；保持展示层，敏感性试算仅在 `F01` 字段内占小权重（如 0.3）。 |
| `F12.hard_stop` | 30/34 (88.2%) | 6/6（但主字段 8/14 未知 → 净 42.9%） | `fields.json` 现标 `in_distance: true` 而 `trial_distance.py` 基线未启用，须消除规范与代码脱节：基线距离保持 36 主字段不变，同时在 `structural_analysis.py` 提供显式 `--with-facets` 敏感性对照并在 `fields-0.12` 写明基线状态。 |
| `F23.prompt_only` | 34/38 (89.5%) | **2/13 (15.4%)** | **永久保留在展示层**，不进入通用距离公式，避免极端可观测性不对称拉宽闭源上下界并造成开源单侧拉距。 |
