#!/usr/bin/env python3
"""MIT. Offline checks for the independent methodology study."""
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "studies/harness-quantification"


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.links, self.remote_assets = [], [], []
        self.tables = self.figures = self.sections = 0
        self.stack = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.append(a["id"])
        if tag == "a" and "href" in a:
            self.links.append(a["href"])
        if tag in {"img", "script", "iframe"} and a.get("src", "").startswith(("https:", "http:", "//")):
            self.remote_assets.append(a["src"])
        rel_tokens = set((a.get("rel") or "").lower().split())
        if tag == "link" and "stylesheet" in rel_tokens:
            href = (a.get("href") or "").strip()
            if href.lower().startswith(("https:", "http:", "//")):
                self.remote_assets.append(href)
        self.tables += tag == "table"
        self.figures += tag == "figure"
        self.sections += tag == "section"


def check(issues, condition, message):
    if not condition:
        issues.append(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def parse_html(page):
    """Collect HTML structure without accessing the filesystem."""
    parser = Page()
    parser.feed(page)
    return parser


def missing_fragment(target, fragment):
    """True if a link to an existing HTML file names an id that the file does not have."""
    if not fragment or target.suffix.lower() != ".html" or not target.is_file():
        return False
    # The explorer's hash is its view router (parseRouteHash), not a DOM id.
    if target.name == "explorer.html" and re.match(r"(matrix|compare|scenario)($|[&=])", fragment):
        return False
    return fragment not in parse_html(target.read_text(encoding="utf-8")).ids


def candidate_fields(markdown):
    body = markdown.split("<!-- REFERENCES:GENERATED -->")[0]
    return re.findall(r"^\| (F\d{2}) \|", body, re.M)


def check_content(page, markdown, manifest):
    """Check the supplied report texts and manifest without reading files."""
    issues = []
    parser = parse_html(page)
    check(issues, sha(page.encode()) == manifest["html_sha256"], "Stale HTML manifest")
    check(issues, sha(markdown.encode()) == manifest["markdown_sha256"], "Stale Markdown manifest")
    check(issues, not parser.remote_assets, f"Remote reading dependencies: {parser.remote_assets}")
    check(issues, not re.search(r"@import|url\(\s*['\"]?https?://", page), "Remote CSS dependency")
    check(issues, all(count == 1 for count in Counter(parser.ids).values()), "Duplicate HTML id")
    body = markdown.split("<!-- REFERENCES:GENERATED -->")[0]
    check(issues, len(re.findall(r"^\*\*\d{2} · ", body, re.M)) == 40, "Related-work catalogue changed: review stated count")
    fields = candidate_fields(markdown)
    check(issues, fields == [f"F{i:02}" for i in range(1, 37)], "Candidate field order or coverage mismatch")
    check(issues, parser.sections == manifest["chapter_count"] == 18, "Chapter count mismatch")
    check(issues, parser.figures == len(manifest["figures"]) == 6, "Figure count mismatch")
    check(issues, "全部为虚构" in page and "没有运行这些产品" in page, "Missing synthetic / non-execution boundary")
    check(issues, not re.search(r"\[S\d{2}\]", page), "Unrendered source reference")
    check(issues, not re.search(r"[\uE200-\uE2FF]", page), "Internal web citation artifact")
    return issues


def check_sources(sources, root):
    """Check source metadata and any available cache files under root."""
    issues = []
    cached, manifest_only, excerpt_only = 0, 0, 0
    for source in sources:
        if source.get("commit"):
            check(issues, bool(re.fullmatch(r"[0-9a-f]{40}", source["commit"])), f"Invalid commit: {source['id']}")
        check(issues, bool(source.get("reading_scope")), f"Missing reading scope: {source['id']}")
        if source.get("status") == "indexed_excerpt_only":
            excerpt_only += 1
            continue
        if source.get("sha256") and source.get("cache_file"):
            path = root / source["cache_file"]
            if path.exists():
                check(issues, sha(path.read_bytes()) == source["sha256"], f"Cache hash mismatch: {source['id']}")
                cached += 1
            else:
                manifest_only += 1
        else:
            issues.append(f"Missing source hash or explicit limitation: {source['id']}")

    return issues, cached, manifest_only, excerpt_only


def diagram_visual_status(record):
    """Describe the recorded SVG review; main verifies its file hashes."""
    if record is None:
        return "Not recorded"
    return "Six light-mode SVG thumbnails reviewed; hashes matched. See diagram-visual-check.json; no HTML browser rendering."


def browser_visual_status(record, manifest):
    """Describe whether the browser review covers the current HTML."""
    status = "Not performed for this HTML revision"
    if record is not None:
        if record["html_sha256"] == manifest["html_sha256"]:
            return "Published page spot-checked in Chrome, desktop light/dark and narrow formula layout; see browser-visual-check.json for exact scope"
        status += "; an older inspection is retained in browser-visual-check.json"
    return status


def check_explorer(dir_path, root):
    """Check offline quantification explorer artifacts, hashes, links, and privacy boundaries."""
    issues = []
    manifest_path = dir_path / "explorer-manifest.json"
    html_path = dir_path / "explorer.html"
    core_path = dir_path / "explorer-core.js"
    ev_dir = dir_path / "explorer-data"
    if not (manifest_path.exists() and html_path.exists() and core_path.exists() and ev_dir.is_dir()):
        return ["Missing explorer artifacts (run npm run build:study)"], None

    ex_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    html_text = html_path.read_text(encoding="utf-8")
    core_text = core_path.read_text(encoding="utf-8")

    check(issues, sha(html_text.encode("utf-8")) == ex_manifest["html_sha256"], "Stale explorer.html hash")
    check(issues, sha(core_text.encode("utf-8")) == ex_manifest["core_sha256"], "Stale explorer-core.js hash")

    parser = parse_html(html_text)
    check(issues, not parser.remote_assets, f"Explorer remote assets: {parser.remote_assets}")
    check(issues, not re.search(r"@import|url\(\s*['\"]?https?://", html_text), "Explorer remote CSS dependency")
    check(issues, all(count == 1 for count in Counter(parser.ids).values()), "Duplicate explorer HTML id")
    root_resolved = root.resolve()
    for link in parser.links:
        parsed = urlsplit(link)
        if parsed.scheme or parsed.netloc or not parsed.path:
            continue
        local_path = unquote(parsed.path)
        if local_path.startswith("/"):
            issues.append(f"Explorer local link outside root: {link}")
            continue
        target = (dir_path / local_path).resolve()
        check(issues, target.is_relative_to(root_resolved), f"Explorer local link outside root: {link}")
        check(issues, target.exists(), f"Missing explorer local link: {link}")
        check(issues, not missing_fragment(target, unquote(parsed.fragment)), f"Missing explorer anchor: {link}")

    from path_guard import find_personal_paths
    check(issues, not find_personal_paths(html_text), "Personal path leaked in explorer.html")
    check(issues, not find_personal_paths(core_text), "Personal path leaked in explorer-core.js")

    prefix = "window.__QUANT_CORE__="
    if core_text.startswith(prefix):
        core_obj = json.loads(core_text[len(prefix):].rstrip(";\n"))
        meta = core_obj.get("meta", {})
        records = core_obj.get("records", [])
        check(issues, meta.get("synthetic") is False, "Explorer must not export synthetic records")
        check(issues, len(records) > 0, "Explorer records must not be empty")
        check(issues, len(records) == meta.get("config_count"), "Explorer config count mismatch")
        for rec in records:
            href = rec.get("profile", "")
            target_prof = (dir_path / href).resolve() if href and not href.startswith("/") else None
            check(
                issues,
                bool(href) and target_prof is not None and target_prof.is_relative_to(root_resolved) and target_prof.is_file(),
                f"Missing profile target for {rec.get('code')}: {href}",
            )
    else:
        issues.append("Malformed explorer-core.js wrapper")

    ev_manifest = ex_manifest.get("evidence_manifest", {})
    check(issues, bool(ev_manifest), "Explorer evidence_manifest must not be empty")
    actual_ev_files = sorted(p.name for p in ev_dir.glob("*.js"))
    check(issues, actual_ev_files == sorted(ev_manifest.keys()), "Explorer evidence file set mismatch")
    for fname, info in ev_manifest.items():
        p = ev_dir / fname
        if not p.exists():
            issues.append(f"Missing explorer evidence file: {fname}")
            continue
        txt = p.read_text(encoding="utf-8")
        check(issues, sha(txt.encode("utf-8")) == info["sha256"], f"Stale explorer evidence hash: {fname}")
        check(issues, not find_personal_paths(txt), f"Personal path leaked in explorer-data/{fname}")

    summary = {
        "html_sha256": ex_manifest["html_sha256"],
        "core_sha256": ex_manifest["core_sha256"],
        "config_count": ex_manifest["meta"]["config_count"],
        "evidence_files": ex_manifest["evidence_files"],
        "synthetic": ex_manifest["meta"]["synthetic"],
    }
    return issues, summary


def check_published_release(study_dir: Path) -> list[str]:
    """Read-only verification of the frozen 0.11 release manifest."""
    manifest_path = study_dir / "data" / "releases" / "adjudication-2-0.11.json"
    if not manifest_path.exists():
        return [f"Missing frozen release manifest: {manifest_path.relative_to(study_dir)}"]
    if str(study_dir) not in sys.path:
        sys.path.insert(0, str(study_dir))
    import published_dataset as pd_mod
    try:
        pd_mod.load_published_release(manifest_path, root_dir=study_dir, verify_hashes=True)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return [f"Frozen release manifest invalid ({manifest_path.name}): {exc}"]
    return []


def main():
    page = (DIR / "index.html").read_text()
    markdown = (DIR / "report.md").read_text()
    manifest = json.loads((DIR / "build-manifest.json").read_text())
    sources = json.loads((DIR / "sources.json").read_text())["sources"]
    parser = parse_html(page)
    fields = candidate_fields(markdown)
    issues = check_content(page, markdown, manifest)
    check(issues, sha((DIR / "sources.json").read_bytes()) == manifest["sources_sha256"], "Stale sources manifest")
    from path_guard import find_personal_paths
    check(issues, not find_personal_paths(markdown), "Personal path leaked in report.md")
    check(issues, not find_personal_paths(page), "Personal path leaked in index.html")
    check(issues, bool(sources), "sources.json must not be empty")
    check(issues, bool(manifest.get("shared_scripts")), "shared_scripts must not be empty")
    root_resolved = ROOT.resolve()
    local_links = 0
    for link in parser.links:
        parsed = urlsplit(link)
        if parsed.scheme or parsed.netloc:
            continue
        if not parsed.path:
            check(issues, unquote(parsed.fragment) in parser.ids, f"Missing anchor: {link}")
        else:
            local_path = unquote(parsed.path)
            if local_path.startswith("/"):
                issues.append(f"Local target outside root: {link}")
                continue
            target = (DIR / local_path).resolve()
            check(issues, target.is_relative_to(root_resolved), f"Local target outside root: {link}")
            check(issues, target.exists(), f"Missing local target: {link}")
            check(issues, not missing_fragment(target, unquote(parsed.fragment)), f"Missing anchor: {link}")
        local_links += 1

    for record in manifest["figures"]:
        content = (DIR / "figures" / record["file"]).read_bytes()
        check(issues, sha(content) == record["sha256"], f"Stale figure: {record['file']}")
        svg = ET.fromstring(content)
        check(issues, svg.find("{http://www.w3.org/2000/svg}title") is not None, "Missing accessible SVG title")
    for record in manifest["shared_scripts"]:
        script = (ROOT / "research" / record["file"]).read_text()
        check(issues, script in page, f"Shared script not embedded: {record['file']}")
        check(issues, sha(script.encode()) == record["sha256"], "Stale shared script hash")

    source_issues, cached, manifest_only, excerpt_only = check_sources(sources, ROOT)
    issues.extend(source_issues)

    explorer_issues, _ = check_explorer(DIR, ROOT)
    issues.extend(explorer_issues)

    issues.extend(check_published_release(DIR))

    sys.path.insert(0, str(DIR))
    from calculate_examples import examples
    check(issues, json.loads((DIR / "examples.json").read_text()) == examples(), "Stale synthetic example output")

    visual_path = DIR / "diagram-visual-check.json"
    visual = json.loads(visual_path.read_text()) if visual_path.exists() else None
    if visual is not None:
        for item in visual["svg_checks"]:
            check(issues, sha((DIR / item["file"]).read_bytes()) == item["sha256"], "Stale diagram visual check")
    visual_status = diagram_visual_status(visual)

    browser_path = DIR / "browser-visual-check.json"
    browser_record = json.loads(browser_path.read_text()) if browser_path.exists() else None
    browser_status = browser_visual_status(browser_record, manifest)

    result = {
        "method": "Static HTML/Markdown/SVG and source-manifest checks; no browser or product execution",
        "html_sha256": manifest["html_sha256"], "markdown_sha256": manifest["markdown_sha256"],
        "chapters": parser.sections, "tables": parser.tables, "figures": parser.figures,
        "catalogue_entries": 40, "candidate_fields": len(fields),
        "cited_sources": manifest["cited_source_count"], "registered_sources": len(sources),
        "local_links_checked": local_links, "cached_source_hashes_verified": cached,
        "manifest_only_source_checks": manifest_only, "indexed_excerpt_only_sources": excerpt_only,
        "synthetic_calculation_check": "Committed JSON equals direct recomputation; unit tests run separately by npm run check:study",
        "mathematics": {key: manifest["mathematics"][key] for key in ("renderer", "version", "display", "inline")},
        "rendering_regression_checks": "Markdown emphasis, field tables, formulas, code literals and embedded fonts; executed by npm run check:study",
        "diagram_visual_qa": visual_status,
        "browser_visual_qa": browser_status,
        "product_or_model_tests": "Not performed; numerical tests use synthetic objects only",
        "issues": issues,
    }
    (DIR / "validation.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(bool(issues))


if __name__ == "__main__":
    main()
