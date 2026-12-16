// 데이터 살펴보기 탭 (PM_REQUESTS R-04): 데이터가 걸러진 과정 · 일부만 뽑아도 되는 이유 · 기간 · 글 목록(거르기·CSV) · 분석의 한계.
// /api/explore 하나만 읽는다(새 LLM·가디언 호출 없음). 이 파일이 실패해도 다른 탭은 그대로 동작한다.
(function () {
  const $ = (q, r = document) => r.querySelector(q);
  const $$ = (q, r = document) => [...r.querySelectorAll(q)];
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmt = (n) => (n == null ? "–" : Number(n).toLocaleString());
  const pc = (x, d = 1) => (x == null ? "–" : `${(x * 100).toFixed(d)}%`);
  const JL = { relevant: "관련", borderline: "경계", irrelevant: "무관" };
  const SRC = { news: "언론", paper: "학계" };
  const D = { data: null, run: null, f: { q: "", topics: new Set(), src: "", year: "", j: "incl" }, page: 0, per: 50 };

  function dateKo(s) {
    if (!s) return "–";
    const [y, m, d] = String(s).split("-");
    return d ? `${+y}년 ${+m}월 ${+d}일` : m ? `${+y}년 ${+m}월` : `${y}년`;
  }

  async function load() {
    const run = new URLSearchParams(location.search).get("run") || "";
    if (D.data && D.run === run) return D.data;
    const r = await fetch(`/api/explore${run ? `?run=${encodeURIComponent(run)}` : ""}`);
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || r.status);
    D.data = j; D.run = run;
    return j;
  }

  // ---------- 1. 깔때기 ----------
  function step(label, value, note) {
    return `<div class="fx-step"><div class="fx-v num">${value}</div><div class="fx-l">${label}</div>${note ? `<div class="fx-n">${note}</div>` : ""}</div>`;
  }
  const arrow = (t) => `<div class="fx-arrow"><span>${t || ""}</span></div>`;
  function funnelHtml(F) {
    const n = F.news, p = F.paper;
    const newsSteps = n.mode === "all"
      ? step("가디언 검색 결과", fmt(n.total), "두 검색 합, 겹침 포함") + arrow("전부 (100%)") +
        step("정리 후", fmt(n.cleaned), "묶음 기사 제외·중복 제거") + arrow(`관련+경계 ${pc(n.include_rate)}`) +
        step("분석 대상", fmt(n.included))
      : step("가디언 검색 결과", fmt(n.total)) + arrow(`무작위 ${pc(n.drawn_rate)}`) +
        step("뽑은 기사", fmt(n.drawn), `쪽당 ${n.page_size || 50}건씩, 연도별 같은 비율`) + arrow("") +
        step("정리 후", fmt(n.cleaned), `묶음 기사 ${fmt(n.roundup)}건 제외·중복 제거`) + arrow(`관련+경계 ${pc(n.include_rate)}`) +
        step("분석 대상", fmt(n.included));
    const paperSteps = step("OpenAlex 검색 결과", p.total == null ? "기록 없음" : fmt(p.total)) +
      arrow(p.drawn_rate != null ? `무작위 ${pc(p.drawn_rate)}` : "무작위") +
      step("뽑은 논문", fmt(p.drawn), "초록 있는 논문 중") + arrow("") +
      step("영어만", fmt(p.cleaned), p.non_english != null ? `영어 아닌 초록 ${fmt(p.non_english)}건 제외` : "") + arrow(`관련+경계 ${pc(p.include_rate)}`) +
      step("분석 대상", fmt(p.included));
    const years = Object.keys(n.by_year || {}).sort();
    const yt = years.length ? `<table class="data fx-years"><thead><tr><th>연도</th>${years.map((y) => `<th class="r">${y}</th>`).join("")}</tr></thead><tbody>` +
      `<tr><td>검색 결과</td>${years.map((y) => `<td class="r num">${fmt(n.by_year[y].total)}</td>`).join("")}</tr>` +
      `<tr><td>뽑은 기사</td>${years.map((y) => `<td class="r num">${fmt(n.by_year[y].drawn)}</td>`).join("")}</tr>` +
      `<tr><td class="subtle">비율</td>${years.map((y) => `<td class="r num subtle">${pc(n.by_year[y].total ? n.by_year[y].drawn / n.by_year[y].total : null)}</td>`).join("")}</tr></tbody></table>` : "";
    const est = (x, w) => (x.est_relevant_total != null ? `<p class="fx-est">검색 결과 전체로 넓히면 관련 ${w}은 약 <strong>${fmt(x.est_relevant_total)}건</strong>으로 추정돼요 (검색 결과 × 판정 비율).</p>` : "");
    return `<div class="fx-card"><h4>언론 <span class="subtle">가디언 기사</span></h4><div class="fx-row">${newsSteps}</div>${est(n, "기사")}` +
      (yt ? `<details class="fx-more"><summary>연도별로 같은 비율로 뽑았는지 보기</summary>${yt}</details>` : "") + `</div>` +
      `<div class="fx-card"><h4>학계 <span class="subtle">OpenAlex 논문</span></h4><div class="fx-row">${paperSteps}</div>${est(p, "논문")}</div>` +
      `<p class="note">출처: ${esc(F.sources.collect)} · ${esc(F.sources.plan)} · ${esc(F.sources.screen)}</p>`;
  }

  // ---------- 2. 일부만 뽑아도 되는 이유 ----------
  function whyHtml(X) {
    const m = X.moe, all = X.funnel.news.mode === "all";
    return `<h3>왜 일부만 뽑아도 될까요?</h3><ul class="why">` +
      (all ? `<li>뉴스는 검색 결과를 모두 판정했어요. 논문은 무작위로 뽑았고, 무작위로 뽑으면 표본 속 하위 주제 비중은 평균적으로 전체 검색 결과의 비중과 같아요. 한쪽으로 치우치지 않아요.</li>`
           : `<li>무작위로 뽑으면 표본 속 하위 주제 비중은 평균적으로 전체 검색 결과의 비중과 같아요. 한쪽으로 치우치지 않아요.</li>`) +
      `<li>정확도는 전체에서 뽑은 비율이 아니라 표본의 크기로 정해져요. 분석 대상 뉴스가 ${fmt(m.news.k)}건이면 비중 10%인 하위 주제의 오차 범위(95%)는 약 ±${m.news.all}%p, ` +
      `한 해 평균 ${fmt(Math.round(m.news.k / 5))}건으로 나누면 ±${m.news.per_year}%p예요. 논문도 같은 방식으로 ${fmt(m.paper.k)}건이면 ±${m.paper.all}%p, 한 해 평균 ±${m.paper.per_year}%p예요.</li>` +
      `<li>그래서 '증가·감소' 표시는 이 오차를 반영한 추세 검정과 다중 비교 보정을 통과한 하위 주제에만 붙어요.</li>` +
      (all ? "" : `<li>다만 기사는 50건씩 쪽 단위로 뽑아서 완전 무작위보다 오차가 조금 더 클 수 있어요.</li>`) + `</ul>`;
  }

  // ---------- 3. 기간 ----------
  function periodHtml(X) {
    const P = X.period, run = (X.created || "").slice(0, 10);
    const one = (c) => P[c] && P[c].first ? `<div><strong>${SRC[c]}</strong> ${dateKo(P[c].first)} ~ ${dateKo(P[c].last)}` +
      (P[c].year_only ? ` <span class="subtle">(날짜가 연도만 있는 글 ${fmt(P[c].year_only)}건)</span>` : "") + `</div>` : "";
    return `<h3>기간</h3><div class="period">${one("news")}${one("paper")}` +
      `<div class="subtle">검색 기간 2022년 1월 1일 ~ ${run ? dateKo(run) : "실행일"} · 실행 ${esc((X.created || "").replace("T", " ").slice(0, 16))}</div></div>`;
  }

  // ---------- 4. 글 목록 ----------
  function filtered() {
    const f = D.f, q = f.q.trim().toLowerCase();
    return D.data.docs.filter((d) =>
      (f.j === "all" || (f.j === "incl" ? d.j !== "irrelevant" : d.j === f.j)) &&
      (!f.src || d.c === f.src) && (!f.year || String(d.y) === f.year) &&
      (!f.topics.size || f.topics.has(String(d.tp))) && (!q || d.t.toLowerCase().includes(q)));
  }
  function bars(rows) {   // 6. 분포 막대 (CSS 막대, 거르기에 따라 다시 그림)
    const count = (key) => { const m = new Map(); rows.forEach((d) => { const k = key(d); if (k !== "" && k != null) m.set(k, (m.get(k) || 0) + 1); }); return m; };
    const block = (title, m, label, order) => {
      let e = [...m.entries()];
      e = order ? e.sort((a, b) => order(a[0], b[0])) : e.sort((a, b) => b[1] - a[1]).slice(0, 10);
      const mx = Math.max(1, ...e.map((x) => x[1]));
      return `<div class="hb"><p class="hb-t">${title}</p>${e.map(([k, v]) => `<div class="hb-r"><span class="hb-k" title="${esc(label(k))}">${esc(label(k))}</span>` +
        `<span class="hb-bar"><i style="width:${(v / mx) * 100}%"></i></span><span class="hb-v num">${fmt(v)}</span></div>`).join("") || `<p class="subtle">없음</p>`}</div>`;
    };
    return `<div class="hbars">` +
      block("연도", count((d) => d.y), (k) => k, (a, b) => a - b) +
      block("출처", count((d) => d.c), (k) => SRC[k] || k, (a, b) => (a === "news" ? -1 : 1)) +
      block("판정", count((d) => d.j), (k) => JL[k] || k, (a, b) => ["relevant", "borderline", "irrelevant"].indexOf(a) - ["relevant", "borderline", "irrelevant"].indexOf(b)) +
      block("하위 주제 (상위 10개)", count((d) => (d.tp == null ? "" : d.tn || "미분류")), (k) => k) + `</div>`;
  }
  function tableHtml() {
    const rows = filtered(), pages = Math.max(1, Math.ceil(rows.length / D.per));
    D.page = Math.min(D.page, pages - 1);
    const show = rows.slice(D.page * D.per, (D.page + 1) * D.per);
    $("#dx-count").textContent = `${fmt(rows.length)}건`;
    $("#dx-bars").innerHTML = bars(rows);
    $("#dx-table").innerHTML = `<thead><tr><th>출처</th><th>날짜</th><th class="r">연도</th><th>제목</th><th>판정</th><th>하위 주제</th></tr></thead><tbody>` +
      show.map((d) => `<tr><td>${SRC[d.c] || d.c}</td><td class="num">${esc(d.date)}</td><td class="r num">${esc(d.y)}</td>` +
        `<td>${d.u ? `<a href="${esc(d.u)}" target="_blank" rel="noopener">${esc(d.t)}</a>` : esc(d.t)}</td>` +
        `<td><span class="tag ${d.j === "borderline" ? "tag-warn" : d.j === "irrelevant" ? "" : "tag-code"}">${JL[d.j] || esc(d.j)}</span></td><td>${esc(d.tn)}</td></tr>`).join("") +
      `</tbody>` + (show.length ? "" : `<tbody><tr><td colspan="6" class="empty">조건에 맞는 글이 없어요.</td></tr></tbody>`);
    $("#dx-page").innerHTML = `<button class="abar-btn" data-pg="-1" ${D.page === 0 ? "disabled" : ""}>← 이전</button>` +
      `<span class="subtle num">${D.page + 1} / ${pages}</span><button class="abar-btn" data-pg="1" ${D.page >= pages - 1 ? "disabled" : ""}>다음 →</button>`;
    $$("#dx-page [data-pg]").forEach((b) => b.addEventListener("click", () => { D.page += +b.dataset.pg; tableHtml(); }));
  }
  function listHtml(X) {
    const years = [...new Set(X.docs.map((d) => d.y))].filter(Boolean).sort();
    const tps = X.topic_names.slice().sort((a, b) => a.topic - b.topic);
    return `<h3>판정한 글 <span class="subtle" id="dx-count"></span></h3>` +
      `<div class="toolbar dx-filters">` +
      `<input id="dx-q" class="dx-q" placeholder="제목 검색" value="${esc(D.f.q)}">` +
      `<select id="dx-src" class="chip"><option value="">출처 전체</option><option value="news">언론</option><option value="paper">학계</option></select>` +
      `<select id="dx-year" class="chip"><option value="">연도 전체</option>${years.map((y) => `<option>${y}</option>`).join("")}</select>` +
      `<select id="dx-j" class="chip"><option value="incl">분석 대상 (관련+경계)</option><option value="relevant">관련</option><option value="borderline">경계</option><option value="irrelevant">무관</option><option value="all">판정 전체</option></select>` +
      `<details class="dx-topics"><summary class="chip">하위 주제 <span id="dx-tcount"></span></summary><div class="dx-tlist">` +
      `<label><input type="checkbox" value="-1">미분류</label>` + tps.map((t) => `<label><input type="checkbox" value="${t.topic}">${esc(t.name)}</label>`).join("") + `</div></details>` +
      `<span class="spacer"></span><button class="abar-btn" id="dx-csv-f">지금 거른 글만 CSV</button><button class="abar-btn" id="dx-csv-all">판정한 글 전체 CSV</button></div>` +
      `<div id="dx-bars"></div><div class="table-wrap"><table class="data dx-table" id="dx-table"></table></div><div class="dx-page" id="dx-page"></div>`;
  }
  function csv(rows, name) {
    const cols = ["doc_id", "document_class", "date", "year", "title", "url_or_doi", "judgment", "topic", "topic_name", "section", "venue", "cited_by"];
    const cell = (v) => { const s = v == null ? "" : String(v); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
    const lines = [cols.join(",")].concat(rows.map((d) => [d.id, d.c, d.date, d.y, d.t, d.u, d.j, d.tp == null ? "" : d.tp, d.tn, d.sec, d.venue, d.cb].map(cell).join(",")));
    const blob = new Blob(["﻿" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" });   // BOM: 엑셀 한글 깨짐 방지
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  // ---------- 5. 분석의 한계 ----------
  const LIMITS = `<h3>분석의 한계</h3><ul class="limits">
    <li>언론은 영국 일간지 가디언 한 곳, 논문은 OpenAlex의 영어·초록 있는 학술 논문·프리프린트만이에요. 언론 전체·학계 전체가 아니에요.</li>
    <li>기간은 기본값 최근 5년으로 고정이고, 올해는 실행일까지만 들어가요. 논문은 출판 시차로 최근 연도가 덜 잡혀요.</li>
    <li>관련성은 LLM이 제목과 요약을 읽고 판정 기준에 따라 판정해요. 판정이 정확한지 확인하려면 사람이 글을 직접 읽고 판단하는 단계가 필요해서, 기준을 세우는 방식을 두 가지로 나눴어요. <strong>긴 경로</strong>는 에이전트가 기준 초안과 경계 질문을 만들고 사람이 답한 뒤, 판정한 글 가운데 애매한 글을 사람이 직접 읽고 판단해 기준을 한 번 고쳐 고정하고, 사람이 판정 결과를 보지 않은 채 매긴 표본으로 남은 오차를 재요. <strong>짧은 경로</strong>는 경계 질문에 답하는 단계까지만 하고 바로 기준을 확정해서 몇 분 안에 결과를 볼 수 있어요. 사람이 글을 읽는 단계에는 시간이 걸려, 미리 분석한 사례 주제는 사람 확인을 거쳐 기준을 다듬었고, 화면에서 바로 돌리는 분석은 짧은 경로로 진행해요. 짧은 경로의 판정은 이 확인 단계를 거치지 않은 결과예요.</li>
    <li>하위 주제는 묶는 설정에 따라 달라질 수 있어요. 한 덩어리로 뭉치면 자동으로 다시 묶고, 그 사실을 실행 기록에 남겨요.</li>
    <li>'경계' 판정 글이 많은 하위 주제는 해석에 주의가 필요해요.</li>
    <li>실시간 분석은 검색 결과의 일부를 무작위로 뽑아 써요(위 오차 범위 참고).</li></ul>`;

  window.renderData = async function () {
    const root = $("#data-root");
    let X;
    try { X = await load(); } catch (e) { root.innerHTML = `<p class="err">데이터 과정을 불러오지 못했어요: ${esc(e.message)}</p>`; return; }
    if (root.dataset.run === D.run && root.dataset.ready) return;   // 이미 그려 둠 (거르기 상태 유지)
    root.innerHTML = `<section class="dx-sec"><h3>데이터가 걸러진 과정</h3>${funnelHtml(X.funnel)}</section>` +
      `<section class="dx-sec dx-two"><div>${whyHtml(X)}</div><div>${periodHtml(X)}</div></section>` +
      `<section class="dx-sec">${X.has_data ? listHtml(X) : `<h3>판정한 글</h3><p class="empty">이 컴퓨터에 원자료가 없어요 (data/ 폴더는 저장소에 올리지 않아요).</p>`}</section>` +
      `<section class="dx-sec dx-limits">${LIMITS}</section>`;
    root.dataset.run = D.run; root.dataset.ready = "1";
    if (!X.has_data) return;
    const upd = () => { D.page = 0; $("#dx-tcount").textContent = D.f.topics.size ? `(${D.f.topics.size})` : ""; tableHtml(); };
    $("#dx-q").addEventListener("input", (e) => { D.f.q = e.target.value; upd(); });
    $("#dx-src").addEventListener("change", (e) => { D.f.src = e.target.value; upd(); });
    $("#dx-year").addEventListener("change", (e) => { D.f.year = e.target.value; upd(); });
    $("#dx-j").addEventListener("change", (e) => { D.f.j = e.target.value; upd(); });
    $$(".dx-tlist input").forEach((i) => i.addEventListener("change", () => { i.checked ? D.f.topics.add(i.value) : D.f.topics.delete(i.value); upd(); }));
    const base = `${X.topic || "topic"}-${X.run_id || ""}`.replace(/[^\p{L}\p{N}_-]+/gu, "_");
    $("#dx-csv-f").addEventListener("click", () => csv(filtered(), `${base}-filtered.csv`));
    $("#dx-csv-all").addEventListener("click", () => csv(X.docs, `${base}-judged-all.csv`));
    upd();
  };
})();
