import { buildSite } from './build_site.mjs';
import { scopeSvg } from './quantification-markdown.mjs';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const require=createRequire(import.meta.url);
const { marked }=process.env.HARNESS_NODE_MODULES
 ? require(path.join(process.env.HARNESS_NODE_MODULES,'marked'))
 : require('marked');
const files=fs.readdirSync(path.join(root,'report')).filter(x=>x.endsWith('.md')).sort((a,b)=>a==='参考资料索引.md'?1:b==='参考资料索引.md'?-1:a.localeCompare(b,'en'));
const escape=s=>s.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
// Raw HTML is limited to the profile anchors and comments. Anything else fails the build:
// escaping alone is not enough, since an inline <pre> or <script> also stops Marked escaping the text after it.
// The comment pattern rejects `<!-->` and `--!>`, which browsers treat as the end of a comment.
const ANCHOR_OPEN=/^<a id="[abcdh]\d{2}">$/;
const SAFE_HTML=/^(?:<a id="[abcdh]\d{2}"><\/a>|<!--(?!-?>)(?:(?!--!?>)[\s\S])*-->)$/;
// The quick-selection page comes first but keeps its own ID, so numbered chapter anchors stay stable.
const ENTRY='00-五分钟选型.md';let chapterNo=0;
const chapterIds=new Map(files.map(f=>[f,f===ENTRY?'quick-start':`chapter-${++chapterNo}`]));
const figures=['01-task-loop.svg','02-layers.svg','03-context.svg','04-agents.svg','05-data-flow.svg'];
const logos=new Map(JSON.parse(fs.readFileSync(path.join(root,'research/logo-sources.json'),'utf8')).logos.map(x=>[x.id,x]));
let figIndex=0;let profileFigIndex=0;let svgFigIndex=0;
// Heading IDs come from section numbers, tool keys or a fixed table, so removing one section never shifts the rest.
const anchorIds=JSON.parse(fs.readFileSync(path.join(root,'research/anchor-ids.json'),'utf8'));
const legacy=JSON.parse(fs.readFileSync(path.join(root,'research/legacy-anchors.json'),'utf8')).anchors;
const plainHeading=html=>html.replace(/<[^>]+>/g,'').replace(/\s+/g,' ').trim();
const allHeadings=[];const usedIds=new Set();
const nav=[];const sections=[];
for(const f of files){
 const cid=chapterIds.get(f);const headings=[];let h2=null,h3=null,tool=null,childNo=0,grandNo=0;
 const tokens=marked.lexer(fs.readFileSync(path.join(root,'report',f),'utf8'));
 marked.walkTokens(tokens,t=>{
  // Marked splits an inline anchor into two tokens; allow them only as an adjacent pair.
  t.tokens?.forEach((open,i)=>{
   const close=t.tokens[i+1];
   if(open.type==='html' && ANCHOR_OPEN.test(open.raw) && close?.type==='html' && close.raw==='</a>')open.anchor=close.anchor=true;
  });
  // Pipe-delimited rows parsed as prose usually mean a broken table boundary.
  if(t.type==='paragraph' && /^\s*\|[^\n]+\|\s*$/m.test(t.text)){
   throw Error(`Unrendered Markdown table rows in ${f}: ${t.text.split('\n')[0]}`);
  }
  if(t.type==='link' && !/^(?:https?:|#|mailto:)/.test(t.href)){
   const parts=decodeURI(t.href).split('#'); const target=path.posix.normalize(path.posix.join('report',parts[0]));const bn=path.posix.basename(target);
   if(target.startsWith('report/') && chapterIds.has(bn))t.href='#'+(parts[1]||chapterIds.get(bn));
   else t.href=target;
  }
 });
 const renderer=new marked.Renderer();
 renderer.html=function(t){
  if(t.anchor||SAFE_HTML.test(t.raw.trim()))return t.text;
  throw Error(`Unexpected raw HTML in ${f}: ${t.raw.trim().slice(0,80)}`);
 };
 renderer.image=function(t){
  const isProfile=/^figures\/profiles\/[ABCDH]\d{2}(?:-[a-z-]+)?\.svg$/.test(t.href);
  const isGeneral=/^figures\/\d{2}-[a-z0-9-]+\.svg$/.test(t.href);
  if(!isProfile&&!isGeneral)throw Error('Unexpected report image '+t.href);
  const file=path.join(root,'report',t.href);
  let svg=fs.readFileSync(file,'utf8');
  ++profileFigIndex;
  svg=scopeSvg(svg,isGeneral?`svg-fig-${++svgFigIndex}`:`svg-prof-${profileFigIndex}`);
  if(isGeneral)return `<figure class="diagram" tabindex="0">${svg}<figcaption>${escape(t.text)}。</figcaption></figure>`;
  return `<figure class="diagram profile-diagram${t.href.includes('-')?' detail-diagram':''}" tabindex="0">${svg}<figcaption>${escape(t.text)}。图示依据与适用边界见相邻正文。</figcaption></figure>`;
 };
 renderer.paragraph=function(t){
  const inner=this.parser.parseInline(t.tokens);
  return t.tokens.length===1&&t.tokens[0].type==='image'?inner+'\n':`<p>${inner}</p>\n`;
 };
 renderer.heading=function(t){
  const txt=this.parser.parseInline(t.tokens);const text=plainHeading(txt);
  let id;
  if(t.depth===1)id=cid;
  else if(t.depth===2){
   tool=text.match(/^([ABCDH]\d{2}) /)?.[1]||null;const num=text.match(/^(\d+)\.(\d+) /);
   id=tool?`tool-${tool.toLowerCase()}`:num?`s${num[1]}-${num[2]}`:anchorIds.headings[`${cid}|${text}`];
   h2={id,text};h3=null;childNo=0;
  }else if(t.depth===3){
   id=tool?anchorIds.profile_sections[text]&&`${tool.toLowerCase()}-${anchorIds.profile_sections[text]}`:/^[\x20-\x7e]+$/.test(text)?'repo-'+text.toLowerCase().replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,''):h2&&`${h2.id}-${++childNo}`;
   h3={id,text};grandNo=0;
  }else id=h3&&`${h3.id}-${++grandNo}`;
  if(!id)throw Error(`No fixed ID for heading in ${f}: ${text} (add it to research/anchor-ids.json)`);
  if(usedIds.has(id))throw Error('Duplicate heading ID '+id);usedIds.add(id);
  if(t.depth>1)allHeadings.push({id,chapter:cid,depth:t.depth,tool,text,parent:t.depth===2||(tool&&t.depth===3)?null:t.depth===3?h2.text:h3.text});
  if(t.depth===2)headings.push({id,text:t.text.replace(/\*|`/g,'')});
  const key=t.depth===2?t.text.match(/^([ABCDH]\d{2}) /)?.[1]:null;
  if(key){
   const logo=logos.get(key);
   if(!logo)throw Error('Missing official logo provenance for '+key);
   const data=fs.readFileSync(path.join(root,logo.file)).toString('base64');
   return `<h2 id="${id}" class="tool-heading"><a class="tool-logo" href="${escape(logo.source_page)}" title="${escape(logo.note+' 点击查看官方来源。')}" aria-label="${key} 标识来源：${escape(logo.note)}"><img src="data:${logo.mime_type};base64,${data}" width="48" height="48" alt="" decoding="async"></a><span>${txt}</span></h2>\n`;
  }
  return `<h${t.depth} id="${id}">${txt}</h${t.depth}>\n`;
 };
 renderer.code=function(t){
  if(t.lang==='mermaid'){
   const name=figures[figIndex++];let svg=fs.readFileSync(path.join(root,'report/figures',name),'utf8');
   svg=scopeSvg(svg,`svg-fig-${++svgFigIndex}`);
   return `<figure class="diagram">${svg}<figcaption>图 ${figIndex} · 本报告绘制的概念图，具体实现以各产品文档为准。</figcaption></figure>`;
  }
  return `<pre><code>${escape(t.text)}</code></pre>`;
 };
 let html=marked.parser(tokens,{renderer,gfm:true});
 html=html.replaceAll('<table>','<div class="table-scroll" tabindex="0"><table>').replaceAll('</table>','</table></div>');
 html=html.replace(/<a href="https?:\/\/[^\"]+"/g,m=>m+' target="_blank" rel="noopener noreferrer"');
 const title=tokens.find(t=>t.type==='heading'&&t.depth===1)?.text||f;
 nav.push({id:cid,title,headings});sections.push(`<section class="chapter" data-chapter="${cid}">${html}</section>`);
}
if(figIndex!==figures.length)throw Error(`Expected ${figures.length} diagrams, got ${figIndex}`);
// Resolve each old positional ID to the heading it meant; a section a short profile no longer shows falls back to the profile.
const aliases={};
for(const [old,e] of Object.entries(legacy)){
 let pool=allHeadings.filter(h=>h.chapter===e.chapter&&h.depth===e.depth&&(e.tool?h.tool===e.tool&&(e.depth===2||h.text===e.text):h.text===e.text));
 if(pool.length>1)pool=pool.filter(h=>h.parent===e.parent);
 const num=e.text.match(/^(\d+)\.(\d+) /);
 const target=pool.length===1?pool[0].id:!pool.length&&num&&usedIds.has(`s${num[1]}-${num[2]}`)?`s${num[1]}-${num[2]}`:!pool.length&&e.tool?e.tool.toLowerCase():null;
 if(!target)throw Error(`Cannot resolve old anchor ${old}: ${e.text}`);
 aliases[old]=target;
}
const toc=nav.map((n,i)=>`<details class="nav-group" ${i<2?'open':''}><summary><a href="#${n.id}">${escape(n.title.replace(/^\d\d[A-D]?｜/,''))}</a></summary><div class="nav-children">${n.headings.map(h=>`<a href="#${h.id}">${escape(h.text)}</a>`).join('')}</div></details>`).join('');
const themeScript=fs.readFileSync(path.join(root,'research/report-theme.js'),'utf8');
const themeCss=fs.readFileSync(path.join(root,'research/report-theme.css'),'utf8');
const navigationScript=fs.readFileSync(path.join(root,'research/report-navigation.js'),'utf8');
const mitLicense=fs.readFileSync(path.join(root,'LICENSES/MIT.txt'),'utf8');
const html=`<!doctype html><!--\nPage structure and interaction code: MIT.\n${mitLicense}\nReport text and original figures: CC BY 4.0.\nCopyright (c) 2026 ProgrammerAsahi and contributors.\nThird-party materials retain their original rights.\n--><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light dark"><script>${themeScript}</script><title>AI Harness 调研与选型报告</title><style>
:root{--ink:#193039;--muted:#526860;--teal:#147263;--paper:#fff;--line:#dce5e2;--wash:#f3f6f4;--nav:280px}
*{box-sizing:border-box}[hidden]{display:none!important}html{scroll-behavior:smooth;scroll-padding-top:60px}body{margin:0;background:var(--wash);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei','Noto Sans CJK SC',sans-serif;font-size:16px;line-height:1.92;letter-spacing:.012em}a{overflow-wrap:anywhere;color:var(--teal);text-decoration:none;text-underline-offset:4px}a:hover{text-decoration:underline}a:focus-visible,summary:focus-visible,input:focus-visible,button:focus-visible{outline:3px solid var(--teal);outline-offset:3px}a:visited{color:#3d756d}strong{font-weight:650;color:#102f34}
.sidebar{position:fixed;inset:0 auto 0 0;width:var(--nav);background:#f8faf8;border-right:1px solid var(--line);display:flex;flex-direction:column;z-index:10;padding:28px 19px 20px}.brand{font-size:17px;font-weight:750;letter-spacing:.03em;color:#163f3a}.stamp{font-size:12px;color:var(--muted);margin:3px 0 19px}.search-label{font-size:12px;color:var(--muted)}#toc-search{width:100%;padding:10px 12px;border:1px solid #78918a;border-radius:7px;background:white;font:inherit;font-size:13px;margin:6px 0 14px}nav{overflow:auto;flex:1;padding-right:6px}.nav-group{margin:1px 0 5px}.nav-group summary{list-style:none;position:relative;padding:8px 5px 8px 15px;line-height:1.5;font-size:13px;font-weight:650;cursor:pointer}.nav-group summary:before{content:'›';position:absolute;left:1px;color:#526860}.nav-group[open] summary:before{content:'⌄'}.nav-group summary a{color:#294940}.nav-children{border-left:1px solid #d8e6df;margin:0 0 10px 7px;padding-left:12px}.nav-children a{display:block;font-size:12px;color:#506860;padding:5px 2px;line-height:1.5}.nav-children a:hover{color:var(--teal)}.nav-foot{font-size:11px;color:#526860;padding-top:12px;border-top:1px solid var(--line);line-height:1.65}.empty{display:none;font-size:13px;color:#526860}main{margin-left:var(--nav);padding:44px 5vw 90px;max-width:1520px}.cover,.chapter{background:var(--paper);border:1px solid var(--line);border-radius:14px;padding:48px 55px;margin:0 auto 34px;max-width:1080px;box-shadow:0 3px 14px #17372804}.cover{padding:54px 55px 43px;background:linear-gradient(135deg,#123e3b 0%,#1d5149 76%,#256355 100%);color:#e4f0eb;border:0}.eyebrow{font-size:12px;letter-spacing:.16em;color:#a9cebd;text-transform:uppercase}.cover h1{font-size:43px;line-height:1.27;letter-spacing:-.02em;color:#fff;margin:22px 0 19px;max-width:750px}.cover p{color:#cee3d9;max-width:730px;line-height:1.9;font-size:16px}.cover strong{color:#f2faf5}.metrics{display:grid;grid-template-columns:repeat(4,1fr);gap:22px;border-top:1px solid #87b5a24a;margin-top:32px;padding-top:26px}.metric b{display:block;font-size:30px;line-height:1.2;color:#fff;font-weight:600}.metric span{font-size:12px;color:#bcdbc9}.cover-links{margin-top:28px;font-size:13px;display:flex;flex-wrap:wrap;gap:12px}.cover-links a{color:#d8efe1;border:1px solid #91ba9f6b;border-radius:6px;padding:6px 12px}.notice{margin:23px 0 0;padding-top:18px;font-size:12px!important;color:#abcdbd!important;border-top:1px solid #87b5a23a}.chapter h1{font-size:29px;line-height:1.5;margin:0 0 30px;font-weight:700;color:#143c37}.chapter h2{font-size:22px;line-height:1.6;margin:48px 0 19px;padding-top:11px;border-top:1px solid var(--line);color:#244d44}.chapter h3{font-size:18px;margin:29px 0 14px;line-height:1.65}.chapter p{margin:17px 0;max-width:880px}.chapter ul,.chapter ol{padding-left:25px}.chapter li{margin:9px 0}.chapter hr{border:0;border-top:1px solid var(--line);margin:32px 0}.table-scroll{overflow-x:auto;margin:23px 0 27px;border:1px solid var(--line);border-radius:9px;width:100%;background:white}table{border-collapse:collapse;width:100%;font-size:14px;line-height:1.75;min-width:600px}thead{background:#edf4ef}th{text-align:left;font-weight:650;padding:13px 15px;color:#2b5145;border-bottom:1px solid #cdded2}td{padding:13px 15px;vertical-align:top;border-bottom:1px solid #e6ece7;min-width:115px}tr:last-child td{border-bottom:0}tbody tr:nth-child(even){background:#fafcf9}td:first-child{font-weight:550}td a{overflow-wrap:anywhere}blockquote{border-left:3px solid #84b8a0;background:#f2f7f1;margin:24px 0;padding:3px 18px;color:#486558}code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:.87em;background:#eff3ee;color:#426348;padding:2px 5px;border-radius:4px;overflow-wrap:anywhere}pre{background:#172f30;padding:24px;border-radius:10px;white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.9;font-size:14px}pre code{background:none;color:#deebe1;padding:0}.diagram{margin:26px 0;background:#f3f7f6;border:1px solid #dbe7e2;border-radius:12px;padding:7px;overflow:auto}.diagram svg{display:block;width:100%;min-width:570px;height:auto}.diagram figcaption{font-size:12px;color:#526860;margin:5px 15px 8px;line-height:1.7}section:last-of-type{font-size:14px}section:last-of-type h3{font-size:16px}section:last-of-type li{overflow-wrap:anywhere}.to-top{position:fixed;right:20px;bottom:20px;background:#164b40;color:#f1f9f1!important;padding:9px 15px;border-radius:8px;font-size:12px;box-shadow:0 4px 16px #18332d22}.toolbar{display:none}footer{color:#526860;font-size:12px;text-align:center}.print{font:inherit;font-size:12px;background:transparent;border:0;padding:0;color:#476659;cursor:pointer}
.sidebar nav{overscroll-behavior:contain;scroll-behavior:auto}.nav-group summary a{display:block;position:relative;padding-left:17px}.nav-children a{position:relative;padding-left:17px}.sidebar nav a[aria-current="location"]{color:#123d34;font-weight:750;background:#e7f0ea;border-radius:4px}.sidebar nav a[aria-current="location"]::before{content:'→';position:absolute;left:0;top:0;font-size:14px;font-weight:750;line-height:inherit}.nav-children a[aria-current="location"]::before{top:5px}.nav-group summary::-webkit-details-marker{display:none}
@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}}
@media(min-width:1550px){main{padding-left:65px;padding-right:65px}}
@media(max-width:1050px){:root{--nav:235px}main{padding:25px 25px 75px}.chapter,.cover{padding:34px 29px}.cover h1{font-size:35px}.sidebar{padding:22px 14px}}
@media(max-width:740px){.sidebar{position:relative;inset:auto;width:100%;max-height:none;padding:18px 22px;border-right:0;border-bottom:1px solid var(--line)}.sidebar nav{display:none;max-height:55vh;margin-top:9px}.sidebar.expanded nav{display:block}.sidebar .search-label,.sidebar #toc-search{display:none}.sidebar.expanded .search-label,.sidebar.expanded #toc-search{display:block}.stamp{margin-bottom:3px}.nav-foot{display:none}.toolbar{display:block;position:absolute;top:22px;right:22px}.toolbar button{font:inherit;font-size:12px;background:#fff;border:1px solid #c9ddd0;border-radius:6px;padding:5px 10px;color:#315947}main{margin:0;padding:18px 12px 70px}.chapter,.cover{padding:29px 23px;border-radius:10px;margin-bottom:18px}.cover h1{font-size:31px}.cover p{font-size:14px}.metrics{grid-template-columns:repeat(2,1fr);gap:23px}.chapter h1{font-size:24px}.chapter h2{font-size:20px}.chapter{font-size:15px;line-height:1.94}.table-scroll{margin-left:0}.to-top{right:12px;bottom:13px}.notice{font-size:11px!important}}
@media print{.sidebar,.to-top,.toolbar,.cover-links{display:none!important}main{margin:0;padding:0;max-width:none}.cover,.chapter{box-shadow:none;border:0;padding:20px 0;max-width:none;border-radius:0;break-before:page}.cover{background:white;color:#193039;break-before:auto}.cover *{color:#193039!important}.metrics{border-color:#bbb}.chapter h1{font-size:23px}.chapter h2{font-size:17px;break-after:avoid}body{font-size:11px;line-height:1.7;background:white}table{font-size:9px;min-width:0;line-height:1.5}td,th{padding:7px;min-width:0}tr{break-inside:avoid}.diagram svg{min-width:0}.diagram{break-inside:avoid}.table-scroll{overflow:visible}pre{background:#f3f3f3;color:#222}pre code{color:#222}a{color:#275945}}
${themeCss}
</style></head><body id="top"><a class="skip-link" href="#main-content">跳到正文</a><aside class="sidebar"><a class="brand" href="#top">HARNESS / 研究与选型</a><div class="stamp">58 份工具档案 · 40 个任务场景</div><div class="toolbar"><button id="toggle-nav" aria-expanded="false">目录</button></div><label class="search-label" for="toc-search">查找工具或章节</label><input type="search" id="toc-search" placeholder="例如：Pi、小说、模型、成本" autocomplete="off"><nav aria-label="报告目录">${toc}<p class="empty">没有匹配的目录项。全文查找请用 ⌘F / Ctrl+F。</p></nav><div class="nav-foot">全文查找：⌘F / Ctrl+F<br>所有章节、图示均在此文件中。<br><button class="print" onclick="window.print()">打印或另存为 PDF</button> · <a href="README.md">Markdown 目录</a></div></aside><main id="main-content" tabindex="-1"><div class="reading-toolbar"><a class="paged-entry" href="index.html" style="pointer-events:auto;margin-right:12px;align-self:center;font-size:13px">分页阅读 →</a><button id="theme-toggle" type="button" aria-pressed="false">☾ 深色模式</button></div><header class="cover"><div class="eyebrow">A field guide to AI harnesses</div><h1>理解 AI 的工作外壳，<br>再选适合你的那一个。</h1><p>从模型、工具和上下文开始，比较设计理念与实际架构，再回到写代码、写报告、写小说和管理日常工作的具体选择。</p><div class="metrics"><div class="metric"><b>49</b><span>核心工具与产品家族</span></div><div class="metric"><b>40</b><span>细分任务场景</span></div><div class="metric"><b>44</b><span>公开仓库固定快照</span></div><div class="metric"><b>5 + 4</b><span>相邻路线与维护观察</span></div></div><div class="cover-links"><a href="#${chapterIds.get(ENTRY)}">五分钟选型</a><a href="#${chapterIds.get('01-从零理解.md')}">从术语开始</a><a href="#${chapterIds.get('02-全景清单.md')}">查看工具地图</a><a href="#${chapterIds.get('05-按场景选择组合.md')}">按场景选组合</a><a href="#${chapterIds.get('08-方法与参考资料.md')}">核对研究边界</a></div><p class="notice">使用 AI 辅助研究与编写，依据公开文档和核心源码路径分析；未逐行审计全部项目，未对全部模型组合进行统一运行测试。推荐是有证据约束的试用建议。</p></header>${sections.join('\n')}<footer>© 2026 ProgrammerAsahi 与贡献者 · 正文与原创图表：<a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noopener noreferrer">CC BY 4.0</a> · 页面与交互代码：MIT（全文见本文件源代码）<br>来源：<a href="https://github.com/ProgrammerAsahi/ai-harness-comparison" target="_blank" rel="noopener noreferrer">AI Harness 调研与选型报告</a> · 第三方材料保留其原有权利。</footer></main><a class="to-top" href="#top">回到目录 ↑</a><script>/* Old positional heading IDs open the section they used to point to. */(()=>{const a=${JSON.stringify(aliases)};let id;try{id=decodeURIComponent(location.hash.slice(1));}catch{}if(id&&!document.getElementById(id)&&Object.hasOwn(a,id)&&typeof a[id]==='string')location.replace('#'+a[id]);})();</script><script>
${navigationScript}
</script></body></html>`;
fs.writeFileSync(path.join(root,'AI-Harness调研报告.html'),html);
console.log(JSON.stringify({chapters:files.length,legacyAnchors:Object.keys(aliases).length,figures:figIndex+profileFigIndex,profileDiagrams:profileFigIndex,bytes:Buffer.byteLength(html),headings:nav.reduce((n,x)=>n+x.headings.length,0)}));

buildSite({root,nav,sections,book:html,aliases});
