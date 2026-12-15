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
  document.title = `토픽 레이더 · ${p.topic} ${p.status === "running" ? "분석 중" : p.status === "done" ? "완료" : "실패"}`;
  $("#run-id").textContent = p.run_id;
  $("#title").textContent = `'${p.topic}' ${p.status === "running" ? "분석 중" : p.status === "done" ? "분석 완료" : "분석이 멈췄어요"}`;
  $("#status-line").textContent = p.status === "running" ? "무인 실행 중 · 목표 10분 이내" : p.status === "done" ? "완료" : "실패";
  $("#clock").textContent = fmt(p.elapsed_s);
  $("#stages").innerHTML = p.stages.map((s) => {
    const icon = s.state === "done" ? "✓" : s.state === "running" ? "" : s.state === "failed" ? "!" : "";
    return `<li class="st ${s.state}"><span class="st-icon" aria-hidden="true">${icon}</span><span class="st-name">${esc(s.name)}</span>` +
      `<span class="st-sec num">${s.sec != null ? fmt(s.sec) : s.state === "running" ? "진행 중" : ""}</span></li>`;
  }).join("");
  const acts = p.activity || [];
  const now = acts[acts.length - 1];
  $("#now").textContent = p.status !== "running" ? (p.status === "done" ? "모든 단계를 마쳤습니다." : "멈췄습니다.")
    : now ? `${now.step} · ${now.tool}${now.input ? " — " + now.input : ""}` : (p.stages.find((s) => s.state === "running") || {}).name || "준비 중";
  $("#activity").innerHTML = acts.slice().reverse().map((a) =>
    `<li><span class="num subtle">${esc((a.time || "").slice(11, 19))}</span> <strong>${esc(a.step)}</strong> <span class="tool-pill">${esc(a.tool)}</span>` +
    `<span class="act-in">${esc(a.input || "")}</span>${a.sec ? ` <span class="subtle num">${a.sec}초</span>` : ""}</li>`).join("") ||
    `<li class="subtle">아직 기록이 없습니다.</li>`;
  if (p.approval_reason) {
    $("#reason").hidden = false;
    $("#reason").innerHTML = `<p class="label">검색 조건 자동 선택 (판단 기준 D-034)</p><p>${esc(p.approval_reason)}</p>` +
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
