// 첫 화면(1)·검색어 입력(2)·분석 방법(4).
const $ = (s) => document.querySelector(s);
const $$ = (q) => [...document.querySelectorAll(q)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const MODE = { precomputed: "미리 돌린 결과", backup: "백업 결과", live: "실시간 실행", full: "전체 실행" };
const STAGE = { definition: "주제 정의", agent_collect: "수집 계획", check: "규모·가디언 점검", collect: "본수집", screen: "관련성 판정", topics: "하위 주제 찾기" };
let RUNS = [];
// 공유용 링크 (/share): 저장된 분석 목록을 숨긴다. 시연용은 / (D-C08)
const SHARE = location.pathname.replace(/\/+$/, "") === "/share";
if (SHARE) document.addEventListener("DOMContentLoaded", () => { const s = document.getElementById("saved"); if (s) s.remove(); });

async function loadRuns() {
  if (SHARE || !$("#run-cards")) return;   // 공유용에는 목록이 없다
  try {
    const r = await fetch("/api/runs");
    RUNS = (await r.json()).runs.filter((x) => !x.dry_run);
  } catch (e) {
    $("#run-cards").innerHTML = `<p class="err">목록을 불러오지 못했어요: ${esc(e.message)}</p>`;
    return;
  }
  $("#run-cards").innerHTML = RUNS.map((r) => {
    const state = r.status === "done" ? `<span class="tag tag-ok">✓ 완료</span>`
      : r.status === "running" ? `<span class="tag tag-warn">실행 중 · ${esc(STAGE[r.current_stage] || r.current_stage || "")}</span>`
      : r.status === "insufficient" ? `<span class="tag tag-code">글 부족으로 멈춤</span>`
      : `<span class="tag tag-bad">! 실패</span>`;
    const body = `<div class="rc-top">${state}<span class="tag tag-code">${esc(MODE[r.mode] || r.mode)}</span></div>` +
      `<div class="rc-topic">${esc(r.topic)}</div><div class="note">${esc((r.created || "").replace("T", " "))} · ${esc(r.run_id)}</div>` +
      (r.status === "failed" && r.error ? `<div class="note err">${esc(r.error)}</div>` : "");
    if (r.status === "running") return `<a class="run-card" href="/run?run=${encodeURIComponent(r.run_id)}">${body}</a>`;
    return r.has_result ? `<a class="run-card" href="/analysis?run=${encodeURIComponent(r.run_id)}">${body}</a>` : `<div class="run-card off">${body}</div>`;
  }).join("") || `<p class="empty">아직 저장된 분석이 없어요.</p>`;
}

// 2페이지 → 실행 (#23, D-034): 주제 → 경계 질문 3개(추천 보기 미리 선택) → 분석 시작 → 실행 중 화면
let DRAFT = null;

async function postJSON(url, body) {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `요청 실패 (${r.status})`);
  return j;
}

async function onStart(e) {
  e.preventDefault();
  const topic = $("#topic").value.trim();
  if (!topic) { $("#topic-err").textContent = "분석할 주제를 입력하세요."; $("#topic").focus(); return; }
  $("#topic-err").textContent = "";
  const btn = $("#start-form button[type=submit]");
  btn.disabled = true;
  const box = $("#start-result");
  box.hidden = false;
  const t0 = Date.now();
  const waitHtml = () => `<div class="wait">` +
    `<p class="wait-head"><span class="spinner"></span> 에이전트가 '${esc(topic)}'를 어디까지 볼지 정하고 있어요 <span class="num subtle">${Math.round((Date.now() - t0) / 1000)}초 · 보통 15초 안팎</span></p>` +
    `<p class="muted">주제에 딱 맞는 글과 확실히 아닌 글은 쉽게 나뉘지만, 그 사이에 애매한 글이 있어요. ` +
    `예를 들어 '기후변화'를 분석한다면, 기후 소송이나 에너지 요금 기사를 넣을지는 보는 사람의 목적에 따라 달라요. ` +
    `에이전트가 판정 기준 초안을 쓰고, 이런 경계를 정하는 질문 3개를 만들고 있어요.</p>` +
    `<ol class="flow">` +
    `<li class="on"><strong>판정 기준과 경계 질문</strong><span>지금 · 약 15초</span></li>` +
    `<li><strong>질문에 답하기</strong><span>추천 답이 미리 골라져 있어 그대로 시작해도 돼요</span></li>` +
    `<li><strong>자동 분석</strong><span>검색어 다듬기 → 기사·논문 모으기 → 하나씩 판정 → 하위 주제 찾기 · 5분 안팎, 사람이 할 일 없음</span></li>` +
    `<li><strong>결과 보기</strong><span>하위 주제와 최근 5년 흐름</span></li>` +
    `</ol></div>`;
  box.innerHTML = waitHtml();
  const wait = setInterval(() => { const h = box.querySelector(".wait-head .num"); if (h) h.textContent = `${Math.round((Date.now() - t0) / 1000)}초 · 보통 15초 안팎`; }, 250);
  try {
    DRAFT = await postJSON("/api/definition/draft", { topic });
  } catch (err) {
    clearInterval(wait); btn.disabled = false;
    box.innerHTML = `<p class="err">${esc(err.message)}</p>`;
    return;
  }
  clearInterval(wait); btn.disabled = false;
  const done = null;   // 경계 질문 화면에는 저장된 결과 버튼을 두지 않는다 (사용자 결정 12/15)
  if (DRAFT.case) {
    box.innerHTML = `<p><strong>${esc(topic)}</strong>은 사례 주제라 사람이 다듬은 판정 기준을 써요 (경계 질문 없음).</p>` +
      (done ? `<p class="muted">이미 분석한 결과가 있어요. 새로 실행하면 가디언 호출을 약 65회 써요.</p>` : "") +
      `<div class="row">${done ? `<a class="btn btn-primary" href="/analysis?run=${encodeURIComponent(done.run_id)}">저장된 결과 보기</a>` : ""}` +
      `<button class="btn ${done ? "btn-secondary" : "btn-primary"}" type="button" id="go">새로 분석 시작</button></div><p class="err" id="go-err"></p>`;
  } else {
    box.innerHTML = `<p class="label-sm">에이전트가 세운 판정 기준 <span class="tag tag-ai">AI 초안</span></p><p class="core">${esc(DRAFT.core || "")}</p>` +
      `<p class="muted">경계가 애매한 부분을 정해 주세요. 추천 보기가 미리 골라져 있어 그대로 '분석 시작'을 눌러도 돼요.</p>` +
      DRAFT.questions.map((q) => `<fieldset class="q"><legend>${esc(q.question)}</legend>` +
        (q.why ? `<p class="note">${esc(q.why)}</p>` : "") +
        q.options.map((o) => `<label class="opt"><input type="radio" name="${esc(q.id)}" value="${esc(o.id)}" ${o.id === q.recommended ? "checked" : ""}>` +
          `<span>${esc(o.label)}${o.id === q.recommended ? ` <span class="tag tag-code">추천</span>` : ""}</span></label>`).join("") + `</fieldset>`).join("") +
      `<div class="row"><button class="btn btn-primary" type="button" id="go">분석 시작</button>` +
      (done ? `<a class="btn btn-secondary" href="/analysis?run=${encodeURIComponent(done.run_id)}">저장된 결과 보기</a>` : "") + `</div>` +
      `<p class="note">시작하면 검색 조건은 판단 기준으로 자동 선택되고, 끝날 때까지 사람이 할 일은 없어요 (5분 안팎).</p><p class="err" id="go-err"></p>`;
  }
  $("#go").addEventListener("click", go);
}

async function go() {
  const btn = $("#go");
  btn.disabled = true; btn.textContent = "시작하는 중…";
  const answers = {};
  if (DRAFT && !DRAFT.case) DRAFT.questions.forEach((q) => { const c = document.querySelector(`input[name="${CSS.escape(q.id)}"]:checked`); if (c) answers[q.id] = c.value; });
  try {
    const j = await postJSON("/api/start", { topic: DRAFT.topic, def_id: DRAFT.def_id || null, answers });
    location.href = `/run?run=${encodeURIComponent(j.run_id)}`;
  } catch (err) {
    btn.disabled = false; btn.textContent = "분석 시작";
    $("#go-err").textContent = err.message;
  }
}

$("#start-form").addEventListener("submit", onStart);
$("#topic").addEventListener("input", () => ($("#topic-err").textContent = ""));
loadRuns();


// ---------- 4페이지: 분석 방법 (docs/method.json, 데이터 약속 (6), D-035) ----------
// 한 번에 단계 하나를 카드로 보여 준다(발표하며 넘기기). 제목·'화면에서 보이는 것'·'뒤에서 하는 일'은 늘 보이고,
// 수업 개념·대표 코드·판단 기준·주의점·숫자는 펼치기. 서버는 파일을 요청마다 새로 읽으므로 method.json을 고치면 새로고침으로 반영.
const M = { steps: [], i: 0, shots: {}, shot: 0, spot: null };
async function loadMethod() {
  try {
    const [r, rs] = await Promise.all([fetch("/api/method", { cache: "no-store" }), fetch("/method/shots.json", { cache: "no-store" })]);
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || r.status);
    M.steps = (j.steps || []).slice().sort((a, b) => a.step - b.step);
    if (rs.ok) M.shots = (await rs.json()).steps || {};
  } catch (e) {
    $("#m-stage").innerHTML = `<p class="err">분석 방법을 불러오지 못했어요: ${esc(e.message)}</p>`;
    return;
  }
  const m = location.hash.match(/^#method-(\d+)$/);
  if (m) M.i = Math.max(0, Math.min(M.steps.length - 1, +m[1] - 1));
  renderMethod();
}
// 화면과 맞추기 (D-C10): 단계마다 실제 화면 캡처 위에 번호 상자를 겹치고, 오른쪽에 같은 번호로 무엇인지 적는다.
// 번호(또는 키보드 1~4)를 누르면 그 부분만 밝게 — 발표할 때 글을 읽지 않고 화면을 가리키며 말할 수 있게.
function figureHtml(shots) {
  if (!shots || !shots.length) return "";
  const sh = shots[Math.min(M.shot, shots.length - 1)];
  const tabs = shots.length > 1 ? `<div class="seg m-shot-tabs">${shots.map((x, k) => `<button data-shot="${k}" aria-pressed="${k === M.shot}">화면 ${k + 1}</button>`).join("")}</div>` : "";
  const boxes = (sh.markers || []).map((mk) => `<div class="m-box ${M.spot === mk.n ? "spot" : ""} ${M.spot && M.spot !== mk.n ? "dim" : ""}" data-n="${mk.n}" ` +
    `style="left:${mk.x * 100}%;top:${mk.y * 100}%;width:${mk.w * 100}%;height:${mk.h * 100}%"><span>${mk.n}</span></div>`).join("");
  return `<figure class="m-fig">${tabs}<div class="m-shot ${M.spot ? "spotting" : ""}"><img src="/method/${esc(sh.src)}" alt="${esc(sh.caption || "")}">${boxes}</div>` +
    `<figcaption>${esc(sh.caption || "")}${sh.link ? ` · <a href="${esc(sh.link)}" target="_blank" rel="noopener">실제 화면에서 보기 ↗</a>` : ""}</figcaption></figure>`;
}
function renderMethod() {
  const s = M.steps[M.i];
  if (!s) { $("#m-stage").innerHTML = `<p class="empty">아직 내용이 없어요.</p>`; return; }
  $("#m-nav").innerHTML = M.steps.map((x, k) => `<button class="m-pill ${k === M.i ? "on" : ""}" data-k="${k}" aria-current="${k === M.i}">` +
    `<span class="num">${String(x.step).padStart(2, "0")}</span>${esc(x.title)}</button>`).join("");
  $$("#m-nav .m-pill").forEach((b) => b.addEventListener("click", () => go2(+b.dataset.k)));
  const shots = M.shots[String(s.step)] || [];
  const sh = shots[Math.min(M.shot, Math.max(0, shots.length - 1))];
  const sec = (key, title, body) => body ? `<details class="m-more" data-key="${key}"><summary>${title}</summary>${body}</details>` : "";
  const concepts = (s.concepts || []).map((c) => `<li><strong>${esc(c.name)}</strong> <span class="tag tag-code">${esc(c.course || "")}</span><p>${esc(c.why || "")}</p></li>`).join("");
  const code = s.code && s.code.snippet ? `<p class="m-file"><code>${esc(s.code.file || "")}</code>${s.code.func ? ` · <code>${esc(s.code.func)}()</code>` : ""}</p>` +
    `<pre class="m-code"><code>${esc(s.code.snippet)}</code></pre>${s.code.note ? `<p class="m-note">${esc(s.code.note)}</p>` : ""}` : "";
  const crit = (s.criteria || []).map((c) => `<li>${esc(c.rule)} ${c.decision ? `<span class="tag tag-code">${esc(c.decision)}</span>` : ""}</li>`).join("");
  const caut = (s.cautions || []).map((c) => `<li>${esc(c)}</li>`).join("");
  const nums = (s.numbers || []).map((n) => `<tr><td>${esc(n.label)}</td><td class="num">${esc(n.value)}</td><td class="subtle m-src">${esc(n.source || "")}</td></tr>`).join("");
  const legend = sh && sh.markers && sh.markers.length ? `<ol class="m-legend">${sh.markers.map((mk) =>
    `<li data-n="${mk.n}" class="${M.spot === mk.n ? "on" : ""}"><span class="m-n">${mk.n}</span><span>${esc(mk.label)}</span></li>`).join("")}</ol>` : "";
  const chips = (s.concepts || []).length ? `<div class="m-chips"><span class="label">수업 개념</span>${s.concepts.map((c) => `<span class="m-chip">${esc(c.name)}</span>`).join("")}</div>` : "";
  $("#m-stage").innerHTML = `<article class="m-card">` +
    `<div class="m-head"><span class="m-no num">${String(s.step).padStart(2, "0")}</span><h3>${esc(s.title)}</h3></div>` +
    (shots.length ? `<div class="m-split">${figureHtml(shots)}<div class="m-side">${legend}` +
      doesHtml(s, sh) + `${chips}</div></div>`
      : `<div class="m-two"><div><p class="label">화면에서 보이는 것</p><p>${esc(s.screen || "")}</p></div><div><p class="label">뒤에서 하는 일</p><p>${esc(s.does || "")}</p></div></div>`) +
    sec("screen", "화면 설명 (글)", shots.length && s.screen ? `<p class="m-plain">${esc(s.screen)}</p>` : "") +
    sec("concepts", `수업 개념 <span class="subtle">${(s.concepts || []).length}</span>`, concepts && `<ul class="m-list">${concepts}</ul>`) +
    sec("code", "대표 코드", code) +
    sec("criteria", `판단 기준 <span class="subtle">${(s.criteria || []).length}</span>`, crit && `<ul class="m-list">${crit}</ul>`) +
    sec("cautions", `주의점 <span class="subtle">${(s.cautions || []).length}</span>`, caut && `<ul class="m-list">${caut}</ul>`) +
    sec("numbers", `숫자 <span class="subtle">${(s.numbers || []).length}</span>`, nums && `<table class="data m-nums"><tbody>${nums}</tbody></table>`) +
    `</article>`;
  $$("#m-stage [data-shot]").forEach((b) => b.addEventListener("click", () => { M.shot = +b.dataset.shot; M.spot = null; renderMethod(); }));
  $$("#m-stage .m-legend li, #m-stage .m-box").forEach((x) => x.addEventListener("click", () => spot(+x.dataset.n)));
  const back = $("#m-back");
  if (back) back.addEventListener("click", () => { M.spot = null; renderMethod(); });
  const img = $("#m-stage .m-shot img");
  if (img) {   // 세로로 긴 캡처는 높이를 줄여 카드 안에 들어오게 (이미지는 2배 해상도)
    const fit = () => { img.parentElement.style.maxWidth = `${Math.min(img.naturalWidth / 2, (img.naturalWidth / img.naturalHeight) * 540)}px`; };
    img.complete ? fit() : img.addEventListener("load", fit);
  }
  $("#m-count").textContent = `${M.i + 1} / ${M.steps.length}`;
  $("#m-prev").disabled = M.i === 0;
  $("#m-next").disabled = M.i === M.steps.length - 1;
}
// R-02 (PM_REQUESTS): 번호를 누르면 '뒤에서 하는 일' 자리에 그 번호만의 설명(method.json 단계의 marks, 열쇠 = 그림 파일 + 번호).
// 맞는 설명이 없으면 단계 전체 설명(does) 그대로.
function doesHtml(s, sh) {
  const mk = sh && M.spot ? (sh.markers || []).find((x) => x.n === M.spot) : null;
  const mark = mk ? (s.marks || []).find((x) => x.shot === sh.src && +x.n === mk.n) : null;
  if (!mark) return `<div class="m-does"><p class="label">뒤에서 하는 일</p><p>${esc(s.does || "")}</p></div>`;
  const facts = (mark.facts || []).map((f) => `<tr><td>${esc(f.label)}</td><td class="num">${esc(f.value)}</td>` +
    `<td class="subtle m-src">${esc(f.source || "")}</td></tr>`).join("");
  return `<div class="m-does m-mark"><p class="label"><span class="m-n sm">${mk.n}</span>${esc(mk.label)}</p>` +
    `<p>${esc(mark.body || "")}</p>${facts ? `<table class="data m-nums m-facts"><tbody>${facts}</tbody></table>` : ""}` +
    `<button class="m-back" id="m-back">← 단계 전체 설명</button></div>`;
}
function spot(n) { M.spot = M.spot === n ? null : n; renderMethod(); }
function go2(k) {
  M.i = Math.max(0, Math.min(M.steps.length - 1, k));
  M.shot = 0; M.spot = null;
  history.replaceState(null, "", `#method-${M.i + 1}`);
  renderMethod();
}
$("#m-prev").addEventListener("click", () => go2(M.i - 1));
$("#m-next").addEventListener("click", () => go2(M.i + 1));
document.addEventListener("keydown", (e) => {
  if (e.target.closest("input, textarea, select") || e.metaKey || e.ctrlKey || e.altKey || !M.steps.length) return;
  const r = $("#method").getBoundingClientRect();
  if (r.bottom < 80 || r.top > innerHeight - 80) return;     // 분석 방법이 화면에 보일 때만
  if (e.key === "ArrowRight") { go2(M.i + 1); e.preventDefault(); }
  else if (e.key === "ArrowLeft") { go2(M.i - 1); e.preventDefault(); }
  else if (/^[1-9]$/.test(e.key)) spot(+e.key);
  else if (e.key === "Escape") { M.spot = null; renderMethod(); }
  else if (e.key === "Tab" && !e.shiftKey && (M.shots[String(M.steps[M.i].step)] || []).length > 1) {
    const n = M.shots[String(M.steps[M.i].step)].length; M.shot = (M.shot + 1) % n; M.spot = null; renderMethod(); e.preventDefault();
  }
  else if (e.key === "e" || e.key === "E") {
    const all = $$("#m-stage details"), open = all.some((d) => !d.open);
    all.forEach((d) => (d.open = open));
  }
});
loadMethod();
