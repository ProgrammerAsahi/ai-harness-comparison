// MIT. Build-time Markdown/math rendering with self-contained font assets.
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { createHash } from 'node:crypto';

const require = createRequire(import.meta.url);
const location = name => process.env.HARNESS_NODE_MODULES ? path.join(process.env.HARNESS_NODE_MODULES, name) : name;
const { Marked } = require(location('marked'));
const katex = require(location('katex'));
const katexDist = path.dirname(require.resolve(location('katex')));

function math(tex, displayMode) {
  const rendered = katex.renderToString(tex, {
    displayMode, output: 'htmlAndMathml', throwOnError: true, strict: 'error',
    trust: false, maxExpand: 1000, maxSize: 20,
  });
  return displayMode ? `<div class="math-display" tabindex="0">${rendered}</div>\n` : rendered;
}

export function createStudyParser() {
  const parser = new Marked({ gfm: true });
  parser.use({ extensions: [
    {
      name: 'displayMath', level: 'block',
      start(source) { const i = source.indexOf('$$\n'); return i < 0 ? undefined : i; },
      tokenizer(source) {
        const match = /^\$\$\n([\s\S]+?)\n\$\$(?:\n|$)/.exec(source);
        if (match) return { type: 'displayMath', raw: match[0], text: match[1].trim() };
      },
      renderer(token) { return math(token.text, true); },
    },
    {
      name: 'inlineMath', level: 'inline',
      start(source) { const i = source.indexOf('$'); return i < 0 ? undefined : i; },
      tokenizer(source) {
        // No space just inside either delimiter and no digit after the closer; an opener
        // such as "$5 " is treated as money rather than TeX.
        const match = /^\$(?![$\s]|\d[\d,.]*\s)((?:\\.|[^\\$\n])+?)(?<!\s)\$(?![$\d])/.exec(source);
        if (match) return { type: 'inlineMath', raw: match[0], text: match[1] };
      },
      renderer(token) { return math(token.text, false); },
    },
  ] });
  return parser;
}

// Give one inline SVG its own style scope and ID namespace, so several can share a page.
export function scopeSvg(svg, prefix) {
  const tag = /<[A-Za-z](?:[^<>"']|"[^"]*"|'[^']*')*>/g;
  const ids = new Set();
  for (const [element] of svg.matchAll(tag)) {
    const id = /\sid=(["'])(.*?)\1/.exec(element)?.[2];
    if (id) ids.add(id);
  }
  // IDs that this figure does not declare are left as they are.
  const rename = id => ids.has(id) ? `${prefix}-${id}` : id;
  const urls = value => value.replace(/url\(\s*(["']?)#([^)"'\s]+)\1\s*\)/g,
    (_, quote, id) => `url(${quote}#${rename(id)}${quote})`);
  // :where() adds no specificity, so page theme rules keep overriding figure rules as before.
  const scope = `:where([data-svg-scope="${prefix}"])`;
  const rules = css => urls(css.replace(/\/\*[\s\S]*?\*\//g, '')).replace(/([^{}]+)\{([^{}]*)\}/g, (_, selectors, body) => {
    const scoped = selectors.split(',').map(selector => {
      const s = selector.trim();
      return /^(svg|:root)(?![\w-])/.test(s) ? s.replace(/^(svg|:root)/, scope) : `${scope} ${s}`;
    });
    return `${scoped.join(',')}{${body}}`;
  });
  return svg
    .replace(/(<style\b[^>]*>)([\s\S]*?)(<\/style>)/g, (_, open, css, close) => {
      // At-rules need their own handling; fail the build rather than emit broken CSS.
      if (css.includes('@')) throw Error(`Unsupported at-rule in SVG style (${prefix})`);
      return open + rules(css) + close;
    })
    .replace(tag, element => urls(element)
      .replace(/(\sid=)(["'])(.*?)\2/g, (_, name, quote, id) => `${name}${quote}${rename(id)}${quote}`)
      .replace(/(\s(?:xlink:)?href=)(["'])#(.*?)\2/g, (_, name, quote, id) => `${name}${quote}#${rename(id)}${quote}`)
      .replace(/(\saria-(?:labelledby|describedby)=)(["'])(.*?)\2/g,
        (_, name, quote, list) => `${name}${quote}${list.split(/\s+/).map(rename).join(' ')}${quote}`))
    .replace(/<svg\b/, `<svg data-svg-scope="${prefix}"`);
}

export function embeddedMathAssets() {
  const fonts = [];
  const sha = data => createHash('sha256').update(data).digest('hex');
  let css = fs.readFileSync(path.join(katexDist, 'katex.min.css'), 'utf8');
  // Modern browser WOFF2 faces suffice; embed bytes, never request a CDN.
  css = css.replace(/src:[^;}]+/g, declaration => {
    const file = /url\(["']?(fonts\/[\w-]+\.woff2)["']?\)/.exec(declaration)?.[1];
    if (!file) throw Error(`Missing WOFF2 face in ${declaration}`);
    const data = fs.readFileSync(path.join(katexDist, file));
    fonts.push({ file, sha256: sha(data), bytes: data.length });
    return `src:url("data:font/woff2;base64,${data.toString('base64')}") format("woff2")`;
  });
  if (/url\((?!["']?data:)/.test(css)) throw Error('Math CSS contains an external resource');
  const license = fs.readFileSync(path.join(katexDist, '..', 'LICENSE'), 'utf8');
  return { css, license, manifest: { renderer: 'KaTeX', version: katex.version, output: 'htmlAndMathml', fonts, license_sha256: sha(license) } };
}
