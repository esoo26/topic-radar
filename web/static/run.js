// 실행 중 화면 (#23): 1초마다 /api/progress를 읽어 단계·지금 하는 일·지난 시간을 보여 준다 (13주차의 진행 폴링 장치).
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const RUN = new URLSearchParams(location.search).get("run");
const fmt = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
let last = null, base = 0, baseAt = Date.now(), timer = null, redirected = false;

function tick() {
  if (!last || last.status !== "running") return;
  $("#clock").textContent = fmt(base + (Date.now() - baseAt) / 1000);
}

function render(p) {
  last = p;
  base = p.elapsed_s; baseAt = Date.now();
  const LOW = p.status === "insufficient";   // 문서가 너무 적어 멈춤 (#27) — 오류가 아니라 안내
  document.title = `토픽 레이더 · ${p.topic} ${p.status === "running" ? "분석 중" : p.status === "done" ? "완료" : LOW ? "글 부족" : "실패"}`;
  $("#run-id").textContent = p.run_id;
  $("#title").textContent = `'${p.topic}' ${p.status === "running" ? "분석 중" : p.status === "done" ? "분석 완료" : LOW ? "관련 글이 부족해요" : "분석이 멈췄어요"}`;
  $("#status-line").textContent = p.status === "running" ? "무인 실행 중 · 목표 10분 이내" : p.status === "done" ? "완료" : LOW ? "글 부족으로 멈춤" : "실패";
  $("#clock").textContent = fmt(p.elapsed_s);
  $("#stages").innerHTML = p.stages.map((s) => {
    const icon = s.state === "done" ? "✓" : s.state === "running" ? "" : s.state === "failed" ? "!" : s.state === "stopped" ? "–" : "";
    return `<li class="st ${s.state}"><span class="st-icon" aria-hidden="true">${icon}</span><span class="st-name">${esc(s.name)}</span>` +
      `<span class="st-sec num">${s.sec != null ? fmt(s.sec) : s.state === "running" ? "진행 중" : ""}</span></li>`;
  }).join("");
  const acts = p.activity || [];
  const lastAct = acts[acts.length - 1];
  const caps = p.caps || {};
  const DOING = {
    preflight: "실행 전에 파이썬 환경·패키지·키·오늘 남은 가디언 호출 수를 확인하고 있어요.",
    definition: "판정 기준을 정리하고 있어요.",
    agent_collect: "에이전트가 어떤 검색어로 찾을지 정하고, 몇 건이 나오는지 세어 보고, 일부를 읽어 보며 검색어를 다듬고 있어요.",
    check: "본수집 뒤 남을 관련 글 수를 추정하고, 필요한 가디언 호출 수를 오늘 남은 수와 비교하고 있어요.",
    collect: `고른 검색어로 기사${caps.news ? ` ${caps.news.toLocaleString()}건` : ""}과 논문${caps.papers ? ` ${caps.papers.toLocaleString()}건` : ""}을 받고 있어요.`,
    screen: "받은 글을 하나씩 읽고 판정 기준에 맞는지 판정하고 있어요. 맞는 글만 분석에 씁니다.",
    topics: "뜻이 비슷한 글끼리 묶어 하위 주제를 찾고, 이름·연도별 비중·인사이트를 만들고 있어요.",
  };
  const running = p.stages.find((s) => s.state === "running");
  $("#now").innerHTML = p.status !== "running" ? (p.status === "done" ? "모든 단계를 마쳤습니다." : "멈췄습니다.")
    : `${esc(running ? DOING[running.key] || running.name : "준비 중")}` + (lastAct ? `<span class="now-last">방금 한 일: ${esc(lastAct.say || lastAct.step)}</span>` : "");
  $("#activity").innerHTML = acts.slice().reverse().map((a) =>
    `<li title="${esc(`${a.step} · ${a.tool}${a.input ? " — " + a.input : ""}`)}"><span class="num subtle">${esc((a.time || "").slice(11, 19))}</span> ${esc(a.say || a.step)}` +
    `${a.sec ? ` <span class="subtle num">${a.sec}초</span>` : ""}</li>`).join("") ||
    `<li class="subtle">아직 기록이 없습니다.</li>`;
  if (p.approval_reason) {
    $("#reason").hidden = false;
    $("#reason").innerHTML = `<p class="label">어떤 검색 결과를 쓸지 자동으로 고른 이유 (판단 기준 D-034)</p><p>${esc(p.approval_reason)}</p>` +
      (p.guardian ? `<p class="subtle">본수집 가디언 예상 ${esc(p.guardian["예상 호출"])}회 · 오늘 남은 ${esc(p.guardian["오늘 남은 호출"])}회</p>` : "");
  }
  const box = $("#result");
  if (p.status === "done") {
    box.hidden = false;
    box.className = "result-box ok";
    $("#sub").textContent = "에이전트가 모든 단계를 마쳤습니다.";
    box.innerHTML = `<p><strong>분석이 끝났습니다.</strong> ${fmt(p.elapsed_s)} 걸렸어요. 잠시 뒤 결과 화면으로 이동합니다.</p>` +
      `<a class="btn btn-primary" href="/analysis?run=${encodeURIComponent(p.run_id)}">결과 보기</a>`;
    if (!redirected) { redirected = true; setTimeout(() => (location.href = `/analysis?run=${encodeURIComponent(p.run_id)}`), 3000); }
  } else if (LOW) {
    box.hidden = false;
    box.className = "result-box low";
    $("#sub").textContent = "주제에 맞는 글이 너무 적어 에이전트가 분석을 멈췄어요. 오류가 아닙니다.";
    box.innerHTML = `<p><strong>관련 글이 부족해 멈췄어요.</strong></p><p>${esc(p.error || "")}</p>` +
      `<p class="note">이런 주제는 범위를 넓혀 보세요. 예: '기본소득과 취미생활' → '기본소득', '전기차 배터리 재활용' → '전기차'. ` +
      `150건은 최근 5년 동안 해마다 30건쯤 되는 최소 규모예요.</p>` +
      `<div class="row"><a class="btn btn-primary" href="/#start">다른 주제로 다시 시도</a></div>`;
  } else if (p.status === "failed") {
    box.hidden = false;
    box.className = "result-box bad";
    $("#sub").textContent = "에이전트가 실행 중 문제를 만났어요. 아래 이유를 확인하세요.";
    box.innerHTML = `<p><strong>분석이 멈췄어요.</strong></p><pre>${esc(p.error || "이유를 기록하지 못했어요.")}</pre>` +
      `<div class="row">` + (p.backup ? `<a class="btn btn-primary" href="/analysis?run=${encodeURIComponent(p.backup.run_id)}">저장된 '${esc(p.topic)}' 결과 열기</a>` : "") +
      `<a class="btn btn-secondary" href="/#start">처음으로</a></div>` +
      (p.job && p.job.console && p.job.console.length ? `<details><summary>실행 출력 마지막 줄</summary><pre>${esc(p.job.console.join("\n"))}</pre></details>` : "");
  }
}

async function poll() {
  try {
    const r = await fetch(`/api/progress?run=${encodeURIComponent(RUN)}`);
    const p = await r.json();
    if (!r.ok) throw new Error(p.error || r.status);
    render(p);
    if (p.status !== "running") return;          // 끝나면 폴링을 멈춘다
  } catch (e) {
    $("#now").textContent = `진행 상황을 읽지 못했어요 (${e.message}). 다시 시도하는 중…`;
  }
  setTimeout(poll, 1000);
}

if (!RUN) { $("#title").textContent = "실행 ID가 없어요"; $("#status-line").textContent = ""; }
else { poll(); timer = setInterval(tick, 250); }
