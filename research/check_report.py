#!/usr/bin/env python3
"""Check report Markdown and its pinned source references."""

from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
from urllib.parse import unquote

ROOT = Path(__file__).parent.parent


class Ids(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()

    def handle_starttag(self, tag, attrs):
        self.ids.update(value for key, value in attrs if key == 'id' and value)


def markdown_anchors(text, anchor_ids):
    """Explicit HTML ids plus heading anchors (GitHub slugs and build_report.mjs IDs).

    anchor_ids is the content of anchor-ids.json. Its fixed headings are matched by heading
    text alone, without the chapter part of the key.
    """
    text = re.sub(r'^ {0,3}(```|~~~).*?^ {0,3}\1[^\n]*$', '', text, flags=re.M | re.S)
    parser = Ids()
    parser.feed(re.sub(r'`[^`\n]*`', '', text))
    anchors = parser.ids
    sections = anchor_ids.get('profile_sections', {})
    fixed = {}
    for key, value in anchor_ids.get('headings', {}).items():
        fixed.setdefault(key.split('|', 1)[-1], []).append(value)

    slugs = {}
    h2 = h3 = tool = None
    children = grandchildren = 0
    for marks, title in re.findall(r'^(#{1,6})[ \t]+(.+?)[ \t#]*$', text, re.M):
        title = re.sub(r'\[([^\]]*)\]\([^)]*\)|<[^>]+>', r'\1', title)
        title = ' '.join(title.replace('`', '').replace('*', '').split())
        slug = re.sub(r'[^\w\- ]', '', title.lower()).replace(' ', '-')
        seen = slugs.get(slug, 0)
        slugs[slug] = seen + 1
        anchors.add(f'{slug}-{seen}' if seen else slug)

        depth = len(marks)
        ident = None
        if depth == 2:
            match = re.match(r'([ABCDH]\d{2}) ', title)
            tool = match.group(1).lower() if match else None
            number = re.match(r'(\d+)\.(\d+) ', title)
            if tool:
                ident = 'tool-' + tool
            elif number:
                ident = f's{number.group(1)}-{number.group(2)}'
            else:
                anchors.update(fixed.get(title, []))
                ident = next(iter(fixed.get(title, [])), None)
            h2, h3, children = ident, None, 0
        elif depth >= 3:
            if depth == 3:
                if tool:
                    ident = f'{tool}-{sections[title]}' if title in sections else None
                elif title.isascii():
                    ident = 'repo-' + re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')
                elif h2:
                    children += 1
                    ident = f'{h2}-{children}'
                h3, grandchildren = ident, 0
            elif h3:
                grandchildren += 1
                ident = f'{h3}-{grandchildren}'
        if ident:
            anchors.add(ident)
    return anchors


def target_anchors(target, root):
    """Anchors of an HTML or Markdown file; None for other targets, which are not checked."""
    suffix = target.suffix.lower()
    if suffix in ('.html', '.htm'):
        parser = Ids()
        parser.feed(target.read_text(encoding='utf-8'))
        return parser.ids
    if suffix == '.md':
        table = root / 'research/anchor-ids.json'
        anchor_ids = json.loads(table.read_text(encoding='utf-8')) if table.exists() else {}
        return markdown_anchors(target.read_text(encoding='utf-8'), anchor_ids)
    return None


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
            continue
        fragment = unquote(url.partition('#')[2])
        if fragment:
            anchors = target_anchors(target, root)
            if anchors is not None and fragment not in anchors:
                issues.append(f'{path.name}: missing anchor {url}')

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
    registered = {ref['url'].split('#')[0] for ref in references if ref.get('kind') == 'pinned-source'}
    blob_re = re.compile(r'https://github\.com/[^/\s)\]>]+/[^/\s)\]>]+/blob/[0-9a-f]{40}/[^\s)#\]>]+')
    for url in sorted(set(blob_re.findall(alltext))):
        if url not in registered:
            issues.append(f'Unregistered pinned-source URL in markdown: {url}')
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
    from path_guard import find_personal_paths
    for path in files:
        text = path.read_text(encoding='utf-8')
        texts.append(text)
        file_issues, file_checked = check_markdown(path, text, root)
        issues.extend(file_issues)
        leaks = find_personal_paths(text)
        if leaks:
            issues.append(f'{path.name}: personal path leaked ({leaks[0]})')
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
