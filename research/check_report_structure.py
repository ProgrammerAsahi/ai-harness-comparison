#!/usr/bin/env python3
"""Static, product-neutral QA for profile completeness and the reading artifact."""
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote
import hashlib,json,re,xml.etree.ElementTree as ET,unicodedata
from profile_architecture import DETAIL, expected_figures
from profile_tiers import FOCUS, is_focus, headings as expected_headings

ROOT=Path(__file__).resolve().parent.parent
def check_profile(key, title, body):
    """Return one profile's statistics and issues, according to its maintenance tier."""
    issues=[]
    headings=re.findall(r'^### (.+)$',body,re.M)
    figures=re.findall(r'!\[[^\]]*\]\((figures/profiles/[^)]+)\)',body)
    tables=len(re.findall(r'^\|---',body,re.M))
    focus=is_focus(key)
    citations=len(set(re.findall(r'\]\((https?://[^)]+)\)',body)))
    if headings!=expected_headings(key):issues.append(f'{key}: inconsistent section structure {headings}')
    if focus:
        usage=body.partition('### 从安装到完成第一个任务\n')[2].split('### 典型任务与验收方法\n')[0]
        steps=re.findall(r'^([1-5])\. ',re.sub(r'```[\s\S]*?```','',usage),re.M)
        codeblocks=len(re.findall(r'^```(?:bash|vim|text|python|json|yaml)',body,re.M))
        if figures!=expected_figures(key) or tables<3 or steps!=['1','2','3','4','5'] or not codeblocks or not citations:
            issues.append(f'{key}: missing diagram/table/steps/example/source')
        if '#### 深入一层：' not in body or '**沿着一次任务看数据怎样走。**' not in body or '**与相近工具的实质差别。**' not in body:
            issues.append(f'{key}: missing lower-level architecture explanation')
    else:
        steps=[];codeblocks=0
        if figures!=expected_figures(key) or tables<1 or not citations:issues.append(f'{key}: short profile missing diagram/table/source')
        if not body.lstrip().startswith('*简档：'):issues.append(f'{key}: short profile lacks its scope note')
        if '```' in body or '{{m:' in body:issues.append(f'{key}: short profile still carries commands or model routes')
    profile=dict(id=key,tier='focus' if focus else 'short',title=title,sections=len(headings),diagrams=len(figures),tables=tables,steps=len(steps),code_blocks=codeblocks,cited_sources=citations,chinese_characters=len(re.findall('[\u4e00-\u9fff]',body)))
    return profile, issues


def scan_profiles(texts):
    """Check chapter texts in input order, including inventory-wide constraints."""
    profiles=[];issues=[]
    for text in texts:
        for m in re.finditer(r'^## ([ABCDH]\d{2}) (.+)\n([\s\S]*?)(?=^## |\Z)',text,re.M):
            profile, profile_issues=check_profile(*m.groups())
            profiles.append(profile)
            issues.extend(profile_issues)
    if len(profiles)!=58:issues.append(f'Expected 58 profiles, found {len(profiles)}')
    if sorted(x['id'] for x in profiles if x['tier']=='focus')!=sorted(FOCUS):issues.append('Focus profile set mismatch')
    ids=[x['id'] for x in profiles]
    if len(ids)!=len(set(ids)):issues.append('Duplicate profile ID')
    return profiles, issues

class Parser(HTMLParser):
    def __init__(self):
        super().__init__();self.ids=[];self.links=[];self.assets=[];self.h2=[];self.heading=None;self.chapters=0;self.diagrams=0;self.tables=0;self.nav_links=[];self.in_nav=False
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if a.get('id'):self.ids.append(a['id'])
        if tag=='nav':self.in_nav=True
        if tag=='a' and a.get('href'):
            self.links.append(a['href'])
            if self.in_nav:self.nav_links.append(a['href'])
        if tag=='h2':self.heading={'id':a.get('id'),'text':''}
        self.chapters+=tag=='section' and a.get('class')=='chapter'
        self.diagrams+=tag=='figure' and 'diagram' in a.get('class','').split()
        self.tables+=tag=='table'
        urls=[]
        if tag in ('img','script','iframe','source','video','audio','embed'):
            urls.append(a.get('src',''))
        if tag=='object' and a.get('data'):urls.append(a['data'])
        if a.get('srcset'):
            urls.extend(candidate.strip().split()[0] for candidate in a['srcset'].split(',') if candidate.strip())
        if a.get('poster'):urls.append(a['poster'])
        if tag=='link' and 'canonical' not in a.get('rel','').lower().split():urls.append(a.get('href',''))
        if a.get('style') and re.search(r'@import\b|url\(\s*["\']?(?:https?:)?//',a['style'],re.I):
            self.assets.append('inline-style-remote')
        for u in urls:
            s=u.strip()
            if s.lower().startswith(('http:','https:','//')):self.assets.append(u)
    def handle_data(self,data):
        if self.heading is not None:self.heading['text']+=data
    def handle_endtag(self,tag):
        if tag=='nav':self.in_nav=False
        if tag=='h2' and self.heading is not None:self.h2.append(self.heading);self.heading=None

def check_html(page, root, profile_ids=()):
    """Return HTML counts/link details and issues; root resolves local links."""
    issues=[]
    parser=Parser();parser.feed(page)
    duplicates=[k for k,v in Counter(parser.ids).items() if v>1]
    missing=sorted(set(u for u in parser.links if u.startswith('#') and unquote(u[1:]) not in parser.ids))
    root_resolved=root.resolve()
    for u in parser.links:
        if u.lower().startswith(('http:','https:','#','mailto:','data:')):continue
        local_path=unquote(u.split('#')[0])
        if local_path.startswith('/'):
            issues.append('Local link outside root '+u)
            continue
        target=(root_resolved/local_path).resolve()
        if not target.is_relative_to(root_resolved) or not target.exists():
            issues.append('Missing local link '+u)
    from path_guard import find_personal_paths
    leaks=find_personal_paths(page)
    if leaks:issues.append('Personal path leaked in HTML: '+leaks[0])
    for key in profile_ids:
        if key.lower() not in parser.ids:issues.append('Missing direct profile anchor '+key)
    special=[h for h in parser.h2 if 'Step' in h['text'] and not h['text'].startswith('A17 ')]
    if special:issues.append('Vendor-specific comparison headings remain')
    if any(s in page for s in ['Step 新增专题','Step 专项','增补条目','9 月 23 日','09-23']):issues.append('Editorial addition banner/date remains')
    if duplicates or missing or parser.assets:issues.append('Duplicate IDs, broken anchors, or remote asset dependency')
    expected_diagrams=6+sum(len(expected_figures(k)) for k in DETAIL)
    if parser.chapters!=13 or parser.diagrams!=expected_diagrams:issues.append('Unexpected chapter/diagram count')
    placeholder=re.search(r'\{\{(doc|src|repo|m|date|table|bench):',page)
    if placeholder:
        if placeholder[1] in ('m','date','table','bench'):issues.append('Unresolved volatile-fact placeholder')
        else:issues.append('Unresolved source reference')
    counts=dict(chapters=parser.chapters,diagrams=parser.diagrams,tables=parser.tables,
                missing_anchors=missing,duplicate_ids=duplicates,remote_assets=parser.assets,
                special_vendor_headings=special)
    return counts, issues

def check_svgs(files):
    """Check SVG paths in input order for accessible titles and label overflow."""
    svg_checks=[];issues=[]
    for f in files:
        root=ET.parse(f).getroot();title=root.find('{http://www.w3.org/2000/svg}title')
        if title is None:issues.append('Missing accessible SVG title: '+f.name)
        # Conservative estimate for the six fixed-width node labels; no browser is launched.
        for node in root.findall('{http://www.w3.org/2000/svg}text'):
            if node.attrib.get('font-size')=='15':
                width=sum(15 if unicodedata.east_asian_width(c) in 'WF' else 8.3 for c in (node.text or ''))
                if width>247:issues.append(f'{f.name}: node label may overflow ({width:.1f}px): {node.text}')
        svg_checks.append({'file':f.name,'viewBox':root.attrib.get('viewBox'),'accessible_title':title is not None})
    return svg_checks, issues

def main():
    """Read the report, write/print the QA summary, and return its failure status."""
    profiles, issues=scan_profiles(file.read_text() for file in sorted((ROOT/'report').glob('03*.md')))
    page=(ROOT/'AI-Harness调研报告.html').read_text()
    html, html_issues=check_html(page, ROOT, [profile['id'] for profile in profiles])
    issues.extend(html_issues)
    svg_checks, svg_issues=check_svgs(sorted((ROOT/'report/figures/profiles').glob('*.svg')))
    issues.extend(svg_issues)
    result=dict(method='Static Markdown / HTML / SVG checks; no browser execution',profiles=len(profiles),core_profiles=sum(x['id'][0] in 'ABC' for x in profiles),adjacent_profiles=5,history_profiles=4,chapters=html['chapters'],diagrams=html['diagrams'],tables=html['tables'],profile_coverage=profiles,missing_anchors=html['missing_anchors'],duplicate_ids=html['duplicate_ids'],remote_assets=html['remote_assets'],special_vendor_headings=html['special_vendor_headings'],svg_checks=svg_checks,html_sha256=hashlib.sha256(page.encode()).hexdigest(),browser_visual_qa='This static check does not execute a browser; consult separate browser QA records and match their artifact hashes.',issues=issues)
    (ROOT/'research/qa/report-structure-check.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k not in ('profile_coverage','svg_checks')},ensure_ascii=False,indent=2))
    return bool(issues)


if __name__ == "__main__":
    raise SystemExit(main())
