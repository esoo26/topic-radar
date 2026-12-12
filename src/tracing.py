"""트레이싱: 에이전트의 실행 동선을 한 줄씩 기록한다 (안전과 통제 ⑥).

기록 위치: runs/<실행ID>/trace.jsonl  (한 줄 = 한 단계)
각 줄: 시각, 단계, 도구, 입력, 결과 요약, 걸린 시간(ms), API 호출 수, 비용(USD), 토큰
키 값은 기록 전에 ***로 가린다 (입력 가드레일).
"""
import json
import os
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECRET_KEYS = ["OPENALEX_API_KEY", "GUARDIAN_API_KEY", "ANTHROPIC_API_KEY", "GITHUB_TOKEN"]


def redact(text):
    """문자열 안에 들어 있는 키 값을 ***로 바꾼다."""
    s = str(text)
    for k in SECRET_KEYS:
        v = os.getenv(k)
        if v:
            s = s.replace(v, "***")
    return s


class Tracer:
    def __init__(self, label):
        self.run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + label
        self.dir = Path(os.getenv("TRACE_DIR") or ROOT / "runs") / self.run_id  # 시험 때는 TRACE_DIR로 runs/ 밖에
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "trace.jsonl"
        self.calls = {}      # 도구별 API 호출 수
        self.cost_usd = 0.0  # 누적 비용
        self.t0 = time.time()

    def log(self, step, tool, inp, out, ms, calls=0, cost_usd=0.0, tokens=None):
        self.calls[tool] = self.calls.get(tool, 0) + calls
        self.cost_usd += cost_usd
        rec = {"time": datetime.now().isoformat(timespec="seconds"), "step": step, "tool": tool,
               "input": inp, "output": out, "ms": round(ms), "api_calls": calls,
               "cost_usd": round(cost_usd, 6), "tokens": tokens}
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(redact(json.dumps(rec, ensure_ascii=False)) + "\n")
        print(f"  [{step}] {tool} · {ms / 1000:.1f}초 · 호출 {calls}회")

    def save(self, name, obj):
        """이번 실행의 결과물을 runs/<실행ID>/<name>.json으로 저장한다."""
        (self.dir / f"{name}.json").write_text(redact(json.dumps(obj, ensure_ascii=False, indent=2)), encoding="utf-8")

    def summary(self):
        s = {"run_id": self.run_id, "total_sec": round(time.time() - self.t0, 1),
             "api_calls": self.calls, "cost_usd": round(self.cost_usd, 6)}
        self.save("summary", s)
        return s
