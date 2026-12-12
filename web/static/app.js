// 토픽 레이더 화면. 서버가 준 숫자를 그리기만 하고 계산하지 않는다 (비율의 표시 형식만 바꾼다).
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (x, d = 1) => (x * 100).toFixed(d) + "%";
const pp = (x) => (x >= 0 ? "+" : "") + (x * 100).toFixed(1) + "%p";
const COLORS = { news: "var(--series-news)", paper: "var(--series-paper)" };
const NAMES = { news: "뉴스", paper: "논문" };
const SVGNS = "http://www.w3.org/2000/svg";

let R = null;          // /api/result
let sel = null;        // 지금 보는 하위 주제
let chosen = null;     // 고른 선택지 kind

function el(tag, attrs = {}, parent) {
  const e = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
}

async function getJSON(url, opts) {
  const r = await fetch(url, opts);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `요청 실패 (${r.status})`);
  return j;
}

// ---------- 1 결론 ----------
function renderConclusion() {
  const c = R.conclusion;
  $("#conclusion").innerHTML = `<p class="headline">${esc(c.lines[0])}</p>` + c.lines.slice(1).map((l) => `<p>${esc(l)}</p>`).join("");
  $("#stats").innerHTML = c.stats.map((s) => `<div class="stat"><div class="label">${esc(s.label)}</div><div class="value">${esc(s.value)}</div></div>`).join("");
  $("#source").innerHTML = (R.fake ? `<span class="tag tag-fake">! 가짜 데이터 (화면 개발용)</span> ` : "") + `<span class="caption">${esc(R.source)}</span>`;
}

// ---------- 2 근거: 추이 ----------
function series(cls, topic) {
  return R.shares.filter((r) => r.document_class === cls && r.topic === topic).sort((a, b) => a.period - b.period);
}

function renderTrend() {
  const box = $("#trend");
  box.innerHTML = "";
  const name = R.topics.find((t) => t.topic === sel)?.name ?? "";
  $("#trend-title").textContent = `'${name}' 비중 추이`;
  const W = Math.max(320, box.clientWidth), H = 260, m = { l: 44, r: 92, t: 12, b: 28 };
  const data = { news: series("news", sel), paper: series("paper", sel) };
  const years = [...new Set(R.shares.map((r) => r.period))].sort();
  const top = Math.max(...Object.values(data).flat().map((r) => r.share + 1.96 * r.se), 0.05);
  const yMax = Math.ceil(top * 20) / 20;  // 5%p 단위로 올림
  const x = (y) => m.l + (years.indexOf(y) / (years.length - 1)) * (W - m.l - m.r);
  const y = (v) => H - m.b - (Math.max(0, v) / yMax) * (H - m.t - m.b);
  const svg = el("svg", { width: W, height: H, role: "img", "aria-label": `${name} 뉴스·논문 비중 추이` }, box);

  for (let v = 0; v <= yMax + 1e-9; v += 0.05) {
    el("line", { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), stroke: "var(--hairline)" }, svg);
    el("text", { x: m.l - 8, y: y(v) + 4, "text-anchor": "end", "font-size": 12, fill: "var(--ink-subtle)" }, svg).textContent = Math.round(v * 100) + "%";
  }
  years.forEach((yr) => {
    el("text", { x: x(yr), y: H - 8, "text-anchor": "middle", "font-size": 12, fill: "var(--ink-subtle)" }, svg).textContent = yr;
  });

  let small = false;
  const ends = [];
  for (const cls of ["news", "paper"]) {
    const pts = data[cls];
    const upper = pts.map((r) => `${x(r.period)},${y(r.share + 1.96 * r.se)}`);
    const lower = pts.slice().reverse().map((r) => `${x(r.period)},${y(r.share - 1.96 * r.se)}`);
    el("polygon", { points: upper.concat(lower).join(" "), fill: COLORS[cls], "fill-opacity": 0.12 }, svg);
    el("polyline", { points: pts.map((r) => `${x(r.period)},${y(r.share)}`).join(" "), fill: "none", stroke: COLORS[cls], "stroke-width": 2, "stroke-linejoin": "round" }, svg);
    for (const r of pts) {
      const few = r.total < R.min_total;
      small ||= few;
      el("circle", { cx: x(r.period), cy: y(r.share), r: 4.5, fill: few ? "var(--surface)" : COLORS[cls], stroke: few ? COLORS[cls] : "var(--surface)", "stroke-width": 2 }, svg);
    }
    const last = pts[pts.length - 1];
    ends.push({ cls, y: y(last.share), text: `${NAMES[cls]} ${pct(last.share)}` });
  }
  // 끝 라벨이 겹치지 않게 벌린다
  ends.sort((a, b) => a.y - b.y);
  if (ends[1].y - ends[0].y < 16) { const mid = (ends[0].y + ends[1].y) / 2; ends[0].y = mid - 8; ends[1].y = mid + 8; }
  for (const e of ends) {
    el("text", { x: W - m.r + 10, y: e.y + 4, "font-size": 13, fill: "var(--ink)" }, svg).textContent = e.text;
  }
  $("#small-note").textContent = small ? `○ 빈 점 = 문서 ${R.min_total}건 미만인 해 (표본 적음)` : "";

  // 마우스를 올리면 그 해의 두 값과 구간
  const tip = document.createElement("div");
  tip.className = "tip"; tip.hidden = true; box.appendChild(tip);
  const guide = el("line", { y1: m.t, y2: H - m.b, stroke: "var(--ink-subtle)", "stroke-dasharray": "3 3", visibility: "hidden" }, svg);
  const step = (W - m.l - m.r) / (years.length - 1);
  years.forEach((yr) => {
    const hit = el("rect", { x: x(yr) - step / 2, y: m.t, width: step, height: H - m.t - m.b, fill: "transparent" }, svg);
    hit.addEventListener("mouseenter", () => {
      guide.setAttribute("x1", x(yr)); guide.setAttribute("x2", x(yr)); guide.setAttribute("visibility", "visible");
      const lines = ["news", "paper"].map((c) => {
        const r = data[c].find((d) => d.period === yr);
        return `${NAMES[c]} ${pct(r.share)} (±${(1.96 * r.se * 100).toFixed(1)}%p) · ${r.n}/${r.total}건`;
      });
      tip.innerHTML = `<strong>${yr}</strong><br>${lines.map(esc).join("<br>")}`;
      tip.style.left = x(yr) + "px"; tip.style.top = m.t + 110 + "px"; tip.hidden = false;
    });
    hit.addEventListener("mouseleave", () => { tip.hidden = true; guide.setAttribute("visibility", "hidden"); });
  });
}

// ---------- 2 근거: 지도 ----------
function renderMap() {
  const box = $("#map");
  box.innerHTML = "";
  const W = Math.max(280, box.clientWidth), H = 260, pad = 28;
  const xs = R.coords.map((c) => c.x), ys = R.coords.map((c) => c.y);
  const sx = (v) => pad + ((v - Math.min(...xs)) / (Math.max(...xs) - Math.min(...xs) || 1)) * (W - 2 * pad - 110);
  const sy = (v) => H - pad - ((v - Math.min(...ys)) / (Math.max(...ys) - Math.min(...ys) || 1)) * (H - 2 * pad);
  const maxSize = Math.max(...R.topics.map((t) => t.size));
  const svg = el("svg", { width: W, height: H, role: "img", "aria-label": "하위 주제 지도" }, box);
  const tip = document.createElement("div");
  tip.className = "tip"; tip.hidden = true; box.appendChild(tip);
  const placed = [];  // 이름 라벨이 겹치면 아래로 비켜 놓는다
  const labelY = (lx, ly, w) => {
    let yy = ly;
    while (placed.some((b) => lx < b.x + b.w && b.x < lx + w && Math.abs(yy - b.y) < 15)) yy += 15;
    placed.push({ x: lx, y: yy, w });
    return yy;
  };
  const order = R.coords.slice().sort((a, b) => b.y - a.y);
  for (const c of order) {
    const t = R.topics.find((d) => d.topic === c.topic);
    if (!t) continue;
    const on = c.topic === sel;
    const r = 6 + 14 * Math.sqrt(t.size / maxSize);
    const g = el("g", { style: "cursor:pointer" }, svg);
    el("circle", { cx: sx(c.x), cy: sy(c.y), r, fill: on ? "var(--violet)" : "#b3b3b3", "fill-opacity": on ? 1 : 0.7, stroke: "var(--surface)", "stroke-width": 2 }, g);
    el("text", { x: sx(c.x) + r + 4, y: labelY(sx(c.x) + r + 4, sy(c.y) + 4, t.name.length * 12), "font-size": 12, "font-weight": on ? 500 : 400, fill: on ? "var(--ink)" : "var(--ink-muted)" }, g).textContent = t.name;
    g.addEventListener("click", () => select(c.topic));
    g.addEventListener("mouseenter", () => {
      tip.textContent = `${t.name} · 문서 ${t.size}건`;
      tip.style.left = sx(c.x) + "px"; tip.style.top = sy(c.y) - r + "px"; tip.hidden = false;
    });
    g.addEventListener("mouseleave", () => (tip.hidden = true));
  }
}

// ---------- 2 근거: 표 ----------
function changeCell(c) {
  const flag = c.clear ? "" : ` <span class="tag tag-warn" title="95% 구간이 0을 포함">불확실</span>`;
  return `<span class="subtle">${pct(c.from)} → ${pct(c.to)}</span> <strong>${pp(c.diff)}</strong>${flag}`;
}

function renderTable() {
  const w = R.windows;
  const rows = R.rows.slice().sort((a, b) => b.news.diff - a.news.diff);
  $("#topic-table").innerHTML =
    `<thead><tr><th>하위 주제 <span class="tag tag-ai" style="font-size:11px">이름은 AI</span></th><th class="r">문서 수</th>` +
    `<th class="r">뉴스 ${w.news.start}→${w.news.end}</th><th class="r">논문 ${w.paper.start}→${w.paper.end}</th></tr></thead><tbody>` +
    rows.map((r) => `<tr data-topic="${r.topic}" class="${r.topic === sel ? "sel" : ""}">` +
      `<td>${esc(r.name)}${r.name_verified ? "" : ` <span class="tag tag-bad" title="토픽 이름 검사를 통과하지 못함">! 이름 미검증</span>`}</td>` +
      `<td class="r">${r.size}</td><td class="r">${changeCell(r.news)}</td><td class="r">${changeCell(r.paper)}</td></tr>`).join("") + "</tbody>";
  $("#topic-table").querySelectorAll("tbody tr").forEach((tr) => tr.addEventListener("click", () => select(+tr.dataset.topic)));
  const out = R.shares.filter((r) => r.topic === -1);
  const avg = (c) => { const s = out.filter((r) => r.document_class === c); return s.reduce((a, r) => a + r.n, 0) / s.reduce((a, r) => a + r.total, 0); };
  $("#table-note").textContent = `시작 연도는 문서가 ${R.min_total}건 이상인 첫 해. '불확실' = 변화의 95% 구간이 0을 포함. ` +
    `미분류 문서(어느 하위 주제에도 묶이지 않음): 뉴스 ${pct(avg("news"))}, 논문 ${pct(avg("paper"))} — 비중의 분모에 포함 (D-B03).`;
}

function select(topic) {
  sel = topic;
  renderTrend(); renderMap(); renderTable();
}

// ---------- 3 해석 ----------
function renderInsights() {
  $("#insights").innerHTML = R.insights.map((i) => `<div class="insight ai-surface">` +
    (i.verified ? `<span class="tag tag-ok">✓ 숫자 대조 통과</span>` : `<span class="tag tag-bad">! 숫자 불일치 — 근거 표와 다름, 믿지 마세요</span>`) +
    `<p>${esc(i.text)}</p><div class="nums">문장 속 숫자: ${i.numbers.map((n) => esc(n)).join(", ")}</div></div>`).join("") ||
    `<p class="empty">인사이트 문장이 없습니다.</p>`;
}

// ---------- 실행 기록 ----------
async function loadRun() {
  try {
    const run = await getJSON("/api/run");
    const s = run.summary, calls = s.api_calls || {};
    $("#run-source").textContent = (run.fake ? "가짜 실행 기록 (화면 개발용) · " : "") + run.source;
    const min = Math.floor(s.total_sec / 60), sec = Math.round(s.total_sec % 60);
    $("#run-stats").innerHTML = [
      ["걸린 시간", `${min}분 ${sec}초`], ["비용", `$${s.cost_usd.toFixed(3)}`],
      ["LLM 호출", `${calls.llm ?? 0}회`], ["가디언 호출", `${calls.guardian ?? 0}회`],
    ].map(([l, v]) => `<div><div class="label">${l}</div><div class="value">${v}</div></div>`).join("");
    $("#run-steps").innerHTML = run.steps.map((st) => `<details><summary>` +
      `<span>${esc(st.step)}</span><span class="tool-chip ${esc(st.tool)}">${esc(st.tool)}</span>` +
      `<span class="subtle" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--lavender)">${esc(st.input)}</span>` +
      `<span class="r">${(st.ms / 1000).toFixed(1)}초</span><span class="r">${st.cost_usd ? "$" + st.cost_usd.toFixed(4) : ""}</span>` +
      `</summary><pre>${esc(JSON.stringify(st.output, null, 2))}</pre></details>`).join("");
  } catch (e) {
    $("#run-steps").innerHTML = `<p>${esc(e.message)}</p>`;
  }
}

// ---------- 4 선택지, 5 결정 ----------
function renderOptions() {
  $("#options").innerHTML = R.options.map((o) => `<label class="cell option" data-kind="${o.kind}">` +
    `<span class="row" style="margin:0"><input type="radio" name="opt" value="${o.kind}"><span class="o-title">${esc(o.title)}</span></span>` +
    `<span class="o-topic">${esc(o.name)}</span><span class="small muted">${esc(o.why)}</span>` +
    `<ul>${o.evidence.map((e) => `<li>${esc(e)}</li>`).join("")}</ul>` +
    `<span class="caption subtle">고르면 대표 문서 ${o.read_docs.length}건 읽기 목록이 생깁니다</span></label>`).join("");
  document.querySelectorAll('input[name="opt"]').forEach((r) => r.addEventListener("change", () => {
    chosen = r.value;
    document.querySelectorAll(".option").forEach((o) => o.classList.toggle("sel", o.dataset.kind === chosen));
    $("#decide-err").textContent = "";
    select(R.options.find((o) => o.kind === chosen).topic);
  }));
}

async function decide() {
  const err = $("#decide-err");
  if (!chosen) { err.textContent = "위 선택지에서 하위 주제를 하나 고르세요."; return; }
  const reason = $("#reason").value.trim();
  if (!reason) { err.textContent = "고른 이유를 한 줄 적어 주세요."; $("#reason").focus(); return; }
  try {
    const j = await getJSON("/api/decisions", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ option_kind: chosen, reason }) });
    err.textContent = "";
    renderFollow(j.decision);
    $("#h6").scrollIntoView({ behavior: "smooth" });
  } catch (e) { err.textContent = e.message; }
}

// ---------- 6 실행 확인 ----------
function docLink(id) {
  const d = R?.docs?.[id];
  if (!d) return null;
  return d.url || (d.doi ? `https://doi.org/${d.doi}` : null);
}

function renderFollow(d) {
  if (!d) return;
  const done = d.tasks.filter((t) => t.done).length;
  $("#follow").innerHTML =
    `<p class="small muted">지난 선택 · ${esc(d.created_at.replace("T", " "))} · ${esc(d.result_source)}</p>` +
    `<p style="margin:4px 0"><strong>${esc(d.option_title)}: ${esc(d.topic_name)}</strong></p>` +
    `<p class="small muted" style="margin:0 0 8px">이유: ${esc(d.reason)}</p>` +
    `<p class="small num">읽은 문서 ${done}/${d.tasks.length}</p>` +
    `<ul class="checklist">${d.tasks.map((t) => {
      const href = docLink(t.doc_id);
      const text = href ? `<a href="${esc(href)}" target="_blank" rel="noopener">${esc(t.text)}</a>` : esc(t.text);
      return `<li><input type="checkbox" data-id="${t.id}" ${t.done ? "checked" : ""} aria-label="읽음 표시"><span>${text}</span></li>`;
    }).join("")}</ul>`;
  $("#follow").querySelectorAll("input[type=checkbox]").forEach((c) => c.addEventListener("change", async () => {
    try {
      await getJSON(`/api/tasks/${c.dataset.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ done: c.checked }) });
      const s = await getJSON("/api/state");
      renderFollow(s.decision);
    } catch (e) { c.checked = !c.checked; alert(e.message); }
  }));
}

// ---------- 시작 ----------
async function main() {
  loadRun();
  try {
    R = await getJSON("/api/result");
  } catch (e) {
    $("#conclusion").innerHTML = `<p class="err">${esc(e.message)}</p><p class="small muted">토픽 결과 폴더(TOPIC_RESULT_DIR)를 확인하고 다시 열어 주세요. 실행 기록은 아래에서 그대로 볼 수 있습니다.</p>`;
    return;
  }
  sel = R.conclusion.headline_topic;
  renderConclusion(); renderInsights(); renderOptions(); select(sel);
  const s = await getJSON("/api/state").catch(() => ({}));
  if (s.decision) renderFollow(s.decision);
  $("#decide").addEventListener("click", decide);
  $("#reason").addEventListener("input", () => ($("#decide-err").textContent = ""));
  let t; window.addEventListener("resize", () => { clearTimeout(t); t = setTimeout(() => { renderTrend(); renderMap(); }, 150); });
}
main();
