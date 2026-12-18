# 第三阶段实验包：千问夜间四折跨壳链路体检与受控对照（方案 A）

本目录落地方案报告第 12 章与第 13 章设计的第三阶段首轮公开可复现实验：固定同一模型端点（千问 Token Plan 夜间四折 `qwen3.8-max`；链路体检另附 `qwen3.8-flash` 退化对照），横向比较 3 个结构机制差异明确的本地命令行 Harness：

- **`A04 Qwen Code`**（原生基准壳：`F02=prompt_text_only`，含 `text_parsing` 兜底、`total_tokens` 预算上限与 `tool_result_replacement`）
- **`A07 DeepSeek Harness (DSH)`**（工程化多模型壳：`F02=structured_task_list`，无 `text_parsing` 兜底，含 `tool_result_replacement`）
- **`A06 MiMo Code`**（事件状态对照壳：`F02=structured_task_list`，已装 CLI 中唯一采用 `F13=typed_event_rebuild` 类型化事件重建上下文的壳）

## 与方法报告 §12.2 五表结构的对应关系

| 方法表 | 本目录文件 | 内容与约束 |
|---|---|---|
| `H`（Harness 配置） | `protocol.json` + `../../data/codings/` & `../../data/adjudications/` | 绑定 `adjudication-2` 已核定字段与实测时精确版本号 |
| `M`（模型端点） | `protocol.json` | `qwen3.8-max` / `qwen3.8-flash`（`qwen-tp`，仅限 UTC `14:00–24:00` / 北京 `22:00–08:00` 四折窗） |
| `K`（链路预检，方向 2） | `results/link-checks.json` | 严格遵循 `../../data/schema/model-link-check-0.1.json` 的 `K01–K10` 状态机 |
| `T`（公开任务包，方向 3） | `task_runner.py`（`T01–T05`） | 5 道纯 Python 标准库、零外部依赖、100% 公开可复现的受控工程任务 |
| `Y`（运行结果与统计） | `results/controlled-runs.json` + `phase3_eval.py` | 记录全部分母、失败分类、行为向量、双口径成本与按任务配对自助法区间 |

## 使用方式

```bash
# 1. 自检 5 道受控任务：确认初始缺陷基线必失败、参考实现必通过（零模型调用）
python3 studies/harness-quantification/experiments/phase3-qwen-cross-harness/task_runner.py self-check

# 2. 生成单道任务的干净独立 git 工作区，供任一受控 Harness 运行
python3 studies/harness-quantification/experiments/phase3-qwen-cross-harness/task_runner.py materialize T01_long_output_needle --out /tmp/p3-t01

# 3. 确定性验收该工作区并输出标准 Y 表评分摘要
python3 studies/harness-quantification/experiments/phase3-qwen-cross-harness/task_runner.py verify T01_long_output_needle --workdir /tmp/p3-t01 --json

# 4. 校验并汇总 K 表（方向 2）与 Y 表（方向 3）实证结果
python3 studies/harness-quantification/experiments/phase3-qwen-cross-harness/phase3_eval.py --summary
```

## 证据与合规边界

1. **绝不混入合成结果**：`results/link-checks.json` 与 `results/controlled-runs.json` 中的任何记录只要带有 `"synthetic": true`，分析脚本会自动拒绝将其计入真实结论。
2. **仅在打折窗开跑**：所有真实 `qwen-tp` 运行必须经编排器受控通道执行（统一过 `pz-admit` 额度记账与密钥代理），且仅在 UTC `14:00–24:00`（北京 `22:00–08:00`）四折窗口内发起。
3. **只放公开合成材料**：本目录不包含任何私有题库题目、评分细则、密钥或本机个人路径，适合随报告公开发布与独立复现。
