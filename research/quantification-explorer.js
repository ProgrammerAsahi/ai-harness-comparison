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
  // Own-property lookups only: IDs may come from the URL hash (e.g. "constructor", "__proto__")
  const getOwn = (obj, key) => (obj && Object.hasOwn(obj, key) ? obj[key] : undefined);
  const getRecord = code => getOwn(recordByCode, code);
  const getField = fid => getOwn(fieldById, fid);
  const getGroup = gid => getOwn(groupById, gid);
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
    source_path: '源码定位',
    official_doc: '官方文档',
    release_note: '发布说明',
    config_schema: '配置定义',
    issue_or_pr: '议题 / PR',
    default_release: '当前发行默认',
    inferred: '公开文档推断',
  };

  const PREMISE_LABELS = {
    host_os: '操作系统',
    account_tier: '账号与订阅档位',
    credentials: '登录与凭据',
    default_model: '默认模型',
    workspace: '工作区假设',
    trust: '目录信任与确认',
    other: '其他前提',
  };
  const PREMISE_ORDER = ['host_os', 'account_tier', 'credentials', 'default_model', 'workspace', 'trust', 'other'];

  // Plain-Chinese glossary for high-frequency technical terms inside raw evidence notes
  const PLAIN_TERMS = [
    { re: /\bMCP\b/i, term: 'MCP（Model Context Protocol）', desc: '一种让 AI 工具按统一格式外接外部工具、数据库或数据源的开放协议，可类比“外设通用接口”。' },
    { re: /\bACP\b/, term: 'ACP（Agent Client Protocol）', desc: '编辑器与后台编程代理之间通信的协议，用来把终端代理嵌进 IDE 界面。' },
    { re: /\bA2A\b/, term: 'A2A（Agent-to-Agent）', desc: '不同 AI 代理之间互相发现和派活的通信协议。' },
    { re: /\bCLI\b/i, term: 'CLI（命令行界面）', desc: '在终端窗口里敲命令运行的纯文字程序，没有图形按钮界面。' },
    { re: /\bIDE\b/i, term: 'IDE（集成开发环境）', desc: '像 VS Code、Cursor、Zed 这类带代码编辑器、文件树和调试器的图形开发软件。' },
    { re: /\bLSP\b/i, term: 'LSP（语言服务器协议）', desc: '编辑器用来查语法报错、跳转函数定义和代码补全的后台辅助服务。' },
    { re: /\bworktree\b|工作树/i, term: 'Git Worktree（工作树）', desc: '把同一个 Git 仓库同时检出到多个独立文件夹，让 AI 在副本里改代码、不弄乱你当前正在看的分支。' },
    { re: /\bsandbox\b|沙箱/i, term: 'Sandbox（沙箱）', desc: '把 AI 执行的命令关在受限范围里，限制它读写目录或联网，防止误删文件。' },
    { re: /\bLandlock\b|\bSeatbelt\b|\bbubblewrap\b|\bbwrap\b|\bseccomp\b/i, term: 'Landlock / Seatbelt / bubblewrap', desc: 'Linux 或 macOS 操作系统自带的隔离机制，用来在内核层强制限制进程只能访问指定目录和网络。' },
    { re: /\bDocker\b|\bcontainer\b|容器/i, term: '容器 / Docker', desc: '把工具和依赖打包进独立的轻量运行环境，和宿主机文件与系统配置隔离开。' },
    { re: /\bhook(s)?\b|钩子/i, term: 'Hook（钩子）', desc: '在代理“执行工具前/后、会话结束时”等固定节点自动触发的自定义脚本或检查规则。' },
    { re: /\bsubagent\b|子代理/i, term: 'Subagent（子代理）', desc: '主代理临时派生出来分担搜索、审阅或子任务的独立代理实例，通常拥有独立上下文窗口。' },
    { re: /\bcheckpoint\b|检查点|回滚|snapshot/i, term: 'Checkpoint（检查点）', desc: '在 AI 改文件前自动存下的版本快照，改坏时可以一键退回原状。' },
    { re: /\bcompaction\b|\bcompact\b|摘要压缩/i, term: 'Compaction（上下文压缩）', desc: '对话太长快撑爆模型窗口时，把早期历史自动总结成简短摘要以腾出空间。' },
    { re: /\bJSONL\b|\bSQLite\b/i, term: 'JSONL / SQLite', desc: '常见的本地保存格式：JSONL 是每行一条记录的纯文本日志，SQLite 是单文件轻量本地数据库。' },
    { re: /\bRAG\b|向量库|embedding|检索/i, term: 'RAG / 检索增强', desc: '先把文档切块建索引，需要时按相关性搜出几段再塞给模型，避免整本书都放进上下文。' },
    { re: /\bstdio\b|\bSSE\b|\bHTTP\b|\bWebSocket\b|\bRPC\b/i, term: 'stdio / SSE / RPC / WebSocket', desc: '程序之间传递消息的不同通道方式：stdio 走本机进程管道，其余走本地或远程网络长连接。' },
    { re: /\bOAuth\b|API.?key/i, term: 'OAuth / API Key', desc: '两种登录授权方式：OAuth 是网页账号登录换令牌，API Key 是控制台生成的专用访问密钥。' },
    { re: /\bdaemon\b|\bgateway\b|守护进程|网关/i, term: 'Daemon / Gateway（守护进程/网关）', desc: '一直在后台运行的服务程序，负责接管定时任务、聊天软件消息或网页端远程连接。' },
    { re: /\btranscript\b|\bsession\b|会话日志/i, term: 'Session / Transcript（会话轨迹）', desc: '记录一轮任务里模型发言、工具调用和返回结果的完整历史，用于续跑或复盘。' },
    { re: /\bprompt\b|提示词|AGENTS\.md|CLAUDE\.md/i, term: 'Prompt / 项目指令文件', desc: '发给模型的文字说明或规则文件（如 AGENTS.md），用来约束 AI 的做事风格与边界。' },
    { re: /\btool.?call\b|工具调用|\bshell\b|\bbash\b/i, term: 'Tool Call / Shell', desc: '模型不是只输出文字，而是按约定格式请求外壳去读文件、改代码或跑终端命令。' },
  ];

  const state = {
    view: 'matrix',
    search: '',
    cat: 'ALL',
    src: 'ALL',
    group: 'ALL',
    hl: 'NONE',
    sort: 'code',
    showFacets: false,
    a: recordByCode.A01 ? 'A01' : records[0].code,
    b: recordByCode.A02 ? 'A02' : (records[1] ? records[1].code : records[0].code),
    gate: DEFAULT_GATE_COST,
    diffFilter: 'diff',
    expandedFields: new Set(),
    openDetails: new Set(),
    pendingFocus: null,
    // Scenario view state
    scPreset: 'equal',
    scConstraints: new Set(),
    scWeights: { A: 1, B: 1, C: 1, D: 1, E: 1, F: 1, G: 1, H: 1, I: 1 },
    scRef: '',
    drawerCell: null,
    drawerToken: 0,
    lastFocus: null,
  };

  // Lazy JSONP evidence loader (works identically on file:// and HTTPS)
  const evPromises = new Map();
  function loadEvidence(code) {
    const cached = getOwn(window.__QUANT_EV__, code);
    if (cached) return Promise.resolve(cached);
    if (evPromises.has(code)) return evPromises.get(code);
    const p = new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = `explorer-data/${code.toLowerCase()}.js`;
      s.async = true;
      s.onload = () => {
        const loaded = getOwn(window.__QUANT_EV__, code);
        if (loaded) {
          resolve(loaded);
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
    if (!s || s.startsWith('//')) return '';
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

  function shortSummary(text, maxLen = 36) {
    const s = String(text || '').trim();
    if (!s) return '—';
    const first = s.split(/[。；;\n]/)[0].trim();
    const base = first || s;
    if (base.length <= maxLen) return base;
    return `${base.slice(0, maxLen - 1)}…`;
  }

  function splitProsePoints(text) {
    const s = String(text || '').trim();
    if (!s) return [];
    // Split at top-level '。' / '；' / ';' (outside parentheses) and before circled numerals ①-⑨
    const out = [];
    let buf = '';
    let depth = 0;
    for (let i = 0; i < s.length; i++) {
      const ch = s[i];
      if (ch === '（' || ch === '(') depth++;
      else if ((ch === '）' || ch === ')') && depth > 0) depth--;
      if (depth === 0 && /[①②③④⑤⑥⑦⑧⑨]/.test(ch) && buf.trim()) {
        out.push(buf.trim());
        buf = ch;
        continue;
      }
      buf += ch;
      if (depth === 0 && (ch === '。' || ch === '；' || ch === ';')) {
        const piece = buf.trim().replace(/[；;]+$/, '');
        if (piece) out.push(piece);
        buf = '';
      }
    }
    if (buf.trim()) out.push(buf.trim().replace(/[；;]+$/, ''));
    return out;
  }

  function formatProseBulletsHtml(text) {
    const pts = splitProsePoints(text);
    if (!pts.length) return '';
    return `<ul class="prose-bullets">${pts.map(pt => {
      const m = pt.match(/^((?:[①②③④⑤⑥⑦⑧⑨]\s*)?[^：。；（）()]{1,18}[：])([\s\S]*)$/)
        || pt.match(/^((?:[①②③④⑤⑥⑦⑧⑨]\s*)?[^——。；]{1,18}——)([\s\S]*)$/);
      if (m && m[2].trim()) {
        return `<li><strong>${esc(m[1])}</strong>${esc(m[2].trim())}</li>`;
      }
      return `<li>${esc(pt)}</li>`;
    }).join('')}</ul>`;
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

  function detailsKeyAttr(key) {
    return key ? ` data-details-key="${esc(key)}"` : '';
  }

  function renderGlossaryBox(rawText, detailsKey = '') {
    const text = String(rawText || '');
    const hits = PLAIN_TERMS.filter(item => item.re.test(text));
    const linkFoot = `<div class="term-foot">更多基础概念见：<a href="../../read/basics.html">主报告《从零理解》↗</a> · <a href="index.html#study-h2">方法报告术语表 ↗</a></div>`;
    if (!hits.length) return '';
    return `<details class="term-box"${detailsKeyAttr(detailsKey)}>
      <summary>看不懂里面的专有名词？点看本条涉及的 ${hits.length} 个通俗解释</summary>
      <ul class="term-list">
        ${hits.map(h => `<li><strong>${esc(h.term)}：</strong>${esc(h.desc)}</li>`).join('')}
      </ul>
      ${linkFoot}
    </details>`;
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
        ? `<a href="${esc(url)}" target="_blank" rel="noopener">查看原始来源 ↗</a>`
        : '';
      return `<div class="ev-card">
        <div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:4px">
          <span class="chip chip-facet">${esc(kind)}</span>
          <span style="font-size:11.5px;color:var(--muted)">${c.dt ? `采集 ${esc(c.dt)} ` : ''}${linkHtml}</span>
        </div>
        ${c.nt ? `<div class="ev-note">${esc(c.nt)}</div>` : ''}
        ${locText ? `<div class="ev-loc">${esc(locText)}</div>` : ''}
      </div>`;
    }).join('');
  }

  function collectEvidenceText(entry, evBundle, fid) {
    const chunks = [entry && entry.r, entry && entry.ae];
    const ev = evBundle && getOwn(evBundle.fields, fid);
    if (ev) {
      chunks.push(ev.n, ev.n_gpt, ev.n_gem);
      for (const c of (ev.ev || [])) chunks.push(c.nt, c.l);
      for (const c of (ev.ev_gem || [])) chunks.push(c.nt, c.l);
    }
    return chunks.filter(Boolean).join('\n');
  }

  function renderEvidenceBlock(entry, evBundle, fid, compact = false, detailsKey = '') {
    const ev = evBundle && getOwn(evBundle.fields, fid);
    if (!ev) {
      return '<div style="color:var(--muted);font-size:12.5px">未找到该字段的原始证据条目。</div>';
    }
    const prefixes = evBundle.prefixes || [];

    if (compact) {
      // Progressive disclosure for side-by-side compare:
      // Show 1 key evidence card calmly upfront; tuck dense raw notes & full card list inside <details>.
      const allCards = entry.c === 'neither'
        ? [...(ev.ev || []), ...(ev.ev_gem || [])]
        : (ev.ev || []);
      const primaryCard = allCards.find(c => c.nt) || allCards[0];
      const parts = [];
      if (primaryCard) {
        parts.push(`<div style="font-size:12px;color:var(--muted);margin-bottom:4px">代表性证据（共 ${allCards.length} 条）</div>`);
        parts.push(renderEvidenceCardsHtml([primaryCard], prefixes));
      } else if (ev.n) {
        const shortNote = ev.n.length > 160 ? `${ev.n.slice(0, 158)}…` : ev.n;
        parts.push(`<div class="ev-card"><div class="ev-note">${esc(shortNote)}</div></div>`);
      }

      const detailParts = [];
      if (entry.c === 'neither') {
        if (ev.n_gpt) detailParts.push(`<p style="margin:0 0 8px;font-size:12.5px;line-height:1.65"><strong>GPT-6.2 Sol 编码笔记：</strong>${esc(ev.n_gpt)}</p>`);
        if (ev.ev && ev.ev.length) detailParts.push(`<div style="font-size:12px;color:var(--muted)">GPT-6.2 Sol 证据卡（${ev.ev.length}）</div>${renderEvidenceCardsHtml(ev.ev, prefixes)}`);
        if (ev.n_gem) detailParts.push(`<p style="margin:10px 0 8px;font-size:12.5px;line-height:1.65"><strong>Gemini 4 Hydrogen 编码笔记：</strong>${esc(ev.n_gem)}</p>`);
        if (ev.ev_gem && ev.ev_gem.length) detailParts.push(`<div style="font-size:12px;color:var(--muted)">Gemini 4 Hydrogen 证据卡（${ev.ev_gem.length}）</div>${renderEvidenceCardsHtml(ev.ev_gem, prefixes)}`);
      } else {
        if (ev.n) detailParts.push(`<p style="margin:0 0 8px;font-size:12.5px;line-height:1.65"><strong>完整技术编码笔记：</strong>${esc(ev.n)}</p>`);
        if (allCards.length > 1) {
          detailParts.push(`<div style="font-size:12px;color:var(--muted)">全部原始证据卡（${allCards.length} 条）</div>${renderEvidenceCardsHtml(allCards, prefixes)}`);
        }
      }
      if (detailParts.length) {
        parts.push(`<details class="ev-more"${detailsKeyAttr(detailsKey)}>
          <summary>展开完整技术编码笔记与全部 ${allCards.length} 条源码／文档定位</summary>
          ${detailParts.join('')}
        </details>`);
      }
      return parts.join('');
    }

    // Drawer view: show concise summary + cards cleanly + glossary
    const parts = [];
    if (entry.c === 'neither') {
      if (ev.n_gpt) parts.push(`<p style="margin:0 0 6px;font-size:13px;line-height:1.65"><strong>GPT-6.2 Sol 原说明：</strong>${esc(ev.n_gpt)}</p>`);
      if (ev.ev && ev.ev.length) {
        parts.push(`<div style="font-size:12px;color:var(--muted);margin-top:4px">GPT-6.2 Sol 证据卡</div>${renderEvidenceCardsHtml(ev.ev, prefixes)}`);
      }
      if (ev.n_gem) parts.push(`<p style="margin:10px 0 6px;font-size:13px;line-height:1.65"><strong>Gemini 4 Hydrogen 原说明：</strong>${esc(ev.n_gem)}</p>`);
      if (ev.ev_gem && ev.ev_gem.length) {
        parts.push(`<div style="font-size:12px;color:var(--muted);margin-top:4px">Gemini 4 Hydrogen 证据卡</div>${renderEvidenceCardsHtml(ev.ev_gem, prefixes)}`);
      }
    } else {
      if (ev.n) {
        parts.push(`<p style="margin:0 0 8px;font-size:13px;line-height:1.65"><strong>编码说明：</strong>${esc(ev.n)}</p>`);
      }
      parts.push(renderEvidenceCardsHtml(ev.ev, prefixes));
    }
    parts.push(renderGlossaryBox(collectEvidenceText(entry, evBundle, fid)));
    return parts.join('');
  }

  // DOM References
  const el = {
    skip: document.querySelector('.skip'),
    topbar: document.querySelector('.topbar'),
    main: document.getElementById('app-main'),
    tabMatrix: document.getElementById('tab-matrix'),
    tabCompare: document.getElementById('tab-compare'),
    tabScenario: document.getElementById('tab-scenario'),
    viewMatrix: document.getElementById('view-matrix'),
    viewCompare: document.getElementById('view-compare'),
    viewScenario: document.getElementById('view-scenario'),
    mxSearch: document.getElementById('mx-search'),
    mxCat: document.getElementById('mx-cat'),
    mxSrc: document.getElementById('mx-src'),
    mxGroup: document.getElementById('mx-group'),
    mxHl: document.getElementById('mx-hl'),
    mxSort: document.getElementById('mx-sort'),
    mxFacets: document.getElementById('mx-facets'),
    mxCount: document.getElementById('mx-count'),
    mxTable: document.getElementById('mx-table'),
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
    drawerBackdrop: document.getElementById('drawer-backdrop'),
    drawer: document.getElementById('drawer'),
    drawerTitle: document.getElementById('drawer-title'),
    drawerSub: document.getElementById('drawer-sub'),
    drawerClose: document.getElementById('drawer-close'),
    drawerBody: document.getElementById('drawer-body'),
    scPresets: document.getElementById('sc-presets'),
    scPresetDesc: document.getElementById('sc-preset-desc'),
    scConstraints: document.getElementById('sc-constraints'),
    scClearConstraints: document.getElementById('sc-clear-constraints'),
    scRef: document.getElementById('sc-ref'),
    scGateBtns: document.getElementById('sc-gate-btns'),
    scWeights: document.getElementById('sc-weights'),
    scWeightWarn: document.getElementById('sc-weight-warn'),
    scResetWeights: document.getElementById('sc-reset-weights'),
    scExport: document.getElementById('sc-export'),
    scSummary: document.getElementById('sc-summary'),
    scBuckets: document.getElementById('sc-buckets'),
  };

  function syncViewportMetrics() {
    const cw = document.documentElement.clientWidth;
    if (cw > 0) {
      document.documentElement.style.setProperty('--vw', `${cw}px`);
    }
    const grpRow = el.mxTable && el.mxTable.querySelector('thead tr.group-row');
    if (grpRow) {
      const h = Math.ceil(grpRow.getBoundingClientRect().height);
      if (h > 0) el.mxTable.style.setProperty('--grp-h', `${h}px`);
    }
  }

  // ---- Focus and <details> state across innerHTML re-renders ----
  // Stable selector: id, else parent details key (for <summary>), else data-* attributes, else link target.
  function focusSelector(node) {
    if (node.id) return `#${CSS.escape(node.id)}`;
    const keyed = node.localName === 'summary' && node.parentElement && node.parentElement.dataset.detailsKey;
    if (keyed) return `details[data-details-key="${CSS.escape(keyed)}"] > summary`;
    const attrs = Array.from(node.attributes).filter(a => a.name.startsWith('data-'));
    if (attrs.length) return node.localName + attrs.map(a => `[${a.name}="${CSS.escape(a.value)}"]`).join('');
    const href = node.localName === 'a' && node.getAttribute('href');
    return href ? `a[href="${CSS.escape(href)}"]` : null;
  }

  // Call before replacing innerHTML inside root; pass the result to restoreUiState afterwards.
  function captureUiState(root) {
    root.querySelectorAll('details[data-details-key]').forEach(d => {
      if (d.open) state.openDetails.add(d.dataset.detailsKey);
      else state.openDetails.delete(d.dataset.detailsKey);
    });
    const node = document.activeElement;
    if (!node || !root.contains(node)) return null;
    const region = node.parentElement && node.parentElement.closest('[id]');
    return { node, selector: focusSelector(node), regionId: region ? region.id : null };
  }

  function restoreUiState(root, saved) {
    root.querySelectorAll('details[data-details-key]').forEach(d => {
      d.open = state.openDetails.has(d.dataset.detailsKey);
    });
    if (!saved || saved.node.isConnected) return;
    const target = saved.selector && root.querySelector(saved.selector);
    if (target) {
      target.focus({ preventScroll: true });
      return;
    }
    if (saved.selector && saved.selector.startsWith('details[')) {
      // Evidence rows are hydrated asynchronously; retry once their content is back.
      state.pendingFocus = saved;
      return;
    }
    // The control itself is gone (e.g. a one-shot button): stay in the same region.
    const region = saved.regionId && document.getElementById(saved.regionId);
    const next = region && root.contains(region)
      && (region.querySelector('[aria-pressed="true"]') || region.querySelector('button, input, select, a[href]'));
    if (next) next.focus({ preventScroll: true });
  }

  function populateSelects() {
    for (const g of schema.groups) {
      const opt = document.createElement('option');
      opt.value = g.id;
      opt.textContent = `${g.id} · ${g.name}（${g.fields.length} 字段）`;
      el.mxGroup.appendChild(opt);
    }
    const optGrp = document.createElement('optgroup');
    optGrp.label = '按与某配置的结构距离升序（d_obs，门控 0.75）';
    for (const rec of records) {
      const opt = document.createElement('option');
      opt.value = `ref:${rec.code}`;
      opt.textContent = `距 ${rec.code} · ${rec.product} 由近到远`;
      optGrp.appendChild(opt);
    }
    el.mxSort.appendChild(optGrp);

    const mkOpt = rec => {
      const o = document.createElement('option');
      o.value = rec.code;
      const srcTag = rec.closed ? '闭源' : '开源';
      o.textContent = `${rec.code} · ${rec.product}（${shortSummary(rec.entry, 18)}｜${srcTag}）`;
      return o;
    };
    for (const rec of records) {
      el.cmpA.appendChild(mkOpt(rec));
      el.cmpB.appendChild(mkOpt(rec));
      if (el.scRef) el.scRef.appendChild(mkOpt(rec));
    }
    if (el.scWeights) {
      el.scWeights.innerHTML = schema.groups.map(g => (
        `<div class="sc-w-item">
          <div class="sc-w-top">
            <span><strong>${esc(g.id)}</strong> · ${esc(g.name)}</span>
            <span class="sc-w-pct" id="sc-w-pct-${esc(g.id)}">1（11.1%）</span>
          </div>
          <input type="range" min="0" max="5" step="1" value="1" data-sc-wg="${esc(g.id)}" aria-label="${esc(g.id + ' ' + g.name + ' 权重')}">
        </div>`
      )).join('');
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
      preset: state.scPreset,
      ref: state.scRef || null,
      constraints: state.scConstraints,
      weights: state.scWeights,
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

  function applyScenarioPreset(presetId) {
    const preset = SCENARIO_PRESETS.find(p => p.id === presetId);
    if (!preset) return;
    state.scPreset = preset.id;
    state.scConstraints = new Set(preset.constraints);
    state.scWeights = { ...preset.weights };
  }

  function applyHash() {
    const parsed = parseRouteHash(window.location.hash);
    state.view = parsed.view;
    if (parsed.a && getRecord(parsed.a)) state.a = parsed.a;
    if (parsed.b && getRecord(parsed.b)) state.b = parsed.b;
    if (ALLOWED_GATE_COSTS.includes(parsed.gate)) state.gate = parsed.gate;
    if (parsed.group && (parsed.group === 'ALL' || getGroup(parsed.group))) {
      state.group = parsed.group;
      el.mxGroup.value = state.group;
    }
    if (parsed.view === 'scenario') {
      // The hash fully describes this view: anything missing or invalid means the default.
      if (parsed.preset === 'custom') {
        state.scPreset = 'custom';
        state.scConstraints = new Set(parsed.constraints);
        state.scWeights = { ...parsed.weights };
      } else {
        const known = SCENARIO_PRESETS.some(p => p.id === parsed.preset);
        applyScenarioPreset(known ? parsed.preset : 'equal');
      }
      state.scRef = parsed.ref && getRecord(parsed.ref) ? parsed.ref : '';
    }
    renderActiveView();
    if (parsed.cell) {
      const [code, fid] = parsed.cell.split('.');
      if (getRecord(code) && getField(fid)) {
        openDrawer(code, fid, false);
        return;
      }
    }
    if (state.drawerCell) closeDrawer(false);
  }

  function switchView(view, push = true) {
    state.view = view;
    renderActiveView();
    // Close after the view swap so focus is not returned to a control that is about to be hidden
    if (view !== 'matrix' && state.drawerCell) closeDrawer(false);
    syncHash(push);
    window.scrollTo({ top: 0, left: 0 });
  }

  function renderActiveView() {
    const isMatrix = state.view === 'matrix';
    const isCompare = state.view === 'compare';
    const isScenario = state.view === 'scenario';
    document.body.classList.toggle('mode-matrix', isMatrix);
    el.tabMatrix.setAttribute('aria-selected', String(isMatrix));
    el.tabMatrix.tabIndex = isMatrix ? 0 : -1;
    el.tabCompare.setAttribute('aria-selected', String(isCompare));
    el.tabCompare.tabIndex = isCompare ? 0 : -1;
    if (el.tabScenario) {
      el.tabScenario.setAttribute('aria-selected', String(isScenario));
      el.tabScenario.tabIndex = isScenario ? 0 : -1;
    }
    el.viewMatrix.hidden = !isMatrix;
    el.viewCompare.hidden = !isCompare;
    if (el.viewScenario) el.viewScenario.hidden = !isScenario;
    if (isMatrix) renderMatrix();
    else if (isCompare) renderCompare();
    else renderScenario();
    requestAnimationFrame(syncViewportMetrics);
  }

  // ==================== VIEW 1: MATRIX ====================
  function getVisibleGroupsAndFields(query) {
    let groups = state.group === 'ALL'
      ? schema.groups
      : schema.groups.filter(g => g.id === state.group);
    const exactField = /^f\d{2}$/i.test(query) ? query.toUpperCase() : null;
    if (exactField && getField(exactField)) {
      const f = getField(exactField);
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

    let refCode = null;
    const refMetrics = new Map();
    if (state.sort.startsWith('ref:')) {
      const candidate = state.sort.slice(4);
      if (getRecord(candidate)) {
        refCode = candidate;
        const refRec = getRecord(refCode);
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

    const grpCells = groups.map(g => `<th scope="colgroup" colspan="${g.fields.length}">${esc(g.id)} · ${esc(g.name)}</th>`).join('');
    const fldCells = fields.map(f => {
      const shortQ = f.question.length > 26 ? `${f.question.slice(0, 25)}…` : f.question;
      return `<th scope="col" title="${esc(f.id + '：' + f.question)}"><div><code>${esc(f.id)}</code></div><div style="font-weight:500;color:var(--muted);margin-top:2px">${esc(shortQ)}</div></th>`;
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
      const sticky = `<th scope="row" class="sticky-col">
        <div class="sticky-inner">
          <div class="cfg-title">
            <span class="cfg-code">${esc(rec.code)}</span>
            <span>${esc(rec.product)}</span>
            ${srcChip}
          </div>
          <div class="cfg-meta">
            <span class="cfg-entry" title="${esc(rec.entry)}">${esc(shortSummary(rec.entry, 16))}</span>
            <span>已知 ${rec.known}/36</span>
            <a href="${esc(rec.profile)}">档案 ↗</a>
            <button type="button" class="cell-mini" data-quick-cmp="${esc(rec.code)}" title="在两工具差异展开中以此为配置 A">对比</button>
          </div>
          ${refLine}
        </div>
      </th>`;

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
    requestAnimationFrame(syncViewportMetrics);
  }

  // ==================== EVIDENCE DRAWER ====================
  function renderPremisesList(premObj) {
    if (!premObj || typeof premObj !== 'object') return '';
    const keys = [
      ...PREMISE_ORDER.filter(k => k in premObj),
      ...Object.keys(premObj).filter(k => !PREMISE_ORDER.includes(k)),
    ];
    const items = [];
    for (const k of keys) {
      const raw = premObj[k];
      const text = typeof raw === 'object' && raw !== null ? JSON.stringify(raw) : String(raw ?? '').trim();
      if (!text) continue;
      const label = PREMISE_LABELS[k] || k;
      items.push(`<div class="prem-item"><dt>${esc(label)}</dt><dd>${esc(text)}</dd></div>`);
    }
    if (!items.length) return '';
    return `<details class="ev-more" style="margin-top:10px">
      <summary>展开本配置的评估环境前提（共 ${items.length} 项）</summary>
      <dl class="prem-list">${items.join('')}</dl>
    </details>`;
  }

  function setBackgroundInert(on) {
    for (const node of [el.skip, el.topbar, el.main]) {
      if (node) node.inert = on;
    }
  }

  function isFocusTarget(node) {
    return Boolean(node) && node !== document.body && node !== document.documentElement
      && typeof node.focus === 'function' && node.isConnected && node.getClientRects().length > 0;
  }

  // Previous focus if still usable, else the control for that cell, else the active view's tab.
  function returnFocus(prev, cell) {
    const candidates = [prev];
    if (cell) {
      candidates.push(
        el.mxTable.querySelector(`.cell-btn[data-code="${cell.code}"][data-fid="${cell.fid}"]`),
        el.scBuckets && el.scBuckets.querySelector(`[data-sc-inspect="${cell.code}.${cell.fid}"]`),
      );
    }
    candidates.push(document.querySelector('.tab-btn[aria-selected="true"]'));
    for (const node of candidates) {
      if (!isFocusTarget(node)) continue;
      node.focus();
      if (document.activeElement === node) return;
    }
  }

  function openDrawer(code, fid, updateHash = true) {
    const rec = getRecord(code);
    const field = getField(fid);
    if (!rec || !field) return;
    const entry = getOwn(rec.fields, fid);
    if (!entry) return;

    // Already open (hash changed underneath): keep the original return target
    if (el.drawer.hidden) state.lastFocus = document.activeElement;
    state.drawerCell = { code, fid };
    const token = ++state.drawerToken;

    el.mxTable.querySelectorAll('.cell-btn.is-active').forEach(b => b.classList.remove('is-active'));
    const activeBtn = el.mxTable.querySelector(`.cell-btn[data-code="${code}"][data-fid="${fid}"]`);
    if (activeBtn) activeBtn.classList.add('is-active');

    el.drawerTitle.textContent = `${rec.code} · ${rec.product} — ${field.id}`;
    el.drawerSub.textContent = `${groupById[field.group].id} ${groupById[field.group].name} · ${field.question}`;

    const labels = valueLabels(field, entry);
    const raw = rawValueText(entry);
    const settledLabel = (schema.settled_labels && schema.settled_labels[entry.sb]) || entry.sb || '—';
    const choiceLabel = CHOICE_LABELS[entry.c] || entry.c || '—';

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

    const lintHtml = (entry.ln && entry.ln.length)
      ? `<div class="lint-box"><strong>数据校验提醒（非报错）：</strong><ul style="margin:4px 0 0;padding-left:18px">${entry.ln.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>`
      : '';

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
        ${entry.r ? `<p style="margin:0 0 6px;font-size:13.5px;line-height:1.68">${esc(entry.r)}</p>` : ''}
        ${entry.ae ? `<div style="font-size:12.5px;color:var(--muted);line-height:1.6">裁决证据摘要：${esc(entry.ae)}</div>` : ''}
        ${readers}
      </section>`;
    }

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

      ${field.hint ? `<section class="drawer-sec">
        <h3>字段判定口径（这一列在问什么）</h3>
        <div class="hint-card">${esc(field.hint)}</div>
      </section>` : ''}

      <section class="drawer-sec">
        <h3>配置快照与评估前提</h3>
        <div class="kv-grid">
          <div class="kv-k">配置 ID</div><div class="kv-v"><code>${esc(rec.id)}</code></div>
          <div class="kv-k">版本 / 提交</div><div class="kv-v" title="${esc(rec.ver)}">${rec.ver.length <= 48 ? `<code>${esc(rec.ver)}</code>` : esc(shortSummary(rec.ver, 54))}</div>
          <div class="kv-k">运行入口</div><div class="kv-v" title="${esc(rec.entry)}">${rec.entry.length <= 42 ? `<code>${esc(rec.entry)}</code>` : esc(shortSummary(rec.entry, 50))}</div>
          <div class="kv-k">默认权限档</div><div class="kv-v">${rec.perm.length <= 48 ? `<code>${esc(rec.perm)}</code>` : esc(shortSummary(rec.perm, 54))}</div>
          <div class="kv-k">来源可见性</div><div class="kv-v">${rec.closed ? '纯闭源官方文档推断' : '开源固定提交源码快照'}</div>
        </div>
        ${rec.perm.length > 48 ? `<details class="ev-more" ${splitProsePoints(rec.perm).length <= 6 ? 'open' : ''}>
          <summary>默认权限档要点拆解（共 ${splitProsePoints(rec.perm).length} 条）</summary>
          ${formatProseBulletsHtml(rec.perm)}
        </details>` : ''}
        ${(rec.ver.length > 48 || rec.entry.length > 42) ? `<details class="ev-more">
          <summary>查看完整版本与入口说明</summary>
          ${rec.ver.length > 48 ? `<div style="margin-bottom:8px"><strong style="font-size:12.5px;color:var(--accent)">版本 / 提交说明：</strong>${formatProseBulletsHtml(rec.ver)}</div>` : ''}
          ${rec.entry.length > 42 ? `<div><strong style="font-size:12.5px;color:var(--accent)">运行入口说明：</strong>${formatProseBulletsHtml(rec.entry)}</div>` : ''}
        </details>` : ''}
        ${renderPremisesList(rec.prem)}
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
        switchView('compare', true);
      });
    }

    el.drawerBackdrop.hidden = false;
    el.drawer.hidden = false;
    setBackgroundInert(true);
    el.drawerClose.focus();
    if (updateHash) syncHash(false);

    loadEvidence(code).then(evBundle => {
      if (state.drawerToken !== token) return;
      const slot = document.getElementById('drawer-ev-slot');
      if (slot) slot.innerHTML = renderEvidenceBlock(entry, evBundle, fid, false);
    }).catch(err => {
      if (state.drawerToken !== token) return;
      const slot = document.getElementById('drawer-ev-slot');
      if (slot) slot.innerHTML = `<div class="lint-box">${esc(err.message)}</div>`;
    });
  }

  function closeDrawer(updateHash = true) {
    const cell = state.drawerCell;
    const prev = state.lastFocus;
    state.drawerCell = null;
    state.lastFocus = null;
    state.drawerToken++;
    el.drawer.hidden = true;
    el.drawerBackdrop.hidden = true;
    el.mxTable.querySelectorAll('.cell-btn.is-active').forEach(b => b.classList.remove('is-active'));
    if (updateHash) syncHash(false);
    setBackgroundInert(false);
    returnFocus(prev, cell);
  }

  // ==================== VIEW 2: PAIRWISE COMPARE ====================
  function renderPickerMeta(rec, container) {
    const srcChip = rec.closed
      ? '<span class="chip chip-closed">纯闭源文档</span>'
      : '<span class="chip chip-open">开源源码快照</span>';
    container.innerHTML = `
      <div class="picker-meta-row">
        ${srcChip}
        <span>已知 <strong>${rec.known}/36</strong></span>
        <a href="${esc(rec.profile)}">主报告档案 ↗</a>
      </div>
      <div class="picker-ver" title="${esc('版本 / 提交：' + rec.ver)}">版本：<code>${esc(shortSummary(rec.ver, 46))}</code></div>
    `;
  }

  function findGateMismatchCounterpart(recA) {
    const fa = recA.fields[GATE_FIELD];
    if (!fa || !KNOWN_STATUSES.has(fa.s)) return null;
    const targetPresent = fa.v !== 'present';
    const match = records.find(r => {
      if (r.code === recA.code) return false;
      const fb = r.fields[GATE_FIELD];
      return fb && KNOWN_STATUSES.has(fb.s) && (fb.v === 'present') === targetPresent;
    });
    return match || null;
  }

  function renderCompare() {
    state.pendingFocus = null;
    const uiState = captureUiState(el.viewCompare);
    const recA = getRecord(state.a) || records[0];
    const recB = getRecord(state.b) || records[1] || records[0];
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
    const demoCounterpart = !gAffects ? findGateMismatchCounterpart(recA) : null;

    el.cmpSummary.innerHTML = `
      <div class="stat-card">
        <div>
          <div class="stat-label">观测结构差异度 d_obs</div>
          <div class="stat-val">${fmtNum(cmp.d_obs)}</div>
        </div>
        <div class="stat-sub">${sameCfg ? '同一配置对比，差异为 0' : (relPair ? `同源/亲缘提示：${esc(relPair)}` : '0 = 共同已知字段全同，1 = 全异；仅统计双方均已知维度')}</div>
      </div>
      <div class="stat-card">
        <div>
          <div class="stat-label">共同已知证据覆盖率</div>
          <div class="stat-val">${fmtPct(cmp.coverage)}</div>
        </div>
        <div class="stat-sub">按组加权有效覆盖（约 ${cmp.knownFieldSlots} / ${cmp.totalFieldSlots} 槽位）${cmp.coverage < 0.8 ? '；存在较多未知项，请重点看右侧上下界' : ''}</div>
      </div>
      <div class="stat-card">
        <div>
          <div class="stat-label">理论上下界 [d_min, d_max]</div>
          <div class="stat-val">[${fmtNum(cmp.bounds[0], 2)}, ${fmtNum(cmp.bounds[1], 2)}]</div>
        </div>
        <div class="stat-sub">区间宽度 ${fmtNum(width, 3)}（全部未知字段同取 0 或全取 1 时的最小／最大可能差异）</div>
      </div>
      <div class="stat-card ${gAffects ? 'gate-active' : ''}">
        <div>
          <div class="stat-head">
            <span class="stat-label">G 组门控代价（F25 存在分歧时）</span>
            ${gAffects
              ? '<span class="chip chip-lead">本对已生效</span>'
              : '<span class="chip chip-absent">本对未触发</span>'}
          </div>
          <div class="gate-btns" role="group" aria-label="门控代价切换">
            ${ALLOWED_GATE_COSTS.map(g => `<button type="button" class="gate-btn" data-gate="${g}" aria-pressed="${state.gate === g}">${g === 1 ? '1.0' : String(g)}</button>`).join('')}
          </div>
        </div>
        <div class="stat-sub" style="margin-top:6px">
          ${gAffects
            ? `当前两配置在 F25（多代理协作）上「一方有、一方无」，切换会实时改写 d_obs 与下方 G 组贡献（现为 +${fmtNum(gGroup.contribution)}）。`
            : '这是预期行为：当前两配置在 F25（多代理协作）上相同（或含未知），因此切换此参数不会改变本对数值，仅影响含 F25 分歧的候选近邻排序。'}
        </div>
        ${demoCounterpart ? `<button type="button" class="gate-demo-btn" data-gate-demo="${esc(demoCounterpart.code)}">载入可观察变化的对照：${esc(recA.code)} vs ${esc(demoCounterpart.code)}（${esc(demoCounterpart.product)}）→</button>` : ''}
      </div>
    `;

    // 3. 9-group horizontal contribution bar chart
    el.cmpBars.innerHTML = cmp.groups.map(g => {
      const pct = Math.max(0, Math.min(100, (g.contribution / g.weight) * 100));
      const hasUnk = g.coverage < 0.9999;
      let extra = `覆盖 ${g.knownFields}/${g.totalFields}`;
      if (g.gated === 'gate_mismatch') extra = `门控分歧（代价 ${state.gate}）`;
      else if (g.gated === 'both_absent') extra = '均无多代理协作（0）';
      else if (g.gated === 'gate_unknown') extra = 'F25 未知（未计入）';
      return `<div class="gbar-row" data-jump-group="${esc(g.id)}" role="button" tabindex="0" title="点击跳转到 ${esc(g.id)} 组字段明细">
        <div><strong>${esc(g.id)}</strong> · ${esc(g.name)}</div>
        <div class="gbar-track"><div class="gbar-fill ${hasUnk ? 'has-unk' : ''}" style="width:${pct.toFixed(1)}%"></div></div>
        <div class="gbar-num">+${fmtNum(g.contribution)} · ${esc(extra)}</div>
      </div>`;
    }).join('');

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
      else if (g.gated === 'both_absent') gateNote = ' · 两者均无多代理协作，F26–F28 统一记 0';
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
          <td class="col-field">
            <div><code>${esc(fid)}</code></div>
            <div style="font-size:12.5px;color:var(--muted);margin-top:2px">${esc(f.question)}</div>
          </td>
          <td class="col-diff" data-label="差异 / 固定贡献">
            <div>${badge} <span style="font-size:11.5px;color:var(--muted);margin-left:4px">${fd.contribution > 0 ? `+${fmtNum(fd.contribution)}` : '—'}</span></div>
          </td>
          <td class="col-side" data-label="${esc('配置 A：' + recA.code + ' · ' + recA.product)}">${renderSide(ea)}</td>
          <td class="col-side" data-label="${esc('配置 B：' + recB.code + ' · ' + recB.product)}">${renderSide(eb)}</td>
          <td class="col-act">
            <button type="button" data-expand-fid="${esc(fid)}" aria-expanded="${expanded}">${expanded ? '收起证据 ▴' : '展开证据 ▾'}</button>
          </td>
        </tr>`);

        if (expanded) {
          rowsHtml.push(`<tr class="expand-row" data-expand-row="${esc(fid)}">
            <td colspan="5">
              <div id="cmp-ev-wrap-${esc(fid)}">
                <div class="ev-split" id="cmp-ev-${esc(fid)}">
                  <div class="ev-col" style="color:var(--muted)">正在加载 ${esc(recA.code)} 与 ${esc(recB.code)} 的原始证据…</div>
                  <div class="ev-col" style="color:var(--muted)">请稍候…</div>
                </div>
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

    restoreUiState(el.viewCompare, uiState);

    for (const fid of state.expandedFields) {
      hydrateExpandedCompareRow(recA, recB, fid);
    }
  }

  function hydrateExpandedCompareRow(recA, recB, fid) {
    const wrap = document.getElementById(`cmp-ev-wrap-${fid}`);
    if (!wrap) return;
    const field = fieldById[fid];
    const renderOneCol = (rec, evBundle, err) => {
      const entry = rec.fields[fid];
      const settled = (schema.settled_labels && schema.settled_labels[entry.sb]) || entry.sb || '';
      const labels = valueLabels(field, entry).join('、');
      const summaryLines = [`<div><strong>核定结论：</strong>${esc(labels)}</div>`];
      if (entry.r) {
        summaryLines.push(`<div style="margin-top:4px"><strong>裁决说明（${esc(settled)}）：</strong>${esc(entry.r)}</div>`);
      }
      const body = err
        ? `<div class="lint-box">${esc(err.message)}</div>`
        : renderEvidenceBlock(entry, evBundle, fid, true, `cmp-ev:${fid}:${rec.code}`);
      return `<div class="ev-col">
        <h4><span>${esc(rec.code)} · ${esc(rec.product)}</span><span class="ev-ver" title="${esc(rec.ver)}">${esc(shortSummary(rec.ver, 40))}</span></h4>
        <div class="ev-summary-box">${summaryLines.join('')}</div>
        ${body}
      </div>`;
    };

    Promise.all([
      loadEvidence(recA.code).then(d => ({ d })).catch(e => ({ e })),
      loadEvidence(recB.code).then(d => ({ d })).catch(e => ({ e })),
    ]).then(([ra, rb]) => {
      const currentWrap = document.getElementById(`cmp-ev-wrap-${fid}`);
      if (!currentWrap || state.a !== recA.code || state.b !== recB.code) return;
      const combinedText = [
        field.question,
        field.hint,
        collectEvidenceText(recA.fields[fid], ra.d, fid),
        collectEvidenceText(recB.fields[fid], rb.d, fid),
      ].join('\n');
      const glossaryHtml = renderGlossaryBox(combinedText, `cmp-term:${fid}`);
      const uiState = captureUiState(currentWrap);
      currentWrap.innerHTML = `
        <div class="ev-split" id="cmp-ev-${esc(fid)}">
          ${renderOneCol(recA, ra.d, ra.e)}
          ${renderOneCol(recB, rb.d, rb.e)}
        </div>
        ${glossaryHtml}
      `;
      restoreUiState(currentWrap, uiState);
      const pending = state.pendingFocus;
      const pendingTarget = pending && currentWrap.querySelector(pending.selector);
      if (pendingTarget) {
        state.pendingFocus = null;
        // Only if the reader has not moved focus elsewhere while evidence was loading
        if (document.activeElement === document.body) pendingTarget.focus({ preventScroll: true });
      }
    });
  }

  // ==================== VIEW 3: SCENARIO CONSTRAINTS & CUSTOM WEIGHTS ====================
  let lastScenarioSnapshot = null;

  function renderScenario() {
    if (!el.viewScenario) return;
    const uiState = captureUiState(el.viewScenario);
    if (el.scRef) el.scRef.value = state.scRef;

    // 1. Presets bar
    el.scPresets.innerHTML = SCENARIO_PRESETS.map(p => {
      const active = state.scPreset === p.id;
      return `<button type="button" class="pill-btn" data-sc-preset="${esc(p.id)}" aria-pressed="${active}">${esc(p.name)}</button>`;
    }).join('');
    const activePreset = SCENARIO_PRESETS.find(p => p.id === state.scPreset);
    el.scPresetDesc.textContent = activePreset
      ? activePreset.desc
      : '当前为自定义硬约束或权重组合（可点击上方预设复位，或导出本次配置为 JSON）。';

    // 2. Hard constraints grid (with live single-constraint pass/unknown counts across 52 configs)
    el.scConstraints.innerHTML = SCENARIO_CONSTRAINTS.map(c => {
      const checked = state.scConstraints.has(c.id);
      let pCnt = 0;
      let uCnt = 0;
      for (const r of records) {
        const res = evaluateSingleConstraint(r, c);
        if (res.status === 'pass') pCnt++;
        else if (res.status === 'unknown') uCnt++;
      }
      const tag = c.field ? `<code>${esc(c.field)}</code>` : '<span class="chip chip-facet">元数据</span>';
      return `<label class="sc-c-card ${checked ? 'checked' : ''}">
        <input type="checkbox" data-sc-cid="${esc(c.id)}" ${checked ? 'checked' : ''}>
        <div class="sc-c-body">
          <div class="sc-c-title"><span>${esc(c.label)}</span>${tag}</div>
          <div class="sc-c-desc">${esc(c.desc)}</div>
          <div class="sc-c-stat">单独勾选：满足 ${pCnt} · 未知 ${uCnt} · 不满足 ${records.length - pCnt - uCnt}</div>
        </div>
      </label>`;
    }).join('');

    // 3. Gate cost buttons & 9-group weight sliders
    el.scGateBtns.innerHTML = ALLOWED_GATE_COSTS.map(g => (
      `<button type="button" class="gate-btn" data-sc-gate="${g}" aria-pressed="${state.gate === g}">${g === 1 ? '1.0' : String(g)}</button>`
    )).join('');

    const norm = normalizeGroupWeights(schema.groups, state.scWeights);
    el.scWeightWarn.hidden = Boolean(norm);
    for (const g of schema.groups) {
      const raw = Number(state.scWeights[g.id] ?? 1);
      const pct = norm ? `${(norm[g.id] * 100).toFixed(1)}%` : '0.0%';
      const pctEl = document.getElementById(`sc-w-pct-${g.id}`);
      if (pctEl) pctEl.textContent = `${raw}（${pct}）`;
      const rngEl = el.scWeights.querySelector(`input[data-sc-wg="${g.id}"]`);
      if (rngEl && Number(rngEl.value) !== raw) rngEl.value = String(raw);
    }

    // 4. Evaluate all 52 configs against active constraints + optional weighted distance to reference
    const activeConstraints = SCENARIO_CONSTRAINTS.filter(c => state.scConstraints.has(c.id));
    const refRec = (state.scRef && getRecord(state.scRef)) || null;
    const buckets = { pass: [], unknown: [], fail: [] };

    for (const rec of records) {
      const evalRes = evaluateConstraints(rec, activeConstraints);
      let metric = null;
      if (refRec) {
        if (rec.code === refRec.code) {
          metric = { self: true, d_w: 0, d_eq: 0, coverage: 1, bounds: [0, 0], delta: 0 };
        } else {
          const wCmp = comparePairWeighted(refRec.fields, rec.fields, schema, state.scWeights, state.gate);
          const eqCmp = comparePair(refRec.fields, rec.fields, schema, state.gate);
          const delta = (wCmp.d_obs !== null && eqCmp.d_obs !== null) ? (wCmp.d_obs - eqCmp.d_obs) : null;
          metric = {
            self: false,
            d_w: wCmp.d_obs,
            d_eq: eqCmp.d_obs,
            coverage: wCmp.coverage,
            bounds: wCmp.bounds,
            delta,
          };
        }
      }
      buckets[evalRes.overall].push({ rec, evalRes, metric });
    }

    const sortRows = list => list.sort((a, b) => {
      if (refRec) {
        if (a.metric.self) return -1;
        if (b.metric.self) return 1;
        const da = a.metric.d_w ?? 99;
        const db = b.metric.d_w ?? 99;
        if (Math.abs(da - db) > 1e-12) return da - db;
      }
      return a.rec.code.localeCompare(b.rec.code);
    });
    sortRows(buckets.pass);
    sortRows(buckets.unknown);
    sortRows(buckets.fail);

    lastScenarioSnapshot = {
      exported_at: new Date().toISOString(),
      codebook_version: meta.codebook_version,
      coding_round: meta.coding_round,
      adjudication_round: meta.adjudication_round,
      preset: state.scPreset,
      gate_cost: state.gate,
      reference_config: refRec ? refRec.code : null,
      active_constraints: activeConstraints.map(c => ({ id: c.id, label: c.label, field: c.field || null })),
      group_weights_raw: { ...state.scWeights },
      group_weights_normalized: norm,
      note: '结构差异与硬约束筛选记录，不构成产品优劣评分或跨产品排行榜。',
      counts: { pass: buckets.pass.length, unknown: buckets.unknown.length, fail: buckets.fail.length },
      buckets: {
        pass: buckets.pass.map(x => ({ code: x.rec.code, product: x.rec.product, closed: x.rec.closed, metric: x.metric })),
        unknown: buckets.unknown.map(x => ({
          code: x.rec.code, product: x.rec.product, closed: x.rec.closed,
          unknown_constraints: x.evalRes.unknown.map(u => ({ id: u.id, field: u.field || null, reason: u.unknown_reason || null })),
          metric: x.metric,
        })),
        fail: buckets.fail.map(x => ({
          code: x.rec.code, product: x.rec.product, closed: x.rec.closed,
          failed_constraints: x.evalRes.failed.map(f => f.id),
          metric: x.metric,
        })),
      },
    };

    // 5. Summary bar
    el.scSummary.innerHTML = `
      <div class="sc-stat pass">
        <div class="stat-label">满足全部硬约束（${activeConstraints.length} 项）</div>
        <div class="sc-stat-num">${buckets.pass.length} <span style="font-size:13px;font-weight:500;color:var(--muted)">/ ${records.length}</span></div>
        <div class="stat-sub">${refRec ? `按自定义权重距 ${esc(refRec.code)} 由近到远排列` : '按配置编号排列（未设参照配置）'}</div>
      </div>
      <div class="sc-stat unknown">
        <div class="stat-label">含未知项（待核实，未淘汰）</div>
        <div class="sc-stat-num">${buckets.unknown.length} <span style="font-size:13px;font-weight:500;color:var(--muted)">/ ${records.length}</span></div>
        <div class="stat-sub">无明确违规项，但至少一项硬约束当前证据为未知</div>
      </div>
      <div class="sc-stat fail">
        <div class="stat-label">明确不满足</div>
        <div class="sc-stat-num">${buckets.fail.length} <span style="font-size:13px;font-weight:500;color:var(--muted)">/ ${records.length}</span></div>
        <div class="stat-sub">至少一项硬约束已核实为不满足或闭源排除</div>
      </div>
    `;

    // 6. Render candidate cards per bucket
    const renderCard = ({ rec, evalRes, metric }) => {
      const srcChip = rec.closed
        ? '<span class="chip chip-closed">闭源</span>'
        : '<span class="chip chip-open">开源</span>';
      let metricHtml = '';
      if (metric) {
        if (metric.self) {
          metricHtml = '<div class="sc-card-metrics">★ 当前参照配置（自身对比差异为 0）</div>';
        } else {
          let deltaTag = '';
          if (metric.delta !== null && Math.abs(metric.delta) >= 0.005) {
            const sign = metric.delta > 0 ? '+' : '';
            const cls = metric.delta > 0 ? 'sc-delta-up' : 'sc-delta-down';
            deltaTag = ` <span class="${cls}" title="相对九组等权基线的变化">(${sign}${metric.delta.toFixed(3)})</span>`;
          }
          metricHtml = `<div class="sc-card-metrics">
            <div>加权 d_w = <strong>${fmtNum(metric.d_w)}</strong>${deltaTag} · 等权 d_eq = ${fmtNum(metric.d_eq)}</div>
            <div>加权覆盖 ${fmtPct(metric.coverage)} · 上下界 [${fmtNum(metric.bounds[0], 2)}, ${fmtNum(metric.bounds[1], 2)}]</div>
          </div>`;
        }
      }

      const reasonChips = [];
      for (const f of evalRes.failed) {
        const label = `✗ ${f.constraint.short}`;
        if (f.field) {
          reasonChips.push(`<button type="button" class="sc-reason-btn chip-absent" data-sc-inspect="${esc(rec.code)}.${esc(f.field)}" title="点击查看 ${esc(rec.code)} ${esc(f.field)} 证据">${esc(label)}（${esc(f.field)}）</button>`);
        } else {
          reasonChips.push(`<span class="chip chip-absent">${esc(label)}</span>`);
        }
      }
      for (const u of evalRes.unknown) {
        const ur = u.unknown_reason === 'unresolved_member'
          ? '仅见疑似成员（证据未确认）'
          : ((schema.unknown_reasons && schema.unknown_reasons[u.unknown_reason]) || u.unknown_reason || '未知');
        if (u.field) {
          reasonChips.push(`<button type="button" class="sc-reason-btn chip-unk" data-sc-inspect="${esc(rec.code)}.${esc(u.field)}" title="点击查看 ${esc(rec.code)} ${esc(u.field)} 证据">? ${esc(u.constraint.short)}：${esc(ur)}（${esc(u.field)}）</button>`);
        } else {
          reasonChips.push(`<span class="chip chip-unk">? ${esc(u.constraint.short)}：${esc(ur)}</span>`);
        }
      }
      if (evalRes.overall === 'pass' && evalRes.passed.length) {
        for (const p of evalRes.passed) {
          if (p.field) {
            reasonChips.push(`<button type="button" class="sc-reason-btn chip-known" data-sc-inspect="${esc(rec.code)}.${esc(p.field)}" title="点击查看 ${esc(rec.code)} ${esc(p.field)} 证据">✓ ${esc(p.constraint.short)}</button>`);
          } else {
            reasonChips.push(`<span class="chip chip-known">✓ ${esc(p.constraint.short)}</span>`);
          }
        }
      }

      const cmpBtn = refRec && refRec.code !== rec.code
        ? `<button type="button" data-sc-cmp="${esc(refRec.code)},${esc(rec.code)}">与 ${esc(refRec.code)} 对比 →</button>`
        : `<button type="button" data-sc-setref="${esc(rec.code)}">设为参照</button>`;

      return `<article class="sc-card">
        <div>
          <div class="sc-card-top">
            <div class="sc-card-title">
              <span class="cfg-code">${esc(rec.code)}</span>
              <span>${esc(rec.product)}</span>
              ${srcChip}
            </div>
            <span style="font-size:11.5px;color:var(--muted)">已知 ${rec.known}/36</span>
          </div>
          <div class="sc-card-meta" title="${esc(rec.entry)}">${esc(shortSummary(rec.entry, 34))}</div>
        </div>
        ${metricHtml}
        ${reasonChips.length ? `<div class="sc-reasons">${reasonChips.join('')}</div>` : ''}
        <div class="sc-card-actions">
          <a href="${esc(rec.profile)}">主报告档案 ↗</a>
          ${cmpBtn}
          ${refRec && refRec.code !== rec.code ? `<button type="button" data-sc-setref="${esc(rec.code)}">改设为参照</button>` : ''}
        </div>
      </article>`;
    };

    const parts = [];
    parts.push(`<section class="sc-bucket pass">
      <div class="sc-bucket-head">
        <h3>满足全部硬约束（${buckets.pass.length} 个配置）</h3>
        <span style="font-size:12px;color:var(--muted)">点击绿色条目徽章可直接打开该字段的原始证据抽屉</span>
      </div>
      ${buckets.pass.length
        ? `<div class="sc-cards-grid">${buckets.pass.map(renderCard).join('')}</div>`
        : '<div style="font-size:13px;color:var(--muted);padding:6px 0">当前硬约束组合下没有全部满足的配置；请检查下方「含未知项（待核实）」或放宽某条约束。</div>'}
    </section>`);

    if (buckets.unknown.length > 0) {
      parts.push(`<section class="sc-bucket unknown">
        <div class="sc-bucket-head">
          <h3>含未知项，待核实（${buckets.unknown.length} 个配置）</h3>
          <span style="font-size:12px;color:var(--muted)">这些配置未违反任何已选硬约束，仅因部分机制暂无公开证据而暂列待核实</span>
        </div>
        <div class="sc-cards-grid">${buckets.unknown.map(renderCard).join('')}</div>
      </section>`);
    }

    if (buckets.fail.length > 0) {
      parts.push(`<details class="sc-bucket" data-details-key="sc-fail">
        <summary>明确不满足（${buckets.fail.length} 个配置）— 点此展开查看具体未通过的硬约束</summary>
        <div class="sc-cards-grid">${buckets.fail.map(renderCard).join('')}</div>
      </details>`);
    }

    el.scBuckets.innerHTML = parts.join('');
    restoreUiState(el.viewScenario, uiState);
  }

  function exportScenarioJson() {
    if (!lastScenarioSnapshot) return;
    const blob = new Blob([JSON.stringify(lastScenarioSnapshot, null, 2) + '\n'], { type: 'application/json;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `harness-scenario-${state.scPreset || 'custom'}.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  // ==================== EVENT BINDINGS ====================
  // The hash is the view router, so the skip link moves focus without touching location.hash
  if (el.skip && el.main) {
    el.skip.addEventListener('click', ev => {
      ev.preventDefault();
      el.main.focus();
    });
  }
  el.tabMatrix.addEventListener('click', () => switchView('matrix', true));
  el.tabCompare.addEventListener('click', () => switchView('compare', true));
  if (el.tabScenario) el.tabScenario.addEventListener('click', () => switchView('scenario', true));
  const tabOrder = [
    { el: el.tabMatrix, view: 'matrix' },
    { el: el.tabCompare, view: 'compare' },
    ...(el.tabScenario ? [{ el: el.tabScenario, view: 'scenario' }] : []),
  ];
  for (let i = 0; i < tabOrder.length; i += 1) {
    tabOrder[i].el.addEventListener('keydown', ev => {
      let next = -1;
      if (ev.key === 'ArrowRight') next = (i + 1) % tabOrder.length;
      else if (ev.key === 'ArrowLeft') next = (i - 1 + tabOrder.length) % tabOrder.length;
      else if (ev.key === 'Home') next = 0;
      else if (ev.key === 'End') next = tabOrder.length - 1;
      if (next >= 0) {
        ev.preventDefault();
        switchView(tabOrder[next].view, true);
        tabOrder[next].el.focus();
      }
    });
  }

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
      el.tabCompare.focus();
      return;
    }
    const cellBtn = ev.target.closest('.cell-btn[data-code][data-fid]');
    if (cellBtn) {
      openDrawer(cellBtn.dataset.code, cellBtn.dataset.fid, true);
    }
  });

  el.drawerClose.addEventListener('click', () => closeDrawer(true));
  el.drawerBackdrop.addEventListener('click', () => closeDrawer(true));
  document.addEventListener('keydown', ev => {
    if (ev.key === 'Escape' && !el.drawer.hidden) closeDrawer(true);
  });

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
    const demoBtn = ev.target.closest('[data-gate-demo]');
    if (demoBtn) {
      state.b = demoBtn.dataset.gateDemo;
      state.expandedFields.clear();
      syncHash(false);
      renderCompare();
      return;
    }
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

  // Scenario view events
  if (el.scPresets) {
    el.scPresets.addEventListener('click', ev => {
      const btn = ev.target.closest('[data-sc-preset]');
      if (!btn) return;
      applyScenarioPreset(btn.dataset.scPreset);
      syncHash(false);
      renderScenario();
    });
  }
  if (el.scClearConstraints) {
    el.scClearConstraints.addEventListener('click', () => {
      state.scConstraints.clear();
      state.scPreset = 'custom';
      syncHash(false);
      renderScenario();
    });
  }
  if (el.scConstraints) {
    el.scConstraints.addEventListener('change', ev => {
      const cb = ev.target.closest('input[data-sc-cid]');
      if (!cb) return;
      if (cb.checked) state.scConstraints.add(cb.dataset.scCid);
      else state.scConstraints.delete(cb.dataset.scCid);
      state.scPreset = 'custom';
      syncHash(false);
      renderScenario();
    });
  }
  if (el.scRef) {
    el.scRef.addEventListener('change', () => {
      state.scRef = el.scRef.value;
      syncHash(false);
      renderScenario();
    });
  }
  if (el.scGateBtns) {
    el.scGateBtns.addEventListener('click', ev => {
      const btn = ev.target.closest('[data-sc-gate]');
      if (!btn) return;
      const g = Number(btn.dataset.scGate);
      if (ALLOWED_GATE_COSTS.includes(g)) {
        state.gate = g;
        syncHash(false);
        renderScenario();
      }
    });
  }
  if (el.scWeights) {
    el.scWeights.addEventListener('input', ev => {
      const rng = ev.target.closest('input[data-sc-wg]');
      if (!rng) return;
      state.scWeights[rng.dataset.scWg] = Number(rng.value);
      state.scPreset = 'custom';
      syncHash(false);
      renderScenario();
    });
  }
  if (el.scResetWeights) {
    el.scResetWeights.addEventListener('click', () => {
      state.scWeights = { A: 1, B: 1, C: 1, D: 1, E: 1, F: 1, G: 1, H: 1, I: 1 };
      if (state.scConstraints.size === 0) state.scPreset = 'equal';
      else state.scPreset = 'custom';
      syncHash(false);
      renderScenario();
    });
  }
  if (el.scExport) {
    el.scExport.addEventListener('click', exportScenarioJson);
  }
  if (el.scBuckets) {
    el.scBuckets.addEventListener('click', ev => {
      const inspectBtn = ev.target.closest('[data-sc-inspect]');
      if (inspectBtn) {
        const [code, fid] = inspectBtn.dataset.scInspect.split('.');
        if (getRecord(code) && getField(fid)) {
          openDrawer(code, fid, false);
        }
        return;
      }
      const setRefBtn = ev.target.closest('[data-sc-setref]');
      if (setRefBtn) {
        state.scRef = setRefBtn.dataset.scSetref;
        syncHash(false);
        renderScenario();
        return;
      }
      const cmpBtn = ev.target.closest('[data-sc-cmp]');
      if (cmpBtn) {
        const [a, b] = cmpBtn.dataset.scCmp.split(',');
        if (getRecord(a) && getRecord(b)) {
          state.a = a;
          state.b = b;
          state.expandedFields.clear();
          switchView('compare', true);
        }
      }
    });
  }

  window.addEventListener('hashchange', applyHash);
  window.addEventListener('resize', syncViewportMetrics);

  populateSelects();
  syncViewportMetrics();
  applyHash();
})();
