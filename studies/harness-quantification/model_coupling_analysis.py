#!/usr/bin/env python3
"""MIT. Empirical Harness x Model coupling analysis (§12.1-§12.8) on 52 adjudication-2 configs
and bipartite identifiability audit of public research/private-bench/configs.json.

Strictly read-only on committed data:
- Uses real adjudication-2 52-config dataset (fields-0.11).
- Inspects only public configuration metadata in research/private-bench/configs.json and, to tell the
  design graph from the published-data graph, the per-config status of the public aggregates beside it
  (never reads private ledgers and never uses synthetic benchmark results).

Usage:
  python3 studies/harness-quantification/model_coupling_analysis.py
  python3 studies/harness-quantification/model_coupling_analysis.py --json
"""
import argparse
import json
import random
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))

import structural_analysis as sa  # noqa: E402
import trial_distance as td  # noqa: E402

KNOWN = td.KNOWN
MODEL_CHAIN_FIELDS = ("F09", "F10", "F11", "F12", "F14")


def _vals(entry):
    if entry["status"] == "known":
        v = entry.get("value")
        return v if isinstance(v, list) else ([v] if v is not None else [])
    return []


def model_chain_distance(left, right, fmap):
    """Distance strictly over the 5 model-coupling & context-compression fields (F09, F10, F11, F12, F14)."""
    diffs = []
    for fid in MODEL_CHAIN_FIELDS:
        d = td.field_diff(fmap[fid], left[fid], right[fid])
        if d is not None:
            diffs.append(d)
    cov = len(diffs) / len(MODEL_CHAIN_FIELDS)
    d_obs = sum(diffs) / len(diffs) if diffs else None
    return d_obs, cov


def _spearman(xs, ys):
    return td.spearman(xs, ys) if len(xs) > 1 else None


def random_field_reference(records, schema, full_dist, observed_rho, subset_size=len(MODEL_CHAIN_FIELDS),
                           n_draws=200, seed=42, min_coverage=0.8):
    """Where does the model-coupling rho fall among random field subsets of the same size?

    Each draw samples `subset_size` main fields and correlates their sub-distance with D_structure under
    the same rules as D_model_chain: plain mean of field differences, pairs below `min_coverage` skipped.
    The percentile is the share of draws below `observed_rho`, counting ties as half."""
    if n_draws < 1:
        raise ValueError("n_draws must be >= 1")
    n = len(records)
    pairs = [(i, j) for i in range(n) for j in range(i + 1, n)]
    full = [full_dist[i][j] for i, j in pairs]
    columns = {f["id"]: [td.field_diff(f, records[i]["fields"][f["id"]], records[j]["fields"][f["id"]])
                         for i, j in pairs] for f in schema["fields"]}
    field_ids = list(columns)
    rng = random.Random(seed)
    rhos, pair_counts = [], []
    for _ in range(n_draws):
        subset = rng.sample(field_ids, subset_size)
        xs, ys = [], []
        for d_full, *diffs in zip(full, *(columns[fid] for fid in subset)):
            known = [d for d in diffs if d is not None]
            if known and len(known) / subset_size >= min_coverage:
                xs.append(d_full)
                ys.append(sum(known) / len(known))
        pair_counts.append(len(xs))
        rho = _spearman(xs, ys)
        if rho is not None:
            rhos.append(rho)
    percentile = None
    if rhos and observed_rho is not None:
        below = sum(r < observed_rho - 1e-12 for r in rhos)
        ties = sum(abs(r - observed_rho) <= 1e-12 for r in rhos)
        percentile = (below + 0.5 * ties) / len(rhos)
    return {
        "draws": n_draws,
        "defined_draws": len(rhos),
        "seed": seed,
        "subset_size": subset_size,
        "field_pool_size": len(field_ids),
        "median_evaluated_pairs": statistics.median(pair_counts),
        "spearman_median": sa.round4(statistics.median(rhos)) if rhos else None,
        "spearman_p05": sa.round4(sa.quantile(rhos, 0.05)),
        "spearman_p95": sa.round4(sa.quantile(rhos, 0.95)),
        "observed_model_chain_spearman": sa.round4(observed_rho),
        "observed_percentile": sa.round4(percentile),
    }


def chain_vs_remaining_fields(records, schema, min_coverage=0.8):
    """Spearman of D_model_chain vs D_structure rebuilt without the 5 coupling fields.

    Removes the part-whole overlap built into the D_structure comparison. The remaining fields keep the
    structural rules: equal weight per surviving group (group C disappears entirely), equal weight per
    surviving field inside a group, and the F25 gate."""
    fmap = {f["id"]: f for f in schema["fields"]}
    groups = []
    for g in schema.get("groups", ()):
        kept = [fid for fid in g["fields"] if fid not in MODEL_CHAIN_FIELDS]
        if kept:
            groups.append({**g, "fields": kept})
    reduced = {"fields": [f for f in schema["fields"] if f["id"] not in MODEL_CHAIN_FIELDS], "groups": groups}
    chain, rest = [], []
    for i in range(len(records) if groups else 0):
        for j in range(i + 1, len(records)):
            left, right = records[i]["fields"], records[j]["fields"]
            dc, cov = model_chain_distance(left, right, fmap)
            dr = sa.pair_distance(left, right, reduced)["d_obs"]
            if dc is None or cov < min_coverage or dr is None:
                continue
            chain.append(dc)
            rest.append(dr)
    return {
        "excluded_fields": list(MODEL_CHAIN_FIELDS),
        "remaining_field_count": len(reduced["fields"]),
        "remaining_groups": [g["id"] for g in groups],
        "evaluated_pairs": len(chain),
        "spearman_model_chain_vs_remaining": sa.round4(_spearman(chain, rest)),
    }


def _graph_components(edges):
    """Connected components of (harness, model) edges as (harness set, model set, edge set) triples."""
    comps = []
    for h, m in sorted(edges):
        hs, ms, es = {h}, {m}, {(h, m)}
        apart = []
        for comp in comps:
            if h in comp[0] or m in comp[1]:
                hs, ms, es = hs | comp[0], ms | comp[1], es | comp[2]
            else:
                apart.append(comp)
        comps = apart + [(hs, ms, es)]
    return sorted(comps, key=lambda c: min(c[0]))


def _cyclic_subgraphs(edges):
    """What is left of a connected graph, component by component, once every bridge edge is removed."""
    def on_cycle(h, m):
        return any(h in hs and m in ms for hs, ms, _ in _graph_components(edges - {(h, m)}))
    return _graph_components({e for e in edges if on_cycle(*e)})


def summarize_bipartite_graph(config_edges):
    """Size, components, independent cycles (E - V + C) and local identifiability of a harness x model graph.

    `config_edges` holds one (harness code, model) per config; configs that differ only in effort collapse
    into one edge. `structure` is a necessary-condition label, not proof of identifiability:
      single_harness - harness and model effects cannot be separated at all;
      tree           - several harnesses joined without a cycle: additive effects only, no spare contrast;
      cyclic         - has an independent cycle, so additivity can be checked on `cycle_subgraphs`."""
    counts = Counter(config_edges)
    edges = set(counts)
    harnesses, models = {h for h, _ in edges}, {m for _, m in edges}
    comps = _graph_components(edges)
    rows = []
    for hs, ms, es in comps:
        cycles = len(es) - len(hs) - len(ms) + 1
        rows.append({
            "harness_codes": sorted(hs),
            "models": sorted(ms),
            "config_count": sum(counts[e] for e in es),
            "edge_count": len(es),
            "independent_cycles": cycles,
            "structure": "cyclic" if cycles else ("tree" if len(hs) > 1 else "single_harness"),
            "cycle_subgraphs": [{
                "harness_codes": sorted(ch),
                "models": sorted(cm),
                "edge_count": len(ce),
                "independent_cycles": len(ce) - len(ch) - len(cm) + 1,
            } for ch, cm, ce in _cyclic_subgraphs(es)],
        })
    return {
        "config_count": sum(counts.values()),
        "harness_count": len(harnesses),
        "model_count": len(models),
        "node_count": len(harnesses) + len(models),
        "edge_count": len(edges),
        "connected_components": len(comps),
        "independent_cycles": len(edges) - len(harnesses) - len(models) + len(comps),
        "components": rows,
    }


def design_and_published_graphs(config_edges, published_ids):
    """Graph of every listed config vs graph of the configs whose results are published.

    `config_edges` maps config id -> (harness code, model). Nodes left without a published edge are not in
    the published graph; they are listed separately so that they do not vanish unnoticed."""
    published = {cid: e for cid, e in config_edges.items() if cid in published_ids}
    published_edges = set(published.values())
    design_graph = summarize_bipartite_graph(config_edges.values())
    published_graph = summarize_bipartite_graph(published.values())
    for comp in design_graph["components"]:
        comp["published_config_count"] = sum(h in comp["harness_codes"] for h, _ in published.values())
        comp["published_edge_count"] = sum(h in comp["harness_codes"] for h, _ in published_edges)
    published_graph["unpublished_configs"] = sorted(set(config_edges) - set(published))
    for key, side in (("harnesses_without_published_edges", 0), ("models_without_published_edges", 1)):
        published_graph[key] = sorted({e[side] for e in config_edges.values()} - {e[side] for e in published_edges})
    published_graph["design_components_without_published_edges"] = [
        c["harness_codes"] for c in design_graph["components"] if not c["published_edge_count"]]
    return {"design_graph": design_graph, "published_data_graph": published_graph}


def analyze_bipartite_configs(configs_path: Path):
    """Analyze Harness x Model bipartite graph identifiability from public private-bench/configs.json (§12.7)."""
    raw = json.loads(configs_path.read_text(encoding="utf-8"))
    cfgs = raw.get("configs", {})
    edges = []
    h_to_m = defaultdict(set)
    m_to_h = defaultdict(set)
    h_names = {}

    for cid, spec in cfgs.items():
        h_code = spec["tool"]
        h_names[h_code] = spec["harness"]
        # Normalize base model family/name (strip effort/channel parentheticals? Keep exact model name for strict identifiability)
        model_exact = spec["model"]
        edges.append({"config": cid, "tool": h_code, "harness": spec["harness"], "model": model_exact, "effort": spec.get("effort")})
        h_to_m[h_code].add(model_exact)
        m_to_h[model_exact].add(h_code)

    # Find connected components of the bipartite graph
    visited_h = set()
    visited_m = set()
    components = []
    for h in sorted(h_to_m):
        if h in visited_h:
            continue
        comp_h, comp_m = set(), set()
        queue = [("h", h)]
        while queue:
            kind, node = queue.pop(0)
            if kind == "h":
                if node in visited_h:
                    continue
                visited_h.add(node)
                comp_h.add(node)
                for m in sorted(h_to_m[node]):
                    if m not in visited_m:
                        queue.append(("m", m))
            else:
                if node in visited_m:
                    continue
                visited_m.add(node)
                comp_m.add(node)
                for nh in sorted(m_to_h[node]):
                    if nh not in visited_h:
                        queue.append(("h", nh))
        components.append({
            "harnesses": [f"{hc} {h_names[hc]}" for hc in sorted(comp_h)],
            "harness_codes": sorted(comp_h),
            "models": sorted(comp_m),
            "config_count": sum(1 for e in edges if e["tool"] in comp_h),
        })

    shared_models = {m: sorted(hs) for m, hs in m_to_h.items() if len(hs) > 1}
    # Check whether any non-synthetic aggregate JSON exists alongside configs.json
    real_aggregates = []
    published_ids = set()
    for p in sorted(configs_path.parent.glob("*.json")):
        if p.name == "configs.json":
            continue
        obj = json.loads(p.read_text(encoding="utf-8"))
        if obj.get("synthetic") is not True:
            real_aggregates.append(p.name)
            published_ids.update(c["id"] for c in obj.get("configs", []) if c.get("status") == "published")

    return {
        "total_configs": len(edges),
        "unique_harnesses": len(h_to_m),
        "unique_models": len(m_to_h),
        "connected_components": len(components),
        "is_graph_connected": len(components) == 1,
        "shared_models_across_harnesses": shared_models,
        "min_bridges_to_connect": max(0, len(components) - 1),
        "components": components,
        "published_real_aggregates": real_aggregates,
        **design_and_published_graphs({e["config"]: (e["tool"], e["model"]) for e in edges}, published_ids),
    }


def run_analysis(root: Path | None = None, repo_root: Path = ROOT, reference_draws: int = 200,
                 reference_seed: int = 42, *, manifest_path=None, root_dir=None, path_overrides=None):
    schema, records = sa.load_adjudicated_dataset(
        root, manifest_path=manifest_path, root_dir=root_dir, path_overrides=path_overrides)
    fmap = {f["id"]: f for f in schema["fields"]}
    n = len(records)

    # 1. Marginal distributions for F09, F10, F11, F12, F14
    marginals = {}
    for fid in MODEL_CHAIN_FIELDS:
        status_cnt = Counter()
        val_cnt = Counter()
        for r in records:
            e = r["fields"][fid]
            status_cnt[e["status"]] += 1
            for tok in _vals(e):
                val_cnt[tok] += 1
        marginals[fid] = {
            "question": fmap[fid]["question"],
            "statuses": dict(sorted(status_cnt.items())),
            "values": dict(sorted(val_cnt.items(), key=lambda x: (-x[1], x[0]))),
        }

    # 2. Structural risk & capability flags per config (§12.4 & §12.8)
    risk_buckets = {
        "vendor_locked_sdk": [],         # F09 == vendor_sdk
        "non_native_tool_wire": [],      # F10 has text_parsing / protocol_translation / script_dispatch
        "no_failover_single_fixed": [],  # F11 == ['single_fixed']
        "multi_model_role_graph": [],    # F25 == present and F11 has per_role or model_selected_delegation
        "truncation_only_context": [],   # F14 == ['truncation'] (no summarization / replacement / selection)
        "no_hard_budget_or_unknown": [], # F12 is known_absent or unknown
    }
    config_profiles = []
    for r in records:
        f = r["fields"]
        f09 = _vals(f["F09"])
        f10 = _vals(f["F10"])
        f11 = _vals(f["F11"])
        f12_st = f["F12"]["status"]
        f14 = _vals(f["F14"])
        f25 = _vals(f["F25"])

        flags = []
        if f09 == ["vendor_sdk"]:
            risk_buckets["vendor_locked_sdk"].append(r["code"])
            flags.append("vendor_locked_sdk")
        if any(t in f10 for t in ("text_parsing", "protocol_translation", "script_dispatch")):
            risk_buckets["non_native_tool_wire"].append(r["code"])
            flags.append("non_native_tool_wire")
        if f11 == ["single_fixed"]:
            risk_buckets["no_failover_single_fixed"].append(r["code"])
            flags.append("no_failover_single_fixed")
        if f25 == ["present"] and any(t in f11 for t in ("per_role", "model_selected_delegation")):
            risk_buckets["multi_model_role_graph"].append(r["code"])
            flags.append("multi_model_role_graph")
        if f14 == ["truncation"]:
            risk_buckets["truncation_only_context"].append(r["code"])
            flags.append("truncation_only_context")
        if f12_st in ("known_absent", "unknown"):
            risk_buckets["no_hard_budget_or_unknown"].append(r["code"])
            flags.append("no_hard_budget_or_unknown")

        config_profiles.append({
            "code": r["code"],
            "product": r["product"],
            "closed": r["closed"],
            "F09": f09[0] if f09 else f["F09"]["status"],
            "F10": f10,
            "F11": f11,
            "F12_status": f12_st,
            "F14": f14,
            "F25": f25[0] if f25 else f["F25"]["status"],
            "flags": flags,
        })

    # 3. D_structure (all 36 fields) vs D_model_chain (F09/10/11/12/14) decoupling check (§12.1 & §12.5)
    full_dist, full_cov, _, _ = sa.build_distance_matrix(records, schema)
    pair_full = []
    pair_chain = []
    divergent_pairs = []   # Structurally close overall, far on model-coupling
    convergent_chain = []  # Structurally far overall, identical on model-coupling

    for i in range(n):
        for j in range(i + 1, n):
            dc, ccov = model_chain_distance(records[i]["fields"], records[j]["fields"], fmap)
            if dc is None or ccov < 0.8:
                continue
            df = full_dist[i][j]
            pair_full.append(df)
            pair_chain.append(dc)
            if df <= 0.25 and dc >= 0.45 and full_cov[i][j] >= 0.9:
                divergent_pairs.append({
                    "a": records[i]["code"], "b": records[j]["code"],
                    "prod_a": records[i]["product"], "prod_b": records[j]["product"],
                    "d_structure": round(df, 4), "d_model_chain": round(dc, 4),
                    "gap": round(dc - df, 4), "cov_full": round(full_cov[i][j], 4), "cov_chain": round(ccov, 4),
                })
            if df >= 0.55 and dc <= 0.15 and full_cov[i][j] >= 0.9:
                convergent_chain.append({
                    "a": records[i]["code"], "b": records[j]["code"],
                    "prod_a": records[i]["product"], "prod_b": records[j]["product"],
                    "d_structure": round(df, 4), "d_model_chain": round(dc, 4),
                    "gap": round(df - dc, 4), "cov_full": round(full_cov[i][j], 4), "cov_chain": round(ccov, 4),
                })

    divergent_pairs.sort(key=lambda x: (-x["gap"], x["a"], x["b"]))
    convergent_chain.sort(key=lambda x: (-x["gap"], x["a"], x["b"]))
    rho_struct_vs_chain = td.spearman(pair_full, pair_chain)

    # 4. Private-bench public configs bipartite identifiability audit (§12.7)
    bipartite = analyze_bipartite_configs(repo_root / "research" / "private-bench" / "configs.json")

    # 5. Annotate the 5 private-bench Harnesses with their exact adjudication-2 model-coupling profiles
    bench_codes = sorted({c for comp in bipartite["components"] for c in comp["harness_codes"]})
    bench_harness_profiles = [p for p in config_profiles if p["code"] in bench_codes]

    return {
        "meta": {
            "config_count": n,
            "codebook_version": schema["schema_version"],
            "model_chain_fields": list(MODEL_CHAIN_FIELDS),
        },
        "marginals": marginals,
        "risk_buckets": {k: {"count": len(v), "codes": v} for k, v in risk_buckets.items()},
        "subspace_decoupling": {
            "evaluated_pairs_cov_ge_80pct": len(pair_full),
            "spearman_structure_vs_model_chain": round(rho_struct_vs_chain, 4),
            "median_d_structure": round(statistics.median(pair_full), 4),
            "median_d_model_chain": round(statistics.median(pair_chain), 4),
            "structurally_close_but_chain_far": divergent_pairs[:10],
            "structurally_far_but_chain_close": convergent_chain[:10],
            "random_field_reference": random_field_reference(
                records, schema, full_dist, rho_struct_vs_chain, n_draws=reference_draws, seed=reference_seed),
            "chain_vs_remaining_fields": chain_vs_remaining_fields(records, schema),
        },
        "private_bench_bipartite": bipartite,
        "private_bench_harness_profiles": bench_harness_profiles,
    }


def main():
    ap = argparse.ArgumentParser(description="52-config Harness x Model coupling analysis & private-bench graph audit")
    ap.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    args = ap.parse_args()
    res = run_analysis()
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return
    print("Model Coupling Marginals:")
    for fid, info in res["marginals"].items():
        print(f"  {fid}: statuses={info['statuses']} values={info['values']}")
    print("Risk buckets:")
    for k, v in res["risk_buckets"].items():
        print(f"  {k}: {v['count']} ({', '.join(v['codes'][:10])}{'...' if v['count'] > 10 else ''})")
    sd = res["subspace_decoupling"]
    print(f"Structure vs Model-Chain (n={sd['evaluated_pairs_cov_ge_80pct']} pairs): spearman={sd['spearman_structure_vs_model_chain']}, med_struct={sd['median_d_structure']}, med_chain={sd['median_d_model_chain']}")
    print("Structurally close but chain far (top 5):", sd["structurally_close_but_chain_far"][:5])
    print("Structurally far but chain close (top 5):", sd["structurally_far_but_chain_close"][:5])
    print("Random 5-field reference:", json.dumps(sd["random_field_reference"], ensure_ascii=False))
    print("Model-chain vs remaining fields:", json.dumps(sd["chain_vs_remaining_fields"], ensure_ascii=False))
    bp = res["private_bench_bipartite"]
    print(f"Private-bench bipartite: {bp['total_configs']} configs, {bp['unique_harnesses']} harnesses, {bp['unique_models']} models, components={bp['connected_components']}, shared_models={bp['shared_models_across_harnesses']}, real_aggregates={bp['published_real_aggregates']}")
    for name in ("design_graph", "published_data_graph"):
        g = bp[name]
        cyclic = [s["harness_codes"] for c in g["components"] for s in c["cycle_subgraphs"]]
        print(f"  {name}: {g['config_count']} configs, {g['harness_count']} harnesses, {g['model_count']} models, edges={g['edge_count']}, components={g['connected_components']}, independent_cycles={g['independent_cycles']}, cyclic={cyclic}")
    print(f"  design components without published edges: {bp['published_data_graph']['design_components_without_published_edges']}")


if __name__ == "__main__":
    main()
