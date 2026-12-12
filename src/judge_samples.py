"""어제 비교(compare) 표본에 관련성 판정을 시험한다.

맥에서 실행:  python src/judge_samples.py
가장 최근 runs/*-compare/compare.json의 표본 제목을 판정하고, 안별 관련 비율을 출력한다.
"""
import json
from pathlib import Path

from relevance import judge
from tracing import ROOT, Tracer

src = sorted(ROOT.glob("runs/*-compare/compare.json"))[-1]
data = json.loads(src.read_text())["results"]
docs, owner = [], {}
for name, res in data.items():
    if name == "baseline":
        continue
    for y, items in res["samples"].items():
        for it in items:
            title = it["title"] if isinstance(it, dict) else it
            if isinstance(it, dict) and it.get("roundup"):
                continue
            key = title.strip().lower()
            if key not in owner:
                owner[key] = []
                docs.append({"id": f"d{len(docs)}", "title": title})
            owner[key].append(name)

tr = Tracer("judge-samples")
print(f"표본 출처: {src.parent.name}, 문서 {len(docs)}건(중복 제거)\n")
res = judge(docs, tracer=tr)

for name in [k for k in data if k != "baseline"]:
    rows = [(d, res[d["id"]]) for d in docs if name in owner[d["title"].strip().lower()]]
    n_rel = sum(1 for _, r in rows if r["relevant"])
    print(f"\n=== {name}: 관련 {n_rel}/{len(rows)} ===")
    for d, r in rows:
        mark = "O" if r["relevant"] else ("?" if r["relevant"] is None else "X")
        print(f"  {mark} {d['title'][:90]}\n      └ {r['reason']}")

tr.save("judgments", {"source": src.parent.name, "docs": docs, "judgments": res})
s = tr.summary()
print(f"\n총 {s['total_sec']}초, LLM 호출 {s['api_calls']}, 비용 ${s['cost_usd']}, 기록: runs/{tr.run_id}/")
