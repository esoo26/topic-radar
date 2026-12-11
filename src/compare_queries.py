"""검색 조건 여러 안을 한 번에 돌려 나란히 비교한다 (이슈 #2).

맥에서 실행:  python src/compare_queries.py
뉴스 안마다 가디언 10회, 논문 안마다 OpenAlex 7회를 쓴다.
"""
import time

from tools import GUARDIAN_AI_TAG, YEARS, guardian_ai_baseline, guardian_preview, openalex_preview
from tracing import Tracer

AI_TERMS = '("artificial intelligence" OR "generative AI" OR ChatGPT OR chatbot OR "large language model")'
LABOUR_NEWS = ('(jobs OR workers OR workforce OR employment OR unemployment OR "labour market" OR "labor market" '
               'OR wages OR layoffs OR redundancies OR "white-collar" OR unions)')
LABOUR_PAPER = ('("labor market" OR "labour market" OR employment OR unemployment OR workforce OR "job displacement" '
                'OR "future of work" OR wages OR occupations OR "skill demand")')

NEWS = {
    "뉴스 A (AI 태그 + 노동 검색어)": dict(tag=GUARDIAN_AI_TAG, query=LABOUR_NEWS),
    "뉴스 B (AI 검색어 + 노동 검색어)": dict(query=f"{AI_TERMS} AND {LABOUR_NEWS}"),
}
PAPERS = {
    "논문 A (제목·초록에 AI와 노동)": dict(query=f"{AI_TERMS} AND {LABOUR_PAPER}"),
    "논문 B (제목·초록에 AI, 제목에 노동)": dict(query=AI_TERMS, title_query=LABOUR_PAPER),
}


def show_samples(samples, news=True):
    n_all = n_round = 0
    for y in YEARS:
        for s in samples[y]:
            if news:
                n_all += 1
                n_round += s["roundup"]
                mark = "[묶음 제외] " if s["roundup"] else ""
                series = [t for t in s["tags"] if "series" in t or "tone/" in t]
                print(f"   {y} {mark}{s['title']}" + (f"   ← {', '.join(series)}" if s["roundup"] else ""))
            else:
                print(f"   {y} {s}")
    if news:
        print(f"   → 표본 {n_all}건 중 묶음 기사 {n_round}건")


def main():
    tr = Tracer("compare")
    t = time.time(); base, n = guardian_ai_baseline()
    tr.log("기준선", "guardian", "AI 태그 전체(라이브 블로그 제외)", base, (time.time() - t) * 1000, calls=n)
    results = {"baseline": base}

    for name, kw in NEWS.items():
        try:
            t = time.time(); g, n = guardian_preview(**kw, n_titles=4)
            tr.log("검색 조건 비교", "guardian", name, g["by_year"], (time.time() - t) * 1000, calls=n)
            results[name] = g
        except Exception as e:
            print(f"  {name} 실패: {e}")
    for name, kw in PAPERS.items():
        try:
            t = time.time(); o, n, cost = openalex_preview(**kw, n_titles=3)
            tr.log("검색 조건 비교", "openalex", name, o["by_year"], (time.time() - t) * 1000, calls=n, cost_usd=cost)
            results[name] = o
        except Exception as e:
            print(f"  {name} 실패: {e}")

    print("\n=== 연도별 문서 수 ===")
    cols = [k for k in results if k != "baseline"]
    print("연도  " + "  |  ".join(["AI 태그 전체"] + [c.split(" (")[0] for c in cols]))
    for y in YEARS:
        row = [f"{base[y]:,}"]
        for c in cols:
            v = results[c]["by_year"][y]
            extra = f" ({v / base[y]:.0%})" if c.startswith("뉴스 A") and base[y] else ""
            row.append(f"{v:,}{extra}")
        print(f"{y}  " + "  |  ".join(row))
    print("(뉴스 A 괄호 = AI 태그 기사 중 노동 관련 비율)")
    for c in cols:
        if c.startswith("논문"):
            print(f"{c.split(' (')[0]} 초록 보유율: {results[c]['abstract_rate']}")

    for c in cols:
        print(f"\n=== {c} 무작위 표본 ===")
        show_samples(results[c]["samples"], news=c.startswith("뉴스"))

    tr.save("compare", {"news": NEWS, "papers": PAPERS, "results": results})
    s = tr.summary()
    print(f"\n총 {s['total_sec']}초, API 호출 {s['api_calls']}, 비용 ${s['cost_usd']}, 기록: runs/{tr.run_id}/")


if __name__ == "__main__":
    main()
