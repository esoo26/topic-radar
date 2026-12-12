"""가짜 결과 파일 만들기 (C 채팅, 화면 개발용).

B의 실제 토픽 결과와 전체 실행 기록이 나오기 전에, PROJECT_PLAN 4절 데이터 약속과
같은 형식의 가짜 파일을 만들어 화면을 먼저 만든다. 숫자와 제목은 모두 지어낸 것이다.

  (3) 토픽 결과  → web/fixtures/fake-topics/  topics.json, doc_topics.csv, shares.csv, coords.csv, insights.json
  (4) 실행 기록  → web/fixtures/fake-run/     trace.jsonl, summary.json
  화면용 문서 목록 → web/fixtures/fake-topics/docs.json  (실제로는 corpus.jsonl에서 제목·링크를 읽는다)

실행: python3 web/make_fixtures.py   (표준 라이브러리만 씀, 시드 고정)
"""
import csv
import json
import math
import random
from pathlib import Path

SEED = 7
YEARS = [2022, 2023, 2024, 2025, 2026]          # period = 연도 (D-B05)
OUT = Path(__file__).resolve().parent / "fixtures"

# 하위 주제: 이름, 키워드, 지도 좌표, 연도별 상대 가중치(뉴스, 논문)
# 가중치는 '그럴듯한 이야기'가 보이도록 지어낸 값이다.
TOPICS = [
    ("생성형 AI와 사무직 일자리", ["chatgpt", "white-collar", "jobs", "generative", "office"], (0.8, 0.6),
     [1, 3, 5, 7, 9], [1, 2, 3, 4, 5]),
    ("채용·인사 관리 알고리즘", ["hiring", "recruitment", "hr", "screening", "bias"], (-0.2, 0.9),
     [3, 3, 3, 3, 3], [4, 4, 4, 4, 4]),
    ("창작자 생계와 저작권", ["artists", "copyright", "writers", "creative", "income"], (1.0, -0.4),
     [2, 8, 6, 5, 4], [1, 2, 3, 3, 3]),
    ("파업·노조와 단체협상", ["strike", "union", "actors", "bargaining", "contract"], (0.6, -0.6),
     [1, 7, 3, 3, 3], [1, 1, 1, 2, 2]),
    ("자동화와 고용 총량", ["automation", "employment", "labour market", "exposure", "displacement"], (-0.9, -0.2),
     [5, 4, 4, 4, 4], [9, 8, 7, 7, 6]),
    ("기술 수요와 재교육", ["skills", "reskilling", "training", "demand", "education"], (-0.7, 0.4),
     [3, 3, 4, 4, 4], [4, 4, 5, 5, 5]),
    ("플랫폼 노동과 알고리즘 관리", ["gig", "platform", "drivers", "algorithmic management", "surveillance"], (-0.4, -0.8),
     [5, 3, 3, 2, 2], [4, 4, 4, 3, 3]),
    ("AI 규제와 노동정책", ["regulation", "policy", "act", "government", "rights"], (0.1, 0.1),
     [2, 3, 4, 4, 5], [2, 2, 2, 3, 3]),
]
OUTLIER_W = 3                                  # 미분류(-1)의 가중치
N_BY_YEAR = {"news": [40, 190, 200, 260, 310], "paper": [40, 90, 180, 330, 310]}

TITLE_STUBS = {
    "news": ["Will AI take your job? {kw}", "Workers push back as {kw} spreads", "{kw}: what it means for staff",
             "Inside the fight over {kw}", "Firms bet on {kw} as hiring slows"],
    "paper": ["The effect of {kw} on labour outcomes", "{kw} and the future of work: evidence from panel data",
              "Measuring exposure to {kw}", "A review of {kw} research", "{kw} in organisations: a field study"],
}


def make_docs(rng):
    docs = []
    for cls in ["news", "paper"]:
        for yi, year in enumerate(YEARS):
            weights = [(t[3] if cls == "news" else t[4])[yi] for t in TOPICS] + [OUTLIER_W]
            labels = list(range(len(TOPICS))) + [-1]
            for k in range(N_BY_YEAR[cls][yi]):
                topic = rng.choices(labels, weights)[0]
                doc_id = f"fake-{cls[0]}{year}-{k:04d}"
                kw = TOPICS[topic][1][rng.randrange(5)] if topic >= 0 else "AI at work"
                title = rng.choice(TITLE_STUBS[cls]).format(kw=kw)
                prob = 0.0 if topic == -1 else round(rng.uniform(0.35, 1.0), 3)
                date = f"{year}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}" if cls == "news" else str(year)
                link = {"url": f"https://example.org/{doc_id}"} if cls == "news" else {"doi": f"10.0000/{doc_id}"}
                docs.append({"doc_id": doc_id, "document_class": cls, "year": year, "period": year,
                             "topic": topic, "prob": prob, "title": title, "date": date, **link})
    return docs


def make_shares(docs):
    rows = []
    for cls in ["news", "paper"]:
        for year in YEARS:
            sub = [d for d in docs if d["document_class"] == cls and d["period"] == year]
            total = len(sub)
            for topic in list(range(len(TOPICS))) + [-1]:
                n = sum(d["topic"] == topic for d in sub)
                p = n / total if total else 0.0
                se = math.sqrt(p * (1 - p) / total) if total else 0.0
                rows.append({"document_class": cls, "period": year, "topic": topic, "n": n,
                             "total": total, "share": round(p, 4), "se": round(se, 4)})
    return rows


def share(rows, cls, year, topic):
    return next(r["share"] for r in rows if r["document_class"] == cls and r["period"] == year and r["topic"] == topic)


def make_insights(rows):
    a, b = share(rows, "news", 2023, 0), share(rows, "news", 2026, 0)
    c, d = share(rows, "paper", 2023, 0), share(rows, "paper", 2026, 0)
    e = share(rows, "news", 2023, 3)
    f = share(rows, "paper", 2022, 4)
    pct = lambda x: round(x * 100, 1)
    return [
        {"text": f"'생성형 AI와 사무직 일자리'의 뉴스 비중은 2023년 {pct(a)}%에서 2026년 {pct(b)}%로, "
                 f"논문 비중은 {pct(c)}%에서 {pct(d)}%로 늘었다. 두 출처 모두에서 커진 하위 주제다.",
         "numbers": [pct(a), pct(b), pct(c), pct(d)], "verified": True},
        {"text": f"'파업·노조와 단체협상'은 2023년 뉴스에서 {pct(e)}%로 정점을 찍은 뒤 줄었다. 특정 사건에 몰린 관심일 수 있다.",
         "numbers": [pct(e)], "verified": True},
        {"text": f"'자동화와 고용 총량'은 2022년 논문의 {pct(f) + 4}%를 차지하는 학계 중심 주제다.",   # 일부러 틀린 숫자
         "numbers": [pct(f) + 4], "verified": False},
    ]


def make_trace():
    """전체 실행 한 번의 가짜 기록 (형식: src/tracing.py)."""
    steps = [
        ("주제 입력", "guard", "AI와 노동, 2022~2026", {"입력 검사": "통과"}, 5, 0, 0.0),
        ("0회차 생각", "llm", "propose_queries", {"형식 검사": "통과"}, 3300, 1, 0.00056),
        ("1회차 행동", "guardian", "news_full 미리보기", {"2022": 203, "2023": 727, "2024": 720, "2025": 1197, "2026": 1813}, 10100, 8, 0.0),
        ("1회차 행동", "openalex", "paper 미리보기", {"합계": 12010}, 2100, 2, 0.0),
        ("1회차 관찰", "llm", "표본 30건 판정", {"뉴스 정밀도": "9/30", "논문 정밀도": "19/30"}, 6200, 2, 0.0021),
        ("1회차 생각", "llm", "수용 또는 수정", {"결정": "수용"}, 2900, 1, 0.0006),
        ("승인", "human", "출처별 회차 선택", {"뉴스": "1회차", "논문": "1회차"}, 41000, 0, 0.0),
        ("본수집", "guardian", "뉴스 전체 쪽 수집", {"받은 문서": 6319, "제외 후": 4593}, 120000, 33, 0.0),
        ("본수집", "openalex", "논문 1,500건 추출", {"받은 문서": 1500, "제외 후": 1492}, 30000, 8, 0.0),
        ("관련성 판정", "llm", "40건 묶음 152개, 병렬 8", {"관련": 1950, "무관": 4135}, 185000, 152, 0.31),
        ("토픽모델", "bertopic", "임베딩 + 군집", {"토픽 수": 8, "미분류 비율": 0.11}, 48000, 0, 0.0),
        ("토픽 이름", "llm", "8개 토픽 이름 짓기", {"이름 검사": "7/8 통과"}, 7400, 1, 0.0018),
        ("인사이트", "llm", "인사이트 문장 3개", {"형식 검사": "통과"}, 5200, 1, 0.0012),
        ("숫자 대조", "guard", "문장 속 숫자 vs shares.csv", {"검증됨": 2, "미검증": 1}, 20, 0, 0.0),
    ]
    t, recs, calls, cost = 0, [], {}, 0.0
    for step, tool, inp, out, ms, n, usd in steps:
        t += ms
        s = 41 + t // 1000
        recs.append({"time": f"2026-12-14T15:{s // 60:02d}:{s % 60:02d}", "step": step, "tool": tool, "input": inp,
                     "output": out, "ms": ms, "api_calls": n, "cost_usd": usd, "tokens": None})
        calls[tool] = calls.get(tool, 0) + n
        cost += usd
    summary = {"run_id": "fake-run", "total_sec": round(t / 1000, 1), "api_calls": calls, "cost_usd": round(cost, 6)}
    return recs, summary


def main():
    rng = random.Random(SEED)
    docs = make_docs(rng)
    rows = make_shares(docs)

    td = OUT / "fake-topics"
    td.mkdir(parents=True, exist_ok=True)
    topics = []
    for i, (name, kws, _, _, _) in enumerate(TOPICS):
        mine = sorted((d for d in docs if d["topic"] == i), key=lambda d: -d["prob"])
        topics.append({"topic": i, "name": name, "keywords": kws, "size": len(mine),
                       "representative_doc_ids": [d["doc_id"] for d in mine[:3]],
                       "name_verified": i != 5})                       # 하나는 일부러 미검증
    (td / "topics.json").write_text(json.dumps(topics, ensure_ascii=False, indent=2), encoding="utf-8")

    with open(td / "doc_topics.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["doc_id", "document_class", "year", "period", "topic", "prob"], extrasaction="ignore")
        w.writeheader()
        w.writerows(docs)
    with open(td / "shares.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["document_class", "period", "topic", "n", "total", "share", "se"])
        w.writeheader()
        w.writerows(rows)
    with open(td / "coords.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["topic", "x", "y"])
        for i, t in enumerate(TOPICS):
            w.writerow([i, *t[2]])
    (td / "insights.json").write_text(json.dumps(make_insights(rows), ensure_ascii=False, indent=2), encoding="utf-8")
    keep = {k for t in topics for k in t["representative_doc_ids"]}
    docs_view = {d["doc_id"]: {k: d.get(k) for k in ("document_class", "date", "year", "title", "url", "doi")}
                 for d in docs if d["doc_id"] in keep}
    (td / "docs.json").write_text(json.dumps(docs_view, ensure_ascii=False, indent=2), encoding="utf-8")

    rd = OUT / "fake-run"
    rd.mkdir(parents=True, exist_ok=True)
    recs, summary = make_trace()
    (rd / "trace.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs), encoding="utf-8")
    (rd / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"문서 {len(docs)}건, 토픽 {len(topics)}개 → {td}")
    print(f"실행 기록 {len(recs)}단계, {summary['total_sec']}초, ${summary['cost_usd']} → {rd}")


if __name__ == "__main__":
    main()
