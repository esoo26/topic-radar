"""웹에서 분석 실행하기 (#23, D-034). 13주차 ad-decision의 실행 장치(agent.py)를 토픽 레이더에 맞게 고친 것.

흐름: 주제 → 주제 정의 초안(A의 definition.py draft, 경계 질문 3개) → 사람이 답(추천 보기 미리 선택)
     → definition.py apply → 파이프라인을 백그라운드로 실행(src/pipeline.py run --definition <정의ID> --approve rule)
     → 화면은 1초마다 manifest와 trace를 읽어 진행을 보여 준다.

13주차에서 가져온 장치: 서브프로세스 실행, 제한 시간이 지나면 멈춤, 한 번에 하나만(409), 실패 이유 남기기.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

TIMEOUT_S = 20 * 60          # 실시간 목표는 10분(D-032). 두 배가 지나면 멈춘다.
DRAFT_TIMEOUT_S = 120
CASE_TOPICS = ("AI와노동", "AIandlabour", "AIandlabor")


class RunError(Exception):
    def __init__(self, msg, status=400):
        super().__init__(msg)
        self.status = status


def is_case_topic(topic):
    return topic.replace(" ", "") in CASE_TOPICS


def _python(root):
    """단계는 항상 프로젝트 .venv의 파이썬으로 실행한다. 화면 서버를 다른 파이썬(예: anaconda)으로 띄워도
    분석 패키지(bertopic 등)가 있는 가상환경을 쓴다. .venv가 없을 때만 화면 서버의 파이썬을 쓴다."""
    for rel in (".venv/bin/python", ".venv/Scripts/python.exe"):
        p = Path(root) / rel
        if p.exists():
            return str(p)
    return sys.executable


def _env():
    return {**os.environ, "PYTHONUNBUFFERED": "1", "TZ": os.environ.get("TZ", "Asia/Seoul")}


# ---------- 주제 정의 (A의 definition.py, 화면용 입구) ----------

def draft(root, topic):
    """초안과 경계 질문. 약 12초. 돌려주는 값: (정의ID, draft dict)."""
    p = subprocess.run([_python(root), "src/definition.py", "draft", topic], cwd=root, env=_env(),
                       capture_output=True, text=True, timeout=DRAFT_TIMEOUT_S)
    m = re.search(r"정의 ID:\s*(\S+)", p.stdout)
    if p.returncode != 0 or not m:
        tail = (p.stderr or p.stdout).strip().splitlines()[-3:]
        raise RunError("판정 기준 초안을 만들지 못했어요: " + " / ".join(tail), 502)
    def_id = m.group(1)
    d = json.loads((Path(root) / "runs" / def_id / "draft.json").read_text(encoding="utf-8"))
    return def_id, d


def apply(root, def_id, answers):
    p = subprocess.run([_python(root), "src/definition.py", "apply", def_id, "--answers", json.dumps(answers)],
                       cwd=root, env=_env(), capture_output=True, text=True, timeout=60)
    if p.returncode != 0 or not (Path(root) / "runs" / def_id / "definition.json").exists():
        tail = (p.stderr or p.stdout).strip().splitlines()[-3:]
        raise RunError("판정 기준을 확정하지 못했어요: " + " / ".join(tail), 502)


# ---------- 파이프라인 백그라운드 실행 ----------

class Job:
    """실행 하나. 한 서버에서 한 번에 하나만 돈다 (가디언 한도 공유, 13주차의 409 장치)."""

    def __init__(self, root, topic, def_id):
        self.root, self.topic, self.def_id = Path(root), topic, def_id
        self.run_id, self.state, self.error = None, "starting", None
        self.lines, self.started, self.proc = [], time.time(), None
        self.found = threading.Event()

    def start(self):
        cmd = [_python(self.root), "src/pipeline.py", "run", self.topic, "--approve", "rule"]
        if self.def_id:
            cmd += ["--definition", self.def_id]
        self.proc = subprocess.Popen(cmd, cwd=self.root, env=_env(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, encoding="utf-8", bufsize=1)
        self.state = "running"
        threading.Thread(target=self._read, daemon=True).start()
        self.timer = threading.Timer(TIMEOUT_S, self._timeout)
        self.timer.daemon = True
        self.timer.start()

    def _read(self):
        for line in self.proc.stdout:
            self.lines.append(line.rstrip())
            del self.lines[:-200]                       # 마지막 200줄만 들고 있는다
            m = re.search(r"실행 묶음:\s*(\S+-pipeline)", line)
            if m and not self.run_id:
                self.run_id = m.group(1)
                self.found.set()
        code = self.proc.wait()
        self.timer.cancel()
        if self.state == "running":
            self.state = "done" if code == 0 else "failed"
        self.found.set()
        self._fix_manifest(code)

    def _timeout(self):
        if self.proc and self.proc.poll() is None:
            self.state, self.error = "failed", f"제한 시간 {TIMEOUT_S // 60}분이 지나 멈췄어요"
            self.proc.kill()

    def _fix_manifest(self, code):
        """파이프라인이 기록을 끝내지 못하고 죽었으면(강제 종료 등) 화면이 '실행 중'에 멈추지 않게 실패로 적는다."""
        if not self.run_id:
            return
        p = self.root / "runs" / self.run_id / "manifest.json"
        try:
            m = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if m.get("status") == "running":
            m.update(status="failed", error=self.error or f"실행이 비정상 종료됐어요 (코드 {code})",
                     updated=datetime.now().isoformat(timespec="seconds"))
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, p)

    def running(self):
        return self.proc is not None and self.proc.poll() is None


_job = None
_lock = threading.Lock()


def start(root, topic, def_id):
    """실행을 시작하고 실행 묶음 ID를 돌려준다. 이미 돌고 있으면 409."""
    global _job
    with _lock:
        if _job and _job.running():
            raise RunError(f"이미 실행 중인 분석이 있어요 ({_job.topic}). 끝난 뒤 다시 시작하세요.", 409)
        _job = Job(root, topic, def_id)
        _job.start()
    _job.found.wait(timeout=30)                          # 사전 점검 전에 묶음 ID가 찍힌다 (보통 1~2초)
    if not _job.run_id:
        raise RunError("실행을 시작하지 못했어요: " + " / ".join(_job.lines[-3:]), 500)
    return _job.run_id


def job_info(run_id):
    """이 서버가 띄운 실행이면 콘솔 마지막 줄과 상태를 준다 (다른 곳에서 띄운 실행은 manifest만으로 본다)."""
    j = _job
    if not j or j.run_id != run_id:
        return None
    return {"state": j.state, "error": j.error, "elapsed_s": round(time.time() - j.started, 1), "console": j.lines[-12:]}
