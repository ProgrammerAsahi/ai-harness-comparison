#!/usr/bin/env python3
"""Build the reference index; importing only defines the transformation functions."""
import collections
import csv
import json
import pathlib
import re


INDEX_INTRO = '# 参考资料索引\n\n资料时间与版本按各来源记录。正文中的具体事实优先链接相应源码或官方页面；这里提供集中查阅入口。星数与提交详情另见[仓库快照](../research/repository-snapshot.csv)。本表不表示全部来源已逐行阅读，研究边界见[方法说明](08-方法与参考资料.md)。\n\n## 一、固定提交的源码与仓库内文档\n'
WEB_TABLE = '\n## 二、官方网页与项目入口\n\n以下包括正文参考和全景表的官方入口；网页可能持续更新。\n\n| 来源 | 使用章节 |\n|---|---|\n'
INDEX_RECORDS = '\n## 三、机器可读来源记录\n\n[全部正文外链](../research/external-references.csv)；[固定引用记录](../research/citations.csv)；[产品清单](../research/catalog.json)。\n'


def collect_links(chapters):
    """Collect URL records with label and chapter sets from {filename: text}."""
    refs = {}
    for name, text in sorted(chapters.items()):
        if name == '参考资料索引.md':
            continue
        for label, url in re.findall(r'\[([^\]]+)\]\((https?://[^\s)]+)\)', text):
            entry = refs.setdefault(url, {'url': url, 'labels': set(), 'chapters': set()})
            entry['labels'].add(label)
            entry['chapters'].add(name)
    return refs


def group_links(refs, citations, repo_meta):
    """Return repository-ID groups and (URL, record) pairs for web pages."""
    by_url = {entry['url']: entry for entry in citations}
    by_repo = {entry['repository'].lower(): entry['id'] for entry in repo_meta}
    groups = collections.defaultdict(list)
    docs = []
    for url, entry in refs.items():
        citation = by_url.get(url)
        # Raw files fixed to a full commit SHA are pinned sources too.
        raw = re.match(r'https://raw\.githubusercontent\.com/([^/]+/[^/]+)/([0-9a-f]{40})/(.+)$', url)
        if citation and citation['kind'] == 'pinned-source':
            groups[citation['key']].append(citation)
        elif raw and raw[1].lower() in by_repo:
            groups[by_repo[raw[1].lower()]].append({'path': raw[3], 'url': url, 'sha': raw[2]})
        else:
            docs.append((url, entry))
    return groups, docs


def render_index(groups, docs, repo_meta):
    """Render the index without reading or writing files."""
    repo_map = {entry['id']: entry for entry in repo_meta}
    out = [INDEX_INTRO]
    for key, items in sorted(groups.items()):
        meta = repo_map[key]
        newer = any('sha' in entry for entry in items)
        has_snapshot = any('sha' not in entry for entry in items)
        head = f"固定提交：`{meta['sha']}`；采集时间见[仓库快照](../research/repository-snapshot.csv)。" if has_snapshot else f"仓库快照的固定提交为 `{meta['sha']}`，正文现按另行固定的提交引用，提交号标在条目后。"
        out.append(f"\n### {meta['repository']}\n\n{head}" + ("另有按其他固定提交引用的文件，提交号标在条目后。" if newer and has_snapshot else '') + "\n\n")
        for entry in sorted(items, key=lambda entry: (entry['path'], entry.get('sha', ''))):
            out.append(f"- [{entry['path']}]({entry['url']})" + (f"（提交 `{entry['sha'][:8]}`）" if 'sha' in entry else '') + "\n")
    out.append(WEB_TABLE)
    for url, entry in sorted(docs, key=lambda item: item[0]):
        label = ' / '.join(sorted(entry['labels']))
        chapters = '、'.join(name.split('-')[0] for name in sorted(entry['chapters']))
        out.append(f'| [{label}]({url}) | {chapters} |\n')
    out.append(INDEX_RECORDS)
    return ''.join(out)


def main():
    root = pathlib.Path(__file__).resolve().parent.parent
    research = root / 'research'
    chapters = {path.name: path.read_text() for path in sorted((root / 'report').glob('*.md'))
                if path.name != '参考资料索引.md'}
    refs = collect_links(chapters)
    rows = [{'url': url, 'labels': ' / '.join(sorted(entry['labels'])),
             'chapters': ' / '.join(sorted(entry['chapters']))} for url, entry in sorted(refs.items())]
    with (research / 'external-references.csv').open('w') as file:
        writer = csv.DictWriter(file, fieldnames=['url', 'labels', 'chapters'])
        writer.writeheader()
        writer.writerows(rows)
    citations = json.loads((research / 'citations.json').read_text())
    repo_meta = json.loads((research / 'repository-snapshot.json').read_text())
    groups, docs = group_links(refs, citations, repo_meta)
    (root / 'report/参考资料索引.md').write_text(render_index(groups, docs, repo_meta))
    print('external sources', len(refs), 'pinned source files', sum(map(len, groups.values())))


if __name__ == '__main__':
    main()
