// 첫 화면(1)·검색어 입력(2)·분석 방법(4). 웹에서 바로 실행을 시작하는 기능은 실행 중 화면(#23)과 함께 붙인다.
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const MODE = { precomputed: "미리 돌린 결과", backup: "백업 결과", live: "실시간 실행", full: "전체 실행" };
const STAGE = { definition: "주제 정의", agent_collect: "수집 계획", check: "가디언 한도 점검", collect: "본수집", screen: "관련성 판정", topics: "하위 주제 찾기" };
let RUNS = [];

async function loadRuns() {
  try {
    const r = await fetch("/api/runs");
    RUNS = (await r.json()).runs.filter((x) => !x.dry_run);
  } catch (e) {
    $("#run-cards").innerHTML = `<p class="err">목록을 불러오지 못했습니다: ${esc(e.message)}</p>`;
    return;
  }
  $("#run-cards").innerHTML = RUNS.map((r) => {
    const state = r.status === "done" ? `<span class="tag tag-ok">✓ 완료</span>`
      : r.status === "running" ? `<span class="tag tag-warn">실행 중 · ${esc(STAGE[r.current_stage] || r.current_stage || "")}</span>`
      : `<span class="tag tag-bad">! 실패</span>`;
    const body = `<div class="rc-top">${state}<span class="tag tag-code">${esc(MODE[r.mode] || r.mode)}</span></div>` +
      `<div class="rc-topic">${esc(r.topic)}</div><div class="note">${esc((r.created || "").replace("T", " "))} · ${esc(r.run_id)}</div>` +
      (r.status === "failed" && r.error ? `<div class="note err">${esc(r.error)}</div>` : "");
    return r.has_result ? `<a class="run-card" href="/analysis?run=${encodeURIComponent(r.run_id)}">${body}</a>` : `<div class="run-card off">${body}</div>`;
  }).join("") || `<p class="empty">아직 저장된 분석이 없습니다.</p>`;
}

function onStart(e) {
  e.preventDefault();
  const topic = $("#topic").value.trim();
  if (!topic) { $("#topic-err").textContent = "분석할 주제를 입력하세요."; $("#topic").focus(); return; }
  $("#topic-err").textContent = "";
  const done = RUNS.find((r) => r.status === "done" && r.has_result && r.topic.replace(/\s/g, "") === topic.replace(/\s/g, ""));
  const mode = $("#mode").value;
  const isAiLabour = ["AI와노동"].includes(topic.replace(/\s/g, ""));
  const cmd = `python src/pipeline.py run "${topic.replace(/"/g, "")}"${mode === "full" ? " --mode full" : ""}${isAiLabour ? "" : " --definition <판정 기준 파일>"}`;
  const box = $("#start-result");
  box.innerHTML = (done ? `<p><strong>${esc(topic)}</strong>은 이미 분석한 결과가 있습니다. <a class="btn btn-secondary btn-sm" href="/analysis?run=${encodeURIComponent(done.run_id)}">결과 보기</a></p>` : "") +
    `<p class="muted">웹에서 바로 실행하는 기능은 실행 중 화면(승인 포함)과 함께 연결됩니다. 지금은 맥 터미널에서 아래 명령으로 실행하면, 끝난 뒤 '저장된 분석'에 나타납니다.</p>` +
    `<div class="cmd"><code id="cmd">${esc(cmd)}</code><button class="btn btn-secondary btn-sm" type="button" id="copy">복사</button></div>` +
    (isAiLabour ? "" : `<p class="note">AI와 노동 외의 주제는 판정 기준이 필요합니다. 주제 정의 단계(#20)가 연결되면 이 단계도 화면에서 합니다.</p>`);
  box.hidden = false;
  $("#copy").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(cmd); $("#copy").textContent = "복사됨"; } catch { $("#copy").textContent = "직접 복사하세요"; }
  });
}

$("#start-form").addEventListener("submit", onStart);
$("#topic").addEventListener("input", () => ($("#topic-err").textContent = ""));
loadRuns();
