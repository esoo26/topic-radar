// 토픽 레이더 분석 화면 (3페이지). 서버가 준 숫자를 그리기만 하고 계산하지 않는다 (표시 형식만 바꾼다).
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (x, d = 1) => (x * 100).toFixed(d) + "%";
const pp = (x) => { const v = Math.round(x * 1000) / 10; return (v > 0 ? "+" : v < 0 ? "−" : "±") + Math.abs(v).toFixed(1) + "%p"; };
const SRC = { news: { name: "언론", full: "가디언 뉴스", color: "var(--series-news)" }, paper: { name: "학계", full: "OpenAlex 논문", color: "var(--series-paper)" } };
const TOPIC_COLORS = ["var(--topic-1)", "var(--topic-2)", "var(--topic-3)", "var(--topic-4)"];
const SVGNS = "http://www.w3.org/2000/svg";
const LS = { get: (k) => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch {} } };
const RUN = new URLSearchParams(location.search).get("run");          // 실행 묶음 ID (없으면 가장 최근 완료된 것)
// 아직 실행 중인 묶음이면 실행 중 화면으로 보낸다 (#23)
if (RUN) fetch("/api/runs").then((r) => r.json()).then((j) => {
  const m = (j.runs || []).find((x) => x.run_id === RUN);
  if (m && (m.status === "running" || m.status === "insufficient")) location.replace(`/run?run=${encodeURIComponent(RUN)}`);
}).catch(() => {});
const api = (path, q = "") => `${path}?${[q, RUN && `run=${encodeURIComponent(RUN)}`].filter(Boolean).join("&")}`;

const S = {
  R: null, run: null, tab: "summary", cache: {},
  // 출처 체크는 탭마다 따로 (D-C03). 출처별 비교 탭은 항상 두 출처.
  src: { summary: { news: true, paper: true }, map: { news: true, paper: true }, trend: { news: true, paper: true } },
  trend: [], slot: {},          // 비교 중인 하위 주제와 색 칸 (한번 받은 색은 유지)
  metric: "share", band: false, mapSel: null,
  view: "map", sizes: { big: true, mid: false, small: false },     // 지도: 보기 방식, 이름을 띄울 크기 그룹
  explain: false,                                                  // (쓰지 않음) 지도 읽는 법은 팝업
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
const V = () => S.R.view;
const row = (k) => V().rows.find((r) => r.topic === k);
const series = (k) => V().series[String(k)];
const tabSrc = (tab = S.tab) => S.src[tab] || { news: true, paper: true };
const srcParam = (tab = S.tab) => ["news", "paper"].filter((c) => tabSrc(tab)[c]).join(",");
// 최근 5년 변화 태그 (D-C07): 추세 검정 q < 0.05면 증가/감소, 아니면 일정. 숫자는 마우스를 올리면.
const CHG = { 증가: "chg-up", 감소: "chg-down", 일정: "chg-flat" };
const chg = (c) => `<span class="tag ${CHG[c.label] || "chg-flat"}" title="${c.from_year} ${pct(c.from)} → ${c.to_year} ${pct(c.to)} · 연도별 비중 추세 검정 q = ${c.q}` +
  `${c.label === "일정" ? " (뚜렷한 증감이 확인되지 않음)" : ""}">${c.label}</span>`;
const heavy = (r) => (r.borderline_heavy ? ` <span class="tag tag-warn" title="이 하위 주제 문서의 ${pct(r.borderline_share, 0)}가 관련성 판정에서 '경계'였습니다. 주제와의 관련이 약한 문서가 많아 해석에 주의하세요.">경계 위주</span>` : "");
function tipBox(box) { const t = document.createElement("div"); t.className = "tip"; t.hidden = true; box.appendChild(t); return t; }
// ---------- 탭과 불러오기 ----------
function showTab(name) {
  S.tab = name;
  $$(".tabs [role=tab]").forEach((b) => b.setAttribute("aria-selected", b.dataset.tab === name));
  $$(".panel").forEach((p) => (p.hidden = p.dataset.panel !== name));
  history.replaceState(null, "", "#" + name);
  render();
}
async function render() {
  // 지금 탭의 출처 선택에 맞는 결과를 가져온다 (같은 선택은 한 번만 받아 둔다)
  const key = srcParam();
  try {
    S.R = S.cache[key] || (S.cache[key] = await getJSON(api("/api/result", `src=${key}`)));
  } catch (e) {
    $("#kpis").innerHTML = `<p class="err" style="padding:16px">${esc(e.message)}</p>`;
    return;
  }
  renderCond();
  if (S.tab === "data") {   // 데이터 살펴보기 (R-04): explore.js — 실패해도 다른 탭에 영향 없게 따로 감쌈
    try { window.renderData && window.renderData(); } catch (e) { const el = $("#data-root"); if (el) el.innerHTML = `<p class="err">이 탭을 그리지 못했어요: ${esc(e.message)}</p>`; }
    return;
  }
  ({ summary: renderSummary, map: renderMap, trend: renderTrend, compare: renderCompare })[S.tab]();
}

// ---------- 조건 바 ----------
function renderCond() {
  const R = S.R, ys = V().years;
  $("#topic-label").textContent = R.topic_label;
  $("#period").textContent = "기본값: 최근 5년 · 연 단위";   // D-037
  $("#period").title = `${ys[0]}–${ys[ys.length - 1]}`;
  const mode = R.run ? ({ precomputed: "미리 돌린 결과", backup: "백업 결과", live: "실시간 실행", full: "전체 실행" }[R.run.mode] || R.run.mode) : null;
  $("#fake-flag").innerHTML = R.fake ? `<span class="tag tag-fake">! 가짜 데이터 (화면 개발용)</span>` : "";
  $("#source").innerHTML = (mode ? `<span class="tag tag-code">${esc(mode)}</span> ` : "") + `실행 묶음 ${esc(R.run ? R.run.run_id : R.source)}`;   // 실행 기록 패널 안
  const both = V().sources.length > 1;
  $$(".src-row[data-src-for]").forEach((r) => {
    const t = tabSrc(r.dataset.srcFor);
    r.querySelectorAll("input[data-src]").forEach((i) => (i.checked = t[i.dataset.src]));
  });
  const md = api("/api/report.md", `src=${srcParam()}`);
  $("#md-btn").href = window.STATIC ? window.staticUrl(md) : md;   // 읽기 모드(R-08): dist/data/의 미리 만든 파일
  if (window.STATIC) $("#md-btn").setAttribute("download", `topic-radar-${S.R.topic_label}-${srcParam().replace(",", "-")}.md`);
  $("#md-btn").title = both ? "언론+학계 합친 결과로 내려받기" : `${SRC[V().sources[0]].name}만 본 결과로 내려받기`;
}
async function toggleQuery() {
  const box = $("#query-box"), btn = $("#query-btn");
  if (!box.hidden) { box.hidden = true; btn.setAttribute("aria-expanded", "false"); return; }
  try {
    const q = await getJSON(api("/api/query"));
    const names = { news_query: "언론 · 전체 검색", news_tag: "언론 · 태그", news_tag_query: "언론 · 태그 안 검색", paper_query: "학계 · 제목+초록", paper_title_query: "학계 · 제목 조건" };
    box.innerHTML = q.source
      ? `<div class="subtle">수집에 쓴 검색식 (판단 기준으로 고른 회차: 언론 ${esc(q.rounds.news)}회차 · 학계 ${esc(q.rounds.paper)}회차) · ${esc(q.source)}</div>` +
        Object.entries(q.queries).map(([k, v]) => `<div><strong>${esc(names[k] || k)}</strong><code>${esc(v)}</code></div>`).join("")
      : `<span class="subtle">승인 기록(approval.json)을 찾지 못했습니다.</span>`;
  } catch (e) { box.textContent = e.message; }
  box.hidden = false; btn.setAttribute("aria-expanded", "true");
}

// ---------- 탭 1: 요약 ----------
function renderSummary() {
  const v = V(), K = v.kpis;
  const cards = [
    { label: "관련 문서", value: `${K.docs.toLocaleString()}건`, sub: v.sources.map((s) => `${SRC[s].name} ${(v.sources.length > 1 ? S.R.compare.totals[s] : K.docs).toLocaleString()}`).join(" · ") },
    { label: "하위 주제", value: `${K.topics}개`, sub: `어디에도 묶이지 않은 문서(미분류) ${pct(K.outlier_share)}`, go: () => { S.view = "list"; showTab("map"); } },
    K.biggest && { label: "가장 큰 하위 주제", value: esc(K.biggest.name), cls: "name", sub: `${K.biggest.n}건 · 전체의 ${pct(K.biggest.share)}`, go: () => openMap(K.biggest.topic) },
    K.rising ? { label: "최근 5년 가장 뚜렷하게 늘어난 하위 주제", value: esc(K.rising.name), cls: "name", sub: chg(K.rising), go: () => { addTrend(K.rising.topic); showTab("trend"); } }
      : { label: "최근 5년 뚜렷하게 늘어난 하위 주제", value: "없음", sub: "추세 검정으로 뚜렷한 증가가 확인된 하위 주제가 없어요" },
  ].filter(Boolean);
  $("#kpis").innerHTML = cards.map((c, i) => `<div class="kpi" data-i="${i}" style="${c.go ? "cursor:pointer" : ""}"><div class="label">${c.label}</div>` +
    `<div class="value ${c.cls || ""}">${c.value}</div><div class="sub">${c.sub}</div></div>`).join("");
  $$("#kpis .kpi").forEach((d) => { const c = cards[+d.dataset.i]; if (c.go) d.addEventListener("click", c.go); });
  renderInsights();
}

// AI 인사이트 (D-B17): 제목 한 줄 + '자세히'로 근거 문장, 숫자 대조·해석 확인·사람 검토 표시, 근거 문서는 원문으로
function docHref(d) {
  return d && (d.url || (d.doi ? (String(d.doi).startsWith("http") ? d.doi : `https://doi.org/${d.doi}`) : null));
}
// 근거 문서: 언론·학계를 섞어 대표 3건까지 (사용자 결정)
function pickEvidence(ids, k = 3) {
  const found = ids.filter((id) => S.R.docs[id]);
  const by = { news: found.filter((id) => S.R.docs[id].document_class === "news"), paper: found.filter((id) => S.R.docs[id].document_class === "paper") };
  const out = [];
  for (let i = 0; out.length < k && (i < by.news.length || i < by.paper.length); i++) {
    if (by.news[i]) out.push(by.news[i]);
    if (out.length < k && by.paper[i]) out.push(by.paper[i]);
  }
  return out;
}
function renderInsights() {
  const ins = S.R.insights;
  // 아래 안내: 한 줄에 한 문장 (사용자 결정), 맨 끝에 사람 검토 여부
  const notes = (S.R.insight_notes || []).flatMap((n) => n.split(/(?<=[.。])\s+(?=\S)/)).map((x) => x.trim()).filter(Boolean);
  if (ins && ins.length) {
    const ok = ins.filter((i) => (i.human_review || {}).status === "approved").length;
    notes.push(ok === ins.length ? "사람이 검토를 마친 인사이트입니다." : ok ? `인사이트 ${ins.length}개 중 ${ins.length - ok}개는 아직 사람이 검토하지 않았습니다.` : "아직 사람이 검토하지 않은 인사이트입니다.");
  }
  $("#insight-notes").innerHTML = notes.map((n) => `<li>${esc(n)}</li>`).join("");
  if (!ins) { $("#insights").innerHTML = `<p class="empty">아직 없습니다. 토픽 결과에 인사이트(insights.json)가 생기면 여기에 나옵니다.</p>`; return; }
  $("#insights").innerHTML = ins.map((i) => {
    const hr = i.human_review || {};
    const tags = (i.kind ? `<span class="tag tag-code">${esc(i.kind)}</span>` : "") +
      (i.verified ? "" : `<span class="tag tag-bad">! 숫자 불일치</span>`) +       // 눈에 띄는 경고는 이 둘만 (D-036)
      (i.interpretation === "unsupported" ? `<span class="tag tag-bad" title="${esc(i.interpretation_reason || "")}">! 해석 확인 안 됨</span>` : "") +
      (i.written_by === "code-fallback" ? `<span class="tag tag-code" title="AI 문장의 숫자가 맞지 않아 코드가 쓴 기본 문장으로 바꿈 (D-B18)">코드 정리</span>` : "");
    const ev = pickEvidence(i.evidence_doc_ids || []).map((id) => {
      const d = S.R.docs[id], href = docHref(d);
      return `<li>${href ? `<a href="${esc(href)}" target="_blank" rel="noopener">${esc(d.title)}</a>` : esc(d.title)} <span class="subtle">· ${(SRC[d.document_class] || {}).name || ""} ${esc(d.date || d.year || "")}</span></li>`;
    });
    const details = (i.details || []).map((x) => `<li>${esc(x)}</li>`);
    if (hr.status === "approved" && hr.note) details.push(`<li class="subtle">사람 검토 메모: ${esc(hr.note)}</li>`);
    return `<div class="insight ai-surface">${tags ? `<div class="i-head">${tags}</div>` : ""}<p class="i-title">${esc(i.text)}</p>` +
      `<details><summary>자세히</summary><ul>${details.join("")}</ul>` +
      (ev.length ? `<div class="ev"><span class="subtle">대표 근거 글</span><ul>${ev.join("")}</ul></div>` : "") +
      `</details></div>`;
  }).join("") || `<p class="empty">인사이트 문장이 없습니다.</p>`;
}

// ---------- 탭 2: 하위 주제 지도 (지도/목록) ----------
function openMap(k) { S.mapSel = k; showTab("map"); }
function selectTopic(k) { S.mapSel = k; renderMap(); }
// 크기 그룹: 문서 수 순위로 상위 30% / 중간 40% / 하위 30% (사용자 결정, 이름 표시 체크에 씀)
function sizeGroups(rows) {
  const order = rows.slice().sort((a, b) => b.n - a.n), n = order.length;
  const nb = Math.max(1, Math.round(n * 0.3)), nm = Math.round(n * 0.4);
  const g = {};
  order.forEach((r, i) => (g[r.topic] = i < nb ? "big" : i < nb + nm ? "mid" : "small"));
  return g;
}
function renderMap() {
  const v = V();
  if (S.mapSel !== null && !row(S.mapSel)) S.mapSel = null;
  $$("[data-view]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.view === S.view));
  $$(".label-row input[data-size]").forEach((i) => (i.checked = S.sizes[i.dataset.size]));
  $(".label-row").hidden = S.view !== "map";
  $("#map").hidden = S.view !== "map";
  $("#topic-list").hidden = S.view !== "list";
  const sideOn = S.mapSel !== null;   // 지도 읽는 법은 팝업으로 (12/16)
  $("#map-side").hidden = !sideOn;
  $("#map-layout").classList.toggle("with-side", sideOn);
  renderSide();
  if (S.view === "list") { renderList(); return; }
  drawMap();
}
function renderList() {
  const v = V(), maxN = Math.max(...v.rows.map((r) => r.n), 1);
  $("#summary-table").innerHTML = `<thead><tr><th class="r">#</th><th>하위 주제</th><th class="r">문서 수</th><th class="r">비중</th><th class="c">최근 5년 변화</th></tr></thead><tbody>` +
    v.rows.map((r, i) => `<tr data-topic="${r.topic}" class="${r.topic === S.mapSel ? "sel" : ""}"><td class="r subtle">${i + 1}</td>` +
      `<td>${esc(r.name)}${r.name_verified ? "" : ` <span class="tag tag-bad" title="토픽 이름 검사를 통과하지 못함">! 이름 미검증</span>`}${heavy(r)}</td>` +
      `<td class="r"><span class="bar-cell"><span class="bar" style="width:${Math.max(2, (r.n / maxN) * 80)}px"></span>${r.n}</span></td>` +
      `<td class="r">${pct(r.share)}</td><td class="c">${chg(r.change)}</td></tr>`).join("") + "</tbody>";
  $$("#summary-table tbody tr").forEach((tr) => tr.addEventListener("click", () => selectTopic(+tr.dataset.topic)));
  $("#summary-note").textContent = `문서 수가 많은 순. 비중 = 관련 문서 중 이 하위 주제를 주로 다룬 문서의 비율 (한 문서 한 하위 주제, 분모에 미분류 포함). ` +
    `최근 5년 변화 = 연도별 비중의 추세 검정(하위 주제 여러 개를 함께 보므로 보정한 q < 0.05)이 뚜렷하면 증가·감소, 아니면 일정(뚜렷한 증감이 확인되지 않음). 태그에 마우스를 올리면 처음·마지막 해 비중이 보입니다.`;
  $("#map-note").textContent = "";
}
// 원끼리 겹치지 않게 밀어내기: 가까운 하위 주제는 가까이 두되, 원이 서로 닿지 않을 만큼만 옮긴다.
// 지도 위치는 원래 대략적인 거리만 의미가 있어(이 지도 설명 참고) 조금 옮겨도 해석이 바뀌지 않는다.
function relax(nodes, W, H, pad, gap = 20) {   // 간격은 이름이 들어갈 여유까지
  for (let it = 0; it < 400; it++) {
    let moved = false;
    for (let i = 0; i < nodes.length; i++) for (let j = i + 1; j < nodes.length; j++) {
      const a = nodes[i], b = nodes[j];
      let dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy);
      const need = a.r + b.r + gap;
      if (d >= need) continue;
      if (d < 1e-6) { dx = Math.cos(i + j); dy = Math.sin(i + j); d = 1; }
      const push = (need - d) / 2, ux = dx / d, uy = dy / d;
      a.x -= ux * push; a.y -= uy * push; b.x += ux * push; b.y += uy * push; moved = true;
    }
    for (const n of nodes) { n.x = Math.min(W - pad - n.r, Math.max(pad + n.r, n.x)); n.y = Math.min(H - pad - n.r, Math.max(pad + n.r, n.y)); }
    if (!moved) break;
  }
}
function drawMap() {
  const v = V();
  const box = $("#map");
  box.innerHTML = "";
  const W = Math.max(340, box.clientWidth), pad = 16;
  let H = 600;
  const maxN = Math.max(...v.rows.map((r) => r.n), 1);
  // 원 크기: 원 넓이 합이 지도 넓이의 약 24%가 되게 (하위 주제 수와 화면 폭에 맞춰 키움, 넓이 ∝ 문서 수)
  const rMax = Math.max(30, Math.min(84, Math.sqrt((0.24 * W * H) / (Math.PI * v.rows.reduce((a, r) => a + r.n / maxN, 0)))));
  const rad = (n) => Math.max(9, rMax * Math.sqrt(n / maxN));
  const C = new Map(S.R.coords.map((c) => [c.topic, c]));
  const groups = sizeGroups(v.rows);
  let nodes, clustered = false;
  if (C.size) {
    // 위치: 좌표를 그대로 늘이면 멀리 떨어진 하위 주제 하나 때문에 나머지가 한쪽에 몰린다 →
    // 선형 위치와 순위 위치를 반씩 섞어 고르게 편다 (순서·이웃 관계는 유지, 거리는 대략적).
    const pts = v.rows.filter((r) => C.has(r.topic)).map((r) => ({ row: r, c: C.get(r.topic) }));
    const spread = (key) => {
      const vals = pts.map((p) => p.c[key]), lo = Math.min(...vals), hi = Math.max(...vals);
      const order = pts.map((p, i) => i).sort((a, b) => vals[a] - vals[b]), rank = new Array(pts.length);
      order.forEach((k, i) => (rank[k] = pts.length > 1 ? i / (pts.length - 1) : 0.5));
      return vals.map((x, i) => 0.5 * ((x - lo) / (hi - lo || 1)) + 0.5 * rank[i]);
    };
    const ux = spread("x"), uy = spread("y");
    const ix = pad + rMax * 0.8, iy = pad + rMax * 0.7;
    nodes = pts.map((p, i) => ({ r: rad(p.row.n), row: p.row, x: ix + ux[i] * (W - 2 * ix), y: iy + (1 - uy[i]) * (H - 2 * iy) }));
    relax(nodes, W, H, pad, 20);
    clustered = true;
    $("#map-note").textContent = "원 크기 = 문서 수(넓이 비례). 가까울수록 글의 내용이 비슷합니다 — 가로·세로 축 자체에는 의미가 없습니다. 옅은 바탕 = 지도에서 가까이 모인 주제군." +
      (v.rows.some((r) => r.borderline_heavy) ? " 점선 원 = 경계 위주(관련성 판정이 '경계'인 문서가 많아 해석 주의)." : "");
  } else {
    // 좌표가 아직 없으면(토픽 결과에 coords.csv 없음) 크기 순으로 줄지어 놓는다 — 거리에는 의미 없음
    nodes = []; let x = pad, y = pad + rMax, lineH = 0;
    v.rows.forEach((r) => { const rr = rad(r.n), d = 2 * rr + 24; if (x + d > W - pad) { x = pad; y += lineH + 34; lineH = 0; } nodes.push({ r: rr, row: r, x: x + d / 2, y }); x += d; lineH = Math.max(lineH, 2 * rr); });
    H = Math.max(H, y + lineH / 2 + 50);
    $("#map-note").textContent = "원 크기 = 문서 수(넓이 비례). 이 결과에는 지도 좌표(coords.csv)가 없어 크기 순으로만 늘어놓았습니다 — 위치에는 의미가 없습니다.";
  }
  const svg = el("svg", { width: W, height: H, role: "img", "aria-label": "하위 주제 지도" }, box);
  svg.addEventListener("click", (e) => { if ((e.target === svg || e.target.dataset.bg) && S.mapSel !== null) { S.mapSel = null; renderMap(); } });   // 빈 곳을 누르면 선택 해제
  // 주제군 바탕: 원 가장자리끼리 46px 안이면 같은 무리(단일 연결). 2개 이상 모인 무리만 흐린 바탕을 깐다.
  if (clustered) {
    const parent = nodes.map((_, i) => i), find = (i) => (parent[i] === i ? i : (parent[i] = find(parent[i])));
    nodes.forEach((a, i) => nodes.forEach((b, j) => { if (j > i && Math.hypot(a.x - b.x, a.y - b.y) - a.r - b.r < 46) parent[find(i)] = find(j); }));
    const fam = {}; nodes.forEach((n, i) => (fam[find(i)] = fam[find(i)] || []).push(n));
    const defs = el("defs", {}, svg), f = el("filter", { id: "blob", x: "-20%", y: "-20%", width: "140%", height: "140%" }, defs);
    el("feGaussianBlur", { stdDeviation: 14 }, f);
    Object.values(fam).filter((m) => m.length > 1).forEach((m) => {
      const g = el("g", { filter: "url(#blob)", opacity: 0.55 }, svg);
      m.forEach((n) => el("circle", { cx: n.x, cy: n.y, r: n.r + 30, fill: "#ece7ff", "data-bg": 1 }, g));
    });
  }
  const tip = tipBox(box);
  nodes.sort((a, b) => b.r - a.r);   // 큰 원을 먼저 그려 작은 원이 위에 오게
  for (const nd of nodes) {
    const r = nd.row, on = r.topic === S.mapSel, lit = on || S.sizes[groups[r.topic]];   // 체크한 크기 그룹 = 옅은 보라, 아니면 회색
    const g = el("g", { style: "cursor:pointer" }, svg);
    el("circle", { cx: nd.x, cy: nd.y, r: nd.r, fill: on ? "var(--violet)" : lit ? "var(--lavender)" : "#e2e2e8",
      "fill-opacity": on ? 0.95 : lit ? (r.borderline_heavy ? 0.5 : 0.92) : 0.45,
      stroke: on ? "var(--ink)" : r.borderline_heavy ? "var(--warn-fg)" : "var(--surface)", "stroke-width": on || r.borderline_heavy ? 1.8 : 1.5,
      "stroke-dasharray": r.borderline_heavy ? "4 3" : "none" }, g);
    if (nd.r >= 20) el("text", { x: nd.x, y: nd.y + 4, "text-anchor": "middle", "font-size": nd.r >= 40 ? 13 : 11, "pointer-events": "none",
      fill: on ? "#fff" : lit ? "var(--ink-muted)" : "var(--ink-subtle)", "font-variant-numeric": "tabular-nums" }, g).textContent = r.n;
    g.addEventListener("click", () => selectTopic(r.topic));
    g.addEventListener("mouseenter", () => {
      tip.textContent = `${r.name} · ${r.n}건 · ${pct(r.share)} · 최근 5년 ${r.change.label}`;
      tip.hidden = false;
      // 지도 틀 밖으로 잘리지 않게: 위쪽 원은 원 아래에, 좌우 끝에서는 안쪽으로 밀어 넣는다
      const below = nd.y - nd.r - tip.offsetHeight - 12 < 0;
      tip.style.transform = below ? "translate(-50%, 10px)" : "translate(-50%, calc(-100% - 10px))";
      tip.style.top = (below ? nd.y + nd.r : nd.y - nd.r) + "px";
      const half = tip.offsetWidth / 2 + 6;
      tip.style.left = Math.min(Math.max(nd.x, half), W - half) + "px";
    });
    g.addEventListener("mouseleave", () => (tip.hidden = true));
  }
  // 이름: 고른 크기 그룹과 선택한 하위 주제만. 원 아래·위·오른쪽·왼쪽 중 다른 이름과 겹치지 않는 자리에.
  const placed = [];
  // 이름 상자가 다른 이름이나 (자기 원이 아닌) 원을 가리지 않게
  const hitsCircle = (b, self) => nodes.some((nd) => nd !== self &&
    Math.hypot(nd.x - Math.max(b.x0, Math.min(nd.x, b.x1)), nd.y - Math.max(b.y0, Math.min(nd.y, b.y1))) < nd.r - 2);
  const fits = (b, self, loose) => b.x0 >= 2 && b.x1 <= W - 2 && b.y0 >= 2 && b.y1 <= H - 2 &&
    !placed.some((o) => b.x0 < o.x1 && o.x0 < b.x1 && b.y0 < o.y1 && o.y0 < b.y1) && (loose || !hitsCircle(b, self));
  const want = nodes.filter((nd) => nd.row.topic === S.mapSel || S.sizes[groups[nd.row.topic]])
    .sort((a, b) => (b.row.topic === S.mapSel) - (a.row.topic === S.mapSel) || b.r - a.r);
  let hidden = 0;
  for (const nd of want) {
    const r = nd.row, on = r.topic === S.mapSel, w = r.name.length * 12.2 + 4, h = 15;
    const cands = [
      { x: nd.x, y: nd.y + nd.r + 13, a: "middle" }, { x: nd.x, y: nd.y - nd.r - 5, a: "middle" },
      { x: nd.x + nd.r + 5, y: nd.y + 4, a: "start" }, { x: nd.x - nd.r - 5, y: nd.y + 4, a: "end" },
      { x: nd.x + nd.r * 0.7 + 4, y: nd.y + nd.r * 0.7 + 12, a: "start" }, { x: nd.x - nd.r * 0.7 - 4, y: nd.y + nd.r * 0.7 + 12, a: "end" },
      { x: nd.x + nd.r * 0.7 + 4, y: nd.y - nd.r * 0.7 - 4, a: "start" }, { x: nd.x - nd.r * 0.7 - 4, y: nd.y - nd.r * 0.7 - 4, a: "end" },
    ].map((c) => ({ ...c, b: { x0: c.a === "middle" ? c.x - w / 2 : c.a === "start" ? c.x : c.x - w, y0: c.y - h + 3, y1: c.y + 4 } }))
     .map((c) => ({ ...c, b: { ...c.b, x1: c.b.x0 + w } }));
    // 먼저 원을 가리지 않는 자리, 없으면 다른 이름과만 겹치지 않는 자리(글자에 흰 테두리가 있어 원 위에서도 읽힘)
    let c = cands.find((k) => fits(k.b, nd)) || cands.find((k) => fits(k.b, nd, true));
    if (!c && on) c = cands[0];
    if (!c) { hidden++; continue; }
    placed.push(c.b);
    el("text", { x: c.x, y: c.y, "text-anchor": c.a, "font-size": 12.5, "font-weight": on ? 500 : 400, fill: on ? "var(--ink)" : "var(--ink-muted)", "pointer-events": "none",
      "paint-order": "stroke", stroke: "var(--surface)", "stroke-width": 3, "stroke-linejoin": "round" }, svg).textContent = r.name;
  }
  if (hidden) $("#map-note").textContent += ` 자리가 없어 이름 ${hidden}개를 숨겼습니다 — 원에 마우스를 올리면 보입니다.`;
}
const EXPLAIN = () => `<div class="explain"><div class="side-head"><h3>토픽 모델링을 통해 추출한 주제들 간의 관계를 직관적으로 파악할 수 있는 2차원 지도</h3><button class="x-btn" id="explain-x" aria-label="닫기">✕</button></div>
  <p>지도 위의 각 점은 하나의 토픽을 나타내며, 토픽 간의 거리는 주제의 의미적 유사성을 반영한다. 서로 가까이 위치한 토픽일수록 유사한 내용을 다루고 있으며, 멀리 떨어져 있을수록 상대적으로 이질적인 내용을 다룬다. 이를 통해 개별 토픽의 내용을 넘어, 어떤 주제들이 서로 밀접하게 연결되어 있고 어떠한 주제군을 형성하는지, 나아가 전체 담론이 어떠한 구조를 이루고 있는지를 한눈에 파악할 수 있다.</p>
  <p>가로축과 세로축은 고차원의 의미 공간을 2차원으로 축소하는 과정에서 생성된 좌표축으로, 각 축 자체는 특정한 의미를 갖지 않는다. 따라서 지도의 절대적인 위치나 방향보다는 토픽 간의 상대적인 거리와 군집을 중심으로 해석해야 한다.</p></div>`;
function renderSide() {
  const side = $("#map-side");
  side.scrollTop = 0;
  const r = S.mapSel !== null ? row(S.mapSel) : null;
  if (!r) {
    side.innerHTML = "";
    return;
    return;
  }
  const ss = r.single_source;
  // 대표 문서는 하위 주제 단위로 뽑힌 것이라, 이 탭에서 고른 출처의 글만 보여 준다
  const ids = r.representative_doc_ids.filter((id) => !S.R.docs[id] || V().sources.includes(S.R.docs[id].document_class));
  const docs = ids.map((id) => {
    const d = S.R.docs[id];
    if (!d) return `<li><div class="t subtle">${esc(id)}</div><div class="m">제목을 찾지 못했습니다 (말뭉치 경로 확인)</div></li>`;
    const href = docHref(d);
    const s = SRC[d.document_class] || { name: d.document_class, color: "var(--ink-subtle)" };
    const j = d.judgment === "borderline" ? ` <span class="tag tag-warn">판정: 경계</span>` : "";
    return `<li><div class="t">${href ? `<a href="${esc(href)}" target="_blank" rel="noopener">${esc(d.title)}</a>` : esc(d.title)}</div>` +
      `<div class="m"><span class="ldot" style="background:${s.color};margin:0"></span>${s.name} · ${esc(d.date || d.year)}${j}</div></li>`;
  }).join("");
  side.innerHTML = `<div class="side-head"><h3>${esc(r.name)}</h3><button class="x-btn" id="side-x" aria-label="닫기">✕</button></div>` +
    (r.name_verified ? "" : `<span class="tag tag-bad">! 이름 미검증</span>`) +
    (r.borderline_heavy ? `<p class="note">경계 위주: 이 하위 주제 문서의 ${pct(r.borderline_share, 0)}가 관련성 판정에서 '경계'였습니다. 주제와의 관련이 약한 문서가 많아 해석에 주의하세요.</p>` : "") +
    (r.description ? `<p class="desc">${esc(r.description)}</p>` : "") +
    `<div class="kw">${r.keywords.map((k) => `<span>${esc(k)}</span>`).join("")}</div>` +
    `<dl><dt>문서 수</dt><dd>${r.n}건 (${pct(r.share)})</dd><dt>최근 5년 변화</dt><dd>${chg(r.change)}</dd>` +
    (ss && V().sources.length > 1 ? `<dt>출처 구성</dt><dd>${SRC[ss.source].name} ${pct(ss.ratio, 0)}</dd>` : "") + `</dl>` +
    `<button class="btn btn-secondary btn-sm" id="side-trend">시간에 따른 변화에서 보기</button>` +
    `<h4>실제 글 (대표 문서 ${ids.length}건${ids.length < r.representative_doc_ids.length ? ` · 고른 출처만, 전체 ${r.representative_doc_ids.length}건` : ""})</h4>` +
    `<ul class="doclist">${docs || `<li class="empty">고른 출처에는 이 하위 주제의 대표 문서가 없습니다.</li>`}</ul>`;
  $("#side-x").addEventListener("click", () => { S.mapSel = null; renderMap(); });
  $("#side-trend").addEventListener("click", () => { addTrend(r.topic); showTab("trend"); });
}

// ---------- 탭 3: 시간에 따른 변화 ----------
function addTrend(k) {
  if (S.trend.includes(k)) return;
  if (S.trend.length >= 4) { const old = S.trend.shift(); delete S.slot[old]; }   // 네 개까지 (색 구분을 검증한 개수)
  const used = new Set(S.trend.map((t) => S.slot[t]));
  S.slot[k] = [0, 1, 2, 3].find((i) => !used.has(i));
  S.trend.push(k);
}
function renderTrend() {
  const v = V();
  if (!S.trend.length) v.rows.slice(0, 3).forEach((r) => addTrend(r.topic));
  const rest = v.rows.filter((r) => !S.trend.includes(r.topic));
  $("#trend-chips").innerHTML = S.trend.map((k) => `<span class="chip on"><span class="sw" style="background:${TOPIC_COLORS[S.slot[k]]}"></span>${esc(row(k)?.name)}` +
    `<span class="x" role="button" tabindex="0" aria-label="빼기" data-k="${k}">✕</span></span>`).join("") +
    (rest.length ? `<select class="chip add" id="trend-add" aria-label="하위 주제 추가 (최대 4개)" ${S.trend.length >= 4 ? "disabled" : ""}><option value="">${S.trend.length >= 4 ? "최대 4개 — 하나를 빼면 추가할 수 있어요" : `+ 하위 주제 추가 (${S.trend.length}/4, 최대 4개)`}</option>` +
      rest.map((r) => `<option value="${r.topic}">${esc(r.name)}</option>`).join("") + `</select>` : "");
  $$("#trend-chips .x").forEach((x) => x.addEventListener("click", () => { const k = +x.dataset.k; S.trend = S.trend.filter((t) => t !== k); delete S.slot[k]; renderTrend(); }));
  $("#trend-add")?.addEventListener("change", (e) => { if (e.target.value !== "") { addTrend(+e.target.value); renderTrend(); } });
  $$("[data-metric]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.metric === S.metric));
  $("#show-band").checked = S.band; $("#show-band").disabled = S.metric !== "share";

  const box = $("#trend");
  box.innerHTML = "";
  if (!S.trend.length) { box.innerHTML = `<p class="empty">하위 주제를 하나 이상 추가해 주세요.</p>`; return; }
  const isShare = S.metric === "share";
  const val = (c) => (isShare ? c.share : c.n);
  const W = Math.max(340, box.clientWidth), H = 340, m = { l: 48, r: 170, t: 12, b: 46 };
  const ys = v.years;
  const top = Math.max(...S.trend.flatMap((k) => series(k).map((c) => (isShare && S.band ? c.hi : val(c)))), isShare ? 0.05 : 5);
  const step = isShare ? (top > 0.3 ? 0.1 : 0.05) : Math.max(5, Math.ceil(top / 5 / 5) * 5);
  const yMax = Math.ceil(top / step) * step;
  const x = (y) => m.l + (ys.indexOf(y) / (ys.length - 1)) * (W - m.l - m.r);
  const y = (val_) => H - m.b - (Math.max(0, val_) / yMax) * (H - m.t - m.b);
  const svg = el("svg", { width: W, height: H, role: "img", "aria-label": "하위 주제별 연도 추이" }, box);
  for (let t = 0; t <= yMax + 1e-9; t += step) {
    el("line", { x1: m.l, x2: W - m.r, y1: y(t), y2: y(t), stroke: "var(--hairline)" }, svg);
    el("text", { x: m.l - 8, y: y(t) + 4, "text-anchor": "end", "font-size": 12, fill: "var(--ink-subtle)" }, svg).textContent = isShare ? Math.round(t * 100) + "%" : t;
  }
  ys.forEach((yr) => {
    el("text", { x: x(yr), y: H - 24, "text-anchor": "middle", "font-size": 12, fill: "var(--ink-subtle)" }, svg).textContent = yr;
    const t = v.year_total[yr], few = t < S.R.rules.min_year_total;   // 그 해 전체 문서 수
    el("text", { x: x(yr), y: H - 6, "text-anchor": "middle", "font-size": 11, fill: few ? "var(--warn-fg)" : "var(--ink-subtle)" }, svg).textContent = `${t}건${few ? " (적음)" : ""}`;
  });
  const ends = [];
  for (const k of S.trend) {
    const color = TOPIC_COLORS[S.slot[k]], pts = series(k);
    if (isShare && S.band) {
      const up = pts.map((c) => `${x(c.year)},${y(c.hi)}`), lo = pts.slice().reverse().map((c) => `${x(c.year)},${y(c.lo)}`);
      el("polygon", { points: up.concat(lo).join(" "), fill: color, "fill-opacity": 0.1 }, svg);
    }
    for (let i = 1; i < pts.length; i++) {   // 표본 작은 칸과 이어지는 선은 점선 (D-B10)
      const a = pts[i - 1], b = pts[i];
      el("line", { x1: x(a.year), y1: y(val(a)), x2: x(b.year), y2: y(val(b)), stroke: color, "stroke-width": 2, "stroke-linecap": "round", "stroke-dasharray": a.small || b.small ? "4 4" : "none", "stroke-opacity": a.small || b.small ? 0.6 : 1 }, svg);
    }
    pts.forEach((c) => el("circle", { cx: x(c.year), cy: y(val(c)), r: 4.5, fill: c.small ? "var(--surface)" : color, stroke: c.small ? color : "var(--surface)", "stroke-width": 2 }, svg));
    const last = pts[pts.length - 1], nm = row(k)?.name || "";
    ends.push({ y: y(val(last)), text: (nm.length > 10 ? nm.slice(0, 10) + "…" : nm) + " " + (isShare ? pct(last.share) : last.n) });
  }
  ends.sort((a, b) => a.y - b.y);
  for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 15) ends[i].y = ends[i - 1].y + 15;
  ends.forEach((e) => (el("text", { x: W - m.r + 8, y: e.y + 4, "font-size": 12, fill: "var(--ink)" }, svg).textContent = e.text));
  const tip = tipBox(box);
  const guide = el("line", { y1: m.t, y2: H - m.b, stroke: "var(--ink-subtle)", "stroke-dasharray": "3 3", visibility: "hidden" }, svg);
  const colW = (W - m.l - m.r) / (ys.length - 1);
  ys.forEach((yr, i) => {
    const hit = el("rect", { x: x(yr) - colW / 2, y: m.t, width: colW, height: H - m.t - m.b, fill: "transparent" }, svg);
    hit.addEventListener("mouseenter", () => {
      guide.setAttribute("x1", x(yr)); guide.setAttribute("x2", x(yr)); guide.setAttribute("visibility", "visible");
      tip.innerHTML = `<strong>${yr}</strong> · 전체 ${v.year_total[yr]}건<br>` + S.trend.map((k) => { const c = series(k)[i];
        return `${esc(row(k)?.name)}: ${pct(c.share)} [${pct(c.lo)}, ${pct(c.hi)}] · ${c.n}건${c.small ? " · 표본 작음" : ""}`; }).join("<br>");
      tip.style.left = Math.min(Math.max(x(yr), 190), W - 190) + "px"; tip.style.top = H * 0.45 + "px"; tip.hidden = false;
    });
    hit.addEventListener("mouseleave", () => { tip.hidden = true; guide.setAttribute("visibility", "hidden"); });
  });
  const both = v.sources.length > 1;
  $("#trend-note").textContent = `빈 점·점선 = 표본 작은 칸 (그 해 전체 ${S.R.rules.min_year_total}건 미만 또는 하위 주제 ${S.R.rules.min_cell_n}건 미만, D-B10). ` +
    (isShare ? "" : "건수는 해마다 전체 문서 수가 달라 관심의 크기는 비중으로 보세요. ") +
    (both ? "합친 비중은 해마다 언론·학계 문서 구성이 달라 그 영향을 받습니다 — 한 출처에 몰린 하위 주제는 출처 체크로 따로 확인하세요." : "");
}

// ---------- 탭 4: 출처별 비교 ----------
function renderCompare() {
  const cmp = S.R.compare, data = cmp.rows;
  const box = $("#dumbbell");
  box.innerHTML = "";
  $("#compare-totals").textContent = `기간 전체 비중 (D-B10) · 언론 ${cmp.totals.news.toLocaleString()}건, 학계 ${cmp.totals.paper.toLocaleString()}건. 이 탭은 위 출처 체크와 상관없이 두 출처를 나란히 봅니다.`;
  const W = Math.max(560, box.clientWidth), rowH = 34, m = { l: 260, r: 170, t: 28, b: 6 };
  const H = m.t + data.length * rowH + m.b;
  const max = Math.max(...data.flatMap((d) => [d.news.share, d.paper.share]), 0.05);
  const step = max > 0.3 ? 0.1 : 0.05, xMax = Math.ceil(max / step) * step;
  const x = (val) => m.l + (val / xMax) * (W - m.l - m.r);
  const svg = el("svg", { width: W, height: H, role: "img", "aria-label": "하위 주제별 언론 비중과 학계 비중" }, box);
  for (let t = 0; t <= xMax + 1e-9; t += step) {
    el("line", { x1: x(t), x2: x(t), y1: m.t - 6, y2: H - m.b, stroke: "var(--hairline)" }, svg);
    el("text", { x: x(t), y: m.t - 12, "text-anchor": "middle", "font-size": 12, fill: "var(--ink-subtle)" }, svg).textContent = Math.round(t * 100) + "%";
  }
  el("text", { x: W - m.r + 36, y: m.t - 12, "font-size": 12, fill: "var(--ink-subtle)" }, svg).textContent = "언론 − 학계";
  const tip = tipBox(box);
  data.forEach((d, i) => {
    const cy = m.t + i * rowH + rowH / 2;
    el("text", { x: m.l - 12, y: cy + 4, "text-anchor": "end", "font-size": 13, fill: "var(--ink)" }, svg).textContent = d.name.length > 18 ? d.name.slice(0, 18) + "…" : d.name;
    el("line", { x1: x(d.news.share), x2: x(d.paper.share), y1: cy, y2: cy, stroke: d.clear ? "var(--ink-subtle)" : "var(--hairline)", "stroke-width": 3, "stroke-linecap": "round" }, svg);
    for (const [cls, r] of [["paper", d.paper], ["news", d.news]]) {
      const c = el("circle", { cx: x(r.share), cy, r: 6, fill: SRC[cls].color, stroke: "var(--surface)", "stroke-width": 2 }, svg);
      c.addEventListener("mouseenter", () => { tip.innerHTML = `${esc(d.name)}<br>${SRC[cls].name} ${pct(r.share)} [${pct(r.lo)}, ${pct(r.hi)}] · ${r.n}건`; tip.style.left = x(r.share) + "px"; tip.style.top = cy - 8 + "px"; tip.hidden = false; });
      c.addEventListener("mouseleave", () => (tip.hidden = true));
    }
    el("text", { x: W - m.r + 36, y: cy + 4, "font-size": 13, fill: d.clear ? "var(--ink)" : "var(--ink-subtle)" }, svg).textContent = pp(d.diff);
  });
  $("#compare-note").textContent = (cmp.from_b ? "차이와 판정은 토픽 결과의 diffs.csv (뉴컴 구간, 여러 하위 주제를 함께 보므로 BH 보정 q < 0.05면 진하게, 아니면 흐리게). " : "차이의 95% 구간(뉴컴)이 0을 포함하면 흐리게. ") +
    "주의: 뉴스와 논문은 글의 장르가 달라, 비중 차이에는 실제 관심 차이와 문체 차이가 섞여 있을 수 있습니다 (D-B11).";
}

// ---------- 실행 기록 (펼치기) ----------
async function toggleRun() {
  const panel = $("#run-panel"), btn = $("#run-btn");
  if (!panel.hidden) { panel.hidden = true; btn.setAttribute("aria-expanded", "false"); return; }
  panel.hidden = false; btn.setAttribute("aria-expanded", "true");
  if (!S.run) {
    try { S.run = await getJSON(api("/api/run")); } catch (e) { $("#run-steps").innerHTML = `<p>${esc(e.message)}</p>`; return; }
  }
  const run = S.run, s = run.summary, calls = s.api_calls || {};
  $("#run-source").textContent = (run.fake ? "가짜 실행 기록 (화면 개발용) · " : "") + run.source;
  $("#run-stats").innerHTML = [
    ["걸린 시간", `${Math.floor(s.total_sec / 60)}분 ${Math.round(s.total_sec % 60)}초`], ["비용", `$${(s.cost_usd || 0).toFixed(3)}`],
    ["LLM 호출", `${calls.llm ?? 0}회`], ["가디언 호출", `${calls.guardian ?? 0}회`],
  ].map(([l, v]) => `<div><div class="label">${l}</div><div class="value">${v}</div></div>`).join("");
  $("#run-steps").innerHTML = run.steps.map((st) => `<details><summary><span>${st.stage ? `<span style="color:var(--lavender)">${esc(st.stage)} · </span>` : ""}${esc(st.step)}</span><span class="tool-chip ${esc(st.tool)}">${esc(st.tool)}</span>` +
    `<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--lavender)">${esc(typeof st.input === "string" ? st.input : JSON.stringify(st.input))}</span>` +
    `<span class="r">${(st.ms / 1000).toFixed(1)}초</span><span class="r">${st.cost_usd ? "$" + st.cost_usd.toFixed(4) : ""}</span></summary>` +
    `<pre>${esc(JSON.stringify(st.output, null, 2))}</pre></details>`).join("");
}

// ---------- 시작 ----------
function main() {
  $$(".tabs [role=tab]").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
  $("#query-btn").addEventListener("click", toggleQuery);
  $("#run-btn").addEventListener("click", toggleRun);
  $$(".src-row input[data-src]").forEach((i) => i.addEventListener("change", (e) => {
    const t = S.src[e.target.closest(".src-row").dataset.srcFor], c = e.target.dataset.src;
    t[c] = e.target.checked;
    if (!t.news && !t.paper) { t[c] = true; e.target.checked = true; return; }   // 하나는 켜 둔다
    render();
  }));
  $$("[data-metric]").forEach((b) => b.addEventListener("click", () => { S.metric = b.dataset.metric; renderTrend(); }));
  $$("[data-view]").forEach((b) => b.addEventListener("click", () => { S.view = b.dataset.view; renderMap(); }));
  $$(".label-row input[data-size]").forEach((i) => i.addEventListener("change", (e) => { S.sizes[e.target.dataset.size] = e.target.checked; renderMap(); }));
  // 지도 읽는 법: 버튼을 누를 때만 팝업 (기본은 닫힘, 12/16 사용자 요청). ✕·Esc·바깥 클릭으로 닫기
  const em = $("#explain-modal"), closeEx = () => { em.hidden = true; };
  $("#explain-btn").addEventListener("click", () => { $("#explain-body").innerHTML = EXPLAIN(); em.hidden = false; $("#explain-x").addEventListener("click", closeEx); });
  em.addEventListener("click", (e) => { if (e.target === em) closeEx(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !em.hidden) closeEx(); });
  $("#show-band").addEventListener("change", (e) => { S.band = e.target.checked; renderTrend(); });
  let t; window.addEventListener("resize", () => { clearTimeout(t); t = setTimeout(render, 150); });
  const tab = location.hash.slice(1);
  S.tab = ["summary", "map", "trend", "compare", "data"].includes(tab) ? tab : "summary";
  showTab(S.tab);
}
main();
