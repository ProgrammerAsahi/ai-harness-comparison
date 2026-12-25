#!/usr/bin/env python3
"""MIT. Build offline Harness Quantification Explorer (Matrix + Pairwise Diff) from committed data/.

Reads:
  - studies/harness-quantification/data/schema/fields.json
  - studies/harness-quantification/data/configs/*.json
  - studies/harness-quantification/data/codings/{gpt,gemini}/*.json
  - studies/harness-quantification/data/adjudications/*.json
  - research/quantification-explorer-math.mjs
  - research/quantification-explorer.css
  - research/quantification-explorer.js
  - research/report-theme.js

Writes:
  - studies/harness-quantification/explorer-core.js
  - studies/harness-quantification/explorer-data/<code.lower()>.js (52 files)
  - studies/harness-quantification/explorer.html
  - studies/harness-quantification/explorer-manifest.json
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STUDY = ROOT / "studies" / "harness-quantification"
sys.path.insert(0, str(STUDY))

import adjudicate as adj  # noqa: E402
import published_dataset as pd_mod  # noqa: E402
import trial_distance as td  # noqa: E402
import validate_data as vd  # noqa: E402

FOCUS_FACETS = {
    "F01": ["secondary_modes"],
    "F12": ["hard_stop", "soft_notice"],
    "F21": ["default_edit", "default_command", "default_outside_write", "default_network"],
    "F23": ["prompt_only"],
}

UNKNOWN_REASON_LABELS = {
    "closed_source": "闭源未公开",
    "not_found": "材料未提及",
    "conflicting_sources": "资料冲突",
    "version_unclear": "版本不清",
    "vocabulary_gap": "词表未覆盖",
}

SETTLED_LABELS = {
    "coders_agree": "双编码一致",
    "readers_agree": "一二读一致",
    "third_reader": "第三读者裁决",
    "lead": "负责人跨配置统一",
}

URL_PREFIX_RE = re.compile(r"^(https?://[^/]+/(?:[^/]+/){2,4})")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def compact_schema(schema: dict) -> dict:
    """Keep only labels, descriptions, types, and facet specs needed by the explorer UI."""
    groups = [{"id": g["id"], "name": g["name"], "fields": list(g["fields"])} for g in schema["groups"]]
    fields = []
    for f in schema["fields"]:
        vocab = {v["id"]: v["label"] for v in f.get("vocabulary", [])}
        facets = []
        for fc in f.get("facets", []):
            f_vocab = {}
            if isinstance(fc.get("vocabulary"), list):
                for item in fc["vocabulary"]:
                    if isinstance(item, dict) and "id" in item:
                        f_vocab[item["id"]] = item.get("label", item["id"])
                    elif isinstance(item, str):
                        f_vocab[item] = vocab.get(item, item)
            facets.append({
                "id": fc["id"],
                "label": fc.get("label", fc["id"]),
                "type": fc.get("type", "set"),
                "optional": bool(fc.get("optional")),
                "vocab": f_vocab,
            })
        fields.append({
            "id": f["id"],
            "group": f["group"],
            "question": f["question"],
            "type": f["type"],
            "absent_value": f.get("absent_value"),
            "vocab": vocab,
            "facets": facets,
            "hint": f.get("coding_hint", ""),
        })
    return {
        "schema_version": schema["schema_version"],
        "groups": groups,
        "fields": fields,
        "unknown_reasons": UNKNOWN_REASON_LABELS,
        "settled_labels": SETTLED_LABELS,
        "focus_facets": FOCUS_FACETS,
        "related_pairs": [{"a": a, "b": b, "why": why} for a, b, why in td.RELATED],
    }


def _manifest_entries(manifest_path, *, root_dir=None, path_overrides=None):
    """Load and verify a frozen release manifest and return (ctx, [(cid, cfg_path, g_path, m_path, a_path)])."""
    mpath = Path(manifest_path)
    if root_dir is None:
        folder = mpath.resolve().parent
        root = folder.parent.parent if (folder.parent.name, folder.name) == ("data", "releases") else STUDY
    else:
        root = Path(root_dir)
    rel = pd_mod.load_published_release(mpath, root_dir=root, path_overrides=path_overrides)
    manifest = rel["manifest"]
    if set(manifest["coders"]) != {"gpt", "gemini"}:
        raise RuntimeError(f"Explorer requires gpt/gemini coders, got {manifest['coders']!r}")
    overrides = dict(path_overrides or {})

    def resolve(rel_path):
        actual = pd_mod._relocate(rel_path, overrides) if overrides else rel_path
        return root / actual

    ctx = vd.Context(rel["schema"])
    entries = []
    for row in sorted(manifest["configs"], key=lambda r: r["config_id"]):
        cid = row["config_id"]
        entries.append((
            cid,
            resolve(row["config"]["path"]),
            resolve(row["codings"]["gpt"]["path"]),
            resolve(row["codings"]["gemini"]["path"]),
            resolve(row["adjudication"]["path"]),
        ))
    return ctx, entries


def build_records(
    ctx: vd.Context = None,
    *,
    configs_dir=None,
    codings_dir=None,
    adjudications_dir=None,
    manifest_path=None,
    root_dir=None,
    path_overrides=None,
    _entries=None,
):
    if _entries is not None:
        entries = _entries
        if ctx is None:
            raise ValueError("ctx is required when _entries is supplied")
    else:
        use_manifest = manifest_path is not None or (
            ctx is None and configs_dir is None and codings_dir is None and adjudications_dir is None
        )
        if use_manifest:
            if any(x is not None for x in (configs_dir, codings_dir, adjudications_dir)):
                raise ValueError("cannot combine manifest_path with explicit configs_dir/codings_dir/adjudications_dir")
            mpath = Path(manifest_path) if manifest_path is not None else pd_mod.manifest_path_for(root_dir or STUDY)
            manifest_ctx, entries = _manifest_entries(mpath, root_dir=root_dir, path_overrides=path_overrides)
            if ctx is None:
                ctx = manifest_ctx
        else:
            if ctx is None:
                ctx = vd.Context()
            cfg_dir = Path(configs_dir) if configs_dir is not None else (STUDY / "data" / "configs")
            cod_dir = Path(codings_dir) if codings_dir is not None else (STUDY / "data" / "codings")
            adj_dir = Path(adjudications_dir) if adjudications_dir is not None else (STUDY / "data" / "adjudications")
            entries = [
                (p.stem, p, cod_dir / "gpt" / f"{p.stem}.json", cod_dir / "gemini" / f"{p.stem}.json", adj_dir / f"{p.stem}.json")
                for p in sorted(cfg_dir.glob("*.json"))
            ]

    core_records = []
    evidence_by_code = {}
    round_name = None
    adj_round = None
    adj_date = None
    seen_codes = {}
    for cid, *_ in entries:
        code = cid.split("__")[0]
        if code in seen_codes:
            raise RuntimeError(f"Duplicate short code {code!r}: {seen_codes[code]} and {cid}")
        seen_codes[code] = cid

    for cid, p, g_path, m_path, a_path in entries:
        code = cid.split("__")[0]
        cfg = json.loads(p.read_text(encoding="utf-8"))
        if cfg.get("synthetic") is True:
            raise RuntimeError(f"Refusing to export synthetic config {cid}")

        if not (g_path.exists() and m_path.exists() and a_path.exists()):
            raise RuntimeError(f"Missing coding or adjudication for {cid}")

        g = json.loads(g_path.read_text(encoding="utf-8"))
        m = json.loads(m_path.read_text(encoding="utf-8"))
        ad = json.loads(a_path.read_text(encoding="utf-8"))
        for rec_obj, label in ((g, "gpt"), (m, "gemini"), (ad, "adj")):
            if rec_obj.get("synthetic") is True:
                raise RuntimeError(f"Refusing to export synthetic {label} record for {cid}")
            rec_ver = rec_obj.get("codebook_version")
            if rec_ver is not None and rec_ver != ctx.schema["schema_version"]:
                raise RuntimeError(
                    f"Codebook version mismatch for {cid} ({label}): {rec_ver!r} != {ctx.schema['schema_version']!r}"
                )

        round_name = round_name or g.get("round")
        adj_round = adj_round or ad.get("round")
        adj_date = max(adj_date or "", ad.get("adjudicated_at", ""))

        merged = adj.merged_fields(g, ad, pair={"gpt": g, "gemini": m})
        closed = vd.is_closed_config(cfg)

        # Collect advisory lint findings per field on the chosen coder's entry
        lint_gpt = {}
        for msg in vd.lint_coding(g, cfg, code, ctx):
            mm = re.search(r"\.(F\d{2})(?:\.|\:)", msg)
            if mm:
                lint_gpt.setdefault(mm.group(1), []).append(msg)
        lint_gem = {}
        for msg in vd.lint_coding(m, cfg, code, ctx):
            mm = re.search(r"\.(F\d{2})(?:\.|\:)", msg)
            if mm:
                lint_gem.setdefault(mm.group(1), []).append(msg)

        # URL prefix dedup table for this config's lazy evidence file
        prefixes = []
        prefix_idx = {}

        def pack_url(url: str):
            if not url:
                return ""
            m_pre = URL_PREFIX_RE.match(url)
            if not m_pre:
                return url
            pre = m_pre.group(1)
            if pre not in prefix_idx:
                prefix_idx[pre] = len(prefixes)
                prefixes.append(pre)
            return [prefix_idx[pre], url[len(pre):]]

        fields_core = {}
        fields_ev = {}
        known_count = 0

        for f in ctx.schema["fields"]:
            fid = f["id"]
            mv = merged[fid]
            if mv["status"] in ("known", "known_absent"):
                known_count += 1
            ae = ad["fields"].get(fid)
            af = (ad.get("facets") or {}).get(fid) or {}

            if ae:
                choice = ae["choice"]
                settled = ae["settled_by"]
                ur = ae.get("unknown_reason")
                rat = ae.get("rationale", "")
                aev = ae.get("evidence", "")
                if choice == "gpt":
                    src_e = g["fields"][fid]
                    lint_hits = lint_gpt.get(fid, [])
                elif choice == "gemini":
                    src_e = m["fields"][fid]
                    lint_hits = lint_gem.get(fid, [])
                else:
                    src_e = g["fields"][fid]
                    lint_hits = []
            else:
                choice = "agreed"
                settled = "coders_agree"
                src_e = g["fields"][fid]
                ur = src_e.get("unknown_reason")
                rat = ""
                aev = ""
                lint_hits = sorted(set(lint_gpt.get(fid, []) + lint_gem.get(fid, [])))

            facets_clean = mv.get("facets")
            if isinstance(facets_clean, dict):
                # Keep non-empty facets + explicit nulls for required facets
                facets_clean = {k: v for k, v in facets_clean.items()}
            facet_meta = {}
            for fc_id, fe in af.items():
                facet_meta[fc_id] = {
                    "c": fe["choice"],
                    "sb": fe["settled_by"],
                    "r": fe.get("rationale", ""),
                    "ae": fe.get("evidence", ""),
                }

            entry_core = {
                "s": mv["status"],
                "v": mv.get("value"),
                "c": choice,
                "sb": settled,
                # 'neither' settles on a value no coder gave, so no coder confidence applies to it
                "cf": None if choice == "neither" else src_e.get("confidence"),
            }
            if ur:
                entry_core["ur"] = ur
            if facets_clean:
                entry_core["f"] = facets_clean
            if rat:
                entry_core["r"] = rat
            if aev:
                entry_core["ae"] = aev
            if facet_meta:
                entry_core["fm"] = facet_meta
            if lint_hits:
                entry_core["ln"] = lint_hits
            fields_core[fid] = entry_core

            # Lazy evidence payload: include chosen coder's value_note + evidence cards
            # If coders agreed, keep GPT's note & cards (plus Gemini's note only if materially different)
            cards = []
            for card in (src_e.get("evidence") or []):
                cards.append({
                    "k": card.get("evidence_kind", ""),
                    "u": pack_url(card.get("source_url", "")),
                    "l": card.get("locator", ""),
                    "ln": card.get("lines", ""),
                    "dt": card.get("retrieved_at", ""),
                    "nt": card.get("note", ""),
                })
            ev_rec = {
                "n": src_e.get("value_note", ""),
                "ev": cards,
            }
            if choice == "neither":
                # For 'neither', include both coders' notes so reader can compare full context
                ev_rec["n_gpt"] = g["fields"][fid].get("value_note", "")
                ev_rec["n_gem"] = m["fields"][fid].get("value_note", "")
                gem_cards = []
                for card in (m["fields"][fid].get("evidence") or []):
                    gem_cards.append({
                        "k": card.get("evidence_kind", ""),
                        "u": pack_url(card.get("source_url", "")),
                        "l": card.get("locator", ""),
                        "ln": card.get("lines", ""),
                        "dt": card.get("retrieved_at", ""),
                        "nt": card.get("note", ""),
                    })
                ev_rec["ev_gem"] = gem_cards
            fields_ev[fid] = ev_rec

        profile_href = f"../../read/{code.lower()}.html"
        if not (ROOT / "read" / f"{code.lower()}.html").exists():
            raise RuntimeError(f"Expected profile page missing: read/{code.lower()}.html")

        core_records.append({
            "id": cid,
            "code": code,
            "group": code[0],
            "product": cfg.get("product", code),
            "ver": cfg.get("version_or_commit", ""),
            "entry": cfg.get("entrypoint", ""),
            "perm": cfg.get("permission_mode", ""),
            "os": cfg.get("operating_system", ""),
            "closed": closed,
            "known": known_count,
            "profile": profile_href,
            "prem": cfg.get("environment_premises", {}),
            "readers": ad.get("readers", {}),
            "fields": fields_core,
        })
        evidence_by_code[code] = {
            "code": code,
            "id": cid,
            "prefixes": prefixes,
            "fields": fields_ev,
        }

    meta = {
        "coding_round": round_name,
        "adjudication_round": adj_round,
        "adjudicated_at": adj_date,
        "codebook_version": ctx.schema["schema_version"],
        "config_count": len(core_records),
        "closed_count": sum(1 for r in core_records if r["closed"]),
        "synthetic": False,
    }
    return meta, core_records, evidence_by_code


def strip_esm_exports(js_text: str) -> str:
    """Convert pure ESM math module into classic inline script compatible with file://."""
    return re.sub(r"^export\s+(?=(?:const|function|let|var)\b)", "", js_text, flags=re.M)


def render_html(css: str, theme_js: str, math_js: str, app_js: str, meta: dict) -> str:
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="description" content="AI Harness 架构量化研究：52 个本地配置证据矩阵、两工具结构差异展开与场景硬约束/自定义权重筛选页（fields-0.11，recode-2 + adjudication-2）。">
<title>证据矩阵、两工具差异与场景筛选｜AI Harness 量化方法研究</title>
<script>{theme_js}</script>
<style>{css}</style>
</head>
<body>
<a class="skip" href="#app-main">跳到主内容</a>
<header class="topbar">
  <div class="brand-wrap">
    <a class="brand" href="index.html">HARNESS / 证据浏览器</a>
    <span class="brand-sub">{meta["config_count"]} 个本地配置 · {meta["codebook_version"]} · {meta["coding_round"]} + {meta["adjudication_round"]}</span>
  </div>
  <div class="tabs" role="tablist" aria-label="浏览视图">
    <button type="button" class="tab-btn" id="tab-matrix" role="tab" aria-selected="true" aria-controls="view-matrix" tabindex="0">证据矩阵</button>
    <button type="button" class="tab-btn" id="tab-compare" role="tab" aria-selected="false" aria-controls="view-compare" tabindex="-1">两工具对比</button>
    <button type="button" class="tab-btn" id="tab-scenario" role="tab" aria-selected="false" aria-controls="view-scenario" tabindex="-1">场景筛选</button>
  </div>
  <div class="top-actions">
    <a href="index.html">← 方法报告</a>
    <a href="../../index.html">主报告</a>
    <button type="button" id="theme-toggle">切换主题</button>
  </div>
</header>

<main class="container" id="app-main" tabindex="-1">
  <div class="notice" role="note">
    <strong>阅读边界（非产品评分、非推荐排行榜）：</strong>本页面展示 52 个固定版本本地配置在 <code>{meta["codebook_version"]}</code> 下的架构机制核对结果（开源读固定提交源码快照，闭源读官方文档推断；未安装或运行任何产品）。所有结构差异度 <code>d_obs</code> 必须连同<strong>证据覆盖率</strong>与<strong>理论上下界 [d_min, d_max]</strong> 一起阅读。
    <div class="meta-row">
      <span>双编码：<code>{meta["coding_round"]}</code>（GPT-6.2 Sol × Gemini 4 Hydrogen）</span>
      <span>第三方裁决：<code>{meta["adjudication_round"]}</code>（{meta["adjudicated_at"]} 定稿）</span>
      <span>开源有源码：{meta["config_count"] - meta["closed_count"]} 个 · 纯闭源文档：{meta["closed_count"]} 个</span>
    </div>
  </div>

  <section id="view-matrix" role="tabpanel" aria-labelledby="tab-matrix">
    <div class="controls" aria-label="矩阵筛选">
      <div class="ctrl grow">
        <label for="mx-search">搜索配置、字段或取值标签</label>
        <input id="mx-search" type="search" placeholder="例如：Claude、工作树、container、F23">
      </div>
      <div class="ctrl">
        <label for="mx-cat">工具分组</label>
        <select id="mx-cat">
          <option value="ALL">全部（52）</option>
          <option value="A">A 终端与开放代理</option>
          <option value="B">B 编辑器与商业工作台</option>
          <option value="C">C 个人助理与知识台</option>
          <option value="D">D 工作流与研究框架</option>
        </select>
      </div>
      <div class="ctrl">
        <label for="mx-src">证据可见性</label>
        <select id="mx-src">
          <option value="ALL">全部</option>
          <option value="open">有源码快照（38）</option>
          <option value="closed">纯闭源文档（14）</option>
        </select>
      </div>
      <div class="ctrl">
        <label for="mx-group">字段大维度</label>
        <select id="mx-group"><option value="ALL">全部九组（36 字段）</option></select>
      </div>
      <div class="ctrl">
        <label for="mx-hl">高亮状态</label>
        <select id="mx-hl">
          <option value="NONE">不高亮过滤</option>
          <option value="unknown">仅高亮未知（unknown）</option>
          <option value="adjudicated">仅高亮经裁决分歧项</option>
          <option value="lead">仅高亮负责人统一（lead）</option>
          <option value="unresolved">仅高亮含疑似成员</option>
        </select>
      </div>
      <div class="ctrl">
        <label for="mx-sort">行排序方式</label>
        <select id="mx-sort">
          <option value="code">按编号（A→D）</option>
          <option value="known">按已知字段数降序</option>
        </select>
      </div>
      <label class="ctrl-check"><input type="checkbox" id="mx-facets"> 显示重点子维度（不计距离）</label>
    </div>

    <div class="legend">
      <div class="legend-items">
        <span class="chip chip-known">已知存在</span>
        <span class="chip chip-absent">已知不存在（无）</span>
        <span class="chip chip-unk">未知（含原因）</span>
        <span class="chip chip-na">不适用</span>
        <span>点击任意单元格查看裁决理由与原始源码／文档证据卡</span>
      </div>
      <div id="mx-count" role="status" aria-live="polite"></div>
    </div>

    <div class="matrix-wrap" tabindex="0" aria-label="52 配置 36 字段证据矩阵">
      <table class="matrix" id="mx-table"></table>
    </div>
  </section>

  <section id="view-compare" role="tabpanel" aria-labelledby="tab-compare" hidden>
    <div class="compare-pickers">
      <div class="picker-col">
        <label for="cmp-a">参照配置 A</label>
        <select id="cmp-a"></select>
        <div class="picker-meta" id="cmp-a-meta"></div>
      </div>
      <div class="swap-wrap">
        <button type="button" id="cmp-swap" title="互换配置 A 与 B">⇄ 互换</button>
      </div>
      <div class="picker-col">
        <label for="cmp-b">对照配置 B</label>
        <select id="cmp-b"></select>
        <div class="picker-meta" id="cmp-b-meta"></div>
      </div>
    </div>

    <div class="neighbours-bar">
      <div class="neighbours-head">
        <span><strong>配置 A 的结构最近邻（Top-5，按当前门控代价）</strong>：点选可快速载入对照</span>
        <span style="color:var(--muted);font-size:12px">结构相近不等于功能等价或推荐排序；请连同覆盖率与上下界判断</span>
      </div>
      <div class="neighbours-list" id="cmp-neighbours"></div>
    </div>

    <div class="summary-grid" id="cmp-summary"></div>

    <div class="chart-card">
      <h2>九大维度差异分解（固定预算贡献与组内覆盖率）</h2>
      <p class="chart-sub">每组权重均为 1/9（≈11.1%）；进度条表示该组对总差异的固定预算贡献，点击任一维度可跳至下方对应字段。</p>
      <div class="group-bars" id="cmp-bars"></div>
    </div>

    <div class="diff-toolbar">
      <div class="diff-filters" role="group" aria-label="差异筛选">
        <button type="button" class="pill-btn" data-filter="diff" aria-pressed="true">仅看存在差异</button>
        <button type="button" class="pill-btn" data-filter="unknown" aria-pressed="false">仅看涉及未知</button>
        <button type="button" class="pill-btn" data-filter="all" aria-pressed="false">全部 36 字段</button>
      </div>
      <div id="cmp-diff-count" role="status" aria-live="polite" style="font-size:13px;color:var(--muted)"></div>
    </div>

    <div class="diff-table-wrap">
      <table class="diff-table" id="cmp-table"></table>
    </div>
  </section>

  <section id="view-scenario" role="tabpanel" aria-labelledby="tab-scenario" hidden>
    <div class="sc-panel">
      <div class="sc-panel-head">
        <div>
          <h2>第一步：选择参考场景预设或自定硬约束</h2>
          <p class="chart-sub">对应方法报告第 9.3–9.4 节：先按硬约束将 52 个配置分成「满足全部」「含未知项待核实」「明确不满足」三栏——未知字段绝不当作满足，也不静默淘汰。以下预设仅作探索起点，不代表项目推荐权重。</p>
        </div>
        <button type="button" id="sc-clear-constraints">清空全部硬约束</button>
      </div>
      <div class="sc-presets" id="sc-presets" role="group" aria-label="场景预设"></div>
      <div class="sc-preset-desc" id="sc-preset-desc"></div>
      <div class="sc-constraints-grid" id="sc-constraints"></div>
    </div>

    <div class="sc-panel">
      <div class="sc-panel-head">
        <div>
          <h2>第二步（可选）：自定义九大维度权重与参照配置</h2>
          <p class="chart-sub">对应方法报告第 9.5–9.6 节：选定一个参照配置后，系统按你的自定义维度权重重算结构差异度 <code>d_w</code>，并与九组等权基线 <code>d_eq</code> 并列显示变化幅度（用于观察权重敏感性，<strong>不是产品评分或优劣排行榜</strong>）。</p>
        </div>
        <div class="sc-head-actions">
          <button type="button" id="sc-reset-weights">重置九组等权</button>
          <button type="button" id="sc-export">导出本次筛选记录（JSON）</button>
        </div>
      </div>

      <div class="sc-ref-row">
        <div class="ctrl grow">
          <label for="sc-ref">参照配置（选填：用于按自定义权重比较结构相近度）</label>
          <select id="sc-ref">
            <option value="">不设参照（仅按硬约束分三栏，按配置编号排列）</option>
          </select>
        </div>
        <div class="ctrl">
          <label>G 组门控代价（F25 分歧时）</label>
          <div class="gate-btns" id="sc-gate-btns" role="group" aria-label="场景视图门控代价"></div>
        </div>
      </div>

      <div class="sc-weights-grid" id="sc-weights"></div>
      <div class="sc-weight-warn" id="sc-weight-warn" role="alert" hidden>当前九组权重总和为 0，无法计算加权结构差异；请将至少一个维度的权重调为 1 以上。</div>
    </div>

    <div class="sc-summary-bar" id="sc-summary"></div>
    <div id="sc-buckets"></div>
  </section>

  <footer>
    ProgrammerAsahi · 数据与分析说明 <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>；程序代码 MIT；第三方源码与文档保留原权利。<br>
    <a href="index.html">方法报告</a> · <a href="batches/adjudication-2.md">adjudication-2 批次记录</a> · <a href="batches/explanatory-coverage.md">解释覆盖表</a> · <a href="README.md">复算与维护说明</a>
  </footer>
</main>

<div class="drawer-backdrop" id="drawer-backdrop" hidden></div>
<aside class="drawer" id="drawer" role="dialog" aria-modal="true" aria-labelledby="drawer-title" hidden>
  <div class="drawer-head">
    <div>
      <h2 id="drawer-title">证据详情</h2>
      <div id="drawer-sub" style="font-size:12.5px;color:var(--muted);margin-top:2px"></div>
    </div>
    <button type="button" id="drawer-close" aria-label="关闭证据抽屉">✕ 关闭</button>
  </div>
  <div class="drawer-body" id="drawer-body"></div>
</aside>

<script src="explorer-core.js"></script>
<script>
{math_js}
</script>
<script>
{app_js}
</script>
</body>
</html>
"""


def _verify_staged_bundle(stage_dir: Path, manifest: dict):
    html_bytes = (stage_dir / "explorer.html").read_bytes()
    core_bytes = (stage_dir / "explorer-core.js").read_bytes()
    if not html_bytes or hashlib.sha256(html_bytes).hexdigest() != manifest["html_sha256"]:
        raise RuntimeError("Staged explorer.html failed hash check")
    if not core_bytes or hashlib.sha256(core_bytes).hexdigest() != manifest["core_sha256"]:
        raise RuntimeError("Staged explorer-core.js failed hash check")
    ev_stage = stage_dir / "explorer-data"
    actual_ev = sorted(p.name for p in ev_stage.glob("*.js"))
    expected_ev = sorted(manifest["evidence_manifest"])
    if actual_ev != expected_ev:
        raise RuntimeError(f"Staged evidence files mismatch: {len(actual_ev)} vs {len(expected_ev)}")
    for fname, info in manifest["evidence_manifest"].items():
        data = (ev_stage / fname).read_bytes()
        if not data or len(data) != info["bytes"] or hashlib.sha256(data).hexdigest() != info["sha256"]:
            raise RuntimeError(f"Staged evidence file {fname} failed hash check")


def write_explorer_bundle(
    output_dir=None,
    *,
    ctx=None,
    schema_path=None,
    configs_dir=None,
    codings_dir=None,
    adjudications_dir=None,
    manifest_path=None,
    root_dir=None,
    path_overrides=None,
    stage_hook=None,
):
    """Build and atomically swap explorer artefacts; any failure leaves output_dir untouched.

    By default (when no explicit schema/directory overrides are given) loads inputs from the frozen
    published release manifest so Phase B archival and fields-0.12 promotion never divert a 0.11
    explorer rebuild onto active data/.
    """
    out_dir = Path(output_dir) if output_dir is not None else STUDY
    explicit_dirs = any(x is not None for x in (configs_dir, codings_dir, adjudications_dir))
    use_manifest = manifest_path is not None or (
        ctx is None and schema_path is None and not explicit_dirs
    )
    if use_manifest:
        if schema_path is not None or explicit_dirs:
            raise ValueError("cannot combine manifest_path with explicit schema_path or directory overrides")
        mpath = Path(manifest_path) if manifest_path is not None else pd_mod.manifest_path_for(root_dir or STUDY)
        manifest_ctx, entries = _manifest_entries(mpath, root_dir=root_dir, path_overrides=path_overrides)
        if ctx is None:
            ctx = manifest_ctx
        meta, core_records, evidence_by_code = build_records(ctx, _entries=entries)
    else:
        if ctx is None:
            if schema_path is not None:
                ctx = vd.Context(json.loads(Path(schema_path).read_text(encoding="utf-8")))
            else:
                ctx = vd.Context()
        meta, core_records, evidence_by_code = build_records(
            ctx,
            configs_dir=configs_dir,
            codings_dir=codings_dir,
            adjudications_dir=adjudications_dir,
        )
    if not core_records:
        raise RuntimeError("Refusing to write explorer bundle with 0 configs")
    record_codes = [r["code"] for r in core_records]
    if len(set(record_codes)) != len(record_codes) or set(record_codes) != set(evidence_by_code):
        raise RuntimeError("Core records and evidence bundles are not 1-to-1")

    schema_compact = compact_schema(ctx.schema)
    core_payload = {
        "meta": meta,
        "schema": schema_compact,
        "records": core_records,
    }
    core_js = "window.__QUANT_CORE__=" + json.dumps(core_payload, ensure_ascii=False, separators=(",", ":")) + ";\n"

    css = (ROOT / "research" / "quantification-explorer.css").read_text(encoding="utf-8")
    theme_js = (ROOT / "research" / "report-theme.js").read_text(encoding="utf-8")
    math_js = strip_esm_exports((ROOT / "research" / "quantification-explorer-math.mjs").read_text(encoding="utf-8"))
    app_js = (ROOT / "research" / "quantification-explorer.js").read_text(encoding="utf-8")
    html = render_html(css, theme_js, math_js, app_js, meta)

    out_dir.mkdir(parents=True, exist_ok=True)
    stage_dir = Path(tempfile.mkdtemp(prefix=".explorer-stage-", dir=out_dir))
    backup_dir = Path(tempfile.mkdtemp(prefix=".explorer-bak-", dir=out_dir))
    targets = ("explorer-data", "explorer-core.js", "explorer.html", "explorer-manifest.json")
    backed_up = []
    placed = []
    try:
        ev_stage = stage_dir / "explorer-data"
        ev_stage.mkdir()
        ev_manifest = {}
        for code, ev_obj in sorted(evidence_by_code.items()):
            fname = f"{code.lower()}.js"
            js_body = (
                "window.__QUANT_EV__=window.__QUANT_EV__||{};"
                f"window.__QUANT_EV__[{json.dumps(code)}]="
                + json.dumps(ev_obj, ensure_ascii=False, separators=(",", ":"))
                + ";\n"
            )
            (ev_stage / fname).write_text(js_body, encoding="utf-8")
            ev_manifest[fname] = {"bytes": len(js_body.encode("utf-8")), "sha256": sha256_text(js_body)}

        (stage_dir / "explorer-core.js").write_text(core_js, encoding="utf-8")
        (stage_dir / "explorer.html").write_text(html, encoding="utf-8")
        manifest = {
            "meta": meta,
            "html_bytes": len(html.encode("utf-8")),
            "html_sha256": sha256_text(html),
            "core_bytes": len(core_js.encode("utf-8")),
            "core_sha256": sha256_text(core_js),
            "evidence_files": len(ev_manifest),
            "evidence_total_bytes": sum(v["bytes"] for v in ev_manifest.values()),
            "evidence_manifest": ev_manifest,
        }
        (stage_dir / "explorer-manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        _verify_staged_bundle(stage_dir, manifest)
        if stage_hook is not None:
            stage_hook(stage_dir)

        for name in targets:
            dst = out_dir / name
            if dst.exists():
                os.replace(dst, backup_dir / name)
                backed_up.append(name)
            os.replace(stage_dir / name, dst)
            placed.append(name)
        shutil.rmtree(backup_dir, ignore_errors=True)
        return manifest
    except BaseException:
        for name in reversed(placed):
            dst = out_dir / name
            if dst.is_dir():
                shutil.rmtree(dst, ignore_errors=True)
            elif dst.exists():
                dst.unlink(missing_ok=True)
        for name in reversed(backed_up):
            bak = backup_dir / name
            dst = out_dir / name
            if bak.exists():
                if dst.is_dir():
                    shutil.rmtree(dst, ignore_errors=True)
                elif dst.exists():
                    dst.unlink(missing_ok=True)
                os.replace(bak, dst)
        raise
    finally:
        if stage_dir.exists():
            shutil.rmtree(stage_dir, ignore_errors=True)
        if backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build offline Harness Quantification Explorer.")
    ap.add_argument("--manifest", default=None, help="Frozen release manifest JSON (default when no dirs given)")
    ap.add_argument("--root-dir", default=None, help="Study root directory for resolving manifest paths")
    ap.add_argument("--schema", default=None, help="Explicit codebook JSON path")
    ap.add_argument("--configs-dir", default=None, help="Explicit configs directory")
    ap.add_argument("--codings-dir", default=None, help="Explicit codings directory (contains gpt/ and gemini/)")
    ap.add_argument("--adjudications-dir", default=None, help="Explicit adjudications directory")
    ap.add_argument("--output-dir", default=None, help="Explicit output directory")
    args = ap.parse_args(argv)

    manifest = write_explorer_bundle(
        output_dir=args.output_dir,
        schema_path=args.schema,
        configs_dir=args.configs_dir,
        codings_dir=args.codings_dir,
        adjudications_dir=args.adjudications_dir,
        manifest_path=args.manifest,
        root_dir=args.root_dir,
    )
    meta = manifest["meta"]
    print(
        f"Built quantification explorer: {meta['config_count']} configs, "
        f"core={manifest['core_bytes']/1024:.1f} KiB, "
        f"html={manifest['html_bytes']/1024:.1f} KiB, "
        f"evidence={manifest['evidence_files']} files ({manifest['evidence_total_bytes']/1024:.1f} KiB total)"
    )


if __name__ == "__main__":
    main()
