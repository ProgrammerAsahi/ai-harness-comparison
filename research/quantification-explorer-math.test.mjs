// MIT. Cross-check quantification-explorer-math.mjs against trial_distance.py on all 1,326 real pairs x 3 gate costs,
// and verify custom group weights, tri-state hard constraints, and route parsing.
import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  ALLOWED_GATE_COSTS,
  SCENARIO_CONSTRAINTS,
  SCENARIO_PRESETS,
  comparePair,
  comparePairWeighted,
  evaluateConstraints,
  evaluateSingleConstraint,
  formatRouteHash,
  nearestNeighbours,
  normalizeGroupWeights,
  parseRouteHash,
} from './quantification-explorer-math.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const study = path.join(root, 'studies/harness-quantification');

test('JS comparePair matches Python trial_distance.py across all 1,326 real pairs and 3 gate costs (< 1e-9)', () => {
  const pyCode = `
import json, sys
from pathlib import Path
sys.path.insert(0, ${JSON.stringify(study)})
import trial_distance as td
res = td.compute(Path(${JSON.stringify(study)}))
fields = {}
for cid, (_, rec) in res["codings"].items():
    ca = list(rec)[0]
    ad_rec = td.load_adjudications(Path(${JSON.stringify(study)}), res["codings"]).get(cid)
    fields[cid] = td.adjudicated(rec[ca]["fields"], ad_rec)
pairs = []
for row in res["pairs"]:
    entry = {"a": row["a"], "b": row["b"], "g": {}}
    for g in td.GATE_COSTS:
        entry["g"][f"{g:g}"] = row["adjudicated", g]
    pairs.append(entry)
print(json.dumps({"fields": fields, "pairs": pairs}, ensure_ascii=False))
`;
  const raw = execFileSync('python3', ['-c', pyCode], { maxBuffer: 64 * 1024 * 1024, encoding: 'utf8' });
  const data = JSON.parse(raw);
  const schema = JSON.parse(fs.readFileSync(path.join(study, 'data/schema/fields.json'), 'utf8'));

  assert.equal(data.pairs.length, 1326, 'Expected 52*51/2 = 1326 real pairs');

  let checked = 0;
  for (const row of data.pairs) {
    const left = data.fields[row.a];
    const right = data.fields[row.b];
    for (const g of ALLOWED_GATE_COSTS) {
      const py = row.g[String(g)];
      const js = comparePair(left, right, schema, g);
      assert.ok(Math.abs(js.d_obs - py.d_obs) < 1e-9, `d_obs mismatch ${row.a} vs ${row.b} g=${g}: js=${js.d_obs} py=${py.d_obs}`);
      assert.ok(Math.abs(js.coverage - py.coverage) < 1e-9, `coverage mismatch ${row.a} vs ${row.b} g=${g}`);
      assert.ok(Math.abs(js.bounds[0] - py.bounds[0]) < 1e-9, `d_min mismatch ${row.a} vs ${row.b} g=${g}`);
      assert.ok(Math.abs(js.bounds[1] - py.bounds[1]) < 1e-9, `d_max mismatch ${row.a} vs ${row.b} g=${g}`);
      for (const grp of js.groups) {
        const pyGrpCov = py.groups[grp.id];
        assert.ok(Math.abs(Math.round(grp.coverage * 10000) / 10000 - pyGrpCov) < 1e-9, `group ${grp.id} cov mismatch`);
      }
      checked++;
    }
  }
  assert.equal(checked, 1326 * 3);
});

test('comparePairWeighted respects scale invariance, single-group focus, and all-zero guard', () => {
  const schema = JSON.parse(fs.readFileSync(path.join(study, 'data/schema/fields.json'), 'utf8'));
  const makeFields = (f01, f23) => {
    const out = {};
    for (const f of schema.fields) {
      if (f.id === 'F01') out[f.id] = { s: 'known', v: f01 };
      else if (f.id === 'F23') out[f.id] = { s: 'known', v: f23 };
      else if (f.type === 'nominal') out[f.id] = { s: 'known', v: f.vocabulary[0].id };
      else out[f.id] = { s: 'known', v: [f.vocabulary[0].id] };
    }
    return out;
  };
  const a = makeFields('model_loop', ['os_isolation']);
  const b = makeFields('user_stepwise', ['application_check']);

  const eq = comparePair(a, b, schema, 0.75);
  const scaled = comparePairWeighted(a, b, schema, { A: 5, B: 5, C: 5, D: 5, E: 5, F: 5, G: 5, H: 5, I: 5 }, 0.75);
  assert.ok(Math.abs(eq.d_obs - scaled.d_obs) < 1e-12);
  assert.ok(Math.abs(eq.coverage - scaled.coverage) < 1e-12);

  // Focusing 100% on group A (1 of 4 fields differs -> 0.25)
  const onlyA = comparePairWeighted(a, b, schema, { A: 3, B: 0, C: 0, D: 0, E: 0, F: 0, G: 0, H: 0, I: 0 }, 0.75);
  assert.ok(Math.abs(onlyA.d_obs - 0.25) < 1e-12);
  assert.ok(Math.abs(onlyA.coverage - 1.0) < 1e-12);

  // All-zero weights guard
  const zero = comparePairWeighted(a, b, schema, { A: 0, B: 0, C: 0, D: 0, E: 0, F: 0, G: 0, H: 0, I: 0 }, 0.75);
  assert.equal(zero.d_obs, null);
  assert.equal(zero.coverage, 0);
  assert.deepEqual(zero.bounds, [0, 1]);
  assert.equal(normalizeGroupWeights(schema.groups, { A: 0, B: -2 }), null);
});

test('evaluateConstraints enforces strict tri-state semantics (pass / unknown / fail)', () => {
  const cOpen = SCENARIO_CONSTRAINTS.find(c => c.id === 'open_source');
  const cIso = SCENARIO_CONSTRAINTS.find(c => c.id === 'hard_isolation');
  const cAudit = SCENARIO_CONSTRAINTS.find(c => c.id === 'audit_approval');

  const recPass = {
    closed: false,
    fields: {
      F23: { s: 'known', v: ['application_check', 'os_isolation'] },
      F24: { s: 'known', v: ['approval', 'result'] },
    },
  };
  assert.equal(evaluateConstraints(recPass, [cOpen, cIso, cAudit]).overall, 'pass');

  // Unknown is NEVER treated as pass and NEVER silently treated as fail
  const recUnk = {
    closed: false,
    fields: {
      F23: { s: 'known', v: ['os_isolation'] },
      F24: { s: 'unknown', ur: 'closed_source' },
    },
  };
  const unkRes = evaluateConstraints(recUnk, [cOpen, cIso, cAudit]);
  assert.equal(unkRes.overall, 'unknown');
  assert.equal(unkRes.unknown.length, 1);
  assert.equal(unkRes.unknown[0].unknown_reason, 'closed_source');

  // Fail dominates unknown
  const recFailAndUnk = {
    closed: true,
    fields: {
      F23: { s: 'unknown', ur: 'closed_source' },
      F24: { s: 'unknown', ur: 'not_found' },
    },
  };
  const failRes = evaluateConstraints(recFailAndUnk, [cOpen, cIso, cAudit]);
  assert.equal(failRes.overall, 'fail');
  assert.equal(failRes.failed.length, 1);
  assert.equal(failRes.unknown.length, 2);

  // Every preset references only valid constraint IDs and 9 valid groups
  const cIds = new Set(SCENARIO_CONSTRAINTS.map(c => c.id));
  for (const p of SCENARIO_PRESETS) {
    for (const cid of p.constraints) assert.ok(cIds.has(cid), `Unknown preset constraint: ${cid}`);
    for (const gid of ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I']) {
      assert.ok(typeof p.weights[gid] === 'number' && p.weights[gid] >= 0);
    }
  }
});

test('nearestNeighbours returns deterministic ordered top-5 neighbours', () => {
  const schema = JSON.parse(fs.readFileSync(path.join(study, 'data/schema/fields.json'), 'utf8'));
  const makeRec = (code, f01) => {
    const fields = {};
    for (const f of schema.fields) {
      fields[f.id] = f.type === 'nominal'
        ? { s: 'known', v: f.id === 'F01' ? f01 : f.vocabulary[0].id }
        : { s: 'known', v: [f.vocabulary[0].id] };
    }
    return { code, id: `${code}__demo`, product: code, closed: false, fields };
  };
  const recs = [makeRec('A01', 'model_loop'), makeRec('A02', 'model_loop'), makeRec('A03', 'user_stepwise')];
  const nb = nearestNeighbours('A01', recs, schema, 0.75, 5);
  assert.equal(nb.length, 2);
  assert.equal(nb[0].code, 'A02');
  assert.equal(nb[0].d_obs, 0);
  assert.equal(nb[1].code, 'A03');
  assert.ok(nb[1].d_obs > 0);
});

test('route hash parser and formatter round-trip matrix, compare, and scenario states', () => {
  assert.deepEqual(parseRouteHash('#compare=a01,a02&gate=1'), {
    view: 'compare', a: 'A01', b: 'A02', gate: 1, group: 'ALL', cell: null, preset: null, ref: null,
  });
  assert.equal(formatRouteHash({ view: 'compare', a: 'A01', b: 'A02', gate: 0.75 }), '#compare=A01,A02');
  assert.equal(formatRouteHash({ view: 'compare', a: 'A01', b: 'A02', gate: 0.5 }), '#compare=A01,A02&gate=0.5');
  assert.deepEqual(parseRouteHash('#matrix&group=f&cell=A01.F21'), {
    view: 'matrix', a: null, b: null, gate: 0.75, group: 'F', cell: 'A01.F21', preset: null, ref: null,
  });
  assert.equal(formatRouteHash({ view: 'matrix', group: 'F', cell: 'A01.F21' }), '#matrix&group=F&cell=A01.F21');
  assert.deepEqual(parseRouteHash('#scenario&preset=safe_repo&ref=a01&gate=0.5'), {
    view: 'scenario', a: null, b: null, gate: 0.5, group: 'ALL', cell: null, preset: 'safe_repo', ref: 'A01',
  });
  assert.equal(formatRouteHash({ view: 'scenario', preset: 'safe_repo', ref: 'A01', gate: 0.5 }), '#scenario&preset=safe_repo&ref=A01&gate=0.5');
  assert.equal(formatRouteHash({ view: 'scenario', preset: 'equal', ref: null, gate: 0.75 }), '#scenario');
});

test('custom scenario hash round-trips constraints/weights and tolerates malformed encodings', () => {
  const weights = { A: 1, B: 3, C: 0, D: 2, E: 5, F: 1, G: 4, H: 1, I: 2 };
  const h = formatRouteHash({
    view: 'scenario',
    preset: 'custom',
    constraints: ['hard_isolation', 'mcp_ext', 'not_a_real_constraint'],
    weights,
    ref: 'A01',
    gate: 1,
  });
  assert.equal(h, '#scenario&preset=custom&constraints=hard_isolation,mcp_ext&w=A:1,B:3,C:0,D:2,E:5,F:1,G:4,H:1,I:2&ref=A01&gate=1');
  const parsed = parseRouteHash(h);
  assert.equal(parsed.view, 'scenario');
  assert.equal(parsed.preset, 'custom');
  assert.deepEqual(parsed.constraints, ['hard_isolation', 'mcp_ext']);
  assert.deepEqual(parsed.weights, weights);
  assert.equal(parsed.ref, 'A01');
  assert.equal(parsed.gate, 1);

  // Malformed percent encoding never throws; out-of-range weights fall back to 1
  assert.doesNotThrow(() => parseRouteHash('#matrix&group=%'));
  assert.equal(parseRouteHash('#matrix&group=%').group, 'ALL');
  const clamped = parseRouteHash('#scenario&preset=custom&constraints=bad_id&w=A:99,B:-1,C:2');
  assert.deepEqual(clamped.constraints, []);
  assert.equal(clamped.weights.A, 1);
  assert.equal(clamped.weights.B, 1);
  assert.equal(clamped.weights.C, 2);
});

test('includes_any hard constraint treats unresolved set members as unknown rather than fail', () => {
  const recUnresolved = {
    code: 'B05',
    closed: true,
    fields: {
      F20: { s: 'known', v: ['git_diff_only'], f: { unresolved: ['workspace_snapshot'] } },
    },
  };
  const recAbsent = {
    code: 'A09',
    closed: false,
    fields: {
      F20: { s: 'known', v: ['git_diff_only'] },
    },
  };
  const constraint = { id: 'snapshot', field: 'F20', op: 'includes_any', values: ['workspace_snapshot'] };
  const resUnres = evaluateSingleConstraint(recUnresolved, constraint);
  assert.equal(resUnres.status, 'unknown');
  assert.equal(resUnres.unknown_reason, 'unresolved_member');
  assert.deepEqual(resUnres.unresolved_matched, ['workspace_snapshot']);

  const resAbsent = evaluateSingleConstraint(recAbsent, constraint);
  assert.equal(resAbsent.status, 'fail');

  const ev = evaluateConstraints(recUnresolved, [constraint]);
  assert.equal(ev.overall, 'unknown');
  assert.equal(ev.failed.length, 0);
  assert.equal(ev.unknown.length, 1);
});

test('preset tri-state buckets on real 52-config core data are complete and deterministic', () => {
  const coreText = fs.readFileSync(path.join(study, 'explorer-core.js'), 'utf8');
  const payload = JSON.parse(coreText.replace(/^window\.__QUANT_CORE__=/, '').replace(/;\s*$/, ''));
  assert.equal(payload.records.length, 52);
  const cMap = new Map(SCENARIO_CONSTRAINTS.map(c => [c.id, c]));
  for (const presetId of ['safe_repo', 'multi_agent_orch', 'unattended_bg']) {
    const preset = SCENARIO_PRESETS.find(p => p.id === presetId);
    assert.ok(preset, `missing preset ${presetId}`);
    const cs = preset.constraints.map(id => cMap.get(id));
    const buckets = { pass: [], unknown: [], fail: [] };
    for (const r of payload.records) {
      const ev = evaluateConstraints(r, cs);
      buckets[ev.overall].push(r.code);
    }
    assert.equal(buckets.pass.length + buckets.unknown.length + buckets.fail.length, 52, presetId);
    assert.ok(buckets.pass.length > 0, `${presetId} should have passing configs`);
    assert.ok(buckets.fail.length > 0, `${presetId} should have failing configs`);
    // Deterministic second pass yields identical bucket membership
    const buckets2 = { pass: [], unknown: [], fail: [] };
    for (const r of payload.records) buckets2[evaluateConstraints(r, cs).overall].push(r.code);
    assert.deepEqual(buckets2, buckets, presetId);
  }
});

test('fields-0.12 candidate schema edit_contract and hard_stop in_distance=false stay outside baseline distance', () => {
  const s012 = JSON.parse(fs.readFileSync(path.join(study, 'data/schema/fields-0.12.json'), 'utf8'));
  assert.equal(s012.schema_version, 'fields-0.12');
  const f10 = s012.fields.find(f => f.id === 'F10');
  const f12 = s012.fields.find(f => f.id === 'F12');
  const editContract = f10.facets.find(fc => fc.id === 'edit_contract');
  const hardStop = f12.facets.find(fc => fc.id === 'hard_stop');
  assert.ok(editContract, 'F10.edit_contract missing in fields-0.12.json');
  assert.equal(editContract.required, true);
  assert.equal(editContract.known_only, true);
  assert.equal(editContract.in_distance, false);
  assert.deepEqual(editContract.exclusive_values, ['shell_only']);
  assert.equal(hardStop.in_distance, false);

  const makeRec = (code, f01Val, editVal, hardVal) => {
    const fields = {};
    for (const f of s012.fields) {
      fields[f.id] = f.type === 'nominal'
        ? { s: 'known', v: f.id === 'F01' ? f01Val : f.vocabulary[0].id }
        : { s: 'known', v: [f.vocabulary[0].id] };
    }
    fields.F10.f = { edit_contract: editVal };
    fields.F12.f = { hard_stop: hardVal };
    return { code, id: `${code}__demo`, product: code, closed: false, fields };
  };
  const aSame = makeRec('Z01', 'model_loop', ['search_replace_or_patch'], ['call_count']);
  const bSame = makeRec('Z02', 'user_stepwise', ['search_replace_or_patch'], ['call_count']);
  const bDiffFacets = makeRec('Z03', 'user_stepwise', ['shell_only'], []);
  const resSame = comparePair(aSame.fields, bSame.fields, s012, 0.75);
  const resDiff = comparePair(aSame.fields, bDiffFacets.fields, s012, 0.75);
  assert.ok(resSame.d_obs > 0, 'main-field difference must produce non-zero distance');
  assert.equal(resDiff.d_obs, resSame.d_obs);
  assert.equal(resDiff.coverage, resSame.coverage);
  assert.deepEqual(resDiff.bounds, resSame.bounds);
  assert.ok(Math.abs(resSame.coverage - 1) < 1e-12);
});
