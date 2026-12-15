"""점수표 최소판 (#13, 12/16 사용자 결정): 이미 있는 runs/ 기록만 모아 세 표를 만든다.

새 LLM·가디언·OpenAlex 호출 없음, 사람 판정 없음. 모든 숫자는 파일에서 계산하고 출처 경로를 붙인다.
다시 돌리면 새 실행까지 반영된다.

    python eval/scorecard.py          → eval/scorecard.json, eval/scorecard.md

표 1 실행별 측정   runs/*-pipeline/manifest.json + 단계별 trace.jsonl·summary.json (mode=live만, 나머지는 따로)
표 2 안전과 통제   6항목마다 장치·파일·실제 작동 횟수(표 1의 live 실행에서 집계)·계기가 된 실패
표 3 품질          관련성(정답 라벨), 토픽 안정성(민감도 기록), 근거 충실성(이름·인사이트 검사)

읽는 법: 값이 없으면 None과 그 이유(note)를 남긴다. 기록이 생기기 전의 실행은 해당 칸이 비어 있을 수 있다.
"""
import json
import statistics
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs"
OUT_JSON = ROOT / "eval" / "scorecard.json"
OUT_MD = ROOT / "eval" / "scorecard.md"

STAGES = ["preflight", "definition", "agent_collect", "check", "collect", "screen", "topics"]
STAGE_KO = {"preflight": "사전 점검", "definition": "주제 정의", "agent_collect": "수집 계획", "check": "규모·가디언 점검",
            "collect": "본수집", "screen": "판정", "topics": "토픽"}
API_TOOLS = ("llm", "guardian", "openalex")
BUDGET_USD = 0.50          # src/llm.py RUN_BUDGET_USD 기본값 (단계 실행 하나의 LLM 비용 상한)
GUARDIAN_CAP = 120         # src/pipeline.py --max-guardian-calls 기본값 (본수집 가디언 상한)
SENS_WINDOW = 0.2          # 토픽 안정성: 최소 묶음 크기 ±20%
UNSTABLE_RATIO = 2.0       # 이웃한 두 설정의 토픽 수가 2배 넘게 다르면 '불안정'
DEF_REUSE_GAP = timedelta(minutes=15)   # 주제 정의가 실행 시작 15분 이전이면 '앞서 만든 기준 재사용'으로 보고 비용에서 뺌


# ------------------------------------------------------------------ 읽기 도구
def now_kst():
    """만든 시각(한국 시간). 시간대 자료가 없는 환경이면 컴퓨터 시간대로."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
    except Exception:
        return datetime.now().astimezone().isoformat(timespec="seconds")

def load(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def rows(run_id):
    p = RUNS / run_id / "trace.jsonl"
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def ts(run_id):
    """실행 ID 앞 15자(YYYYMMDD-HHMMSS) → 시각."""
    try:
        return datetime.strptime(run_id[:15], "%Y%m%d-%H%M%S")
    except ValueError:
        return None


def rel(p):
    return str(Path(p).relative_to(ROOT))


def norm_key(k):
    return k.replace("-", "_")


# ------------------------------------------------------------------ 표 1: 실행별 측정
def stage_dirs(m):
    """이 실행이 남긴 단계 실행 폴더들. manifest의 dirs(새 실행)와 stages(모든 실행)를 합친다.
    dirs가 없는 옛 실행은 시작~끝 시각 사이에 만들어진 폴더를 찾아 더한다(실패해서 stages가 비어 있는 경우 대비)."""
    out, notes = {}, []
    for k, v in (m.get("dirs") or {}).items():
        if v:
            out[norm_key(k)] = v
    for k, v in (m.get("stages") or {}).items():
        if v:
            out.setdefault(norm_key(k), v)
    created = datetime.fromisoformat(m["created"])
    if "dirs" not in m and m.get("mode") == "live":
        end = datetime.fromisoformat(m.get("updated") or m["created"]) + timedelta(seconds=5)
        claimed = set(out.values())
        for d in sorted(RUNS.iterdir()):
            t = ts(d.name)
            if d.is_dir() and t and created <= t <= end and not d.name.endswith("-pipeline") and d.name not in claimed:
                label = norm_key(d.name[16:])
                out.setdefault(label, d.name)
                notes.append(f"{d.name}: manifest에 없어 시작~끝 시각으로 찾음")
    # 주제 정의는 웹에서 실행 직전에 만든다. 훨씬 앞서 만든 기준을 다시 쓴 경우는 이 실행의 비용이 아니다.
    reused = None
    if out.get("definition"):
        t = ts(out["definition"])
        if t and t < created - DEF_REUSE_GAP:
            reused = out.pop("definition")
            notes.append(f"주제 정의 {reused}: 앞서 만든 기준 재사용 → 호출·비용에서 뺌")
    return {k: v for k, v in out.items() if (RUNS / v).is_dir()}, reused, notes


def guard_events(run_ids):
    """trace에서 가드레일이 실제로 작동한 흔적을 센다."""
    ev = {"format_retry": 0, "tag_dropped": 0, "no_change_accept": 0, "name_format_fail": 0, "recluster": 0,
          "key_redacted": 0}
    for rid in set(run_ids):
        p = RUNS / rid / "trace.jsonl"
        if p.exists():
            ev["key_redacted"] += p.read_text(encoding="utf-8").count("***")
        for r in rows(rid):
            inp, out = str(r.get("input")), str(r.get("output"))
            if r.get("tool") == "llm" and "시도 2" in inp:
                ev["format_retry"] += 1
            if r.get("tool") == "guard":
                if "태그 검증" in inp:
                    ev["tag_dropped"] += 1
                if "변경 없음" in inp:
                    ev["no_change_accept"] += 1
                if r.get("step") == "토픽 이름" and "형식 실패" in out:
                    ev["name_format_fail"] += 1
                if "'다시 묶기': True" in out:
                    ev["recluster"] += 1
    return ev


def topic_outputs(topics_id):
    """토픽 결과 파일에서 이름·인사이트 장치의 작동 결과를 센다(파일의 마지막 상태)."""
    d = RUNS / topics_id if topics_id else None
    t = load(d / "topics.json") if d else None
    ins = load(d / "insights.json") if d else None
    out = {"keyword_names": None, "retry_names": None, "insight_number_fail": None, "insight_fallback": None,
           "insight_unchecked": None}
    if t:
        named = [x for x in t if x.get("topic", 0) >= 0]
        if any("name_source" in x for x in named):
            out["keyword_names"] = sum(x.get("name_source") == "keywords" for x in named)
            out["retry_names"] = sum(x.get("name_source") == "llm-retry" for x in named)
    if ins:
        out["insight_number_fail"] = sum(not i.get("verified") for i in ins)
        out["insight_fallback"] = sum(i.get("written_by") == "code-fallback" for i in ins)
        out["insight_unchecked"] = sum(i.get("interpretation") == "unchecked" for i in ins)
    return out


def measure(path):
    m = load(path)
    rid = path.parent.name
    dirs, reused, notes = stage_dirs(m)
    calls = {k: 0 for k in API_TOOLS}
    cost, stage_cost = 0.0, {}
    for k, d in dirs.items():
        sm = load(RUNS / d / "summary.json")
        if sm:                                   # 단계가 끝까지 갔으면 그 단계의 summary.json
            for t in API_TOOLS:
                calls[t] += (sm.get("api_calls") or {}).get(t, 0)
            c = sm.get("cost_usd") or 0.0
        else:                                    # 도중에 멈춘 단계는 trace.jsonl을 직접 더한다
            c = 0.0
            for r in rows(d):
                if r.get("tool") in calls:
                    calls[r["tool"]] += r.get("api_calls") or 0
                c += r.get("cost_usd") or 0
            notes.append(f"{d}: summary.json이 없어(도중에 멈춤) trace.jsonl을 더함")
        stage_cost[k] = round(c, 6)
        cost += c
    summ = load(path.parent / "summary.json") or {}
    created, updated = datetime.fromisoformat(m["created"]), datetime.fromisoformat(m.get("updated") or m["created"])
    total = summ.get("total_sec")
    if total is None:
        total = round((updated - created).total_seconds(), 1)
        notes.append("총 시간: summary.json이 없어 manifest의 created~updated로 계산")
    ss = m.get("stage_sec") or {}
    stage_sec = {k: ss.get(k) for k in STAGES}
    if not stage_sec["definition"] and m.get("stages", {}).get("definition") and not reused:
        stage_sec["definition"] = (load(RUNS / m["stages"]["definition"] / "summary.json") or {}).get("total_sec")
        notes.append("주제 정의 시간: 실행 전에 웹에서 만든 정의 실행의 summary.json (웹 흐름상 사람이 답을 고르는 시간이 들어 있을 수 있음)")
    status = m.get("status")
    err = (m.get("error") or "").strip()
    ev = guard_events(dirs.values())
    to = topic_outputs(dirs.get("topics"))
    tc = load(RUNS / dirs["topics"] / "diagnostics.json") if dirs.get("topics") else None
    guards = {
        "preflight_stop": int(status == "failed" and m.get("current_stage") == "preflight"),
        "insufficient_stop": int(status == "insufficient"),
        "guardian_cap_stop": int(status == "failed" and m.get("current_stage") == "check"),
        "budget_stop": int("비용 상한" in err),
        "recluster": int(bool(((tc or {}).get("cluster_choice") or {}).get("triggered"))) or ev["recluster"],
        **{k: ev[k] for k in ("format_retry", "tag_dropped", "no_change_accept", "name_format_fail", "key_redacted")},
        **to,
    }
    api_total = sum(calls.values())
    stopped = None
    if status in ("failed", "insufficient"):
        stopped = {"stage": m.get("current_stage"), "stage_ko": STAGE_KO.get(m.get("current_stage"), m.get("current_stage")),
                   "before_any_api": api_total == 0, "error": err.splitlines()[0][:160] if err else None}
    collect_guardian = sum((r.get("api_calls") or 0) for r in rows(dirs["collect"]) if r.get("tool") == "guardian") \
        if dirs.get("collect") else None
    return {
        "run_id": rid, "topic": m.get("topic"), "mode": m.get("mode"), "status": status,
        "approval": m.get("approval"), "dry_run": m.get("dry_run"), "source_run": m.get("source_run"),
        "total_sec": total, "stage_sec": stage_sec,
        "llm_calls": calls["llm"], "guardian_calls": calls["guardian"], "openalex_calls": calls["openalex"],
        "collect_guardian_calls": collect_guardian, "cost_usd": round(cost, 4), "stage_cost_usd": stage_cost,
        "guards": guards, "stopped": stopped, "stage_dirs": dirs, "definition_reused": reused,
        "sources": [rel(path)] + [f"runs/{d}/summary.json" if (RUNS / d / "summary.json").exists() else f"runs/{d}/trace.jsonl" for d in dirs.values()], "notes": notes,
    }


def summarize(live):
    fin = [r for r in live if r["status"] in ("done", "failed", "insufficient")]
    done = [r for r in fin if r["status"] == "done"]
    auto = [r for r in done if r["approval"] in ("rule", "auto")]   # 웹 자동 승인: 사람 대기 시간이 없음
    t = [r["total_sec"] for r in auto]
    stage_llm_max = max((c for r in live for c in r["stage_cost_usd"].values()), default=None)
    cg = [r["collect_guardian_calls"] for r in live if r["collect_guardian_calls"] is not None]
    return {
        "live_runs": len(live), "finished": len(fin),
        "by_status": {s: sum(r["status"] == s for r in fin) for s in ("done", "failed", "insufficient")},
        "success_rate": round(len(done) / len(fin), 3) if fin else None,
        "time_auto_approval": {"n": len(t), "median_sec": statistics.median(t) if t else None,
                               "max_sec": max(t) if t else None,
                               "note": "웹 자동 승인(approval=rule) 완료 실행만. approval=ask 실행은 사람 승인 대기가 섞여 뺌"},
        "cost_per_run_max_usd": max((r["cost_usd"] for r in live), default=None),
        "cost_per_stage_max_usd": round(stage_llm_max, 4) if stage_llm_max is not None else None,
        "budget_usd": BUDGET_USD,
        "budget_note": "상한은 단계 실행(트레이서) 하나에 걸린다. 실행 전체 비용이 상한 아래면 어느 단계도 상한에 닿지 않은 것",
        "collect_guardian_max": max(cg) if cg else None, "guardian_cap": GUARDIAN_CAP,
        "guardian_note": "본수집 단계의 가디언 호출. 사전 점검·규모 점검이 남은 호출을 확인하는 1회씩은 trace에 호출 수로 남지 않음",
    }


# ------------------------------------------------------------------ 표 2: 안전과 통제 6항목
def safety_table(live):
    def total(key):
        return sum((r["guards"].get(key) or 0) for r in live)
    n = len(live)
    trace_rows = sum(len(rows(d)) for r in live for d in r["stage_dirs"].values())
    return [
        {"item": "① 하네스", "devices": "단계 순서 고정(코드), 모델명 .env 고정, 시드 42, 설정을 params.json에 기록",
         "files": "src/pipeline.py, src/llm.py, src/topics.py",
         "triggered": {"live 실행 수(매번 같은 순서)": n},
         "origin": "온도를 지정할 수 없어 판정이 흔들림 → 무작위성은 시드·결정 규칙으로 다룸 (D-A06)"},
        {"item": "② 입력 가드레일", "devices": "수집 문서는 <documents> 자료로만 전달, 기록 전 키 값 가림(redact)",
         "files": "src/relevance.py, src/topics_name.py, src/tracing.py",
         "triggered": {"기록에서 가려진 키(***)": total("key_redacted")},
         "origin": "오류 메시지에 요청 주소와 함께 키가 찍힘 (DEVLOG 12/11)"},
        {"item": "③ 실행 가드레일", "devices": "사전 점검, 문서 부족 점검(150건), 본수집 가디언 상한 120회, 실행당 LLM 비용 상한 $0.50, ReAct 최대 회차",
         "files": "src/pipeline.py, src/llm.py, src/agent_collect.py",
         "triggered": {"사전 점검 멈춤": total("preflight_stop"), "문서 부족 멈춤": total("insufficient_stop"),
                       "가디언 상한 멈춤": total("guardian_cap_stop"), "비용 상한 멈춤": total("budget_stop")},
         "origin": "가상환경 없이 시작해 가디언을 쓴 뒤 실패(D-C05), 글이 너무 적어 토픽 단계 오류(D-C09), 기후변화 본수집 가디언 116회(D-A09)"},
        {"item": "④ 출력 가드레일", "devices": "JSON 형식 검사·재요청, 태그 후보 검사, '수정'인데 변경 없으면 수용, 이름 검사·키워드 이름, 한 덩어리 묶기 다시 고르기",
         "files": "src/llm.py, src/agent_collect.py, src/topics_name.py, src/topics.py",
         "triggered": {"형식 재요청": total("format_retry"), "태그 버림": total("tag_dropped"),
                       "변경 없음→수용": total("no_change_accept"), "이름 형식 실패": total("name_format_fail"),
                       "키워드 이름(토픽 수)": total("keyword_names"), "다시 짓기 이름(토픽 수)": total("retry_names"),
                       "다시 묶기": total("recluster")},
         "origin": "LLM이 빈 태그 칸에 따옴표를 써 가디언 400(DEVLOG 12/12), 독서 말뭉치가 한 덩어리로 묶임(D-B21)"},
        {"item": "⑤ 검증된 결과", "devices": "인사이트 숫자 대조, 해석 확인, 실패 시 코드 문장으로 교체, 주제 A 사람 검토",
         "files": "src/insight.py, web/static/app.js",
         "triggered": {"숫자 대조 실패(최종 파일)": total("insight_number_fail"), "코드 문장 교체": total("insight_fallback"),
                       "해석 확인 못 함(unchecked)": total("insight_unchecked")},
         "origin": "기후변화 첫 실행에서 숫자 대조 실패·한자 섞인 이름이 통과 (D-034, D-B18)"},
        {"item": "⑥ 트레이싱·비용·Latency", "devices": "단계마다 trace.jsonl(시간·호출·토큰·비용), summary.json, 실행 묶음 manifest",
         "files": "src/tracing.py, src/pipeline.py",
         "triggered": {"live 실행의 trace 줄 수": trace_rows},
         "origin": "첫 통합 실행에서 승인 대기 1,317초가 드러나 자동 승인으로 바꿈 (D-034)"},
    ]


# ------------------------------------------------------------------ 표 3: 품질
def relevance():
    out = []
    for f, label in (("eval/labels_result_v3.json", "3판(최종 말뭉치)"), ("eval/labels_result.json", "1판(출발점)")):
        r = load(ROOT / f)
        if not r:
            continue
        for src in ("news", "paper"):
            s = r["sources"][src]
            out.append({"topic": "AI와 노동", "version": label, "source": src,
                        "n_labels": sum(x["n"] for x in s["strata"]),
                        "precision": s["point"]["precision"], "precision_ci95": s["ci95"]["precision"],
                        "recall": s["point"]["recall"], "recall_ci95": s["ci95"]["recall"], "file": f})
    return out


def stability(used_by):
    out = []
    for d in sorted(RUNS.glob("*-topics")):
        diag, params = load(d / "diagnostics.json"), load(d / "params.json")
        if not diag or not params or not diag.get("sensitivity"):
            continue
        h = params.get("hdbscan") or {}
        base = h.get("rule_size") or h.get("min_cluster_size")
        sens = sorted([s for s in diag["sensitivity"] if s.get("method", "eom") == "eom"], key=lambda s: s["min_cluster_size"])
        win = [s for s in sens if abs(s["min_cluster_size"] - base) <= SENS_WINDOW * base]
        unstable = []
        for a, b in zip(sens, sens[1:]):
            lo, hi = sorted([a["n_topics"], b["n_topics"]])
            if hi > UNSTABLE_RATIO * max(lo, 1) or (lo == 0 and hi > 0):
                unstable.append(f"{a['min_cluster_size']}→{b['min_cluster_size']}: {a['n_topics']}→{b['n_topics']}")
        cc = diag.get("cluster_choice") or {}
        out.append({"topics_run": d.name, "corpus": params.get("corpus"), "used_by": used_by.get(d.name, []),
                    "min_cluster_size": h.get("min_cluster_size"), "method": h.get("method", "eom"), "rule_size": base, "n_topics": diag.get("n_topics"),
                    "outlier_share": diag.get("outlier_share"),
                    "window": f"{base}±20% ({len(win)}개 설정)",
                    "n_topics_range": [min(s["n_topics"] for s in win), max(s["n_topics"] for s in win)] if win else None,
                    "outlier_range": [min(s["outlier_share"] for s in win), max(s["outlier_share"] for s in win)] if win else None,
                    "unstable_steps": unstable, "recluster": bool(cc.get("triggered")),
                    "chosen_by": h.get("chosen_by"), "file": f"runs/{d.name}/diagnostics.json"})
    return out


def grounding(topic_runs, used_by):
    out = []
    for tid in topic_runs:
        d = RUNS / tid
        t, ins = load(d / "topics.json"), load(d / "insights.json")
        if not t:
            continue
        named = [x for x in t if x.get("topic", 0) >= 0]
        src = {}
        for x in named:
            k = x.get("name_source") or "기록 없음(이전 판)"
            src[k] = src.get(k, 0) + 1
        interp = {}
        for i in ins or []:
            k = i.get("interpretation") or "없음"
            interp[k] = interp.get(k, 0) + 1
        out.append({"topics_run": tid, "used_by": used_by.get(tid, []),
                    "names_verified": f"{sum(bool(x.get('name_verified')) for x in named)}/{len(named)}",
                    "name_source": src,
                    "insights_verified": f"{sum(bool(i.get('verified')) for i in ins)}/{len(ins)}" if ins else None,
                    "interpretation": interp or None,
                    "code_fallback": sum(i.get("written_by") == "code-fallback" for i in ins) if ins else None,
                    "human_approved": sum((i.get("human_review") or {}).get("status") == "approved" for i in ins) if ins else None,
                    "files": [f"runs/{tid}/topics.json", f"runs/{tid}/insights.json"]})
    return out


# ------------------------------------------------------------------ 모으기
def main():
    all_runs = [measure(p) for p in sorted(RUNS.glob("*-pipeline/manifest.json"))]
    live = [r for r in all_runs if r["mode"] == "live" and not r["dry_run"]]
    other = [r for r in all_runs if r not in live]
    used_by = {}
    for r in all_runs:
        tid = r["stage_dirs"].get("topics")
        if tid:
            used_by.setdefault(tid, []).append(f"{r['run_id']} ({r['mode']}, {r['topic']})")
    claimed = {d for r in all_runs for d in r["stage_dirs"].values()} | {r["definition_reused"] for r in all_runs}
    fixtures = sorted(p.name for p in (ROOT / "web" / "fixtures").glob("*")) if (ROOT / "web" / "fixtures").exists() else []
    excluded = {
        "dry_run_pipelines": [r["run_id"] for r in all_runs if r["dry_run"]],
        "fixtures": [f"web/fixtures/{x}" for x in fixtures],
        "trace_dir_outside_runs": "TRACE_DIR로 runs/ 밖에 쓴 시험 실행은 이 폴더에 없어 자동으로 빠짐",
        "single_stage_runs_outside_pipelines": sorted(d.name for d in RUNS.iterdir()
                                                      if d.is_dir() and not d.name.endswith("-pipeline") and d.name not in claimed),
    }
    topic_runs = sorted({r["stage_dirs"]["topics"] for r in all_runs if r["stage_dirs"].get("topics")})
    # 파이프라인 밖에서 다시 돌려 끝까지 간 결과(다시 묶기로 고른 독서 결과 등)도 근거 충실성 표에는 넣는다.
    # 이름·인사이트까지 가지 않은 중간 확인 실행(insights.json 없음)은 뺀다.
    for d in sorted(RUNS.glob("*-topics")):
        if (load(d / "params.json") or {}).get("hdbscan", {}).get("chosen_by") and d.name not in topic_runs \
                and (d / "insights.json").exists():
            topic_runs.append(d.name)
    card = {
        "generated": now_kst(),
        "rules": "새 API 호출·사람 판정 없음. runs/ 기록만 모아 계산(#13 최소판).",
        "table1_runs": {"summary": summarize(live), "live": live, "precomputed_backup": other},
        "table2_safety": safety_table(live),
        "table3_quality": {"relevance": relevance(),
                           "relevance_note": "정답 라벨은 AI와 노동에만 있다. 기후변화·독서·원격근무 등 다른 주제는 정답 라벨 없음.",
                           "topic_stability": stability(used_by),
                           "stability_note": "민감도 기록(diagnostics.json sensitivity, 같은 UMAP 좌표에서 최소 묶음 크기만 바꿈)으로 계산. 시드를 바꾼 안정성 실험은 12월 말.",
                           "grounding": grounding(topic_runs, used_by)},
        "excluded": excluded,
    }
    OUT_JSON.write_text(json.dumps(card, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    OUT_MD.write_text(to_md(card), encoding="utf-8")
    s = card["table1_runs"]["summary"]
    print(f"live 실행 {s['live_runs']}건 (끝난 것 {s['finished']}, 성공률 {s['success_rate']}) → {rel(OUT_JSON)}, {rel(OUT_MD)}")


# ------------------------------------------------------------------ Markdown
def fmt(v, nd=1):
    if v is None:
        return "–"
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)


def to_md(c):
    s = c["table1_runs"]["summary"]
    L = ["# 점수표 (최소판, #13)", "",
         f"만든 시각: {c['generated']} · `python eval/scorecard.py`로 다시 만들면 새 실행까지 반영. {c['rules']}", "",
         "## 표 1 · 실행별 측정 (mode=live)", "",
         f"- 성공률: {s['by_status']['done']}/{s['finished']} = {fmt(s['success_rate'], 2)} (실패 {s['by_status']['failed']}, 문서 부족 멈춤 {s['by_status']['insufficient']})",
         f"- 총 시간(웹 자동 승인 완료 {s['time_auto_approval']['n']}건): 중앙값 {fmt(s['time_auto_approval']['median_sec'])}초, 최댓값 {fmt(s['time_auto_approval']['max_sec'])}초",
         f"- 실행당 비용 최댓값 ${fmt(s['cost_per_run_max_usd'], 4)} · 단계 하나의 비용 최댓값 ${fmt(s['cost_per_stage_max_usd'], 4)} (상한 ${s['budget_usd']}, 단계마다)",
         f"- 본수집 가디언 최대 {s['collect_guardian_max']}회 (상한 {s['guardian_cap']}회). {s['guardian_note']}", "",
         "| 실행 | 주제 | 결과 | 승인 | 총 시간(초) | 정의 | 수집 계획 | 본수집 | 판정 | 토픽 | LLM | 가디언 | OpenAlex | 비용($) | 형식 재요청 | 작동한 가드레일 | 멈춘 단계 |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    names = {"preflight_stop": "사전 점검 멈춤", "insufficient_stop": "문서 부족 멈춤", "guardian_cap_stop": "가디언 상한 멈춤",
             "budget_stop": "비용 상한 멈춤", "recluster": "다시 묶기", "tag_dropped": "태그 버림",
             "no_change_accept": "변경 없음→수용", "name_format_fail": "이름 형식 실패", "keyword_names": "키워드 이름",
             "retry_names": "다시 짓기 이름", "insight_number_fail": "숫자 대조 실패", "insight_fallback": "코드 문장 교체",
             "insight_unchecked": "해석 unchecked", "key_redacted": "키 가림"}
    for r in c["table1_runs"]["live"]:
        g = ", ".join(f"{names[k]} {v}" for k, v in r["guards"].items() if k in names and v)
        st = r["stopped"]
        stop = f"{st['stage_ko']} ({'API 쓰기 전' if st['before_any_api'] else 'API 쓴 뒤'})" if st else ""
        ss = r["stage_sec"]
        L.append(f"| {r['run_id']} | {r['topic']} | {r['status']} | {r['approval']} | {fmt(r['total_sec'])} | "
                 f"{fmt(ss['definition'])} | {fmt(ss['agent_collect'])} | {fmt(ss['collect'])} | {fmt(ss['screen'])} | {fmt(ss['topics'])} | "
                 f"{r['llm_calls']} | {r['guardian_calls']} | {r['openalex_calls']} | {fmt(r['cost_usd'], 4)} | "
                 f"{r['guards']['format_retry']} | {g or '–'} | {stop or '–'} |")
    L += ["", "실행마다 출처는 `scorecard.json`의 sources, 계산 메모는 notes. approval=ask 실행의 수집 계획 시간에는 사람 승인 대기가 들어 있다. "
          "이름·인사이트 칸(키워드 이름, 숫자 대조 실패, 해석 unchecked 등)은 그 실행의 토픽 폴더 파일의 마지막 상태라, 나중에 다시 확인한 결과가 섞일 수 있다.", "",
          "미리 돌린 결과·백업 묶음 (표 1 집계에서 뺌): " +
          ", ".join(f"{r['run_id']} ({r['mode']}, {r['topic']}{', 원본 ' + r['source_run'] if r['source_run'] else ''})"
                    for r in c["table1_runs"]["precomputed_backup"]), "",
          "## 표 2 · 안전과 통제 6항목", "",
          "| 항목 | 장치 | 파일 | 실제 작동 횟수 (live 실행) | 계기가 된 실패 |", "|---|---|---|---|---|"]
    for x in c["table2_safety"]:
        trig = ", ".join(f"{k} {v}" for k, v in x["triggered"].items())
        L.append(f"| {x['item']} | {x['devices']} | {x['files']} | {trig} | {x['origin']} |")
    q = c["table3_quality"]
    L += ["", "## 표 3 · 품질", "", "### 관련성 (정답 라벨)", "",
          "| 주제 | 판 | 출처 | 라벨 수 | 정밀도 [95% 구간] | 재현율 [95% 구간] | 파일 |", "|---|---|---|---|---|---|---|"]
    for x in q["relevance"]:
        L.append(f"| {x['topic']} | {x['version']} | {x['source']} | {x['n_labels']} | {x['precision']:.3f} "
                 f"[{x['precision_ci95'][0]:.3f}, {x['precision_ci95'][1]:.3f}] | {x['recall']:.3f} "
                 f"[{x['recall_ci95'][0]:.3f}, {x['recall_ci95'][1]:.3f}] | {x['file']} |")
    L += ["", q["relevance_note"], "", "### 토픽 안정성 (민감도 기록)", "", q["stability_note"],
          " ±20% 범위와 불안정 판정은 기본 방식(eom) 후보로 계산한다. 다시 묶기에서 leaf 방식을 고른 실행은 고른 결과와 범위가 다를 수 있다.", "",
          "| 토픽 실행 | 쓰임 | 최소 묶음·방식(규칙 크기) | 토픽 수 | 미분류 | ±20% 안 토픽 수 범위 | ±20% 안 미분류 범위 | 불안정(이웃 설정 2배 넘게) | 다시 묶기 |",
          "|---|---|---|---|---|---|---|---|---|"]
    for x in q["topic_stability"]:
        L.append(f"| {x['topics_run']} | {'; '.join(x['used_by']) or '파이프라인 밖'} | {x['min_cluster_size']} {x['method']} ({x['rule_size']}) | "
                 f"{x['n_topics']} | {fmt(x['outlier_share'], 3)} | {x['n_topics_range']} | {x['outlier_range']} | "
                 f"{'; '.join(x['unstable_steps']) or '없음'} | {'예' if x['recluster'] else '아니오'} |")
    L += ["", "### 근거 충실성 (이름·인사이트 검사, 파일의 마지막 상태)", "",
          "| 토픽 실행 | 쓰임 | 이름 검사 통과 | 이름 출처 | 인사이트 숫자 대조 | 해석 확인 | 코드 문장 | 사람 승인 |",
          "|---|---|---|---|---|---|---|---|"]
    for x in q["grounding"]:
        L.append(f"| {x['topics_run']} | {'; '.join(x['used_by']) or '파이프라인 밖'} | {x['names_verified']} | "
                 f"{json.dumps(x['name_source'], ensure_ascii=False)} | {x['insights_verified'] or '–'} | "
                 f"{json.dumps(x['interpretation'], ensure_ascii=False) if x['interpretation'] else '–'} | "
                 f"{fmt(x['code_fallback'])} | {fmt(x['human_approved'])} |")
    e = c["excluded"]
    L += ["", "## 뺀 것", "",
          f"- 시험 실행(dry-run) 묶음: {', '.join(e['dry_run_pipelines']) or '없음'}",
          f"- 가짜 결과: {', '.join(e['fixtures']) or '없음'}",
          f"- {e['trace_dir_outside_runs']}",
          f"- 파이프라인에 묶이지 않은 단계 실행 {len(e['single_stage_runs_outside_pipelines'])}개(개발·재실행 기록, 표 1에 넣지 않음; 다시 묶기로 고른 토픽 결과는 표 3에 넣음). 목록은 scorecard.json", ""]
    return "\n".join(L)


if __name__ == "__main__":
    main()
