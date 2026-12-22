// MIT. Pure mathematical engine for the offline Harness Quantification Explorer.
// Matches studies/harness-quantification/trial_distance.py exactly (verified by unit tests to < 1e-9).

export const KNOWN_STATUSES = new Set(['known', 'known_absent']);
export const GATE_FIELD = 'F25';
export const GATE_DEPENDENTS = ['F26', 'F27', 'F28'];
export const DEFAULT_GATE_COST = 0.75;
export const ALLOWED_GATE_COSTS = [0.5, 0.75, 1.0];
export const WEIGHT_GROUP_IDS = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I'];
export const MAX_GROUP_WEIGHT = 5;

// Hard constraints backed directly by fields-0.11 vocabularies (plus config open/closed metadata).
export const SCENARIO_CONSTRAINTS = [
  {
    id: 'open_source',
    label: '开源源码快照',
    short: '开源有源码',
    group: '基础可见性',
    desc: '排除纯闭源官方文档推断对象，仅保留有固定提交源码快照的配置（38/52）。',
    metaCheck: 'open_source',
  },
  {
    id: 'hard_isolation',
    label: '系统级隔离或容器沙箱',
    short: '系统/容器沙箱',
    group: 'F 权限与执行约束',
    desc: 'F23 包含操作系统隔离（os_isolation）、容器策略（container_policy）或运行时沙箱（runtime_sandbox）。',
    field: 'F23',
    op: 'includes_any',
    values: ['os_isolation', 'container_policy', 'runtime_sandbox'],
  },
  {
    id: 'approval_granular',
    label: '调用层或操作层审批',
    short: '细粒度审批',
    group: 'F 权限与执行约束',
    desc: 'F22 支持在单次工具调用（tool_call）或具体操作（specific_operation）层拦截审批。',
    field: 'F22',
    op: 'includes_any',
    values: ['tool_call', 'specific_operation'],
  },
  {
    id: 'audit_approval',
    label: '审计记录关联审批',
    short: '审计关联审批',
    group: 'F 权限与执行约束',
    desc: 'F24 审计记录包含审批信息（approval），便于事后追责。',
    field: 'F24',
    op: 'includes_any',
    values: ['approval'],
  },
  {
    id: 'workspace_snap',
    label: '工作区快照回退',
    short: '工作区快照',
    group: 'E 状态与恢复',
    desc: 'F20 支持工作区快照（workspace_snapshot），改坏文件时可回退工作区状态。',
    field: 'F20',
    op: 'includes_any',
    values: ['workspace_snapshot'],
  },
  {
    id: 'budget_guard',
    label: 'Token / 次数 / 金额预算控制',
    short: '调用预算控制',
    group: 'C 模型接入与调用',
    desc: 'F12 具备总 Token（total_tokens）、调用次数（call_count）或金额（money）预算上限控制。',
    field: 'F12',
    op: 'includes_any',
    values: ['total_tokens', 'call_count', 'money'],
  },
  {
    id: 'multi_agent',
    label: '框架管理的多代理协作',
    short: '多代理协作',
    group: 'G 多代理协作',
    desc: 'F25 为 present：存在由框架统一创建与调度的多个代理。',
    field: 'F25',
    op: 'equals_any',
    values: ['present'],
  },
  {
    id: 'mcp_ext',
    label: '外部协议扩展（如 MCP）',
    short: '外部协议扩展',
    group: 'H 扩展与集成',
    desc: 'F29 包含外部协议服务（external_protocol_service），可按标准协议挂载外部工具。',
    field: 'F29',
    op: 'includes_any',
    values: ['external_protocol_service'],
  },
  {
    id: 'hooks_tool',
    label: '工具前后钩子干预',
    short: '工具前后钩子',
    group: 'H 扩展与集成',
    desc: 'F31 允许在工具执行前后（tool_before_after）挂载钩子做校验或拦截。',
    field: 'F31',
    op: 'includes_any',
    values: ['tool_before_after'],
  },
  {
    id: 'cross_session_mem',
    label: '自动摘要 / 结构化 / 检索记忆',
    short: '跨会话记忆',
    group: 'D 上下文与知识',
    desc: 'F16 具备自动摘要（auto_summary）、结构化记录（structured_records）或检索库（retrieval_store）。',
    field: 'F16',
    op: 'includes_any',
    values: ['auto_summary', 'structured_records', 'retrieval_store'],
  },
  {
    id: 'persistent_queue',
    label: '未完成工作持久队列',
    short: '持久任务队列',
    group: 'I 触发与持续运行',
    desc: 'F35 为 persistent：未完成工作落在持久队列中，重启后不丢队列。',
    field: 'F35',
    op: 'equals_any',
    values: ['persistent'],
  },
  {
    id: 'embeddable',
    label: '库 / 服务 API / 公共协议嵌入',
    short: '可程序化嵌入',
    group: 'H 扩展与集成',
    desc: 'F32 支持作为库（library）、服务 API（service_api）或公共协议服务端（public_protocol）嵌入外部系统。',
    field: 'F32',
    op: 'includes_any',
    values: ['library', 'service_api', 'public_protocol'],
  },
];

// Exploratory scenario presets (illustrative only, NOT default endorsements; cf. report.md §9.3-9.4).
export const SCENARIO_PRESETS = [
  {
    id: 'equal',
    name: '九组等权基线',
    desc: '不加预设硬约束，九大维度权重全部为 1（各占 11.1%），与方法报告主基线一致。',
    constraints: [],
    weights: { A: 1, B: 1, C: 1, D: 1, E: 1, F: 1, G: 1, H: 1, I: 1 },
  },
  {
    id: 'safe_repo',
    name: '高安全与可回退改代码',
    desc: '示例：要求系统/容器沙箱、工作区快照与细粒度审批，并在结构比较中提高权限（F）、恢复（E）与运行边界（B）权重。',
    constraints: ['hard_isolation', 'workspace_snap', 'approval_granular'],
    weights: { A: 1, B: 2, C: 1, D: 1, E: 2, F: 3, G: 1, H: 1, I: 1 },
  },
  {
    id: 'multi_agent_orch',
    name: '多代理协同与可嵌入编排',
    desc: '示例：要求框架管理的多代理、工具前后钩子与可程序化嵌入，并提高多代理（G）、扩展（H）与控制流（A）权重。',
    constraints: ['multi_agent', 'hooks_tool', 'embeddable'],
    weights: { A: 2, B: 1, C: 1, D: 1, E: 1, F: 1, G: 3, H: 2, I: 1 },
  },
  {
    id: 'unattended_bg',
    name: '定时／后台持久队列运行',
    desc: '示例：要求持久任务队列与调用预算控制，并提高持续运行（I）、恢复（E）、模型预算（C）与权限（F）权重。',
    constraints: ['persistent_queue', 'budget_guard'],
    weights: { A: 1, B: 1, C: 2, D: 1, E: 2, F: 2, G: 1, H: 1, I: 3 },
  },
  {
    id: 'long_memory',
    name: '长周期记忆与知识整理',
    desc: '示例：要求自动摘要/结构化/检索库跨会话记忆，并提高上下文与知识（D）、恢复（E）与扩展（H）权重。',
    constraints: ['cross_session_mem'],
    weights: { A: 1, B: 1, C: 1, D: 3, E: 2, F: 1, G: 1, H: 2, I: 1 },
  },
];

/**
 * Single-field difference between two merged field entries { s/status, v/value }.
 * Returns null if either side is not known/known_absent.
 */
export function fieldDiff(field, x, y) {
  const sx = x.s ?? x.status;
  const sy = y.s ?? y.status;
  if (!KNOWN_STATUSES.has(sx) || !KNOWN_STATUSES.has(sy)) return null;
  const a = x.v ?? x.value;
  const b = y.v ?? y.value;
  if (field.type === 'nominal') {
    return a !== b ? 1.0 : 0.0;
  }
  const sa = new Set(Array.isArray(a) ? a : []);
  const sb = new Set(Array.isArray(b) ? b : []);
  const union = new Set([...sa, ...sb]);
  if (union.size === 0) return 0.0;
  let inter = 0;
  for (const item of sa) {
    if (sb.has(item)) inter++;
  }
  return 1 - inter / union.size;
}

/**
 * Normalize raw per-group weight map { A..I } into weights summing to 1.0.
 * Negative or non-finite numbers clamp to 0. Returns null if total weight is 0.
 */
export function normalizeGroupWeights(groups, rawWeights) {
  const cleaned = {};
  let sum = 0;
  for (const g of groups) {
    const raw = rawWeights ? Number(rawWeights[g.id]) : 1;
    const v = Number.isFinite(raw) && raw > 0 ? raw : 0;
    cleaned[g.id] = v;
    sum += v;
  }
  if (sum <= 0) return null;
  const norm = {};
  for (const g of groups) {
    norm[g.id] = cleaned[g.id] / sum;
  }
  return norm;
}

/**
 * Compute weighted pairwise comparison matching trial_distance.distance() when all group weights are equal.
 */
export function comparePairWeighted(leftFields, rightFields, schema, rawWeights = null, gateCost = DEFAULT_GATE_COST) {
  const fieldById = Object.fromEntries(schema.fields.map(f => [f.id, f]));
  const normWeights = normalizeGroupWeights(schema.groups, rawWeights);
  const totalFieldSlots = schema.fields.length;

  if (!normWeights) {
    const zeroGroups = schema.groups.map(g => ({
      id: g.id,
      name: g.name,
      weight: 0,
      coverage: 0,
      contribution: 0,
      localDiff: null,
      knownFields: 0,
      totalFields: g.fields.length,
      gated: null,
    }));
    const zeroFields = {};
    for (const f of schema.fields) {
      zeroFields[f.id] = { id: f.id, diff: null, weight: 0, contribution: 0, gated: null };
    }
    return {
      d_obs: null,
      coverage: 0,
      bounds: [0, 1],
      contribution: 0,
      knownFieldSlots: 0,
      totalFieldSlots,
      gateCost,
      groups: zeroGroups,
      fields: zeroFields,
    };
  }

  let known = 0.0;
  let contribution = 0.0;
  let knownFieldSlots = 0;
  const groups = [];
  const fieldDetails = {};

  for (const g of schema.groups) {
    const gw = normWeights[g.id];
    const fw = gw / g.fields.length;
    let gk = 0.0;
    let gc = 0.0;
    let gKnownCount = 0;
    let gatedMode = null;

    if (g.fields.includes(GATE_FIELD)) {
      const gx = leftFields[GATE_FIELD];
      const gy = rightFields[GATE_FIELD];
      const sx = gx.s ?? gx.status;
      const sy = gy.s ?? gy.status;
      if (KNOWN_STATUSES.has(sx) && KNOWN_STATUSES.has(sy)) {
        const px = (gx.v ?? gx.value) === 'present';
        const py = (gy.v ?? gy.value) === 'present';
        if (px !== py) {
          gk = gw;
          gc = gw * gateCost;
          gKnownCount = g.fields.length;
          gatedMode = 'gate_mismatch';
          fieldDetails[GATE_FIELD] = { id: GATE_FIELD, diff: 1.0, weight: gw, contribution: gc, gated: 'gate_mismatch' };
          for (const fid of GATE_DEPENDENTS) {
            fieldDetails[fid] = { id: fid, diff: null, weight: 0, contribution: 0, gated: 'absorbed_by_gate' };
          }
        } else if (!px) {
          gk = gw;
          gc = 0.0;
          gKnownCount = g.fields.length;
          gatedMode = 'both_absent';
          fieldDetails[GATE_FIELD] = { id: GATE_FIELD, diff: 0.0, weight: gw, contribution: 0, gated: 'both_absent' };
          for (const fid of GATE_DEPENDENTS) {
            fieldDetails[fid] = { id: fid, diff: 0.0, weight: 0, contribution: 0, gated: 'both_absent' };
          }
        } else {
          gk = fw;
          gKnownCount = 1;
          gatedMode = 'both_present';
          fieldDetails[GATE_FIELD] = { id: GATE_FIELD, diff: 0.0, weight: fw, contribution: 0, gated: 'both_present' };
          for (const fid of GATE_DEPENDENTS) {
            const d = fieldDiff(fieldById[fid], leftFields[fid], rightFields[fid]);
            if (d !== null) {
              gk += fw;
              gc += fw * d;
              gKnownCount += 1;
            }
            fieldDetails[fid] = { id: fid, diff: d, weight: fw, contribution: d !== null ? fw * d : 0, gated: null };
          }
        }
      } else {
        gatedMode = 'gate_unknown';
        fieldDetails[GATE_FIELD] = { id: GATE_FIELD, diff: null, weight: gw, contribution: 0, gated: 'gate_unknown' };
        for (const fid of GATE_DEPENDENTS) {
          fieldDetails[fid] = { id: fid, diff: null, weight: 0, contribution: 0, gated: 'gate_unknown' };
        }
      }
    } else {
      for (const fid of g.fields) {
        const d = fieldDiff(fieldById[fid], leftFields[fid], rightFields[fid]);
        if (d !== null) {
          gk += fw;
          gc += fw * d;
          gKnownCount += 1;
        }
        fieldDetails[fid] = { id: fid, diff: d, weight: fw, contribution: d !== null ? fw * d : 0, gated: null };
      }
    }

    known += gk;
    contribution += gc;
    knownFieldSlots += gKnownCount;
    groups.push({
      id: g.id,
      name: g.name,
      weight: gw,
      coverage: gw > 0 ? gk / gw : (gKnownCount / g.fields.length),
      contribution: gc,
      localDiff: gk > 0 ? gc / gk : null,
      knownFields: gKnownCount,
      totalFields: g.fields.length,
      gated: gatedMode,
    });
  }

  const dObs = known > 0 ? contribution / known : null;
  const dMin = contribution;
  const dMax = Math.min(1.0, contribution + (1 - known));
  return {
    d_obs: dObs,
    coverage: known,
    bounds: [dMin, dMax],
    contribution,
    knownFieldSlots,
    totalFieldSlots,
    gateCost,
    groups,
    fields: fieldDetails,
  };
}

/**
 * Equal-weight pairwise comparison matching trial_distance.distance().
 */
export function comparePair(leftFields, rightFields, schema, gateCost = DEFAULT_GATE_COST) {
  return comparePairWeighted(leftFields, rightFields, schema, null, gateCost);
}

/**
 * Evaluate one hard constraint against a config record using strict tri-state semantics:
 *   'pass' | 'unknown' | 'fail'
 */
export function evaluateSingleConstraint(record, constraint) {
  if (constraint.metaCheck === 'open_source') {
    return record.closed
      ? { id: constraint.id, status: 'fail', reason: '纯闭源官方文档推断' }
      : { id: constraint.id, status: 'pass', reason: '具备开源源码快照' };
  }
  const entry = record.fields && Object.hasOwn(record.fields, constraint.field) ? record.fields[constraint.field] : null;
  if (!entry) {
    return { id: constraint.id, status: 'unknown', reason: '字段缺失' };
  }
  const st = entry.s ?? entry.status;
  if (st === 'unknown') {
    return { id: constraint.id, status: 'unknown', unknown_reason: entry.ur || entry.unknown_reason || null, field: constraint.field };
  }
  if (st === 'known_absent' || st === 'not_applicable') {
    return { id: constraint.id, status: 'fail', field: constraint.field, detail: st };
  }
  const val = entry.v ?? entry.value;
  if (constraint.op === 'equals_any') {
    return constraint.values.includes(val)
      ? { id: constraint.id, status: 'pass', field: constraint.field }
      : { id: constraint.id, status: 'fail', field: constraint.field };
  }
  if (constraint.op === 'includes_any') {
    const arr = Array.isArray(val) ? val : [];
    const matched = arr.filter(x => constraint.values.includes(x));
    if (matched.length > 0) {
      return { id: constraint.id, status: 'pass', field: constraint.field, matched };
    }
    const facets = entry.f || entry.facets;
    const unres = facets && Array.isArray(facets.unresolved) ? facets.unresolved : [];
    const matchedUnresolved = unres.filter(x => constraint.values.includes(x));
    if (matchedUnresolved.length > 0) {
      return {
        id: constraint.id,
        status: 'unknown',
        unknown_reason: 'unresolved_member',
        field: constraint.field,
        unresolved_matched: matchedUnresolved,
      };
    }
    return { id: constraint.id, status: 'fail', field: constraint.field };
  }
  return { id: constraint.id, status: 'unknown', field: constraint.field };
}

/**
 * Evaluate a list of active constraints against a record.
 * Overall bucket:
 *   - 'fail' if any active constraint fails
 *   - 'unknown' if none fail and at least one is unknown
 *   - 'pass' if all active constraints pass (or none selected)
 */
export function evaluateConstraints(record, activeConstraints) {
  const passed = [];
  const unknown = [];
  const failed = [];
  for (const c of activeConstraints) {
    const res = evaluateSingleConstraint(record, c);
    if (res.status === 'pass') passed.push({ constraint: c, ...res });
    else if (res.status === 'unknown') unknown.push({ constraint: c, ...res });
    else failed.push({ constraint: c, ...res });
  }
  const overall = failed.length > 0 ? 'fail' : (unknown.length > 0 ? 'unknown' : 'pass');
  return { overall, passed, unknown, failed };
}

/**
 * Nearest structural neighbours for one target config (sorted by d_obs ascending, then code).
 */
export function nearestNeighbours(targetCode, records, schema, gateCost = DEFAULT_GATE_COST, limit = 5, rawWeights = null) {
  const target = records.find(r => r.code === targetCode);
  if (!target) return [];
  const rows = [];
  for (const other of records) {
    if (other.code === targetCode) continue;
    const cmp = comparePairWeighted(target.fields, other.fields, schema, rawWeights, gateCost);
    rows.push({
      code: other.code,
      id: other.id,
      product: other.product,
      closed: other.closed,
      d_obs: cmp.d_obs,
      coverage: cmp.coverage,
      bounds: cmp.bounds,
    });
  }
  rows.sort((a, b) => {
    const da = a.d_obs ?? 99;
    const db = b.d_obs ?? 99;
    if (Math.abs(da - db) > 1e-12) return da - db;
    return a.code.localeCompare(b.code);
  });
  return limit > 0 ? rows.slice(0, limit) : rows;
}

/** Keep only whitelisted constraint IDs, de-duplicated and in canonical order. */
function cleanConstraintIds(ids) {
  const wanted = new Set(ids || []);
  return SCENARIO_CONSTRAINTS.map(c => c.id).filter(id => wanted.has(id));
}

/** Complete A..I weight map; missing or out-of-range ([0, 5]) values fall back to 1. */
function cleanGroupWeights(raw) {
  const out = {};
  for (const gid of WEIGHT_GROUP_IDS) {
    const v = raw && Object.hasOwn(raw, gid) ? raw[gid] : 1;
    out[gid] = typeof v === 'number' && v >= 0 && v <= MAX_GROUP_WEIGHT ? v : 1;
  }
  return out;
}

function parseWeightParam(text) {
  const raw = {};
  for (const item of text.split(',')) {
    const m = item.trim().match(/^([A-I]):(\d+(?:\.\d+)?)$/i);
    if (m) raw[m[1].toUpperCase()] = Number(m[2]);
  }
  return cleanGroupWeights(raw);
}

/**
 * Parse URL hash for explorer routing:
 *   #matrix&group=F
 *   #compare=A01,A02&gate=0.75
 *   #scenario&preset=safe_repo&ref=A01
 *   #scenario&preset=custom&constraints=hard_isolation,mcp_ext&w=A:1,B:3,...,I:1
 * `constraints` and `weights` are only present on the result when preset is 'custom'.
 * A parameter whose value is not valid percent-encoding is ignored; this never throws.
 */
export function parseRouteHash(hash) {
  const raw = String(hash || '').replace(/^#/, '').trim();
  const out = { view: 'matrix', a: null, b: null, gate: DEFAULT_GATE_COST, group: 'ALL', cell: null, preset: null, ref: null };
  if (!raw) return out;
  let constraintsParam = '';
  let weightsParam = '';
  const parts = raw.split('&');
  for (let i = 0; i < parts.length; i++) {
    const part = parts[i];
    if (!part) continue;
    const eq = part.indexOf('=');
    const k = eq === -1 ? part : part.slice(0, eq);
    let v = '';
    if (eq !== -1) {
      try {
        v = decodeURIComponent(part.slice(eq + 1));
      } catch {
        continue;
      }
    }
    if (i === 0 && (k === 'matrix' || k === 'compare' || k === 'scenario')) {
      out.view = k;
      if (k === 'compare' && v) {
        const pair = v.split(',').map(s => s.trim().toUpperCase()).filter(Boolean);
        if (pair[0]) out.a = pair[0];
        if (pair[1]) out.b = pair[1];
      }
      continue;
    }
    if (k === 'compare' && v) {
      out.view = 'compare';
      const pair = v.split(',').map(s => s.trim().toUpperCase()).filter(Boolean);
      if (pair[0]) out.a = pair[0];
      if (pair[1]) out.b = pair[1];
    } else if (k === 'gate') {
      const g = Number(v);
      if (ALLOWED_GATE_COSTS.includes(g)) out.gate = g;
    } else if (k === 'group' && v) {
      out.group = v.toUpperCase();
    } else if (k === 'cell' && v) {
      out.cell = v;
    } else if (k === 'preset' && v) {
      out.preset = v;
    } else if (k === 'ref' && v) {
      out.ref = v.toUpperCase();
    } else if (k === 'constraints') {
      constraintsParam = v;
    } else if (k === 'w') {
      weightsParam = v;
    }
  }
  if (out.preset === 'custom') {
    out.constraints = cleanConstraintIds(constraintsParam.split(',').map(s => s.trim()));
    out.weights = parseWeightParam(weightsParam);
  }
  return out;
}

export function formatRouteHash(state) {
  if (state.view === 'compare') {
    const pair = [state.a, state.b].filter(Boolean).join(',');
    const params = [`compare=${pair}`];
    if (state.gate && state.gate !== DEFAULT_GATE_COST) params.push(`gate=${state.gate}`);
    return `#${params.join('&')}`;
  }
  if (state.view === 'scenario') {
    const params = ['scenario'];
    if (state.preset && state.preset !== 'equal') params.push(`preset=${encodeURIComponent(state.preset)}`);
    if (state.preset === 'custom') {
      const ids = cleanConstraintIds(state.constraints);
      if (ids.length) params.push(`constraints=${ids.join(',')}`);
      if (state.weights) {
        const weights = cleanGroupWeights(state.weights);
        params.push(`w=${WEIGHT_GROUP_IDS.map(gid => `${gid}:${weights[gid]}`).join(',')}`);
      }
    }
    if (state.ref) params.push(`ref=${encodeURIComponent(state.ref)}`);
    if (state.gate && state.gate !== DEFAULT_GATE_COST) params.push(`gate=${state.gate}`);
    return `#${params.join('&')}`;
  }
  const params = ['matrix'];
  if (state.group && state.group !== 'ALL') params.push(`group=${encodeURIComponent(state.group)}`);
  if (state.cell) params.push(`cell=${encodeURIComponent(state.cell)}`);
  return `#${params.join('&')}`;
}
