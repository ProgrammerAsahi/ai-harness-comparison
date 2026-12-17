// MIT. Offline interactive UI controller for the Harness Quantification Explorer.
// Depends on window.__QUANT_CORE__ (explorer-core.js) and the inlined pure math engine.
(() => {
  'use strict';

  const CORE = window.__QUANT_CORE__;
  if (!CORE || !CORE.schema || !Array.isArray(CORE.records)) {
    const main = document.getElementById('app-main');
    if (main) {
      main.innerHTML = '<div class="notice">未能加载离线核心数据（<code>explorer-core.js</code>）。请确认 <code>explorer.html</code> 与 <code>explorer-core.js</code> 位于同一目录。</div>';
    }
    return;
  }

  const { meta, schema, records } = CORE;
  const fieldById = Object.fromEntries(schema.fields.map(f => [f.id, f]));
  const groupById = Object.fromEntries(schema.groups.map(g => [g.id, g]));
  const recordByCode = Object.fromEntries(records.map(r => [r.code, r]));
  const relatedMap = new Map();
  for (const rp of (schema.related_pairs || [])) {
    relatedMap.set(`${rp.a}|${rp.b}`, rp.why);
    relatedMap.set(`${rp.b}|${rp.a}`, rp.why);
  }

  const STATUS_LABELS = {
    known: '已知存在',
    known_absent: '已知不存在',
    unknown: '未知',
    not_applicable: '不适用',
  };

  const CHOICE_LABELS = {
    agreed: '双编码一致',
    gpt: '采纳 GPT-6.2 Sol',
    gemini: '采纳 Gemini 4 Hydrogen',
    neither: '双编码均未采纳（由裁决重定）',
  };

  const EV_KIND_LABELS = {
    source_code: '源码快照',
    official_doc: '官方文档',
    release_note: '发布说明',
    config_schema: '配置定义',
    issue_or_pr: '议题 / PR',
    inferred: '公开文档推断',
  };

  const state = {
    view: 'matrix',
    // Matrix filters
    search: '',
    cat: 'ALL',
    src: 'ALL',
    group: 'ALL',
    hl: 'NONE',
    sort: 'code',
    showFacets: false,
    // Compare state
    a: recordByCode.A01 ? 'A01' : records[0].code,
    b: recordByCode.A02 ? 'A02' : (records[1] ? records[1].code : records[0].code),
    gate: DEFAULT_GATE_COST,
    diffFilter: 'diff',
    expandedFields: new Set(),
    // Drawer state
    drawerCell: null, // { code, fid }
    drawerToken: 0,
    lastFocus: null,
  };

  // Lazy JSONP evidence loader (works identically on file:// and HTTPS)
  const evPromises = new Map();
  function loadEvidence(code) {
    if (window.__QUANT_EV__ && window.__QUANT_EV__[code]) {
      return Promise.resolve(window.__QUANT_EV__[code]);
    }
    if (evPromises.has(code)) return evPromises.get(code);
    const p = new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = `explorer-data/${code.toLowerCase()}.js`;
      s.async = true;
      s.onload = () => {
        if (window.__QUANT_EV__ && window.__QUANT_EV__[code]) {
          resolve(window.__QUANT_EV__[code]);
        } else {
          evPromises.delete(code);
          reject(new Error(`证据文件已加载，但未注册 ${code} 数据`));
        }
      };
      s.onerror = () => {
        evPromises.delete(code);
        reject(new Error(`未能加载 explorer-data/${code.toLowerCase()}.js`));
      };
      document.head.appendChild(s);
    });
    evPromises.set(code, p);
    return p;
  }

  // Utilities
  function esc(val) {
    return String(val ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function safeHref(url) {
    const s = String(url || '').trim();
    if (!s) return '';
    if (/^(https?:\/\/|\.\.\/|\.\/|[a-zA-Z0-9_./-]+\.html(#.*)?$)/.test(s)) return s;
    return '';
  }

  function unpackUrl(u, prefixes) {
    if (!u) return '';
    if (Array.isArray(u)) {
      const pre = (prefixes && prefixes[u[0]]) || '';
      return pre + String(u[1] || '');
    }
    return String(u);
  }

  function fmtNum(v, digits = 3) {
    if (v === null || v === undefined || Number.isNaN(v)) return '—';
    return Number(v).toFixed(digits);
  }

  function fmtPct(v) {
    if (v === null || v === undefined || Number.isNaN(v)) return '—';
    return `${Math.round(Number(v) * 100)}%`;
  }

  function hasUnresolved(entry) {
    return Boolean(entry && entry.f && Array.isArray(entry.f.unresolved) && entry.f.unresolved.length > 0);
  }

  function isAdjudicated(entry) {
    if (!entry) return false;
    if (entry.sb && entry.sb !== 'coders_agree') return true;
    if (entry.fm && Object.keys(entry.fm).length > 0) return true;
    return false;
  }

  function isLeadEntry(entry) {
    if (!entry) return false;
    if (entry.sb === 'lead') return true;
    if (entry.fm && Object.values(entry.fm).some(x => x && x.sb === 'lead')) return true;
    return false;
  }

  function valueLabels(field, entry) {
    if (!entry) return ['—'];
    if (entry.s === 'unknown') {
      const r = (schema.unknown_reasons && schema.unknown_reasons[entry.ur]) || entry.ur || '原因未注明';
      return [`未知（${r}）`];
    }
    if (entry.s === 'not_applicable') {
      return ['不适用'];
    }
    if (entry.s === 'known_absent') {
      if (entry.v === null || entry.v === undefined || (Array.isArray(entry.v) && entry.v.length === 0)) {
        return ['无（已知不存在）'];
      }
      if (Array.isArray(entry.v)) {
        return entry.v.map(x => field.vocab[x] || String(x));
      }
      return [field.vocab[entry.v] || String(entry.v)];
    }
    if (Array.isArray(entry.v)) {
      if (entry.v.length === 0) return ['（空集合）'];
      return entry.v.map(x => field.vocab[x] || String(x));
    }
    if (entry.v === null || entry.v === undefined) return ['—'];
    return [field.vocab[entry.v] || String(entry.v)];
  }

  function rawValueText(entry) {
    if (!entry || entry.v === null || entry.v === undefined) return '';
    if (Array.isArray(entry.v)) return entry.v.join(', ');
    return String(entry.v);
  }

  function formatFacetValue(facetSpec, fieldSpec, raw) {
    if (raw === null || raw === undefined) return '未注明';
    if (typeof raw === 'boolean') return raw ? '是' : '否';
    if (Array.isArray(raw)) {
      if (raw.length === 0) return '无';
      return raw.map(x => (facetSpec.vocab && facetSpec.vocab[x]) || (fieldSpec.vocab && fieldSpec.vocab[x]) || String(x)).join('、');
    }
    return (facetSpec.vocab && facetSpec.vocab[raw]) || (fieldSpec.vocab && fieldSpec.vocab[raw]) || String(raw);
  }

  function renderFocusFacetsInline(field, entry) {
    const focusIds = (schema.focus_facets && schema.focus_facets[field.id]) || [];
    if (!focusIds.length || !entry.f) return '';
    const specById = Object.fromEntries((field.facets || []).map(fc => [fc.id, fc]));
    const lines = [];
    for (const fcId of focusIds) {
      if (!(fcId in entry.f)) continue;
      const raw = entry.f[fcId];
      if (raw === null || raw === undefined || (Array.isArray(raw) && raw.length === 0)) continue;
      const spec = specById[fcId] || { id: fcId, label: fcId, vocab: {} };
      lines.push(`<div><strong>${esc(spec.label)}：</strong>${esc(formatFacetValue(spec, field, raw))}</div>`);
    }
    if (!lines.length) return '';
    return `<div class="cell-facets">${lines.join('')}</div>`;
  }

  function statusChipHtml(entry) {
    if (!entry) return '';
    const map = {
      known: 'chip-known',
      known_absent: 'chip-absent',
      unknown: 'chip-unk',
      not_applicable: 'chip-na',
    };
    const cls = map[entry.s] || 'chip-na';
    let label = STATUS_LABELS[entry.s] || entry.s;
    if (entry.s === 'unknown' && entry.ur) {
      const reason = (schema.unknown_reasons && schema.unknown_reasons[entry.ur]) || entry.ur;
      label += ` · ${reason}`;
    }
    return `<span class="chip ${cls}">${esc(label)}</span>`;
  }

  function renderEvidenceCardsHtml(cards, prefixes) {
    if (!Array.isArray(cards) || cards.length === 0) {
      return '<div style="color:var(--muted);font-size:12.5px">无额外证据卡记录。</div>';
    }
    return cards.map(c => {
      const kind = EV_KIND_LABELS[c.k] || c.k || '证据';
      const url = safeHref(unpackUrl(c.u, prefixes));
      const locText = [c.l, c.ln ? `行 ${c.ln}` : ''].filter(Boolean).join(' · ');
      const linkHtml = url
        ? `<a href="${esc(url)}" target="_blank" rel="noopener">来源链接 ↗</a>`
        : '';
      return `<div class="ev-card">
        <div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:4px">
          <span class="chip chip-facet">${esc(kind)}</span>
          <span style="font-size:11.5px;color:var(--muted)">${c.dt ? `采集 ${esc(c.dt)} ` : ''}${linkHtml}</span>
        </div>
        ${locText ? `<div class="ev-loc">${esc(locText)}</div>` : ''}
        ${c.nt ? `<div class="ev-note">${esc(c.nt)}</div>` : ''}
      </div>`;
    }).join('');
  }

  function renderEvidenceBlock(entry, evBundle, fid) {
    if (!evBundle || !evBundle.fields || !evBundle.fields[fid]) {
      return '<div style="color:var(--muted);font-size:12.5px">未找到该字段的原始证据条目。</div>';
    }
    const ev = evBundle.fields[fid];
    const prefixes = evBundle.prefixes || [];
    const parts = [];
    if (entry.c === 'neither') {
      if (ev.n_gpt) parts.push(`<p style="margin:0 0 6px;font-size:13px"><strong>GPT-6.2 Sol 原说明：</strong>${esc(ev.n_gpt)}</p>`);
      if (ev.ev && ev.ev.length) {
        parts.push(`<div style="font-size:12px;color:var(--muted);margin-top:4px">GPT-6.2 Sol 证据卡</div>${renderEvidenceCardsHtml(ev.ev, prefixes)}`);
      }
      if (ev.n_gem) parts.push(`<p style="margin:10px 0 6px;font-size:13px"><strong>Gemini 4 Hydrogen 原说明：</strong>${esc(ev.n_gem)}</p>`);
      if (ev.ev_gem && ev.ev_gem.length) {
        parts.push(`<div style="font-size:12px;color:var(--muted);margin-top:4px">Gemini 4 Hydrogen 证据卡</div>${renderEvidenceCardsHtml(ev.ev_gem, prefixes)}`);
      }
    } else {
      if (ev.n) {
        parts.push(`<p style="margin:0 0 8px;font-size:13px"><strong>编码说明：</strong>${esc(ev.n)}</p>`);
      }
      parts.push(renderEvidenceCardsHtml(ev.ev, prefixes));
    }
    return parts.join('');
  }

  // DOM References
  const el = {
    tabMatrix: document.getElementById('tab-matrix'),
    tabCompare: document.getElementById('tab-compare'),
    viewMatrix: document.getElementById('view-matrix'),
    viewCompare: document.getElementById('view-compare'),
    // Matrix
    mxSearch: document.getElementById('mx-search'),
    mxCat: document.getElementById('mx-cat'),
    mxSrc: document.getElementById('mx-src'),
    mxGroup: document.getElementById('mx-group'),
    mxHl: document.getElementById('mx-hl'),
    mxSort: document.getElementById('mx-sort'),
    mxFacets: document.getElementById('mx-facets'),
    mxCount: document.getElementById('mx-count'),
    mxTable: document.getElementById('mx-table'),
    // Compare
    cmpA: document.getElementById('cmp-a'),
    cmpB: document.getElementById('cmp-b'),
    cmpAMeta: document.getElementById('cmp-a-meta'),
    cmpBMeta: document.getElementById('cmp-b-meta'),
    cmpSwap: document.getElementById('cmp-swap'),
    cmpNeighbours: document.getElementById('cmp-neighbours'),
    cmpSummary: document.getElementById('cmp-summary'),
    cmpBars: document.getElementById('cmp-bars'),
    cmpFilterBtns: Array.from(document.querySelectorAll('.pill-btn[data-filter]')),
    cmpDiffCount: document.getElementById('cmp-diff-count'),
    cmpTable: document.getElementById('cmp-table'),
    // Drawer
    drawerBackdrop: document.getElementById('drawer-backdrop'),
    drawer: document.getElementById('drawer'),
    drawerTitle: document.getElementById('drawer-title'),
    drawerSub: document.getElementById('drawer-sub'),
    drawerClose: document.getElementById('drawer-close'),
    drawerBody: document.getElementById('drawer-body'),
  };

  function populateSelects() {
    // Matrix group dropdown
    for (const g of schema.groups) {
      const opt = document.createElement('option');
      opt.value = g.id;
      opt.textContent = `${g.id} · ${g.name}（${g.fields.length} 字段）`;
      el.mxGroup.appendChild(opt);
    }
    // Matrix sort by reference config
    const optGrp = document.createElement('optgroup');
    optGrp.label = '按与某配置的结构距离升序（d_obs，门控 0.75）';
    for (const rec of records) {
      const opt = document.createElement('option');
      opt.value = `ref:${rec.code}`;
      opt.textContent = `距 ${rec.code} · ${rec.product} 由近到远`;
      optGrp.appendChild(opt);
    }
    el.mxSort.appendChild(optGrp);

    // Compare pickers A & B
    const mkOpt = rec => {
      const o = document.createElement('option');
      o.value = rec.code;
      const srcTag = rec.closed ? '闭源' : '开源';
      o.textContent = `${rec.code} · ${rec.product}（${rec.entry}｜${srcTag}）`;
      return o;
    };
    for (const rec of records) {
      el.cmpA.appendChild(mkOpt(rec));
      el.cmpB.appendChild(mkOpt(rec));
    }
  }

  // URL hash sync
  function syncHash(push = false) {
    const hash = formatRouteHash({
      view: state.view,
      a: state.a,
      b: state.b,
      gate: state.gate,
      group: state.group,
      cell: state.drawerCell ? `${state.drawerCell.code}.${state.drawerCell.fid}` : null,
    });
    if (window.location.hash !== hash) {
      try {
        if (push) history.pushState(null, '', hash);
        else history.replaceState(null, '', hash);
      } catch {
        window.location.hash = hash;
      }
    }
  }

  function applyHash() {
    const parsed = parseRouteHash(window.location.hash);
    state.view = parsed.view;
    if (parsed.a && recordByCode[parsed.a]) state.a = parsed.a;
    if (parsed.b && recordByCode[parsed.b]) state.b = parsed.b;
    if (ALLOWED_GATE_COSTS.includes(parsed.gate)) state.gate = parsed.gate;
    if (parsed.group && (parsed.group === 'ALL' || groupById[parsed.group])) {
      state.group = parsed.group;
      el.mxGroup.value = state.group;
    }
    renderActiveView();
    if (parsed.cell) {
      const [code, fid] = parsed.cell.split('.');
      if (recordByCode[code] && fieldById[fid]) {
        openDrawer(code, fid, false);
        return;
      }
    }
    if (state.drawerCell) closeDrawer(false);
  }

  function switchView(view, push = true) {
    state.view = view;
    if (view === 'compare' && state.drawerCell) closeDrawer(false);
    renderActiveView();
    syncHash(push);
  }

  function renderActiveView() {
    const isMatrix = state.view === 'matrix';
    el.tabMatrix.setAttribute('aria-selected', String(isMatrix));
    el.tabCompare.setAttribute('aria-selected', String(!isMatrix));
    el.viewMatrix.hidden = !isMatrix;
    el.viewCompare.hidden = isMatrix;
    if (isMatrix) renderMatrix();
    else renderCompare();
  }

  // ==================== VIEW 1: MATRIX ====================
  function getVisibleGroupsAndFields(query) {
    let groups = state.group === 'ALL'
      ? schema.groups
      : schema.groups.filter(g => g.id === state.group);
    const exactField = /^f\d{2}$/i.test(query) ? query.toUpperCase() : null;
    if (exactField && fieldById[exactField]) {
      const f = fieldById[exactField];
      const g = groupById[f.group];
      return {
        groups: [{ id: g.id, name: g.name, fields: [exactField] }],
        fields: [f],
        matchedByFieldId: true,
      };
    }
    const fields = [];
    for (const g of groups) {
      for (const fid of g.fields) fields.push(fieldById[fid]);
    }
    return { groups, fields, matchedByFieldId: false };
  }

  function recordMatchesQuery(rec, fields, q) {
    if (!q) return true;
    const hay = `${rec.code} ${rec.id} ${rec.product} ${rec.ver} ${rec.entry} ${rec.perm}`.toLowerCase();
    if (hay.includes(q)) return true;
    for (const f of fields) {
      const entry = rec.fields[f.id];
      if (!entry) continue;
      const labels = valueLabels(f, entry).join(' ').toLowerCase();
      const raw = rawValueText(entry).toLowerCase();
      if (labels.includes(q) || raw.includes(q)) return true;
    }
    return false;
  }

  function cellMatchesHighlight(entry, hl) {
    if (hl === 'NONE') return true;
    if (hl === 'unknown') return entry.s === 'unknown';
    if (hl === 'adjudicated') return isAdjudicated(entry);
    if (hl === 'lead') return isLeadEntry(entry);
    if (hl === 'unresolved') return hasUnresolved(entry);
    return true;
  }

  function renderMatrix() {
    const q = state.search.trim().toLowerCase();
    const { groups, fields, matchedByFieldId } = getVisibleGroupsAndFields(q);

    let rows = records.filter(rec => {
      if (state.cat !== 'ALL' && rec.group !== state.cat) return false;
      if (state.src === 'open' && rec.closed) return false;
      if (state.src === 'closed' && !rec.closed) return false;
      if (q && !matchedByFieldId && !recordMatchesQuery(rec, fields, q)) return false;
      return true;
    });

    // Optional reference distance calculation
    let refCode = null;
    const refMetrics = new Map();
    if (state.sort.startsWith('ref:')) {
      const candidate = state.sort.slice(4);
      if (recordByCode[candidate]) {
        refCode = candidate;
        const refRec = recordByCode[refCode];
        for (const rec of rows) {
          if (rec.code === refCode) {
            refMetrics.set(rec.code, { self: true, d_obs: -1 });
          } else {
            const cmp = comparePair(refRec.fields, rec.fields, schema, DEFAULT_GATE_COST);
            refMetrics.set(rec.code, cmp);
          }
        }
      }
    }

    rows = rows.slice().sort((a, b) => {
      if (refCode) {
        const ma = refMetrics.get(a.code);
        const mb = refMetrics.get(b.code);
        if (ma.self) return -1;
        if (mb.self) return 1;
        const da = ma.d_obs ?? 99;
        const db = mb.d_obs ?? 99;
        if (Math.abs(da - db) > 1e-12) return da - db;
        return a.code.localeCompare(b.code);
      }
      if (state.sort === 'known') {
        if (b.known !== a.known) return b.known - a.known;
        return a.code.localeCompare(b.code);
      }
      return a.code.localeCompare(b.code);
    });

    el.mxCount.textContent = `显示 ${rows.length} / ${records.length} 个配置 · ${fields.length} / ${schema.fields.length} 个字段`;

    // Build table HTML
    const grpCells = groups.map(g => `<th colspan="${g.fields.length}">${esc(g.id)} · ${esc(g.name)}</th>`).join('');
    const fldCells = fields.map(f => {
      const shortQ = f.question.length > 26 ? `${f.question.slice(0, 25)}…` : f.question;
      return `<th title="${esc(f.id + '：' + f.question)}"><div><code>${esc(f.id)}</code></div><div style="font-weight:500;color:var(--muted);margin-top:2px">${esc(shortQ)}</div></th>`;
    }).join('');

    const bodyRows = rows.map(rec => {
      const srcChip = rec.closed
        ? '<span class="chip chip-closed">闭源</span>'
        : '<span class="chip chip-open">开源</span>';
      let refLine = '';
      if (refCode) {
        const m = refMetrics.get(rec.code);
        if (m && m.self) {
          refLine = '<div class="cfg-ref-metric">★ 当前参照配置</div>';
        } else if (m) {
          refLine = `<div class="cfg-ref-metric">d=${fmtNum(m.d_obs)} · 覆 ${fmtPct(m.coverage)} · [${fmtNum(m.bounds[0], 2)},${fmtNum(m.bounds[1], 2)}]</div>`;
        }
      }
      const sticky = `<td class="sticky-col">
        <div class="cfg-title">
          <span class="cfg-code">${esc(rec.code)}</span>
          <span>${esc(rec.product)}</span>
          ${srcChip}
        </div>
        <div class="cfg-meta">
          <span>${esc(rec.entry)}</span>
          <span>·</span>
          <span>已知 ${rec.known}/36</span>
          <a href="${esc(rec.profile)}">档案 ↗</a>
          <button type="button" class="cell-mini" data-quick-cmp="${esc(rec.code)}" title="在两工具差异展开中以此为配置 A">对比</button>
        </div>
        ${refLine}
      </td>`;

      const cells = fields.map(f => {
        const entry = rec.fields[f.id];
        const labels = valueLabels(f, entry);
        let mainText;
        if (labels.length <= 2) {
          mainText = labels.join('、');
        } else {
          mainText = `${labels.slice(0, 2).join('、')} +${labels.length - 2}`;
        }
        const tags = [];
        if (entry.sb === 'lead') tags.push('<span class="cell-mini">lead</span>');
        else if (isAdjudicated(entry)) tags.push('<span class="cell-mini">裁决</span>');
        if (hasUnresolved(entry)) tags.push('<span class="cell-mini">含疑似</span>');
        if (entry.ln && entry.ln.length) tags.push('<span class="cell-mini" title="含校验提醒">!</span>');

        const active = state.drawerCell && state.drawerCell.code === rec.code && state.drawerCell.fid === f.id;
        const dimmed = !cellMatchesHighlight(entry, state.hl);
        const cls = [
          'cell-btn',
          `st-${entry.s}`,
          active ? 'is-active' : '',
          dimmed ? 'dimmed' : '',
        ].filter(Boolean).join(' ');

        const facetsHtml = state.showFacets ? renderFocusFacetsInline(f, entry) : '';
        return `<td>
          <button type="button" class="${cls}" data-code="${esc(rec.code)}" data-fid="${esc(f.id)}" title="${esc(rec.code + ' ' + f.id + '：' + labels.join('、'))}">
            <div>${esc(mainText)}</div>
            ${tags.length ? `<div class="cell-tags">${tags.join('')}</div>` : ''}
            ${facetsHtml}
          </button>
        </td>`;
      }).join('');

      return `<tr>${sticky}${cells}</tr>`;
    }).join('');

    el.mxTable.innerHTML = `
      <thead>
        <tr class="group-row">
          <th class="sticky-col" rowspan="2">本地配置（${rows.length}）</th>
          ${grpCells}
        </tr>
        <tr class="field-row">${fldCells}</tr>
      </thead>
      <tbody>
        ${bodyRows || `<tr><td colspan="${fields.length + 1}" style="padding:24px;text-align:center;color:var(--muted)">没有符合当前筛选条件的配置。</td></tr>`}
      </tbody>
    `;
  }

  // ==================== EVIDENCE DRAWER ====================
  function openDrawer(code, fid, updateHash = true) {
    const rec = recordByCode[code];
    const field = fieldById[fid];
    if (!rec || !field) return;
    const entry = rec.fields[fid];
    if (!entry) return;

    state.lastFocus = document.activeElement;
    state.drawerCell = { code, fid };
    const token = ++state.drawerToken;

    // Highlight active cell in matrix
    el.mxTable.querySelectorAll('.cell-btn.is-active').forEach(b => b.classList.remove('is-active'));
    const activeBtn = el.mxTable.querySelector(`.cell-btn[data-code="${code}"][data-fid="${fid}"]`);
    if (activeBtn) activeBtn.classList.add('is-active');

    el.drawerTitle.textContent = `${rec.code} · ${rec.product} — ${field.id}`;
    el.drawerSub.textContent = `${groupById[field.group].id} ${groupById[field.group].name} · ${field.question}`;

    const labels = valueLabels(field, entry);
    const raw = rawValueText(entry);
    const settledLabel = (schema.settled_labels && schema.settled_labels[entry.sb]) || entry.sb || '—';
    const choiceLabel = CHOICE_LABELS[entry.c] || entry.c || '—';

    // Facets list
    let facetsHtml = '';
    if (entry.f && Object.keys(entry.f).length > 0) {
      const specById = Object.fromEntries((field.facets || []).map(fc => [fc.id, fc]));
      const items = [];
      for (const [fcId, val] of Object.entries(entry.f)) {
        if (fcId === 'unresolved' && (!val || (Array.isArray(val) && val.length === 0))) continue;
        const spec = specById[fcId] || { id: fcId, label: fcId === 'unresolved' ? '证据不足的疑似成员（不计入主集合）' : fcId, vocab: {} };
        const fm = entry.fm && entry.fm[fcId];
        const fmBadge = fm ? ` <span class="chip ${fm.sb === 'lead' ? 'chip-lead' : 'chip-facet'}">${esc((schema.settled_labels && schema.settled_labels[fm.sb]) || fm.sb)}</span>` : '';
        const fmNote = fm && fm.r ? `<div style="font-size:12px;color:var(--muted);margin-top:2px">子维度裁决：${esc(fm.r)}${fm.ae ? `（${esc(fm.ae)}）` : ''}</div>` : '';
        items.push(`<li style="margin:5px 0"><strong>${esc(spec.label)}：</strong>${esc(formatFacetValue(spec, field, val))}${fmBadge}${fmNote}</li>`);
      }
      if (items.length) {
        facetsHtml = `<div style="margin-top:10px"><div style="font-size:12px;color:var(--muted);font-weight:650">子维度记录（当前仅用于展示说明，不计入主结构距离）</div><ul style="margin:4px 0 0;padding-left:18px;font-size:13px">${items.join('')}</ul></div>`;
      }
    }

    // Lint advisory notices
    const lintHtml = (entry.ln && entry.ln.length)
      ? `<div class="lint-box"><strong>数据校验提醒（非报错）：</strong><ul style="margin:4px 0 0;padding-left:18px">${entry.ln.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>`
      : '';

    // Adjudication section
    let adjHtml = '';
    if (entry.r || entry.ae || isAdjudicated(entry)) {
      const readers = rec.readers && Object.keys(rec.readers).length
        ? `<div style="font-size:12px;color:var(--muted);margin-top:6px">裁决参与：${Object.entries(rec.readers).map(([k, v]) => `${esc(k)}=${esc(v)}`).join(' · ')}</div>`
        : '';
      adjHtml = `<section class="drawer-sec">
        <h3>裁决记录</h3>
        <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px">
          <span class="chip ${entry.sb === 'lead' ? 'chip-lead' : 'chip-facet'}">${esc(settledLabel)}</span>
          <span class="chip chip-facet">${esc(choiceLabel)}</span>
        </div>
        ${entry.r ? `<p style="margin:0 0 6px;font-size:13.5px">${esc(entry.r)}</p>` : ''}
        ${entry.ae ? `<div style="font-size:12.5px;color:var(--muted)">裁决证据摘要：${esc(entry.ae)}</div>` : ''}
        ${readers}
      </section>`;
    }

    // Environment premises
    const premItems = Object.entries(rec.prem || {})
      .filter(([, v]) => v !== null && v !== undefined && v !== '')
      .map(([k, v]) => `<code>${esc(k)}</code>=${esc(typeof v === 'object' ? JSON.stringify(v) : String(v))}`)
      .join(' · ');

    el.drawerBody.innerHTML = `
      <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:14px">
        <a class="chip chip-open" style="text-decoration:none;padding:4px 9px;font-size:12.5px" href="${esc(rec.profile)}">阅读主报告 ${esc(rec.code)} 档案 ↗</a>
        <button type="button" id="drawer-go-cmp" style="padding:4px 10px;font-size:12.5px">在「两工具差异展开」中对比 ${esc(rec.code)} →</button>
      </div>

      <section class="drawer-sec">
        <h3>核定状态与取值</h3>
        <div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:8px">
          ${statusChipHtml(entry)}
          <span class="chip ${entry.sb === 'lead' ? 'chip-lead' : 'chip-facet'}">${esc(settledLabel)}</span>
          ${entry.cf ? `<span class="chip chip-facet">置信度：${esc(entry.cf)}</span>` : ''}
        </div>
        <div style="font-size:15px;font-weight:700;margin-bottom:4px">${esc(labels.join('、'))}</div>
        ${raw ? `<div style="font-size:12px;color:var(--muted)">码本原值：<code>${esc(raw)}</code></div>` : ''}
        ${facetsHtml}
        ${lintHtml}
      </section>

      ${adjHtml}

      <section class="drawer-sec">
        <h3>编码说明与原始证据卡</h3>
        <div id="drawer-ev-slot" style="font-size:13px;color:var(--muted)">正在按需加载 ${esc(rec.code)} 证据包…</div>
      </section>

      <section class="drawer-sec">
        <h3>配置快照与字段口径</h3>
        <div style="font-size:12.5px;color:var(--muted);line-height:1.7">
          <div><strong>配置 ID：</strong><code>${esc(rec.id)}</code></div>
          <div><strong>版本／提交：</strong><code>${esc(rec.ver)}</code> · <strong>入口：</strong><code>${esc(rec.entry)}</code> · <strong>权限档：</strong><code>${esc(rec.perm)}</code></div>
          ${premItems ? `<div style="margin-top:4px"><strong>环境前提：</strong>${premItems}</div>` : ''}
          ${field.hint ? `<div style="margin-top:6px"><strong>字段判定口径：</strong>${esc(field.hint)}</div>` : ''}
        </div>
      </section>
    `;

    const goCmpBtn = document.getElementById('drawer-go-cmp');
    if (goCmpBtn) {
      goCmpBtn.addEventListener('click', () => {
        state.a = code;
        if (state.b === code) {
          const nbs = nearestNeighbours(code, records, schema, state.gate, 1);
          if (nbs.length) state.b = nbs[0].code;
        }
        closeDrawer(false);
        switchView('compare', true);
      });
    }

    el.drawerBackdrop.hidden = false;
    el.drawer.hidden = false;
    el.drawerClose.focus();
    if (updateHash) syncHash(false);

    loadEvidence(code).then(evBundle => {
      if (state.drawerToken !== token) return;
      const slot = document.getElementById('drawer-ev-slot');
      if (slot) slot.innerHTML = renderEvidenceBlock(entry, evBundle, fid);
    }).catch(err => {
      if (state.drawerToken !== token) return;
      const slot = document.getElementById('drawer-ev-slot');
      if (slot) slot.innerHTML = `<div class="lint-box">${esc(err.message)}</div>`;
    });
  }

  function closeDrawer(updateHash = true) {
    state.drawerCell = null;
    state.drawerToken++;
    el.drawer.hidden = true;
    el.drawerBackdrop.hidden = true;
    el.mxTable.querySelectorAll('.cell-btn.is-active').forEach(b => b.classList.remove('is-active'));
    if (updateHash) syncHash(false);
    if (state.lastFocus && typeof state.lastFocus.focus === 'function') {
      try { state.lastFocus.focus(); } catch {}
    }
    state.lastFocus = null;
  }

  // ==================== VIEW 2: PAIRWISE COMPARE ====================
  function renderPickerMeta(rec, container) {
    const srcChip = rec.closed
      ? '<span class="chip chip-closed">纯闭源文档</span>'
      : '<span class="chip chip-open">开源源码快照</span>';
    container.innerHTML = `
      ${srcChip}
      <span>版本 <code>${esc(rec.ver)}</code></span>
      <span>已知 <strong>${rec.known}/36</strong></span>
      <a href="${esc(rec.profile)}">主报告档案 ↗</a>
    `;
  }

  function renderCompare() {
    const recA = recordByCode[state.a] || records[0];
    const recB = recordByCode[state.b] || records[1] || records[0];
    state.a = recA.code;
    state.b = recB.code;
    el.cmpA.value = recA.code;
    el.cmpB.value = recB.code;

    renderPickerMeta(recA, el.cmpAMeta);
    renderPickerMeta(recB, el.cmpBMeta);

    const cmp = comparePair(recA.fields, recB.fields, schema, state.gate);

    // 1. Top-5 structural neighbours of Config A
    const nbs = nearestNeighbours(recA.code, records, schema, state.gate, 5);
    el.cmpNeighbours.innerHTML = nbs.map(nb => {
      const rel = relatedMap.get(`${recA.code}|${nb.code}`);
      const active = nb.code === recB.code;
      return `<button type="button" class="nb-btn ${active ? 'active' : ''}" data-nb="${esc(nb.code)}" aria-pressed="${active}">
        <div><strong>${esc(nb.code)} · ${esc(nb.product)}</strong> ${nb.closed ? '<span class="chip chip-closed">闭源</span>' : ''}${rel ? ` <span class="chip chip-facet" title="${esc(rel)}">同源/亲缘</span>` : ''}</div>
        <div class="nb-metrics">d_obs=${fmtNum(nb.d_obs)} · 覆 ${fmtPct(nb.coverage)} · [${fmtNum(nb.bounds[0], 2)}, ${fmtNum(nb.bounds[1], 2)}]</div>
      </button>`;
    }).join('');

    // 2. Four summary cards
    const sameCfg = recA.code === recB.code;
    const relPair = relatedMap.get(`${recA.code}|${recB.code}`);
    const width = cmp.bounds[1] - cmp.bounds[0];
    const gGroup = cmp.groups.find(g => g.id === 'G');
    const gAffects = gGroup && gGroup.gated === 'gate_mismatch';

    el.cmpSummary.innerHTML = `
      <div class="stat-card">
        <div class="stat-label">观测结构差异度 d_obs</div>
        <div class="stat-val">${fmtNum(cmp.d_obs)}</div>
        <div class="stat-sub">${sameCfg ? '同一配置对比，差异为 0' : (relPair ? `同源/亲缘提示：${esc(relPair)}` : '0 = 共同已知字段全同，1 = 全异；仅统计双方均已知维度')}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">共同已知证据覆盖率</div>
        <div class="stat-val">${fmtPct(cmp.coverage)}</div>
        <div class="stat-sub">按组加权有效覆盖（约 ${cmp.knownFieldSlots} / ${cmp.totalFieldSlots} 槽位）${cmp.coverage < 0.8 ? '；存在较多未知项，请重点看右侧上下界' : ''}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">理论上下界 [d_min, d_max]</div>
        <div class="stat-val">[${fmtNum(cmp.bounds[0], 2)}, ${fmtNum(cmp.bounds[1], 2)}]</div>
        <div class="stat-sub">区间宽度 ${fmtNum(width, 3)}（全部未知字段同取 0 或全取 1 时的最窄／最宽可能）</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">G 组门控代价（F25 存在分歧时）</div>
        <div class="gate-btns" role="group" aria-label="门控代价切换">
          ${ALLOWED_GATE_COSTS.map(g => `<button type="button" class="gate-btn" data-gate="${g}" aria-pressed="${state.gate === g}">${g === 1 ? '1.0' : String(g)}</button>`).join('')}
        </div>
        <div class="stat-sub" style="margin-top:6px">${gAffects ? '当前两配置 F25 存在分歧，切换此参数会直接改变 G 组贡献。' : '当前两配置 F25 未形成「一方有、一方无」分歧，切换门控代价不改变本对数值。'}</div>
      </div>
    `;

    // 3. 9-group horizontal contribution bar chart
    el.cmpBars.innerHTML = cmp.groups.map(g => {
      const pct = Math.max(0, Math.min(100, (g.contribution / g.weight) * 100));
      const hasUnk = g.coverage < 0.9999;
      let extra = `覆盖 ${g.knownFields}/${g.totalFields}`;
      if (g.gated === 'gate_mismatch') extra = `门控分歧（代价 ${state.gate}）`;
      else if (g.gated === 'both_absent') extra = '均无外部桥接（0）';
      else if (g.gated === 'gate_unknown') extra = 'F25 未知（未计入）';
      return `<div class="gbar-row" data-jump-group="${esc(g.id)}" role="button" tabindex="0" title="点击跳转到 ${esc(g.id)} 组字段明细">
        <div><strong>${esc(g.id)}</strong> · ${esc(g.name)}</div>
        <div class="gbar-track"><div class="gbar-fill ${hasUnk ? 'has-unk' : ''}" style="width:${pct.toFixed(1)}%"></div></div>
        <div class="gbar-num">+${fmtNum(g.contribution)} · ${esc(extra)}</div>
      </div>`;
    }).join('');

    // 4. Filter buttons state
    for (const btn of el.cmpFilterBtns) {
      btn.setAttribute('aria-pressed', String(btn.dataset.filter === state.diffFilter));
    }

    // 5. Field-by-field comparison table
    let shownCount = 0;
    const rowsHtml = [];

    for (const g of cmp.groups) {
      const grpFields = groupById[g.id].fields;
      const visible = grpFields.filter(fid => {
        const fd = cmp.fields[fid];
        if (state.diffFilter === 'all') return true;
        if (state.diffFilter === 'diff') {
          return (fd.diff !== null && fd.diff > 1e-12) || fd.gated === 'gate_mismatch';
        }
        if (state.diffFilter === 'unknown') {
          return fd.diff === null && fd.gated !== 'absorbed_by_gate';
        }
        return true;
      });
      if (!visible.length) continue;

      let gateNote = '';
      if (g.gated === 'gate_mismatch') gateNote = ` · F25 存在分歧，G 组按门控代价 ${state.gate} 计入，F26–F28 不重复计分`;
      else if (g.gated === 'both_absent') gateNote = ' · 两者均无外部桥接，F26–F28 统一记 0';
      else if (g.gated === 'gate_unknown') gateNote = ' · F25 至少一方未知，G 组整组不计入覆盖率';

      rowsHtml.push(`<tr class="diff-group-hdr" id="diff-grp-${esc(g.id)}">
        <td colspan="5">${esc(g.id)} · ${esc(g.name)} — 固定预算贡献 +${fmtNum(g.contribution)} / ${fmtNum(g.weight)} · 组内覆盖 ${fmtPct(g.coverage)}${esc(gateNote)}</td>
      </tr>`);

      for (const fid of visible) {
        shownCount++;
        const f = fieldById[fid];
        const fd = cmp.fields[fid];
        const ea = recA.fields[fid];
        const eb = recB.fields[fid];

        let badge;
        if (fd.gated === 'absorbed_by_gate') {
          badge = '<span class="diff-badge diff-unk">门控吸收</span>';
        } else if (fd.gated === 'gate_unknown' || fd.diff === null) {
          badge = '<span class="diff-badge diff-unk">未计入</span>';
        } else if (fd.diff <= 1e-12) {
          badge = '<span class="diff-badge diff-0">0.00</span>';
        } else if (fd.diff >= 0.9999) {
          badge = `<span class="diff-badge diff-1">${fd.gated === 'gate_mismatch' ? `门控 ${state.gate}` : '1.00'}</span>`;
        } else {
          badge = `<span class="diff-badge diff-mid">${fd.diff.toFixed(2)}</span>`;
        }

        const renderSide = entry => {
          const labels = valueLabels(f, entry);
          const facetsHtml = renderFocusFacetsInline(f, entry);
          const extraTags = [];
          if (entry.sb === 'lead') extraTags.push('<span class="chip chip-lead">lead</span>');
          else if (isAdjudicated(entry)) extraTags.push('<span class="chip chip-facet">经裁决</span>');
          if (hasUnresolved(entry)) extraTags.push('<span class="chip chip-unk">含疑似</span>');
          return `<div>${statusChipHtml(entry)} ${extraTags.join(' ')}</div>
            <div style="margin-top:4px;font-weight:600">${esc(labels.join('、'))}</div>
            ${facetsHtml}`;
        };

        const expanded = state.expandedFields.has(fid);
        rowsHtml.push(`<tr>
          <td style="min-width:190px">
            <div><code>${esc(fid)}</code></div>
            <div style="font-size:12.5px;color:var(--muted);margin-top:2px">${esc(f.question)}</div>
          </td>
          <td style="white-space:nowrap">
            <div>${badge}</div>
            <div style="font-size:11.5px;color:var(--muted);margin-top:4px">${fd.contribution > 0 ? `+${fmtNum(fd.contribution)}` : '—'}</div>
          </td>
          <td>${renderSide(ea)}</td>
          <td>${renderSide(eb)}</td>
          <td style="white-space:nowrap">
            <button type="button" data-expand-fid="${esc(fid)}" aria-expanded="${expanded}">${expanded ? '收起证据 ▴' : '展开证据 ▾'}</button>
          </td>
        </tr>`);

        if (expanded) {
          rowsHtml.push(`<tr class="expand-row" data-expand-row="${esc(fid)}">
            <td colspan="5">
              <div class="ev-split" id="cmp-ev-${esc(fid)}">
                <div class="ev-col" style="color:var(--muted)">正在加载 ${esc(recA.code)} 与 ${esc(recB.code)} 的原始证据…</div>
                <div class="ev-col" style="color:var(--muted)">请稍候…</div>
              </div>
            </td>
          </tr>`);
        }
      }
    }

    el.cmpDiffCount.textContent = `当前显示 ${shownCount} / ${schema.fields.length} 个字段`;

    el.cmpTable.innerHTML = `
      <thead>
        <tr>
          <th>字段</th>
          <th>差异 / 贡献</th>
          <th>配置 A：${esc(recA.code)} · ${esc(recA.product)}</th>
          <th>配置 B：${esc(recB.code)} · ${esc(recB.product)}</th>
          <th>证据对照</th>
        </tr>
      </thead>
      <tbody>
        ${rowsHtml.join('') || `<tr><td colspan="5" style="padding:24px;text-align:center;color:var(--muted)">当前筛选下没有字段。<button type="button" id="cmp-show-all-btn" style="margin-left:8px">切换为「全部 36 字段」</button></td></tr>`}
      </tbody>
    `;

    const showAllBtn = document.getElementById('cmp-show-all-btn');
    if (showAllBtn) {
      showAllBtn.addEventListener('click', () => {
        state.diffFilter = 'all';
        renderCompare();
      });
    }

    // Hydrate any expanded evidence rows
    for (const fid of state.expandedFields) {
      hydrateExpandedCompareRow(recA, recB, fid);
    }
  }

  function hydrateExpandedCompareRow(recA, recB, fid) {
    const slot = document.getElementById(`cmp-ev-${fid}`);
    if (!slot) return;
    const renderOneCol = (rec, evBundle, err) => {
      const entry = rec.fields[fid];
      const settled = (schema.settled_labels && schema.settled_labels[entry.sb]) || entry.sb || '';
      const adjNote = entry.r ? `<div style="font-size:12.5px;margin:0 0 8px;padding:7px 9px;background:var(--surface);border-radius:6px"><strong>裁决（${esc(settled)}）：</strong>${esc(entry.r)}${entry.ae ? ` <span style="color:var(--muted)">（${esc(entry.ae)}）</span>` : ''}</div>` : '';
      const body = err
        ? `<div class="lint-box">${esc(err.message)}</div>`
        : renderEvidenceBlock(entry, evBundle, fid);
      return `<div class="ev-col">
        <h4>${esc(rec.code)} · ${esc(rec.product)} <span style="font-weight:400;color:var(--muted)">(${esc(rec.ver)})</span></h4>
        ${adjNote}
        ${body}
      </div>`;
    };

    Promise.all([
      loadEvidence(recA.code).then(d => ({ d })).catch(e => ({ e })),
      loadEvidence(recB.code).then(d => ({ d })).catch(e => ({ e })),
    ]).then(([ra, rb]) => {
      const currentSlot = document.getElementById(`cmp-ev-${fid}`);
      if (!currentSlot || state.a !== recA.code || state.b !== recB.code) return;
      currentSlot.innerHTML = renderOneCol(recA, ra.d, ra.e) + renderOneCol(recB, rb.d, rb.e);
    });
  }

  // ==================== EVENT BINDINGS ====================
  el.tabMatrix.addEventListener('click', () => switchView('matrix', true));
  el.tabCompare.addEventListener('click', () => switchView('compare', true));

  // Matrix filter events
  let searchTimer = null;
  el.mxSearch.addEventListener('input', () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.search = el.mxSearch.value;
      renderMatrix();
    }, 120);
  });
  el.mxCat.addEventListener('change', () => { state.cat = el.mxCat.value; renderMatrix(); });
  el.mxSrc.addEventListener('change', () => { state.src = el.mxSrc.value; renderMatrix(); });
  el.mxGroup.addEventListener('change', () => { state.group = el.mxGroup.value; syncHash(false); renderMatrix(); });
  el.mxHl.addEventListener('change', () => { state.hl = el.mxHl.value; renderMatrix(); });
  el.mxSort.addEventListener('change', () => { state.sort = el.mxSort.value; renderMatrix(); });
  el.mxFacets.addEventListener('change', () => { state.showFacets = el.mxFacets.checked; renderMatrix(); });

  el.mxTable.addEventListener('click', ev => {
    const cmpBtn = ev.target.closest('[data-quick-cmp]');
    if (cmpBtn) {
      const code = cmpBtn.dataset.quickCmp;
      state.a = code;
      const nbs = nearestNeighbours(code, records, schema, state.gate, 1);
      if (nbs.length) state.b = nbs[0].code;
      state.expandedFields.clear();
      switchView('compare', true);
      return;
    }
    const cellBtn = ev.target.closest('.cell-btn[data-code][data-fid]');
    if (cellBtn) {
      openDrawer(cellBtn.dataset.code, cellBtn.dataset.fid, true);
    }
  });

  // Drawer events
  el.drawerClose.addEventListener('click', () => closeDrawer(true));
  el.drawerBackdrop.addEventListener('click', () => closeDrawer(true));
  document.addEventListener('keydown', ev => {
    if (ev.key === 'Escape' && !el.drawer.hidden) closeDrawer(true);
  });

  // Compare events
  el.cmpA.addEventListener('change', () => {
    state.a = el.cmpA.value;
    state.expandedFields.clear();
    syncHash(false);
    renderCompare();
  });
  el.cmpB.addEventListener('change', () => {
    state.b = el.cmpB.value;
    state.expandedFields.clear();
    syncHash(false);
    renderCompare();
  });
  el.cmpSwap.addEventListener('click', () => {
    [state.a, state.b] = [state.b, state.a];
    state.expandedFields.clear();
    syncHash(false);
    renderCompare();
  });
  el.cmpNeighbours.addEventListener('click', ev => {
    const btn = ev.target.closest('[data-nb]');
    if (!btn) return;
    state.b = btn.dataset.nb;
    state.expandedFields.clear();
    syncHash(false);
    renderCompare();
  });
  el.cmpSummary.addEventListener('click', ev => {
    const btn = ev.target.closest('[data-gate]');
    if (!btn) return;
    const g = Number(btn.dataset.gate);
    if (ALLOWED_GATE_COSTS.includes(g)) {
      state.gate = g;
      syncHash(false);
      renderCompare();
    }
  });
  el.cmpBars.addEventListener('click', ev => {
    const row = ev.target.closest('[data-jump-group]');
    if (!row) return;
    const gid = row.dataset.jumpGroup;
    let target = document.getElementById(`diff-grp-${gid}`);
    if (!target && state.diffFilter !== 'all') {
      state.diffFilter = 'all';
      renderCompare();
      target = document.getElementById(`diff-grp-${gid}`);
    }
    if (target) target.scrollIntoView({ behavior: 'smooth', block: 'center' });
  });
  el.cmpBars.addEventListener('keydown', ev => {
    if (ev.key === 'Enter' || ev.key === ' ') {
      const row = ev.target.closest('[data-jump-group]');
      if (row) {
        ev.preventDefault();
        row.click();
      }
    }
  });
  for (const btn of el.cmpFilterBtns) {
    btn.addEventListener('click', () => {
      state.diffFilter = btn.dataset.filter;
      renderCompare();
    });
  }
  el.cmpTable.addEventListener('click', ev => {
    const btn = ev.target.closest('[data-expand-fid]');
    if (!btn) return;
    const fid = btn.dataset.expandFid;
    if (state.expandedFields.has(fid)) state.expandedFields.delete(fid);
    else state.expandedFields.add(fid);
    renderCompare();
  });

  window.addEventListener('hashchange', applyHash);

  // Boot
  populateSelects();
  applyHash();
})();
