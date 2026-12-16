"""토픽 레이더 분석 화면 서버 (Flask). 13주차 ad-decision의 Flask 뼈대에서 필요한 장치만 가져왔다 (D-029).

- 서버는 결과 파일(데이터 약속 3·4)을 읽고, 화면용 숫자는 compare.py의 정해진 규칙으로 계산한다 (D-005).
- 분석 화면: 조건 바(출처 언론·학계 체크) + 탭 4개(요약 · 하위 주제 지도 · 시간에 따른 변화 · 출처별 비교) (D-C03)
  + Markdown 다운로드 + 실행 기록 펼치기.

실행 (맥 터미널):  cd ~/topic-radar && source .venv/bin/activate && python web/app.py
접속: http://127.0.0.1:5001
고르기(환경변수, 비우면 자동):
  TOPIC_RESULT_DIR=runs/<토픽ID>   RUN_DIR=runs/<실행ID>   APPROVAL=runs/<수집계획ID>/approval.json
  CORPUS=data/<판정ID>/corpus.jsonl (비우면 토픽 결과의 params.json에 적힌 말뭉치)   TOPIC_LABEL="AI와 노동"
"""
import json
import re
import os
from datetime import date, datetime
from pathlib import Path

from flask import Flask, Response, jsonify, request

import compare
import explore
import report
import runner

APP_DIR = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("TOPIC_RADAR_ROOT", APP_DIR.parent))
FIXTURES = APP_DIR / "fixtures"

app = Flask(__name__, static_folder="static", static_url_path="")
app.json.ensure_ascii = False


# ---------- 어떤 결과를 보여 줄지 ----------

def _env_path(name):
    v = os.environ.get(name)
    if not v:
        return None
    return Path(v) if Path(v).is_absolute() else ROOT / v


def _newest(pattern, must_have, base="runs"):
    dirs = [p for p in (ROOT / base).glob(pattern) if (p / must_have).exists()]
    return max(dirs, key=lambda p: p.name) if dirs else None


def manifests():
    """실행 묶음 목록 (데이터 약속 5절 (5)). 최근 것부터."""
    out = []
    for p in sorted((ROOT / "runs").glob("*-pipeline/manifest.json"), reverse=True):
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):
            continue
    return out


def manifest(run_id):
    if not run_id:
        return None
    p = ROOT / "runs" / Path(run_id).name / "manifest.json"      # Path().name: 다른 폴더를 가리키는 값 막기
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def current_manifest():
    """?run=<실행 묶음 ID>가 있으면 그것, 없으면 가장 최근 완료된 묶음."""
    m = manifest(request.args.get("run"))
    if m is None and not request.args.get("run"):
        m = next((x for x in manifests() if x.get("status") == "done" and not x.get("dry_run") and x["stages"].get("topics")
                  and (ROOT / "runs" / x["stages"]["topics"] / "shares.csv").exists()), None)
    return m


def result_dir():
    """토픽 결과: 환경변수 → 실행 묶음의 토픽 단계 → runs/ 안의 가장 최근 토픽 결과 → 가짜 결과."""
    env = _env_path("TOPIC_RESULT_DIR")
    if env:
        return env
    m = current_manifest()
    if m and m["stages"].get("topics"):
        return ROOT / "runs" / m["stages"]["topics"]
    return _newest("*-topics", "shares.csv") or FIXTURES / "fake-topics"


def run_dirs():
    """실행 기록 폴더들: 실행 묶음이면 단계 순서대로, 아니면 토픽 결과 폴더 하나 (없으면 가짜 기록)."""
    env = _env_path("RUN_DIR")
    if env:
        return [("", env)]
    m = current_manifest()
    if m:
        dirs = [(k, ROOT / "runs" / v) for k, v in m["stages"].items() if v]
        return [(k, d) for k, d in dirs if (d / "trace.jsonl").exists()] or [("", FIXTURES / "fake-run")]
    d = result_dir()
    return [("", d)] if (d / "trace.jsonl").exists() and (d / "summary.json").exists() else [("", FIXTURES / "fake-run")]


def approval_path():
    p = _env_path("APPROVAL")
    if p:
        return p
    m = current_manifest()
    if m and m["stages"].get("agent_collect"):
        return ROOT / "runs" / m["stages"]["agent_collect"] / "approval.json"
    d = _newest("*agent-collect*", "approval.json")
    return d / "approval.json" if d else None


def label(p):
    p = Path(p)
    return str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)


def sources_arg():
    s = [x for x in (request.args.get("src") or "news,paper").split(",") if x in compare.SOURCES]
    return s or list(compare.SOURCES)


def load_data():
    d = result_dir()
    return d, compare.load(d, _env_path("CORPUS"), ROOT)


# ---------- API ----------

@app.get("/")
def home():
    return app.send_static_file("home.html")          # 1·2·4페이지 (첫 화면 → 검색어 입력 → 분석 방법)


@app.get("/api/explore")
def api_explore():
    """데이터 살펴보기 탭 (R-04): 깔때기·표본 오차·기간·판정한 글 목록. 새 API 호출 없이 파일만 읽는다."""
    m = current_manifest()
    if not m or not (m.get("stages") or {}).get("screen"):
        return jsonify(error="이 결과에는 실행 묶음 기록이 없어 데이터 과정을 보여 줄 수 없어요."), 404
    try:
        data = compare.load(result_dir(), None, ROOT)
        names = {t["topic"]: t.get("name") or f"하위 주제 {t['topic']}" for t in data["topics"]}
    except Exception:
        names = {}
    return jsonify(explore.build(ROOT, m, names))


@app.get("/api/intro")
def intro():
    """첫 화면 '서비스 소개' 팝업 내용 (R-05): docs/service_intro.json을 요청마다 새로 읽는다."""
    p = ROOT / "docs" / "service_intro.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return jsonify(error="docs/service_intro.json이 아직 없습니다."), 404
    except json.JSONDecodeError as e:
        return jsonify(error=f"docs/service_intro.json 형식 오류: {e.lineno}번째 줄 ({e.msg})"), 500
    r = jsonify(data)
    r.headers["Cache-Control"] = "no-store"
    return r


@app.get("/api/method")
def method():
    """분석 방법 페이지 내용 (데이터 약속 (6), D-035): docs/method.json을 요청마다 새로 읽는다 → 파일을 고치면 새로고침만으로 반영."""
    p = ROOT / "docs" / "method.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return jsonify(error="docs/method.json이 아직 없습니다."), 404
    except json.JSONDecodeError as e:
        return jsonify(error=f"docs/method.json 형식 오류: {e.lineno}번째 줄 {e.colno}번째 글자 ({e.msg})"), 500
    r = jsonify(steps=data)
    r.headers["Cache-Control"] = "no-store"
    return r


@app.get("/share")
def home_share():
    return app.send_static_file("home.html")          # 공유용: 같은 화면에서 저장된 분석 목록만 숨김 (home.js, D-C08)


@app.get("/analysis")
def analysis():
    return app.send_static_file("analysis.html")      # 3페이지 (분석 결과), ?run=<실행 묶음 ID>


@app.get("/run")
def run_page():
    return app.send_static_file("run.html")           # 실행 중 화면 (#23), ?run=<실행 묶음 ID>


# ---------- 웹에서 실행 (#23, D-034): 주제 → 경계 질문 → 분석 시작 → 진행 ----------

def _topic(data):
    t = " ".join(str(data.get("topic") or "").split())
    if not t or len(t) > 60:
        raise runner.RunError("주제를 1~60자로 입력하세요.")
    return t


@app.post("/api/definition/draft")
def definition_draft():
    try:
        topic = _topic(request.get_json(silent=True) or {})
        if runner.is_case_topic(topic):        # 사례 주제는 사람이 다듬은 기준을 쓴다 (질문 없음)
            return jsonify(topic=topic, case=True)
        def_id, d = runner.draft(ROOT, topic)
    except runner.RunError as e:
        return jsonify(error=str(e)), e.status
    except Exception as e:                       # 시간 초과 등
        return jsonify(error=f"판정 기준 초안을 만들지 못했어요: {type(e).__name__}"), 502
    return jsonify(topic=topic, def_id=def_id, core=d.get("core"), include=d.get("include", []),
                   exclude=d.get("exclude", []), questions=d.get("questions", []))


@app.post("/api/start")
def start_run():
    data = request.get_json(silent=True) or {}
    try:
        topic = _topic(data)
        def_id = data.get("def_id")
        if def_id:
            def_id = Path(str(def_id)).name                    # 다른 폴더를 가리키는 값 막기
            dpath = ROOT / "runs" / def_id / "draft.json"
            if not dpath.exists():
                raise runner.RunError("판정 기준 초안을 찾지 못했어요. 처음부터 다시 시작하세요.", 404)
            qs = {q["id"]: {o["id"] for o in q["options"]} for q in json.loads(dpath.read_text(encoding="utf-8"))["questions"]}
            answers = {k: v for k, v in (data.get("answers") or {}).items() if k in qs and v in qs[k]}   # 모르는 값은 버림 → 추천 보기
            runner.apply(ROOT, def_id, answers)
        elif not runner.is_case_topic(topic):
            raise runner.RunError("경계 질문에 먼저 답해 주세요.")
        run_id = runner.start(ROOT, topic, def_id)
    except runner.RunError as e:
        return jsonify(error=str(e)), e.status
    return jsonify(run_id=run_id), 202


PROGRESS_STAGES = [("preflight", "사전 점검"), ("definition", "주제 정의"), ("agent_collect", "수집 계획 (ReAct)"),
                   ("check", "규모·가디언 점검"), ("collect", "본수집"), ("screen", "관련성 판정"), ("topics", "하위 주제·인사이트")]


def _trace_lines(d, limit=40):
    p = ROOT / "runs" / d / "trace.jsonl"
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines()[-limit:]:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def plain(step, tool, label):
    """실행 기록 한 줄을 사람이 읽는 말로 (D-C07, 사용자 요청: '실제로 하는 일' 표현). 모르는 줄은 기록 이름 그대로."""
    step = step or ""
    if label == "pipeline" and step.startswith("문서 부족"):
        return "관련 글이 너무 적어 분석을 멈춤"
    if label == "pipeline" and step != "검색 조건 승인":
        return f"'{step}' 단계를 마침"
    m = re.match(r"(\d+)회차 (생각|행동)", step)
    if m:
        n, kind = int(m.group(1)), m.group(2)
        if kind == "생각":
            return ("에이전트가 주제를 보고 어떤 검색어로 찾을지 처음 정함" if n == 0
                    else f"앞의 결과를 보고 검색어 조합을 고침 — 너무 넓으면 좁히고, 빠진 표현은 넣음 ({n + 1}번째 시도 준비)")
        if n == 0:
            return "가디언에 이 주제 전용 분류(태그)가 있는지 찾음"
        src = {"guardian": "기사", "openalex": "논문"}.get(tool, "기사·논문")
        return (f"처음 정한 검색어로 연도별 {src} 수를 셈 (본문은 아직 받지 않음)" if n == 1
                else f"고친 검색어로 {src} 수를 다시 셈 ({n}번째 시도)")
    if label == "agent-collect" and step.startswith("관련성 판정"):
        return "검색 결과 일부를 뽑아 읽고, 주제에 맞는 글의 비율을 확인함"
    if step.startswith("관련성 판정"):
        b = step.split()[-1]
        kind = "기사" if b.startswith("n") else "논문" if b.startswith("p") else "글"
        obj = {"기사": "기사를", "논문": "논문을"}.get(kind, "글을")
        return f"모은 {obj} 하나씩 읽고 판정 기준에 맞는지 판정함 — 맞는 글만 분석에 씀 ({kind} {int(b.split('-')[-1]) if b.split('-')[-1].isdigit() else b}번째 묶음)"
    if step == "수집":
        return {"guardian": "고른 검색어로 가디언 기사를 실제로 받음", "openalex": "고른 검색어로 OpenAlex 논문을 실제로 받음"}.get(
            tool, "고른 검색어로 기사와 논문을 실제로 받음")
    table = {
        "임베딩": "글마다 뜻을 숫자(임베딩)로 바꿈",
        "토픽모델": "뜻이 비슷한 글끼리 묶어 하위 주제를 찾음",
        "토픽 이름": "하위 주제마다 이름과 설명을 붙임",
        "기간 비교": "하위 주제의 연도별 비중과 변화를 계산함",
        "인사이트 문장": "계산한 숫자를 바탕으로 인사이트 문장을 씀",
        "해석 확인": "인사이트가 실제 글 내용과 맞는지 확인함",
        "숫자 대조·해석 확인": "인사이트의 숫자가 계산 결과와 같은지 대조함",
        "검색 조건 승인": "정해 둔 기준으로 가장 나은 검색 결과를 고름",
    }
    for k, v in table.items():
        if step.startswith(k):
            return v
    return step


@app.get("/api/progress")
def progress():
    m = manifest(request.args.get("run"))
    if m is None:
        return jsonify(error="없는 실행이에요."), 404
    sec = m.get("stage_sec") or {}
    stages = []
    for key, name in PROGRESS_STAGES:
        if key == "definition" and not m["stages"].get("definition") and "definition" not in sec:
            continue
        st = "done" if key in sec else "running" if m.get("current_stage") == key else "pending"
        if m["status"] == "failed" and m.get("current_stage") == key:
            st = "failed"
        if m["status"] == "insufficient" and m.get("current_stage") == key:
            st = "stopped"                                  # 문서 부족으로 멈춤 (#27) — 오류가 아님
        stages.append({"key": key, "name": name, "state": st, "sec": sec.get(key)})
    # 지금 하는 일: 단계들이 만든 기록 폴더의 trace를 시각 순으로 합쳐 마지막 몇 줄
    acts = []
    for label, d in [("pipeline", m["run_id"]), *(m.get("dirs") or {}).items()]:
        for r in _trace_lines(d):
            acts.append({"time": r.get("time"), "step": r.get("step"), "tool": r.get("tool"), "say": plain(r.get("step"), r.get("tool"), label),
                         "input": r.get("input") if isinstance(r.get("input"), str) else json.dumps(r.get("input"), ensure_ascii=False)[:160],
                         "sec": round((r.get("ms") or 0) / 1000, 1)})
    acts.sort(key=lambda x: x["time"] or "")
    created = datetime.fromisoformat(m["created"])
    end = datetime.now() if m["status"] == "running" else datetime.fromisoformat(m.get("updated") or m["created"])
    backup = next((x for x in manifests() if x["topic"] == m["topic"] and x["run_id"] != m["run_id"] and x.get("status") == "done"
                   and x["stages"].get("topics") and not x.get("dry_run")), None)
    return jsonify(run_id=m["run_id"], topic=m["topic"], status=m["status"], mode=m.get("mode"), error=m.get("error"),
                   current_stage=m.get("current_stage"), stages=stages, activity=acts[-10:],
                   elapsed_s=round((end - created).total_seconds()), approval_reason=m.get("approval_reason"),
                   guardian=m.get("guardian"), caps=m.get("caps"), job=runner.job_info(m["run_id"]),
                   backup=backup and {"run_id": backup["run_id"], "mode": backup.get("mode"), "created": backup.get("created")})


@app.get("/api/runs")
def runs():
    """저장된 분석 목록 (2페이지). 실행 중인 것도 함께."""
    keep = ("run_id", "topic", "created", "updated", "mode", "status", "current_stage", "caps", "stage_sec", "error", "dry_run")
    return jsonify(runs=[{k: m.get(k) for k in keep} | {"has_result": bool(m["stages"].get("topics"))} for m in manifests()])


@app.get("/api/result")
def result():
    try:
        d, data = load_data()
        view = compare.build(data, sources_arg())
        comp = compare.source_compare(data)
    except (FileNotFoundError, KeyError, ValueError, StopIteration) as e:
        return jsonify(error=f"토픽 결과를 읽지 못했습니다 ({label(result_dir())}): {e}"), 422
    m = current_manifest()
    return jsonify(
        source=label(d), fake=d.is_relative_to(FIXTURES), run=m and {k: m.get(k) for k in ("run_id", "mode", "status", "topic")},
        topic_label=(m or {}).get("topic") or os.environ.get("TOPIC_LABEL", "AI와 노동"),
        corpus=label(data["corpus"]) if data["corpus"] else None,
        view=view, compare=comp, insights=data["insights"], insight_notes=data["insight_notes"], docs=data["docs"],
        coords=[{"topic": k, "x": v[0], "y": v[1]} for k, v in data["coords"].items()],
        rules={"min_year_total": compare.MIN_YEAR_TOTAL, "min_cell_n": compare.MIN_CELL_N})


@app.get("/api/report.md")
def report_md():
    d, data = load_data()
    srcs = sources_arg()
    m = current_manifest()
    text = report.markdown(data, compare.build(data, srcs), (m or {}).get("topic") or os.environ.get("TOPIC_LABEL", "AI와 노동"), label(d),
                           fake=d.is_relative_to(FIXTURES))
    name = f"topic-radar-{date.today().isoformat()}-{'-'.join(srcs)}.md"
    return Response(text, mimetype="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


STAGE_LABEL = {"definition": "주제 정의", "agent_collect": "수집 계획", "collect": "본수집", "screen": "관련성 판정", "topics": "하위 주제"}


@app.get("/api/run")
def run():
    """실행 기록. 실행 묶음이면 단계별 기록을 차례로 이어 붙이고 시간·비용·호출 수를 더한다."""
    steps, total = [], {"total_sec": 0.0, "cost_usd": 0.0, "api_calls": {}}
    dirs = run_dirs()
    for stage, d in dirs:
        try:
            for line in (d / "trace.jsonl").read_text(encoding="utf-8").splitlines():
                if line.strip():
                    steps.append({**json.loads(line), "stage": STAGE_LABEL.get(stage, "")})
            s = json.loads((d / "summary.json").read_text(encoding="utf-8")) if (d / "summary.json").exists() else {}
        except (OSError, json.JSONDecodeError) as e:
            return jsonify(error=f"실행 기록을 읽지 못했습니다 ({label(d)}): {e}"), 422
        total["total_sec"] += s.get("total_sec") or 0
        total["cost_usd"] += s.get("cost_usd") or 0
        for k, v in (s.get("api_calls") or {}).items():
            total["api_calls"][k] = total["api_calls"].get(k, 0) + v
    m = current_manifest()
    return jsonify(source=m["run_id"] if m else label(dirs[0][1]), fake=dirs[0][1].is_relative_to(FIXTURES),
                   steps=steps, summary=total, stage_sec=(m or {}).get("stage_sec"))


@app.get("/api/query")
def query():
    """사람이 승인한 수집 검색식 (조건 바의 '검색식 보기')."""
    p = approval_path()
    if p is None or not p.exists():
        return jsonify(source=None, queries={})
    a = json.loads(p.read_text(encoding="utf-8"))
    return jsonify(source=label(p), queries=a.get("queries", {}),
                   rounds={"news": a.get("news_round"), "paper": a.get("paper_round")})


if __name__ == "__main__":
    # macOS는 5000번을 AirPlay 수신이 쓰므로 5001번을 쓴다
    # 실행 중인 분석을 서버가 들고 있으므로 코드가 바뀌어도 서버를 다시 띄우지 않는다(use_reloader=False).
    # threaded: 한 창이 초안(약 12초)을 기다리는 동안에도 다른 창이 응답받게.
    app.run(host="127.0.0.1", port=5001, debug=os.environ.get("FLASK_DEBUG") == "1", use_reloader=False, threaded=True)
