"""토픽 레이더 화면 서버 (Flask). 13주차 ad-decision 뼈대를 토픽 레이더에 맞게 고친 것 (D-027).

- 서버는 숫자를 만들지 않는다. 토픽 결과 파일(데이터 약속 3)과 실행 기록(4)을 읽고,
  결론·선택지는 compare.py의 정해진 규칙으로 계산한다 (D-005).
- 고른 하위 주제와 이유, 대표 문서 읽기 체크리스트는 SQLite(web/db/app.db)에 남긴다.

실행 (맥 터미널):  cd ~/topic-radar && source .venv/bin/activate && python web/app.py
접속: http://127.0.0.1:5001
결과 폴더 고르기:  TOPIC_RESULT_DIR=runs/<토픽ID>  RUN_DIR=runs/<실행ID>  (비우면 아래 규칙으로 찾는다)
"""
import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path

from flask import Flask, g, jsonify, request

import compare

APP_DIR = Path(__file__).resolve().parent
ROOT = APP_DIR.parent
FIXTURES = APP_DIR / "fixtures"
DB_PATH = Path(os.environ.get("TOPIC_RADAR_DB", APP_DIR / "db" / "app.db"))
SCHEMA_PATH = APP_DIR / "db" / "schema.sql"

app = Flask(__name__, static_folder="static", static_url_path="")
app.json.ensure_ascii = False


# ---------- 어떤 결과를 보여 줄지 ----------

def _newest(pattern, must_have):
    dirs = [p for p in (ROOT / "runs").glob(pattern) if (p / must_have).exists()]
    return max(dirs, key=lambda p: p.name) if dirs else None


def result_dir():
    """토픽 결과 폴더: 환경변수 → runs/ 안의 가장 최근 토픽 결과 → 가짜 결과."""
    env = os.environ.get("TOPIC_RESULT_DIR")
    if env:
        return Path(env) if Path(env).is_absolute() else ROOT / env
    return _newest("*topics*", "shares.csv") or FIXTURES / "fake-topics"


def run_dir():
    env = os.environ.get("RUN_DIR")
    if env:
        return Path(env) if Path(env).is_absolute() else ROOT / env
    return _newest("*pipeline*", "trace.jsonl") or FIXTURES / "fake-run"


def label(p):
    return str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)


# ---------- 저장소 (SQLite) ----------

def now():
    return datetime.now().isoformat(timespec="seconds")


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = connect()
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.close()


def db():
    if "db" not in g:
        g.db = connect()
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def latest_decision(conn):
    r = conn.execute("SELECT * FROM decisions ORDER BY id DESC LIMIT 1").fetchone()
    if r is None:
        return None
    tasks = conn.execute("SELECT id, text, doc_id, done FROM tasks WHERE decision_id = ? ORDER BY position",
                         (r["id"],)).fetchall()
    return {**dict(r), "tasks": [{**dict(t), "done": bool(t["done"])} for t in tasks]}


# ---------- API ----------

@app.get("/")
def index():
    return app.send_static_file("index.html")


@app.get("/api/result")
def result():
    d = result_dir()
    try:
        topics, shares, coords, insights, docs = compare.load(d)
        rows = compare.summarize(topics, shares)
    except (FileNotFoundError, KeyError, ValueError, StopIteration) as e:
        return jsonify(error=f"토픽 결과를 읽지 못했습니다 ({label(d)}): {e}"), 422
    windows = {c: dict(zip(("start", "end"), compare.window(shares, c)[:2])) for c in ("news", "paper")}
    return jsonify(
        source=label(d), fake=d.is_relative_to(FIXTURES),
        conclusion=compare.conclusion(rows), rows=rows, shares=shares, windows=windows,
        coords=[{"topic": k, "x": v[0], "y": v[1]} for k, v in coords.items()],
        topics=topics, insights=insights, docs=docs, options=compare.options(rows, topics),
        min_total=compare.MIN_TOTAL)


@app.get("/api/run")
def run():
    d = run_dir()
    try:
        steps = [json.loads(line) for line in (d / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        summary = json.loads((d / "summary.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError) as e:
        return jsonify(error=f"실행 기록을 읽지 못했습니다 ({label(d)}): {e}"), 422
    return jsonify(source=label(d), fake=d.is_relative_to(FIXTURES), steps=steps, summary=summary)


@app.get("/api/state")
def state():
    return jsonify(decision=latest_decision(db()))


@app.post("/api/decisions")
def create_decision():
    data = request.get_json(silent=True) or {}
    reason = (data.get("reason") or "").strip()[:300]
    d = result_dir()
    topics, shares, _, _, docs = compare.load(d)
    opts = compare.options(compare.summarize(topics, shares), topics)
    opt = next((o for o in opts if o["kind"] == data.get("option_kind")), None)
    if opt is None:
        return jsonify(error="없는 선택지입니다"), 400
    conn = db()
    cur = conn.execute(
        """INSERT INTO decisions (created_at, result_source, option_kind, option_title, topic, topic_name, reason)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (now(), label(d), opt["kind"], opt["title"], opt["topic"], opt["name"], reason))
    for i, doc_id in enumerate(opt["read_docs"]):
        title = (docs.get(doc_id) or {}).get("title") or doc_id
        conn.execute("INSERT INTO tasks (decision_id, position, doc_id, text) VALUES (?, ?, ?, ?)",
                     (cur.lastrowid, i, doc_id, f"대표 문서 읽기: {title}"))
    conn.commit()
    return jsonify(decision=latest_decision(conn)), 201


@app.patch("/api/tasks/<int:task_id>")
def update_task(task_id):
    data = request.get_json(silent=True) or {}
    if not isinstance(data.get("done"), bool):
        return jsonify(error="done 값(true/false)이 필요합니다"), 400
    cur = db().execute("UPDATE tasks SET done = ?, updated_at = ? WHERE id = ?", (int(data["done"]), now(), task_id))
    db().commit()
    if cur.rowcount == 0:
        return jsonify(error="없는 할 일입니다"), 404
    return jsonify(ok=True)


init_db()

if __name__ == "__main__":
    # macOS는 5000번을 AirPlay 수신이 쓰므로 5001번을 쓴다
    app.run(host="127.0.0.1", port=5001, debug=True)
