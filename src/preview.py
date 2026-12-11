"""규모 미리보기 실행 (이슈 #2).

맥에서 실행:
  cd ~/topic-radar && source .venv/bin/activate
  python src/preview.py '"artificial intelligence" AND (jobs OR workers)'
결과: 화면에 연도별 표, runs/<실행ID>/에 trace.jsonl·preview.json·summary.json
"""
import sys
import time

from tools import YEARS, guardian_ai_baseline, guardian_preview, openalex_preview
from tracing import Tracer


def main(query, label="preview"):
    tr = Tracer(label)
    print(f"실행 ID: {tr.run_id}\n검색식: {query}\n")

    t = time.time(); g, n = guardian_preview(query=query)
    tr.log("규모 미리보기", "guardian", query, {"by_year": g["by_year"]}, (time.time() - t) * 1000, calls=n)

    t = time.time(); base, n = guardian_ai_baseline()
    tr.log("기준선", "guardian", "AI 태그 전체", base, (time.time() - t) * 1000, calls=n)

    t = time.time(); o, n, cost = openalex_preview(query)
    tr.log("규모 미리보기", "openalex", query, {"by_year": o["by_year"]}, (time.time() - t) * 1000, calls=n, cost_usd=cost)

    # 주의: 검색식 기사는 AI 태그 기사의 부분집합이 아니므로 둘을 나눈 비율은 계산하지 않는다 (D-013)
    print("\n연도   가디언(검색식)  가디언 AI 태그 전체  OpenAlex  초록 보유율")
    for y in YEARS:
        gb, bb, ob = g["by_year"][y], base[y], o["by_year"][y]
        ar = o["abstract_rate"][y]
        print(f"{y}  {gb:>12,}  {bb:>18,}  {ob:>10,}  {ar if ar is not None else '-':>10}")
    print(f"\n가디언 오늘 남은 호출: {g['remaining_today']}회")

    print("\n[무작위 표본 제목] 주제와 맞는지 눈으로 확인해 보세요.")
    for y in YEARS:
        print(f"\n{y} 뉴스:")
        for s in g["samples"][y]:
            print("   -", ("[묶음 제외] " if s["roundup"] else "") + s["title"])
        print(f"{y} 논문:")
        for s in o["samples"][y]:
            print("   -", s)

    tr.save("preview", {"query": query, "guardian": g, "guardian_ai_baseline": base, "openalex": o})
    s = tr.summary()
    print(f"\n총 {s['total_sec']}초, API 호출 {s['api_calls']}, 비용 ${s['cost_usd']}")
    print(f"기록: runs/{tr.run_id}/")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("사용법: python src/preview.py '<검색식>'")
        sys.exit(1)
    main(sys.argv[1])
