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

// ---------- 읽기 모드 (R-08, #28): 서버 없이 dist/로 볼 때만. window.STATIC은 export_static.py가 만든 static-mode.js가 정한다 ----------
// 새 주제 실행·경계 질문·실행 중 화면은 숨기고, 검색 칸 자리에 미리 분석한 결과로 가는 버튼을 둔다.
const READ = window.STATIC || null;
if (READ) {
  document.body.classList.add("read-mode");
  const runs = READ.runs || [], main = runs.find((r) => r.run_id === READ.main) || runs[0];
  const link = (r) => `analysis.html?run=${encodeURIComponent(r.run_id)}`;
  $("#start-title").textContent = "미리 분석한 결과 보기";
  const lead = $("#start > .muted");
  if (lead) lead.textContent = "읽기 모드예요. 미리 분석한 결과를 볼 수 있어요.";
  const others = runs.filter((r) => r !== main);
  $("#readonly").innerHTML = (main ? `<a class="btn btn-primary ro-main" href="${link(main)}">${esc(main.topic)} 결과 보기</a>` : "") +
    (others.length ? `<div class="ro-more"><span class="ro-label">다른 결과 확인하기</span>` +
      others.map((r) => `<a class="ro-link" href="${link(r)}">${esc(r.topic)}</a>`).join(`<span class="ro-dot">·</span>`) + `</div>` : "");
  $("#readonly").hidden = false;
  const cta = document.querySelector('.hero a[href="#start"]');
  if (cta) cta.textContent = "분석 결과 보기";
}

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
  if ($("#saved-n")) $("#saved-n").textContent = RUNS.length ? `${RUNS.length}` : "";
}
// 저장된 분석은 '이전 분석 보기'를 눌렀을 때만 펼친다 (12/16 사용자 요청)
if ($("#saved-toggle")) $("#saved-toggle").addEventListener("click", (e) => {
  const b = e.currentTarget, open = b.getAttribute("aria-expanded") !== "true";
  b.setAttribute("aria-expanded", String(open));
  $("#saved-body").hidden = !open;
});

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
// R-06 추천 주제 칩: 누르면 검색 칸에 채우기만 한다 (바로 시작하지 않음)
$$("#suggest .chip").forEach((c) => c.addEventListener("click", () => {
  const t = $("#topic"); t.value = c.dataset.topic; $("#topic-err").textContent = ""; t.focus();
  t.setSelectionRange(t.value.length, t.value.length);
}));
loadRuns();


// ---------- 4페이지: 분석 방법 (docs/method.json, 데이터 약속 (6), D-035) ----------
// 한 번에 단계 하나를 카드로 보여 준다(발표하며 넘기기). 제목·'화면에서 보이는 것'·'뒤에서 하는 일'은 늘 보이고,
// 수업 개념·대표 코드·판단 기준·주의점·숫자는 펼치기. 서버는 파일을 요청마다 새로 읽으므로 method.json을 고치면 새로고침으로 반영.
const M = { steps: [], i: 0, shots: {}, shot: 0, spot: null };
async function loadMethod() {
  try {
    const [r, rs] = await Promise.all([fetch("/api/method", { cache: "no-store" }), fetch("method/shots.json", { cache: "no-store" })]);
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || r.status);
    M.steps = (j.steps || []).slice().sort((a, b) => a.step - b.step);
    if (!M.steps.some((x) => x.step === DEV_STEP.step)) M.steps.push(DEV_STEP);   // 08 개발 환경 (C, home.js 상수)
    if (rs.ok) M.shots = (await rs.json()).steps || {};
  } catch (e) {
    $("#m-stage").innerHTML = `<p class="err">분석 방법을 불러오지 못했어요: ${esc(e.message)}</p>`;
    return;
  }
  const m = location.hash.match(/^#method-(\d+)$/);
  if (m) M.i = Math.max(0, Math.min(M.steps.length - 1, +m[1] - 1));
  renderMethod();
}
// 08 개발 환경 (12/16 사용자 요청): 코드 저장소 안내. method.json(PM·D)은 건드리지 않고 C가 여기 둔다.
const REPO = "https://github.com/esoo26/topic-radar";
const DEV_STEP = { step: 8, title: "개발 환경", dev: true, summary: "토픽 레이더의 코드와 개발 기록은 모두 GitHub 저장소에 있어요." };
function devCardHtml(s) {
  const col = (t, items) => `<div class="dev-col"><p class="label">${t}</p><ul>${items.map((x) => `<li>${x}</li>`).join("")}</ul></div>`;
  return `<article class="m-card">` +
    `<div class="m-head"><span class="m-no num">${String(s.step).padStart(2, "0")}</span><h3>${esc(s.title)}</h3><p class="m-sum">${esc(s.summary)}</p></div>` +
    `<a class="dev-repo" href="${REPO}" target="_blank" rel="noopener"><span class="dev-repo-url">github.com/esoo26/topic-radar ↗</span>` +
    `<span class="dev-repo-sub">개발에 함께하고 싶거나, 다른 주제·다른 데이터로 나만의 버전을 만들어 보고 싶다면 저장소를 방문해 주세요.</span></a>` +
    `<div class="dev-grid">` +
    col("무엇으로 만들었나", ["Python, 웹 화면은 Flask", "판단과 문장: Claude (Anthropic API)", "수집: 가디언 API(뉴스), OpenAlex(논문)", "하위 주제: 문장 임베딩 + BERTopic"]) +
    col("저장소에 있는 것", ["<code>src/</code> 수집·판정·하위 주제·인사이트·안전장치 코드", "<code>web/</code> 지금 보고 있는 화면", "<code>docs/</code> 결정 기록, 개발 일지, 수업 개념 지도"]) +
    col("직접 돌려 보려면", ["저장소를 내려받고 <code>requirements.txt</code>로 설치", "<code>.env</code> 파일에 API 키(Anthropic·가디언·OpenAlex)를 넣기", "<code>python web/app.py</code> 실행 후 브라우저에서 열기", "수집한 원문은 저장소에 없어요(가디언 이용 조건). 직접 수집해야 해요."]) +
    `</div></article>`;
}
// 화면과 맞추기 (D-C10): 단계마다 실제 화면 캡처 위에 번호 상자를 겹치고, 오른쪽에 같은 번호로 무엇인지 적는다.
// 번호(또는 키보드 1~4)를 누르면 그 부분만 밝게 — 발표할 때 글을 읽지 않고 화면을 가리키며 말할 수 있게.
function figureHtml(shots) {
  if (!shots || !shots.length) return "";
  const sh = shots[Math.min(M.shot, shots.length - 1)];
  const tabs = shots.length > 1 ? `<div class="seg m-shot-tabs">${shots.map((x, k) => `<button data-shot="${k}" aria-pressed="${k === M.shot}">화면 ${k + 1}</button>`).join("")}</div>` : "";
  const spotMk = (sh.markers || []).find((x) => x.n === M.spot);
  const spotting = spotMk && !spotMk.nobox;   // 화면에 자리가 없는 번호(nobox)는 그림을 어둡게 하지 않는다
  const boxes = (sh.markers || []).filter((mk) => !mk.nobox).map((mk) => `<div class="m-box ${M.spot === mk.n ? "spot" : ""} ${M.spot && M.spot !== mk.n ? "dim" : ""}" data-n="${mk.n}" ` +
    `style="left:${mk.x * 100}%;top:${mk.y * 100}%;width:${mk.w * 100}%;height:${mk.h * 100}%"><span>${mk.n}</span></div>`).join("");
  return `<figure class="m-fig">${tabs}<div class="m-shot ${spotting ? "spotting" : ""}"><img src="method/${esc(sh.src)}" alt="${esc(sh.caption || "")}">${boxes}</div>` +
    `<figcaption>${esc(sh.caption || "")}${sh.link ? ` · <a href="${esc(sh.link)}" target="_blank" rel="noopener">실제 화면에서 보기 ↗</a>` : ""}</figcaption>` +
    (sh.below ? `<img class="m-below" src="method/${esc(sh.below.src)}" alt="${esc(sh.below.caption || "")}"><figcaption>${esc(sh.below.caption || "")}</figcaption>` : "") +   // 그림 아래에 붙는 그림 (번호 없음)
    `</figure>`;
}
function renderMethod() {
  const s = M.steps[M.i];
  if (!s) { $("#m-stage").innerHTML = `<p class="empty">아직 내용이 없어요.</p>`; return; }
  $("#m-nav").innerHTML = M.steps.map((x, k) => `<button class="m-pill ${k === M.i ? "on" : ""}" data-k="${k}" aria-current="${k === M.i}">` +
    `<span class="num">${String(x.step).padStart(2, "0")}</span>${esc(x.title)}</button>`).join("");
  $$("#m-nav .m-pill").forEach((b) => b.addEventListener("click", () => go2(+b.dataset.k)));
  { const nav = $("#m-nav"), on = $("#m-nav .m-pill.on");   // 좁은 화면: 고른 알약이 가려지지 않게 가로로만 맞춤
    if (on && (on.offsetLeft + on.offsetWidth > nav.scrollLeft + nav.clientWidth || on.offsetLeft < nav.scrollLeft)) nav.scrollLeft = on.offsetLeft - 8; }
  if (s.dev) {
    $("#m-stage").innerHTML = devCardHtml(s);
    $("#m-count").textContent = `${M.i + 1} / ${M.steps.length}`;
    $("#m-prev").disabled = M.i === 0;
    $("#m-next").disabled = M.i === M.steps.length - 1;
    return;
  }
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
    `<div class="m-head"><span class="m-no num">${String(s.step).padStart(2, "0")}</span><h3>${esc(s.title)}</h3>${s.summary ? `<p class="m-sum">${esc(s.summary)}</p>` : ""}</div>` +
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
  // 본문 아래 한 줄 띄우고 '종류 · 설명' (규칙·종료 조건·제약·도구·검증·추론·지침, 참고할 것만, method.json marks[].notes)
  const notes = (mark.notes || []).map((x) => `<li><span class="m-kind">${esc(x.kind)}</span><span>${esc(x.text)}</span></li>`).join("");
  return `<div class="m-does m-mark"><p class="label"><span class="m-n sm">${mk.n}</span>${esc(mk.label)}</p>` +
    `<p class="m-body">${esc(mark.body || "")}</p>${notes ? `<ul class="m-notes">${notes}</ul>` : ""}` +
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


// ---------- 1페이지: 레이더 (12/16 시각 디자인) ----------
// 실제 분석 결과의 하위 주제 지도(coords.csv)를 레이더 화면에 깔고, 빔이 지나갈 때 하위 주제가 '잡히는' 모습.
// 위치는 지도 좌표를 원판 안으로 옮긴 것이라 대략적이다(지도 탭과 같은 의미: 가까울수록 비슷한 내용).
const RADAR = { blips: [], t0: performance.now(), period: 6000 };
const RADAR_RUN = "20261214-145719-pipeline";   // AI와 노동 (사례 주제, 12/16 사용자 선택)
async function loadRadar() {
  try {
    const runs = (await (await fetch("/api/runs")).json()).runs || [];
    const ok = runs.filter((r) => r.status === "done" && r.has_result);
    // 레이더에 쓸 결과: AI와 노동 사례 묶음(RADAR_RUN) → 없으면 미리 돌린 결과 → 백업 → 가장 최근
    const pick = ok.find((r) => r.run_id === RADAR_RUN) || ok.find((r) => r.mode === "precomputed") || ok.find((r) => r.mode === "backup") || ok[0];
    if (!pick) return;
    const R = await (await fetch(`/api/result?src=news,paper&run=${encodeURIComponent(pick.run_id)}`)).json();
    const rows = (R.view && R.view.rows) || [];
    const C = new Map((R.coords || []).map((c) => [c.topic, c]));
    const pts = rows.filter((r) => C.has(r.topic));
    if (pts.length < 3) return;
    // 좌표를 중심 기준으로 펴서 원판(반지름 80) 안에 넣는다: 반지름은 순위로 고르게(가운데 몰림 방지), 각도는 그대로
    const cx = pts.reduce((a, r) => a + C.get(r.topic).x, 0) / pts.length, cy = pts.reduce((a, r) => a + C.get(r.topic).y, 0) / pts.length;
    const pol = pts.map((r) => { const c = C.get(r.topic), dx = c.x - cx, dy = c.y - cy; return { r, ang: Math.atan2(-dy, dx), d: Math.hypot(dx, dy) }; });
    const byD = pol.slice().sort((a, b) => a.d - b.d);
    byD.forEach((p, i) => (p.rad = 18 + 66 * Math.sqrt((i + 0.5) / byD.length)));
    const maxN = Math.max(...pts.map((r) => r.n));
    const svg = $("#radar-map"), NS = "http://www.w3.org/2000/svg";
    svg.innerHTML = "";
    const top = new Set(pts.slice().sort((a, b) => b.n - a.n).slice(0, 7).map((r) => r.topic));
    RADAR.blips = pol.map((p) => {
      const x = Math.cos(p.ang) * p.rad, y = Math.sin(p.ang) * p.rad, sz = 2.2 + 7.5 * Math.sqrt(p.r.n / maxN);
      const c = document.createElementNS(NS, "circle");
      c.setAttribute("cx", x); c.setAttribute("cy", y); c.setAttribute("r", sz); c.setAttribute("class", "blip");
      svg.appendChild(c);
      let deg = (Math.atan2(y, x) * 180) / Math.PI; if (deg < 0) deg += 360;
      return { el: c, x, y, deg, name: p.r.name, show: top.has(p.r.topic), hit: -1e9 };
    });
    $("#radar").setAttribute("aria-label", `레이더: '${R.topic_label}' 분석에서 찾은 하위 주제 ${pts.length}개`);
    if (!matchMedia("(prefers-reduced-motion: reduce)").matches) requestAnimationFrame(tickRadar);
    else RADAR.blips.forEach((b) => b.el.classList.add("lit"));
  } catch (e) { /* 레이더는 꾸밈이라 실패해도 첫 화면은 그대로 */ }
}
function tickRadar(now) {
  const deg = (((now - RADAR.t0) % RADAR.period) / RADAR.period) * 360;   // 빔 앞머리 각도(시계 방향, 0 = 오른쪽)
  $("#radar-sweep").style.transform = `rotate(${deg}deg)`;
  const labels = $("#radar-labels");
  for (const b of RADAR.blips) {
    const lag = (deg - b.deg + 360) % 360;
    if (lag < 4 && now - b.hit > RADAR.period / 2) {           // 빔이 막 지나감 → 잡힘
      b.hit = now;
      b.el.classList.remove("ping"); void b.el.getBBox(); b.el.classList.add("ping");
      // 이름표: 지금 떠 있는 이름표와 겹치면 이번 바퀴는 건너뛴다
      const busy = [...labels.children].some((o) => Math.abs(parseFloat(o.style.top) - (50 + b.y / 2)) < 7 && Math.abs(parseFloat(o.style.left) - (50 + b.x / 2)) < 32);
      if (b.show && !busy) {
        const t = document.createElement("span");
        t.className = "radar-tag"; t.textContent = b.name;
        t.style.left = `${50 + b.x / 2}%`; t.style.top = `${50 + b.y / 2}%`;
        labels.appendChild(t);
        setTimeout(() => t.remove(), 2600);
      }
    }
    b.el.style.opacity = String(0.35 + 0.65 * Math.max(0, 1 - lag / 300));   // 잡힌 뒤 서서히 흐려짐
  }
  requestAnimationFrame(tickRadar);
}
loadRadar();


// ---------- 서비스 소개 팝업 (R-05): 사용자 원문 그대로, **…** 는 굵게 + 보라 형광펜 ----------
(function () {
  const modal = document.getElementById("intro");
  if (!modal) return;
  const mark = (t) => esc(t).replace(/\*\*(.+?)\*\*/g, "<mark>$1</mark>");
  const close = () => { modal.hidden = true; document.body.classList.remove("no-scroll"); };
  let page = 0;
  function showPage(k) {   // 옆으로 넘기기: 버튼 또는 ← → 키
    const pages = [...modal.querySelectorAll(".intro-page")];
    if (!pages.length) return;
    page = Math.max(0, Math.min(pages.length - 1, k));
    pages.forEach((p, i) => (p.hidden = i !== page));
    modal.querySelectorAll(".intro-dots i").forEach((d, i) => d.classList.toggle("on", i === page));
    document.getElementById("intro-prev").disabled = page === 0;
    document.getElementById("intro-next").disabled = page === pages.length - 1;
  }
  async function open() {
    modal.hidden = false; document.body.classList.add("no-scroll");
    const body = document.getElementById("intro-body");
    try {
      const r = await fetch("/api/intro", { cache: "no-store" });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || r.status);
      // 2쪽: 오늘 발표 순서 (12/16 사용자 문장 그대로, 그림 = static/intro/talk-N.png)
      const TALK = [
        ["먼저 새로운 주제를 하나 넣어 분석을 시작하겠습니다. 분석은 5분쯤 걸려서,", "talk-1.png"],
        ["기다리는 동안, 미리 돌려 둔 주제로 이 서비스가 어떻게 구성되어 있는지 소개 드린 다음", "talk-2.png"],
        ["화면 뒤에서 분석이 어떻게 돌아가는지, 단계별로 자세히 보겠습니다.", "talk-3.png"],
        ["마지막에 처음 넣은 주제의 결과가 나와 있는지 함께 보겠습니다.", "talk-4.png"],
      ];
      const page2 = `<p class="intro-kicker">토픽 레이더 프로젝트 소개</p><div class="talk-grid">` +
        TALK.map(([t, img], i) => `<figure class="talk"><figcaption><span class="m-n">${i + 1}</span><span>${esc(t)}</span></figcaption>` +
          `<div class="talk-img"><img src="intro/${img}" alt=""></div></figure>`).join("") + `</div>`;
      const blocks = (d.blocks || []).map((b) => `<section class="intro-block"><h3>${mark(b.heading || "")}</h3>` +
        (b.paragraphs || []).map((p) => `<p>${mark(p)}</p>`).join("") +
        (b.highlight ? `<p class="intro-hl">${mark(b.highlight)}</p>` : "") + `</section>`).join("");
      const page1 = (d.kicker ? `<p class="intro-kicker">${mark(d.kicker)}</p>` : "") + `<div class="intro-grid">${blocks}</div>` +
        (d.cta ? `<div class="intro-cta"><div><h3>${mark(d.cta.heading || "")}</h3><p>${mark(d.cta.text || "")}</p></div>` +
          `<button class="btn btn-primary" id="intro-go" type="button">분석 시작하기</button></div>` : "");
      body.innerHTML = `<div class="intro-page">${page1}</div><div class="intro-page" hidden>${page2}</div>` +
        `<div class="intro-nav"><button class="m-btn" id="intro-prev" type="button">← 이전</button>` +
        `<span class="intro-dots"><i class="on"></i><i></i></span><button class="m-btn" id="intro-next" type="button">다음 →</button></div>`;
      showPage(0);
      document.getElementById("intro-prev").addEventListener("click", () => showPage(0));
      document.getElementById("intro-next").addEventListener("click", () => showPage(1));
      const go = document.getElementById("intro-go");
      if (go && READ) go.textContent = "결과 보러 가기";   // 읽기 모드: 새 분석 대신 미리 분석한 결과로
      if (go) go.addEventListener("click", () => { close(); document.getElementById("start").scrollIntoView({ behavior: "smooth" }); if (!READ) setTimeout(() => document.getElementById("topic").focus(), 400); });
    } catch (e) {
      body.innerHTML = `<p class="err">서비스 소개를 불러오지 못했어요: ${esc(e.message)}</p>`;
    }
  }
  document.getElementById("intro-btn").addEventListener("click", open);
  document.getElementById("intro-x").addEventListener("click", close);
  modal.addEventListener("click", (e) => { if (e.target === modal) close(); });
  document.addEventListener("keydown", (e) => {
    if (modal.hidden) return;
    if (e.key === "Escape") close();
    else if (e.key === "ArrowRight") { showPage(page + 1); e.stopImmediatePropagation(); }
    else if (e.key === "ArrowLeft") { showPage(page - 1); e.stopImmediatePropagation(); }
  }, true);
})();


// ---------- 검색 칸 예시 주제: 글자가 하나씩 써졌다 지워지며 바뀜 (12/16 사용자 요청) ----------
(function () {
  const input = document.getElementById("topic");
  if (!input) return;
  const WORDS = ["Gen Z", "Future of Work", "Social Media", "Loneliness"];
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) {   // 동작 줄이기: 2.5초마다 통째로 바꿈
    let k = 0; input.placeholder = `예: ${WORDS[0]}`;
    setInterval(() => { k = (k + 1) % WORDS.length; input.placeholder = `예: ${WORDS[k]}`; }, 2500);
    return;
  }
  let w = 0, n = 0, back = false;
  (function tick() {
    const word = WORDS[w];
    n += back ? -1 : 1;
    input.placeholder = `예: ${word.slice(0, n)}`;
    let wait = back ? 45 : 90;
    if (!back && n === word.length) { back = true; wait = 1600; }         // 다 쓰면 잠시 멈춤
    else if (back && n === 0) { back = false; w = (w + 1) % WORDS.length; wait = 350; }
    setTimeout(tick, wait);
  })();
})();
