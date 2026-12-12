"""분석 화면에 쓰는 숫자 계산. LLM을 쓰지 않는다 (D-005: 숫자는 코드).

입력은 데이터 약속 (3)의 토픽 결과 파일뿐이다: topics.json, shares.csv, coords.csv, insights.json
(+ 화면용 문서 제목: docs.json 또는 판정 말뭉치 corpus.jsonl).

계산 규칙 (B의 #10 기간 비교 기준이 나오면 그쪽에 맞춘다):
- 변화: 출처마다 '시작 연도' = 문서가 MIN_TOTAL건 이상인 첫 해, '끝 연도' = 마지막 해.
  변화 = 끝 비중 - 시작 비중(%p), 95% 구간 = 변화 ± 1.96 × √(se_시작² + se_끝²) (서로 다른 문서라 독립).
  구간이 0을 포함하지 않으면 clear=True.
- 전체 기간 비중: 연도를 합친 n의 합 / total의 합. 문서가 많은 최근 연도에 무게가 더 실린다.
"""
import csv
import json
import math
from pathlib import Path

MIN_TOTAL = 50
Z = 1.96
OUTLIER = -1


def load(result_dir, corpus_path=None):
    d = Path(result_dir)
    topics = json.loads((d / "topics.json").read_text(encoding="utf-8"))
    with open(d / "shares.csv", encoding="utf-8") as f:
        shares = [{"document_class": r["document_class"], "period": int(r["period"]), "topic": int(r["topic"]),
                   "n": int(r["n"]), "total": int(r["total"]), "share": float(r["share"]), "se": float(r["se"])}
                  for r in csv.DictReader(f)]
    with open(d / "coords.csv", encoding="utf-8") as f:
        coords = {int(r["topic"]): (float(r["x"]), float(r["y"])) for r in csv.DictReader(f)}
    insights = json.loads((d / "insights.json").read_text(encoding="utf-8"))
    docs = load_docs(d, topics, corpus_path)
    return topics, shares, coords, insights, docs


def load_docs(result_dir, topics, corpus_path=None):
    """대표 문서의 제목·날짜·링크. docs.json(가짜 결과)이 있으면 그것을, 없으면 판정 말뭉치에서 찾는다."""
    p = Path(result_dir) / "docs.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    want = {i for t in topics for i in t.get("representative_doc_ids", [])}
    docs = {}
    if corpus_path and Path(corpus_path).exists():
        with open(corpus_path, encoding="utf-8") as f:
            for line in f:
                r = json.loads(line)
                if r.get("doc_id") in want:
                    docs[r["doc_id"]] = {k: r.get(k) for k in ("document_class", "date", "year", "title", "url", "doi")}
    return docs


def years(shares):
    return sorted({r["period"] for r in shares})


def window(shares, cls):
    totals = {r["period"]: r["total"] for r in shares if r["document_class"] == cls}
    ys = sorted(totals)
    start = next((y for y in ys if totals[y] >= MIN_TOTAL), ys[0])
    return start, ys[-1], totals


def _row(shares, cls, year, topic):
    return next(r for r in shares if r["document_class"] == cls and r["period"] == year and r["topic"] == topic)


def change(shares, cls, topic):
    start, end, _ = window(shares, cls)
    a, b = _row(shares, cls, start, topic), _row(shares, cls, end, topic)
    diff = b["share"] - a["share"]
    half = Z * math.sqrt(a["se"] ** 2 + b["se"] ** 2)
    return {"from_year": start, "to_year": end, "from": a["share"], "to": b["share"], "diff": round(diff, 4),
            "lo": round(diff - half, 4), "hi": round(diff + half, 4), "clear": diff - half > 0 or diff + half < 0}


def overall(shares, cls, topic):
    """전체 기간 비중과 표준오차 (연도 합산)."""
    rows = [r for r in shares if r["document_class"] == cls and r["topic"] == topic]
    n, total = sum(r["n"] for r in rows), sum(r["total"] for r in rows)
    p = n / total if total else 0.0
    return {"n": n, "total": total, "share": round(p, 4), "se": round(math.sqrt(p * (1 - p) / total), 4) if total else 0.0}


def summarize(topics, shares):
    rows = []
    for t in topics:
        k = t["topic"]
        news, paper = overall(shares, "news", k), overall(shares, "paper", k)
        gap = news["share"] - paper["share"]
        gap_half = Z * math.sqrt(news["se"] ** 2 + paper["se"] ** 2)
        rows.append({"topic": k, "name": t["name"], "name_verified": t.get("name_verified", False),
                     "keywords": t.get("keywords", []), "size": t["size"],
                     "representative_doc_ids": t.get("representative_doc_ids", []),
                     "news_overall": news, "paper_overall": paper,
                     "gap": round(gap, 4), "gap_clear": abs(gap) > gap_half,
                     "news": change(shares, "news", k), "paper": change(shares, "paper", k)})
    return rows


def gaps(topics, shares):
    """언론 vs 학계 탭: 하위 주제마다 (전체 기간, 연도별) 뉴스 비중 - 논문 비중과 95% 구간."""
    out = {}
    for t in topics:
        k = t["topic"]
        by = {"all": (overall(shares, "news", k), overall(shares, "paper", k))}
        for y in years(shares):
            by[str(y)] = (_row(shares, "news", y, k), _row(shares, "paper", y, k))
        out[k] = {}
        for key, (a, b) in by.items():
            gap = a["share"] - b["share"]
            half = Z * math.sqrt(a["se"] ** 2 + b["se"] ** 2)
            out[k][key] = {"news": {f: a[f] for f in ("share", "se", "n", "total")},
                           "paper": {f: b[f] for f in ("share", "se", "n", "total")},
                           "gap": round(gap, 4), "clear": abs(gap) > half}
    return out


def kpis(rows, shares):
    """요약 탭의 지표 카드."""
    out = {c: overall(shares, c, OUTLIER) for c in ("news", "paper")}
    up = max(rows, key=lambda r: r["news"]["diff"])
    gap = max(rows, key=lambda r: abs(r["gap"]))
    return {
        "docs": {"news": out["news"]["total"], "paper": out["paper"]["total"]},
        "topics": {"count": len(rows), "outlier_news": out["news"]["share"], "outlier_paper": out["paper"]["share"]},
        "rising": {"topic": up["topic"], "name": up["name"], **up["news"]},
        "gap": {"topic": gap["topic"], "name": gap["name"], "gap": gap["gap"], "clear": gap["gap_clear"],
                "news": gap["news_overall"]["share"], "paper": gap["paper_overall"]["share"]},
    }
