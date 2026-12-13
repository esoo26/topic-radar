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


def result_dir():
    """토픽 결과: 환경변수 → runs/ 안의 가장 최근 토픽 결과(shares.csv 있는 것) → 가짜 결과."""
    return _env_path("TOPIC_RESULT_DIR") or _newest("*-topics", "shares.csv") or FIXTURES / "fake-topics"


def run_dir():
    """실행 기록: 환경변수 → 가장 최근 파이프라인 실행 → 토픽 결과 폴더의 기록 → 가짜 기록."""
    p = _env_path("RUN_DIR") or _newest("*pipeline*", "trace.jsonl")
    if p:
        return p
    d = result_dir()
    return d if (d / "trace.jsonl").exists() and (d / "summary.json").exists() else FIXTURES / "fake-run"


def approval_path():
    p = _env_path("APPROVAL")
    if p:
        return p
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
def index():
    return app.send_static_file("index.html")


@app.get("/api/result")
def result():
    try:
        d, data = load_data()
        view = compare.build(data, sources_arg())
        comp = compare.source_compare(data)
    except (FileNotFoundError, KeyError, ValueError, StopIteration) as e:
        return jsonify(error=f"토픽 결과를 읽지 못했습니다 ({label(result_dir())}): {e}"), 422
    return jsonify(
        source=label(d), fake=d.is_relative_to(FIXTURES), topic_label=os.environ.get("TOPIC_LABEL", "AI와 노동"),
        corpus=label(data["corpus"]) if data["corpus"] else None,
        view=view, compare=comp, insights=data["insights"], docs=data["docs"],
        coords=[{"topic": k, "x": v[0], "y": v[1]} for k, v in data["coords"].items()],
        rules={"min_year_total": compare.MIN_YEAR_TOTAL, "min_cell_n": compare.MIN_CELL_N})


@app.get("/api/report.md")
def report_md():
    d, data = load_data()
    srcs = sources_arg()
    text = report.markdown(data, compare.build(data, srcs), os.environ.get("TOPIC_LABEL", "AI와 노동"), label(d),
                           fake=d.is_relative_to(FIXTURES))
    name = f"topic-radar-{date.today().isoformat()}-{'-'.join(srcs)}.md"
    return Response(text, mimetype="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/api/run")
def run():
    d = run_dir()
    try:
        steps = [json.loads(line) for line in (d / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        summary = json.loads((d / "summary.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError) as e:
        return jsonify(error=f"실행 기록을 읽지 못했습니다 ({label(d)}): {e}"), 422
    return jsonify(source=label(d), fake=d.is_relative_to(FIXTURES), steps=steps, summary=summary)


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
