#!/usr/bin/env python3
"""Check logo provenance, architecture geometry/evidence and dark reading contrast.

Static validation complements Node interaction tests; it is not browser rendering
or a product-runtime test. No network or research cache is required.
"""
import base64
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET


PROFILE_COUNT = 58
SVG_NS = '{http://www.w3.org/2000/svg}'
CONTRAST_PAIRS = [
    ('正文', '#dce7e3', '#18211f'),
    ('次要文字', '#a1b4ae', '#141d1a'),
    ('链接', '#81d4be', '#18211f'),
    ('已访问链接', '#b1cfc5', '#18211f'),
    ('表头', '#d4ecdf', '#25362d'),
    ('代码', '#d6e9df', '#101b19'),
    ('目录当前项', '#dcfff0', '#254639'),
    ('图中强调模块', '#d1e8d9', '#294b3c'),
    ('图注', '#a9c0b1', '#17231f'),
]

DARK = ':root[data-theme="dark"]'
# Role -> (foreground declarations, background declaration) in report-theme.css.
# A declaration is (selector after DARK, property); a '--name' property is read from DARK itself.
CONTRAST_BINDINGS = {
    '正文': ([('', '--ink')], ('', '--paper')),
    '次要文字': ([('', '--muted'), ('.nav-foot', 'color')], ('.sidebar', 'background')),
    '链接': ([('', '--teal')], ('', '--paper')),
    '已访问链接': ([('a:visited', 'color')], ('', '--paper')),
    '表头': ([('th', 'color')], ('thead', 'background')),
    '代码': ([('pre code', 'color')], ('pre', 'background')),
    '目录当前项': ([('.sidebar nav a[aria-current="location"]', 'color')],
              ('.sidebar nav a[aria-current="location"]', 'background')),
    '图中强调模块': ([('.diagram svg text', 'fill')], ('.diagram svg rect[fill="#dceee9"]', 'fill')),
    '图注': ([('.diagram figcaption', 'color')], ('.diagram', 'background')),
}


class Headings(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_heading = False
        self.logo_headings = 0
        self.logos = 0

    def handle_starttag(self, tag, attrs):
        if tag == 'h2':
            self.in_heading = 'tool-heading' in dict(attrs).get('class', '')
            self.logo_headings += self.in_heading
        if tag == 'img' and self.in_heading:
            self.logos += 1

    def handle_endtag(self, tag):
        if tag == 'h2':
            self.in_heading = False


def check_logo_coverage(logos, expected_ids, count=PROFILE_COUNT):
    if {record['id'] for record in logos} != set(expected_ids) or len(logos) != count:
        return ['Logo/profile coverage mismatch']
    return []


def check_logo_asset(record, raw, page):
    issues = []
    prefix = record['id'] + ': '
    if hashlib.sha256(raw).hexdigest() != record['sha256'] or len(raw) != record['bytes']:
        issues.append(prefix + 'logo integrity mismatch')
    if not all(record.get(key) for key in ('source_page', 'source_url', 'retrieved_at', 'note', 'modifications')):
        issues.append(prefix + 'missing provenance')
    uri = 'data:' + record['mime_type'] + ';base64,' + base64.b64encode(raw).decode()
    if uri not in page:
        issues.append(prefix + 'embedded logo differs from source asset')
    if record['mime_type'] == 'image/svg+xml':
        for node in ET.fromstring(raw).iter():
            if node.tag.split('}')[-1] in ('script', 'foreignObject'):
                issues.append(prefix + 'active SVG content')
            for key, value in node.attrib.items():
                if key.split('}')[-1] in ('href', 'src') and not value.startswith(('#', 'data:')):
                    issues.append(prefix + 'external SVG asset')
        if re.search(r'@import|url\(\s*["\']?(?:https?:)?//', raw.decode()):
            issues.append(prefix + 'remote SVG style')
    return issues


def check_architecture_evidence(refs, source_manifest, expected_ids):
    issues = []
    by_url = {record['url']: record for record in source_manifest}
    if set(refs) != set(expected_ids):
        issues.append('Architecture evidence coverage mismatch')
    for key, records in refs.items():
        if not records:
            issues.append(key + ': no architecture evidence')
        for record in records:
            if '/blob/' in record['url']:
                original = by_url.get(record['url'])
                if not original or original['sha256'] != record['sha256']:
                    issues.append(key + ': architecture source mismatch')
            if not record['retrieved_at'] or not re.fullmatch('[0-9a-f]{64}', record['sha256']):
                issues.append(key + ': incomplete architecture provenance')
    return issues


def check_svg_geometry(svg):
    """Return node count, edge count and segment issues for one diagram."""
    if isinstance(svg, str):
        svg = ET.fromstring(svg)
    boxes = [
        tuple(float(node.attrib[key]) for key in ('x', 'y', 'width', 'height'))
        for node in svg.findall(SVG_NS + 'rect') if node.get('data-node')
    ]
    paths = [node for node in svg.findall(SVG_NS + 'path') if node.get('data-edge')]
    issues = []
    for path in paths:
        numbers = list(map(float, re.findall(r'-?\d+(?:\.\d+)?', path.get('d'))))
        points = list(zip(numbers[::2], numbers[1::2]))
        for (x1, y1), (x2, y2) in zip(points, points[1:]):
            if x1 != x2 and y1 != y2:
                issues.append('diagonal edge was not checked')
                continue
            # Endpoints on the edge of a module are allowed.
            for x, y, width, height in boxes:
                if x1 == x2:
                    through = x < x1 < x + width and max(min(y1, y2), y) < min(max(y1, y2), y + height)
                else:
                    through = y < y1 < y + height and max(min(x1, x2), x) < min(max(x1, x2), x + width)
                if through:
                    issues.append('edge ' + path.get('data-edge') + ' crosses a module')
    return len(boxes), len(paths), issues


def luminance(hex):
    rgb = [int(hex[i:i + 2], 16) / 255 for i in [1, 3, 5]]
    rgb = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in rgb]
    return sum(a * b for a, b in zip(rgb, [.2126, .7152, .0722]))


def contrast(a, b):
    x, y = sorted([luminance(a), luminance(b)])
    return (y + .05) / (x + .05)


def screen_declarations(css):
    """Map (selector, property) to the winning value of unconditional and screen rules.

    Print and other conditional at-rules are skipped. Cascade is resolved per identical
    selector (source order and !important), not across different selectors.
    """
    css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    found = {}
    stack = []  # open blocks: (prelude, applies on screen)
    start = 0
    for match in re.finditer(r'[{}]', css):
        chunk = css[start:match.start()]
        start = match.end()
        if match.group() == '{':
            prelude = ' '.join(chunk.rsplit(';', 1)[-1].split())
            applies = not stack or stack[-1][1]
            if prelude.startswith('@'):
                applies = applies and prelude.replace(' ', '') == '@mediascreen'
            stack.append((prelude, applies))
            continue
        if not stack:
            continue
        prelude, applies = stack.pop()
        if not applies or prelude.startswith('@'):
            continue
        for declaration in chunk.split(';'):
            prop, colon, value = declaration.partition(':')
            if not colon:
                continue
            prop, value = prop.strip().lower(), value.strip()
            important = value.lower().endswith('!important')
            if important:
                value = value[:-len('!important')].strip()
            if prop == 'background-color':
                prop = 'background'
            for selector in prelude.split(','):
                key = (selector.strip().replace("'", '"'), prop)
                if important or not found.get(key, ('', False))[1]:
                    found[key] = (value, important)
    return {key: value for key, (value, _) in found.items()}


def theme_colour(declarations, selector, prop):
    """Return the dark-theme colour as #rrggbb, or None if it is absent or not a plain colour."""
    key = DARK if prop.startswith('--') else (DARK + ' ' + selector).strip()
    value = declarations.get((key, prop), '')
    variable = re.fullmatch(r'var\(\s*(--[\w-]+)\s*\)', value)
    if variable:
        value = declarations.get((DARK, variable.group(1)), '')
    value = value.lower()
    if re.fullmatch('#[0-9a-f]{3}', value):
        value = '#' + ''.join(char * 2 for char in value[1:])
    return value if re.fullmatch('#[0-9a-f]{6}', value) else None


def check_contrast(pairs, css):
    """Check each (role, foreground, background) pair against the stylesheet.

    Pairs listed in CONTRAST_PAIRS are measured on the colours their bound rules declare.
    Any other pair is measured as given and only needs both colours to occur in the CSS.
    """
    ratios = []
    issues = []
    declarations = screen_declarations(css)
    for name, fg, bg in pairs:
        if (name, fg, bg) in CONTRAST_PAIRS:
            foregrounds, background = CONTRAST_BINDINGS[name]
            actual_bg = theme_colour(declarations, *background)
            actual = [theme_colour(declarations, *item) for item in foregrounds]
            if actual_bg is None or None in actual:
                issues.append(name + ': theme rule colour not found')
                continue
            differs = actual_bg != bg or any(colour != fg for colour in actual)
            ratio, fg = min((contrast(colour, actual_bg), colour) for colour in actual)
            bg = actual_bg
        else:
            differs = fg not in css or bg not in css
            ratio = contrast(fg, bg)
        ratios.append(dict(element=name, foreground=fg, background=bg, ratio=round(ratio, 2)))
        if differs:
            issues.append(name + ': contrast test color differs from theme')
        if ratio < 4.5:
            issues.append(name + ': insufficient dark text contrast')
    return ratios, issues


def main():
    from profile_architecture import DETAIL, evidence, expected_figures

    root = Path(__file__).resolve().parent.parent
    research = root / 'research'
    page = (root / 'AI-Harness调研报告.html').read_text()
    logos = json.loads((research / 'logo-sources.json').read_text())['logos']
    issues = check_logo_coverage(logos, DETAIL)

    headings = Headings()
    headings.feed(page)
    if (headings.logo_headings, headings.logos) != (PROFILE_COUNT, PROFILE_COUNT):
        issues.append('Expected one embedded logo on each profile H2')
    for record in logos:
        raw = (root / record['file']).read_bytes()
        issues.extend(check_logo_asset(record, raw, page))

    refs = evidence()
    source_manifest = json.loads((research / 'source-manifest.json').read_text())['files']
    issues.extend(check_architecture_evidence(refs, source_manifest, DETAIL))

    geometry = []
    for key in DETAIL:
        for file in expected_figures(key)[1:]:  # short profiles have none
            raw = (root / 'report' / file).read_bytes()
            svg = ET.fromstring(raw)
            nodes, edges, segment_issues = check_svg_geometry(svg)
            if nodes != 8 or edges < 6:
                issues.append(file + ': missing module/flow detail')
            if svg.find(SVG_NS + 'title') is None or svg.find(SVG_NS + 'desc') is None:
                issues.append(file + ': inaccessible diagram')
            issues.extend(file + ': ' + issue for issue in segment_issues)
            geometry.append(dict(file=file, nodes=nodes, edges=edges, sha256=hashlib.sha256(raw).hexdigest()))
    if len(geometry) != sum(len(expected_figures(key)) - 1 for key in DETAIL):
        issues.append('Detailed diagram coverage mismatch')

    ratios, contrast_issues = check_contrast(CONTRAST_PAIRS, (research / 'report-theme.css').read_text())
    issues.extend(contrast_issues)
    detail_diagrams = sum(entry['file'].endswith('-detail.svg') for entry in geometry)
    result = dict(
        method='Static asset/hash, frozen-evidence, orthogonal SVG geometry and calculated dark-theme contrast; no browser rendering',
        html_sha256=hashlib.sha256(page.encode()).hexdigest(),
        logos=len(logos),
        profile_detail_diagrams=detail_diagrams,
        subsystem_diagrams=len(geometry) - detail_diagrams,
        architecture_layouts=sorted({profile['layout'] for profile in DETAIL.values()}),
        dark_text_contrast=ratios,
        geometry=geometry,
        issues=issues,
    )
    (research / 'qa/enhancements-check.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    summary = {key: value for key, value in result.items() if key not in ('geometry', 'dark_text_contrast')}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    raise SystemExit(bool(issues))


if __name__ == "__main__":
    main()
