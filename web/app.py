"""토픽 레이더 분석 화면 서버 (Flask). 13주차 ad-decision의 Flask 뼈대에서 필요한 장치만 가져왔다 (D-C02).

- 서버는 숫자를 만들지 않는다. 토픽 결과 파일(데이터 약속 3)과 실행 기록(4)을 읽고,
  화면에 쓰는 비교 숫자는 compare.py의 정해진 규칙으로 계산한다 (D-005).
- 화면: 상단 조건 바 + 탭(요약 · 추이 · 언론 vs 학계 · 하위 주제 지도 · 문서 · 실행 기록).

실행 (맥 터미널):  cd ~/topic-radar && source .venv/bin/activate && python web/app.py
접속: http://127.0.0.1:5001
고르기(환경변수, 비우면 자동):
  TOPIC_RESULT_DIR=runs/<토픽ID>   RUN_DIR=runs/<실행ID>   APPROVAL=runs/<수집계획ID>/approval.json
  CORPUS=data/<판정ID>/corpus.jsonl (대표 문서 제목)   TOPIC_LABEL="AI와 노동"
"""
import json
import os
from pathlib import Path

from flask import Flask, jsonify

import compare

APP_DIR = Path(__file__).resolve().parent
ROOT = APP_DIR.parent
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
    return _env_path("TOPIC_RESULT_DIR") or _newest("*topics*", "shares.csv") or FIXTURES / "fake-topics"


def run_dir():
    return _env_path("RUN_DIR") or _newest("*pipeline*", "trace.jsonl") or FIXTURES / "fake-run"


def approval_path():
    p = _env_path("APPROVAL")
    if p:
        return p
    d = _newest("*agent-collect*", "approval.json")
    return d / "approval.json" if d else None


def corpus_path():
    p = _env_path("CORPUS")
    if p:
        return p
    d = _newest("20*", "corpus.jsonl", base="data")   # 날짜로 시작하는 판정 결과만 (data/dev-mitwal 제외)
    return d / "corpus.jsonl" if d else None


def label(p):
    return str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)


# ---------- API ----------

@app.get("/")
def index():
    return app.send_static_file("index.html")


@app.get("/api/result")
def result():
    d = result_dir()
    try:
        topics, shares, coords, insights, docs = compare.load(d, corpus_path())
        rows = compare.summarize(topics, shares)
        kpis = compare.kpis(rows, shares)
    except (FileNotFoundError, KeyError, ValueError, StopIteration) as e:
        return jsonify(error=f"토픽 결과를 읽지 못했습니다 ({label(d)}): {e}"), 422
    return jsonify(
        source=label(d), fake=d.is_relative_to(FIXTURES), topic_label=os.environ.get("TOPIC_LABEL", "AI와 노동"),
        years=compare.years(shares), min_total=compare.MIN_TOTAL,
        windows={c: dict(zip(("start", "end"), compare.window(shares, c)[:2])) for c in ("news", "paper")},
        kpis=kpis, rows=rows, shares=shares, insights=insights, docs=docs, gaps=compare.gaps(topics, shares),
        coords=[{"topic": k, "x": v[0], "y": v[1]} for k, v in coords.items()])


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
