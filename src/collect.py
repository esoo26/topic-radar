"""본수집 (이슈 #6): 승인된 검색 조건으로 뉴스와 논문을 모은다.

맥에서 실행:  python src/collect.py 20261212-185647-agent-collect                       (전체 모드: 뉴스 전부)
             python src/collect.py <승인ID> --news-target 1500 --papers 800            (실시간 모드, #24)
함수로:      collect.main(승인ID, news_target=1500, paper_sample=800)                 (src/pipeline.py가 부름)
- 어떤 실행의 승인을 쓸지 실행 ID로 명시한다. 승인되지 않았거나 검토 메모(review_note.json)가 붙은 실행은 거부한다.
- 뉴스: 전체 검색 + 태그 검색 결과를 모두 받아 합치고(중복 제거), 묶음 기사를 뺀다.
- 실시간 모드(news_target, #24·D-A09): 목표 건수를 연도별 전체 수에 비례해 배분(최대 나머지 방식)하고, 연도마다
  무작위 쪽(쪽당 50건, 시드 고정)만 받아 배정 수에 맞게 무작위로 자른다. 비례 배분이라 문서마다 뽑힐 확률이 거의
  같아(자기 가중) 가중치 없이 비중을 추정할 수 있다. 쪽 단위 추출은 군집 추출이라 같은 n의 단순 무작위보다 분산이
  조금 크다. 연도별 전체 수·쪽 수·뽑은 쪽·추출률을 수집 요약에 남긴다.
- 논문: 초록 있는 논문 중 1,500건을 무작위로(시드 고정) 뽑고, 영어가 아닌 초록은 뺀다.
- 원문은 data/<수집ID>/ (Git 제외), 문서 ID 목록과 요약은 runs/<수집ID>/ (Git 포함, 재현용).
- 문서 ID: 뉴스는 기사 URL의 SHA-256 (MIT-WAL 데이터셋과 짝짓기 위해, D-012), 논문은 OpenAlex ID.
"""
import argparse
import hashlib
import json
import math
import random
import re
import sys
import time

from filters import is_english, is_roundup
from tools import ToolError, YEARS, _abstract, _guardian_get, _openalex_get, guardian_params, openalex_filter, OPENALEX_COST_PER_CALL
from tracing import ROOT, Tracer

PAPER_SAMPLE = 1500
SEED = 42
SAMPLE_PAGE_SIZE = 50   # 실시간 모드 쪽 크기: 쪽이 작을수록 날짜 군집 효과가 작다(#24)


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


def allocate(target, totals):
    """목표 건수를 연도별 전체 수에 비례해 정수로 나눈다(최대 나머지 방식). 전체 수를 넘지 않는다."""
    whole = sum(totals.values())
    if whole <= target:
        return dict(totals)
    raw = {y: target * n / whole for y, n in totals.items()}
    alloc = {y: int(v) for y, v in raw.items()}
    for y in sorted(raw, key=lambda y: raw[y] - alloc[y], reverse=True)[: target - sum(alloc.values())]:
        alloc[y] += 1
    return alloc


def probe_guardian(query, tag):
    """실시간 모드(#24) 1단계: 연도마다 첫 쪽을 받아 전체 수·쪽 수를 안다(첫 쪽이 뽑히면 다시 쓴다)."""
    first, left = {}, None
    for y in YEARS:
        base = {**guardian_params(query, tag), "from-date": f"{y}-01-01", "to-date": f"{y}-12-31",
                "order-by": "oldest", "show-fields": "trailText,bodyText,wordcount", "show-tags": "series,tone,keyword",
                "page-size": SAMPLE_PAGE_SIZE}
        resp, left = _guardian_get({**base, "page": 1})
        first[y] = (base, resp)
    return first, left


def draw_guardian(first, target, label, tr, rng, t0):
    """실시간 모드(#24) 2단계: 연도별 비례 배분 → 연도 안 무작위 쪽 → 배정 수로 무작위 자르기. (기사 목록, 표집 기록)"""
    totals = {y: first[y][1]["total"] for y in YEARS}
    alloc = allocate(target, totals)
    rows, plan, calls, left = [], {}, len(YEARS), None
    for y in YEARS:
        base, resp = first[y]
        pages, n = resp["pages"], alloc[y]
        if n == 0 or pages == 0:
            plan[str(y)] = {"total": totals[y], "allocated": 0, "pages": pages, "pages_drawn": [], "kept": 0, "rate": 0.0}
            continue
        k = min(pages, math.ceil(n / SAMPLE_PAGE_SIZE))
        drawn = sorted(rng.sample(range(1, pages + 1), k))
        got = []
        for pg in drawn:
            if pg == 1:
                got += resp["results"]
            else:
                r, left = _guardian_get({**base, "page": pg})
                calls += 1
                got += r["results"]
        if len(got) > n:
            got = rng.sample(got, n)            # 배정 수에 정확히 맞춘다(무작위)
        rows += got
        plan[str(y)] = {"total": totals[y], "allocated": n, "pages": pages, "pages_drawn": drawn, "kept": len(got),
                        "rate": round(len(got) / totals[y], 4) if totals[y] else 0.0}
        print(f"    {label} {y}: 전체 {totals[y]:,}건 → {len(got):,}건 (쪽 {k}/{pages})")
    tr.log("수집", "guardian", f"{label} 무작위 쪽 추출 (목표 {target:,}건, 쪽당 {SAMPLE_PAGE_SIZE}건)",
           {"기사": len(rows), "전체": sum(totals.values()), "남은 호출": left}, (time.time() - t0) * 1000, calls=calls)
    return rows, {"target": target, "total": sum(totals.values()), "drawn": len(rows), "calls": calls, "by_year": plan}


def planned_guardian_calls(news_target, n_jobs=1):
    """실시간 모드의 가디언 호출 수 상한(본수집 전 점검용, #24): 연도별 첫 쪽 + 배정 쪽(연도마다 올림 1쪽 여유)."""
    return n_jobs * len(YEARS) + math.ceil(news_target / SAMPLE_PAGE_SIZE) + n_jobs * len(YEARS)


def main(approval_run, news_target=None, paper_sample=None, seed=SEED):
    """news_target: 실시간 모드의 뉴스 목표 건수(없으면 전부). paper_sample: 논문 무작위 추출 수(없으면 PAPER_SAMPLE)."""
    paper_sample = paper_sample or PAPER_SAMPLE
    q = load_approval(approval_run)
    tr = Tracer("collect")
    out = ROOT / "data" / tr.run_id
    out.mkdir(parents=True, exist_ok=True)
    mode = f"실시간 모드: 뉴스 목표 {news_target:,}건" if news_target else "전체 모드: 뉴스 전부"
    print(f"수집 ID: {tr.run_id} (승인: {approval_run}) · {mode} · 논문 {paper_sample:,}건\n")

    # ---- 뉴스 ----
    jobs = [("news_full", q["news_query"], None)]
    if q.get("news_tag"):
        jobs.append(("news_tag", q.get("news_tag_query") or None, q["news_tag"]))
    news, stats = {}, {"raw": 0, "roundup": 0}
    fetched, sampling = {}, None
    if news_target:   # 실시간 모드(#24): 검색별 전체 수에 비례해 목표를 나누고, 연도별 무작위 쪽만 받는다
        rng = random.Random(seed)
        t0 = time.time()
        probes = {label: probe_guardian(query, tag)[0] for label, query, tag in jobs}
        job_tot = {label: sum(r["total"] for _, r in pr.values()) for label, pr in probes.items()}
        job_target = allocate(news_target, job_tot)
        sampling = {"mode": "random_pages", "target": news_target, "page_size": SAMPLE_PAGE_SIZE, "seed": seed,
                    "note": "연도별 비례 배분 + 연도 안 무작위 쪽(군집) + 무작위 자르기. 두 검색에 모두 걸린 기사는 "
                            "뽑힐 확률이 조금 더 높다(전체 검색만 쓰면 자기 가중).", "jobs": {}}
        for label, _, _ in jobs:
            fetched[label], sampling["jobs"][label] = draw_guardian(probes[label], job_target[label], label, tr, rng, t0)
            t0 = time.time()
    for label, query, tag in jobs:
        for x in (fetched[label] if news_target else fetch_guardian(query, tag, label, tr)):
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
    while len(rows) < paper_sample:
        j = _openalex_get({"filter": flt, "sample": paper_sample, "seed": seed, "per_page": 200, "page": page})
        calls += 1
        if not j["results"]:
            break
        rows += j["results"]
        page += 1
    papers, non_en = {}, 0
    for w in rows[:paper_sample]:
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
    tr.log("수집", "openalex", f"무작위 {paper_sample}건 (시드 {seed})", {"받음": len(rows), "비영어 제외": non_en, "남음": len(papers)},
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
               "papers": {"sampled": len(rows), "non_english": non_en, "kept": len(papers), "seed": seed, "by_year": by_year(papers)},
               "news_sampling": sampling or {"mode": "all"}}
    tr.save("collect_summary", summary)
    tr.save("doc_ids", {"news": sorted(news), "papers": sorted(papers)})   # 원문 대신 ID 목록을 Git에 (D-008)
    s = tr.summary()
    print(f"\n연도별 뉴스 {summary['news']['by_year']}\n연도별 논문 {summary['papers']['by_year']}")
    print(f"뉴스 검색 경로: {summary['news']['matched_by']}")
    print(f"\n총 {s['total_sec']}초, 호출 {s['api_calls']}, 비용 ${s['cost_usd']}\n원문: data/{tr.run_id}/  기록: runs/{tr.run_id}/")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("approval_run", help="승인된 agent-collect 실행 ID")
    ap.add_argument("--news-target", type=int, help="실시간 모드: 뉴스 목표 건수(연도별 비례 무작위 쪽 추출, #24). 없으면 전부")
    ap.add_argument("--papers", type=int, help=f"논문 무작위 추출 수 (기본 {PAPER_SAMPLE})")
    a = ap.parse_args()
    main(a.approval_run, a.news_target, a.papers)
