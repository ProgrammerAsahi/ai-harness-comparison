// MIT. Cross-check quantification-explorer-math.mjs against trial_distance.py on all 1,326 real pairs x 3 gate costs.
import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  ALLOWED_GATE_COSTS,
  comparePair,
  formatRouteHash,
  nearestNeighbours,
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

test('route hash parser and formatter round-trip matrix and compare states', () => {
  assert.deepEqual(parseRouteHash('#compare=a01,a02&gate=1'), {
    view: 'compare', a: 'A01', b: 'A02', gate: 1, group: 'ALL', cell: null,
  });
  assert.equal(formatRouteHash({ view: 'compare', a: 'A01', b: 'A02', gate: 0.75 }), '#compare=A01,A02');
  assert.equal(formatRouteHash({ view: 'compare', a: 'A01', b: 'A02', gate: 0.5 }), '#compare=A01,A02&gate=0.5');
  assert.deepEqual(parseRouteHash('#matrix&group=f&cell=A01:F21'), {
    view: 'matrix', a: null, b: null, gate: 0.75, group: 'F', cell: 'A01:F21',
  });
  assert.equal(formatRouteHash({ view: 'matrix', group: 'F', cell: 'A01:F21' }), '#matrix&group=F&cell=A01%3AF21');
});
