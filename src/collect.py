"""본수집 (이슈 #6): 승인된 검색 조건으로 뉴스와 논문을 모은다.

맥에서 실행:  python src/collect.py 20261212-185647-agent-collect
- 어떤 실행의 승인을 쓸지 실행 ID로 명시한다. 승인되지 않았거나 검토 메모(review_note.json)가 붙은 실행은 거부한다.
- 뉴스: 전체 검색 + 태그 검색 결과를 모두 받아 합치고(중복 제거), 묶음 기사를 뺀다.
- 논문: 초록 있는 논문 중 1,500건을 무작위로(시드 고정) 뽑고, 영어가 아닌 초록은 뺀다.
- 원문은 data/<수집ID>/ (Git 제외), 문서 ID 목록과 요약은 runs/<수집ID>/ (Git 포함, 재현용).
- 문서 ID: 뉴스는 기사 URL의 SHA-256 (MIT-WAL 데이터셋과 짝짓기 위해, D-012), 논문은 OpenAlex ID.
"""
import hashlib
import json
import re
import sys
import time

from filters import is_english, is_roundup
from tools import ToolError, YEARS, _abstract, _guardian_get, _openalex_get, guardian_params, openalex_filter, OPENALEX_COST_PER_CALL
from tracing import ROOT, Tracer

PAPER_SAMPLE = 1500
SEED = 42


def strip_html(s):
    return re.sub(r"<[^>]+>", "", s or "").strip()


def load_approval(run_id):
    d = ROOT / "runs" / run_id
    if (d / "review_note.json").exists():
        sys.exit(f"거부: {run_id}에는 검토 메모가 있어요(재실행 대상). 다른 승인 실행을 지정하세요.")
    a = json.loads((d / "approval.json").read_text())
    if not a.get("approved") or not a.get("queries"):
        sys.exit(f"거부: {run_id}는 승인되지 않았어요.")
    return a["queries"]


def fetch_guardian(query, tag, label, tr):
    """한 검색 조건의 모든 쪽을 받는다. 한 번에 200건을 시도하고, 거부되면 50건으로 내린다."""
    base = {**guardian_params(query, tag), "from-date": f"{min(YEARS)}-01-01", "to-date": f"{max(YEARS)}-12-31",
            "order-by": "oldest", "show-fields": "trailText,bodyText,wordcount", "show-tags": "series,tone,keyword"}
    size = 200
    t = time.time()
    try:
        resp, left = _guardian_get({**base, "page-size": size, "page": 1})
    except ToolError:
        size = 50
        resp, left = _guardian_get({**base, "page-size": size, "page": 1})
    calls, pages, rows = 1, resp["pages"], resp["results"]
    for pg in range(2, pages + 1):
        resp, left = _guardian_get({**base, "page-size": size, "page": pg})
        calls += 1
        rows += resp["results"]
        if pg % 5 == 0:
            print(f"    {label}: {pg}/{pages}쪽")
    tr.log("수집", "guardian", f"{label} (쪽당 {size}건)", {"기사": len(rows), "쪽": pages, "남은 호출": left},
           (time.time() - t) * 1000, calls=calls)
    return rows


def main(approval_run):
    q = load_approval(approval_run)
    tr = Tracer("collect")
    out = ROOT / "data" / tr.run_id
    out.mkdir(parents=True, exist_ok=True)
    print(f"수집 ID: {tr.run_id} (승인: {approval_run})\n")

    # ---- 뉴스 ----
    jobs = [("news_full", q["news_query"], None)]
    if q.get("news_tag"):
        jobs.append(("news_tag", q.get("news_tag_query") or None, q["news_tag"]))
    news, stats = {}, {"raw": 0, "roundup": 0}
    for label, query, tag in jobs:
        for x in fetch_guardian(query, tag, label, tr):
            stats["raw"] += 1
            tags = [t["id"] for t in x.get("tags", [])]
            if is_roundup(x["webTitle"], tags):
                stats["roundup"] += 1
                continue
            doc_id = hashlib.sha256(x["webUrl"].encode()).hexdigest()
            if doc_id in news:
                news[doc_id]["matched_by"].append(label)
                continue
            f = x.get("fields") or {}
            news[doc_id] = {"doc_id": doc_id, "document_class": "news", "source": "guardian", "guardian_id": x["id"],
                            "url": x["webUrl"], "date": x["webPublicationDate"][:10], "section": x.get("sectionId"),
                            "title": x["webTitle"], "trail": strip_html(f.get("trailText")), "body": f.get("bodyText", ""),
                            "wordcount": int(f.get("wordcount") or 0), "keyword_tags": [t for t in tags if "/series/" not in t and not t.startswith("tone/")],
                            "matched_by": [label]}
    stats["dedup"] = len(news)
    print(f"  뉴스: 받은 {stats['raw']:,}건 → 묶음 기사 {stats['roundup']:,}건 제외 → 중복 제거 후 {len(news):,}건")

    # ---- 논문 ----
    flt = openalex_filter(q["paper_query"], q.get("paper_title_query") or None) + ",has_abstract:true"
    t = time.time()
    rows, calls, page = [], 0, 1
    while len(rows) < PAPER_SAMPLE:
        j = _openalex_get({"filter": flt, "sample": PAPER_SAMPLE, "seed": SEED, "per_page": 200, "page": page})
        calls += 1
        if not j["results"]:
            break
        rows += j["results"]
        page += 1
    papers, non_en = {}, 0
    for w in rows[:PAPER_SAMPLE]:
        text = _abstract(w.get("abstract_inverted_index"))
        if not is_english(text):
            non_en += 1
            continue
        pid = w["id"].split("/")[-1]
        loc = (w.get("primary_location") or {}).get("source") or {}
        papers[pid] = {"doc_id": pid, "document_class": "paper", "source": "openalex", "doi": w.get("doi"),
                       "date": w.get("publication_date") or str(w.get("publication_year")), "year": w.get("publication_year"),
                       "title": w.get("display_name") or "", "abstract": text, "type": w.get("type"),
                       "venue": loc.get("display_name"), "cited_by": w.get("cited_by_count")}
    tr.log("수집", "openalex", f"무작위 {PAPER_SAMPLE}건 (시드 {SEED})", {"받음": len(rows), "비영어 제외": non_en, "남음": len(papers)},
           (time.time() - t) * 1000, calls=calls, cost_usd=calls * OPENALEX_COST_PER_CALL)
    print(f"  논문: 무작위 {len(rows):,}건 → 비영어 {non_en}건 제외 → {len(papers):,}건")

    # ---- 저장 ----
    for name, docs in (("news", news), ("papers", papers)):
        with open(out / f"{name}.jsonl", "w", encoding="utf-8") as f:
            for d in docs.values():
                f.write(json.dumps(d, ensure_ascii=False) + "\n")

    def by_year(docs):
        c = {}
        for d in docs.values():
            y = str(d["date"])[:4]
            c[y] = c.get(y, 0) + 1
        return dict(sorted(c.items()))

    summary = {"approval_run": approval_run, "queries": q, "news": {**stats, "by_year": by_year(news),
               "matched_by": {k: sum(1 for d in news.values() if d["matched_by"] == [k]) for k in ("news_full", "news_tag")}
               | {"both": sum(1 for d in news.values() if len(d["matched_by"]) > 1)}},
               "papers": {"sampled": len(rows), "non_english": non_en, "kept": len(papers), "seed": SEED, "by_year": by_year(papers)}}
    tr.save("collect_summary", summary)
    tr.save("doc_ids", {"news": sorted(news), "papers": sorted(papers)})   # 원문 대신 ID 목록을 Git에 (D-008)
    s = tr.summary()
    print(f"\n연도별 뉴스 {summary['news']['by_year']}\n연도별 논문 {summary['papers']['by_year']}")
    print(f"뉴스 검색 경로: {summary['news']['matched_by']}")
    print(f"\n총 {s['total_sec']}초, 호출 {s['api_calls']}, 비용 ${s['cost_usd']}\n원문: data/{tr.run_id}/  기록: runs/{tr.run_id}/")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("사용법: python src/collect.py <승인된 agent-collect 실행 ID>")
    main(sys.argv[1])
