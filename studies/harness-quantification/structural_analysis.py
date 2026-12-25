#!/usr/bin/env python3
"""MIT. Empirical structural lineage, clustering, and 4-perturbation robustness analysis on adjudication-2 (52 configs).

Implements methodology report §9.6 (four perturbation families) and §10.1-§10.4
(interpretable structural families, lineage vs convergence, cluster validation), plus
coding-dispute resampling, a quarter-weight gate scenario and closed-source missingness controls,
using pure Python standard library (zero external numeric packages).

Usage:
  python3 studies/harness-quantification/structural_analysis.py --json
  python3 studies/harness-quantification/structural_analysis.py
"""
import argparse
import json
import math
import random
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import compare_codings as cc  # noqa: E402
import published_dataset as pd  # noqa: E402
import trial_distance as td  # noqa: E402
import validate_data as vd  # noqa: E402

KNOWN = td.KNOWN
GATE = td.GATE
DEPENDENTS = td.DEPENDENTS
DEFAULT_GATE = 0.75
F25_QUARTER_GATE = "f25_quarter_gate"
GATE_MODES = (None, F25_QUARTER_GATE)
PUBLISHED_RELEASE_ID = "adjudication-2-0.11"
DISPUTE_ROUND = "recode-2"
DISPUTE_CODERS = ("gpt", "gemini")
DISPUTE_OUTCOMES = ("value_differs", "status_differs")
ROBUSTNESS_K = 4
RELATED_MAP = {(a, b): why for a, b, why in td.RELATED}
RELATED_MAP.update({(b, a): why for a, b, why in td.RELATED})


def _load_release(root, manifest_path, root_dir, path_overrides):
    root_dir = root if root_dir is None else root_dir
    if manifest_path is None:
        manifest_path = pd.manifest_path_for(HERE if root_dir is None else root_dir, release_id=PUBLISHED_RELEASE_ID)
    release = pd.load_published_release(manifest_path, root_dir=root_dir, path_overrides=path_overrides)
    if release["manifest"]["release_id"] != PUBLISHED_RELEASE_ID:
        raise ValueError(f"analysis requires the frozen release {PUBLISHED_RELEASE_ID}")
    return release


def _analysis_records(release):
    records = []
    for cid, record in release["merged_records"].items():
        code = record["short_code"]
        cfg = record["config"]
        fields = {}
        for fid, entry in record["fields"].items():
            fields[fid] = {"status": entry["status"], "value": entry["value"]}
            if entry["facets"] is not None:
                fields[fid]["facets"] = entry["facets"]
        records.append({
            "id": cid,
            "code": code,
            "cat": code[0],
            "product": record["product_name"],
            "closed": vd.is_closed_config(cfg),
            "closed_core": vd.is_closed_core_config(cfg),
            "known_count": sum(1 for v in fields.values() if v["status"] in KNOWN),
            "fields": fields,
        })
    return records


def load_adjudicated_dataset(root: Path | None = None, *, manifest_path=None, root_dir=None, path_overrides=None):
    """Load the frozen 52-config schema and merged fields with facets. `root` is the legacy study path."""
    release = _load_release(root, manifest_path, root_dir, path_overrides)
    return release["schema"], _analysis_records(release)


def _set_jaccard_diff(a, b):
    sa, sb = set(a or []), set(b or [])
    u = sa | sb
    return 0.0 if not u else 1.0 - len(sa & sb) / len(u)


def field_diff_with_facets(field, x, y, facet_mode=None):
    """Return a scalar difference or None, optionally blending focus facets within the field budget."""
    if x["status"] not in KNOWN or y["status"] not in KNOWN:
        return None
    base = td.field_diff(field, x, y)
    if not facet_mode:
        return base
    fid = field["id"]
    fx = x.get("facets") or {}
    fy = y.get("facets") or {}

    if fid == "F12" and facet_mode in ("f12", "all"):
        hx, hy = fx.get("hard_stop"), fy.get("hard_stop")
        if isinstance(hx, list) and isinstance(hy, list):
            return 0.5 * base + 0.5 * _set_jaccard_diff(hx, hy)
    if fid == "F01" and facet_mode in ("f01", "all"):
        sx, sy = fx.get("secondary_modes"), fy.get("secondary_modes")
        if isinstance(sx, list) and isinstance(sy, list):
            return 0.7 * base + 0.3 * _set_jaccard_diff(sx, sy)
    if fid == "F21" and facet_mode in ("f21", "all"):
        subs = ("default_edit", "default_command", "default_outside_write", "default_network")
        sub_diffs = []
        for sk in subs:
            vx, vy = fx.get(sk), fy.get(sk)
            if vx is not None and vy is not None:
                sub_diffs.append(0.0 if vx == vy else 1.0)
        if sub_diffs:
            return 0.5 * base + 0.5 * (sum(sub_diffs) / len(sub_diffs))
    return base


def pair_distance(left, right, schema, group_weights=None, gate_cost=DEFAULT_GATE, facet_mode=None, gate_mode=None):
    """Weighted pairwise Gower-family distance matching trial_distance.distance() when equal-weighted.

    gate_mode=F25_QUARTER_GATE replaces the gate-cost rule: F25 always carries one field share (1/4) of
    group G with an ordinary 0/1 difference, and F26-F28 count only when both sides have the capability.
    Otherwise their 3/4 share is not applicable: it leaves the denominator of d_obs, coverage and bounds
    instead of counting as unknown. gate_cost is unused in that mode. An unknown F25 still leaves the
    whole group unknown."""
    if gate_mode not in GATE_MODES:
        raise ValueError(f"Unknown gate_mode {gate_mode!r}")
    fmap = {f["id"]: f for f in schema["fields"]}
    groups = schema["groups"]
    if group_weights is None:
        gw_map = {g["id"]: 1.0 / len(groups) for g in groups}
    else:
        total = sum(max(0.0, float(group_weights.get(g["id"], 0.0))) for g in groups)
        if total <= 0:
            return {"d_obs": None, "coverage": 0.0, "bounds": (0.0, 1.0)}
        gw_map = {g["id"]: max(0.0, float(group_weights.get(g["id"], 0.0))) / total for g in groups}

    known = 0.0
    contrib = 0.0
    applicable = 1.0
    for g in groups:
        gw = gw_map[g["id"]]
        if gw == 0.0:
            continue
        fw = gw / len(g["fields"])
        gk = 0.0
        gc = 0.0
        if GATE in g["fields"]:
            gx, gy = left[GATE], right[GATE]
            if gx["status"] in KNOWN and gy["status"] in KNOWN:
                px, py = gx["value"] == "present", gy["value"] == "present"
                if gate_mode == F25_QUARTER_GATE and not (px and py):
                    gk, gc = fw, fw * float(px != py)
                    applicable -= gw - fw
                elif px != py:
                    gk, gc = gw, gw * gate_cost
                elif not px:
                    gk, gc = gw, 0.0
                else:
                    gk = fw
                    for fid in DEPENDENTS:
                        d = field_diff_with_facets(fmap[fid], left[fid], right[fid], facet_mode)
                        if d is not None:
                            gk += fw
                            gc += fw * d
        else:
            for fid in g["fields"]:
                d = field_diff_with_facets(fmap[fid], left[fid], right[fid], facet_mode)
                if d is not None:
                    gk += fw
                    gc += fw * d
        known += gk
        contrib += gc

    d_obs = contrib / known if known > 0 else None
    if applicable != 1.0:
        known, contrib = known / applicable, contrib / applicable
    known = min(1.0, known)
    return {"d_obs": d_obs, "coverage": known, "bounds": (contrib, min(1.0, contrib + (1.0 - known)))}


def build_distance_matrix(records, schema, group_weights=None, gate_cost=DEFAULT_GATE, facet_mode=None,
                          gate_mode=None):
    """Compute full symmetric N x N distance, coverage, and bounds tables."""
    n = len(records)
    dist = [[0.0] * n for _ in range(n)]
    cov = [[1.0] * n for _ in range(n)]
    bmin = [[0.0] * n for _ in range(n)]
    bmax = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            r = pair_distance(records[i]["fields"], records[j]["fields"], schema, group_weights, gate_cost, facet_mode,
                              gate_mode)
            d = r["d_obs"] if r["d_obs"] is not None else 1.0
            dist[i][j] = dist[j][i] = d
            cov[i][j] = cov[j][i] = r["coverage"]
            bmin[i][j] = bmin[j][i] = r["bounds"][0]
            bmax[i][j] = bmax[j][i] = r["bounds"][1]
    return dist, cov, bmin, bmax


def upper_triangle(mat):
    n = len(mat)
    return [mat[i][j] for i in range(n) for j in range(i + 1, n)]


def pearson(xs, ys):
    n = len(xs)
    if n < 2:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    return num / (dx * dy) if dx > 0 and dy > 0 else None


def upgma_clustering(dist):
    """Deterministic UPGMA (average linkage) hierarchical clustering returning merge history & cophenetic matrix."""
    n = len(dist)
    clusters = {i: [i] for i in range(n)}
    coph = [[0.0] * n for _ in range(n)]
    merges = []
    next_id = n

    while len(clusters) > 1:
        ids = sorted(clusters.keys())
        best_pair = None
        best_d = float("inf")
        for idx_a in range(len(ids)):
            ca = ids[idx_a]
            ma = clusters[ca]
            for idx_b in range(idx_a + 1, len(ids)):
                cb = ids[idx_b]
                mb = clusters[cb]
                avg_d = sum(dist[i][j] for i in ma for j in mb) / (len(ma) * len(mb))
                if avg_d < best_d - 1e-12:
                    best_d = avg_d
                    best_pair = (ca, cb)
        ca, cb = best_pair
        ma, mb = clusters.pop(ca), clusters.pop(cb)
        for i in ma:
            for j in mb:
                coph[i][j] = coph[j][i] = best_d
        merged = sorted(ma + mb)
        clusters[next_id] = merged
        merges.append({"id": next_id, "left": ca, "right": cb, "height": best_d, "members": merged})
        next_id += 1

    return merges, coph


def cut_upgma(n, merges, k):
    """Cut UPGMA merge sequence into exactly k clusters (sorted deterministically by smallest member index)."""
    if k < 1 or k > n:
        raise ValueError(f"Invalid k={k} for n={n}")
    clusters = {i: [i] for i in range(n)}
    steps = n - k
    for step in range(steps):
        m = merges[step]
        clusters.pop(m["left"])
        clusters.pop(m["right"])
        clusters[m["id"]] = m["members"]
    groups = sorted(clusters.values(), key=lambda grp: grp[0])
    labels = [0] * n
    for cid, grp in enumerate(groups):
        for idx in grp:
            labels[idx] = cid
    return labels, groups


def silhouette_score(dist, labels):
    """Mean silhouette width across all points (singleton clusters contribute 0.0)."""
    n = len(dist)
    by_c = defaultdict(list)
    for i, c in enumerate(labels):
        by_c[c].append(i)
    if len(by_c) < 2:
        return 0.0
    scores = []
    for i in range(n):
        ci = labels[i]
        same = [j for j in by_c[ci] if j != i]
        if not same:
            scores.append(0.0)
            continue
        a_i = sum(dist[i][j] for j in same) / len(same)
        b_i = min(
            sum(dist[i][j] for j in members) / len(members)
            for c, members in by_c.items()
            if c != ci
        )
        denom = max(a_i, b_i)
        scores.append((b_i - a_i) / denom if denom > 0 else 0.0)
    return sum(scores) / n


def adjusted_rand_index(labels_a, labels_b):
    """Exact Hubert-Arabie Adjusted Rand Index between two partitions of length N."""
    n = len(labels_a)
    if n < 2:
        return 1.0
    comb2 = lambda m: m * (m - 1) / 2.0
    nij = Counter(zip(labels_a, labels_b))
    ai = Counter(labels_a)
    bj = Counter(labels_b)
    sum_nij = sum(comb2(v) for v in nij.values())
    sum_ai = sum(comb2(v) for v in ai.values())
    sum_bj = sum(comb2(v) for v in bj.values())
    total = comb2(n)
    expected = (sum_ai * sum_bj) / total if total > 0 else 0.0
    max_idx = 0.5 * (sum_ai + sum_bj)
    denom = max_idx - expected
    return (sum_nij - expected) / denom if abs(denom) > 1e-12 else 0.0


def top_k_neighbours(dist, k=3):
    """Return list of top-k neighbour indices for each item i."""
    n = len(dist)
    out = []
    for i in range(n):
        ranked = sorted((j for j in range(n) if j != i), key=lambda j: (round(dist[i][j], 12), j))
        out.append(ranked[:k])
    return out


def cluster_signature(group_indices, all_records, schema, top_n=5):
    """Find defining mechanism tokens enriched inside a cluster vs outside it."""
    in_set = set(group_indices)
    out_indices = [i for i in range(len(all_records)) if i not in in_set]
    if not out_indices:
        return []
    fmap = {f["id"]: f for f in schema["fields"]}
    scored = []
    for fid, f in fmap.items():
        # Collect candidate feature predicates (fid=token)
        tokens = set()
        for idx in group_indices:
            e = all_records[idx]["fields"][fid]
            if e["status"] == "known":
                if isinstance(e["value"], list):
                    tokens.update(e["value"])
                elif e["value"] is not None:
                    tokens.add(e["value"])
            elif e["status"] == "known_absent":
                tokens.add("__absent__")
        for tok in tokens:
            in_known = in_hit = out_known = out_hit = 0
            for idx in group_indices:
                e = all_records[idx]["fields"][fid]
                if e["status"] not in KNOWN:
                    continue
                in_known += 1
                hit = (e["status"] == "known_absent") if tok == "__absent__" else (
                    e["status"] == "known" and (tok in e["value"] if isinstance(e["value"], list) else e["value"] == tok)
                )
                if hit:
                    in_hit += 1
            for idx in out_indices:
                e = all_records[idx]["fields"][fid]
                if e["status"] not in KNOWN:
                    continue
                out_known += 1
                hit = (e["status"] == "known_absent") if tok == "__absent__" else (
                    e["status"] == "known" and (tok in e["value"] if isinstance(e["value"], list) else e["value"] == tok)
                )
                if hit:
                    out_hit += 1
            if in_known == 0 or out_known == 0:
                continue
            p_in = in_hit / in_known
            p_out = out_hit / out_known
            lift = p_in - p_out
            if p_in >= 0.6 and lift >= 0.30:
                vmap = {v["id"]: v["label"] for v in f.get("vocabulary", [])}
                tok_label = "已知不存在" if tok == "__absent__" else vmap.get(tok, tok)
                scored.append({
                    "field": fid,
                    "token": tok,
                    "label": f"{fid}={tok_label}",
                    "in_rate": round(p_in, 3),
                    "out_rate": round(p_out, 3),
                    "lift": round(lift, 3),
                })
    scored.sort(key=lambda x: (-x["lift"], -x["in_rate"], x["field"], x["token"]))
    return scored[:top_n]


class FieldCodeKernel:
    """Repeated default-weight distance matrices over records whose entries are swapped between draws.

    Every distinct (field, value) becomes a small integer code and each per-field difference is looked up
    instead of recomputed. The arithmetic follows pair_distance() step by step, so the matrices are
    exactly those of build_distance_matrix() with default arguments."""

    UNKNOWN = 0

    def __init__(self, schema):
        self.schema = schema
        self.fields = {f["id"]: f for f in schema["fields"]}
        self.entries = {fid: [None] for fid in self.fields}
        self.index = {fid: {} for fid in self.fields}
        self.tables = {fid: [[None]] for fid in self.fields}
        self.present = set()

    def code(self, fid, entry):
        if entry["status"] not in KNOWN:
            return self.UNKNOWN
        value = entry.get("value")
        key = tuple(sorted(value)) if isinstance(value, list) else value
        if key in self.index[fid]:
            return self.index[fid][key]
        entries, table = self.entries[fid], self.tables[fid]
        new = len(entries)
        self.index[fid][key] = new
        entries.append({"status": entry["status"], "value": value})
        row = [None] + [td.field_diff(self.fields[fid], entries[new], e) for e in entries[1:]]
        for old in range(new):
            table[old].append(row[old])
        table.append(row)
        if fid == GATE and value == "present":
            self.present.add(new)
        return new

    def encode(self, records):
        """field id -> list of codes, one per record."""
        return {fid: [self.code(fid, r["fields"][fid]) for r in records] for fid in self.fields}

    def matrices(self, columns):
        """(distance, coverage) matrices; pairs without any comparable field get distance 1.0."""
        n = len(next(iter(columns.values())))
        gw = 1.0 / len(self.schema["groups"])
        plan = []
        for g in self.schema["groups"]:
            gated = GATE in g["fields"]
            fids = DEPENDENTS if gated else g["fields"]
            plan.append((gated, gw / len(g["fields"]), [(self.tables[f], columns[f]) for f in fids]))
        gate = columns.get(GATE)
        dist = [[0.0] * n for _ in range(n)]
        cov = [[1.0] * n for _ in range(n)]
        for i in range(n):
            rows = [(gated, fw, [(table[col[i]], col) for table, col in cols]) for gated, fw, cols in plan]
            for j in range(i + 1, n):
                known = contrib = 0.0
                for gated, fw, cols in rows:
                    gk = gc = 0.0
                    if gated:
                        if not gate[i] or not gate[j]:
                            continue
                        px, py = gate[i] in self.present, gate[j] in self.present
                        if px != py:
                            known += gw
                            contrib += gw * DEFAULT_GATE
                            continue
                        if not px:
                            known += gw
                            continue
                        gk = fw
                    for row, col in cols:
                        d = row[col[j]]
                        if d is not None:
                            gk += fw
                            gc += fw * d
                    known += gk
                    contrib += gc
                dist[i][j] = dist[j][i] = contrib / known if known > 0 else 1.0
                cov[i][j] = cov[j][i] = min(1.0, known)
        return dist, cov


def quantile(values, q):
    """Lower empirical quantile, the same index rule as the weight Monte Carlo summary."""
    xs = sorted(values)
    return xs[int(q * (len(xs) - 1))] if xs else None


def round4(x):
    return None if x is None else round(x, 4)


def neighbour_agreement(base_top3, other_top3):
    """(share of configs keeping their Top-1 neighbour, mean share of Top-3 neighbours kept)."""
    n = len(base_top3)
    top1 = sum(a[:1] == b[:1] for a, b in zip(base_top3, other_top3)) / n
    top3 = sum(len(set(a) & set(b)) / max(1, len(a)) for a, b in zip(base_top3, other_top3)) / n
    return top1, top3


def partition_labels(dist, k=ROBUSTNESS_K):
    """UPGMA labels cut at k clusters (at n when there are fewer than k points)."""
    n = len(dist)
    return cut_upgma(n, upgma_clustering(dist)[0], min(k, n))[0]


def load_coder_disputes(root, records, schema, round_name=DISPUTE_ROUND, *,
                        manifest_path=None, root_dir=None, path_overrides=None):
    """Find main-field disputes using both raw codings from the verified release."""
    release = _load_release(root, manifest_path, root_dir, path_overrides)
    if round_name != release["manifest"]["round_id"] or schema != release["schema"]:
        raise ValueError("dispute analysis requires the frozen round and codebook")
    return _coder_disputes(release, records)


def _coder_disputes(release, records):
    manifest = release["manifest"]
    ca, cb = manifest["coders"]
    merged = release["merged_records"]
    disputes = []
    for idx, r in enumerate(records):
        if r["id"] not in merged:
            raise RuntimeError(f"{r['id']}: missing {ca}/{cb} coding of {manifest['round_id']}")
        fields = merged[r["id"]]["fields"]
        for f in release["schema"]["fields"]:
            pair = fields[f["id"]]["coders"]
            a, b = pair[ca], pair[cb]
            outcome = cc.compare_entry(f, a, b)["outcome"]
            if outcome in DISPUTE_OUTCOMES:
                disputes.append({"index": idx, "field": f["id"], "outcome": outcome, "a": a, "b": b})
    return disputes


def coding_dispute_resampling(records, schema, disputes, n_draws=200, seed=42, k=ROBUSTNESS_K, *,
                               round_name=DISPUTE_ROUND, coders=DISPUTE_CODERS):
    """Monte Carlo over coding error: every disputed field independently takes coder A's or coder B's raw
    entry with probability 1/2; undisputed fields keep the adjudicated reading. Each draw is compared
    with the adjudicated baseline."""
    if n_draws < 1:
        raise ValueError("n_draws must be >= 1")
    kernel = FieldCodeKernel(schema)
    base_cols = kernel.encode(records)
    options = [(d["index"], d["field"], kernel.code(d["field"], d["a"]), kernel.code(d["field"], d["b"]))
               for d in disputes]
    base, _ = kernel.matrices(base_cols)
    base_vec, base_top3, base_labels = upper_triangle(base), top_k_neighbours(base, 3), partition_labels(base, k)
    rng = random.Random(seed)
    rhos, top1s, top3s, aris = [], [], [], []
    for _ in range(n_draws):
        cols = {fid: list(col) for fid, col in base_cols.items()}
        for idx, fid, a, b in options:
            cols[fid][idx] = a if rng.random() < 0.5 else b
        dist, _ = kernel.matrices(cols)
        rho = td.spearman(base_vec, upper_triangle(dist))
        if rho is not None:
            rhos.append(rho)
        top1, top3 = neighbour_agreement(base_top3, top_k_neighbours(dist, 3))
        top1s.append(top1)
        top3s.append(top3)
        aris.append(adjusted_rand_index(base_labels, partition_labels(dist, k)))
    outcomes = Counter(d["outcome"] for d in disputes)
    return {
        "round": round_name,
        "coders": list(coders),
        "draws": n_draws,
        "seed": seed,
        "disputed_field_count": len(disputes),
        "disputed_by_outcome": {o: outcomes[o] for o in DISPUTE_OUTCOMES},
        "configs_with_disputes": len({d["index"] for d in disputes}),
        "spearman_median": round4(statistics.median(rhos)) if rhos else None,
        "spearman_p05": round4(quantile(rhos, 0.05)),
        "spearman_min": round4(min(rhos, default=None)),
        "mean_top1_retention": round4(statistics.mean(top1s)),
        "mean_top3_retention": round4(statistics.mean(top3s)),
        "cluster_k": k,
        "cluster_ari_median": round4(statistics.median(aris)),
        "cluster_ari_p05": round4(quantile(aris, 0.05)),
        "cluster_ari_min": round4(min(aris)),
    }


def quarter_gate_sensitivity(records, schema, k=ROBUSTNESS_K):
    """Compare the f25_quarter_gate scenario (see pair_distance) with the baseline gate rule."""
    base = build_distance_matrix(records, schema)[0]
    alt = build_distance_matrix(records, schema, gate_mode=F25_QUARTER_GATE)[0]
    top1, top3 = neighbour_agreement(top_k_neighbours(base, 3), top_k_neighbours(alt, 3))
    gates = [r["fields"][GATE]["value"] for r in records if r["fields"][GATE]["status"] in KNOWN]
    comb2 = lambda m: m * (m - 1) // 2
    return {
        "scenario": F25_QUARTER_GATE,
        "pairs_with_dependents_removed": comb2(len(gates)) - comb2(gates.count("present")),
        "spearman_vs_baseline": round4(td.spearman(upper_triangle(base), upper_triangle(alt))),
        "top1_retention": round4(top1),
        "top3_retention": round4(top3),
        "cluster_k": k,
        "cluster_ari": round4(adjusted_rand_index(partition_labels(base, k), partition_labels(alt, k))),
    }


def closed_mask_transplant(records, schema, n_draws=100, seed=42):
    """Does the closed-source missingness pattern alone pull distances down or reshuffle neighbours?

    Each draw gives every open config the unknown-field mask of a random closed config (drawn with
    replacement) on top of its own unknowns, then recomputes distances among the open configs only.
    Returns None without at least two open configs and one closed config."""
    if n_draws < 1:
        raise ValueError("n_draws must be >= 1")
    opened = [r for r in records if not r["closed"]]
    masks = [[f["id"] for f in schema["fields"] if r["fields"][f["id"]]["status"] == "unknown"]
             for r in records if r["closed"]]
    if len(opened) < 2 or not masks:
        return None
    kernel = FieldCodeKernel(schema)
    base_cols = kernel.encode(opened)
    base, base_cov = kernel.matrices(base_cols)
    base_vec, base_top3 = upper_triangle(base), top_k_neighbours(base, 3)
    base_median = statistics.median(base_vec)
    rng = random.Random(seed)
    medians, covs, rhos, top1s, top3s, empty = [], [], [], [], [], 0
    for _ in range(n_draws):
        cols = {fid: list(col) for fid, col in base_cols.items()}
        for i in range(len(opened)):
            for fid in rng.choice(masks):
                cols[fid][i] = kernel.UNKNOWN
        dist, cov = kernel.matrices(cols)
        vec, cov_vec = upper_triangle(dist), upper_triangle(cov)
        medians.append(statistics.median(vec))
        covs.append(statistics.median(cov_vec))
        empty += sum(c == 0 for c in cov_vec)
        rho = td.spearman(base_vec, vec)
        if rho is not None:
            rhos.append(rho)
        top1, top3 = neighbour_agreement(base_top3, top_k_neighbours(dist, 3))
        top1s.append(top1)
        top3s.append(top3)
    sizes = [len(m) for m in masks]
    return {
        "draws": n_draws,
        "seed": seed,
        "open_count": len(opened),
        "closed_mask_count": len(masks),
        "mask_size_median": statistics.median(sizes),
        "mask_size_range": [min(sizes), max(sizes)],
        "d_median_before": round4(base_median),
        "d_median_after": round4(statistics.median(medians)),
        "d_median_after_p05": round4(quantile(medians, 0.05)),
        "d_median_after_p95": round4(quantile(medians, 0.95)),
        "d_median_shift": round4(statistics.median(medians) - base_median),
        "share_draws_median_lower": round4(sum(m < base_median - 1e-12 for m in medians) / n_draws),
        "coverage_median_before": round4(statistics.median(upper_triangle(base_cov))),
        "coverage_median_after": round4(statistics.median(covs)),
        "pairs_without_coverage": empty,
        "spearman_median": round4(statistics.median(rhos)) if rhos else None,
        "spearman_min": round4(min(rhos, default=None)),
        "mean_top1_retention": round4(statistics.mean(top1s)),
        "mean_top3_retention": round4(statistics.mean(top3s)),
    }


def category_visibility_control(records, dist, cov, category="B"):
    """Open-open vs closed-closed pairs inside one product category, so category mix cannot drive the gap."""
    idx = [i for i, r in enumerate(records) if r["cat"] == category]
    kinds = ("open_open", "open_closed", "closed_closed")
    cells = {kind: [] for kind in kinds}
    for pos, i in enumerate(idx):
        for j in idx[pos + 1:]:
            cells[kinds[records[i]["closed"] + records[j]["closed"]]].append((dist[i][j], cov[i][j]))
    closed_count = sum(records[i]["closed"] for i in idx)
    out = {"category": category, "open_count": len(idx) - closed_count, "closed_count": closed_count}
    for kind, rows in cells.items():
        out[kind] = {
            "pairs": len(rows),
            "d_obs_median": round4(statistics.median(d for d, _ in rows)) if rows else None,
            "cov_median": round4(statistics.median(c for _, c in rows)) if rows else None,
            "cov_min": round4(min((c for _, c in rows), default=None)),
        }
    oo, cl = cells["open_open"], cells["closed_closed"]
    out["closed_minus_open_d_median"] = round4(
        statistics.median(d for d, _ in cl) - statistics.median(d for d, _ in oo)) if oo and cl else None
    return out


def run_analysis(root: Path | None = None, mc_draws: int = 1000, seed: int = 20261218,
                 coding_draws: int = 200, mask_draws: int = 100, robustness_seed: int = 42, *,
                 manifest_path=None, root_dir=None, path_overrides=None):
    release = _load_release(root, manifest_path, root_dir, path_overrides)
    manifest = release["manifest"]
    schema, records = release["schema"], _analysis_records(release)
    n = len(records)
    dist, cov, bmin, bmax = build_distance_matrix(records, schema)
    base_vec = upper_triangle(dist)
    base_top3 = top_k_neighbours(dist, 3)
    base_top1 = [r[0] for r in base_top3]

    # 1. Pairwise distribution by visibility cohort
    cohorts = {"all": [], "open_open": [], "open_closed": [], "closed_closed": []}
    all_pairs = []
    for i in range(n):
        for j in range(i + 1, n):
            ci, cj = records[i]["closed"], records[j]["closed"]
            key = "closed_closed" if (ci and cj) else ("open_open" if (not ci and not cj) else "open_closed")
            row = {
                "a": records[i]["code"], "b": records[j]["code"],
                "prod_a": records[i]["product"], "prod_b": records[j]["product"],
                "cat_a": records[i]["cat"], "cat_b": records[j]["cat"],
                "d_obs": dist[i][j], "coverage": cov[i][j],
                "bounds": [bmin[i][j], bmax[i][j]], "width": bmax[i][j] - bmin[i][j],
                "related": RELATED_MAP.get((records[i]["code"], records[j]["code"])),
                "cohort": key,
            }
            all_pairs.append(row)
            cohorts["all"].append(row)
            cohorts[key].append(row)

    def summarize_cohort(rows):
        ds = sorted(r["d_obs"] for r in rows)
        cs = sorted(r["coverage"] for r in rows)
        ws = sorted(r["width"] for r in rows)
        p10 = ds[int(0.10 * (len(ds) - 1))]
        p90 = ds[int(0.90 * (len(ds) - 1))]
        return {
            "pairs": len(rows),
            "d_obs_min": round(ds[0], 4),
            "d_obs_p10": round(p10, 4),
            "d_obs_median": round(statistics.median(ds), 4),
            "d_obs_mean": round(statistics.mean(ds), 4),
            "d_obs_p90": round(p90, 4),
            "d_obs_max": round(ds[-1], 4),
            "cov_median": round(statistics.median(cs), 4),
            "cov_min": round(cs[0], 4),
            "width_median": round(statistics.median(ws), 4),
            "width_max": round(ws[-1], 4),
        }

    cohort_stats = {k: summarize_cohort(v) for k, v in cohorts.items()}

    # Closest lineage vs closest non-lineage vs farthest pairs
    sorted_pairs = sorted(all_pairs, key=lambda r: (r["d_obs"], r["a"], r["b"]))
    lineage_pairs = [r for r in sorted_pairs if r["related"]]
    non_lineage_closest = [r for r in sorted_pairs if not r["related"]][:10]
    farthest_pairs = list(reversed(sorted_pairs[-8:]))

    # Cross-category convergence & same-category divergence
    cross_cat_top1 = []
    for i in range(n):
        j = base_top1[i]
        if records[i]["cat"] != records[j]["cat"]:
            cross_cat_top1.append({
                "code": records[i]["code"], "product": records[i]["product"], "cat": records[i]["cat"],
                "nn_code": records[j]["code"], "nn_product": records[j]["product"], "nn_cat": records[j]["cat"],
                "d_obs": round(dist[i][j], 4), "coverage": round(cov[i][j], 4),
                "related": RELATED_MAP.get((records[i]["code"], records[j]["code"])),
            })
    same_cat_farthest = {}
    for cat in ("A", "B", "C", "D"):
        cat_rows = [r for r in all_pairs if r["cat_a"] == cat and r["cat_b"] == cat]
        if cat_rows:
            cat_rows.sort(key=lambda r: -r["d_obs"])
            same_cat_farthest[cat] = [
                {k: round(r[k], 4) if isinstance(r[k], float) else r[k] for k in ("a", "b", "prod_a", "prod_b", "d_obs", "coverage")}
                for r in cat_rows[:3]
            ]

    # 2. UPGMA Hierarchical Clustering (all 52 + open-only 38)
    merges, coph = upgma_clustering(dist)
    cophenetic_r = pearson(base_vec, upper_triangle(coph))
    cat_labels = ["ABCD".index(r["cat"]) for r in records]
    k_eval = []
    for k in range(2, 9):
        lbls, grps = cut_upgma(n, merges, k)
        k_eval.append({
            "k": k,
            "silhouette": round(silhouette_score(dist, lbls), 4),
            "ari_vs_category": round(adjusted_rand_index(lbls, cat_labels), 4),
            "sizes": [len(g) for g in grps],
        })

    # Choose best silhouette k in 4..7 for detailed architectural family profiling
    best_k = max((row for row in k_eval if 4 <= row["k"] <= 7), key=lambda r: r["silhouette"])["k"]
    best_labels, best_groups = cut_upgma(n, merges, best_k)
    families = []
    for cid, grp in enumerate(best_groups):
        intra = [dist[i][j] for idx_a, i in enumerate(grp) for j in grp[idx_a + 1:]]
        cats = Counter(records[i]["cat"] for i in grp)
        families.append({
            "cluster_id": cid + 1,
            "size": len(grp),
            "categories": dict(sorted(cats.items())),
            "closed_count": sum(1 for i in grp if records[i]["closed"]),
            "intra_d_median": round(statistics.median(intra), 4) if intra else 0.0,
            "members": [f"{records[i]['code']} {records[i]['product']}" for i in grp],
            "codes": [records[i]["code"] for i in grp],
            "signatures": cluster_signature(grp, records, schema, top_n=6),
        })

    # Open-only 38 clustering check
    open_idx = [i for i in range(n) if not records[i]["closed"]]
    open_dist = [[dist[i][j] for j in open_idx] for i in open_idx]
    open_merges, open_coph = upgma_clustering(open_dist)
    open_coph_r = pearson(upper_triangle(open_dist), upper_triangle(open_coph))
    open_lbls_full = [best_labels[i] for i in open_idx]
    open_lbls_sub, _ = cut_upgma(len(open_idx), open_merges, min(best_k, len(open_idx) - 1))
    open_cluster_ari = adjusted_rand_index(open_lbls_full, open_lbls_sub)

    # Second-level sub-clustering inside the dominant super-family (if >= 15 configs)
    largest_grp = max(best_groups, key=len)
    core_subclusters = None
    if len(largest_grp) >= 15:
        sub_recs = [records[i] for i in largest_grp]
        sub_dist = [[dist[i][j] for j in largest_grp] for i in largest_grp]
        sub_merges, sub_coph = upgma_clustering(sub_dist)
        sub_coph_r = pearson(upper_triangle(sub_dist), upper_triangle(sub_coph))
        sub_lbls, sub_grps = cut_upgma(len(largest_grp), sub_merges, 4)
        sub_fams = []
        for scid, sgrp in enumerate(sub_grps, 1):
            scats = Counter(sub_recs[x]["cat"] for x in sgrp)
            sub_fams.append({
                "sub_id": scid,
                "size": len(sgrp),
                "categories": dict(sorted(scats.items())),
                "codes": [sub_recs[x]["code"] for x in sgrp],
                "signatures": cluster_signature(sgrp, sub_recs, schema, top_n=5),
            })
        core_subclusters = {
            "parent_size": len(largest_grp),
            "sub_k": 4,
            "cophenetic_r": round(sub_coph_r, 4),
            "silhouette": round(silhouette_score(sub_dist, sub_lbls), 4),
            "subfamilies": sub_fams,
        }

    # 3. Four Perturbation Families (§9.6)
    # 3a. Random group-weight perturbations (Dirichlet(1,...,1) via Gamma(1,1) = Exp(1))
    rng = random.Random(seed)
    group_ids = [g["id"] for g in schema["groups"]]
    # Precompute per-group (gk, gc) once per pair for fast exact 1,000-draw Monte Carlo!
    fmap = {f["id"]: f for f in schema["fields"]}
    per_group_pair = {}  # (i, j) -> list of (group_cov_frac, group_contrib_frac) for g in A..I
    for i in range(n):
        for j in range(i + 1, n):
            gvals = []
            for g in schema["groups"]:
                nf = len(g["fields"])
                if GATE in g["fields"]:
                    gx, gy = records[i]["fields"][GATE], records[j]["fields"][GATE]
                    if gx["status"] in KNOWN and gy["status"] in KNOWN:
                        px, py = gx["value"] == "present", gy["value"] == "present"
                        if px != py:
                            gvals.append((1.0, DEFAULT_GATE))
                        elif not px:
                            gvals.append((1.0, 0.0))
                        else:
                            gk = 1.0 / nf
                            gc = 0.0
                            for fid in DEPENDENTS:
                                d = td.field_diff(fmap[fid], records[i]["fields"][fid], records[j]["fields"][fid])
                                if d is not None:
                                    gk += 1.0 / nf
                                    gc += d / nf
                            gvals.append((gk, gc))
                    else:
                        gvals.append((0.0, 0.0))
                else:
                    gk = 0.0
                    gc = 0.0
                    for fid in g["fields"]:
                        d = td.field_diff(fmap[fid], records[i]["fields"][fid], records[j]["fields"][fid])
                        if d is not None:
                            gk += 1.0 / nf
                            gc += d / nf
                    gvals.append((gk, gc))
            per_group_pair[(i, j)] = gvals

    mc_rhos = []
    top1_hits = [0] * n
    top3_overlaps = [0.0] * n
    for _ in range(mc_draws):
        raw = [rng.gammavariate(1.0, 1.0) for _ in group_ids]
        s_raw = sum(raw)
        w = [x / s_raw for x in raw]
        w_dist = [[0.0] * n for _ in range(n)]
        w_vec = []
        for i in range(n):
            for j in range(i + 1, n):
                gvals = per_group_pair[(i, j)]
                tk = sum(w[k] * gvals[k][0] for k in range(len(group_ids)))
                tc = sum(w[k] * gvals[k][1] for k in range(len(group_ids)))
                d = tc / tk if tk > 0 else 1.0
                w_dist[i][j] = w_dist[j][i] = d
                w_vec.append(d)
        mc_rhos.append(td.spearman(base_vec, w_vec))
        w_top3 = top_k_neighbours(w_dist, 3)
        for i in range(n):
            if w_top3[i][0] == base_top1[i]:
                top1_hits[i] += 1
            top3_overlaps[i] += len(set(w_top3[i]) & set(base_top3[i])) / 3.0

    mc_rhos.sort()
    per_cfg_stab = [
        {
            "code": records[i]["code"],
            "product": records[i]["product"],
            "closed": records[i]["closed"],
            "base_nn": records[base_top1[i]]["code"],
            "base_nn_d": round(dist[i][base_top1[i]], 4),
            "top1_stability": round(top1_hits[i] / mc_draws, 4),
            "top3_retention": round(top3_overlaps[i] / mc_draws, 4),
        }
        for i in range(n)
    ]
    per_cfg_stab.sort(key=lambda x: (-x["top1_stability"], x["code"]))

    # 3b. Leave-One-Group-Out (9 runs)
    logo_rows = []
    for g in schema["groups"]:
        gw = {gid: (0.0 if gid == g["id"] else 1.0) for gid in group_ids}
        d_sub, _, _, _ = build_distance_matrix(records, schema, group_weights=gw)
        rho = td.spearman(base_vec, upper_triangle(d_sub))
        sub_top1 = [r[0] for r in top_k_neighbours(d_sub, 1)]
        top1_same = sum(1 for i in range(n) if sub_top1[i] == base_top1[i])
        sub_merges, _ = upgma_clustering(d_sub)
        sub_lbls, _ = cut_upgma(n, sub_merges, best_k)
        ari = adjusted_rand_index(best_labels, sub_lbls)
        logo_rows.append({
            "dropped_group": g["id"],
            "group_name": g["name"],
            "spearman_vs_full": round(rho, 4),
            "top1_same_count": top1_same,
            "top1_same_rate": round(top1_same / n, 4),
            "cluster_ari": round(ari, 4),
        })
    logo_rows.sort(key=lambda x: x["spearman_vs_full"])

    # 3c. Gate-cost sensitivity (0.5 vs 0.75 vs 1.0)
    gate_mats = {}
    for gcost in td.GATE_COSTS:
        dm, _, _, _ = build_distance_matrix(records, schema, gate_cost=gcost)
        gate_mats[gcost] = dm
    g_top1_05 = [r[0] for r in top_k_neighbours(gate_mats[0.5], 1)]
    g_top1_10 = [r[0] for r in top_k_neighbours(gate_mats[1.0], 1)]
    gate_flips = [
        {"code": records[i]["code"], "nn_05": records[g_top1_05[i]]["code"], "nn_10": records[g_top1_10[i]]["code"]}
        for i in range(n) if g_top1_05[i] != g_top1_10[i]
    ]
    f25_mismatch_pairs = sum(
        1 for i in range(n) for j in range(i + 1, n)
        if records[i]["fields"][GATE]["status"] in KNOWN
        and records[j]["fields"][GATE]["status"] in KNOWN
        and records[i]["fields"][GATE]["value"] != records[j]["fields"][GATE]["value"]
    )
    gate_summary = {
        "f25_mismatched_pairs": f25_mismatch_pairs,
        "spearman_05_vs_075": round(td.spearman(upper_triangle(gate_mats[0.5]), base_vec), 4),
        "spearman_10_vs_075": round(td.spearman(upper_triangle(gate_mats[1.0]), base_vec), 4),
        "spearman_05_vs_10": round(td.spearman(upper_triangle(gate_mats[0.5]), upper_triangle(gate_mats[1.0])), 4),
        "top1_flips_05_to_10": gate_flips,
        F25_QUARTER_GATE: quarter_gate_sensitivity(records, schema),
    }

    # 3d. Unknown-value interval bounds [d_min, d_max] flip risk
    bounds_rows = []
    for i in range(n):
        j_star = base_top1[i]
        nn_max = bmax[i][j_star]
        competitors = [
            records[k]["code"]
            for k in range(n) if k != i and k != j_star and bmin[i][k] <= nn_max + 1e-12
        ]
        bounds_rows.append({
            "code": records[i]["code"],
            "product": records[i]["product"],
            "closed": records[i]["closed"],
            "known_count": records[i]["known_count"],
            "nn": records[j_star]["code"],
            "nn_bounds": [round(bmin[i][j_star], 4), round(bmax[i][j_star], 4)],
            "competitor_count": len(competitors),
        })
    open_b = [r for r in bounds_rows if not r["closed"]]
    closed_b = [r for r in bounds_rows if r["closed"]]
    bounds_summary = {
        "unambiguous_top1_all": sum(1 for r in bounds_rows if r["competitor_count"] == 0),
        "unambiguous_top1_open": sum(1 for r in open_b if r["competitor_count"] == 0),
        "unambiguous_top1_closed": sum(1 for r in closed_b if r["competitor_count"] == 0),
        "median_competitors_open": round(statistics.median(r["competitor_count"] for r in open_b), 2),
        "median_competitors_closed": round(statistics.median(r["competitor_count"] for r in closed_b), 2),
        "most_uncertain_configs": sorted(bounds_rows, key=lambda r: (-r["competitor_count"], r["code"]))[:8],
    }

    # 4. Experimental --with-facets sensitivity (testing F01, F12, F21)
    facet_experiments = []
    for mode, desc in (
        ("f12", "F12 拆为 0.5 主值 + 0.5 hard_stop"),
        ("f01", "F01 拆为 0.7 主值 + 0.3 secondary_modes"),
        ("f21", "F21 拆为 0.5 主值 + 0.5 四项 default_* 均分"),
        ("all", "同时启用 F01 + F12 + F21 子维度（不含闭源低覆盖的 F23.prompt_only）"),
    ):
        fd, _, _, _ = build_distance_matrix(records, schema, facet_mode=mode)
        fvec = upper_triangle(fd)
        diffs = [abs(a - b) for a, b in zip(base_vec, fvec)]
        ftop1 = [r[0] for r in top_k_neighbours(fd, 1)]
        flips = sum(1 for i in range(n) if ftop1[i] != base_top1[i])
        f_merges, _ = upgma_clustering(fd)
        f_lbls, _ = cut_upgma(n, f_merges, best_k)
        # Biggest moving pairs
        pair_shifts = []
        for i in range(n):
            for j in range(i + 1, n):
                shift = fd[i][j] - dist[i][j]
                pair_shifts.append((abs(shift), shift, records[i]["code"], records[j]["code"]))
        pair_shifts.sort(reverse=True)
        facet_experiments.append({
            "mode": mode,
            "desc": desc,
            "spearman_vs_baseline": round(td.spearman(base_vec, fvec), 4),
            "mean_abs_shift": round(statistics.mean(diffs), 4),
            "max_abs_shift": round(max(diffs), 4),
            "top1_flips": flips,
            "cluster_ari": round(adjusted_rand_index(best_labels, f_lbls), 4),
            "largest_shifts": [
                {"pair": f"{a}-{b}", "delta": round(sh, 4)} for _, sh, a, b in pair_shifts[:5]
            ],
        })

    return {
        "meta": {
            "config_count": n,
            "open_count": len(open_idx),
            "closed_count": n - len(open_idx),
            "pair_count": len(all_pairs),
            "codebook_version": schema["schema_version"],
            "mc_draws": mc_draws,
            "seed": seed,
        },
        "cohort_stats": cohort_stats,
        "lineage_pairs": [
            {k: round(r[k], 4) if isinstance(r[k], float) else r[k] for k in ("a", "b", "prod_a", "prod_b", "d_obs", "coverage", "related")}
            for r in lineage_pairs
        ],
        "non_lineage_closest": [
            {k: round(r[k], 4) if isinstance(r[k], float) else r[k] for k in ("a", "b", "prod_a", "prod_b", "cat_a", "cat_b", "d_obs", "coverage")}
            for r in non_lineage_closest
        ],
        "farthest_pairs": [
            {k: round(r[k], 4) if isinstance(r[k], float) else r[k] for k in ("a", "b", "prod_a", "prod_b", "cat_a", "cat_b", "d_obs", "coverage")}
            for r in farthest_pairs
        ],
        "cross_category_top1": cross_cat_top1,
        "same_category_farthest": same_cat_farthest,
        "clustering": {
            "cophenetic_r_all52": round(cophenetic_r, 4),
            "cophenetic_r_open38": round(open_coph_r, 4),
            "open38_vs_all52_ari": round(open_cluster_ari, 4),
            "k_evaluations": k_eval,
            "selected_k": best_k,
            "families": families,
            "core_subclusters": core_subclusters,
        },
        "perturbations": {
            "weight_monte_carlo": {
                "draws": mc_draws,
                "spearman_median": round(statistics.median(mc_rhos), 4),
                "spearman_p05": round(mc_rhos[int(0.05 * (mc_draws - 1))], 4),
                "spearman_min": round(mc_rhos[0], 4),
                "mean_top1_stability": round(statistics.mean(x["top1_stability"] for x in per_cfg_stab), 4),
                "mean_top3_retention": round(statistics.mean(x["top3_retention"] for x in per_cfg_stab), 4),
                "most_stable": per_cfg_stab[:8],
                "least_stable": list(reversed(per_cfg_stab[-8:])),
            },
            "leave_one_group_out": logo_rows,
            "gate_cost": gate_summary,
            "unknown_bounds": bounds_summary,
            "coding_dispute_resampling": coding_dispute_resampling(
                records, schema, _coder_disputes(release, records), coding_draws, robustness_seed,
                round_name=manifest["round_id"], coders=manifest["coders"]),
        },
        "missingness_controls": {
            "closed_mask_transplant": closed_mask_transplant(records, schema, mask_draws, robustness_seed),
            "category_b_visibility": category_visibility_control(records, dist, cov, "B"),
        },
        "facet_experiments": facet_experiments,
    }


def main():
    ap = argparse.ArgumentParser(description="52-config adjudication-2 structural analysis & robustness report")
    ap.add_argument("--json", action="store_true", help="Output full machine-readable JSON")
    ap.add_argument("--draws", type=int, default=1000, help="Monte Carlo weight perturbation draws (default 1000)")
    ap.add_argument("--seed", type=int, default=20261218, help="Fixed PRNG seed")
    ap.add_argument("--coding-draws", type=int, default=200, help="Coding-dispute resampling draws (default 200)")
    ap.add_argument("--mask-draws", type=int, default=100, help="Closed-mask transplant draws (default 100)")
    ap.add_argument("--robustness-seed", type=int, default=42,
                    help="PRNG seed of the coding-dispute and mask-transplant draws (default 42)")
    args = ap.parse_args()
    res = run_analysis(HERE, mc_draws=args.draws, seed=args.seed, coding_draws=args.coding_draws,
                       mask_draws=args.mask_draws, robustness_seed=args.robustness_seed)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return
    m = res["meta"]
    print(f"Structural Analysis ({m['config_count']} configs: {m['open_count']} open / {m['closed_count']} closed, {m['pair_count']} pairs)")
    print("Cohort stats:", json.dumps(res["cohort_stats"], ensure_ascii=False))
    print("Clustering k evals:", res["clustering"]["k_evaluations"])
    print(f"Selected k={res['clustering']['selected_k']}, cophenetic_r={res['clustering']['cophenetic_r_all52']}, open38_ari={res['clustering']['open38_vs_all52_ari']}")
    for fam in res["clustering"]["families"]:
        sigs = ", ".join(s["label"] for s in fam["signatures"][:4])
        print(f"  Family {fam['cluster_id']} (n={fam['size']}, cats={fam['categories']}, intra_med={fam['intra_d_median']}): {', '.join(fam['codes'])} | {sigs}")
    mc = res["perturbations"]["weight_monte_carlo"]
    print(f"MC weights ({mc['draws']} draws): spearman med={mc['spearman_median']}, p05={mc['spearman_p05']}, mean_top1={mc['mean_top1_stability']}, mean_top3={mc['mean_top3_retention']}")
    print("Leave-one-group-out:", json.dumps(res["perturbations"]["leave_one_group_out"], ensure_ascii=False))
    print("Gate sensitivity:", json.dumps(res["perturbations"]["gate_cost"], ensure_ascii=False))
    print("Bounds sensitivity:", json.dumps(res["perturbations"]["unknown_bounds"], ensure_ascii=False))
    print("Coding-dispute resampling:", json.dumps(res["perturbations"]["coding_dispute_resampling"], ensure_ascii=False))
    print("Missingness controls:", json.dumps(res["missingness_controls"], ensure_ascii=False))
    print("Facet experiments:", json.dumps(res["facet_experiments"], ensure_ascii=False))


if __name__ == "__main__":
    main()
