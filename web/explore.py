"""'데이터 살펴보기' 탭 (PM_REQUESTS R-04): 데이터가 걸러진 과정·표본 설명·기간·판정한 글 목록.

새 API 호출 없이 실행 기록과 원자료 파일만 읽는다.
- 깔때기: runs/<수집ID>/collect_summary.json, runs/<수집계획ID>/agent_collect.json·approval.json, data/<판정ID>/corpus.jsonl
- 글 목록: data/<판정ID>/corpus.jsonl(판정한 글 전부, relevant = 분석 대상) + data/<수집ID>/news.jsonl·papers.jsonl(section·venue·cited_by)
  + runs/<토픽ID>/doc_topics.csv(하위 주제). 본문·요약문·초록·판정 이유는 넘기지 않는다(D-008, 초록 저작권).
"""
import csv
import json
import math
from pathlib import Path

YEARS = [2022, 2023, 2024, 2025, 2026]


def _json(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _jsonl(p):
    out = []
    try:
        with open(p, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    out.append(json.loads(line))
    except OSError:
        return None
    return out


def _paper_total(root, ac_id):
    """승인된 논문 회차의 OpenAlex 검색 결과 수(연도별 합). 없으면 None."""
    if not ac_id:
        return None, {}
    ap = _json(root / "runs" / ac_id / "approval.json")
    ac = _json(root / "runs" / ac_id / "agent_collect.json")
    if not ap or not ac:
        return None, {}
    for o in ac.get("history", []):
        if str(o.get("round")) == str(ap.get("paper_round")):
            by = (o.get("sources", {}).get("papers") or {}).get("by_year") or {}
            return sum(by.values()), {str(k): v for k, v in by.items()}
    return None, {}


def moe(p, n):
    """비중 p인 하위 주제의 95% 오차 범위(%p, 정규 근사)."""
    return round(196 * math.sqrt(p * (1 - p) / n), 1) if n else None


def build(root, m, names):
    """m = 실행 묶음 manifest, names = {topic: 이름}. 화면에 필요한 것을 한 번에 만든다."""
    st = m.get("stages") or {}
    out = {"run_id": m.get("run_id"), "topic": m.get("topic"), "mode": m.get("mode"), "created": m.get("created"),
           "has_data": False, "funnel": {}, "period": {}, "docs": [], "sources": {}}
    cs = _json(root / "runs" / (st.get("collect") or "") / "collect_summary.json") or {}
    corpus = _jsonl(root / "data" / (st.get("screen") or "") / "corpus.jsonl")
    out["has_data"] = corpus is not None
    corpus = corpus or []
    judged = {"news": 0, "paper": 0}
    incl = {"news": 0, "paper": 0}
    for d in corpus:
        c = d.get("document_class")
        judged[c] = judged.get(c, 0) + 1
        if d.get("relevant"):
            incl[c] = incl.get(c, 0) + 1

    # ---- 1. 깔때기 ----
    news = cs.get("news") or {}
    samp = cs.get("news_sampling")
    if samp:
        jobs = samp.get("jobs") or {}
        N = sum(j.get("total", 0) for j in jobs.values())
        n = sum(j.get("drawn", 0) for j in jobs.values())
        by = {}
        for j in jobs.values():
            for y, v in (j.get("by_year") or {}).items():
                b = by.setdefault(str(y), {"total": 0, "drawn": 0})
                b["total"] += v.get("total", 0)
                b["drawn"] += v.get("kept", 0)
        nf = {"mode": "sample", "total": N, "drawn": n, "drawn_rate": n / N if N else None, "by_year": by,
              "page_size": samp.get("page_size"), "seed": samp.get("seed")}
    else:
        nf = {"mode": "all", "total": news.get("raw"), "drawn": news.get("raw"), "drawn_rate": 1.0, "by_year": {}}
    nf.update(raw=news.get("raw"), roundup=news.get("roundup"), cleaned=news.get("dedup"), judged=judged.get("news", 0),
              included=incl.get("news", 0))
    nf["include_rate"] = nf["included"] / nf["judged"] if nf["judged"] else None
    nf["est_relevant_total"] = round(nf["total"] * nf["include_rate"]) if nf.get("total") and nf["include_rate"] is not None else None
    pp = cs.get("papers") or {}
    T, tby = _paper_total(root, st.get("agent_collect"))
    pf = {"total": T, "total_by_year": tby, "drawn": pp.get("sampled"), "non_english": pp.get("non_english"),
          "cleaned": pp.get("kept"), "judged": judged.get("paper", 0), "included": incl.get("paper", 0),
          "drawn_by_year": {str(k): v for k, v in (pp.get("by_year") or {}).items()}, "seed": pp.get("seed")}
    pf["drawn_rate"] = pf["drawn"] / T if T and pf["drawn"] else None
    pf["include_rate"] = pf["included"] / pf["judged"] if pf["judged"] else None
    pf["est_relevant_total"] = round(T * pf["include_rate"]) if T and pf["include_rate"] is not None else None
    out["funnel"] = {"news": nf, "paper": pf,
                     "sources": {"collect": f"runs/{st.get('collect')}/collect_summary.json",
                                 "plan": f"runs/{st.get('agent_collect')}/agent_collect.json · approval.json",
                                 "screen": f"data/{st.get('screen')}/corpus.jsonl"}}
    # ---- 2. 표본 오차 (비중 10% 하위 주제) ----
    out["moe"] = {c: {"k": incl[c], "all": moe(0.1, incl[c]), "per_year": moe(0.1, incl[c] / 5)} for c in ("news", "paper")}

    # ---- 3. 기간 ----
    for c in ("news", "paper"):
        ds = sorted(str(d.get("date") or "") for d in corpus if d.get("relevant") and d.get("document_class") == c and d.get("date"))
        year_only = sum(1 for d in corpus if d.get("relevant") and d.get("document_class") == c and len(str(d.get("date") or "")) <= 4)
        out["period"][c] = {"first": ds[0] if ds else None, "last": ds[-1] if ds else None, "year_only": year_only}

    # ---- 4. 글 목록 ----
    extra = {}
    for f, keys in (("news.jsonl", ("section",)), ("papers.jsonl", ("venue", "cited_by", "doi"))):
        for d in _jsonl(root / "data" / (st.get("collect") or "") / f) or []:
            extra[d["doc_id"]] = {k: d.get(k) for k in keys}
    topic_of = {}
    try:
        with open(root / "runs" / (st.get("topics") or "") / "doc_topics.csv", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                topic_of[r["doc_id"]] = int(r["topic"])
    except OSError:
        pass
    for d in corpus:
        e = extra.get(d["doc_id"], {})
        tp = topic_of.get(d["doc_id"]) if d.get("relevant") else None
        out["docs"].append({
            "id": d["doc_id"], "c": d.get("document_class"), "date": str(d.get("date") or ""), "y": d.get("year"),
            "t": d.get("title") or "", "u": d.get("url") or e.get("doi") or "", "j": d.get("judgment"),
            "tp": tp, "tn": ("미분류" if tp == -1 else names.get(tp, "")) if tp is not None else "",
            "sec": e.get("section") or "", "venue": e.get("venue") or "", "cb": e.get("cited_by")})
    out["topic_names"] = [{"topic": k, "name": v} for k, v in names.items()]
    return out
