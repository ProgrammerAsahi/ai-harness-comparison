#!/usr/bin/env python3
"""Check report Markdown and its pinned source references."""

import json
from pathlib import Path
import re
import sys
from urllib.parse import unquote

ROOT = Path(__file__).parent.parent


def check_markdown(path, text, root=None):
    """Return issues and the number of local links checked in one file."""
    issues = []
    checked = 0
    if re.search(r'\{\{(?:doc|src|repo|m|date|table|bench):', text):
        issues.append(f'{path}: unresolved source')
    if text.count('```') % 2:
        issues.append(f'{path}: unclosed code fence')

    root = (root or path.parent).resolve()
    for _, url in re.findall(r'\[([^\]]+)\]\(([^)]+)\)', text):
        if url.startswith(('http://', 'https://', '#', 'mailto:')):
            continue
        local_path = unquote(url.split('#')[0])
        checked += 1
        if local_path.startswith('/'):
            issues.append(f'{path.name}: outside root {url}')
            continue
        target = (path.parent / local_path).resolve()
        if not target.is_relative_to(root):
            issues.append(f'{path.name}: outside root {url}')
            continue
        if not target.exists():
            issues.append(f'{path.name}: missing {url}')

    product_ids = re.findall(r'^## ([ABCD]\d{2}) ', text, re.M)
    if len(product_ids) != len(set(product_ids)):
        issues.append(f'{path.name}: duplicate product ids')
    return issues, checked


def check_report_counts(alltext, scenario_text, catalog):
    """Return issues and counts of core profiles, scenarios, and Chinese characters."""
    issues = []
    core_profiles = len(re.findall(r'^## ([ABC]\d{2}) ', alltext, re.M))
    expected_core = sum(entry['id'][0] in 'ABC' for entry in catalog)
    if core_profiles != expected_core:
        issues.append(f'Expected {expected_core} core profiles, got {core_profiles}')

    scenarios = re.findall(r'^\| (\d{2}) ', scenario_text, re.M)
    if len(scenarios) != 40 or len(set(scenarios)) != 40:
        issues.append(f'Expected 40 scenarios, got {len(scenarios)}')

    chinese_characters = len(re.findall(r'[\u4e00-\u9fff]', alltext))
    return issues, core_profiles, len(scenarios), chinese_characters


def check_source_cache(references, alltext, require_cache, verify):
    """Return issues and the cited, cached, and manifest-only source counts."""
    issues = []
    cited_count = 0
    cached_count = 0
    manifest_only_count = 0
    for ref in references:
        if ref['kind'] != 'pinned-source' or ref['url'] not in alltext:
            continue
        cited_count += 1
        try:
            cached = verify(ref['key'], ref['path'], require_cache=require_cache)
        except (KeyError, ValueError) as error:
            issues.append(str(error))
        else:
            cached_count += cached
            manifest_only_count += not cached
    return issues, cited_count, cached_count, manifest_only_count


def main(argv=None):
    # source_records loads the repository snapshot and source manifest on import.
    from source_records import verify_source

    if argv is None:
        argv = sys.argv[1:]
    root = ROOT.resolve()
    report = root / 'report'
    research = root / 'research'
    files = [root / 'README.md', *sorted(report.glob('*.md'))]
    issues = []
    checked = 0
    texts = []
    for path in files:
        text = path.read_text()
        texts.append(text)
        file_issues, file_checked = check_markdown(path, text, root)
        issues.extend(file_issues)
        checked += file_checked

    alltext = '\n'.join(texts)
    scenario_text = (report / '05-按场景选择组合.md').read_text()
    catalog = json.loads((research / 'catalog.json').read_text())
    count_issues, core_profiles, scenarios, chinese_characters = check_report_counts(
        alltext, scenario_text, catalog
    )
    issues.extend(count_issues)

    refs = json.loads((research / 'citations.json').read_text())
    source_issues, cited_count, cached_count, manifest_only_count = check_source_cache(
        refs, alltext, '--require-cache' in argv, verify_source
    )
    issues.extend(source_issues)

    metrics = {
        'markdown_files': len(files),
        'core_profiles': core_profiles,
        'scenarios': scenarios,
        'local_links_checked': checked,
        'cited_source_files': cited_count,
        'cached_source_hashes_verified': cached_count,
        'manifest_only_source_checks': manifest_only_count,
        'chinese_characters': chinese_characters,
        'issues': issues,
    }
    output = json.dumps(metrics, ensure_ascii=False, indent=2)
    (research / 'report-check.json').write_text(output)
    print(output)
    return int(bool(issues))


if __name__ == '__main__':
    raise SystemExit(main())
