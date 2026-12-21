const PALETTE = ['#60a5fa', '#34d399', '#f87171', '#c084fc', '#fbbf24', '#38bdf8'];
let ACTIVE_ROUND = WS.initial_round || '';
let LEDGER_FILTER = 'all';
let LEDGER_SEARCH = '';
let LEDGER_PAGE = 1;
let LEDGER_PAGE_SIZE = 8;
let LEDGER_SHOW_ALL = false;
let LEDGER_SORT_DESC = (WS.rounds || []).length >= 15;
let BRUSH_RANGE = null; // [startIdx, endIdx]

let STAGE_MODE = 'overview'; // 'overview' | 'node' | 'artifact' | 'symposium'
let STAGE_NODE = null;
let STAGE_ART_KEY = '';
let STAGE_RAW_MODE = false;
let STAGE_COPY_TEXT = '';
let SELECTED_NODE_ID = '';
let STAGE_FLASH_TIMER = null;
let FOCUS_EXPERT_ID = '';

let LB_IMAGES = [];
let LB_IDX = 0;
let LB_SBS = false;

function esc(s) {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function safeHref(u) {
  const s = String(u || '').trim();
  if (!s) return '#';
  const low = s.toLowerCase().replace(/[\s\u0000-\u001f]+/g, '');
  if (low.startsWith('javascript:') || low.startsWith('vbscript:')) return '#';
  if (low.startsWith('data:')) {
    if (/^data:image\/(png|jpeg|jpg|webp|gif);base64,/i.test(low)) return s;
    return '#';
  }
  return s;
}

function humanizeDisplayText(s) {
  let t = String(s || '');
  if (!t) return t;
  t = t.replace(/gate_verdict\s*=\s*PASS/gi, '绝对准入通过');
  t = t.replace(/gate_verdict\s*=\s*FAIL/gi, '绝对准入未通过');
  t = t.replace(/ssr_core\s*>=\s*/gi, '综合体验分 ≥ ');
  t = t.replace(/Batch\s*0\s*[（(]\s*Dev\s*[）)]/gi, '基础盲审组');
  t = t.replace(/全员 accept/g, '全员认可');
  return t;
}

function getStrictGateAndHf(r) {
  const dc = r.data_conflict || null;
  const lHf = (dc && dc.ledger_hf !== null && dc.ledger_hf !== undefined) ? Number(dc.ledger_hf) : Number(r.hard_defect_count || 0);
  const rHf = (dc && dc.review_hf !== null && dc.review_hf !== undefined) ? Number(dc.review_hf) : Number(r.hard_defect_count || 0);
  const strictHf = (dc && dc.strict_hf !== undefined) ? Number(dc.strict_hf) : Math.max(lHf, rHf, Number(r.hard_defect_count || 0));
  const lGate = String((dc && dc.ledger_gate) || r.gate_verdict || '').toUpperCase();
  const rGate = String((dc && dc.review_gate) || r.gate_verdict || '').toUpperCase();
  let strictGate = (dc && dc.strict_gate) ? String(dc.strict_gate).toUpperCase() : '';
  if (!strictGate) {
    if (lGate === 'FAIL' || rGate === 'FAIL' || strictHf > 0) strictGate = 'FAIL';
    else if (lGate === 'REVIEW' || rGate === 'REVIEW') strictGate = 'REVIEW';
    else if (lGate === 'PASS' || rGate === 'PASS') strictGate = 'PASS';
    else strictGate = lGate || rGate || 'REVIEW';
  }
  return { strictGate, strictHf };
}

function fmtNum(v, d = 2) {
  const n = Number(v);
  return Number.isFinite(n) ? n.toFixed(d) : '0.00';
}

function translateFraming(v) {
  const s = String(v || 'aligned').toLowerCase().trim();
  if (s === 'aligned') return '<span class="green">方向一致</span>';
  if (s === 'misaligned') return '<span class="red">方向偏离</span>';
  return esc(v);
}

function renderVerdictBadge(r) {
  const dec = String(r.verdict || 'keep').toLowerCase();
  const { strictGate: gate, strictHf: hf } = getStrictGateAndHf(r);
  let badge = '';
  if (dec === 'keep') {
    if (gate === 'PASS' && hf === 0) {
      badge = `<span class="tag tag-keep tip" data-tip="比上一最佳版更好，且已通过全部绝对准入门禁">保留 · 达标</span>`;
    } else {
      const detail = hf > 0 ? `待修(${hf}硬伤)` : '待修';
      badge = `<span class="tag tag-warn tip" data-tip="比上一最佳版更好因此保留，但尚未达到最终准入门禁">${esc('保留 · ' + detail)}</span>`;
    }
  } else if (dec === 'discard') {
    badge = `<span class="tag tag-discard">回滚淘汰</span>`;
  } else if (dec === 'adjust') {
    badge = `<span class="tag tag-adjust">边界调整</span>`;
  } else if (dec === 'ablate') {
    badge = `<span class="tag tag-ablate">拆解重测</span>`;
  } else {
    badge = `<span class="tag tag-warn">待复测</span>`;
  }
  if (r.data_conflict) {
    badge += `<div style="margin-top:4px"><span class="tag tag-warn tip" data-tip="${esc(r.data_conflict.summary)}">⚠️ 口径冲突</span></div>`;
  }
  return badge;
}

function jumpToP0(rname) {
  if (rname && WS.details && WS.details[rname]) selectRound(rname);
  else returnToStageOverview();
  const el = document.getElementById('tier-section');
  if (el && el.scrollIntoView) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

// --- Zero-Dep Markdown Renderer ---
function renderInlineMd(s) {
  const codes = [];
  let out = String(s || '').replace(/`([^`]+)`/g, (_, inner) => {
    const idx = codes.length;
    codes.push(`<code>${inner}</code>`);
    return `\u0000CODE${idx}\u0000`;
  });
  out = out
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/\*([^*]+)\*/g, '<em>$1</em>');
  return out.replace(/\u0000CODE(\d+)\u0000/g, (_, i) => codes[Number(i)] || '');
}

function renderMarkdown(mdText) {
  const lines = String(mdText || '').replace(/\r\n/g, '\n').split('\n');
  let out = '';
  let inCode = false;
  let codeBuf = [];
  let inList = false;
  let listTag = 'ul';
  let inTable = false;
  let tableRows = [];

  const flushList = () => {
    if (inList) { out += `</${listTag}>`; inList = false; }
  };
  const flushTable = () => {
    if (!inTable) return;
    let th = '<table><thead><tr>' + tableRows[0].map(c => `<th>${renderInlineMd(esc(c))}</th>`).join('') + '</tr></thead><tbody>';
    for (let i = 1; i < tableRows.length; i++) {
      th += '<tr>' + tableRows[i].map(c => `<td>${renderInlineMd(esc(c))}</td>`).join('') + '</tr>';
    }
    th += '</tbody></table>';
    out += th;
    inTable = false;
    tableRows = [];
  };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (line.trim().startsWith('```')) {
      flushList(); flushTable();
      if (!inCode) { inCode = true; codeBuf = []; }
      else {
        out += `<pre><code>${esc(codeBuf.join('\n'))}</code></pre>`;
        inCode = false; codeBuf = [];
      }
      continue;
    }
    if (inCode) { codeBuf.push(line); continue; }

    if (line.trim().startsWith('|') && line.trim().endsWith('|')) {
      flushList();
      const cells = line.trim().slice(1, -1).split('|').map(c => c.trim());
      if (cells.every(c => /^:?-{2,}:?$/.test(c))) continue;
      inTable = true;
      tableRows.push(cells);
      continue;
    } else if (inTable) {
      flushTable();
    }

    const trimmed = line.trim();
    if (!trimmed) { flushList(); continue; }
    if (trimmed.startsWith('### ')) { flushList(); out += `<h3>${renderInlineMd(esc(trimmed.slice(4)))}</h3>`; continue; }
    if (trimmed.startsWith('## ')) { flushList(); out += `<h2>${renderInlineMd(esc(trimmed.slice(3)))}</h2>`; continue; }
    if (trimmed.startsWith('# ')) { flushList(); out += `<h1>${renderInlineMd(esc(trimmed.slice(2)))}</h1>`; continue; }
    if (trimmed.startsWith('> ')) { flushList(); out += `<blockquote>${renderInlineMd(esc(trimmed.slice(2)))}</blockquote>`; continue; }
    if (/^[-*]\s+/.test(trimmed)) {
      if (!inList || listTag !== 'ul') { flushList(); listTag = 'ul'; inList = true; out += '<ul>'; }
      out += `<li>${renderInlineMd(esc(trimmed.replace(/^[-*]\s+/, '')))}</li>`;
      continue;
    }
    if (/^\d+\.\s+/.test(trimmed)) {
      if (!inList || listTag !== 'ol') { flushList(); listTag = 'ol'; inList = true; out += '<ol>'; }
      out += `<li>${renderInlineMd(esc(trimmed.replace(/^\d+\.\s+/, '')))}</li>`;
      continue;
    }
    flushList();
    out += `<p>${renderInlineMd(esc(trimmed))}</p>`;
  }
  if (inCode) out += `<pre><code>${esc(codeBuf.join('\n'))}</code></pre>`;
  flushList();
  flushTable();
  return out;
}

// --- Inline Full-Width Contextual Detail Stage (#topo-stage) ---
function flashStage() {
  const st = document.getElementById('topo-stage');
  if (!st || !st.classList) return;
  st.classList.remove('stage-flash');
  st.classList.add('stage-flash');
  if (STAGE_FLASH_TIMER) clearTimeout(STAGE_FLASH_TIMER);
  STAGE_FLASH_TIMER = setTimeout(() => st.classList.remove('stage-flash'), 260);
}

function syncSelectedSvgNode() {
  const svg = document.getElementById('master-topo-svg');
  if (!svg || typeof svg.querySelectorAll !== 'function') return;
  svg.querySelectorAll('[data-node-id]').forEach(el => {
    if (el.classList) {
      el.classList.toggle('is-selected', Boolean(SELECTED_NODE_ID) && el.dataset.nodeId === SELECTED_NODE_ID);
    }
  });
}

function renderStageBar() {
  const bc = document.getElementById('stage-breadcrumb');
  const act = document.getElementById('stage-actions');
  if (!bc || !act) return;

  const ovLabel = ACTIVE_ROUND ? `📊 当前轮总览 (${ACTIVE_ROUND})` : '🧭 Pre-V0 探索总览';

  if (STAGE_MODE === 'overview') {
    bc.innerHTML = `<button type="button" class="stage-pill active" data-action="stage-overview">${esc(ovLabel)}</button>`;
    const btns = [];
    if (ACTIVE_ROUND && WS.details && WS.details[ACTIVE_ROUND]) {
      const d = WS.details[ACTIVE_ROUND];
      const rMeta = (WS.rounds || []).find(r => r.round === ACTIVE_ROUND) || {};
      const art = rMeta.artifact_relpath || d.artifact_relpath || '';
      const smp = rMeta.samples_relpath || d.samples_relpath || '';
      if (art) btns.push(`<button type="button" class="link-pill" data-action="inspect-artifact" data-key="${esc(art)}">📄 阅读 ${esc(ACTIVE_ROUND)} 产物</button>`);
      if (smp) btns.push(`<a class="link-pill" href="${esc(safeHref(smp))}" target="_blank" rel="noopener">🧪 查看样本明细</a>`);
    } else if (WS.brief_relpath) {
      btns.push(`<button type="button" class="link-pill" data-action="inspect-artifact" data-key="${esc(WS.brief_relpath)}">📋 阅读开工简报</button>`);
    }
    act.innerHTML = btns.join('');
    return;
  }

  if (STAGE_MODE === 'node' && STAGE_NODE) {
    bc.innerHTML = `
      <button type="button" class="stage-pill" data-action="stage-overview">${esc(ovLabel)}</button>
      <span class="stage-sep">›</span>
      <span class="stage-pill active-insp">${esc(STAGE_NODE.label)}</span>
    `;
    act.innerHTML = `
      <button type="button" class="ctrl-btn" id="stage-copy-btn" data-action="copy-stage">复制记录</button>
      <button type="button" class="ctrl-btn ctrl-btn-primary" data-action="stage-overview">← 返回本轮总览</button>
    `;
    return;
  }

  if (STAGE_MODE === 'symposium') {
    const list = WS.symposiums || [];
    const sp = list.find(x => x.id === ACTIVE_SYMP_ID) || list[0];
    const spLabel = sp ? `🔬 深度研究 · ${sp.id}${sp.triggered_after_round ? ' (' + sp.triggered_after_round + '后)' : ''}` : '🔬 深度研究';
    bc.innerHTML = `
      <button type="button" class="stage-pill" data-action="stage-overview">${esc(ovLabel)}</button>
      <span class="stage-sep">›</span>
      <span class="stage-pill active-symp">${esc(spLabel)}</span>
    `;
    act.innerHTML = `
      <button type="button" class="ctrl-btn ctrl-btn-primary" data-action="stage-overview">← 返回本轮总览</button>
    `;
    return;
  }

  if (STAGE_MODE === 'artifact') {
    const f = (WS.embedded_files || {})[STAGE_ART_KEY];
    const artTitle = f ? f.title : STAGE_ART_KEY;
    const extHref = safeHref(f ? f.relpath : STAGE_ART_KEY);
    bc.innerHTML = `
      <button type="button" class="stage-pill" data-action="stage-overview">${esc(ovLabel)}</button>
      <span class="stage-sep">›</span>
      <span class="stage-pill active-insp">📄 ${esc(clipLabel(artTitle, 32))}</span>
    `;
    act.innerHTML = `
      <button type="button" class="ctrl-btn" id="stage-raw-btn" data-action="toggle-stage-raw">${STAGE_RAW_MODE ? '渲染视图' : '原始源码'}</button>
      <button type="button" class="ctrl-btn" id="stage-copy-btn" data-action="copy-stage">复制全文</button>
      <a class="link-pill" href="${esc(extHref)}" target="_blank" rel="noopener">新标签打开</a>
      <button type="button" class="ctrl-btn ctrl-btn-primary" data-action="stage-overview">← 返回本轮总览</button>
    `;
  }
}

function returnToStageOverview() {
  STAGE_MODE = 'overview';
  STAGE_NODE = null;
  STAGE_ART_KEY = '';
  STAGE_RAW_MODE = false;
  SELECTED_NODE_ID = '';
  const ov = document.getElementById('stage-overview');
  const insp = document.getElementById('stage-inspector');
  if (ov) ov.style.display = 'block';
  if (insp) {
    insp.style.display = 'none';
    insp.innerHTML = '';
  }
  syncSelectedSvgNode();
  renderStageBar();
}

function _renderArtifactInspectorBody() {
  const insp = document.getElementById('stage-inspector');
  if (!insp) return;
  const f = (WS.embedded_files || {})[STAGE_ART_KEY];
  const title = f ? f.title : STAGE_ART_KEY;
  const rel = f ? f.relpath : STAGE_ART_KEY;
  const headHtml = `<div class="insp-head">
    <div>
      <div class="insp-title">📄 ${esc(title)}</div>
      <div class="insp-sub">${esc(rel)}</div>
    </div>
  </div>`;

  if (!f) {
    insp.innerHTML = headHtml + `<div class="muted" style="padding:14px 0">该文件未内嵌预览，请点击右上角「新标签打开」。</div>`;
    return;
  }

  const notice = f.truncated
    ? `<div class="conflict-banner" style="margin-bottom:12px">因单文件体积预算控制，仅内嵌前 ${(f.content.length / 1024).toFixed(1)} KB 预览（原文件 ${(f.total_bytes / 1024).toFixed(1)} KB）；可点击右上角「新标签打开」查看完整内容。</div>`
    : '';

  let contentHtml = '';
  if (STAGE_RAW_MODE) {
    contentHtml = `<div class="insp-raw">${esc(f.content)}</div>`;
  } else if (f.ext === 'html' || f.ext === 'htm') {
    contentHtml = `<iframe class="insp-iframe" sandbox="allow-scripts" srcdoc="${esc(f.content)}"></iframe>`;
  } else if (f.ext === 'json') {
    let pretty = f.content;
    try { pretty = JSON.stringify(JSON.parse(f.content), null, 2); } catch (_) {}
    contentHtml = `<div class="insp-reader"><pre><code>${esc(pretty)}</code></pre></div>`;
  } else if (f.ext === 'md' || f.ext === 'markdown') {
    contentHtml = `<div class="insp-reader" data-prose="1">${renderMarkdown(f.content)}</div>`;
  } else {
    contentHtml = `<div class="insp-raw">${esc(f.content)}</div>`;
  }
  insp.innerHTML = headHtml + notice + contentHtml;
}

function openStageArtifact(key, scroll = false) {
  if (!key) return;
  const f = (WS.embedded_files || {})[key];
  STAGE_MODE = 'artifact';
  STAGE_NODE = null;
  STAGE_ART_KEY = key;
  STAGE_RAW_MODE = false;
  STAGE_COPY_TEXT = f ? f.content : '';
  SELECTED_NODE_ID = 'art:' + key;

  const ov = document.getElementById('stage-overview');
  const insp = document.getElementById('stage-inspector');
  if (ov) ov.style.display = 'none';
  if (insp) insp.style.display = 'block';

  _renderArtifactInspectorBody();
  syncSelectedSvgNode();
  renderStageBar();
  flashStage();

  if (scroll) {
    const st = document.getElementById('topo-stage');
    if (st && st.scrollIntoView) st.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
}

function toggleStageRawMode() {
  if (STAGE_MODE !== 'artifact') return;
  STAGE_RAW_MODE = !STAGE_RAW_MODE;
  _renderArtifactInspectorBody();
  renderStageBar();
}

function copyStageContent() {
  const txt = STAGE_COPY_TEXT || '';
  if (txt && typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(txt).then(() => {
      const btn = document.getElementById('stage-copy-btn');
      if (btn) {
        const old = btn.textContent;
        btn.textContent = '已复制 ✓';
        setTimeout(() => { btn.textContent = old; }, 1500);
      }
    }).catch(() => {});
  }
}

function openStageNode(scope, idx) {
  const insp = document.getElementById('stage-inspector');
  const ov = document.getElementById('stage-overview');
  if (!insp) return;

  const emb = WS.embedded_files || {};
  const resolveEmbKey = (...cands) => {
    for (const c of cands) {
      if (c && emb[c]) return c;
    }
    return '';
  };

  let nodeId = `${scope}-${idx}`;
  let badgeLabel = '💬 Agent 详情';
  let titleTxt = '💬 Agent 对话现场';
  let subTxt = '';
  let turns = [];
  let findings = [];
  let artKey = '';
  let artBtnLabel = '📄 打开该 Agent 产出文档';
  let customBodyHtml = '';

  if (scope === 'scout-orchestrator') {
    nodeId = 'scout-orchestrator';
    const exp = WS.exploration || {};
    const scouts = exp.scouts || [];
    badgeLabel = '💬 主控拆路';
    titleTxt = '💬 主控拆路（Orchestrator）';
    subTxt = `主控调度 · ${scouts.length} 路只读探索 Agent 正交并发`;
    const trackLines = scouts.map((s, i) => `- **S${i + 1} · ${s.short_label || s.role}**（${s.model || 'flash'}）：${s.track || s.role}`).join('\n');
    turns = [
      { role: 'prompt', label: '🎯 阶段目标 · Pre-V0 发散与收敛', text: exp.topology || `派发 ${scouts.length} 路正交只读侦察员并发摸底，汇聚为 1 页《开工简报》。` },
      { role: 'agent', label: '🤖 并行拆路清单', text: trackLines || '已完成 Pre-V0 并发拆路。' },
    ];
    artKey = resolveEmbKey(WS.brief_relpath);
    artBtnLabel = '📄 阅读开工简报';
  } else if (scope === 'scout') {
    const scouts = (WS.exploration && WS.exploration.scouts) || [];
    const sc = scouts[idx];
    if (!sc) return;
    badgeLabel = `💬 S${idx + 1} · ${sc.short_label || sc.role}`;
    titleTxt = `💬 S${idx + 1} · ${sc.role || sc.id || ('Scout ' + (idx + 1))}`;
    subTxt = `${sc.model || 'flash'} · ${sc.track || 'Pre-V0 并发探索'}`;
    findings = Array.isArray(sc.findings) ? sc.findings : [];
    if (Array.isArray(sc.dialogue) && sc.dialogue.length) {
      turns = sc.dialogue;
    } else {
      turns = [
        { role: 'prompt', label: '🎯 主控派发 / 探索切面', text: `请作为「${sc.role || sc.id}」专注只读探索：**${sc.track || '核心痛点与边界条件'}**，提炼可落地的关键发现。` },
        { role: 'agent', label: '🤖 探索核心发现', text: findings.length ? findings.map(f => `- ${f}`).join('\n') : '已完成本切面探索并提交主控汇总。' },
      ];
    }
    artKey = resolveEmbKey(sc.artifact_relpath, sc.output_artifact, WS.brief_relpath);
    if (artKey && artKey === WS.brief_relpath && !sc.artifact_relpath) {
      artBtnLabel = '📄 阅读开工简报';
    }
  } else if (scope === 'prod') {
    const d = (WS.details || {})[ACTIVE_ROUND];
    if (!d) return;
    const rMeta = (WS.rounds || []).find(r => r.round === ACTIVE_ROUND) || {};
    const agents = Array.isArray(d.production_agents) ? d.production_agents : [];
    const ag = agents[idx];
    if (ag) {
      badgeLabel = `💬 ${ag.short_label || ag.role}`;
      titleTxt = `💬 ${ag.role || ag.id || ('Agent ' + (idx + 1))}`;
      subTxt = `${ag.model || 'inherit'} · ${ag.stage || ACTIVE_ROUND}`;
      if (Array.isArray(ag.dialogue) && ag.dialogue.length) {
        turns = ag.dialogue;
      } else {
        turns = [
          { role: 'prompt', label: '🎯 主控派发 / 任务指令', text: `轮次 **${ACTIVE_ROUND}** · 阶段：**${ag.stage || '执行'}**。请围绕本轮假设完成交付并保持改动可归因。` },
          { role: 'agent', label: '🤖 Agent 思考与核心产出', text: ag.summary || '已完成本阶段协同产出与校验。' },
        ];
      }
      artKey = resolveEmbKey(ag.output_artifact_key, ag.artifact_relpath, ag.output_artifact, rMeta.artifact_relpath, d.artifact_relpath);
    } else {
      badgeLabel = `💬 ${ACTIVE_ROUND} 主笔`;
      titleTxt = `💬 本轮制作主笔 · ${ACTIVE_ROUND}`;
      subTxt = `inherit · ${ACTIVE_ROUND} 配方/产物落地`;
      const hyp = rMeta.hypothesis || (d.meta && d.meta.hypothesis) || '围绕上轮盲审核心痛点完成本轮单变量优化。';
      const chg = rMeta.change_plain || rMeta.single_change || (d.meta && d.meta.single_change) || '已完成本轮成品产出并移交独立盲审。';
      turns = [
        { role: 'prompt', label: '🎯 主控派发 / 本轮靶子', text: hyp },
        { role: 'agent', label: '🤖 主笔核心改动与交付', text: chg },
      ];
      artKey = resolveEmbKey(rMeta.artifact_relpath, d.artifact_relpath);
    }
  } else if (scope === 'reviewer') {
    const d = (WS.details || {})[ACTIVE_ROUND];
    const c0 = d && d.candidates && d.candidates[0];
    const p = c0 && c0.personas && c0.personas[idx];
    if (!p) return;
    const stMap = { accept: ['🟢 认可', 'tag-keep', 'hm-accept'], friction: ['🟡 遇阻', 'tag-warn', 'hm-friction'], reject: ['🔴 放弃', 'tag-discard', 'hm-reject'] };
    const [stCn, stCls] = stMap[p.final_state] || ['🟡 待复核', 'tag-warn', 'hm-friction'];
    const sc = Number(p.ssr_score ?? 0);
    const scCls = sc >= 3.8 ? 'green' : (sc >= 3.2 ? 'yellow' : 'red');
    badgeLabel = `🔍 ${p.id || ('P' + (idx + 1))} · ${clipLabel(p.name || '', 12)}`;
    titleTxt = `🔍 盲审评委聚焦 · ${p.name || p.id}`;
    subTxt = `${p.id} · ${p.tag || '独立盲审'} · 轮次 ${ACTIVE_ROUND}`;

    const pmf = p.ssr_pmf || [0, 0, 0, 0, 0];
    const bars = pmf.map((prob, bi) => {
      const pct = Math.round(prob * 100);
      const col = bi >= 3 ? 'var(--green)' : (bi === 2 ? 'var(--yellow)' : 'var(--red)');
      return `<div class="ssr-col" title="L${bi + 1}: ${pct}%"><div class="ssr-bar" style="height:${Math.max(3, Math.round(prob * 26))}px;background:${col}"></div><div class="ssr-lbl">L${bi + 1}</div></div>`;
    }).join('');

    const imgs = d.evidence_images || [];
    const segImgMap = {};
    imgs.forEach((img, iIdx) => {
      const sid = String(img.segment_id || '').toUpperCase().trim();
      if (sid && !segImgMap[sid]) segImgMap[sid] = iIdx;
    });

    const segLabels = c0.segment_labels || [];
    const segCodes = c0.segment_codes || [];
    const segTips = c0.segment_tooltips || segLabels;
    const segCards = (p.segments || []).map((seg, si) => {
      const [sLbl, , sHmCls] = stMap[seg.state] || ['🟡 遇阻', 'tag-warn', 'hm-friction'];
      const sLblTxt = segLabels[si] || seg.id || ('S' + (si + 1));
      const sCode = String(segCodes[si] || seg.id || ('S' + (si + 1))).toUpperCase();
      const evIdx = segImgMap[sCode];
      const evBtn = (evIdx !== undefined)
        ? `<button type="button" class="hm-ev-btn" data-action="open-lightbox" data-idx="${evIdx}" data-stop="1" title="查看 ${esc(sCode)} 现场截图">📸 现场</button>`
        : '';
      return `<div class="hm-cell ${sHmCls}">
        <div class="hm-head-row" title="${esc(segTips[si] || sLblTxt)}"><span class="hm-seg-lbl">${esc(sLblTxt)}</span><span class="hm-head-right">${evBtn}<span>${sLbl}</span></span></div>
        <div class="hm-react" data-prose="1">${esc(seg.reaction || '无逐段记录')}</div>
      </div>`;
    }).join('');

    const rMeta = (WS.rounds || []).find(r => r.round === ACTIVE_ROUND) || {};
    artKey = resolveEmbKey(rMeta.artifact_relpath, d.artifact_relpath);
    artBtnLabel = `📄 打开本轮被审成品（${ACTIVE_ROUND}）`;

    customBodyHtml = `
      <div class="rev-spotlight-top">
        <div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px">
            <span class="tag ${stCls}">${stCn}</span>
            <span class="p-score ${scCls}">SSR ${fmtNum(sc, 2)} / 5.0</span>
          </div>
          <div style="font-size:11px;color:var(--muted)">L1–L5 语义锚点概率分布</div>
          <div class="ssr-bars">${bars}</div>
        </div>
        <div style="display:flex;flex-direction:column;justify-content:center">
          <div style="font-size:11.5px;font-weight:700;color:var(--accent);margin-bottom:5px">💬 核心总评</div>
          <div style="font-size:13.5px;line-height:1.65;color:#e8edf5" data-prose="1">“${esc(p.summary_critique || '已完成独立盲审并给出评分。')}”</div>
        </div>
      </div>
      <div style="font-size:12px;font-weight:700;color:var(--muted);margin-bottom:8px">🔍 逐段真实体验与吐槽（${(p.segments || []).length} 段）</div>
      <div class="rev-seg-grid">${segCards}</div>
    `;

    const copyLines = [titleTxt, `${subTxt} · SSR ${fmtNum(sc, 2)} / 5.0`, '', '[核心总评]', p.summary_critique || '', ''];
    (p.segments || []).forEach((s, si) => {
      copyLines.push(`[${segLabels[si] || s.id}] (${s.state}) ${s.reaction || ''}`);
    });
    STAGE_COPY_TEXT = copyLines.join('\n').trim();
  } else if (scope === 'pre-reviewer') {
    const preList = WS.pre_v0_personas || [];
    const p = preList[idx];
    if (!p) return;
    badgeLabel = `👥 ${p.id || ('P' + (idx + 1))} · ${clipLabel(p.name || '', 12)}`;
    titleTxt = `👥 待测盲审评委 · ${p.name || p.id}`;
    subTxt = `${p.id || ('P' + (idx + 1))} · ${p.tag || '独立盲审角色'} · 状态：待 V0 首测`;
    turns = [
      {
        role: 'prompt',
        label: '🎯 锁定角色画像与痛点底线',
        text: `核心痛点：**${p.pain_point || '待补充'}**\n\nV0 成品产出后，将派发独立零上下文 Subagent 代入此角色进行逐段盲审。`,
      },
    ];
    artKey = resolveEmbKey(WS.brief_relpath, WS.program_relpath);
    artBtnLabel = '📄 阅读开工简报 / 实验宪法';
  } else {
    return;
  }

  let bodyInner = '';
  if (customBodyHtml) {
    bodyInner = customBodyHtml;
  } else {
    const renderTurn = t => {
      const cls = t.role === 'prompt' ? 'dlg-prompt' : (t.role === 'tool' ? 'dlg-tool' : 'dlg-agent');
      const bodyHtml = t.role === 'agent'
        ? renderMarkdown(t.text)
        : `<div data-prose="1" style="white-space:pre-wrap">${renderInlineMd(esc(t.text))}</div>`;
      return `<div class="dlg-turn ${cls}">
        <div class="dlg-turn-head">${esc(t.label)}</div>
        <div class="dlg-turn-body" data-prose="1">${bodyHtml}</div>
      </div>`;
    };
    const findingsHtml = findings.length
      ? `<div class="dlg-findings"><div class="dlg-findings-title">📌 核心发现摘要</div><ul>${findings.map(f => `<li data-prose="1">${esc(f)}</li>`).join('')}</ul></div>`
      : '';
    bodyInner = `<div class="dlg-timeline">${turns.map(renderTurn).join('')}</div>${findingsHtml}`;

    const copyLines = [titleTxt, subTxt, ''];
    turns.forEach(t => { copyLines.push(`[${t.label}]`, t.text, ''); });
    if (findings.length) copyLines.push('[核心发现摘要]', ...findings.map(f => '- ' + f));
    STAGE_COPY_TEXT = copyLines.join('\n').trim();
  }

  const artBtnHtml = artKey
    ? `<div class="dlg-art-cta"><button type="button" class="link-pill" data-action="inspect-artifact" data-key="${esc(artKey)}">${esc(artBtnLabel)}</button></div>`
    : '';

  insp.innerHTML = `
    <div class="insp-head">
      <div>
        <div class="insp-title">${esc(titleTxt)}</div>
        <div class="insp-sub">${esc(subTxt)}</div>
      </div>
    </div>
    ${bodyInner}
    ${artBtnHtml}
  `;

  STAGE_MODE = 'node';
  STAGE_NODE = { scope, idx, nodeId, label: badgeLabel };
  STAGE_ART_KEY = '';
  SELECTED_NODE_ID = nodeId;
  if (ov) ov.style.display = 'none';
  insp.style.display = 'block';
  syncSelectedSvgNode();
  renderStageBar();
  flashStage();
}

// --- Lightbox Modal ---
function renderLightbox() {
  const body = document.getElementById('lb-body');
  const title = document.getElementById('lb-title');
  const sbsBtn = document.getElementById('lb-sbs-btn');
  if (!body || !LB_IMAGES.length) return;
  const cur = LB_IMAGES[LB_IDX] || LB_IMAGES[0];
  const bench = LB_IMAGES.find(x => x.role === 'benchmark');
  const currImg = LB_IMAGES.find(x => x.role !== 'benchmark');
  const canSbs = Boolean(bench && currImg);
  if (sbsBtn) {
    sbsBtn.style.display = canSbs ? 'inline-block' : 'none';
    sbsBtn.textContent = LB_SBS ? '退出并排对照' : '并排对照（当前 vs 标杆）';
  }
  const roleMap = { current: '当前版', benchmark: '主标杆', evidence: '工作证据' };
  if (LB_SBS && canSbs) {
    body.classList.add('sbs');
    if (title) title.textContent = '并排对照：当前版 vs 主标杆';
    const leftImg = cur.role !== 'benchmark' ? cur : currImg;
    body.innerHTML = `
      <div class="lightbox-img-wrap">
        <div style="margin-bottom:8px"><span class="tag tag-exp">当前版</span> ${esc(leftImg.caption)}</div>
        <img class="lightbox-img" src="${esc(leftImg.data_uri || safeHref(leftImg.path))}" alt="${esc(leftImg.caption)}" />
      </div>
      <div class="lightbox-img-wrap">
        <div style="margin-bottom:8px"><span class="tag tag-keep">主标杆</span> ${esc(bench.caption)}</div>
        <img class="lightbox-img" src="${esc(bench.data_uri || safeHref(bench.path))}" alt="${esc(bench.caption)}" />
      </div>`;
  } else {
    body.classList.remove('sbs');
    const segTag = cur.segment_id ? `[关联 ${cur.segment_id}] ` : '';
    if (title) title.textContent = `[${roleMap[cur.role] || '证据'}] ${segTag}${cur.caption} (${LB_IDX + 1} / ${LB_IMAGES.length})`;
    body.innerHTML = `
      <div class="lightbox-img-wrap">
        <img class="lightbox-img" src="${esc(cur.data_uri || safeHref(cur.path))}" alt="${esc(cur.caption)}" />
        <div style="margin-top:8px;font-size:12px;color:var(--muted)">${esc(cur.path)}</div>
      </div>`;
  }
}

function openLightbox(imgs, idx) {
  LB_IMAGES = imgs || [];
  LB_IDX = idx || 0;
  LB_SBS = false;
  renderLightbox();
  document.getElementById('lightbox-modal')?.classList.add('open');
}

function closeLightbox() {
  document.getElementById('lightbox-modal')?.classList.remove('open');
}

function stepLightbox(delta) {
  if (!LB_IMAGES.length) return;
  LB_SBS = false;
  LB_IDX = (LB_IDX + delta + LB_IMAGES.length) % LB_IMAGES.length;
  renderLightbox();
}

function toggleLightboxSbs() {
  LB_SBS = !LB_SBS;
  renderLightbox();
}

document.addEventListener('keydown', e => {
  if (e.key === 'Escape') {
    const lb = document.getElementById('lightbox-modal');
    if (lb && lb.classList && lb.classList.contains('open')) {
      closeLightbox();
    } else if (STAGE_MODE !== 'overview') {
      returnToStageOverview();
    }
  }
});

// --- A. Multi-Round Evolution Overview (50-Round Scalable) ---
function isKeyMilestone(r, idx, allRounds) {
  if (idx === 0) return true;
  if (r.round === WS.best_checkpoint) return true;
  if (r.is_deep_reflection || Boolean(r.symposium_gene)) return true;
  const v = String(r.verdict || '').toLowerCase();
  if (v === 'discard' || v === 'ablate') return true;
  if (idx > 0) {
    const prev = allRounds[idx - 1];
    const curHf = getStrictGateAndHf(r).strictHf;
    const prevHf = getStrictGateAndHf(prev).strictHf;
    if (prevHf > 0 && curHf === 0) return true;
    if (Number(r.ssr_core || 0) - Number(prev.ssr_core || 0) >= 0.20) return true;
  }
  return false;
}

function getFilteredRounds() {
  const rounds = WS.rounds || [];
  const res = rounds.filter((r, idx) => {
    if (BRUSH_RANGE && (idx < BRUSH_RANGE[0] || idx > BRUSH_RANGE[1])) return false;
    if ((LEDGER_FILTER === 'key' || LEDGER_FILTER === 'keep') && !isKeyMilestone(r, idx, rounds)) return false;
    if (LEDGER_FILTER === 'discard' && !['discard', 'ablate', 'adjust'].includes(r.verdict)) return false;
    if (LEDGER_FILTER === 'defect' && !(getStrictGateAndHf(r).strictHf > 0 || r.data_conflict)) return false;
    if (LEDGER_FILTER === 'reflect' && !(r.is_deep_reflection || r.symposium_gene)) return false;
    if (LEDGER_SEARCH) {
      const q = LEDGER_SEARCH.toLowerCase();
      const hay = [r.round, r.change_plain, r.single_change, r.hypothesis, r.reflection, r.design_summary, r.expansion_added].join(' ').toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
  return LEDGER_SORT_DESC ? res.slice().reverse() : res;
}

function toggleLedgerSort() {
  LEDGER_SORT_DESC = !LEDGER_SORT_DESC;
  LEDGER_PAGE = 1;
  const btn = document.getElementById('ledger-sort-btn');
  if (btn) btn.textContent = LEDGER_SORT_DESC ? '⇅ 倒序' : '⇅ 正序';
  renderLedgerTable();
}

function jumpToBestRound() {
  const best = WS.best_checkpoint;
  if (!best) return;
  let filtered = getFilteredRounds();
  if (!filtered.some(r => r.round === best)) {
    BRUSH_RANGE = null;
    LEDGER_FILTER = 'all';
    LEDGER_SEARCH = '';
    const inp = document.getElementById('ledger-search');
    if (inp) inp.value = '';
    const box = document.getElementById('ledger-filters');
    if (box) box.querySelectorAll('.chip').forEach(c => c.classList.toggle('active', c.dataset.f === 'all'));
    renderEvolutionChart();
  }
  jumpToLedgerRound(best);
  if (WS.details && WS.details[best]) selectRound(best);
}

function setLedgerFilter(f) {
  LEDGER_FILTER = f;
  LEDGER_PAGE = 1;
  const box = document.getElementById('ledger-filters');
  if (box) {
    box.querySelectorAll('.chip').forEach(c => c.classList.toggle('active', c.dataset.f === f));
  }
  renderLedgerTable();
}

function onLedgerSearch(val) {
  LEDGER_SEARCH = String(val || '').trim();
  LEDGER_PAGE = 1;
  renderLedgerTable();
}

function clearBrushRange() {
  BRUSH_RANGE = null;
  LEDGER_PAGE = 1;
  renderEvolutionChart();
  renderLedgerTable();
}

function renderEvolutionChart() {
  const rounds = WS.rounds || [];
  const svg = document.getElementById('evo-svg');
  if (!WS.has_evolution || !rounds.length || !svg) return;

  const W = 960, H = 265, pL = 54, pR = 54, pT = 28, pB = 38;
  const pw = W - pL - pR, ph = H - pT - pB;
  const n = rounds.length;
  const xs = n === 1 ? [pL + pw / 2] : rounds.map((_, i) => pL + (pw * i) / (n - 1));
  const ySSR = v => pT + ph * (1 - Math.max(0, Math.min(5, v)) / 5);
  const yRet = v => pT + ph * (1 - Math.max(0, Math.min(100, v)) / 100);

  let out = '';
  for (const s of [1, 2, 3, 4, 5]) {
    const y = ySSR(s);
    out += `<line x1="${pL}" y1="${y}" x2="${W - pR}" y2="${y}" stroke="rgba(255,255,255,0.07)" stroke-dasharray="4 4" />`;
    out += `<text x="${pL - 10}" y="${y + 4}" fill="#8b96a9" font-size="11" text-anchor="end">${s}.0</text>`;
    out += `<text x="${W - pR + 10}" y="${y + 4}" fill="#8b96a9" font-size="11" text-anchor="start">${s * 20}%</text>`;
  }

  if (BRUSH_RANGE) {
    const x1 = Math.max(pL, xs[BRUSH_RANGE[0]] - 8);
    const x2 = Math.min(W - pR, xs[BRUSH_RANGE[1]] + 8);
    out += `<rect x="${x1}" y="${pT}" width="${Math.max(12, x2 - x1)}" height="${ph}" fill="rgba(96,165,250,0.14)" stroke="rgba(96,165,250,0.55)" stroke-width="1" />`;
  }

  const sympRoundsLow = new Set((WS.symposiums || []).map(s => String(s.triggered_after_round || '').toLowerCase()));
  const mustShow = new Set([0, n - 1]);
  rounds.forEach((r, i) => {
    if (r.round === WS.best_checkpoint || r.is_deep_reflection || sympRoundsLow.has(String(r.round || '').toLowerCase())) mustShow.add(i);
  });
  const placedXs = [];
  const labelIndices = [];
  if (n <= 12) {
    for (let i = 0; i < n; i++) labelIndices.push(i);
  } else {
    for (const idx of Array.from(mustShow).sort((a, b) => a - b)) {
      if (placedXs.every(px => Math.abs(px - xs[idx]) >= 34)) {
        placedXs.push(xs[idx]);
        labelIndices.push(idx);
      }
    }
    const step = Math.max(1, Math.ceil(n / 12));
    for (let i = 0; i < n; i += step) {
      if (!labelIndices.includes(i) && placedXs.every(px => Math.abs(px - xs[i]) >= 44)) {
        placedXs.push(xs[i]);
        labelIndices.push(i);
      }
    }
  }
  labelIndices.sort((a, b) => a - b).forEach(i => {
    const r = rounds[i];
    const isBest = r.round === WS.best_checkpoint;
    out += `<text x="${xs[i]}" y="${H - 12}" fill="${isBest ? '#c084fc' : '#cbd5e1'}" font-size="11.5" font-weight="${isBest ? '700' : '500'}" text-anchor="middle">${esc(r.round)}</text>`;
  });

  const bestIdx = rounds.findIndex(r => r.round === WS.best_checkpoint);
  if (bestIdx >= 0) {
    const bx = xs[bestIdx];
    out += `<line x1="${bx}" y1="${pT}" x2="${bx}" y2="${H - pB}" stroke="#c084fc" stroke-width="1.5" stroke-dasharray="4 3" stroke-opacity="0.65" />`;
  }

  const rollbackOverlay = [];
  let bestOverlay = '';

  const drawLine = (vals, yFn, color, dash = '', interactive = false) => {
    const pts = vals.map((v, i) => `${xs[i]},${yFn(v)}`).join(' ');
    if (vals.length > 1) out += `<polyline fill="none" stroke="${color}" stroke-width="2.4" stroke-dasharray="${dash}" points="${pts}" />`;
    vals.forEach((v, i) => {
      const r = rounds[i];
      const rad = n > 25 ? 3.2 : 4.4;
      const cls = interactive ? ' class="evo-pt" data-round="' + esc(r.round) + '" style="cursor:pointer"' : '';
      const isRollback = interactive && (r.verdict === 'discard' || r.verdict === 'ablate' || Boolean(r.rolled_back_to));
      const isBest = interactive && r.round === WS.best_checkpoint;
      const cx = xs[i], cy = yFn(v);
      if (isRollback) {
        rollbackOverlay.push(
          `<line x1="${cx}" y1="${cy}" x2="${cx}" y2="${H - pB}" stroke="#f87171" stroke-width="1.1" stroke-dasharray="3 3" stroke-opacity="0.45" />` +
          `<g${cls}><circle cx="${cx}" cy="${cy}" r="8" fill="#10141d" stroke="rgba(248,113,113,0.65)" stroke-width="1.4" />` +
          `<line x1="${cx - 5.5}" y1="${cy - 5.5}" x2="${cx + 5.5}" y2="${cy + 5.5}" stroke="#f87171" stroke-width="2.4" stroke-linecap="round" />` +
          `<line x1="${cx + 5.5}" y1="${cy - 5.5}" x2="${cx - 5.5}" y2="${cy + 5.5}" stroke="#f87171" stroke-width="2.4" stroke-linecap="round" />` +
          `<title>${esc(r.round)} (回滚/淘汰): ${v}</title></g>`
        );
      } else if (isBest) {
        bestOverlay = `<g${cls}><circle cx="${cx}" cy="${cy}" r="${rad + 3.2}" fill="#10141d" stroke="#c084fc" stroke-width="2.2" /><text x="${cx}" y="${cy + 3.8}" fill="#c084fc" font-size="10.5" font-weight="700" text-anchor="middle">★</text><title>${esc(r.round)} (最佳检查点): ${v}</title></g>`;
      } else {
        out += `<circle cx="${cx}" cy="${cy}" r="${rad}" fill="${color}"${cls}><title>${esc(r.round)}: ${v}</title></circle>`;
      }
    });
  };
  drawLine(rounds.map(r => r.ssr_core), ySSR, '#60a5fa', '', true);
  if (rounds.some(r => r.ssr_all !== r.ssr_core)) {
    drawLine(rounds.map(r => r.ssr_all), ySSR, '#c084fc', '5 3', false);
  }
  drawLine(rounds.map(r => r.accept_pct), yRet, '#34d399', '2 3', false);

  out += rollbackOverlay.join('');
  if (bestOverlay) out += bestOverlay;
  if (bestIdx >= 0) {
    const bx = xs[bestIdx];
    const by = ySSR(rounds[bestIdx].ssr_core);
    const pillTxt = `★ ${WS.best_checkpoint}`;
    const pillW = Math.max(66, pillTxt.length * 8 + 18);
    let pillCx = bx - 8;
    let pillY = by - 28;
    if (pillY < pT + 2) {
      pillY = pT + 2;
      pillCx = (bx > pL + pillW + 20) ? (bx - pillW / 2 - 12) : (bx + pillW / 2 + 12);
    }
    pillCx = Math.max(pL + pillW / 2 + 2, Math.min(W - pR - pillW / 2 - 2, pillCx));
    out += `<rect x="${pillCx - pillW / 2}" y="${pillY}" width="${pillW}" height="18" rx="9" fill="#10141d" fill-opacity="0.94" stroke="#c084fc" stroke-width="1.2" />`;
    out += `<text x="${pillCx}" y="${pillY + 12.5}" fill="#e9d5ff" font-size="10.5" font-weight="700" text-anchor="middle">${esc(pillTxt)}</text>`;
  }

  (WS.symposiums || []).forEach(sp => {
    const trigLow = String(sp.triggered_after_round || '').toLowerCase();
    const idx = rounds.findIndex(r => String(r.round || '').toLowerCase() === trigLow);
    if (idx >= 0) {
      const mx = idx < rounds.length - 1 ? (xs[idx] + xs[idx + 1]) / 2 : xs[idx];
      const clampedX = Math.max(pL + 50, Math.min(W - pR - 50, mx));
      out += `<line x1="${mx}" y1="${pT}" x2="${mx}" y2="${H - pB}" stroke="#fbbf24" stroke-width="1.8" stroke-dasharray="5 3" />`;
      out += `<rect x="${clampedX - 48}" y="${pT - 2}" width="96" height="18" rx="4" fill="#161b26" stroke="#fbbf24" stroke-width="1" />`;
      out += `<text x="${clampedX}" y="${pT + 10}" fill="#fbbf24" font-size="10" font-weight="700" text-anchor="middle">🔬 研讨会 ${esc(sp.id)}</text>`;
    }
  });

  out += `<rect id="evo-live-brush" x="0" y="${pT}" width="0" height="${ph}" fill="rgba(96,165,250,0.2)" stroke="#60a5fa" stroke-width="1" style="display:none;pointer-events:none" />`;
  out += `<g font-size="11.5" fill="#8b96a9">
    <circle cx="${pL + 8}" cy="12" r="4" fill="#60a5fa"/><text x="${pL + 16}" y="16">固定核心评委</text>
    <circle cx="${pL + 108}" cy="12" r="4" fill="#c084fc"/><text x="${pL + 116}" y="16">含新增压力评委</text>
    <circle cx="${pL + 220}" cy="12" r="4" fill="#34d399"/><text x="${pL + 228}" y="16">认可率 %</text>
    <text x="${pL + 296}" y="16" fill="#f87171" font-weight="700">×</text><text x="${pL + 308}" y="16">回滚/淘汰</text>
    <text x="${pL + 378}" y="16" fill="#c084fc" font-weight="700">★</text><text x="${pL + 392}" y="16">最佳版</text>
  </g>`;
  svg.innerHTML = out;

  svg.querySelectorAll('.evo-pt').forEach(pt => {
    pt.addEventListener('click', e => {
      e.stopPropagation();
      const rn = pt.dataset.round;
      jumpToLedgerRound(rn);
      if (WS.details && WS.details[rn]) {
        selectRound(rn);
        const top = document.getElementById('master-topo-section');
        if (top && top.scrollIntoView) top.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    });
  });

  if (!svg._brushBound) {
    svg._brushBound = true;
    let dragging = false, startX = 0;
    const toSvgX = (clientX, clientY = 0) => {
      if (typeof svg.getScreenCTM === 'function' && typeof svg.createSVGPoint === 'function') {
        const ctm = svg.getScreenCTM();
        if (ctm) {
          const pt = svg.createSVGPoint();
          pt.x = clientX;
          pt.y = clientY;
          return pt.matrixTransform(ctm.inverse()).x;
        }
      }
      const rect = svg.getBoundingClientRect();
      return ((clientX - rect.left) / Math.max(1, rect.width)) * W;
    };
    const hideLiveBrush = () => {
      dragging = false;
      const rectEl = document.getElementById('evo-live-brush');
      if (rectEl) rectEl.style.display = 'none';
    };
    svg.addEventListener('mousedown', e => {
      if (e.target && typeof e.target.closest === 'function' && e.target.closest('.evo-pt')) return;
      if (typeof e.preventDefault === 'function') e.preventDefault();
      dragging = true;
      startX = toSvgX(e.clientX, e.clientY);
    });
    window.addEventListener('mousemove', e => {
      if (!dragging) return;
      const curX = toSvgX(e.clientX, e.clientY);
      const rectEl = document.getElementById('evo-live-brush');
      if (rectEl) {
        const x1 = Math.max(pL, Math.min(startX, curX));
        const x2 = Math.min(W - pR, Math.max(startX, curX));
        rectEl.style.display = (x2 - x1) > 6 ? 'block' : 'none';
        rectEl.setAttribute('x', x1);
        rectEl.setAttribute('width', Math.max(0, x2 - x1));
      }
    });
    window.addEventListener('mouseup', e => {
      if (!dragging) return;
      const endX = toSvgX(e.clientX, e.clientY);
      hideLiveBrush();
      const cStart = Math.max(pL, Math.min(W - pR, startX));
      const cEnd = Math.max(pL, Math.min(W - pR, endX));
      const x1 = Math.min(cStart, cEnd), x2 = Math.max(cStart, cEnd);
      if (x2 - x1 > 14 && rounds.length > 1) {
        const xsNow = rounds.map((_, i) => pL + (pw * i) / (rounds.length - 1));
        const inside = xsNow.map((x, i) => ({ x, i })).filter(p => p.x >= x1 - 8 && p.x <= x2 + 8);
        let lo = 0, hi = rounds.length - 1;
        if (inside.length > 0) {
          lo = inside[0].i;
          hi = inside[inside.length - 1].i;
        } else {
          const nearestIdx = targetX => {
            let bestI = 0, bestD = Infinity;
            xsNow.forEach((x, i) => {
              const d = Math.abs(x - targetX);
              if (d < bestD) { bestD = d; bestI = i; }
            });
            return bestI;
          };
          const i1 = nearestIdx(x1), i2 = nearestIdx(x2);
          lo = Math.max(0, Math.min(rounds.length - 1, Math.min(i1, i2)));
          hi = Math.max(0, Math.min(rounds.length - 1, Math.max(i1, i2)));
        }
        if (lo <= hi) {
          BRUSH_RANGE = [lo, hi];
          LEDGER_PAGE = 1;
          renderEvolutionChart();
          renderLedgerTable();
        }
      }
    });
    window.addEventListener('blur', hideLiveBrush);
  }
}

function jumpToLedgerRound(rname) {
  const filtered = getFilteredRounds();
  const idx = filtered.findIndex(r => r.round === rname);
  if (idx >= 0 && !LEDGER_SHOW_ALL) {
    LEDGER_PAGE = Math.floor(idx / LEDGER_PAGE_SIZE) + 1;
    renderLedgerTable();
  }
  const tbl = document.getElementById('ledger-tbl');
  if (tbl) {
    tbl.querySelectorAll('tr[data-round]').forEach(tr => tr.classList.toggle('active-row', tr.dataset.round === rname));
  }
}

function renderLedgerTable() {
  const rounds = WS.rounds || [];
  const tbl = document.getElementById('ledger-tbl');
  const pager = document.getElementById('ledger-pager');
  const pagerTop = document.getElementById('ledger-pager-top');
  const brushPill = document.getElementById('brush-pill');
  const brushHeaderPill = document.getElementById('brush-header-pill');
  if (!tbl || !rounds.length) return;

  const brushBtnHtml = BRUSH_RANGE
    ? `<button type="button" class="chip active" data-action="clear-brush">↺ 重置区间 (${esc(rounds[BRUSH_RANGE[0]]?.round || '')}–${esc(rounds[BRUSH_RANGE[1]]?.round || '')})</button>`
    : '';
  if (brushPill) brushPill.innerHTML = brushBtnHtml;
  if (brushHeaderPill) brushHeaderPill.innerHTML = brushBtnHtml;

  const baseWithIdx = [];
  rounds.forEach((r, idx) => {
    if (BRUSH_RANGE && (idx < BRUSH_RANGE[0] || idx > BRUSH_RANGE[1])) return;
    if (LEDGER_SEARCH) {
      const q = LEDGER_SEARCH.toLowerCase();
      const hay = [r.round, r.change_plain, r.single_change, r.hypothesis, r.reflection, r.design_summary, r.expansion_added].join(' ').toLowerCase();
      if (!hay.includes(q)) return;
    }
    baseWithIdx.push([r, idx]);
  });
  const counts = {
    all: baseWithIdx.length,
    key: baseWithIdx.filter(([r, idx]) => isKeyMilestone(r, idx, rounds)).length,
    discard: baseWithIdx.filter(([r]) => ['discard', 'ablate', 'adjust'].includes(r.verdict)).length,
    defect: baseWithIdx.filter(([r]) => getStrictGateAndHf(r).strictHf > 0 || r.data_conflict).length,
    reflect: baseWithIdx.filter(([r]) => r.is_deep_reflection || r.symposium_gene).length,
  };
  const chipNames = { all: '全部', key: '关键拐点', discard: '失败/回滚', defect: '有硬伤', reflect: '深度反思' };
  const filterBox = document.getElementById('ledger-filters');
  if (filterBox) {
    filterBox.querySelectorAll('.chip').forEach(btn => {
      const f = btn.dataset.f;
      if (chipNames[f]) {
        const c = counts[f] ?? 0;
        btn.textContent = `${chipNames[f]} ${c}`;
        btn.classList.toggle('is-zero', c === 0);
      }
    });
  }

  const learnCount = rounds.filter(r => r.learning_case || r.extracted_technique || r.metric_evolution).length;
  const expCount = rounds.filter(r => Boolean(r.expansion_added)).length;
  const showLearn = learnCount > 0 && (learnCount / rounds.length) >= 0.40;
  const showExp = expCount > 0 && (expCount / rounds.length) >= 0.40;

  const filtered = getFilteredRounds();
  const total = filtered.length;
  const totalPages = Math.max(1, Math.ceil(total / LEDGER_PAGE_SIZE));
  if (LEDGER_PAGE > totalPages) LEDGER_PAGE = totalPages;
  const startOffset = LEDGER_SHOW_ALL ? 0 : (LEDGER_PAGE - 1) * LEDGER_PAGE_SIZE;
  const slice = LEDGER_SHOW_ALL ? filtered : filtered.slice(startOffset, startOffset + LEDGER_PAGE_SIZE);

  let h = '<thead><tr><th>轮次</th><th>改动摘要 &amp; 假设</th>';
  if (showLearn) h += '<th>学习案例 &amp; 标尺演进</th>';
  if (showExp) h += '<th><span class="tip" data-tip="未见压力集（Holdout）与新增角色扩容记录，验证稳定性防过拟合">稳定性扩容</span></th>';
  h += '<th>核心指标</th><th><span class="tip" data-tip="保留/回滚=与上一最佳版相比；达标/待修=是否满足最终交付门禁">裁决 / 准入</span></th><th>诚实反思</th></tr></thead><tbody>';

  if (!slice.length) {
    const colSpan = 5 + (showLearn ? 1 : 0) + (showExp ? 1 : 0);
    h += `<tr><td colspan="${colSpan}" style="text-align:center;color:var(--muted);padding:22px">没有匹配当前筛选条件的轮次</td></tr>`;
  }

  for (const r of slice) {
    const bestBadge = r.round === WS.best_checkpoint ? ' <span class="tag tag-best">BEST</span>' : '';
    const refBadge = r.is_deep_reflection ? '<div><span class="tag tag-reflect">🧠 深度反思</span></div>' : '';
    const sympBadge = r.symposium_gene ? `<div><span class="tag tag-symp" data-prose="1">🔬 ${esc(r.symposium_gene)}</span></div>` : '';

    const learnParts = [];
    if (r.learning_case) learnParts.push(`案例：${r.learning_case}`);
    if (r.extracted_technique) learnParts.push(`技法：${r.extracted_technique}`);
    if (r.metric_evolution) learnParts.push(`📏 标尺：${r.metric_evolution}`);

    const expDisplay = humanizeDisplayText(r.expansion_added || '');
    const microTags = [];
    if (!showLearn && learnParts.length) {
      microTags.push(`<span class="ledger-micro-tag" data-prose="1">📚 ${esc(learnParts.join(' · '))}</span>`);
    }
    if (!showExp && expDisplay) {
      microTags.push(`<span class="ledger-micro-tag" data-prose="1">🧪 扩容：${esc(expDisplay)}</span>`);
    }

    const { strictHf } = getStrictGateAndHf(r);
    let hfHtml = '';
    if (r.data_conflict) {
      const ledHf = r.data_conflict.ledger_hf;
      const revHf = r.data_conflict.review_hf;
      let diffNote = '';
      if (ledHf !== null && ledHf !== undefined && Number(ledHf) !== strictHf) {
        diffNote = ` <span class="muted" style="font-size:11px">(账本记 ${esc(ledHf)})</span>`;
      } else if (revHf !== null && revHf !== undefined && Number(revHf) !== strictHf) {
        diffNote = ` <span class="muted" style="font-size:11px">(盲审记 ${esc(revHf)})</span>`;
      }
      hfHtml = `硬伤: <strong class="${strictHf === 0 ? 'green' : 'red'}">${strictHf}</strong>${diffNote}`;
    } else {
      hfHtml = `硬伤: <strong class="${strictHf === 0 ? 'green' : 'red'}">${strictHf}</strong>`;
    }

    const metrics = [
      `固定核心评委: <strong>${fmtNum(r.ssr_core, 2)}</strong>`,
      r.ssr_all !== r.ssr_core ? `含新增压力评委: <strong>${fmtNum(r.ssr_all, 2)}</strong>` : '',
      `认可: <strong>${fmtNum(r.accept_pct, 1)}%</strong>`,
      hfHtml,
      r.objective_note ? `<span style="color:#fbbf24" data-prose="1">${esc(r.objective_note)}</span>` : '',
      r.blind_vs_best ? `vs最佳: ${esc(r.blind_vs_best)}` : '',
      r.blind_vs_benchmark ? `vs标杆: ${esc(r.blind_vs_benchmark)}` : '',
    ].filter(Boolean).join('<br>');

    const rb = r.rolled_back_to ? `<div style="font-size:11px;color:var(--red);margin-top:3px">回滚→${esc(r.rolled_back_to)}</div>` : '';
    const links = [
      r.artifact_relpath ? `<button type="button" class="link-pill" style="padding:2px 7px;font-size:11px;margin-top:4px" data-action="inspect-artifact" data-scroll="1" data-stop="1" data-key="${esc(r.artifact_relpath)}">产物</button>` : '',
      r.samples_relpath ? `<a class="link-pill" style="padding:2px 7px;font-size:11px;margin-top:4px" href="${esc(safeHref(r.samples_relpath))}" target="_blank" rel="noopener" data-stop="1">样本</a>` : '',
    ].filter(Boolean).join(' ');

    const primaryChange = r.change_plain || r.single_change || '—';
    const hypoText = String(r.hypothesis || '').trim();
    const hypoHtml = hypoText
      ? `<div class="ledger-hypo" title="${esc(hypoText)}" data-prose="1">${esc(hypoText)}</div>`
      : '';
    const metaRowHtml = microTags.length
      ? `<div class="ledger-meta-row">${microTags.join('')}</div>`
      : '';

    const refl = r.reflection || '—';
    const isLongRefl = refl.length > 90;
    const reflHtml = isLongRefl
      ? `<div class="reflect-text clamped" data-prose="1">${esc(refl)}</div><button type="button" class="inline-toggle" data-action="toggle-reflect" data-stop="1">展开全文</button>`
      : `<div class="reflect-text" data-prose="1">${esc(refl)}</div>`;

    const rowCls = [r.has_detail ? 'clickable' : '', r.round === ACTIVE_ROUND ? 'active-row' : ''].filter(Boolean).join(' ');
    h += `<tr class="${rowCls}" data-round="${esc(r.round)}">
      <td style="white-space:nowrap"><strong>${esc(r.round)}</strong>${bestBadge}<div style="font-size:11px;color:var(--muted)">基线: ${esc(r.base_checkpoint)}</div>${refBadge}${sympBadge}${links ? `<div style="margin-top:3px">${links}</div>` : ''}</td>
      <td><div class="ledger-headline" data-prose="1">${esc(primaryChange)}</div>${hypoHtml}${metaRowHtml}</td>
      ${showLearn ? `<td style="font-size:12px" data-prose="1">${esc(learnParts.join(' / ') || '—')}</td>` : ''}
      ${showExp ? `<td style="font-size:12px" data-prose="1">${esc(expDisplay || '—')}</td>` : ''}
      <td style="font-size:12px;white-space:nowrap">${metrics}</td>
      <td>${renderVerdictBadge(r)}${rb}</td>
      <td style="font-size:12px;color:#cbd5e1;min-width:210px">${reflHtml}</td>
    </tr>`;
  }
  h += '</tbody>';
  tbl.innerHTML = h;

  const rangeStart = total === 0 ? 0 : startOffset + 1;
  const rangeEnd = total === 0 ? 0 : startOffset + slice.length;
  const pagerHtml = (total <= LEDGER_PAGE_SIZE && !LEDGER_SHOW_ALL)
    ? `<div>显示第 ${rangeStart}–${rangeEnd} 条 / 共 ${total} 轮${total !== rounds.length ? `（总计 ${rounds.length} 轮）` : ''}</div>`
    : `
      <div>显示第 ${rangeStart}–${rangeEnd} 条 / 共 ${total} 轮${total !== rounds.length ? `（总计 ${rounds.length} 轮）` : ''}</div>
      <div class="pager-btns">
        ${!LEDGER_SHOW_ALL ? `
          <button type="button" class="ctrl-btn" ${LEDGER_PAGE <= 1 ? 'disabled' : ''} data-action="pager-prev">◀ 上一页</button>
          <span>第 ${LEDGER_PAGE} / ${totalPages} 页</span>
          <button type="button" class="ctrl-btn" ${LEDGER_PAGE >= totalPages ? 'disabled' : ''} data-action="pager-next" data-total-pages="${totalPages}">下一页 ▶</button>
        ` : ''}
        <button type="button" class="ctrl-btn" data-action="pager-toggle-all">${LEDGER_SHOW_ALL ? '分页显示 (8条/页)' : '显示全部'}</button>
      </div>`;
  if (pagerTop) pagerTop.innerHTML = pagerHtml;
  if (pager) pager.innerHTML = pagerHtml;
}

function toggleReflect(btn) {
  const box = btn.previousElementSibling;
  if (!box) return;
  const clamped = box.classList.toggle('clamped');
  btn.textContent = clamped ? '展开全文' : '收起';
}

function initEvolution() {
  const sortBtn = document.getElementById('ledger-sort-btn');
  if (sortBtn) sortBtn.textContent = LEDGER_SORT_DESC ? '⇅ 倒序' : '⇅ 正序';
  const filterBox = document.getElementById('ledger-filters');
  if (filterBox) {
    filterBox.querySelectorAll('.chip').forEach(btn => {
      btn.addEventListener('click', () => setLedgerFilter(btn.dataset.f));
    });
  }
  renderEvolutionChart();
  renderLedgerTable();
}

// --- B. Unified Top Master Topology & Round Switcher ---
let MASTER_TOPO_LAYOUT = null;
let MASTER_LEFT_HTML = '';

function renderMasterRoundSwitcher() {
  const box = document.getElementById('master-topo-switcher');
  if (!box) return;
  const symps = WS.symposiums || [];
  let sympHtml = '';
  if (symps.length > 1) {
    sympHtml = `<span class="muted" style="font-size:12px">研究：</span>` + symps.map(s =>
      `<button type="button" class="topo-rpill topo-rpill-symp ${s.id === ACTIVE_SYMP_ID ? 'active' : ''}" data-action="select-symp" data-sid="${esc(s.id)}">🔬 ${esc(s.id)}</button>`
    ).join('') + `<span class="topo-switcher-sep"></span>`;
  }

  const keys = Object.keys(WS.details || {});
  if (keys.length === 0) {
    box.innerHTML = `${sympHtml}<span class="tag tag-exp">待 V0 启动</span>`;
    return;
  }
  if (keys.length === 1) {
    box.innerHTML = `${sympHtml}<span class="tag tag-exp">${esc(keys[0])}${keys[0] === WS.best_checkpoint ? ' ★ 最佳' : ''}</span>`;
    return;
  }
  const bestKey = (WS.best_checkpoint && WS.details[WS.best_checkpoint]) ? WS.best_checkpoint : '';
  if (keys.length > 10) {
    const opts = keys.map(k => `<option value="${esc(k)}" ${k === ACTIVE_ROUND ? 'selected' : ''}>${esc(k)}${k === WS.best_checkpoint ? ' ★ 最佳' : ''}</option>`).join('');
    box.innerHTML = `${sympHtml}
      <span class="muted" style="font-size:12px">切换轮次：</span>
      <select class="ctrl-select" id="master-round-select" data-change="select-round">${opts}</select>
      ${bestKey && ACTIVE_ROUND !== bestKey ? `<button type="button" class="topo-rpill" data-action="select-round" data-round="${esc(bestKey)}">★ 最佳 (${esc(bestKey)})</button>` : ''}
    `;
  } else {
    box.innerHTML = sympHtml + keys.map(k =>
      `<button type="button" class="topo-rpill ${k === ACTIVE_ROUND ? 'active' : ''}" data-action="select-round" data-round="${esc(k)}">${esc(k)}${k === WS.best_checkpoint ? ' ★' : ''}</button>`
    ).join('');
  }
}

function drawPhaseBracket(x1, x2, yTop, yBot, title, strokeCol, titleCol, dashed = false, fillBg = '') {
  const dashAttr = dashed ? ' stroke-dasharray="5 3.5"' : '';
  const cx = (x1 + x2) / 2;
  const approxW = Math.min(x2 - x1 - 36, Math.max(120, String(title).length * 10.5 + 28));
  const pillL = cx - approxW / 2;
  const pillR = cx + approxW / 2;
  let s = '';
  if (fillBg) {
    s += `<rect x="${x1.toFixed(1)}" y="${yTop.toFixed(1)}" width="${(x2 - x1).toFixed(1)}" height="${(yBot - yTop).toFixed(1)}" rx="10" fill="${fillBg}" />`;
  }
  s += `<path d="M ${pillL.toFixed(1)} ${yTop.toFixed(1)} L ${(x1 + 8).toFixed(1)} ${yTop.toFixed(1)} Q ${x1.toFixed(1)} ${yTop.toFixed(1)} ${x1.toFixed(1)} ${(yTop + 8).toFixed(1)} L ${x1.toFixed(1)} ${(yBot - 8).toFixed(1)} Q ${x1.toFixed(1)} ${yBot.toFixed(1)} ${(x1 + 8).toFixed(1)} ${yBot.toFixed(1)} L ${(x2 - 8).toFixed(1)} ${yBot.toFixed(1)} Q ${x2.toFixed(1)} ${yBot.toFixed(1)} ${x2.toFixed(1)} ${(yBot - 8).toFixed(1)} L ${x2.toFixed(1)} ${(yTop + 8).toFixed(1)} Q ${x2.toFixed(1)} ${yTop.toFixed(1)} ${(x2 - 8).toFixed(1)} ${yTop.toFixed(1)} L ${pillR.toFixed(1)} ${yTop.toFixed(1)}" fill="none" stroke="${strokeCol}" stroke-opacity="0.58" stroke-width="1.35"${dashAttr} />`;
  s += `<rect x="${pillL.toFixed(1)}" y="${(yTop - 12).toFixed(1)}" width="${approxW.toFixed(1)}" height="22" rx="11" fill="#10141d" stroke="${strokeCol}" stroke-opacity="0.65" stroke-width="1.1" />`;
  s += `<text x="${cx.toFixed(1)}" y="${(yTop + 2.5).toFixed(1)}" fill="${titleCol}" font-size="11.5" font-weight="700" text-anchor="middle">${esc(title)}</text>`;
  return s;
}

function _normArtPath(p) {
  return String(p || '').trim().replace(/^\.\//, '').replace(/\\/g, '/').toLowerCase();
}

function _artBaseName(p) {
  const n = _normArtPath(p);
  if (!n) return '';
  const parts = n.split('/');
  return parts[parts.length - 1];
}

function _isSameArtifact(outArt, outKey, roundArtKey) {
  const rNorm = _normArtPath(roundArtKey);
  if (!rNorm) return false;
  const rBase = _artBaseName(roundArtKey);
  for (const cand of [outKey, outArt]) {
    const cNorm = _normArtPath(cand);
    if (!cNorm) continue;
    if (cNorm === rNorm) return true;
    if (rBase && _artBaseName(cand) === rBase) return true;
  }
  return false;
}

function _roundChainSpec(rname) {
  const d = (WS.details || {})[rname];
  if (!d) return { chainItems: [], personas: [] };
  const agents = Array.isArray(d.production_agents) ? d.production_agents : [];
  const c0 = (d.candidates && d.candidates[0]) || null;
  const personas = (c0 && Array.isArray(c0.personas)) ? c0.personas : [];
  const rMetaCur = (WS.rounds || []).find(r => r.round === rname) || {};
  const roundArtKey = rMetaCur.artifact_relpath || d.artifact_relpath || '';
  const embMap = WS.embedded_files || {};

  const chainItems = [];
  let lastPillNorm = '';
  if (agents.length) {
    agents.forEach((ag, idx) => {
      chainItems.push({ type: 'agent', ag, idx });
      const outArt = String(ag.output_artifact || '').trim();
      const outKey = ag.output_artifact_key || ag.artifact_relpath || (embMap[outArt] ? outArt : '');
      // Deduplicate intermediate pill if it resolves to the same file as final round artifact
      if (outArt && !_isSameArtifact(outArt, outKey, roundArtKey)) {
        const curNorm = _normArtPath(outKey || outArt);
        if (curNorm && curNorm !== lastPillNorm) {
          lastPillNorm = curNorm;
          chainItems.push({
            type: 'pill',
            label: shortArtifactName(outArt),
            full: outArt,
            key: (outKey && embMap[outKey]) ? outKey : '',
          });
        }
      }
    });
  } else {
    chainItems.push({
      type: 'agent',
      idx: 0,
      ag: {
        id: '主笔',
        role: `${rname} 主笔产出`,
        short_label: `${rname} 主笔产出`,
        model: 'inherit',
        stage: '配方落地',
      },
    });
  }
  const finalArtName = roundArtKey ? shortArtifactName(roundArtKey) : '本轮成品';
  const finalArtClickable = Boolean(roundArtKey && embMap[roundArtKey]);
  chainItems.push({
    type: 'final-pill',
    label: '本轮成品',
    sub: roundArtKey ? finalArtName : rname,
    full: roundArtKey || `${rname} 交付产物`,
    key: finalArtClickable ? roundArtKey : '',
  });
  return { chainItems, personas };
}

function computeMasterTopoLayout() {
  const scouts = (WS.exploration && WS.exploration.scouts) || [];
  const hasScouts = scouts.length > 0;
  const nSc = scouts.length;
  const leftRows = !hasScouts ? 0 : (nSc <= 5 ? nSc : Math.ceil(nSc / 2));

  const symps = WS.symposiums || [];
  const hasSymp = symps.length > 0;
  const maxExpN = hasSymp ? Math.max(1, ...symps.map(s => (s.experts || []).length || 1)) : 0;
  const midRows = !hasSymp ? 0 : (maxExpN <= 4 ? maxExpN : Math.ceil(maxExpN / 2));

  const dKeys = Object.keys(WS.details || {});
  let maxRevRows = 1;
  let maxRightMinW = 580;
  if (dKeys.length > 0) {
    dKeys.forEach(k => {
      const { chainItems, personas } = _roundChainSpec(k);
      const kRev = personas.length;
      const revCols = kRev >= 5 ? 2 : (kRev > 0 ? 1 : 0);
      const revRows = revCols === 2 ? Math.ceil(kRev / 2) : Math.max(1, kRev);
      if (revRows > maxRevRows) maxRevRows = revRows;
      // Generous right padding (>=92px from right bracket wall)
      const revZoneW = revCols === 2 ? 296 : (revCols === 1 ? 172 : 28);
      const chainW = chainItems.reduce((acc, it) => acc + (it.type === 'agent' ? 98 : 114), 0) + 36;
      const needW = Math.max(580, chainW + revZoneW + 40);
      if (needW > maxRightMinW) maxRightMinW = needW;
    });
  } else {
    const preN = (WS.pre_v0_personas || []).length;
    const revCols = preN >= 5 ? 2 : (preN > 0 ? 1 : 0);
    maxRevRows = revCols === 2 ? Math.ceil(preN / 2) : Math.max(1, preN);
    maxRightMinW = revCols === 2 ? 600 : 520;
  }

  const maxRows = Math.max(1, leftRows, midRows, maxRevRows);
  const topPad = 46;
  const botPad = 44;
  const rowGap = 74;
  const H = Math.max(216, topPad + botPad + (maxRows - 1) * rowGap + 56);
  const yTop = 32;
  const yBot = H - 12;
  const midY = topPad + (H - topPad - botPad) / 2;

  let leftBStart = 12, leftBEnd = 12, orchX = 52, scCol1X = 180, scCol2X = null, briefX = 282, briefW = 104;
  let midBStart = 0, midBEnd = 0, dosX = 0, expCol1X = 0, expCol2X = null, genesX = 0, midPillW = 96;
  let nextStart = 12;

  if (hasScouts) {
    if (nSc <= 5) {
      orchX = 54;
      scCol1X = 180;
      scCol2X = null;
      briefX = 282;
      briefW = 104;
      leftBEnd = 402;
    } else {
      orchX = 50;
      scCol1X = 160;
      scCol2X = 280;
      briefX = 368;
      briefW = 104;
      leftBEnd = 488;
    }
    nextStart = leftBEnd + 34;
  }

  if (hasSymp) {
    midBStart = nextStart;
    dosX = midBStart + 14;
    if (maxExpN <= 4) {
      expCol1X = dosX + midPillW + 70;
      expCol2X = null;
      genesX = expCol1X + 68;
    } else {
      expCol1X = dosX + midPillW + 62;
      expCol2X = expCol1X + 96;
      genesX = expCol2X + 62;
    }
    midBEnd = genesX + midPillW + 14;
    nextStart = midBEnd + 34;
  }

  const rightBStart = nextStart;
  const bracketCount = (hasScouts ? 1 : 0) + (hasSymp ? 1 : 0) + 1;
  const minW = bracketCount >= 3 ? 1420 : (bracketCount === 2 ? 1120 : 960);
  const W = Math.max(minW, rightBStart + maxRightMinW + 12);
  const rightBEnd = W - 12;

  return {
    hasScouts, nSc, hasSymp, maxExpN, H, W, topPad, botPad, rowGap, yTop, yBot, midY,
    leftBStart, leftBEnd, orchX, scCol1X, scCol2X, briefX, briefW,
    midBStart, midBEnd, dosX, expCol1X, expCol2X, genesX, midPillW,
    rightBStart, rightBEnd,
  };
}

function buildMasterLeftHtml(L) {
  const scouts = (WS.exploration && WS.exploration.scouts) || [];
  if (!L.hasScouts || !scouts.length) return '';
  const scColors = ['#60a5fa', '#38bdf8', '#818cf8', '#c084fc'];
  const rOrch = 21;
  const rSc = L.nSc >= 6 ? 19 : 20;
  const briefH = 44;

  let edges = '';
  let nodes = '';
  const positions = [];
  if (L.nSc <= 5) {
    const startY = L.midY - ((L.nSc - 1) * L.rowGap) / 2;
    for (let i = 0; i < L.nSc; i++) positions.push([L.scCol1X, startY + i * L.rowGap, false]);
  } else {
    const leftN = Math.ceil(L.nSc / 2);
    const rightN = L.nSc - leftN;
    const startY1 = L.midY - ((leftN - 1) * L.rowGap) / 2;
    const startY2 = L.midY - (Math.max(0, rightN - 1) * L.rowGap) / 2;
    for (let i = 0; i < leftN; i++) positions.push([L.scCol1X, startY1 + i * L.rowGap, false]);
    for (let i = 0; i < rightN; i++) positions.push([L.scCol2X, startY2 + i * L.rowGap, true]);
  }

  scouts.forEach((sc, idx) => {
    const [cx, cy, isCol2] = positions[idx];
    const col = scColors[idx % scColors.length];
    const inOp = isCol2 ? '0.32' : '0.46';
    const outOp = isCol2 ? '0.46' : '0.34';

    const x1 = L.orchX + rOrch;
    const x2 = cx - rSc - 3;
    const c1x = x1 + (x2 - x1) * (isCol2 ? 0.34 : 0.42);
    const c2x = x1 + (x2 - x1) * (isCol2 ? 0.72 : 0.58);
    edges += `<path d="M ${x1.toFixed(1)} ${L.midY.toFixed(1)} C ${c1x.toFixed(1)} ${L.midY.toFixed(1)}, ${c2x.toFixed(1)} ${cy.toFixed(1)}, ${x2.toFixed(1)} ${cy.toFixed(1)}" fill="none" stroke="${col}" stroke-opacity="${inOp}" stroke-width="1.5" />`;
    edges += `<polygon points="${(x2 - 4).toFixed(1)},${(cy - 2.8).toFixed(1)} ${(x2 + 2).toFixed(1)},${cy.toFixed(1)} ${(x2 - 4).toFixed(1)},${(cy + 2.8).toFixed(1)}" fill="${col}" fill-opacity="0.82" />`;

    const x3 = cx + rSc;
    const x4 = L.briefX - 4;
    const c3x = x3 + (x4 - x3) * (isCol2 ? 0.44 : 0.58);
    const c4x = x3 + (x4 - x3) * (isCol2 ? 0.58 : 0.72);
    edges += `<path d="M ${x3.toFixed(1)} ${cy.toFixed(1)} C ${c3x.toFixed(1)} ${cy.toFixed(1)}, ${c4x.toFixed(1)} ${L.midY.toFixed(1)}, ${x4.toFixed(1)} ${L.midY.toFixed(1)}" fill="none" stroke="#34d399" stroke-opacity="${outOp}" stroke-width="1.4" />`;

    const badge = `S${idx + 1}`;
    const role = sc.role || `探索侦察员 ${idx + 1}`;
    const shortLbl = clipLabel(sc.short_label || role, 10);
    nodes += `<g class="topo-agent-node" data-node-id="scout-${idx}" data-action="inspect-node" data-stop="1" data-agent-scope="scout" data-idx="${idx}">
      <title>${esc(badge + ' · ' + role + ' — 点击在下方主舞台查看对话与发现')}</title>
      <circle class="topo-halo" cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="${rSc + 5}" fill="${col}" fill-opacity="0" />
      <circle class="topo-circle" cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="${rSc}" fill="#131a28" stroke="${col}" stroke-width="1.9" />
      <text x="${cx.toFixed(1)}" y="${(cy + 4).toFixed(1)}" fill="#f1f5f9" font-size="11.5" font-weight="750" text-anchor="middle">${esc(badge)}</text>
      <text x="${cx.toFixed(1)}" y="${(cy + rSc + 14).toFixed(1)}" fill="#dbe5f4" font-size="10.5" font-weight="600" text-anchor="middle">${esc(shortLbl)}</text>
    </g>`;
  });

  edges += `<polygon points="${(L.briefX - 6).toFixed(1)},${(L.midY - 3.5).toFixed(1)} ${L.briefX.toFixed(1)},${L.midY.toFixed(1)} ${(L.briefX - 6).toFixed(1)},${(L.midY + 3.5).toFixed(1)}" fill="#34d399" />`;

  const bx1 = L.briefX + L.briefW + 3;
  const bx2 = (L.hasSymp ? L.midBStart : L.rightBStart) - 3;
  edges += `<line x1="${bx1.toFixed(1)}" y1="${L.midY.toFixed(1)}" x2="${bx2.toFixed(1)}" y2="${L.midY.toFixed(1)}" stroke="#34d399" stroke-width="2" stroke-opacity="0.85" />`;
  edges += `<polygon points="${(bx2 - 5).toFixed(1)},${(L.midY - 4.5).toFixed(1)} ${(bx2 + 2).toFixed(1)},${L.midY.toFixed(1)} ${(bx2 - 5).toFixed(1)},${(L.midY + 4.5).toFixed(1)}" fill="#34d399" />`;

  const orchNode = `<g class="topo-agent-node" data-node-id="scout-orchestrator" data-action="inspect-node" data-stop="1" data-agent-scope="scout-orchestrator" data-idx="0">
    <title>主控拆路 · 点击查看并行派发总览</title>
    <circle class="topo-halo" cx="${L.orchX}" cy="${L.midY.toFixed(1)}" r="${rOrch + 5}" fill="#fbbf24" fill-opacity="0" />
    <circle class="topo-circle" cx="${L.orchX}" cy="${L.midY.toFixed(1)}" r="${rOrch}" fill="#131a28" stroke="#fbbf24" stroke-width="2" />
    <text x="${L.orchX}" y="${(L.midY + 4).toFixed(1)}" fill="#fde68a" font-size="11.5" font-weight="750" text-anchor="middle">主控</text>
    <text x="${L.orchX}" y="${(L.midY + rOrch + 15).toFixed(1)}" fill="#fde68a" font-size="10.5" font-weight="650" text-anchor="middle">主控拆路</text>
  </g>`;

  const briefKey = WS.brief_relpath || '';
  const embMap = WS.embedded_files || {};
  const briefClickable = Boolean(briefKey && embMap[briefKey]);
  const briefAttrs = briefClickable
    ? `class="topo-artifact-pill clickable" data-node-id="art:${esc(briefKey)}" data-action="inspect-artifact" data-stop="1" data-key="${esc(briefKey)}"`
    : `class="topo-artifact-pill"`;
  const briefNode = `<g ${briefAttrs}>
    <title>${esc(briefClickable ? ('点击在下方阅读 ' + briefKey) : 'Pre-V0 探索收敛简报')}</title>
    <rect class="topo-pill-box" x="${L.briefX}" y="${(L.midY - briefH / 2).toFixed(1)}" width="${L.briefW}" height="${briefH}" rx="8" fill="#131a28" stroke="#34d399" stroke-width="1.6" stroke-dasharray="5 2.5" />
    <text x="${(L.briefX + L.briefW / 2).toFixed(1)}" y="${(L.midY - 2).toFixed(1)}" fill="#a7f3d0" font-size="11.5" font-weight="700" text-anchor="middle">📄 开工简报</text>
    <text x="${(L.briefX + L.briefW / 2).toFixed(1)}" y="${(L.midY + 13).toFixed(1)}" fill="#94a3b8" font-size="9.5" text-anchor="middle">${briefClickable ? '点击阅读' : '收敛简报'}</text>
  </g>`;

  const bracket = drawPhaseBracket(L.leftBStart, L.leftBEnd, L.yTop, L.yBot, '制作前多路探索', '#60a5fa', '#93c5fd', false, 'rgba(96,165,250,0.025)');
  return `<g id="master-topo-left">${bracket}<g class="topo-edges">${edges}</g><g class="topo-nodes">${orchNode}${nodes}${briefNode}</g></g>`;
}

function buildMasterMidHtml(L) {
  const symps = WS.symposiums || [];
  if (!L.hasSymp || !symps.length) return '';
  const sp = symps.find(s => s.id === ACTIVE_SYMP_ID) || symps[0];
  ACTIVE_SYMP_ID = sp.id;

  const title = `🔬 深度研究 · ${sp.id}${sp.triggered_after_round ? ' (' + sp.triggered_after_round + '后)' : ''}`;
  const bracket = drawPhaseBracket(L.midBStart, L.midBEnd, L.yTop, L.yBot, title, '#fbbf24', '#fde68a', false, 'rgba(251,191,36,0.032)');

  const pillH = 44;
  const rExp = 21;
  const experts = (sp.experts && sp.experts.length)
    ? sp.experts
    : [{ id: 'E1', name: '跨界专家', distance: '远域' }];
  const nExp = experts.length;

  const positions = [];
  if (nExp <= 4 || !L.expCol2X) {
    const startY = L.midY - ((nExp - 1) * L.rowGap) / 2;
    for (let i = 0; i < nExp; i++) positions.push([L.expCol1X, startY + i * L.rowGap, false]);
  } else {
    const leftN = Math.ceil(nExp / 2);
    const rightN = nExp - leftN;
    const startY1 = L.midY - ((leftN - 1) * L.rowGap) / 2;
    const startY2 = L.midY - (Math.max(0, rightN - 1) * L.rowGap) / 2;
    for (let i = 0; i < leftN; i++) positions.push([L.expCol1X, startY1 + i * L.rowGap, false]);
    for (let i = 0; i < rightN; i++) positions.push([L.expCol2X, startY2 + i * L.rowGap, true]);
  }

  let edges = '';
  let nodes = '';

  experts.forEach((e, idx) => {
    const [cx, cy, isCol2] = positions[idx];
    const isFar = String(e.distance || '').includes('远');
    const col = isFar ? '#c084fc' : '#60a5fa';
    const eid = e.id || ('E' + (idx + 1));
    const shortName = clipLabel(e.name || eid, 10);

    const x1 = L.dosX + L.midPillW + 2;
    const x2 = cx - rExp - 3;
    const c1x = x1 + (x2 - x1) * (isCol2 ? 0.36 : 0.44);
    const c2x = x1 + (x2 - x1) * (isCol2 ? 0.72 : 0.58);
    edges += `<path d="M ${x1.toFixed(1)} ${L.midY.toFixed(1)} C ${c1x.toFixed(1)} ${L.midY.toFixed(1)}, ${c2x.toFixed(1)} ${cy.toFixed(1)}, ${x2.toFixed(1)} ${cy.toFixed(1)}" fill="none" stroke="${col}" stroke-opacity="${isCol2 ? '0.36' : '0.52'}" stroke-width="1.5" />`;
    edges += `<polygon points="${(x2 - 4).toFixed(1)},${(cy - 2.8).toFixed(1)} ${(x2 + 2).toFixed(1)},${cy.toFixed(1)} ${(x2 - 4).toFixed(1)},${(cy + 2.8).toFixed(1)}" fill="${col}" fill-opacity="0.85" />`;

    const x3 = cx + rExp;
    const x4 = L.genesX - 4;
    const c3x = x3 + (x4 - x3) * (isCol2 ? 0.44 : 0.58);
    const c4x = x3 + (x4 - x3) * (isCol2 ? 0.62 : 0.74);
    edges += `<path d="M ${x3.toFixed(1)} ${cy.toFixed(1)} C ${c3x.toFixed(1)} ${cy.toFixed(1)}, ${c4x.toFixed(1)} ${L.midY.toFixed(1)}, ${x4.toFixed(1)} ${L.midY.toFixed(1)}" fill="none" stroke="#34d399" stroke-opacity="${isCol2 ? '0.5' : '0.38'}" stroke-width="1.45" />`;

    nodes += `<g class="topo-agent-node" data-node-id="symp:expert:${esc(eid)}" data-action="inspect-symp" data-symp-view="dialogue" data-expert-id="${esc(eid)}" data-stop="1">
      <title>${esc(eid + ' · ' + (e.name || '') + '（' + (e.distance || '跨界专家') + '）· 点击查看跨界 3 轮对话并聚焦发言')}</title>
      <circle class="topo-halo" cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="${rExp + 5}" fill="${col}" fill-opacity="0" />
      <circle class="topo-circle" cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="${rExp}" fill="#131a28" stroke="${col}" stroke-width="2" />
      <text x="${cx.toFixed(1)}" y="${(cy + 4).toFixed(1)}" fill="#f1f5f9" font-size="11.5" font-weight="750" text-anchor="middle">${esc(eid)}</text>
      <text x="${cx.toFixed(1)}" y="${(cy + rExp + 14).toFixed(1)}" fill="#dbe5f4" font-size="10.5" font-weight="600" text-anchor="middle">${esc(shortName)}</text>
    </g>`;
  });

  edges += `<polygon points="${(L.genesX - 6).toFixed(1)},${(L.midY - 3.5).toFixed(1)} ${L.genesX.toFixed(1)},${L.midY.toFixed(1)} ${(L.genesX - 6).toFixed(1)},${(L.midY + 3.5).toFixed(1)}" fill="#34d399" />`;

  // Bridge arrow from 🧬 基因图谱 into Right Bracket
  const bx1 = L.genesX + L.midPillW + 3;
  const bx2 = L.rightBStart - 3;
  edges += `<line x1="${bx1.toFixed(1)}" y1="${L.midY.toFixed(1)}" x2="${bx2.toFixed(1)}" y2="${L.midY.toFixed(1)}" stroke="#fbbf24" stroke-width="2" stroke-opacity="0.88" />`;
  edges += `<polygon points="${(bx2 - 5).toFixed(1)},${(L.midY - 4.5).toFixed(1)} ${(bx2 + 2).toFixed(1)},${L.midY.toFixed(1)} ${(bx2 - 5).toFixed(1)},${(L.midY + 4.5).toFixed(1)}" fill="#fbbf24" />`;

  const dosNode = `<g class="topo-artifact-pill clickable" data-node-id="symp:dossier" data-action="inspect-symp" data-symp-view="dossier" data-stop="1">
    <title>点击查看会前反常案卷（混淆矩阵 TP/FP/FN + A/C 等价路径）</title>
    <rect class="topo-pill-box" x="${L.dosX.toFixed(1)}" y="${(L.midY - pillH / 2).toFixed(1)}" width="${L.midPillW}" height="${pillH}" rx="8" fill="#131a28" stroke="#fbbf24" stroke-width="1.7" />
    <text x="${(L.dosX + L.midPillW / 2).toFixed(1)}" y="${(L.midY - 2).toFixed(1)}" fill="#fde68a" font-size="11.5" font-weight="700" text-anchor="middle">📄 反常案卷</text>
    <text x="${(L.dosX + L.midPillW / 2).toFixed(1)}" y="${(L.midY + 13).toFixed(1)}" fill="#94a3b8" font-size="9.5" text-anchor="middle">TP/FP/FN</text>
  </g>`;

  const genesNode = `<g class="topo-artifact-pill clickable" data-node-id="symp:genes" data-action="inspect-symp" data-symp-view="genes" data-stop="1">
    <title>点击查看原子基因图谱与 OOS 验真结果</title>
    <rect class="topo-pill-box" x="${L.genesX.toFixed(1)}" y="${(L.midY - pillH / 2).toFixed(1)}" width="${L.midPillW}" height="${pillH}" rx="8" fill="#131a28" stroke="#34d399" stroke-width="1.7" />
    <text x="${(L.genesX + L.midPillW / 2).toFixed(1)}" y="${(L.midY - 2).toFixed(1)}" fill="#a7f3d0" font-size="11.5" font-weight="700" text-anchor="middle">🧬 基因图谱</text>
    <text x="${(L.genesX + L.midPillW / 2).toFixed(1)}" y="${(L.midY + 13).toFixed(1)}" fill="#94a3b8" font-size="9.5" text-anchor="middle">基因 &amp; OOS</text>
  </g>`;

  return `${bracket}<g class="topo-edges">${edges}</g><g class="topo-nodes">${dosNode}${nodes}${genesNode}</g>`;
}

function buildMasterRightHtml(L) {
  const hasActiveDetail = Boolean(ACTIVE_ROUND && WS.details && WS.details[ACTIVE_ROUND]);
  if (!hasActiveDetail) {
    const bracket = drawPhaseBracket(L.rightBStart, L.rightBEnd, L.yTop, L.yBot, '待 V0 启动 · 制作与并发盲审', '#64748b', '#94a3b8', true, 'rgba(148,163,184,0.02)');
    const preList = WS.pre_v0_personas || [];
    const kRev = preList.length;
    const revCols = kRev >= 5 ? 2 : (kRev > 0 ? 1 : 0);
    const revZoneW = revCols === 2 ? 296 : (revCols === 1 ? 172 : 28);
    const pillW = 136, pillH = 46;
    const pillCx = L.rightBStart + Math.max(96, (L.rightBEnd - L.rightBStart - revZoneW) * 0.48);
    const pillX = pillCx - pillW / 2;

    let edges = '';
    let nodes = `<g class="topo-artifact-pill">
      <title>等待 V0 主笔产出首版成品并启动独立盲审</title>
      <rect x="${pillX.toFixed(1)}" y="${(L.midY - pillH / 2).toFixed(1)}" width="${pillW}" height="${pillH}" rx="8" fill="#131a28" stroke="#64748b" stroke-width="1.5" stroke-dasharray="5 3" />
      <text x="${pillCx.toFixed(1)}" y="${(L.midY - 2).toFixed(1)}" fill="#cbd5e1" font-size="11.5" font-weight="700" text-anchor="middle">🛠️ 待 V0 产出</text>
      <text x="${pillCx.toFixed(1)}" y="${(L.midY + 13).toFixed(1)}" fill="#64748b" font-size="9.5" text-anchor="middle">等待主笔落地</text>
    </g>`;

    if (kRev > 0) {
      const rRev = 21;
      const leftN = revCols === 2 ? Math.ceil(kRev / 2) : kRev;
      const rightN = kRev - leftN;
      const col2X = L.rightBEnd - 92;
      const col1X = revCols === 2 ? (L.rightBEnd - 216) : (L.rightBEnd - 92);
      const startY1 = L.midY - ((leftN - 1) * L.rowGap) / 2;
      const startY2 = L.midY - (Math.max(0, rightN - 1) * L.rowGap) / 2;

      preList.forEach((p, pidx) => {
        const isCol2 = (revCols === 2 && pidx >= leftN);
        const rcx = isCol2 ? col2X : col1X;
        const rcy = isCol2 ? (startY2 + (pidx - leftN) * L.rowGap) : (startY1 + pidx * L.rowGap);
        const x1 = pillX + pillW + 3;
        const x2 = rcx - rRev - 4;
        const c1x = x1 + (x2 - x1) * 0.45;
        const c2x = x1 + (x2 - x1) * 0.62;
        edges += `<path d="M ${x1.toFixed(1)} ${L.midY.toFixed(1)} C ${c1x.toFixed(1)} ${L.midY.toFixed(1)}, ${c2x.toFixed(1)} ${rcy.toFixed(1)}, ${x2.toFixed(1)} ${rcy.toFixed(1)}" fill="none" stroke="#64748b" stroke-opacity="0.45" stroke-width="1.4" stroke-dasharray="4 3" />`;
        const shortName = clipLabel(p.name || p.id, 10);
        nodes += `<g class="topo-agent-node" data-node-id="pre-reviewer-${pidx}" data-action="inspect-node" data-stop="1" data-agent-scope="pre-reviewer" data-idx="${pidx}">
          <title>${esc((p.id || ('P' + (pidx + 1))) + ' · ' + (p.name || '') + '（待评测）· 点击查看痛点设定')}</title>
          <circle class="topo-halo" cx="${rcx.toFixed(1)}" cy="${rcy.toFixed(1)}" r="${rRev + 5}" fill="#94a3b8" fill-opacity="0" />
          <circle class="topo-circle" cx="${rcx.toFixed(1)}" cy="${rcy.toFixed(1)}" r="${rRev}" fill="#131a28" stroke="#64748b" stroke-width="1.6" stroke-dasharray="4 3" />
          <text x="${rcx.toFixed(1)}" y="${(rcy - 4).toFixed(1)}" fill="#94a3b8" font-size="9" font-weight="650" text-anchor="middle">${esc(p.id || ('P' + (pidx + 1)))}</text>
          <text x="${rcx.toFixed(1)}" y="${(rcy + 10).toFixed(1)}" fill="#64748b" font-size="10" font-weight="650" text-anchor="middle">待评测</text>
          <text x="${rcx.toFixed(1)}" y="${(rcy + rRev + 15).toFixed(1)}" fill="#94a3b8" font-size="10.5" font-weight="600" text-anchor="middle">${esc(shortName)}</text>
        </g>`;
      });
    }
    return `${bracket}<g class="topo-edges">${edges}</g><g class="topo-nodes">${nodes}</g>`;
  }

  const isBest = ACTIVE_ROUND === WS.best_checkpoint;
  const bTitle = `${ACTIVE_ROUND}${isBest ? ' ★ 最佳' : ''} · 制作与并发盲审`;
  const bStroke = isBest ? '#c084fc' : '#60a5fa';
  const bTitleCol = isBest ? '#e9d5ff' : '#93c5fd';
  const bBg = isBest ? 'rgba(192,132,252,0.032)' : 'rgba(96,165,250,0.028)';
  const bracket = drawPhaseBracket(L.rightBStart, L.rightBEnd, L.yTop, L.yBot, bTitle, bStroke, bTitleCol, false, bBg);

  const { chainItems, personas } = _roundChainSpec(ACTIVE_ROUND);
  const kRev = personas.length;
  const revCols = kRev >= 5 ? 2 : (kRev > 0 ? 1 : 0);
  const revZoneW = revCols === 2 ? 296 : (revCols === 1 ? 172 : 28);

  const rAg = 22;
  const pillW = 96, pillH = 38;
  const finalW = 110, finalH = 44;
  const itemHalfW = it => it.type === 'agent' ? rAg : (it.type === 'final-pill' ? finalW / 2 : pillW / 2);

  const chainLeft = L.rightBStart + 46;
  const chainRight = L.rightBEnd - revZoneW - 18;
  const nChain = chainItems.length;
  const chainXs = [];
  if (nChain === 1) {
    chainXs.push((chainLeft + chainRight) / 2);
  } else {
    const rawSpan = Math.max(100, chainRight - chainLeft);
    const pad = (nChain === 2 && rawSpan > 260) ? Math.min(120, (rawSpan - 220) * 0.45) : 0;
    const span = Math.max(100, rawSpan - pad * 2);
    for (let i = 0; i < nChain; i++) {
      chainXs.push(chainLeft + pad + (span * i) / (nChain - 1));
    }
  }

  let edgesOut = '';
  let nodesOut = '';

  for (let i = 0; i < nChain - 1; i++) {
    const x1 = chainXs[i] + itemHalfW(chainItems[i]) + 3;
    const x2 = chainXs[i + 1] - itemHalfW(chainItems[i + 1]) - 5;
    if (x2 > x1 + 4) {
      edgesOut += `<line x1="${x1.toFixed(1)}" y1="${L.midY.toFixed(1)}" x2="${x2.toFixed(1)}" y2="${L.midY.toFixed(1)}" stroke="rgba(148,163,184,0.55)" stroke-width="1.6" />`;
      edgesOut += `<polygon points="${(x2 - 2).toFixed(1)},${(L.midY - 3.8).toFixed(1)} ${(x2 + 4).toFixed(1)},${L.midY.toFixed(1)} ${(x2 - 2).toFixed(1)},${(L.midY + 3.8).toFixed(1)}" fill="#60a5fa" />`;
    }
  }

  chainItems.forEach((it, i) => {
    const cx = chainXs[i];
    if (it.type === 'agent') {
      const ag = it.ag;
      const col = agentRoleColor(ag.stage, ag.role);
      const badge = agentCircleBadge(ag, it.idx);
      const lbl = clipLabel(ag.short_label || ag.role || ag.id, 10);
      const mTxt = clipLabel(ag.model || '', 12);
      nodesOut += `<g class="topo-agent-node" data-node-id="prod-${it.idx}" data-action="inspect-node" data-stop="1" data-agent-scope="prod" data-idx="${it.idx}">
        <title>${esc((ag.role || ag.id) + (ag.model ? ' [' + ag.model + ']' : '') + ' · 点击在下方查看对话现场')}</title>
        <circle class="topo-halo" cx="${cx.toFixed(1)}" cy="${L.midY.toFixed(1)}" r="${rAg + 5}" fill="${col}" fill-opacity="0" />
        <circle class="topo-circle" cx="${cx.toFixed(1)}" cy="${L.midY.toFixed(1)}" r="${rAg}" fill="#131a28" stroke="${col}" stroke-width="2" />
        <text x="${cx.toFixed(1)}" y="${(L.midY + 4).toFixed(1)}" fill="#f1f5f9" font-size="11.5" font-weight="750" text-anchor="middle">${esc(badge)}</text>
        <text x="${cx.toFixed(1)}" y="${(L.midY + rAg + 15).toFixed(1)}" fill="#e2e8f0" font-size="11" font-weight="600" text-anchor="middle">${esc(lbl)}</text>
        ${mTxt ? `<text x="${cx.toFixed(1)}" y="${(L.midY + rAg + 28).toFixed(1)}" fill="#8b96a9" font-size="9" text-anchor="middle">${esc(mTxt)}</text>` : ''}
      </g>`;
    } else if (it.type === 'pill') {
      const attrs = it.key
        ? `class="topo-artifact-pill clickable" data-node-id="art:${esc(it.key)}" data-action="inspect-artifact" data-stop="1" data-key="${esc(it.key)}"`
        : `class="topo-artifact-pill"`;
      nodesOut += `<g ${attrs}>
        <title>${esc(it.key ? ('点击在下方阅读产物：' + it.full) : ('交接产物：' + it.full))}</title>
        <rect class="topo-pill-box" x="${(cx - pillW / 2).toFixed(1)}" y="${(L.midY - pillH / 2).toFixed(1)}" width="${pillW}" height="${pillH}" rx="8" fill="#131a28" stroke="${it.key ? '#60a5fa' : '#475569'}" stroke-width="1.4" stroke-dasharray="4 2.5" />
        <text x="${cx.toFixed(1)}" y="${(L.midY + 4).toFixed(1)}" fill="${it.key ? '#bfdbfe' : '#cbd5e1'}" font-size="10" font-weight="650" text-anchor="middle">📄 ${esc(it.label)}</text>
      </g>`;
    } else {
      const attrs = it.key
        ? `class="topo-artifact-pill clickable" data-node-id="art:${esc(it.key)}" data-action="inspect-artifact" data-stop="1" data-key="${esc(it.key)}"`
        : `class="topo-artifact-pill"`;
      nodesOut += `<g ${attrs}>
        <title>${esc(it.key ? ('点击在下方阅读本轮成品：' + it.full) : it.full)}</title>
        <rect class="topo-pill-box" x="${(cx - finalW / 2).toFixed(1)}" y="${(L.midY - finalH / 2).toFixed(1)}" width="${finalW}" height="${finalH}" rx="8" fill="#131a28" stroke="#34d399" stroke-width="1.8" />
        <text x="${cx.toFixed(1)}" y="${(L.midY - 2).toFixed(1)}" fill="#a7f3d0" font-size="11" font-weight="750" text-anchor="middle">📄 ${esc(it.label)}</text>
        <text x="${cx.toFixed(1)}" y="${(L.midY + 13).toFixed(1)}" fill="#94a3b8" font-size="9" text-anchor="middle">${esc(it.sub)}</text>
      </g>`;
    }
  });

  if (kRev > 0) {
    const finalRightX = chainXs[nChain - 1] + finalW / 2;
    const rRev = 21;
    const leftN = revCols === 2 ? Math.ceil(kRev / 2) : kRev;
    const rightN = kRev - leftN;
    // Generous right padding: 92px from right bracket wall (>=86px)
    const col2X = L.rightBEnd - 92;
    const col1X = revCols === 2 ? (L.rightBEnd - 216) : (L.rightBEnd - 92);
    const startY1 = L.midY - ((leftN - 1) * L.rowGap) / 2;
    const startY2 = L.midY - (Math.max(0, rightN - 1) * L.rowGap) / 2;
    const stateColor = st => st === 'accept' ? '#34d399' : (st === 'reject' ? '#f87171' : '#fbbf24');

    personas.forEach((p, pidx) => {
      const isCol2 = (revCols === 2 && pidx >= leftN);
      const rcx = isCol2 ? col2X : col1X;
      const rcy = isCol2 ? (startY2 + (pidx - leftN) * L.rowGap) : (startY1 + pidx * L.rowGap);
      const col = stateColor(p.final_state);

      const x1 = finalRightX + 2;
      const x2 = rcx - rRev - 4;
      const c1x = x1 + (x2 - x1) * 0.45;
      const c2x = x1 + (x2 - x1) * 0.62;
      edgesOut += `<path d="M ${x1.toFixed(1)} ${L.midY.toFixed(1)} C ${c1x.toFixed(1)} ${L.midY.toFixed(1)}, ${c2x.toFixed(1)} ${rcy.toFixed(1)}, ${x2.toFixed(1)} ${rcy.toFixed(1)}" fill="none" stroke="${col}" stroke-opacity="${isCol2 ? '0.35' : '0.48'}" stroke-width="1.5" />`;
      edgesOut += `<polygon points="${(x2 - 4).toFixed(1)},${(rcy - 2.8).toFixed(1)} ${(x2 + 2).toFixed(1)},${rcy.toFixed(1)} ${(x2 - 4).toFixed(1)},${(rcy + 2.8).toFixed(1)}" fill="${col}" fill-opacity="0.85" />`;

      const shortName = clipLabel(p.name || p.id, 10);
      const shortPid = ((String(p.id || '').match(/^(P\d+)/i) || [])[1] || ('P' + (pidx + 1))).toUpperCase();
      const scoreStr = fmtNum(p.ssr_score, 1);
      nodesOut += `<g class="topo-agent-node" data-node-id="reviewer-${pidx}" data-action="inspect-node" data-stop="1" data-agent-scope="reviewer" data-idx="${pidx}">
        <title>${esc((p.id || ('P' + (pidx + 1))) + ' · ' + (p.name || '') + ' (' + scoreStr + '分) · 点击在下方聚焦盲审详情')}</title>
        <circle class="topo-halo" cx="${rcx.toFixed(1)}" cy="${rcy.toFixed(1)}" r="${rRev + 5}" fill="${col}" fill-opacity="0" />
        <circle class="topo-circle" cx="${rcx.toFixed(1)}" cy="${rcy.toFixed(1)}" r="${rRev}" fill="#131a28" stroke="${col}" stroke-width="2" />
        <text x="${rcx.toFixed(1)}" y="${(rcy - 4).toFixed(1)}" fill="#94a3b8" font-size="9" font-weight="650" text-anchor="middle">${esc(shortPid)}</text>
        <text x="${rcx.toFixed(1)}" y="${(rcy + 10).toFixed(1)}" fill="${col}" font-size="12" font-weight="750" text-anchor="middle">${esc(scoreStr)}</text>
        <text x="${rcx.toFixed(1)}" y="${(rcy + rRev + 14).toFixed(1)}" fill="#dbe5f4" font-size="10.5" font-weight="600" text-anchor="middle">${esc(shortName)}</text>
      </g>`;
    });
  }

  return `${bracket}<g class="topo-edges">${edgesOut}</g><g class="topo-nodes">${nodesOut}</g>`;
}

function renderMasterTopology(rightOnly = false) {
  const svg = document.getElementById('master-topo-svg');
  if (!svg) return;
  if (!MASTER_TOPO_LAYOUT) MASTER_TOPO_LAYOUT = computeMasterTopoLayout();
  const L = MASTER_TOPO_LAYOUT;
  svg.setAttribute('viewBox', `0 0 ${L.W} ${L.H}`);
  svg.style.maxHeight = `${Math.min(540, L.H + 16)}px`;

  if (L.hasScouts && !MASTER_LEFT_HTML) {
    MASTER_LEFT_HTML = buildMasterLeftHtml(L);
  }
  const rightInner = buildMasterRightHtml(L);
  const existingRight = rightOnly && typeof svg.querySelector === 'function' ? svg.querySelector('#master-topo-right') : null;
  if (existingRight) {
    existingRight.innerHTML = rightInner;
  } else {
    const midBlock = L.hasSymp ? `<g id="master-topo-mid">${buildMasterMidHtml(L)}</g>` : '';
    svg.innerHTML = `${MASTER_LEFT_HTML}${midBlock}<g id="master-topo-right">${rightInner}</g>`;
  }
  syncSelectedSvgNode();
}

function renderDualCurveAndMatrix(cands, activeIdx) {
  const cand = cands[activeIdx] || cands[0];
  const svg = document.getElementById('ret-svg');
  const legend = document.getElementById('ret-legend');
  const mat = document.getElementById('persona-matrix');
  if (!cand || !svg || !mat) return;

  const bestSegCand = cands.reduce((a, b) => ((b.segment_labels?.length || 0) > (a.segment_labels?.length || 0) ? b : a), cand);
  const maxN = Math.max(1, (cand.accept_curve || []).length, (cand.retention_curve || []).length, (bestSegCand.segment_labels || []).length);
  const labels = (cand.segment_labels?.length ? cand.segment_labels : (bestSegCand.segment_labels?.length ? bestSegCand.segment_labels : Array.from({ length: maxN }, (_, i) => `S${i + 1}`)));
  const codes = (cand.segment_codes?.length ? cand.segment_codes : (bestSegCand.segment_codes?.length ? bestSegCand.segment_codes : Array.from({ length: maxN }, (_, i) => `S${i + 1}`)));
  const tooltips = (cand.segment_tooltips?.length ? cand.segment_tooltips : (bestSegCand.segment_tooltips?.length ? bestSegCand.segment_tooltips : labels));

  const W = 920, H = 266, padL = 62, padR = 62, padT = 32, padB = 46;
  const plotW = W - padL - padR, plotH = H - padT - padB;
  const xs = maxN === 1 ? [padL + plotW / 2] : Array.from({ length: maxN }, (_, i) => padL + (plotW * i) / (maxN - 1));
  const yPct = v => padT + plotH * (1 - Math.max(0, Math.min(100, v)) / 100);

  let out = '';
  for (const pct of [0, 25, 50, 75, 100]) {
    const y = yPct(pct);
    out += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="rgba(255,255,255,0.07)" stroke-dasharray="${pct === 0 ? '' : '4 4'}" />`;
    out += `<text x="${padL - 10}" y="${y + 4}" fill="#8b96a9" font-size="11" text-anchor="end">${pct}%</text>`;
  }
  for (let i = 0; i < maxN; i++) {
    const lbl = labels[i] || ('S' + (i + 1));
    const tip = tooltips[i] || lbl;
    const parts = String(lbl).split(' · ');
    if (parts.length >= 2) {
      const codePart = parts[0];
      const titlePart = parts.slice(1).join(' · ');
      out += `<text x="${xs[i]}" y="${H - 25}" fill="#cbd5e1" font-size="11.5" font-weight="650" text-anchor="middle"><title>${esc(tip)}</title><tspan x="${xs[i]}" dy="0">${esc(codePart)}</tspan><tspan x="${xs[i]}" dy="14" fill="#8b96a9" font-size="10.5" font-weight="500">${esc(titlePart)}</tspan></text>`;
    } else {
      out += `<text x="${xs[i]}" y="${H - 14}" fill="#8b96a9" font-size="11.5" text-anchor="middle"><title>${esc(tip)}</title>${esc(lbl)}</text>`;
    }
  }

  const accCurve = cand.accept_curve || [];
  const retCurve = cand.retention_curve || [];
  const fricCounts = cand.friction_counts || [];
  const rejCounts = cand.reject_counts || [];

  if (retCurve.length > 1) {
    const pts = retCurve.map((v, i) => `${xs[i]},${yPct(v)}`).join(' ');
    out += `<polyline fill="none" stroke="#60a5fa" stroke-width="2.2" stroke-dasharray="6 4" points="${pts}" />`;
  }
  retCurve.forEach((v, i) => {
    const fr = fricCounts[i] || 0;
    const rj = rejCounts[i] || 0;
    const tip = `${labels[i] || ('S' + (i + 1))}：顺畅认可 ${accCurve[i] ?? v}% / 未放弃留存 ${v}%` + (fr > 0 ? `（遇阻 ${fr} 人）` : '') + (rj > 0 ? `（放弃 ${rj} 人）` : '');
    out += `<circle cx="${xs[i]}" cy="${yPct(v)}" r="4" fill="#60a5fa"><title>${esc(tip)}</title></circle>`;
  });

  if (accCurve.length > 1) {
    const pts = accCurve.map((v, i) => `${xs[i]},${yPct(v)}`).join(' ');
    out += `<polyline fill="none" stroke="#34d399" stroke-width="2.8" points="${pts}" />`;
  }
  accCurve.forEach((v, i) => {
    const fr = fricCounts[i] || 0;
    const tip = `${labels[i] || ('S' + (i + 1))}：顺畅认可 ${v}% / 未放弃留存 ${retCurve[i] ?? v}%` + (fr > 0 ? `（遇阻 ${fr} 人）` : '');
    out += `<circle cx="${xs[i]}" cy="${yPct(v)}" r="4.6" fill="#34d399"><title>${esc(tip)}</title></circle>`;
    if (fr > 0) {
      const calloutY = Math.max(18, yPct(v) - 11);
      out += `<text x="${xs[i]}" y="${calloutY}" fill="#fbbf24" font-size="10.5" font-weight="650" text-anchor="middle">遇阻 ${fr} 人</text>`;
    }
  });

  svg.innerHTML = out;
  const totalFricSegs = fricCounts.reduce((a, b) => a + b, 0);
  if (legend) {
    legend.innerHTML = `
      <div class="legend-item"><span class="leg-line" style="border-color:#34d399"></span><span>分段顺畅认可率（仅认可）</span></div>
      <div class="legend-item"><span class="leg-line dashed" style="border-color:#60a5fa"></span><span>未放弃留存率（认可 + 遇阻）</span></div>
      ${totalFricSegs > 0 ? `<div class="legend-item"><span class="yellow">● 发现 ${totalFricSegs} 人次分段遇阻（已在曲线标注）</span></div>` : `<div class="legend-item"><span class="green">● 全分段零遇阻</span></div>`}
      <div class="legend-item"><span class="tip" data-tip="分段遇阻表示局部有小摩擦但未否决；熔断红线（硬伤/编造/矛盾）才是一票否决项">遇阻 ≠ 熔断红线</span></div>
      <div class="legend-item" style="margin-left:auto"><span class="tag tag-keep">终态认可率 ${fmtNum(cand.accept_pct, 1)}%</span></div>
    `;
  }

  if (!cand.personas || !cand.personas.length) {
    mat.innerHTML = '<div class="muted">暂无盲审角色数据</div>';
    return;
  }
  const actMap = { accept: ['🟢 认可', 'hm-accept'], friction: ['🟡 遇阻', 'hm-friction'], reject: ['🔴 放弃', 'hm-reject'] };
  const finalTagMap = { accept: ['🟢 认可', 'tag-keep'], friction: ['🟡 遇阻', 'tag-warn'], reject: ['🔴 放弃', 'tag-discard'] };

  const imgs = (WS.details && WS.details[ACTIVE_ROUND] && WS.details[ACTIVE_ROUND].evidence_images) || [];
  const segImgMap = {};
  imgs.forEach((img, idx) => {
    const sid = String(img.segment_id || '').toUpperCase().trim();
    if (!sid) return;
    if (!segImgMap[sid]) segImgMap[sid] = { count: 0, firstIdx: idx };
    segImgMap[sid].count += 1;
  });

  const segOverviewItems = labels.map((lbl, i) => {
    const segCode = String(codes[i] || ('S' + (i + 1))).toUpperCase();
    const tip = tooltips[i] || lbl;
    const evInfo = segImgMap[segCode];
    const evPill = evInfo
      ? `<button type="button" class="seg-ev-pill" data-action="open-lightbox" data-idx="${evInfo.firstIdx}" title="查看 ${esc(segCode)} 关联的 ${evInfo.count} 张现场截图">📸 现场 (${evInfo.count})</button>`
      : '';
    return `<div class="seg-ov-item" title="${esc(tip)}"><span class="seg-ov-lbl">${esc(lbl)}</span>${evPill}</div>`;
  }).join('');
  const hasLinkedSegImgs = codes.some((c, i) => Boolean(segImgMap[String(c || ('S' + (i + 1))).toUpperCase()]));
  const segOverviewStrip = (labels.length && hasLinkedSegImgs)
    ? `<div class="seg-overview-strip"><span class="seg-ov-title">分段图例与现场：</span>${segOverviewItems}</div>`
    : '';

  mat.innerHTML = segOverviewStrip + cand.personas.map(p => {
    const sc = Number(p.ssr_score ?? 0);
    const scCls = sc >= 3.8 ? 'green' : (sc >= 3.2 ? 'yellow' : 'red');
    const [fLbl, fCls] = finalTagMap[p.final_state] || ['🟡 遇阻', 'tag-warn'];
    const pmf = p.ssr_pmf || [0, 0, 0, 0, 0];
    const bars = pmf.map((prob, idx) => {
      const pct = Math.round(prob * 100);
      const col = idx >= 3 ? 'var(--green)' : (idx === 2 ? 'var(--yellow)' : 'var(--red)');
      return `<div class="ssr-col" title="L${idx + 1}: ${pct}%"><div class="ssr-bar" style="height:${Math.max(3, Math.round(prob * 26))}px;background:${col}"></div><div class="ssr-lbl">L${idx + 1}</div></div>`;
    }).join('');

    const segs = p.segments || [];
    const segCols = Math.max(1, segs.length);
    const segCells = segs.map((seg, si) => {
      const [sLbl, sCls] = actMap[seg.state] || ['🟡 遇阻', 'hm-friction'];
      const segLbl = labels[si] || seg.id;
      const segTip = tooltips[si] || segLbl;
      const segCode = String(codes[si] || seg.id || '').toUpperCase();
      const evInfo = segImgMap[segCode];
      const evBtn = evInfo
        ? `<button type="button" class="hm-ev-btn" data-action="open-lightbox" data-idx="${evInfo.firstIdx}" data-stop="1" title="查看 ${esc(segCode)} 现场截图">📸 现场</button>`
        : '';
      const reactTxt = String(seg.reaction || '');
      const shouldClamp = (seg.state === 'accept' && reactTxt.length > 85);
      const toggleBtn = shouldClamp
        ? `<button type="button" class="inline-toggle" data-action="toggle-hm">展开 ▾</button>` : '';
      return `<div class="hm-cell ${sCls}">
        <div class="hm-head-row" title="${esc(segTip)}"><span class="hm-seg-lbl">${esc(segLbl)}</span><span class="hm-head-right">${evBtn}<span>${sLbl}</span></span></div>
        <div class="hm-react ${shouldClamp ? 'clamped' : ''}" data-prose="1">${esc(reactTxt)}</div>
        ${toggleBtn}
      </div>`;
    }).join('');

    return `<div class="pm-card">
      <div class="pm-main">
        <div class="pm-rail">
          <div>
            <div class="pm-name">${esc(p.name)}</div>
            <div class="pm-tag">${esc(p.tag || p.id)}</div>
            <div class="pm-badges">
              <span class="tag ${fCls}">${fLbl}</span>
              <span class="p-score ${scCls} tip" data-tip="综合体验分（SSR L1–L5）">体验分 ${fmtNum(sc, 2)}</span>
            </div>
          </div>
          <div>
            <div style="font-size:10.5px;color:var(--muted)">L1–L5 语义分布（悬停看占比）</div>
            <div class="ssr-bars">${bars}</div>
          </div>
        </div>
        <div class="pm-segs" style="grid-template-columns:repeat(${segCols}, minmax(160px, 1fr))">
          ${segCells}
        </div>
      </div>
      <div class="pm-critique" data-prose="1"><strong style="color:var(--muted);font-weight:600">核心总评：</strong>“${esc(p.summary_critique)}”</div>
    </div>`;
  }).join('');
}

function agentRoleColor(stage, role) {
  const text = `${stage || ''} ${role || ''}`;
  if (/调度|主控|路由|orchestrat/i.test(text)) return '#fbbf24';
  if (/盲审|评审|验收|终审|review|eval/i.test(text)) return '#34d399';
  if (/探索|侦察|硬检|校验|自检|浏览器|采图|工具|门禁|gate|verify|browser|scout/i.test(text)) return '#60a5fa';
  return '#c084fc';
}

function agentCircleBadge(ag, idx) {
  const text = `${ag.stage || ''} ${ag.role || ''}`;
  if (/主控|调度/i.test(text)) return '主控';
  if (/PM/i.test(text)) return 'PM';
  if (/翻译|记账/i.test(text)) return '翻译官';
  if (/探索|侦察/i.test(text)) return '探索';
  if (/主笔|落地|制作|迭代|收口/i.test(text)) return '主笔';
  if (/硬检|校验|自检|门禁/i.test(text)) return '硬检';
  if (/采图|浏览器/i.test(text)) return '采图';
  if (/盲审|评审|终审/i.test(text)) return '盲审';
  return ag.id || ('A' + (idx + 1));
}

function clipLabel(s, maxC = 10) {
  const t = String(s || '').trim();
  return t.length > maxC ? t.slice(0, Math.max(1, maxC - 1)) + '…' : t;
}

function shortArtifactName(raw) {
  const s = String(raw || '').trim();
  if (!s) return '';
  const parts = s.split('/');
  return clipLabel(parts[parts.length - 1], 16);
}

let HAS_INIT_ROUND = false;

function selectRound(rname) {
  const d = (WS.details || {})[rname];
  if (!d) return;
  ACTIVE_ROUND = rname;
  renderMasterRoundSwitcher();
  document.querySelectorAll('#ledger-tbl tr[data-round]').forEach(tr => {
    tr.classList.toggle('active-row', tr.dataset.round === rname);
  });

  // Always return stage to the new round's overview cleanly
  returnToStageOverview();
  if (HAS_INIT_ROUND) flashStage();
  HAS_INIT_ROUND = true;

  const roundPill = `<span class="tag tag-exp" style="margin-left:8px;vertical-align:middle">${esc(rname)}</span>`;
  const heading = document.getElementById('detail-heading');
  if (heading) heading.innerHTML = `📊 候选总览 ${roundPill}`;
  const matHeading = document.getElementById('matrix-heading');
  if (matHeading) matHeading.innerHTML = `📈 逐段体验与角色盲审矩阵 ${roundPill}`;
  const tierHeading = document.getElementById('tier-heading');
  if (tierHeading) tierHeading.innerHTML = `🎯 归因与下轮动作 ${roundPill}`;

  const cands = d.candidates || [];
  const groupLabel = { exp: '实验版', real: '真实标杆', benchmark: '真实标杆', ours: '旧基线', baseline: '旧基线' };
  let tblHtml = '<thead><tr><th>候选对象</th><th><span class="tip" data-tip="SSR（语义锚点评分，1~5分）：先自由吐槽再映射到 L1 不可用 ~ L5 行业顶级标杆">综合体验分</span></th><th>最终认可率</th><th>方向校验</th><th>硬伤/编造/前后矛盾</th><th>角色数</th><th>绝对准入</th></tr></thead><tbody>';
  for (const c of cands) {
    const scCls = c.ssr_mean >= 3.8 ? 'green' : (c.ssr_mean >= 3.2 ? 'yellow' : 'red');
    const hf = (c.hard_constraint_failures?.length || 0) + (c.hallucinations?.length || 0) + (c.continuity_slips?.length || 0);
    const passOk = c.verdict === 'PASS' && hf === 0;
    tblHtml += `<tr>
      <td><span class="tag tag-${esc(c.group)}">${esc(groupLabel[c.group] || c.group)}</span> <strong>${esc(c.label)}</strong></td>
      <td><strong class="${scCls}">${fmtNum(c.ssr_mean, 2)}</strong> / 5</td>
      <td>${fmtNum(c.accept_pct, 1)}%</td>
      <td>${translateFraming(c.framing_check)}</td>
      <td class="${hf === 0 ? 'green' : 'red'}">${hf} 项</td>
      <td>${(c.personas || []).length}</td>
      <td><strong class="${passOk ? 'green' : 'red'}">${passOk ? '达标 (PASS)' : '未达标 (' + esc(c.verdict) + ')'}</strong></td>
    </tr>`;
  }
  tblHtml += '</tbody>';
  const sumTbl = document.getElementById('summary-table');
  if (sumTbl) sumTbl.innerHTML = tblHtml;

  renderMasterTopology(true);

  const uTabs = document.getElementById('unified-cand-tabs');
  if (uTabs) {
    if (cands.length <= 1) {
      uTabs.innerHTML = '';
      if (cands[0]) renderDualCurveAndMatrix(cands, 0);
    } else {
      uTabs.innerHTML = cands.map((c, idx) =>
        `<button type="button" class="tab ${idx === 0 ? 'active' : ''}" data-cidx="${idx}">${esc(c.label)}</button>`
      ).join('');
      uTabs.querySelectorAll('.tab').forEach(btn => {
        btn.addEventListener('click', () => {
          uTabs.querySelectorAll('.tab').forEach(b => b.classList.remove('active'));
          btn.classList.add('active');
          renderDualCurveAndMatrix(cands, Number(btn.dataset.cidx));
        });
      });
      renderDualCurveAndMatrix(cands, 0);
    }
  }

  const evSec = document.getElementById('evidence-section');
  const evGal = document.getElementById('evidence-gallery');
  const evHeading = document.getElementById('evidence-heading');
  const imgs = d.evidence_images || [];
  if (evHeading) {
    evHeading.innerHTML = `📸 Subagent 工作现场与视觉证据 <span class="tag tag-exp" style="margin-left:8px;vertical-align:middle">联动当前轮 · ${esc(rname)} (${imgs.length} 张)</span>`;
  }
  if (evSec && evGal) {
    if (imgs.length) {
      evSec.style.display = 'block';
      const roleMap = { current: ['当前版', 'tag-exp'], benchmark: ['主标杆', 'tag-keep'], evidence: ['工作证据', 'tag-warn'] };
      evGal.innerHTML = imgs.map((img, idx) => {
        const [rLbl, rCls] = roleMap[img.role] || ['证据', 'tag-exp'];
        const src = img.data_uri || safeHref(img.path);
        const segPill = img.segment_id ? `<span class="tag tag-purple">关联 ${esc(img.segment_id)}</span>` : '';
        return `<div class="ev-card" data-action="open-lightbox" data-idx="${idx}">
          <img class="ev-thumb" src="${esc(src)}" alt="${esc(img.caption)}" />
          <div class="ev-meta">
            <span class="ev-caption" data-prose="1">${esc(img.caption)}</span>
            <span class="ev-tags">${segPill}<span class="tag ${rCls}">${rLbl}</span></span>
          </div>
        </div>`;
      }).join('');
    } else {
      evSec.style.display = 'none';
      evGal.innerHTML = '';
    }
  }

  const arenaSec = document.getElementById('arena-section');
  const arenaGrid = document.getElementById('arena-grid');
  if (arenaSec && arenaGrid) {
    if (d.arena && d.arena.length) {
      arenaSec.style.display = 'block';
      arenaGrid.innerHTML = d.arena.map(m => {
        const winCls = m.winner_group === 'real' || m.winner_group === 'benchmark' ? 'tag-real' : (m.winner_group === 'ours' || m.winner_group === 'baseline' ? 'tag-ours' : 'tag-exp');
        const dims = Object.entries(m.dimensions || {}).map(([k, v]) =>
          `<div class="arena-dim"><div style="color:var(--muted)" data-prose="1">${esc(k)}</div><div style="font-weight:600;margin-top:2px" data-prose="1">${esc(v)}</div></div>`
        ).join('');
        return `<div class="arena-card">
          <div class="arena-vs">
            <div><strong style="font-size:14px" data-prose="1">${esc(m.label_left)}</strong> <span class="muted">vs</span> <strong style="font-size:14px" data-prose="1">${esc(m.label_right)}</strong></div>
            <span class="arena-winner ${winCls}" data-prose="1">胜出：${esc(m.winner_label)}</span>
          </div>
          <div style="font-size:13px;color:#dbe5f4;margin-bottom:8px" data-prose="1">${esc(m.verdict_summary)}</div>
          ${dims ? `<div class="arena-dims">${dims}</div>` : ''}
          ${m.turing_note ? `<div class="turing-box"><strong>🔍 图灵/去 AI 味辨识：</strong><span data-prose="1">${esc(m.turing_note)}</span></div>` : ''}
        </div>`;
      }).join('');
    } else {
      arenaSec.style.display = 'none';
    }
  }

  const t = d.takeaways || { P0: [], P1: [], P2: [], titles: ['P0', 'P1', 'P2'] };
  const titles = t.titles || ['P0 · 必改硬伤', 'P1 · 核心优化项', 'P2 · 探索与标杆笔记'];
  const colors = ['var(--red)', 'var(--yellow)', 'var(--accent)'];
  const tierGrid = document.getElementById('tier-grid');
  if (tierGrid) {
    const isPlaceholder = arr => !arr || !arr.length || arr.every(x => /^(无|暂无|本轮无硬约束|本轮无|无待修)/.test(String(x || '').trim()));
    const c0 = cands[0];
    const c0Hf = c0 ? ((c0.hard_constraint_failures?.length || 0) + (c0.hallucinations?.length || 0) + (c0.continuity_slips?.length || 0)) : 0;
    const cardsHtml = ['P0', 'P1', 'P2'].map((k, idx) => {
      const items = (t[k] || []).map(x => `<li data-prose="1">${esc(x)}</li>`).join('') || '<li class="muted">无</li>';
      return `<div class="tier-card"><h3 style="color:${colors[idx]}">${esc(titles[idx] || k)}</h3><ul>${items}</ul></div>`;
    }).join('');
    if (c0 && c0.verdict === 'PASS' && c0Hf === 0 && isPlaceholder(t.P0) && isPlaceholder(t.P1)) {
      tierGrid.innerHTML = `<details class="pass-takeaways"><summary>✅ 本轮零硬伤且无待修核心项 · 点击展开记录</summary><div class="tier-grid" style="margin-top:12px">${cardsHtml}</div></details>`;
    } else {
      tierGrid.innerHTML = cardsHtml;
    }
  }
}

// --- C. Unified Symposium & Gene Atlas Inspector (Docked in #topo-stage) ---
let ACTIVE_SYMP_ID = (WS.symposiums && WS.symposiums.length) ? WS.symposiums[0].id : '';
let ACTIVE_SYMP_VIEW = 'dialogue';

function selectSymposium(sid) {
  const list = WS.symposiums || [];
  const found = list.find(x => x.id === sid);
  if (!found) return;
  ACTIVE_SYMP_ID = found.id;
  FOCUS_EXPERT_ID = '';
  renderMasterRoundSwitcher();
  renderMasterTopology(false);
  if (STAGE_MODE === 'symposium') {
    inspectSymposiumView(ACTIVE_SYMP_VIEW, '');
  }
}

function _renderSympDossierHtml(sp) {
  const cm = sp.confusion_summary || {};
  const dos = sp.dossier || {};
  const tot = Math.max(1, (cm.tp || 0) + (cm.fp || 0) + (cm.fn || 0) + (cm.tn || 0));
  let h = `<div style="font-size:12px;color:var(--muted)">${esc(cm.dataset_note || '')} · Precision <strong>${fmtNum(cm.precision, 1)}%</strong> · Recall <strong>${fmtNum(cm.recall, 1)}%</strong> · F1 <strong>${fmtNum(cm.f1, 1)}%</strong></div>`;
  h += `<div class="cm-strip">
    <div style="width:${((cm.tp || 0) / tot * 100).toFixed(1)}%;background:var(--green)"></div>
    <div style="width:${((cm.fp || 0) / tot * 100).toFixed(1)}%;background:var(--red)"></div>
    <div style="width:${((cm.fn || 0) / tot * 100).toFixed(1)}%;background:var(--yellow)"></div>
    <div style="width:${((cm.tn || 0) / tot * 100).toFixed(1)}%;background:var(--accent);opacity:0.5"></div>
  </div>
  <div class="cm-metrics">
    <div class="cm-stat"><b class="green">${cm.tp ?? 0}</b> <span>TP 正确命中</span></div>
    <div class="cm-stat"><b class="red">${cm.fp ?? 0}</b> <span>FP 条件满却未发生</span></div>
    <div class="cm-stat"><b class="yellow">${cm.fn ?? 0}</b> <span>FN 条件未满却发生</span></div>
    <div class="cm-stat"><b class="blue">${cm.tn ?? 0}</b> <span>TN 正确排除</span></div>
  </div>`;

  const rowsHtml = [];
  (dos.tp_vs_fp_pairs || []).forEach(p => {
    rowsHtml.push(`<div class="dos-row"><div><div style="font-weight:650;margin-bottom:4px;color:var(--red)">求异 · ${esc(p.pair_id || '')}</div><div class="muted" style="font-size:12px" data-prose="1">正例：${esc(p.tp_sample || '')}</div><div class="muted" style="font-size:12px;margin-top:2px" data-prose="1">反例：${esc(p.fp_sample || '')}</div></div><div class="dos-q" data-prose="1">${esc(p.anomaly_question || '')}</div></div>`);
  });
  (dos.tp_vs_fn_pairs || []).forEach(p => {
    rowsHtml.push(`<div class="dos-row"><div><div style="font-weight:650;margin-bottom:4px;color:var(--yellow)">找漏 · ${esc(p.pair_id || '')}</div><div class="muted" style="font-size:12px" data-prose="1">漏报：${esc(p.fn_sample || '')}</div></div><div class="dos-q" data-prose="1">${esc(p.anomaly_question || '')}</div></div>`);
  });
  (dos.equifinality_cases || []).forEach(c => {
    rowsHtml.push(`<div class="dos-row"><div><div style="font-weight:650;margin-bottom:4px;color:var(--purple)">求同 · ${esc(c.case_id || '')}</div><div class="muted" style="font-size:12px" data-prose="1">A：${esc(c.path_a || '')} · C：${esc(c.path_c || '')}</div></div><div class="dos-q" data-prose="1">${esc(c.question || '')}</div></div>`);
  });
  if (rowsHtml.length) h += `<div class="dos-list">${rowsHtml.join('')}</div>`;
  if ((dos.exhausted_dimensions || []).length) {
    h += `<div style="font-size:12px;color:var(--muted);padding-top:8px" data-prose="1">已证伪盲区（禁止重复）：${dos.exhausted_dimensions.map(esc).join(' · ')}</div>`;
  }
  return h;
}

function _renderSympDialogueHtml(sp, focusExpertId) {
  const stages = sp.dialogue_rounds || [];
  const focusLow = String(focusExpertId || '').trim().toLowerCase();
  const focusExp = focusLow
    ? (sp.experts || []).find(e => String(e.id || '').toLowerCase() === focusLow || String(e.name || '').toLowerCase() === focusLow)
    : null;
  const focusBanner = focusLow
    ? `<div class="symp-focus-bar">
        <span>🎯 当前聚焦专家：<strong>${esc(focusExp ? (focusExp.id + ' · ' + focusExp.name) : focusExpertId)}</strong>（已高亮其在各轮的发言）</span>
        <button type="button" class="ctrl-btn" data-action="clear-expert-focus">显示全部专家</button>
      </div>`
    : '';
  const body = `<div class="tl-wrap">` + stages.map(st => {
    const quotes = (st.cards || []).map(c => {
      const isFar = String(c.distance || '').includes('远');
      const cidLow = String(c.expert_id || '').toLowerCase();
      const cnameLow = String(c.expert_name || '').toLowerCase();
      const isMatch = Boolean(focusLow) && (cidLow === focusLow || (focusExp && cnameLow === String(focusExp.name || '').toLowerCase()));
      const focusCls = focusLow ? (isMatch ? ' is-focused' : ' is-dimmed') : '';
      return `<div class="tl-quote ${isFar ? 'far' : ''}${focusCls}">
        <div class="tl-speaker">${esc(c.expert_name || c.expert_id || '专家')} <span>${esc(c.distance || '')}${c.target_anomaly ? ' · ' + esc(c.target_anomaly) : ''}</span></div>
        <div class="tl-text" data-prose="1">“${esc(c.summary || '')}”</div>
        ${c.prediction ? `<div class="tl-sub" data-prose="1">▸ ${esc(c.prediction)}</div>` : ''}
      </div>`;
    }).join('');
    return `<div><div class="tl-stage-head"><span class="tl-dot"></span><strong style="font-size:14px;color:var(--yellow)">${esc(st.stage || '')}</strong><span class="muted" style="font-size:12px">${esc(st.rule || '')}</span></div><div class="tl-quotes">${quotes}</div></div>`;
  }).join('') + `</div>`;
  return focusBanner + body;
}

function _renderSympGenesHtml(sp) {
  const genes = sp.gene_hypotheses || [];
  const activeGenes = genes.filter(g => String(g.status || '').toLowerCase() === 'verified');
  const koGenes = genes.filter(g => String(g.status || '').toLowerCase() !== 'verified');
  const maxLane = Math.max(1, activeGenes.length, koGenes.length);
  const W = Math.max(940, maxLane * 130 + 260);
  const H = koGenes.length ? 168 : 96;
  const mainY = 44, koY = 124;

  let svg = `<svg viewBox="0 0 ${W} ${H}" style="width:100%;min-width:${Math.min(W, 1200)}px;max-height:${H + 10}px;display:block">`;
  let wave1 = '', wave2 = '';
  for (let x = 28; x <= W - 150; x += 12) {
    const dy = Math.sin((x - 28) / 24) * 5;
    wave1 += `${x},${(mainY + dy).toFixed(1)} `;
    wave2 += `${x},${(mainY - dy).toFixed(1)} `;
  }
  svg += `<polyline fill="none" stroke="rgba(192,132,252,0.22)" stroke-width="1.5" points="${wave1}" />`;
  svg += `<polyline fill="none" stroke="rgba(52,211,153,0.22)" stroke-width="1.5" points="${wave2}" />`;
  svg += `<line x1="28" y1="${mainY}" x2="${W - 148}" y2="${mainY}" stroke="#34d399" stroke-width="2.5" stroke-opacity="0.7" />`;
  svg += `<circle cx="28" cy="${mainY}" r="5" fill="#60a5fa" /><text x="28" y="${mainY - 14}" fill="#8b96a9" font-size="10.5" text-anchor="middle">5' 起点</text>`;

  const nAct = Math.max(1, activeGenes.length);
  const segSpan = (W - 220) / nAct;
  activeGenes.forEach((g, idx) => {
    const cx = 74 + segSpan * idx + segSpan * 0.45;
    const bw = Math.max(76, Math.min(230, segSpan - 24));
    const bx = cx - bw / 2;
    const col = idx % 2 === 0 ? '#34d399' : '#c084fc';
    svg += `<rect x="${bx}" y="${mainY - 16}" width="${bw}" height="32" rx="16" fill="#10141d" stroke="${col}" stroke-width="2" />`;
    svg += `<circle cx="${bx + 14}" cy="${mainY}" r="4" fill="${col}" />`;
    svg += `<text x="${bx + 25}" y="${mainY + 4}" fill="#e8edf5" font-size="11.5" font-weight="700">${esc(g.gene_id)} · ${esc(String(g.name || '').slice(0, 12))}</text>`;
    svg += `<text x="${cx}" y="${mainY - 23}" fill="${col}" font-size="10.5" font-weight="600" text-anchor="middle">显性保留 · ${esc(g.tested_in_round || '')}</text>`;
  });

  svg += `<polygon points="${W - 152},${mainY - 5} ${W - 142},${mainY} ${W - 152},${mainY + 5}" fill="#34d399" />`;
  svg += `<rect x="${W - 138}" y="${mainY - 18}" width="126" height="36" rx="8" fill="rgba(52,211,153,0.14)" stroke="#34d399" stroke-width="1.5" />`;
  svg += `<text x="${W - 75}" y="${mainY - 2}" fill="#34d399" font-size="11" font-weight="700" text-anchor="middle">3' 表达表型</text>`;
  svg += `<text x="${W - 75}" y="${mainY + 12}" fill="#e8edf5" font-size="11" font-weight="600" text-anchor="middle">BEST · ${esc(WS.best_checkpoint || 'PASS')}</text>`;

  if (koGenes.length) {
    const koSpan = (W - 220) / koGenes.length;
    koGenes.forEach((g, idx) => {
      const cx = 74 + koSpan * idx + koSpan * 0.45;
      const bw = Math.max(76, Math.min(220, koSpan - 24));
      const bx = cx - bw / 2;
      svg += `<path d="M ${cx} ${mainY + 16} C ${cx} ${mainY + 52}, ${cx} ${koY - 40}, ${cx} ${koY - 15}" fill="none" stroke="#f87171" stroke-width="1.4" stroke-dasharray="4 3" stroke-opacity="0.65" />`;
      svg += `<rect x="${bx}" y="${koY - 15}" width="${bw}" height="30" rx="15" fill="rgba(248,113,113,0.06)" stroke="rgba(248,113,113,0.45)" stroke-width="1.4" stroke-dasharray="4 3" />`;
      svg += `<text x="${cx}" y="${koY + 4}" fill="#fca5a5" font-size="11" text-anchor="middle">✕ ${esc(g.gene_id)} · ${esc(String(g.name || '').slice(0, 11))}</text>`;
      svg += `<text x="${cx}" y="${koY + 28}" fill="#8b96a9" font-size="10" text-anchor="middle">OOS 淘汰 · ${esc(g.tested_in_round || '')}</text>`;
    });
  }
  svg += `</svg>`;

  const barcodeHeights = [[12, 24, 16, 26], [22, 14, 26, 18], [18, 26, 12, 20], [26, 16, 22, 14]];
  const rows = genes.map((g, idx) => {
    const isOk = String(g.status || '').toLowerCase() === 'verified';
    const col = isOk ? (idx % 2 === 0 ? 'var(--green)' : 'var(--purple)') : 'var(--red)';
    const bars = barcodeHeights[idx % barcodeHeights.length].map(h => `<i style="height:${h}px;background:${col};opacity:${isOk ? '0.9' : '0.45'}"></i>`).join('');
    const desc = g.plain_rule || g.formula || '';
    const roundPrefix = g.tested_in_round ? `${g.tested_in_round} · ` : '';
    return `<div class="locus-row ${isOk ? '' : 'knockout'}">
      <div class="locus-id-wrap"><div class="dna-bars">${bars}</div><div><div style="font-weight:700;font-size:13.5px;color:${isOk ? 'var(--text)' : 'var(--red)'}">${esc(g.gene_id || '')}</div><div class="muted" style="font-size:11px">${isOk ? '显性保留' : '淘汰'}</div></div></div>
      <div><div style="font-size:13px;font-weight:650">${esc(g.name || '')}</div><div class="muted" style="font-size:12px;margin-top:2px;${isOk ? '' : 'text-decoration:line-through'}" data-prose="1">${esc(desc)}</div></div>
      <div class="locus-fit"><div style="font-size:12.5px;font-weight:650;color:${isOk ? 'var(--green)' : 'var(--red)'}">${esc(roundPrefix + (g.oos_result || '—'))}</div></div>
    </div>`;
  }).join('');
  return `<div class="genome-svg-wrap">${svg}</div><div class="locus-list">${rows}</div>`;
}

function inspectSymposiumView(view = 'dialogue', focusExpertId = '') {
  const list = WS.symposiums || [];
  const insp = document.getElementById('stage-inspector');
  const ov = document.getElementById('stage-overview');
  if (!list.length || !insp) return;
  const sp = list.find(x => x.id === ACTIVE_SYMP_ID) || list[0];
  ACTIVE_SYMP_ID = sp.id;
  ACTIVE_SYMP_VIEW = ['dossier', 'dialogue', 'genes'].includes(view) ? view : 'dialogue';
  FOCUS_EXPERT_ID = ACTIVE_SYMP_VIEW === 'dialogue' ? String(focusExpertId || '') : '';

  const expertsTxt = (sp.experts || []).map(e => `${esc(e.id || '')} ${esc(e.name)}（${esc(e.distance || '专家')}）`).join(' · ');
  const tabs = [
    ['dossier', '② 会前反常案卷'],
    ['dialogue', '① 跨界 3 轮研讨'],
    ['genes', '③ 原子基因图谱'],
  ].map(([k, lbl]) =>
    `<button type="button" class="tab ${k === ACTIVE_SYMP_VIEW ? 'active' : ''}" data-action="inspect-symp" data-symp-view="${k}">${lbl}</button>`
  ).join('');

  const bodyHtml = ACTIVE_SYMP_VIEW === 'dossier'
    ? _renderSympDossierHtml(sp)
    : (ACTIVE_SYMP_VIEW === 'genes' ? _renderSympGenesHtml(sp) : _renderSympDialogueHtml(sp, FOCUS_EXPERT_ID));

  insp.innerHTML = `
    <div class="insp-head">
      <div>
        <div class="insp-title">🔬 ${esc(sp.id)} · ${esc(sp.title || '深度研究与跨界专家研讨会')}</div>
        <div class="insp-sub" data-prose="1">触发于 ${esc(sp.triggered_after_round || '平台期')} · ${esc(sp.trigger_reason || '')}</div>
      </div>
      <div class="tabs" style="margin-bottom:0">${tabs}</div>
    </div>
    <div class="symp-meta-bar">
      <div data-prose="1">机制：<strong>${esc(sp.topology_note || '')}</strong></div>
      <div data-prose="1">席位：<strong>${expertsTxt || '—'}</strong></div>
    </div>
    <div class="symp-stage-content">${bodyHtml}</div>
  `;

  STAGE_MODE = 'symposium';
  STAGE_NODE = null;
  STAGE_ART_KEY = '';
  SELECTED_NODE_ID = ACTIVE_SYMP_VIEW === 'dossier'
    ? 'symp:dossier'
    : (ACTIVE_SYMP_VIEW === 'genes' ? 'symp:genes' : (FOCUS_EXPERT_ID ? ('symp:expert:' + FOCUS_EXPERT_ID) : ''));

  if (ov) ov.style.display = 'none';
  insp.style.display = 'block';
  syncSelectedSvgNode();
  renderStageBar();
  flashStage();
}

// --- D. Delegated Event Handling (Zero inline onclick/onchange/oninput) ---
document.addEventListener('click', e => {
  const target = e.target;
  if (!target || typeof target.closest !== 'function') return;

  if (target.dataset && target.dataset.action === 'close-lightbox-bg') {
    closeLightbox();
    return;
  }

  const stopEl = target.closest('[data-stop="1"]');
  if (stopEl) e.stopPropagation();

  const el = target.closest('[data-action]');
  if (el) {
    const act = el.dataset.action;
    if (act === 'inspect-artifact') {
      if (el.closest('summary')) e.preventDefault();
      openStageArtifact(el.dataset.key || '', el.dataset.scroll === '1');
    } else if (act === 'inspect-node') {
      if (el.closest('summary')) e.preventDefault();
      openStageNode(el.dataset.agentScope || '', Number(el.dataset.idx ?? 0));
    } else if (act === 'inspect-symp') {
      if (el.closest('summary')) e.preventDefault();
      inspectSymposiumView(el.dataset.sympView || 'dialogue', el.dataset.expertId || '');
    } else if (act === 'select-symp') {
      if (el.dataset.sid) selectSymposium(el.dataset.sid);
    } else if (act === 'clear-expert-focus') {
      inspectSymposiumView('dialogue', '');
    } else if (act === 'stage-overview') {
      returnToStageOverview();
    } else if (act === 'toggle-stage-raw') {
      toggleStageRawMode();
    } else if (act === 'copy-stage') {
      copyStageContent();
    } else if (act === 'open-lightbox') {
      const curImgs = (WS.details && WS.details[ACTIVE_ROUND] && WS.details[ACTIVE_ROUND].evidence_images) || [];
      if (curImgs.length) openLightbox(curImgs, Number(el.dataset.idx || 0));
    } else if (act === 'close-lightbox') {
      closeLightbox();
    } else if (act === 'toggle-lb-sbs') {
      toggleLightboxSbs();
    } else if (act === 'step-lb') {
      stepLightbox(Number(el.dataset.delta || 0));
    } else if (act === 'jump-p0') {
      jumpToP0(el.dataset.round || '');
    } else if (act === 'clear-brush') {
      clearBrushRange();
    } else if (act === 'toggle-ledger-sort') {
      toggleLedgerSort();
    } else if (act === 'jump-best-round') {
      jumpToBestRound();
    } else if (act === 'toggle-reflect') {
      toggleReflect(el);
    } else if (act === 'toggle-hm') {
      const box = el.previousElementSibling;
      if (box) {
        const clamped = box.classList.toggle('clamped');
        el.textContent = clamped ? '展开 ▾' : '收起 ▴';
      }
    } else if (act === 'pager-prev') {
      LEDGER_PAGE = Math.max(1, LEDGER_PAGE - 1);
      renderLedgerTable();
    } else if (act === 'pager-next') {
      const tp = Number(el.dataset.totalPages || 1);
      LEDGER_PAGE = Math.min(tp, LEDGER_PAGE + 1);
      renderLedgerTable();
    } else if (act === 'pager-toggle-all') {
      LEDGER_SHOW_ALL = !LEDGER_SHOW_ALL;
      renderLedgerTable();
    } else if (act === 'select-round') {
      if (el.dataset.round) selectRound(el.dataset.round);
    }
    return;
  }

  if (target.closest('[data-stop="1"], a, button, input, select, summary')) return;
  const row = target.closest('tr.clickable[data-round]');
  if (row) {
    selectRound(row.dataset.round);
    const top = document.getElementById('master-topo-section');
    if (top && top.scrollIntoView) top.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
});

document.addEventListener('change', e => {
  const el = e.target;
  if (!el || !el.dataset || !el.dataset.change) return;
  const ch = el.dataset.change;
  if (ch === 'select-round') {
    if (el.value) selectRound(el.value);
  }
});

document.addEventListener('input', e => {
  const el = e.target;
  if (el && el.id === 'ledger-search') {
    onLedgerSearch(el.value);
  }
});

initEvolution();
renderMasterRoundSwitcher();
renderMasterTopology(false);
renderStageBar();
if (ACTIVE_ROUND) selectRound(ACTIVE_ROUND);
