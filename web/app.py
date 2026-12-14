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
import os
from datetime import date
from pathlib import Path

from flask import Flask, Response, jsonify, request

import compare
import report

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


@app.get("/analysis")
def analysis():
    return app.send_static_file("analysis.html")      # 3페이지 (분석 결과), ?run=<실행 묶음 ID>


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
    app.run(host="127.0.0.1", port=5001, debug=True)
