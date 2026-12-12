// 토픽 레이더 분석 화면. 서버가 준 숫자를 그리기만 하고 계산하지 않는다 (표시 형식만 바꾼다).
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (x, d = 1) => (x * 100).toFixed(d) + "%";
const pp = (x) => (x >= 0 ? "+" : "") + (x * 100).toFixed(1) + "%p";
const SRC = { news: { name: "뉴스", color: "var(--series-news)" }, paper: { name: "논문", color: "var(--series-paper)" } };
const TOPIC_COLORS = ["var(--topic-1)", "var(--topic-2)", "var(--topic-3)", "var(--topic-4)"];
const SVGNS = "http://www.w3.org/2000/svg";

const S = {
  R: null, run: null, tab: "summary",
  src: { news: true, paper: true },
  trend: [], slot: {},            // 추이에서 비교하는 하위 주제, 하위 주제 → 색 칸 (한번 받은 색은 유지)
  metric: "share", band: false,
  year: "all", mapSel: null, docSel: null,
};

function el(tag, attrs = {}, parent) {
  const e = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
}
async function getJSON(url) {
  const r = await fetch(url);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `요청 실패 (${r.status})`);
  return j;
}
const topicName = (k) => S.R.rows.find((r) => r.topic === k)?.name ?? `하위 주제 ${k}`;
const row = (k) => S.R.rows.find((r) => r.topic === k);
const shareRow = (cls, year, k) => S.R.shares.find((r) => r.document_class === cls && r.period === year && r.topic === k);
const activeSrc = () => ["news", "paper"].filter((c) => S.src[c]);
const uncertain = (c) => (c.clear ? "" : ` <span class="tag tag-warn" title="변화의 95% 구간이 0을 포함">불확실</span>`);
function tipBox(box) { const t = document.createElement("div"); t.className = "tip"; t.hidden = true; box.appendChild(t); return t; }

// ---------- 탭 ----------
function showTab(name) {
  S.tab = name;
  $$(".tabs button").forEach((b) => b.setAttribute("aria-selected", b.dataset.tab === name));
  $$(".panel").forEach((p) => (p.hidden = p.dataset.panel !== name));
  history.replaceState(null, "", "#" + name);
  render();
}
function render() {
  if (!S.R) return;
  ({ summary: renderSummary, trend: renderTrend, compare: renderCompare, map: renderMap, docs: renderDocs, run: renderRun })[S.tab]();
}

// ---------- 조건 바 ----------
function renderCond() {
  const R = S.R;
  $("#topic-label").textContent = R.topic_label;
  $("#period").textContent = `${R.years[0]}–${R.years[R.years.length - 1]} · 연 단위`;
  $("#source").innerHTML = (R.fake ? `<span class="tag tag-fake">! 가짜 데이터 (화면 개발용)</span> ` : "") + `<span class="meta">${esc(R.source)}</span>`;
}
async function toggleQuery() {
  const box = $("#query-box"), btn = $("#query-btn");
  if (!box.hidden) { box.hidden = true; btn.setAttribute("aria-expanded", "false"); return; }
  try {
    const q = await getJSON("/api/query");
    const names = { news_query: "뉴스 · 전체 검색", news_tag: "뉴스 · 태그", news_tag_query: "뉴스 · 태그 안 검색", paper_query: "논문 · 제목+초록", paper_title_query: "논문 · 제목 조건" };
    box.innerHTML = q.source
      ? `<div class="subtle">사람이 승인한 수집 검색식 (뉴스 ${esc(q.rounds.news)}회차 · 논문 ${esc(q.rounds.paper)}회차) · ${esc(q.source)}</div>` +
        Object.entries(q.queries).map(([k, v]) => `<div><strong>${esc(names[k] || k)}</strong><code>${esc(v)}</code></div>`).join("")
      : `<span class="subtle">승인 기록(approval.json)을 찾지 못했습니다.</span>`;
  } catch (e) { box.textContent = e.message; }
  box.hidden = false; btn.setAttribute("aria-expanded", "true");
}

// ---------- 요약 ----------
function spark(k, cls) {
  const pts = S.R.years.map((y) => shareRow(cls, y, k)?.share ?? 0);
  const max = Math.max(...S.R.rows.flatMap((r) => S.R.years.map((y) => shareRow(cls, y, r.topic)?.share ?? 0)), 0.01);
  const W = 90, H = 24;
  const xy = pts.map((v, i) => `${(i / (pts.length - 1)) * (W - 4) + 2},${H - 2 - (v / max) * (H - 4)}`);
  return `<svg width="${W}" height="${H}" aria-hidden="true"><polyline points="${xy.join(" ")}" fill="none" stroke="${SRC[cls].color}" stroke-width="2" stroke-linejoin="round"/></svg>`;
}
function renderSummary() {
  const { kpis: K, rows, windows: w } = S.R;
  const cards = [
    { label: "관련 문서", value: `${(K.docs.news + K.docs.paper).toLocaleString()}건`, sub: `뉴스 ${K.docs.news.toLocaleString()} · 논문 ${K.docs.paper.toLocaleString()}` },
    { label: "하위 주제", value: `${K.topics.count}개`, sub: `미분류 뉴스 ${pct(K.topics.outlier_news)} · 논문 ${pct(K.topics.outlier_paper)}` },
    { label: `뉴스에서 가장 뜬 하위 주제 · ${K.rising.from_year}→${K.rising.to_year}`, value: esc(K.rising.name), cls: "name",
      sub: `${pct(K.rising.from)} → ${pct(K.rising.to)} (${pp(K.rising.diff)})${uncertain(K.rising)}`, go: () => { addTrend(K.rising.topic); showTab("trend"); } },
    { label: "언론·학계 차이가 가장 큰 하위 주제", value: esc(K.gap.name), cls: "name",
      sub: `뉴스 ${pct(K.gap.news)} · 논문 ${pct(K.gap.paper)} (${pp(K.gap.gap)})${K.gap.clear ? "" : ` <span class="tag tag-warn">불확실</span>`}`, go: () => showTab("compare") },
  ];
  $("#kpis").innerHTML = cards.map((c, i) => `<div class="kpi" data-i="${i}" style="${c.go ? "cursor:pointer" : ""}"><div class="label">${c.label}</div>` +
    `<div class="value ${c.cls || ""}">${c.value}</div><div class="sub">${c.sub}</div></div>`).join("");
  $$("#kpis .kpi").forEach((d) => { const c = cards[+d.dataset.i]; if (c.go) d.addEventListener("click", c.go); });

  const on = S.src;
  const head = `<thead><tr><th>하위 주제 <span class="tag tag-ai">이름은 AI</span></th><th class="r">문서 수</th>` +
    (on.news ? `<th class="r">뉴스 비중 · 전체</th><th class="r">뉴스 변화 ${w.news.start}→${w.news.end}</th><th>뉴스 추이</th>` : "") +
    (on.paper ? `<th class="r">논문 비중 · 전체</th><th class="r">논문 변화 ${w.paper.start}→${w.paper.end}</th><th>논문 추이</th>` : "") + `</tr></thead>`;
  const body = rows.slice().sort((a, b) => b.news.diff - a.news.diff).map((r) => `<tr data-topic="${r.topic}">` +
    `<td>${esc(r.name)}${r.name_verified ? "" : ` <span class="tag tag-bad" title="토픽 이름 검사를 통과하지 못함">! 이름 미검증</span>`}</td><td class="r">${r.size}</td>` +
    (on.news ? `<td class="r">${pct(r.news_overall.share)}</td><td class="r">${pp(r.news.diff)}${uncertain(r.news)}</td><td>${spark(r.topic, "news")}</td>` : "") +
    (on.paper ? `<td class="r">${pct(r.paper_overall.share)}</td><td class="r">${pp(r.paper.diff)}${uncertain(r.paper)}</td><td>${spark(r.topic, "paper")}</td>` : "") +
    `</tr>`).join("");
  $("#summary-table").innerHTML = head + `<tbody>${body}</tbody>`;
  $$("#summary-table tbody tr").forEach((tr) => tr.addEventListener("click", () => { addTrend(+tr.dataset.topic); showTab("trend"); }));
  $("#summary-note").textContent = `변화 = 끝 연도 비중 - 시작 연도 비중. 시작 연도는 문서가 ${S.R.min_total}건 이상인 첫 해. ` +
    `'불확실' = 변화의 95% 구간이 0을 포함. '전체' 비중은 연도를 합친 값이라 문서가 많은 최근 연도에 무게가 실립니다. ` +
    `미분류 문서도 비중의 분모에 넣습니다 (D-B03).`;

  $("#insights").innerHTML = S.R.insights.map((i) => `<div class="insight ai-surface">` +
    (i.verified ? `<span class="tag tag-ok">✓ 숫자 대조 통과</span>` : `<span class="tag tag-bad">! 숫자 불일치 — 근거 표와 다름</span>`) +
    `<p>${esc(i.text)}</p><div class="nums">문장 속 숫자: ${i.numbers.map(esc).join(", ")}</div></div>`).join("") || `<p class="empty">인사이트 문장이 없습니다.</p>`;
}

// ---------- 추이 ----------
function addTrend(k) {
  if (S.trend.includes(k)) return;
  if (S.trend.length >= 4) S.trend.shift();       // 네 개까지만 (색 구분이 검증된 개수)
  if (S.slot[k] === undefined) {
    const used = new Set(S.trend.map((t) => S.slot[t]));
    S.slot[k] = [0, 1, 2, 3].find((i) => !used.has(i));
  }
  S.trend.push(k);
}
function renderTrend() {
  if (!S.trend.length) [...S.R.rows].sort((a, b) => b.news.diff - a.news.diff).slice(0, 2).forEach((r) => addTrend(r.topic));
  const chips = S.trend.map((k) => `<span class="chip on"><span class="sw" style="background:${TOPIC_COLORS[S.slot[k]]}"></span>${esc(topicName(k))}` +
    `<span class="x" role="button" tabindex="0" aria-label="${esc(topicName(k))} 빼기" data-k="${k}">✕</span></span>`).join("");
  const rest = S.R.rows.filter((r) => !S.trend.includes(r.topic));
  $("#trend-chips").innerHTML = chips + (rest.length ? `<select class="chip add" id="trend-add" aria-label="하위 주제 추가"><option value="">+ 하위 주제 추가${S.trend.length >= 4 ? " (가장 먼저 넣은 것과 바꿈)" : ""}</option>` +
    rest.map((r) => `<option value="${r.topic}">${esc(r.name)}</option>`).join("") + `</select>` : "");
  $$("#trend-chips .x").forEach((x) => x.addEventListener("click", () => { S.trend = S.trend.filter((t) => t !== +x.dataset.k); delete S.slot[+x.dataset.k]; renderTrend(); }));
  $("#trend-add")?.addEventListener("change", (e) => { if (e.target.value !== "") { addTrend(+e.target.value); renderTrend(); } });
  $$("[data-metric]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.metric === S.metric));
  $("#show-band").checked = S.band;
  $("#show-band").disabled = S.metric !== "share";

  const box = $("#trend-panels");
  box.innerHTML = "";
  const srcs = activeSrc();
  box.className = "two" + (srcs.length === 1 ? " one" : "");
  if (!srcs.length) { box.innerHTML = `<div class="empty">위 조건 바에서 출처를 하나 이상 켜 주세요.</div>`; return; }
  if (!S.trend.length) { box.innerHTML = `<div class="empty">하위 주제를 하나 이상 추가해 주세요.</div>`; return; }
  const val = (r) => (S.metric === "share" ? r.share : r.n);
  // 비중은 두 출처를 같은 눈금으로 (나란히 비교), 건수는 출처마다 규모가 달라 각자 눈금
  const shared = Math.max(...srcs.flatMap((c) => S.trend.flatMap((k) => S.R.years.map((y) => { const r = shareRow(c, y, k); return S.band ? r.share + 1.96 * r.se : r.share; }))));
  for (const cls of srcs) {
    const cell = document.createElement("div");
    box.appendChild(cell);
    const ch = S.trend.map((k) => { const c = row(k)[cls]; return `<span class="cchip"><span class="ldot" style="background:${TOPIC_COLORS[S.slot[k]]};margin:0"></span>${pp(c.diff)} <span class="subtle">${c.from_year}→${c.to_year}</span>${c.clear ? "" : ` <span class="subtle">· 불확실</span>`}</span>`; }).join("");
    cell.innerHTML = `<p class="chart-title"><span class="ldot" style="background:${SRC[cls].color};margin:0"></span>${SRC[cls].name} ${S.metric === "share" ? "비중" : "건수"}</p>` +
      (S.metric === "share" ? `<div class="change-chips">${ch}</div>` : "");
    const wrap = document.createElement("div"); wrap.className = "chart-wrap"; cell.appendChild(wrap);
    const top = S.metric === "share" ? shared : Math.max(...S.trend.flatMap((k) => S.R.years.map((y) => shareRow(cls, y, k).n)), 1);
    lineChart(wrap, cls, val, top);
  }
  $("#trend-note").textContent = `빈 점 = 그 해 그 출처의 관련 문서가 ${S.R.min_total}건 미만 (표본 적음, 비중이 크게 흔들림). ` +
    (S.metric === "share" ? "두 출처는 같은 눈금입니다." : "건수는 출처마다 규모가 달라 눈금이 다릅니다. 해마다 전체 문서 수가 달라서, 관심의 크기는 비중으로 비교하세요.");
}
function lineChart(box, cls, val, topRaw) {
  const W = Math.max(300, box.clientWidth), H = 260, m = { l: 44, r: 128, t: 10, b: 26 };
  const ys = S.R.years;
  const isShare = S.metric === "share";
  const stepV = isShare ? (topRaw > 0.3 ? 0.1 : 0.05) : Math.max(1, Math.ceil(topRaw / 5 / 10) * 10);
  const yMax = Math.max(stepV, Math.ceil(topRaw / stepV) * stepV);
  const x = (y) => m.l + (ys.indexOf(y) / (ys.length - 1)) * (W - m.l - m.r);
  const y = (v) => H - m.b - (Math.max(0, v) / yMax) * (H - m.t - m.b);
  const svg = el("svg", { width: W, height: H, role: "img", "aria-label": `${SRC[cls].name} 하위 주제 추이` }, box);
  for (let v = 0; v <= yMax + 1e-9; v += stepV) {
    el("line", { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), stroke: "var(--hairline)" }, svg);
    el("text", { x: m.l - 8, y: y(v) + 4, "text-anchor": "end", "font-size": 12, fill: "var(--ink-subtle)" }, svg).textContent = isShare ? Math.round(v * 100) + "%" : v;
  }
  ys.forEach((yr) => (el("text", { x: x(yr), y: H - 6, "text-anchor": "middle", "font-size": 12, fill: "var(--ink-subtle)" }, svg).textContent = yr));
  const ends = [];
  for (const k of S.trend) {
    const color = TOPIC_COLORS[S.slot[k]];
    const pts = ys.map((yr) => shareRow(cls, yr, k));
    if (isShare && S.band) {
      const up = pts.map((r) => `${x(r.period)},${y(r.share + 1.96 * r.se)}`), lo = pts.slice().reverse().map((r) => `${x(r.period)},${y(r.share - 1.96 * r.se)}`);
      el("polygon", { points: up.concat(lo).join(" "), fill: color, "fill-opacity": 0.1 }, svg);
    }
    el("polyline", { points: pts.map((r) => `${x(r.period)},${y(val(r))}`).join(" "), fill: "none", stroke: color, "stroke-width": 2, "stroke-linejoin": "round" }, svg);
    pts.forEach((r) => { const few = r.total < S.R.min_total; el("circle", { cx: x(r.period), cy: y(val(r)), r: 4.5, fill: few ? "var(--surface)" : color, stroke: few ? color : "var(--surface)", "stroke-width": 2 }, svg); });
    const last = pts[pts.length - 1];
    const nm = topicName(k);
    ends.push({ y: y(val(last)), text: (nm.length > 6 ? nm.slice(0, 6) + "…" : nm) + " " + (isShare ? pct(last.share) : last.n) });
  }
  ends.sort((a, b) => a.y - b.y);
  for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 15) ends[i].y = ends[i - 1].y + 15;
  ends.forEach((e) => (el("text", { x: W - m.r + 8, y: e.y + 4, "font-size": 12, fill: "var(--ink)" }, svg).textContent = e.text));

  const tip = tipBox(box);
  const guide = el("line", { y1: m.t, y2: H - m.b, stroke: "var(--ink-subtle)", "stroke-dasharray": "3 3", visibility: "hidden" }, svg);
  const step = (W - m.l - m.r) / (ys.length - 1);
  ys.forEach((yr) => {
    const hit = el("rect", { x: x(yr) - step / 2, y: m.t, width: step, height: H - m.t - m.b, fill: "transparent" }, svg);
    hit.addEventListener("mouseenter", () => {
      guide.setAttribute("x1", x(yr)); guide.setAttribute("x2", x(yr)); guide.setAttribute("visibility", "visible");
      const lines = S.trend.map((k) => { const r = shareRow(cls, yr, k); return `${esc(topicName(k))}: ${pct(r.share)} ±${(1.96 * r.se * 100).toFixed(1)}%p · ${r.n}/${r.total}건`; });
      tip.innerHTML = `<strong>${SRC[cls].name} ${yr}</strong><br>${lines.join("<br>")}`;
      tip.style.left = Math.min(Math.max(x(yr), 140), W - 140) + "px"; tip.style.top = H / 2 + "px"; tip.hidden = false;
    });
    hit.addEventListener("mouseleave", () => { tip.hidden = true; guide.setAttribute("visibility", "hidden"); });
  });
}

// ---------- 언론 vs 학계 ----------
function renderCompare() {
  const ys = S.R.years;
  $("#compare-years").innerHTML = [["all", "전체 기간"], ...ys.map((y) => [String(y), String(y)])]
    .map(([v, t]) => `<button data-year="${v}" aria-pressed="${S.year === v}">${t}</button>`).join("");
  $$("#compare-years button").forEach((b) => b.addEventListener("click", () => { S.year = b.dataset.year; renderCompare(); }));
  const box = $("#dumbbell");
  box.innerHTML = "";
  if (!S.src.news || !S.src.paper) { box.innerHTML = `<p class="empty" style="padding:16px">비교하려면 조건 바에서 뉴스와 논문을 모두 켜 주세요.</p>`; return; }
  const data = S.R.rows.map((r) => {
    const g = S.R.gaps[r.topic][S.year];   // 서버(compare.gaps)가 계산한 차이와 구간
    return { k: r.topic, name: r.name, a: g.news, b: g.paper, gap: g.gap, clear: g.clear };
  }).sort((p, q) => q.gap - p.gap);
  const W = Math.max(520, box.clientWidth), rowH = 40, m = { l: 230, r: 160, t: 30, b: 10 };
  const H = m.t + data.length * rowH + m.b;
  const max = Math.max(...data.flatMap((d) => [d.a.share, d.b.share]), 0.05);
  const step = max > 0.3 ? 0.1 : 0.05, xMax = Math.ceil(max / step) * step;
  const x = (v) => m.l + (v / xMax) * (W - m.l - m.r);
  const svg = el("svg", { width: W, height: H, role: "img", "aria-label": "하위 주제별 뉴스 비중과 논문 비중" }, box);
  for (let v = 0; v <= xMax + 1e-9; v += step) {
    el("line", { x1: x(v), x2: x(v), y1: m.t - 6, y2: H - m.b, stroke: "var(--hairline)" }, svg);
    el("text", { x: x(v), y: m.t - 12, "text-anchor": "middle", "font-size": 12, fill: "var(--ink-subtle)" }, svg).textContent = Math.round(v * 100) + "%";
  }
  el("text", { x: W - m.r + 40, y: m.t - 12, "font-size": 12, fill: "var(--ink-subtle)" }, svg).textContent = "뉴스 - 논문";
  const tip = tipBox(box);
  data.forEach((d, i) => {
    const cy = m.t + i * rowH + rowH / 2;
    el("text", { x: m.l - 12, y: cy + 4, "text-anchor": "end", "font-size": 13, fill: "var(--ink)" }, svg).textContent = d.name;
    el("line", { x1: x(d.a.share), x2: x(d.b.share), y1: cy, y2: cy, stroke: d.clear ? "var(--ink-subtle)" : "var(--hairline)", "stroke-width": 3, "stroke-linecap": "round" }, svg);
    for (const [cls, r] of [["paper", d.b], ["news", d.a]]) {
      const c = el("circle", { cx: x(r.share), cy, r: 6, fill: SRC[cls].color, stroke: "var(--surface)", "stroke-width": 2, style: "cursor:default" }, svg);
      c.addEventListener("mouseenter", () => { tip.innerHTML = `${esc(d.name)}<br>${SRC[cls].name} ${pct(r.share)} ±${(1.96 * r.se * 100).toFixed(1)}%p · ${r.n}/${r.total}건`; tip.style.left = x(r.share) + "px"; tip.style.top = cy - 8 + "px"; tip.hidden = false; });
      c.addEventListener("mouseleave", () => (tip.hidden = true));
    }
    el("text", { x: W - m.r + 40, y: cy + 4, "font-size": 13, fill: d.clear ? "var(--ink)" : "var(--ink-subtle)", "font-variant-numeric": "tabular-nums" }, svg).textContent = pp(d.gap) + (d.clear ? "" : " 불확실");
  });
}

// ---------- 하위 주제 지도 ----------
function renderMap() {
  if (S.mapSel === null) S.mapSel = S.R.kpis.rising.topic;
  const box = $("#map");
  box.innerHTML = "";
  const W = Math.max(320, box.clientWidth), H = 420, pad = 36;
  const C = S.R.coords, xs = C.map((c) => c.x), ys = C.map((c) => c.y);
  const sx = (v) => pad + ((v - Math.min(...xs)) / (Math.max(...xs) - Math.min(...xs) || 1)) * (W - 2 * pad - 150);
  const sy = (v) => H - pad - ((v - Math.min(...ys)) / (Math.max(...ys) - Math.min(...ys) || 1)) * (H - 2 * pad);
  const maxSize = Math.max(...S.R.rows.map((r) => r.size));
  const svg = el("svg", { width: W, height: H, role: "img", "aria-label": "하위 주제 지도" }, box);
  const placed = [];
  const labelY = (lx, ly, w) => { let yy = ly; while (placed.some((b) => lx < b.x + b.w && b.x < lx + w && Math.abs(yy - b.y) < 15)) yy += 15; placed.push({ x: lx, y: yy, w }); return yy; };
  for (const c of C.slice().sort((a, b) => b.y - a.y)) {
    const r = row(c.topic);
    if (!r) continue;
    const on = c.topic === S.mapSel, rad = 7 + 18 * Math.sqrt(r.size / maxSize);
    const g = el("g", { style: "cursor:pointer" }, svg);
    el("circle", { cx: sx(c.x), cy: sy(c.y), r: rad, fill: on ? "var(--violet)" : "#b3b3b3", "fill-opacity": on ? 1 : 0.65, stroke: "var(--surface)", "stroke-width": 2 }, g);
    const lx = sx(c.x) + rad + 5;
    el("text", { x: lx, y: labelY(lx, sy(c.y) + 4, r.name.length * 12.5), "font-size": 13, "font-weight": on ? 500 : 400, fill: on ? "var(--ink)" : "var(--ink-muted)" }, g).textContent = r.name;
    g.addEventListener("click", () => { S.mapSel = c.topic; renderMap(); });
  }
  const r = row(S.mapSel);
  $("#map-side").innerHTML = `<h3>${esc(r.name)}</h3>` +
    (r.name_verified ? `<span class="tag tag-ai">이름은 AI</span>` : `<span class="tag tag-bad">! 이름 미검증</span>`) +
    `<div class="kw">${r.keywords.map((k) => `<span>${esc(k)}</span>`).join("")}</div>` +
    `<dl><dt>문서 수</dt><dd>${r.size}건</dd>` +
    `<dt>뉴스 비중</dt><dd>${pct(r.news_overall.share)} (전체) · ${pp(r.news.diff)} ${r.news.from_year}→${r.news.to_year}${r.news.clear ? "" : " 불확실"}</dd>` +
    `<dt>논문 비중</dt><dd>${pct(r.paper_overall.share)} (전체) · ${pp(r.paper.diff)} ${r.paper.from_year}→${r.paper.to_year}${r.paper.clear ? "" : " 불확실"}</dd></dl>` +
    `<div class="chip-row"><button class="btn btn-secondary btn-sm" id="map-trend">추이에 더하기</button><button class="btn btn-secondary btn-sm" id="map-docs">문서 보기</button></div>`;
  $("#map-trend").addEventListener("click", () => { addTrend(S.mapSel); showTab("trend"); });
  $("#map-docs").addEventListener("click", () => { S.docSel = S.mapSel; showTab("docs"); });
}

// ---------- 문서 ----------
function renderDocs() {
  if (S.docSel === null) S.docSel = S.R.kpis.rising.topic;
  $("#docs-chips").innerHTML = S.R.rows.map((r) => `<button class="chip ${r.topic === S.docSel ? "on" : ""}" data-k="${r.topic}">${esc(r.name)}</button>`).join("");
  $$("#docs-chips .chip").forEach((b) => b.addEventListener("click", () => { S.docSel = +b.dataset.k; renderDocs(); }));
  const r = row(S.docSel);
  const cards = r.representative_doc_ids.map((id) => {
    const d = S.R.docs[id];
    if (!d) return `<div class="doc"><div class="t subtle">${esc(id)}</div><div class="m">제목을 찾지 못했습니다 (CORPUS 설정 확인)</div></div>`;
    const href = d.url || (d.doi ? `https://doi.org/${d.doi}` : null);
    const cls = SRC[d.document_class] || { name: d.document_class, color: "var(--ink-subtle)" };
    return `<div class="doc"><div class="m"><span class="ldot" style="background:${cls.color};margin:0"></span>${cls.name} · ${esc(d.date || d.year)}</div>` +
      `<div class="t">${href ? `<a href="${esc(href)}" target="_blank" rel="noopener">${esc(d.title)}</a>` : esc(d.title)}</div></div>`;
  }).join("");
  $("#doc-cards").innerHTML = cards || `<p class="empty">대표 문서가 없습니다.</p>`;
}

// ---------- 실행 기록 ----------
async function renderRun() {
  if (!S.run) {
    try { S.run = await getJSON("/api/run"); } catch (e) { $("#run-steps").innerHTML = `<p>${esc(e.message)}</p>`; return; }
  }
  const run = S.run, s = run.summary, calls = s.api_calls || {};
  $("#run-source").textContent = (run.fake ? "가짜 실행 기록 (화면 개발용) · " : "") + run.source;
  $("#run-stats").innerHTML = [
    ["걸린 시간", `${Math.floor(s.total_sec / 60)}분 ${Math.round(s.total_sec % 60)}초`], ["비용", `$${s.cost_usd.toFixed(3)}`],
    ["LLM 호출", `${calls.llm ?? 0}회`], ["가디언 호출", `${calls.guardian ?? 0}회`],
  ].map(([l, v]) => `<div><div class="label">${l}</div><div class="value">${v}</div></div>`).join("");
  $("#run-steps").innerHTML = run.steps.map((st) => `<details><summary><span>${esc(st.step)}</span><span class="tool-chip ${esc(st.tool)}">${esc(st.tool)}</span>` +
    `<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--lavender)">${esc(st.input)}</span>` +
    `<span class="r">${(st.ms / 1000).toFixed(1)}초</span><span class="r">${st.cost_usd ? "$" + st.cost_usd.toFixed(4) : ""}</span></summary>` +
    `<pre>${esc(JSON.stringify(st.output, null, 2))}</pre></details>`).join("");
}

// ---------- 시작 ----------
async function main() {
  $$(".tabs button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
  $("#query-btn").addEventListener("click", toggleQuery);
  for (const c of ["news", "paper"]) $(`#src-${c}`).addEventListener("change", (e) => { S.src[c] = e.target.checked; render(); });
  $$("[data-metric]").forEach((b) => b.addEventListener("click", () => { S.metric = b.dataset.metric; renderTrend(); }));
  $("#show-band").addEventListener("change", (e) => { S.band = e.target.checked; renderTrend(); });
  let t; window.addEventListener("resize", () => { clearTimeout(t); t = setTimeout(render, 150); });
  try {
    S.R = await getJSON("/api/result");
  } catch (e) {
    $("#kpis").innerHTML = `<p class="err" style="padding:16px">${esc(e.message)}</p>`;
    return;
  }
  renderCond();
  const tab = location.hash.slice(1);
  showTab(["summary", "trend", "compare", "map", "docs", "run"].includes(tab) ? tab : "summary");
}
main();
