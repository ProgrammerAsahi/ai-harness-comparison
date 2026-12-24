#!/usr/bin/env python3
"""MIT. Registry of every fields-* codebook in the study, and which version each kind of round may use.

Codebooks are found by location and indexed by their inner schema_version, never by file name:
  active      data/schema/fields.json          the only one a new round may use
  candidate   data/schema/fields-*.json        drafts; never selected as active
  historical  batches/*/fields-*.json          copies archived with a finished round
  pilot       pilot/*/fields-*.json            pilot rounds; these numbers stay taken

Identical copies of one version are merged; the same number with different content is an error.
Everything here only reads files, and only below the study folder it is given.
"""
import copy
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
ACTIVE, CANDIDATE, HISTORICAL, PILOT = ROLES = ("active", "candidate", "historical", "pilot")
ROLE_GLOBS = ((ACTIVE, "data/schema/fields.json"), (CANDIDATE, "data/schema/fields-*.json"),
              (HISTORICAL, "batches/*/fields-*.json"), (PILOT, "pilot/*/fields-*.json"))
VERSION = re.compile(r"fields-(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")

# Numbers used by finished rounds. They stay taken even in a copy of the study without these files;
# fields-0.2 in particular belongs to pilot/round1, although older drafts use it as a name for a later codebook.
TAKEN_VERSIONS = {"fields-0.2": PILOT, "fields-0.3": PILOT, "fields-0.4": PILOT,
                  "fields-0.5": HISTORICAL, "fields-0.6": HISTORICAL, "fields-0.7": HISTORICAL,
                  "fields-0.8": HISTORICAL, "fields-0.9": HISTORICAL, "fields-0.10": HISTORICAL}

# round -> versions its records were really coded (or adjudicated) under
HISTORICAL_ROUNDS = {
    "pilot-1": ("fields-0.2", "fields-0.3"), "pilot-2": ("fields-0.4",),
    "batch-1": ("fields-0.5",), "batch-2": ("fields-0.6",), "batch-3": ("fields-0.7",),
    "batch-4": ("fields-0.8",), "batch-5": ("fields-0.9",),
    "recode-1": ("fields-0.10",), "adjudication-1": ("fields-0.10",),
    "recode-2": ("fields-0.11",), "adjudication-2": ("fields-0.11",),
}
# Known exception 1: the scope records data/rounds/<round>.json of these rounds were carried forward and
# name fields-0.11, although the codings are older. A replay may therefore name either version.
SCOPE_RECORD_VERSION = "fields-0.11"
SCOPE_RECORD_ROUNDS = ("pilot-1", "pilot-2", "batch-1", "batch-2", "batch-3", "batch-4", "batch-5", "recode-1")
# Known exception 2: 52 configs but 51 records, because the coders had no disagreement on D03.
ADJUDICATION_COVERAGE = {"adjudication-1": {"configs": 52, "records": 51}}

PUBLISHED_ROUNDS = {"recode-2": "fields-0.11", "adjudication-2": "fields-0.11"}
PURPOSES = ("historical_replay", "published_release", "new_round")

N_GROUPS, N_FIELDS = 9, 36
# A group's budget is 1/9 split evenly over its fields, so membership fixes it; explicit keys are compared too.
GROUP_KEYS = ("question", "fields", "budget", "weight")
FIELD_KEYS = ("group", "question", "type", "condition", "conditional", "absent_value", "levels", "range", "unit",
              "budget", "weight")
_MISSING = object()


def parse_schema_version(version: object) -> tuple[int, int]:
    """'fields-0.12' -> (0, 12), so that versions compare as numbers. ValueError for anything else."""
    m = VERSION.fullmatch(version) if isinstance(version, str) else None
    if m is None:
        raise ValueError(f"schema version must look like 'fields-0.12', got {version!r}")
    return int(m[1]), int(m[2])


def canonical_sha256(schema) -> str:
    """Hash of the JSON content; layout and key order do not matter."""
    text = json.dumps(schema, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class SchemaEntry:
    """One codebook version: its content hash, and every role and path (relative to the study) it was found at."""
    schema_version: str
    sha256: str
    roles: tuple
    paths: tuple
    schema: dict

    @property
    def is_released(self):
        """Active or archived with a finished round, as opposed to a mere draft."""
        return bool(set(self.roles) - {CANDIDATE})


class SchemaRegistry:
    """Codebooks by inner version (`by_version`) and by canonical content hash (`by_sha256`)."""

    def __init__(self, entries):
        self.by_version = {e.schema_version: e for e in sorted(entries, key=lambda e: parse_schema_version(e.schema_version))}
        self.by_sha256 = {e.sha256: e for e in self.by_version.values()}
        active = [e for e in self.by_version.values() if ACTIVE in e.roles]
        if len(active) != 1:
            raise ValueError(f"expected exactly one active codebook, found {[e.schema_version for e in active]}")
        self.active = active[0]

    def get(self, version) -> SchemaEntry:
        parse_schema_version(version)
        if version not in self.by_version:
            raise ValueError(f"{version} is not registered; known versions: {', '.join(self.by_version)}")
        return self.by_version[version]

    def schema(self, version) -> dict:
        """A private copy of one codebook."""
        return copy.deepcopy(self.get(version).schema)

    def with_role(self, role):
        if role not in ROLES:
            raise ValueError(f"role must be one of {ROLES}, got {role!r}")
        return [e for e in self.by_version.values() if role in e.roles]


def load_registry(base_dir=HERE) -> SchemaRegistry:
    """Read every codebook below `base_dir` (a study folder). ValueError on any conflict."""
    base = Path(base_dir)
    found = {}
    for role, pattern in ROLE_GLOBS:
        for p in sorted(base.glob(pattern)):
            rel = p.relative_to(base).as_posix()
            try:
                schema = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise ValueError(f"{rel}: unreadable codebook ({exc})") from exc
            if not isinstance(schema, dict):
                raise ValueError(f"{rel}: a codebook must be a JSON object")
            try:
                parse_schema_version(schema.get("schema_version"))
            except ValueError as exc:
                raise ValueError(f"{rel}: {exc}") from exc
            found.setdefault(schema["schema_version"], []).append((role, rel, canonical_sha256(schema), schema))
    entries = []
    for version, items in found.items():
        if len({sha for _, _, sha, _ in items}) > 1:
            raise ValueError(f"{version}: same version, different content: "
                             + ", ".join(f"{rel} ({sha[:12]})" for _, rel, sha, _ in items))
        roles = tuple(r for r in ROLES if any(r == role for role, *_ in items))
        paths = tuple(rel for _, rel, _, _ in items)
        taken = TAKEN_VERSIONS.get(version) or next((r for r in (PILOT, HISTORICAL) if r in roles), None)
        if CANDIDATE in roles and ACTIVE not in roles and taken:
            raise ValueError(f"{version}: a candidate cannot reuse a number taken by a {taken} codebook ({', '.join(paths)})")
        entries.append(SchemaEntry(version, items[0][2], roles, paths, items[0][3]))
    return SchemaRegistry(entries)


def _by_id(schema, key, label, errors):
    """(ids in order, id -> item) for the groups or fields of a codebook."""
    items = schema.get(key)
    if not isinstance(items, list) or not all(isinstance(x, dict) and isinstance(x.get("id"), str) for x in items):
        errors.append(f"{label}: {key} must be a list of objects with an id")
        return [], {}
    ids = [x["id"] for x in items]
    if len(set(ids)) != len(ids):
        errors.append(f"{label}: duplicate ids in {key}")
    return ids, {x["id"]: x for x in items}


def _vocabulary_ids(field):
    vocab = field.get("vocabulary", [])
    if not isinstance(vocab, list) or not all(isinstance(v, dict) and isinstance(v.get("id"), str) for v in vocab):
        return None
    return sorted(v["id"] for v in vocab)


def check_candidate_invariance(active_schema: dict, candidate_schema: dict, registry=None) -> list[str]:
    """Ways in which a candidate breaks the main structure of the active codebook; [] when it does not.

    Definitions, vocabulary criteria and facets may change. With `registry`, the numbers of all pilot
    and historical codebooks registered there count as taken, besides TAKEN_VERSIONS."""
    if not isinstance(active_schema, dict) or not isinstance(candidate_schema, dict):
        return ["active and candidate codebooks must both be objects"]
    errors = []
    old, new = active_schema.get("schema_version"), candidate_schema.get("schema_version")
    try:
        if parse_schema_version(new) <= parse_schema_version(old):
            errors.append(f"schema_version: candidate {new} must be greater than active {old}")
        taken = dict(TAKEN_VERSIONS)
        for e in registry.by_version.values() if registry is not None else ():
            taken.update({e.schema_version: r for r in (HISTORICAL, PILOT) if r in e.roles})
        if new in taken:
            errors.append(f"schema_version: {new} is taken by a {taken[new]} codebook")
    except ValueError as exc:
        errors.append(f"schema_version: {exc}")

    for key, size, attributes in (("groups", N_GROUPS, GROUP_KEYS), ("fields", N_FIELDS, FIELD_KEYS)):
        a_ids, a_items = _by_id(active_schema, key, "active", errors)
        c_ids, c_items = _by_id(candidate_schema, key, "candidate", errors)
        for label, ids in (("active", a_ids), ("candidate", c_ids)):
            if len(ids) != size:
                errors.append(f"{label}: expected {size} {key}, found {len(ids)}")
        if a_ids != c_ids:
            errors.append(f"{key}: ids or order changed (removed {sorted(set(a_ids) - set(c_ids))}, "
                          f"added {sorted(set(c_ids) - set(a_ids))})")
        for item_id in (i for i in a_ids if i in c_items):
            a, c = a_items[item_id], c_items[item_id]
            for name in attributes:
                if a.get(name, _MISSING) != c.get(name, _MISSING):
                    errors.append(f"{key}.{item_id}: {name} changed")
            if key == "fields" and (_vocabulary_ids(c) is None or _vocabulary_ids(a) != _vocabulary_ids(c)):
                errors.append(f"{key}.{item_id}: vocabulary ids changed")
    # the gate of group G decides how that group's budget is split
    if active_schema.get("conditional_groups") != candidate_schema.get("conditional_groups"):
        errors.append("conditional_groups: gate, dependents or budget split changed")
    return errors


def admit_round_schema(purpose: str, round_id: str, schema_version: str, registry) -> None:
    """Return None when `round_id` may use `schema_version` for `purpose`; ValueError otherwise.

    historical_replay  a finished round, under the version it was coded with (or the one its scope record names)
    published_release  a frozen release, under exactly its published version, active or archived
    new_round          a round not run before, under the active codebook only"""
    if purpose not in PURPOSES:
        raise ValueError(f"purpose must be one of {PURPOSES}, got {purpose!r}")
    if not isinstance(round_id, str) or not round_id.strip():
        raise ValueError(f"round_id must be a non-empty string, got {round_id!r}")
    if not isinstance(registry, SchemaRegistry):
        raise ValueError("registry must come from load_registry()")
    where = f"{purpose} {round_id}"
    version = parse_schema_version(schema_version)

    if purpose == "new_round":
        active = registry.active.schema_version
        if round_id in HISTORICAL_ROUNDS:
            raise ValueError(f"{where}: this round is finished; use historical_replay or published_release")
        if schema_version == active:
            return
        if version < parse_schema_version(active):
            raise ValueError(f"{where}: {schema_version} is a downgrade from the active {active}")
        registry.get(schema_version)  # unregistered versions stop here
        raise ValueError(f"{where}: {schema_version} is a candidate that has not been promoted; the active version is {active}")

    if purpose == "published_release":
        allowed = (PUBLISHED_ROUNDS[round_id],) if round_id in PUBLISHED_ROUNDS else ()
    else:
        allowed = HISTORICAL_ROUNDS.get(round_id, ())
        if round_id in SCOPE_RECORD_ROUNDS:
            allowed += (SCOPE_RECORD_VERSION,)
    if not allowed:
        raise ValueError(f"{where}: unknown round for this purpose")
    if schema_version not in allowed:
        raise ValueError(f"{where}: expected {' or '.join(allowed)}, got {schema_version}")
    if not registry.get(schema_version).is_released:
        raise ValueError(f"{where}: {schema_version} is registered only as a candidate")
