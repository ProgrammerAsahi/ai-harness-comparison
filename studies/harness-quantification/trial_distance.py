#!/usr/bin/env python3
"""MIT. Trial structural distance on the real pilot codings (report sections 5.5, 7 and 8).

Not a rating and not a result: the codings are first drafts by two coders, made under
codebooks fields-0.5 to fields-0.11; earlier batches were adjudicated once (adjudication-1,
data/adjudications, batches/adjudication-1.md), and the latest uniform recode-2 round lives in
data/codings/. The trial asks how far distances computed from them are stable across coders,
adjudication, gate costs and evidence coverage.

  python3 studies/harness-quantification/trial_distance.py            # summary tables
  python3 studies/harness-quantification/trial_distance.py --json F   # also write all pairs to F

Rules (fixed before looking at results):
- Each config uses its latest coding: recode rounds over batches, later batches over earlier.
- Nine groups weigh 1/9 each, four fields per group weigh equally inside it.
- Nominal: same 0, different 1. Set and conditional set: Jaccard distance, two known empty sets 0.
- known and known_absent are values; unknown removes the field from the observed part and keeps
  its weight for coverage and bounds (section 8.2). Facets are not used.
- Group G is a conditional subtree (section 5.5): F25 unknown on either side makes the whole group
  unknown; both absent makes the whole group known and equal; one present and one absent makes the
  whole group known with difference = gate cost; both present compares F25 (equal) and F26-F28.
- Three codings per config: each coder alone, and "agreed", which keeps a field only where both
  coders have the same status class and value and treats it as unknown otherwise.
- A fourth, "adjudicated", once data/adjudications holds a record for every config with disagreements
  (adjudicate.py): fields the coders agree on keep that reading, the others take the adjudicated one.
"""
import argparse
import copy
import itertools
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
try:  # optional: trimmed temporary trees may lack the registry
    import schema_registry as _sr
except ImportError:  # pragma: no cover - exercised only in trimmed copies
    _sr = None
DATA = HERE / "data"
KNOWN = ("known", "known_absent")
GATE, DEPENDENTS = "F25", ("F26", "F27", "F28")
GATE_COSTS = (0.5, 0.75, 1.0)
BASE_GATE = 0.75
CODERS = ("opus", "gpt")
VARIANTS = CODERS + ("agreed",)
# relationships stated in the profiles; used only to see where such pairs fall, not as a target
RELATED = [("A09", "A17", "Step Code derives from Pi"), ("A09", "D05", "the omo engine senpi is a Pi fork"),
           ("A17", "D05", "both derive from Pi"), ("A08", "A11", "Kilo CLI is an OpenCode fork"),
           ("D03", "D04", "same maintainers, deliberately smaller")]


def load_json(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


# ---------- codebook selection ----------

def _version_key(version):
    try:
        return _sr.parse_schema_version(version) if _sr is not None else (-1, -1)
    except ValueError:
        return (-1, -1)


def _registry(root):
    """schema_registry.load_registry(root), or None without the module or on a tree it cannot read."""
    if _sr is None:
        return None
    try:
        return _sr.load_registry(Path(root))
    except ValueError:
        return None


def replay_versions(round_names, recorded=()):
    """Codebook versions a replay of the named finished rounds may use: the ones they were coded or
    adjudicated under (schema_registry.HISTORICAL_ROUNDS), the carried-forward scope record version, and
    the versions the records themselves name (`recorded`)."""
    out = []
    for name in round_names:
        if not name or _sr is None:
            continue
        out += _sr.HISTORICAL_ROUNDS.get(name, ())
        if name in _sr.SCOPE_RECORD_ROUNDS:
            out.append(_sr.SCOPE_RECORD_VERSION)
    out += [v for v in recorded if isinstance(v, str)]
    return tuple(dict.fromkeys(out))


def _frozen_from_registry(root, allowed, registry=None):
    """Newest released (active or archived, never candidate-only) codebook among `allowed`, or None."""
    reg = registry if registry is not None else _registry(root)
    if reg is None:
        return None
    for version in sorted(allowed, key=_version_key, reverse=True):
        entry = reg.by_version.get(version)
        if entry is not None and entry.is_released:
            return copy.deepcopy(entry.schema)
    return None


def schema_for_rounds(root, round_names, recorded=(), active=None):
    """Codebook to recompute finished rounds under, never a later upgrade of data/schema/fields.json.

    The active codebook is kept while its version is one the rounds may be replayed under (so today's
    results stay byte for byte); otherwise the newest registered frozen copy of an allowed version is used
    (e.g. batches/recode-2/fields-0.11.json once fields.json moves on to fields-0.12). With nothing frozen
    to fall back to, ValueError: a replay is never silently moved to another codebook."""
    root = Path(root)
    if active is None:
        active = load_json(root / "data" / "schema" / "fields.json")
    allowed = replay_versions(round_names, recorded)
    if not allowed or active.get("schema_version") in allowed:
        return active
    frozen = _frozen_from_registry(root, allowed)
    if frozen is not None:
        return frozen
    names = ", ".join(r for r in round_names if r)
    raise ValueError(f"rounds {names} were frozen under {' or '.join(allowed)}, the active codebook is "
                     f"{active.get('schema_version')!r}, and no frozen copy of those versions is registered")


def resolve_schema(root, schema):
    """An explicit codebook: a dict is used as given, a version string is looked up in the registry."""
    if isinstance(schema, dict):
        return copy.deepcopy(schema)
    reg = _registry(root)
    if reg is None:
        active = load_json(Path(root) / "data" / "schema" / "fields.json")
        if active.get("schema_version") == schema:
            return active
        raise ValueError(f"codebook {schema!r} requested, but no schema registry is available below {root}")
    return reg.schema(schema)


def archived_rounds(root=HERE):
    """Archived coding folders in precedence order: batches by number, then recode rounds by number."""
    num = lambda p: int(p.name.rsplit("-", 1)[1])
    return (sorted((root / "batches").glob("batch-*/"), key=num)
            + sorted((root / "batches").glob("recode-*/"), key=num))


def round_coders(folder, round_name=None, root=HERE):
    """Ordered coder ids present under a round folder (archived batch/recode or data/codings)."""
    folder = Path(folder)
    if not folder.is_dir():
        return ()
    dirs = sorted(d.name for d in folder.iterdir() if d.is_dir() and any(d.glob("*.json")))
    if not dirs:
        return ()
    if round_name is None:
        first = next(iter(sorted((folder / dirs[0]).glob("*.json"))), None)
        round_name = load_json(first).get("round") if first else None
    if round_name:
        rpath = Path(root) / "data" / "rounds" / f"{round_name}.json"
        if rpath.exists():
            rnd = load_json(rpath)
            wanted = [c["id"] for c in rnd.get("coders", []) if isinstance(c, dict) and c.get("id") in dirs]
            if wanted:
                return tuple(wanted + [d for d in dirs if d not in wanted])
    if set(CODERS) <= set(dirs):
        return CODERS + tuple(d for d in dirs if d not in CODERS)
    return tuple(dirs)


def load_round_codings(folder, round_name=None, root=HERE):
    """config_id -> (round, {coder: record}) for configs coded by every coder in `folder`."""
    folder = Path(folder)
    coders = round_coders(folder, round_name, root)
    if len(coders) < 2:
        return {}
    out = {}
    for p in sorted((folder / coders[0]).glob("*.json")):
        if not all((folder / c / p.name).exists() for c in coders[1:]):
            continue
        rec = {c: load_json(folder / c / p.name) for c in coders}
        if round_name is not None and not all(r.get("round") == round_name for r in rec.values()):
            continue
        out[p.stem] = (round_name or rec[coders[0]]["round"], rec)
    return out


def codings_for_round(round_name, root=HERE):
    """config_id -> {coder: record} for one named round, from batches/<round> or data/codings."""
    root = Path(root)
    archived = root / "batches" / round_name
    if archived.is_dir():
        loaded = load_round_codings(archived, round_name, root)
        if loaded:
            return {cid: rec for cid, (_, rec) in loaded.items()
                    if all(r.get("round") == round_name for r in rec.values())}
    current = load_round_codings(root / "data" / "codings", round_name, root)
    return {cid: rec for cid, (_, rec) in current.items()
            if all(r.get("round") == round_name for r in rec.values())}


def current_round(root=HERE):
    """Round name of the codings in data/codings (round field of the first record), or None."""
    cur_dir = Path(root) / "data" / "codings"
    coders = round_coders(cur_dir, root=root)
    first = next(iter(sorted((cur_dir / coders[0]).glob("*.json"))), None) if len(coders) >= 2 else None
    return load_json(first).get("round") if first else None


def round_order(root=HERE):
    """Round names in precedence order: archived batches, archived recodes, then data/codings."""
    names = [b.name for b in archived_rounds(Path(root))]
    cur = current_round(root)
    return names + ([cur] if cur and cur not in names else [])


def rounds_up_to(root, as_of):
    """Round names up to and including `as_of` (all of them when as_of is None)."""
    names = round_order(root)
    if as_of is None:
        return names
    if as_of not in names:
        raise ValueError(f"unknown round {as_of!r}; known rounds: {', '.join(names)}")
    return names[:names.index(as_of) + 1]


def latest_codings(root=HERE, as_of=None):
    """config_id -> (round, {coder: record}); archived recode rounds win over batch archives, and
    codings still in data/codings win over both. `as_of` drops rounds later than the named one."""
    root = Path(root)
    keep = set(rounds_up_to(root, as_of))
    out = {}
    for b in archived_rounds(root):
        if b.name in keep:
            out.update(load_round_codings(b, b.name, root))
    cur = current_round(root)
    current = load_round_codings(root / "data" / "codings", root=root) if cur and (as_of is None or cur in keep) else {}
    for cid, (rnd, rec) in current.items():
        rounds = {r.get("round") for r in rec.values()}
        if len(rounds) != 1:
            continue
        r_only = next(iter(rounds))
        if as_of is not None and r_only not in keep:
            continue
        out[cid] = (r_only, rec)
    return out


def common_coders(codings):
    """Ordered coder ids present in every config of `codings`."""
    if not codings:
        return ()
    first = list(next(iter(codings.values()))[1])
    shared = [c for c in first if all(c in rec for _, rec in codings.values())]
    return tuple(shared)


def agreed(a, b, schema):
    """Keep fields where both coders agree on status class and value; others become unknown."""
    out = {}
    for f in schema["fields"]:
        x, y = a[f["id"]], b[f["id"]]
        if x["status"] in KNOWN and y["status"] in KNOWN:
            vx, vy = x["value"], y["value"]
            same = sorted(vx) == sorted(vy) if isinstance(vx, list) and isinstance(vy, list) else vx == vy
            out[f["id"]] = {"status": "known", "value": vx} if same else {"status": "unknown"}
        elif x["status"] == y["status"] == "not_applicable":
            out[f["id"]] = {"status": "not_applicable"}
        else:
            out[f["id"]] = {"status": "unknown"}
    return out


def adjudicated(a, record):
    """Status and value per field after adjudication (fields not in the record keep the coders' shared reading)."""
    out = {fid: {"status": e["status"], "value": e.get("value")} for fid, e in a.items()}
    for fid, e in (record or {}).get("fields", {}).items():
        out[fid] = {"status": e["status"], "value": e.get("value")}
    return out


def adjudication_records(root, round_name):
    """config_id -> record of one adjudication round, from batches/<round>/adjudications or data/adjudications."""
    root = Path(root)
    recs = {}
    for folder in (root / "batches" / round_name / "adjudications", root / "data" / "adjudications"):
        for p in sorted(folder.glob("*.json")):
            rec = load_json(p)
            if rec.get("round") == round_name:
                recs.setdefault(p.stem, rec)
    return recs


def adjudication_as_of(root, recs):
    """Latest coding round named by the records' `codings`, in precedence order."""
    order = round_order(root)
    named = {r for rec in recs.values() for r in rec.get("codings", {}).values() if r in order}
    return max(named, key=order.index) if named else None


def _recorded_versions(codings, recs=None):
    out = {r.get("codebook_version") for _, rec in codings.values() for r in rec.values()}
    out |= {r.get("codebook_version") for r in (recs or {}).values()}
    return tuple(sorted(v for v in out if isinstance(v, str)))


def load_adjudications(root, codings, round_name=None, schema=None):
    """config_id -> adjudication record, or None unless every config with disagreements has a matching one.
    With `round_name`, only that round's records are used (archived under batches/ or in data/adjudications),
    and disagreements are found under that round's frozen codebook (schema_for_rounds) unless `schema`
    (a codebook dict or version) is given."""
    from compare_codings import compare_pair
    root = Path(root)
    if round_name:
        recs = adjudication_records(root, round_name)
    else:
        recs = {p.stem: load_json(p) for p in (root / "data" / "adjudications").glob("*.json")}
    if schema is not None:
        schema = resolve_schema(root, schema)
    elif round_name:
        rounds = [round_name] + sorted({rnd for rnd, _ in codings.values()})
        schema = schema_for_rounds(root, rounds, _recorded_versions(codings, recs))
    else:
        schema = load_json(root / "data" / "schema" / "fields.json")
    for cid, (_, rec) in codings.items():
        ca, cb = list(rec)[:2]
        rows = compare_pair(schema, rec[ca], rec[cb])["rows"]
        if any(not r["outcome"].startswith("agree") for r in rows):
            if cid not in recs:
                return None
            if recs[cid].get("codings") != {c: rec[c]["round"] for c in rec}:
                return None
    return recs


def field_diff(field, x, y):
    if x["status"] not in KNOWN or y["status"] not in KNOWN:
        return None
    a, b = x["value"], y["value"]
    if field["type"] == "nominal":
        return float(a != b)
    sa, sb = set(a), set(b)
    return 1 - len(sa & sb) / len(sa | sb) if sa | sb else 0.0


def distance(left, right, schema, gate_cost=BASE_GATE):
    """Return observed distance, coverage, bounds and per-group coverage for two field dicts."""
    fields = {f["id"]: f for f in schema["fields"]}
    known = contribution = 0.0
    groups = {}
    for g in schema["groups"]:
        gw, fw = 1 / len(schema["groups"]), 1 / len(schema["groups"]) / len(g["fields"])
        gk = gc = 0.0
        if GATE in g["fields"]:
            x, y = left[GATE], right[GATE]
            if x["status"] in KNOWN and y["status"] in KNOWN:
                px, py = x["value"] == "present", y["value"] == "present"
                if px != py:
                    gk, gc = gw, gw * gate_cost
                elif not px:
                    gk = gw
                else:
                    gk = fw
                    for fid in DEPENDENTS:
                        d = field_diff(fields[fid], left[fid], right[fid])
                        if d is not None:
                            gk += fw
                            gc += fw * d
        else:
            for fid in g["fields"]:
                d = field_diff(fields[fid], left[fid], right[fid])
                if d is not None:
                    gk += fw
                    gc += fw * d
        groups[g["id"]] = round(gk / gw, 4)
        known += gk
        contribution += gc
    d_obs = contribution / known if known else None
    known = min(1.0, known)
    return {"d_obs": d_obs, "coverage": known, "bounds": [contribution, min(1.0, contribution + 1.0 - known)], "groups": groups}


def ranks(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def spearman(xs, ys):
    rx, ry = ranks(xs), ranks(ys)
    mx, my = statistics.fmean(rx), statistics.fmean(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return num / den if den else None


def _is_closed(config):
    return not any(e.get("evidence_kind") == "source_path" for e in config.get("evidence", []))


def compute(root=HERE, as_of=None, adjudication=None, schema=None, release_manifest=None, path_overrides=None):
    """`as_of` limits codings to rounds up to the named one; `adjudication` names an adjudication round whose
    records are loaded and whose referenced coding rounds select the codings (unless as_of is given).

    Codebook: an explicit `schema` (dict or registered version) wins; with `as_of` or `adjudication` the
    rounds are replayed under their own frozen codebook (schema_for_rounds), so a later fields.json does not
    leak into them; otherwise data/schema/fields.json. `release_manifest` (with `path_overrides`) computes
    from a frozen release instead of scanning folders: see compute_release."""
    if release_manifest is not None:
        if as_of is not None or adjudication is not None:
            raise ValueError("release_manifest fixes its own rounds; do not combine it with as_of or adjudication")
        return compute_release(release_manifest, root_dir=root if root is not HERE else None,
                               path_overrides=path_overrides, schema=schema)
    root = Path(root)
    if adjudication and as_of is None:
        as_of = adjudication_as_of(root, adjudication_records(root, adjudication))
        if as_of is None:
            raise ValueError(f"no adjudication records for round {adjudication!r}")
    codings = latest_codings(root, as_of)
    if schema is not None:
        schema = resolve_schema(root, schema)
    elif adjudication or as_of or codings:
        rounds = [r for r in (adjudication, as_of) if r] + sorted({rnd for rnd, _ in codings.values()})
        recs = adjudication_records(root, adjudication) if adjudication else None
        schema = schema_for_rounds(root, rounds, _recorded_versions(codings, recs))
    else:
        schema = load_json(root / "data" / "schema" / "fields.json")
    coders = common_coders(codings)
    configs = {p.stem: load_json(p) for p in (root / "data" / "configs").glob("*.json")}
    closed = {c for c, r in configs.items() if _is_closed(r)}
    adj = load_adjudications(root, codings, adjudication, schema=schema)
    if adjudication and adj is None:
        raise ValueError(f"adjudication round {adjudication!r} does not cover the codings up to {as_of!r}")
    variants = coders + ("agreed",) + (("adjudicated",) if adj is not None else ())
    return _assemble(schema, codings, coders, configs, closed, adj, variants, as_of, root)


def _assemble(schema, codings, coders, configs, closed, adj, variants, as_of, root):
    fields = {}
    for cid, (_, rec) in codings.items():
        ca, cb = list(rec)[:2]
        for c in coders:
            fields[cid, c] = rec[c]["fields"]
        fields[cid, "agreed"] = agreed(rec[ca]["fields"], rec[cb]["fields"], schema)
        if adj is not None:
            fields[cid, "adjudicated"] = adjudicated(rec[ca]["fields"], adj.get(cid))
    ids = sorted(codings)
    pairs = []
    for a, b in itertools.combinations(ids, 2):
        row = {"a": a, "b": b, "kind": {0: "open-open", 1: "mixed", 2: "closed-closed"}[(a in closed) + (b in closed)]}
        for v in variants:
            for g in GATE_COSTS:
                row[v, g] = distance(fields[a, v], fields[b, v], schema, g)
        pairs.append(row)
    return {"schema": schema, "codings": codings, "coders": coders, "configs": configs,
            "closed": closed, "ids": ids, "pairs": pairs, "variants": variants, "as_of": as_of,
            "root": Path(root)}


def compute_release(manifest_path, root_dir=None, path_overrides=None, schema=None, verify_hashes=True):
    """compute() on exactly the files a frozen release manifest lists (published_dataset), nothing scanned.

    Every listed config must load with both coders and its adjudication, under the manifest's codebook,
    with matching SHA-256; a missing, changed, extra or mixed-in file raises ValueError, and there is no
    fallback to the active folders. `path_overrides` says where archived files are now, e.g.
    {"data/codings/": "batches/recode-2/", "data/adjudications/": "batches/adjudication-2/adjudications/",
     "data/schema/fields.json": "batches/recode-2/fields-0.11.json"}. An explicit `schema` must carry the
    manifest's version."""
    import published_dataset as pd
    rel = pd.load_published_release(manifest_path, root_dir=root_dir, path_overrides=path_overrides,
                                    verify_hashes=verify_hashes)
    m, merged = rel["manifest"], rel["merged_records"]
    if root_dir is None:
        folder = Path(manifest_path).resolve().parent
        root_dir = folder.parent.parent if (folder.parent.name, folder.name) == ("data", "releases") else HERE
    frozen = rel["schema"]
    if schema is not None:
        schema = resolve_schema(root_dir, schema)
        if schema.get("schema_version") != m["schema_version"]:
            raise ValueError(f"release {m['release_id']} is frozen under {m['schema_version']}, "
                             f"not {schema.get('schema_version')}")
    else:
        schema = frozen
    coders = tuple(m["coders"])
    listed = [row["config_id"] for row in m["configs"]]
    expected = pd.RELEASES.get(m["release_id"], {}).get("counts", m["counts"])
    if len(listed) != expected["configs"] or sorted(merged) != sorted(listed):
        raise ValueError(f"release {m['release_id']}: {len(merged)} of {expected['configs']} configs loaded")
    codings, configs, adj = {}, {}, {}
    for cid in listed:
        rec = merged[cid]
        per_coder = {c: {**rec["codings"][c], "fields": {fid: copy.deepcopy(e["coders"][c])
                                                          for fid, e in rec["fields"].items()}}
                     for c in coders}
        rounds = {r.get("round") for r in per_coder.values()}
        if rounds != {m["round_id"]} or rec["adjudication"].get("round") != m["adjudication_id"]:
            raise ValueError(f"release {m['release_id']}: {cid} mixes rounds {sorted(map(str, rounds))}")
        versions = {r.get("codebook_version") for r in per_coder.values()} | {rec["adjudication"].get("codebook_version")}
        if versions != {m["schema_version"]}:
            raise ValueError(f"release {m['release_id']}: {cid} mixes codebooks {sorted(map(str, versions))}")
        codings[cid] = (m["round_id"], per_coder)
        configs[cid] = rec["config"]
        adj[cid] = {**rec["adjudication"],
                    "fields": {fid: e["adjudication"] for fid, e in rec["fields"].items() if e["adjudication"]}}
    closed = {c for c, r in configs.items() if _is_closed(r)}
    variants = coders + ("agreed", "adjudicated")
    res = _assemble(schema, codings, coders, configs, closed, adj, variants, m["round_id"], root_dir)
    res["release"] = {"release_id": m["release_id"], "adjudication_id": m["adjudication_id"],
                      "schema_version": m["schema_version"]}
    return res


def round_schema(root, name, recorded, schema, registry=None):
    """Codebook to compare one round under: `schema` (the run's codebook) while the round may be replayed
    under it, else the newest registered frozen copy of a version the round was coded under, so that an
    upgraded data/schema/fields.json is never silently applied to an archived round."""
    allowed = replay_versions([name], recorded)
    if not allowed or schema.get("schema_version") in allowed:
        return schema
    frozen = _frozen_from_registry(root, allowed, registry)
    if frozen is not None:
        return frozen
    raise ValueError(
        f"round {name!r} was coded under {' or '.join(allowed)}, cannot silently compare under "
        f"{schema.get('schema_version')!r} without a frozen codebook copy"
    )


def round_rows(res, root=None):
    """Inter-coder agreement per round, recomputed with compare_codings.compare_pair.

    One dict per round, in archived_rounds order and then data/codings (when non-empty, named after the
    round field of its first record). Codings whose round field differs from the round are skipped.
    Rates are fractions; closed and open are (mean or None, count); mean and agree_value_among_both_known
    are None when nothing was compared. `codebooks` are the versions the round's records name;
    `compared_under` is the codebook used (round_schema). `root` defaults to the run's own root."""
    from compare_codings import compare_pair
    root = Path(root if root is not None else res.get("root", HERE))
    schema, closed = res["schema"], res["closed"]
    registry = _registry(root)
    keep = set(rounds_up_to(root, res.get("as_of")))
    rounds = [(b.name, b) for b in archived_rounds(root) if b.name in keep]
    cur_dir = root / "data" / "codings"
    cur_coders = round_coders(cur_dir, root=root)
    if len(cur_coders) >= 2:
        current = sorted((cur_dir / cur_coders[0]).glob("*.json"))
        if current and load_json(current[0])["round"] in keep:
            rounds.append((load_json(current[0])["round"], cur_dir))
    mean = lambda xs: statistics.fmean(xs) if xs else None
    rows = []
    for name, base in rounds:
        coders = round_coders(base, name, root)
        if len(coders) < 2:
            continue
        ca, cb = coders[:2]
        rates, cl, op, av, bk, cbv = [], [], [], 0, 0, set()
        pairs = []
        for p in sorted((base / ca).glob("*.json")):
            other = base / cb / p.name
            if not other.exists():
                continue
            a, b = load_json(p), load_json(other)
            if a["round"] != name or b["round"] != name:
                continue
            pairs.append((p, a, b))
        recorded = sorted({r.get("codebook_version") for _, a, b in pairs for r in (a, b)} - {None})
        used = round_schema(root, name, recorded, schema, registry)
        for p, a, b in pairs:
            r = compare_pair(used, a, b)
            rates.append(r["agreement_rate"])
            (cl if p.stem in closed else op).append(r["agreement_rate"])
            av += r["outcomes"].get("agree_value", 0)
            bk += r["both_known"]
            cbv.add(a["codebook_version"])
        rows.append({"round": name, "codebooks": sorted(cbv), "compared_under": used.get("schema_version"),
                     "configs": len(rates), "mean": mean(rates),
                     "closed": (mean(cl), len(cl)), "open": (mean(op), len(op)),
                     "agree_value_among_both_known": av / bk if bk else None})
    return rows


def round_agreement(res, root=None):
    """round_rows laid out as a table."""
    pct = lambda x: "-" if x is None else f"{100 * x:.1f}%"
    m = lambda g: f"{pct(g[0])} ({g[1]})"
    out = ["round | codebook | configs | mean agreement | closed (n) | open (n) | agree-value among both-known"]
    for r in round_rows(res, root):
        out.append(f"{r['round']} | {', '.join(r['codebooks'])} | {r['configs']} | {pct(r['mean'])} | {m(r['closed'])} | {m(r['open'])} | {pct(r['agree_value_among_both_known'])}")
    return "\n".join(out)


def summarize(res, root=None):
    """Summary tables; the round table reads `root`, by default the folder `res` was computed from."""
    pairs, ids, closed, configs = res["pairs"], res["ids"], res["closed"], res["configs"]
    variants = res["variants"]
    coders = res.get("coders", CODERS)
    name = lambda c: f"{c[:3]} {configs[c]['product']}"
    pct = lambda x: f"{100 * x:.1f}%"
    root = Path(root if root is not None else res.get("root", HERE))
    out = ["## inter-coder agreement by round", round_agreement(res, root), ""]
    out.append(f"configs {len(ids)} (closed {len(closed & set(ids))}), pairs {len(pairs)}")
    rounds = {}
    for cid, (rnd, rec) in res["codings"].items():
        first_rec = next(iter(rec.values()))
        rounds.setdefault(rnd, []).append(first_rec["codebook_version"])
    out.append("codings used by round: " + ", ".join(f"{r} {len(v)} ({sorted(set(v))[0]})" for r, v in sorted(rounds.items())))

    out.append("\n## coverage (agreed, gate 0.75): median [min, max] by pair kind")
    for kind in ("open-open", "mixed", "closed-closed", None):
        sel = [p["agreed", BASE_GATE]["coverage"] for p in pairs if kind in (None, p["kind"])]
        if not sel:
            out.append(f"{kind or 'all'}: n=0 -")
        else:
            out.append(f"{kind or 'all'}: n={len(sel)} median {pct(statistics.median(sel))} [{pct(min(sel))}, {pct(max(sel))}]")
    for v in coders:
        sel = [p[v, BASE_GATE]["coverage"] for p in pairs]
        out.append(f"{v} alone: median coverage {pct(statistics.median(sel))}")

    out.append("\n## rank agreement of observed distances across pairs (Spearman)")
    def col(v, g, kind=None):
        return [p[v, g]["d_obs"] for p in pairs if kind in (None, p["kind"])]
    if len(coders) >= 2:
        c1, c2 = coders[:2]
        for kind in (None, "open-open", "mixed", "closed-closed"):
            o, g_, a = col(c1, BASE_GATE, kind), col(c2, BASE_GATE, kind), col("agreed", BASE_GATE, kind)
            if len(o) < 2:
                out.append(f"{kind or 'all'}: -")
            else:
                out.append(f"{kind or 'all'}: {c1}~{c2} {spearman(o, g_):.3f}, {c1}~agreed {spearman(o, a):.3f}, {c2}~agreed {spearman(g_, a):.3f}")
    for v in variants:
        out.append(f"gate cost, {v}: 0.5~0.75 {spearman(col(v, 0.5), col(v, 0.75)):.3f}, 0.75~1 {spearman(col(v, 0.75), col(v, 1.0)):.3f}, 0.5~1 {spearman(col(v, 0.5), col(v, 1.0)):.3f}")
    if len(coders) >= 2:
        c1, c2 = coders[:2]
        gap = [abs(p[c1, BASE_GATE]["d_obs"] - p[c2, BASE_GATE]["d_obs"]) for p in pairs]
        out.append(f"|d_{c1} - d_{c2}|: median {statistics.median(gap):.3f}, 90th pct {sorted(gap)[int(0.9 * len(gap))]:.3f}, max {max(gap):.3f}")

    def neighbours(v, cid, k=3):
        rows = [(p[v, BASE_GATE]["d_obs"], p["b"] if p["a"] == cid else p["a"], p[v, BASE_GATE]["coverage"])
                for p in pairs if cid in (p["a"], p["b"])]
        return sorted(rows)[:k]
    if len(coders) >= 2:
        c1, c2 = coders[:2]
        overlap = [len({n for _, n, _ in neighbours(c1, c)} & {n for _, n, _ in neighbours(c2, c)}) for c in ids]
        out.append(f"top-3 neighbours shared by {c1} and {c2}: mean {statistics.fmean(overlap):.2f} of 3; "
                   f"0 shared {overlap.count(0)}, 1 {overlap.count(1)}, 2 {overlap.count(2)}, 3 {overlap.count(3)}")
    if "adjudicated" in variants:
        out.append("\n## adjudicated coding (gate 0.75)")
        for kind in ("open-open", "mixed", "closed-closed", None):
            sel = [p["adjudicated", BASE_GATE]["coverage"] for p in pairs if kind in (None, p["kind"])]
            if not sel:
                out.append(f"coverage {kind or 'all'}: -")
            else:
                out.append(f"coverage {kind or 'all'}: median {pct(statistics.median(sel))} [{pct(min(sel))}, {pct(max(sel))}]")
        for kind in (None, "open-open", "mixed", "closed-closed"):
            j = col("adjudicated", BASE_GATE, kind)
            if len(j) < 2:
                out.append(f"Spearman {kind or 'all'}: -")
            else:
                parts = [f"~{c} {spearman(j, col(c, BASE_GATE, kind)):.3f}" for c in coders]
                parts.append(f"~agreed {spearman(j, col('agreed', BASE_GATE, kind)):.3f}")
                out.append(f"Spearman {kind or 'all'}: adjudicated" + ", ".join(parts))
        for v in coders:
            ov = [len({n for _, n, _ in neighbours("adjudicated", c)} & {n for _, n, _ in neighbours(v, c)}) for c in ids]
            out.append(f"top-3 neighbours shared by adjudicated and {v}: mean {statistics.fmean(ov):.2f} of 3; 3 shared {ov.count(3)}, 0 shared {ov.count(0)}")
        w = [p["adjudicated", BASE_GATE]["bounds"][1] - p["adjudicated", BASE_GATE]["bounds"][0] for p in pairs]
        out.append(f"bound width median {statistics.median(w):.3f}")

    best = "adjudicated" if "adjudicated" in variants else "agreed"
    suffix_hdr = f"; [{', '.join(f'{c} top-1' for c in coders)}]" if coders else ""
    out.append(f"\n## nearest neighbours ({best}, gate 0.75): d_obs / coverage{suffix_hdr}")
    for c in ids:
        nb = neighbours(best, c)
        tops = f"  [{', '.join(neighbours(v, c, 1)[0][1][:3] for v in coders)}]" if coders else ""
        out.append(f"{name(c)}{' (closed)' if c in closed else ''}: " + "; ".join(f"{n[:3]} {d:.2f}/{pct(cv)}" for d, n, cv in nb) + tops)

    out.append("\n## related pairs: rank of the partner among the others (1 = nearest), per coding")
    for a, b, why in RELATED:
        ca = next((c for c in ids if c.startswith(a)), None)
        cb = next((c for c in ids if c.startswith(b)), None)
        if ca is None or cb is None:
            out.append(f"{a}-{b} ({why}): not in scope")
            continue
        cells = []
        for v in variants:
            ds = sorted((p[v, BASE_GATE]["d_obs"], p["b"] if p["a"] == ca else p["a"]) for p in pairs if ca in (p["a"], p["b"]))
            r = 1 + sum(d < next(x for x, n in ds if n == cb) for d, _ in ds)
            row = next(p for p in pairs if {p["a"], p["b"]} == {ca, cb})[v, BASE_GATE]
            cells.append(f"{v} #{r} d={row['d_obs']:.2f} cov={pct(row['coverage'])}")
        out.append(f"{a}-{b} ({why}): " + "; ".join(cells))

    out.append("\n## diagnostics (gate 0.75)")
    for kind in ("open-open", "mixed", "closed-closed"):
        if not col(variants[0], BASE_GATE, kind):
            out.append(f"mean d_obs {kind}: -")
        else:
            out.append(f"mean d_obs {kind}: " + ", ".join(f"{v} {statistics.fmean(col(v, BASE_GATE, kind)):.3f}" for v in variants))
    for v in variants:
        sp = spearman([p[v, BASE_GATE]["coverage"] for p in pairs], col(v, BASE_GATE))
        out.append(f"{v}: Spearman(coverage, d_obs) {'-' if sp is None else f'{sp:.3f}'}")
    gids = [g["id"] for g in res["schema"]["groups"]]
    for label, sel in (("open", [c for c in ids if c not in closed]), ("closed", [c for c in ids if c in closed])):
        if not sel:
            out.append(f"agreed group coverage, pairs touching a {label} config: -")
            continue
        cov = {g: [] for g in gids}
        for c in sel:
            for p in pairs:
                if c in (p["a"], p["b"]):
                    for g in gids:
                        cov[g].append(p["agreed", BASE_GATE]["groups"][g])
        out.append(f"agreed group coverage, pairs touching a {label} config: " + " ".join(f"{g} {100 * statistics.fmean(cov[g]):.0f}" for g in gids))
    rnd = {c: res["codings"][c][0] for c in ids}
    for v in variants:
        same = [p[v, BASE_GATE]["d_obs"] for p in pairs if rnd[p["a"]] == rnd[p["b"]]]
        cross = [p[v, BASE_GATE]["d_obs"] for p in pairs if rnd[p["a"]] != rnd[p["b"]]]
        same_s = f"{statistics.fmean(same):.3f}" if same else "-"
        cross_s = f"{statistics.fmean(cross):.3f}" if cross else "-"
        out.append(f"{v}: same-round pairs n={len(same)} mean d {same_s}; cross-round n={len(cross)} mean d {cross_s}")
    oo = [p for p in pairs if p["kind"] == "open-open"]
    for v in variants:
        same = [p[v, BASE_GATE]["d_obs"] for p in oo if rnd[p["a"]] == rnd[p["b"]]]
        cross = [p[v, BASE_GATE]["d_obs"] for p in oo if rnd[p["a"]] != rnd[p["b"]]]
        same_s = f"{statistics.fmean(same):.3f}" if same else "-"
        cross_s = f"{statistics.fmean(cross):.3f}" if cross else "-"
        out.append(f"{v}, open-open only: same-round mean d {same_s} (n={len(same)}); cross-round {cross_s} (n={len(cross)})")

    d_all = [p["agreed", BASE_GATE]["d_obs"] for p in pairs]
    w = [p["agreed", BASE_GATE]["bounds"][1] - p["agreed", BASE_GATE]["bounds"][0] for p in pairs]
    out.append(f"\nagreed d_obs: median {statistics.median(d_all):.3f} [{min(d_all):.3f}, {max(d_all):.3f}]; bound width median {statistics.median(w):.3f}")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--as-of", metavar="ROUND", help="only codings from rounds up to and including ROUND (e.g. recode-1)")
    ap.add_argument("--adjudication", metavar="ROUND",
                    help="recompute with the records of adjudication ROUND (data/adjudications or "
                         "batches/ROUND/adjudications) and the coding rounds they reference")
    args = ap.parse_args()
    try:
        res = compute(as_of=args.as_of, adjudication=args.adjudication)
    except ValueError as e:
        ap.exit(2, f"trial_distance.py: {e}\n")
    print(summarize(res))
    if args.json:
        rows = [{"a": p["a"], "b": p["b"], "kind": p["kind"],
                 **{f"{v}@{g}": {k: (round(x, 4) if isinstance(x, float) else [round(y, 4) for y in x] if isinstance(x, list) else x)
                                 for k, x in p[v, g].items()} for v in res["variants"] for g in GATE_COSTS}} for p in res["pairs"]]
        Path(args.json).write_text(json.dumps({"note": "trial only; coder drafts plus one adjudication round; see batches/cross-batch.md and batches/adjudication-1.md", "pairs": rows},
                                              ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
