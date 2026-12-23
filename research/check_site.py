#!/usr/bin/env python3
"""Check every generated page, cross-page anchor, search route and chapter/profile body."""
from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import urlsplit, unquote
from collections import Counter
import json
import hashlib
import re
from profile_tiers import headings as expected_headings
try:
    from path_guard import find_personal_paths
except ModuleNotFoundError:
    _PERSONAL_RE = re.compile(
        r"(?:(?<![\w.-])|file://)"
        r"(?:/(?:home|Users)/(?!(?:node|dify|user|ubuntu|runner|app|workspace|sandbox|you|yourname|username|name)(?:/|\b))[a-zA-Z0-9._-]+(?:/|\b)"
        r"|/root/(?!(?:\.cache|\.local|\.config|model\.patch)\b)"
        r"|[A-Za-z]:[\\/]Users[\\/](?!(?:user|you|yourname|username|name)(?:[\\/]|\b))[a-zA-Z0-9._-]+(?:[\\/]|\b))"
    )
    def find_personal_paths(text, limit=5):
        return [text[max(0, m.start() - 12):min(len(text), m.end() + 24)] for m in _PERSONAL_RE.finditer(text)][:limit]

ROOT = Path(__file__).resolve().parent.parent
REMOTE_CSS_RE = re.compile(r'@import\b|url\(\s*["\']?(?:https?:)?//', re.I)


def _is_remote_url(u):
    s = u.strip()
    if s.startswith('//'):
        return True
    p = urlsplit(s)
    return p.scheme.lower() in ('http', 'https')


class Page(HTMLParser):
 def __init__(self,text):
  super().__init__(convert_charrefs=True);self.h1=0;self.tables=0;self.diagrams=0;self.ids=[];self.links=[];self.assets=[];self.headings=[];self.heading=None;self.chapter=False;self.chapter_text=[];self.in_script=False;self.in_style=False;self.style_text=[];self.feed(text)
 def handle_starttag(self,tag,attrs):
  a=dict(attrs)
  self.h1+=tag=='h1'
  self.tables+=tag=='table'
  self.diagrams+=tag=='figure' and 'diagram' in a.get('class','').split()
  if a.get('id'):self.ids.append(a['id'])
  if tag=='a' and 'href' in a:self.links.append(a['href'])
  if tag in ('script','img','iframe','source','video','audio','embed'):
   u=a.get('src','')
   if u:self.assets.append(u)
  if tag=='object' and a.get('data'):self.assets.append(a['data'])
  if tag=='link' and 'canonical' not in a.get('rel','').lower().split():
   u=a.get('href','')
   if u:self.assets.append(u)
  if a.get('srcset'):
   for cand in a['srcset'].split(','):
    parts=cand.strip().split()
    if parts:self.assets.append(parts[0])
  if a.get('poster'):self.assets.append(a['poster'])
  if a.get('style') and REMOTE_CSS_RE.search(a['style']):self.assets.append('inline-style-remote')
  if tag=='section' and 'chapter' in a.get('class','').split():self.chapter=True
  if self.chapter and tag in ('h1','h2','h3','h4'):self.heading=[tag,'']
  if tag in ('script','style'):self.in_script=True
  if tag=='style':self.in_style=True
 def handle_data(self,text):
  if self.heading is not None:self.heading[1]+=text
  if self.chapter and not self.in_script:self.chapter_text.append(text)
  if self.in_style:self.style_text.append(text)
 def handle_endtag(self,tag):
  if self.heading is not None and tag==self.heading[0]:self.headings.append(tuple(self.heading));self.heading=None
  if tag=='section':self.chapter=False
  if tag in ('script','style'):self.in_script=False
  if tag=='style':self.in_style=False


def check_pages(pages, book, root):
    """Check page structure, local links and assets; return issues and link count."""
    issues = []
    checked = 0
    root = root.resolve()
    for file, page in pages.items():
        duplicates = [k for k, v in Counter(page.ids).items() if v > 1]
        if duplicates:
            issues.append(f'{file}: duplicate IDs {duplicates}')
        for url in page.links + page.assets:
            if url == 'inline-style-remote':
                continue
            parsed = urlsplit(url)
            if parsed.scheme.lower() in ('http', 'https', 'mailto', 'data') or parsed.netloc:
                continue
            local_path = unquote(parsed.path)
            if local_path.startswith('/'):
                issues.append(f'{file}: outside root {url}')
                continue
            target = ((root / file).parent / local_path if local_path else root / file).resolve()
            if not target.is_relative_to(root):
                issues.append(f'{file}: outside root {url}')
                continue
            if not target.exists():
                issues.append(f'{file}: missing {url}')
                continue
            if parsed.fragment and target.suffix == '.html':
                name = str(target.relative_to(root))
                parser = pages.get(name, book if target.name == 'AI-Harness调研报告.html' else None)
                if parser is None or unquote(parsed.fragment) not in parser.ids:
                    issues.append(f'{file}: broken anchor {url}')
            checked += 1
        for url in page.assets:
            if url == 'inline-style-remote' or _is_remote_url(url):
                issues.append(f'{file}: remote dependency {url}')
        if REMOTE_CSS_RE.search(''.join(page.style_text)):
            issues.append(f'{file}: remote CSS dependency in <style>')
        if page.ids.count('theme-toggle') != 1:
            issues.append(f'{file}: theme button missing')
        if page.ids.count('site-search') != 1:
            issues.append(f'{file}: search dialog missing')
        if not any('navigation.js' in u for u in page.assets):
            issues.append(f'{file}: tracking script missing')
        if page.h1 != 1:
            issues.append(f'{file}: expected one article h1')
    return issues, checked


def check_routes(routes, pages, book_text):
    """Check route destinations and preservation of original heading/tool IDs."""
    issues = []
    for anchor, url in routes.items():
        file, separator, fragment = url.partition('#')
        if not separator or file not in pages or fragment not in pages[file].ids:
            issues.append('Broken legacy route ' + anchor)
    original_ids = re.findall(r'<h[1-6] id="([^"]+)"', book_text) + re.findall(r'<a id="([abcdh]\d{2})"', book_text)
    for anchor in original_ids:
        if anchor not in routes:
            issues.append('Lost original heading ' + anchor)
    return issues, original_ids


def check_legacy_anchors(legacy, routes, book_text):
    """Check old headings, allowing renumbering and omitted short-profile sections."""
    issues = []
    if not legacy:
        issues.append('Empty legacy anchors map')
        return issues, 0
    book_headings = {
        i: re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', t)).strip()
        for i, t in re.findall(r'<h[2-4] id="([^"]+)"[^>]*>(.*?)</h[2-4]>', book_text, re.S)
    }
    legacy_fallbacks = 0
    for old, entry in legacy.items():
        route = routes.get(old)
        if not route:
            issues.append('Old anchor without route ' + old)
            continue
        target = route.partition('#')[2]
        text = book_headings.get(target)
        number = re.match(r'\d+\.\d+ ', entry['text'])
        if text == entry['text'] or (entry['tool'] and entry['depth'] == 2 and target == 'tool-' + entry['tool'].lower()):
            continue
        if text and number and text.startswith(number[0]):
            continue
        if entry['tool'] and target == entry['tool'].lower() and not any(h == entry['text'] for i, h in book_headings.items() if i.startswith(target + '-')):
            legacy_fallbacks += 1
            continue
        issues.append(f'Old anchor {old} now opens {target}: {text!r}, was {entry["text"]!r}')
    return issues, legacy_fallbacks


def normalize_text(parts):
    return re.sub(r'\s+', ' ', ''.join(parts)).strip()


def check_tool_pages(tools, pages, book_text):
    """Compare complete tool text, section titles and stable profile URLs."""
    issues = []
    for tool in tools:
        start = book_text.index('<a id="' + tool['id'] + '">')
        rest = book_text[start:]
        title_end = rest.index('</h2>') + 5
        stop = re.search(r'<a id="[abcdh]\d{2}">|<h2\b|</section>', rest[title_end:])
        end = title_end + stop.start() if stop else len(rest)
        source = Page('<section class="chapter">' + rest[:end] + '</section>')
        actual = pages[tool['file']]
        if normalize_text(source.chapter_text) != normalize_text(actual.chapter_text):
            issues.append('Profile text changed/lost: ' + tool['id'])
        if [text for tag, text in actual.headings if tag == 'h2'] != expected_headings(tool['id'].upper()):
            issues.append('Profile sections changed: ' + tool['id'])
        if f'read/{tool["id"]}.html' != tool['file']:
            issues.append('Unstable profile URL')
    return issues


def check_chapter_pages(chapters, pages, book_text):
    """Compare ordinary chapter text with the corresponding single-page section."""
    issues = []
    if not chapters:
        issues.append('No chapter pages in manifest')
        return issues
    for chapter in chapters:
        pattern = r'<section\b[^>]*\bdata-chapter="' + re.escape(chapter['id']) + r'"[^>]*>[\s\S]*?</section>'
        match = re.search(pattern, book_text)
        if not match:
            issues.append('Missing book chapter: ' + chapter['id'])
            continue
        source = Page(match[0])
        actual = pages[chapter['file']]
        src_txt = normalize_text(source.chapter_text)
        act_txt = normalize_text(actual.chapter_text)
        if not src_txt or not act_txt or src_txt != act_txt:
            issues.append('Chapter text changed/lost: ' + chapter['id'])
    return issues


def check_search_records(records, pages):
    """Check search destinations and ensure the index is loaded lazily."""
    issues = []
    if not records:
        issues.append('Empty search index')
    indexed_files = set()
    for record in records:
        file, separator, anchor = record['url'].partition('#')
        if not separator or file not in pages or anchor not in pages[file].ids:
            issues.append('Broken search target ' + record['url'])
        else:
            indexed_files.add(file)
    for file in sorted(f for f in pages if f.startswith('read/')):
        if records and file not in indexed_files:
            issues.append('Page missing from search index: ' + file)
    for file, page in pages.items():
        if any('search-index.js' in src for src in page.assets):
            issues.append('Search index not lazy: ' + file)
    return issues


def check_css(css):
    """Check the responsive breakpoint, dark-theme rule and offline resources."""
    issues = []
    if '@media(max-width:740px)' not in css or ':root[data-theme="dark"]' not in css:
        issues.append('Missing responsive/theme CSS')
    if REMOTE_CSS_RE.search(css):
        issues.append('Remote CSS dependency')
    return issues


def main():
    manifest = json.loads((ROOT / 'research/site-manifest.json').read_text(encoding='utf-8'))
    raw_pages = {p['file']: (ROOT / p['file']).read_text(encoding='utf-8') for p in manifest['pages']}
    pages = {f: Page(txt) for f, txt in raw_pages.items()}
    book_text = (ROOT / 'AI-Harness调研报告.html').read_text(encoding='utf-8')
    book = Page(book_text)
    issues, checked = check_pages(pages, book, ROOT)
    for f, txt in raw_pages.items():
        leaks = find_personal_paths(txt)
        if leaks:
            issues.append(f'{f}: personal path leaked ({leaks[0]})')
    disk_read = sorted(f'read/{p.name}' for p in (ROOT / 'read').glob('*.html'))
    manifest_read = sorted(f for f in pages if f.startswith('read/'))
    if disk_read != manifest_read:
        issues.append(f'Orphan/missing read/ HTML pages: disk={len(disk_read)} manifest={len(manifest_read)}')
    route_issues, original_ids = check_routes(manifest['routes'], pages, book_text)
    issues.extend(route_issues)
    legacy = json.loads((ROOT / 'research/legacy-anchors.json').read_text(encoding='utf-8'))['anchors']
    legacy_issues, legacy_fallbacks = check_legacy_anchors(legacy, manifest['routes'], book_text)
    issues.extend(legacy_issues)
    chapters = [p for p in manifest['pages'] if p['kind'] == 'chapter']
    issues.extend(check_chapter_pages(chapters, pages, book_text))
    tools = [p for p in manifest['pages'] if p['kind'] == 'tool']
    issues.extend(check_tool_pages(tools, pages, book_text))
    if len(tools) != 58 or len(pages) != 72:
        issues.append('Unexpected page coverage')
    if sum(p.tables for p in pages.values()) != book.tables or sum(p.diagrams for p in pages.values()) != book.diagrams:
        issues.append('Lost/duplicated tables or diagrams')
    index = (ROOT / 'site-assets/search-index.js').read_text(encoding='utf-8')
    idx_leaks = find_personal_paths(index)
    if idx_leaks:
        issues.append(f'site-assets/search-index.js: personal path leaked ({idx_leaks[0]})')
    records = json.loads(index.removeprefix('globalThis.HARNESS_SEARCH=').removesuffix(';\n'))
    issues.extend(check_search_records(records, pages))
    css = (ROOT / 'site-assets/reading.css').read_text(encoding='utf-8')
    issues.extend(check_css(css))
    result = {
        'method': 'Static HTML parsing, exact chapter/profile text comparison and local route/asset checks; no browser rendering',
        'pages': len(pages),
        'tool_pages': len(tools),
        'legacy_anchors': len(original_ids),
        'old_positional_anchors': len(legacy),
        'old_anchors_to_profile': legacy_fallbacks,
        'search_records': len(records),
        'local_links_checked': checked,
        'tables': sum(p.tables for p in pages.values()),
        'diagrams': sum(p.diagrams for p in pages.values()),
        'page_sha256': {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in pages},
        'book_sha256': hashlib.sha256(book_text.encode()).hexdigest(),
        'issues': issues,
    }
    (ROOT / 'research/qa/site-check.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({k: v for k, v in result.items() if k != 'page_sha256'}, ensure_ascii=False, indent=2))
    return bool(issues)


if __name__ == "__main__":
    raise SystemExit(main())
