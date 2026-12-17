// MIT. Pure mathematical engine for the offline Harness Quantification Explorer.
// Matches studies/harness-quantification/trial_distance.py exactly (verified by unit tests to < 1e-9).

export const KNOWN_STATUSES = new Set(['known', 'known_absent']);
export const GATE_FIELD = 'F25';
export const GATE_DEPENDENTS = ['F26', 'F27', 'F28'];
export const DEFAULT_GATE_COST = 0.75;
export const ALLOWED_GATE_COSTS = [0.5, 0.75, 1.0];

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
 * Compute full pairwise comparison matching trial_distance.distance().
 * Works with both compact explorer records ({ s, v }) and full Python records ({ status, value }).
 */
export function comparePair(leftFields, rightFields, schema, gateCost = DEFAULT_GATE_COST) {
  const fieldById = Object.fromEntries(schema.fields.map(f => [f.id, f]));
  const numGroups = schema.groups.length;
  let known = 0.0;
  let contribution = 0.0;
  let knownFieldSlots = 0;
  const totalFieldSlots = schema.fields.length;
  const groups = [];
  const fieldDetails = {};

  for (const g of schema.groups) {
    const gw = 1 / numGroups;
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
      coverage: gk / gw,
      contribution: gc,
      localDiff: gk > 0 ? gc / gk : null,
      knownFields: gKnownCount,
      totalFields: g.fields.length,
      gated: gatedMode,
    });
  }

  const dObs = known > 0 ? contribution / known : null;
  const dMin = contribution;
  const dMax = contribution + (1 - known);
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
 * Nearest structural neighbours for one target config (sorted by d_obs ascending, then code).
 */
export function nearestNeighbours(targetCode, records, schema, gateCost = DEFAULT_GATE_COST, limit = 5) {
  const target = records.find(r => r.code === targetCode);
  if (!target) return [];
  const rows = [];
  for (const other of records) {
    if (other.code === targetCode) continue;
    const cmp = comparePair(target.fields, other.fields, schema, gateCost);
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

/**
 * Parse URL hash for explorer routing:
 *   #matrix&group=F&ref=A01
 *   #compare=A01,A02&gate=0.75
 */
export function parseRouteHash(hash) {
  const raw = String(hash || '').replace(/^#/, '').trim();
  const out = { view: 'matrix', a: null, b: null, gate: DEFAULT_GATE_COST, group: 'ALL', cell: null };
  if (!raw) return out;
  const parts = raw.split('&');
  for (let i = 0; i < parts.length; i++) {
    const part = parts[i];
    if (!part) continue;
    const eq = part.indexOf('=');
    const k = eq === -1 ? part : part.slice(0, eq);
    const v = eq === -1 ? '' : decodeURIComponent(part.slice(eq + 1));
    if (i === 0 && (k === 'matrix' || k === 'compare')) {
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
    }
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
  const params = ['matrix'];
  if (state.group && state.group !== 'ALL') params.push(`group=${encodeURIComponent(state.group)}`);
  if (state.cell) params.push(`cell=${encodeURIComponent(state.cell)}`);
  return `#${params.join('&')}`;
}
