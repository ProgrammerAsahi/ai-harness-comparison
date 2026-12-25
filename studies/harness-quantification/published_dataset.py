#!/usr/bin/env python3
"""MIT. Read-only loader for a frozen release of the coded data, driven only by its manifest.

A release manifest (data/releases/<release_id>.json) lists every input file with its SHA-256. Loading
reads exactly those files: folders are never scanned and nothing falls back to "the latest codings", so
a missing, changed or mixed-in file is an error. When files move to an archive, the manifest stays as
it is and `path_overrides` says where they are now.

  python3 studies/harness-quantification/published_dataset.py --check-manifest   verify; writes nothing
  python3 studies/harness-quantification/published_dataset.py --write-manifest   generate a missing manifest
"""
import argparse
import copy
import hashlib
import json
import re
import sys
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.dont_write_bytecode = True  # the check must leave no trace, not even __pycache__
sys.path.insert(0, str(HERE))
import adjudicate as adj  # noqa: E402
import schema_registry as sr  # noqa: E402
import validate_data as vd  # noqa: E402

MANIFEST_VERSION = "release-manifest-0.1"
RELEASE_ID = "adjudication-2-0.11"
# What each known release is; a manifest carrying one of these ids must agree on every line.
RELEASES = {
    RELEASE_ID: {
        "round_id": "recode-2", "adjudication_id": "adjudication-2", "schema_version": "fields-0.11",
        "config_schema_version": "config-0.1", "coding_card_version": "coding-card-v12",
        "coders": ["gpt", "gemini"], "counts": {"configs": 52, "codings": 104, "adjudications": 52},
    },
}
CORE_FILES = {"schema": "data/schema/fields.json", "round_record": "data/rounds/{round_id}.json",
              "coding_card": "pilot/coding-card.md"}
HEADER_TEXT = ("release_id", "round_id", "adjudication_id", "schema_version", "config_schema_version",
               "coding_card_version")
MANIFEST_KEYS = {"manifest_version", *HEADER_TEXT, "coders", *CORE_FILES, "configs", "counts"}
ROW_KEYS = {"config_id", "short_code", "product_name", "config", "codings", "adjudication"}
SHA256 = re.compile(r"[0-9a-f]{64}")
_SHAPE_ERRORS = (KeyError, TypeError, AttributeError, IndexError)


def manifest_path_for(root_dir=HERE, release_id=RELEASE_ID):
    return Path(root_dir) / "data" / "releases" / f"{release_id}.json"


def _fail_if(errors):
    if errors:
        raise ValueError("\n".join(errors))


def _unique_keys(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError("duplicate object key")
    return out


def _parse_object(data, where):
    try:
        obj = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_keys)
    except ValueError as exc:
        raise ValueError(f"{where}: invalid JSON ({exc})") from exc
    if not isinstance(obj, dict):
        raise ValueError(f"{where}: expected a JSON object")
    return obj


def _read(path, where):
    try:
        return path.read_bytes()
    except OSError as exc:
        raise ValueError(f"{where}: cannot read file ({exc.strerror or type(exc).__name__})") from exc


def _is_inside(path):
    """A relative POSIX path that stays below the study folder."""
    if not isinstance(path, str) or not path or "\\" in path or ":" in path:
        return False
    p = PurePosixPath(path)
    return not p.is_absolute() and ".." not in p.parts


def _relocate(path, overrides):
    """Apply the most specific override: an exact path, or a folder prefix (on whole path segments)."""
    best = None
    for old, new in overrides.items():
        folder = old.rstrip("/") + "/"
        if path == old:
            return new
        if path.startswith(folder) and (best is None or len(folder) > len(best[0])):
            best = (folder, new)
    return path if best is None else best[1].rstrip("/") + "/" + path[len(best[0]):]


class _Files:
    """Reads manifest references below one study folder, checking hash and shape."""

    def __init__(self, root, overrides, verify_hashes):
        self.root, self.verify = Path(root), verify_hashes
        self.overrides = dict(overrides or {})
        for old, new in self.overrides.items():
            if not _is_inside(old) or not _is_inside(new):
                raise ValueError(f"path_overrides: {old!r} -> {new!r} must be relative paths inside the study folder")

    def data(self, ref, where):
        path = _relocate(ref["path"], self.overrides)
        where = f"{where}: {path}"
        data = _read(self.root / path, where)
        if self.verify:
            actual = hashlib.sha256(data).hexdigest()
            if actual != ref["sha256"]:
                raise ValueError(f"{where}: SHA-256 is {actual}, the manifest says {ref['sha256']}")
        return data

    def object(self, ref, where):
        return _parse_object(self.data(ref, where), f"{where}: {ref['path']}")


# ---------- manifest ----------

def _check_ref(ref, where, errors):
    if not isinstance(ref, dict) or set(ref) != {"path", "sha256"}:
        errors.append(f"{where}: needs exactly path and sha256")
    elif not _is_inside(ref["path"]):
        errors.append(f"{where}: path must be relative and stay inside the study folder")
    elif not isinstance(ref["sha256"], str) or not SHA256.fullmatch(ref["sha256"]):
        errors.append(f"{where}: sha256 must be 64 lowercase hex digits")


def _check_manifest(m):
    """Raise ValueError unless the manifest is complete and consistent in itself."""
    if set(m) != MANIFEST_KEYS:
        raise ValueError(f"manifest: missing keys {sorted(MANIFEST_KEYS - set(m))}, "
                         f"unknown keys {sorted(set(m) - MANIFEST_KEYS)}")
    errors = []
    if m["manifest_version"] != MANIFEST_VERSION:
        errors.append(f"manifest: manifest_version must be {MANIFEST_VERSION}")
    for key in HEADER_TEXT:
        if not vd._is_str(m[key]):
            errors.append(f"manifest: {key} must be non-empty text")
    coders = m["coders"]
    if not (isinstance(coders, list) and len(coders) == 2 and all(vd._is_str(c) for c in coders)
            and coders[0] != coders[1]):
        errors.append("manifest: coders must be an ordered pair of two different coder ids")
    if not isinstance(m["configs"], list) or not m["configs"]:
        errors.append("manifest: configs must be a non-empty list")
    _fail_if(errors)
    for key, value in RELEASES.get(m["release_id"], {}).items():
        if m[key] != value:
            errors.append(f"manifest: {key} of release {m['release_id']} must be {value!r}, got {m[key]!r}")
    for key in CORE_FILES:
        _check_ref(m[key], f"manifest.{key}", errors)
    for i, row in enumerate(m["configs"]):
        where = f"manifest.configs[{i}]"
        if not isinstance(row, dict) or set(row) != ROW_KEYS:
            errors.append(f"{where}: keys must be exactly {sorted(ROW_KEYS)}")
            continue
        for key in ("config_id", "short_code", "product_name"):
            if not vd._is_str(row[key]):
                errors.append(f"{where}: {key} must be non-empty text")
        where = f"{where} {row['config_id']}"
        _check_ref(row["config"], f"{where}.config", errors)
        _check_ref(row["adjudication"], f"{where}.adjudication", errors)
        if not isinstance(row["codings"], dict) or set(row["codings"]) != set(coders):
            errors.append(f"{where}: codings must be given for exactly {coders}")
        else:
            for c in coders:
                _check_ref(row["codings"][c], f"{where}.codings.{c}", errors)
    _fail_if(errors)
    for key in ("config_id", "short_code"):
        values = [row[key] for row in m["configs"]]
        repeated = sorted({v for v in values if values.count(v) > 1})
        if repeated:
            errors.append(f"manifest: duplicate {key} {repeated}")
    ids = [row["config_id"] for row in m["configs"]]
    if ids != sorted(ids):
        errors.append("manifest: configs must be sorted by config_id")
    counts = {"configs": len(ids), "codings": len(ids) * len(coders), "adjudications": len(ids)}
    if m["counts"] != counts:
        errors.append(f"manifest: counts say {m['counts']}, but the entries are {counts}")
    _fail_if(errors)


# ---------- contents ----------

def _expect(rec, wanted, where, errors):
    for key, value in wanted.items():
        if rec.get(key) != value:
            errors.append(f"{where}: {key} must be {value!r}, got {rec.get(key)!r}")


def _check_round_record(rec, m, errors):
    where = f"round record {m['round_id']}"
    _expect(rec, {"round": m["round_id"], "codebook_version": m["schema_version"], "synthetic": False}, where, errors)
    try:
        coders = [c["id"] for c in rec["coders"]]
        tools = sorted((t["config_id"], t["tool_id"]) for t in rec["tools"])
    except _SHAPE_ERRORS:
        errors.append(f"{where}: malformed coders or tools")
        return
    if coders != m["coders"]:
        errors.append(f"{where}: coders are {coders}, the manifest says {m['coders']}")
    listed = [(row["config_id"], row["short_code"]) for row in m["configs"]]
    if tools != listed:
        errors.append(f"{where}: tools and manifest configs differ: {sorted(set(tools) ^ set(listed))}")


def _check_coding(rec, coder, cid, m, ctx, errors):
    where = f"codings/{coder}/{cid}"
    _expect(rec, {"schema_version": vd.CODING_SCHEMA, "codebook_version": m["schema_version"], "synthetic": False,
                  "round": m["round_id"], "config_id": cid}, where, errors)
    who = rec.get("coder") if isinstance(rec.get("coder"), dict) else {}
    _expect(who, {"id": coder, "prompt_version": m["coding_card_version"]}, f"{where}.coder", errors)
    fields = rec.get("fields")
    if not isinstance(fields, dict) or set(fields) != set(ctx.fields):
        errors.append(f"{where}: fields must be exactly the {len(ctx.fields)} codebook fields")
        return
    for fid, field in ctx.fields.items():
        e = fields[fid]
        if not isinstance(e, dict) or not {"status", "value"} <= set(e):
            errors.append(f"{where}.{fid}: needs status and value")
            continue
        adj.check_light(field, e["status"], e["value"], e.get("unknown_reason"), ctx, f"{where}.{fid}", errors)
        vd.check_facets(field, e, f"{where}.{fid}", errors)


def _load_config(row, m, files, ctx, errors):
    """(config, {coder: coding}, adjudication) of one manifest row; None after recording any error."""
    cid, start = row["config_id"], len(errors)
    refs = {"config": row["config"], **{c: row["codings"][c] for c in m["coders"]}, "adjudication": row["adjudication"]}
    recs = {}
    for name, ref in refs.items():
        try:
            recs[name] = files.object(ref, f"{cid} {name}")
        except ValueError as exc:
            errors.append(str(exc))
    if len(errors) > start:
        return None
    config, record = recs["config"], recs["adjudication"]
    pair = {c: recs[c] for c in m["coders"]}  # in manifest order: the first coder is the base of the merge
    try:
        wanted = {"schema_version": m["config_schema_version"], "config_id": cid, "tool_id": row["short_code"],
                  "synthetic": False}
        if files.verify:  # the exact frozen bytes must carry the frozen name; a later rename may not
            wanted["product"] = row["product_name"]
        _expect(config, wanted, f"configs/{cid}", errors)
        for coder, rec in pair.items():
            _check_coding(rec, coder, cid, m, ctx, errors)
        _expect(record, {"round": m["adjudication_id"], "config_id": cid, "codebook_version": m["schema_version"],
                         "codings": {c: m["round_id"] for c in m["coders"]}}, f"adjudications/{cid}", errors)
        if len(errors) == start:
            errors += adj.check_adjudication(record, {cid: (m["round_id"], pair)}, ctx)
    except _SHAPE_ERRORS as exc:
        errors.append(f"{cid}: malformed record ({type(exc).__name__}: {exc})")
    return None if len(errors) > start else (config, pair, record)


# ---------- views ----------

def _merged_record(row, config, pair, record, field_ids):
    """Everything known about one config after adjudication, down to both coders' own entries.

    Per field: `source` is "agreed" or the adjudicated choice (a coder id or "neither"). Agreed fields take
    unknown_reason and confidence from the first coder, as adjudicate.merged_fields does for the value;
    "neither" is a reading no coder gave, so it has no confidence."""
    first = next(iter(pair))
    merged = adj.merged_fields(pair[first], record, pair=pair)
    fields = {}
    for fid in field_ids:
        decision = record["fields"].get(fid)
        source = decision["choice"] if decision else "agreed"
        base = None if source == "neither" else pair[first if source == "agreed" else source]["fields"][fid]
        fields[fid] = {
            "status": merged[fid]["status"],
            "value": merged[fid]["value"],
            "unknown_reason": (decision or base).get("unknown_reason"),
            "facets": merged[fid].get("facets"),
            "source": source,
            "confidence": base.get("confidence") if base else None,
            "coders": {c: rec["fields"][fid] for c, rec in pair.items()},
            "adjudication": decision,
            "facet_adjudication": (record.get("facets") or {}).get(fid),
        }
    return copy.deepcopy({
        "config_id": row["config_id"], "short_code": row["short_code"], "product_name": row["product_name"],
        "config": config,
        "codings": {c: {k: v for k, v in rec.items() if k != "fields"} for c, rec in pair.items()},
        "adjudication": {k: v for k, v in record.items() if k not in ("fields", "facets")},
        "fields": fields,
    })


def _projection(record):
    """Main status and value only, in the shape trial_distance.distance() takes under "fields"."""
    return {**{k: record[k] for k in ("config_id", "short_code", "product_name")},
            "fields": {fid: {"status": e["status"], "value": copy.deepcopy(e["value"])}
                       for fid, e in record["fields"].items()}}


def _load(manifest, root, path_overrides, verify_hashes):
    _check_manifest(manifest)
    files = _Files(root, path_overrides, verify_hashes)
    errors, core = [], {}
    for key, read in (("schema", files.object), ("round_record", files.object), ("coding_card", files.data)):
        try:
            core[key] = read(manifest[key], key)
        except ValueError as exc:
            errors.append(str(exc))
    ctx = None
    if "schema" in core:
        schema = core["schema"]
        _expect(schema, {"schema_version": manifest["schema_version"]}, "schema", errors)
        try:
            ctx = SimpleNamespace(schema=schema, fields={f["id"]: f for f in schema["fields"]}, enums=schema["enums"])
        except _SHAPE_ERRORS:
            errors.append("schema: malformed fields or enums")
    if "round_record" in core:
        _check_round_record(core["round_record"], manifest, errors)
    if "coding_card" in core:
        title = core["coding_card"].decode("utf-8", errors="replace").split("\n", 1)[0]
        if manifest["coding_card_version"] not in re.findall(r"coding-card-v[0-9]+", title):
            errors.append(f"coding_card: the title does not name {manifest['coding_card_version']}")
    if ctx is None:
        _fail_if(errors)
    loaded = [(row, _load_config(row, manifest, files, ctx, errors)) for row in manifest["configs"]]
    _fail_if(errors)
    merged = {row["config_id"]: _merged_record(row, *parts, ctx.fields) for row, parts in loaded}
    return {"manifest": manifest, "schema": core["schema"], "merged_records": merged,
            "distance_projection": {cid: _projection(rec) for cid, rec in merged.items()}}


def load_published_release(manifest_path, root_dir=None, path_overrides=None, verify_hashes=True):
    """Load and verify one frozen release. Any missing, changed or mismatched input raises ValueError.

    root_dir        study folder the manifest paths are relative to; by default the one holding the
                    manifest when it sits in <study>/data/releases/, else this file's folder
    path_overrides  {old: new} for files that have moved; keys are exact paths or folder prefixes and the
                    longest match wins, e.g. {"data/codings/": "batches/recode-2/"}
    verify_hashes   False skips only the SHA-256 comparison, never the presence and identity checks

    Returns a dict with "manifest", "schema" and two separate views keyed by config_id:
    "merged_records" (full record, see _merged_record) and "distance_projection" (main status and value;
    known, known_absent and unknown stay distinct)."""
    path = Path(manifest_path)
    if root_dir is None:
        folder = path.resolve().parent
        root_dir = folder.parent.parent if (folder.parent.name, folder.name) == ("data", "releases") else HERE
    return _load(_parse_object(_read(path, str(path)), path.name), root_dir, path_overrides, verify_hashes)


# ---------- explicit generation ----------

def build_release_manifest(root_dir=HERE, release_id=RELEASE_ID, path_overrides=None):
    """Build and fully verify the manifest of a known release. Returns it; writes nothing.

    By default reads the live layout; pass path_overrides (same exact/prefix mapping as
    load_published_release, e.g. {"data/schema/fields.json": "batches/recode-2/fields-0.11.json",
    "data/codings/": "batches/recode-2/", "data/adjudications/": "batches/adjudication-2/adjudications/"})
    to generate a manifest pointing at archived Phase B locations without touching active data/.
    """
    if release_id not in RELEASES:
        raise ValueError(f"unknown release {release_id!r}; known: {sorted(RELEASES)}")
    root, spec = Path(root_dir), RELEASES[release_id]
    sr.admit_round_schema("published_release", spec["round_id"], spec["schema_version"], sr.load_registry(root))
    overrides = dict(path_overrides or {})
    for old, new in overrides.items():
        if not _is_inside(old) or not _is_inside(new):
            raise ValueError(f"path_overrides: {old!r} -> {new!r} must be relative paths inside the study folder")

    def ref(default_path):
        actual = _relocate(default_path, overrides) if overrides else default_path
        if not _is_inside(actual):
            raise ValueError(f"path override must stay inside study root: {actual!r}")
        return {"path": actual, "sha256": hashlib.sha256(_read(root / actual, actual)).hexdigest()}

    core = {key: ref(path.format(round_id=spec["round_id"])) for key, path in CORE_FILES.items()}
    round_path = core["round_record"]["path"]
    record = _parse_object(_read(root / round_path, round_path), round_path)
    rows = []
    try:
        for cid in sorted(t["config_id"] for t in record["tools"]):
            path = f"data/configs/{cid}.json"
            config_ref = ref(path)
            config = _parse_object(_read(root / config_ref["path"], config_ref["path"]), config_ref["path"])
            rows.append({"config_id": cid, "short_code": config["tool_id"], "product_name": config["product"],
                         "config": config_ref,
                         "codings": {c: ref(f"data/codings/{c}/{cid}.json") for c in spec["coders"]},
                         "adjudication": ref(f"data/adjudications/{cid}.json")})
    except _SHAPE_ERRORS as exc:
        raise ValueError(f"cannot list the release: malformed round or config record ({exc!r})") from exc
    header = {k: v for k, v in spec.items() if k != "counts"}
    manifest = copy.deepcopy({"manifest_version": MANIFEST_VERSION, "release_id": release_id, **header, **core,
                              "configs": rows, "counts": spec["counts"]})
    _load(manifest, root, None, True)
    return manifest


def manifest_text(manifest):
    return json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"


def write_release_manifest(root_dir=HERE, release_id=RELEASE_ID):
    """Generate and store a manifest. A frozen one is never replaced by different content."""
    path, text = manifest_path_for(root_dir, release_id), manifest_text(build_release_manifest(root_dir, release_id))
    if path.exists():
        if path.read_bytes() != text.encode("utf-8"):
            raise ValueError(f"{path.name}: already frozen with different content; not overwritten")
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check-manifest", action="store_true", help=f"verify release {RELEASE_ID}; writes nothing")
    mode.add_argument("--write-manifest", action="store_true", help="generate the manifest; never replaces a different one")
    args = ap.parse_args(argv)
    try:
        if args.write_manifest:
            print(f"written: {write_release_manifest().relative_to(HERE).as_posix()}")
            return 0
        counts = load_published_release(manifest_path_for(), root_dir=HERE)["manifest"]["counts"]
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"{RELEASE_ID}: OK ({counts['configs']} configs, {counts['codings']} codings, "
          f"{counts['adjudications']} adjudications)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
