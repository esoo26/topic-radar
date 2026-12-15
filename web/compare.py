"""분석 화면의 숫자 계산. LLM을 쓰지 않는다 (D-005: 숫자는 코드).

입력: 데이터 약속 (3) 토픽 결과 폴더 (topics.json, shares.csv, coords.csv, insights.json)
      + B가 함께 남기는 파일이 있으면 씀: names.json(하위 주제 설명), diffs.csv(출처 비교), params.json(쓴 말뭉치)
      + 판정 말뭉치 corpus.jsonl (대표 문서 제목·링크·판정)

기본 보기는 두 출처를 합친 것 (D-C03, 사용자 결정). 출처를 고르면 그 출처만.
- 합친 비중(연도 y, 하위 주제 k) = Σ출처 n / Σ출처 total. 미분류(-1)도 분모에 들어간다 (D-B03).
  주의: 합친 비중은 그 해의 출처 구성(뉴스:논문 비율)에 따라 움직인다. 한 출처에 몰린 하위 주제는
  출처 구성이 바뀐 해에 실제 관심 변화 없이도 비중이 오르내릴 수 있다 → 화면에 표시.
- 95% 구간: 윌슨 (D-B11과 같은 방법). 두 비중의 차이: 뉴컴 방법 10 (윌슨 구간 결합).
- 표본 작은 칸 (D-B10): 그 해 전체 문서 30건 미만 또는 하위 주제 문서 5건 미만 → small.
- 변화(처음→마지막): 전체 문서 30건 이상인 해 중 처음과 마지막 (D-B11). 보고서·툴팁용 숫자로만 남긴다.
- 최근 5년 변화 태그 (D-C07, 사용자 결정): 전체 문서 30건 이상인 해들로 추세 검정(코크란-아미티지,
  연도에 대한 비중의 가중 최소제곱 기울기, 귀무가설 아래 분산) → 하위 주제 여러 개를 함께 보므로 BH 보정
  q < 0.05면 [증가]/[감소], 아니면 [일정]. [일정]은 '뚜렷한 증감이 확인되지 않음'이지 '변화 없음의 증거'가 아니다.
  처음·끝 두 해만 비교하면 가운데 해를 버려 검정력이 낮아 대부분이 '불확실'로 나왔다(12/15 기후변화 실행).
"""
import csv
import json
import math
from pathlib import Path

Z = 1.96
OUTLIER = -1
MIN_YEAR_TOTAL = 30   # D-B10, D-B11
MIN_CELL_N = 5        # D-B10
SOURCES = ("news", "paper")


# ---------- 읽기 ----------

def _csv(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def load(result_dir, corpus_override=None, root=None):
    d = Path(result_dir)
    topics = json.loads((d / "topics.json").read_text(encoding="utf-8"))
    shares = [{"document_class": r["document_class"], "period": int(r["period"]), "topic": int(r["topic"]),
               "n": int(r["n"]), "total": int(r["total"])} for r in _csv(d / "shares.csv")]
    coords = {int(r["topic"]): (float(r["x"]), float(r["y"])) for r in _csv(d / "coords.csv")} if (d / "coords.csv").exists() else {}
    insights = json.loads((d / "insights.json").read_text(encoding="utf-8")) if (d / "insights.json").exists() else None
    notes = json.loads((d / "insight_notes.json").read_text(encoding="utf-8")) if (d / "insight_notes.json").exists() else []
    names = json.loads((d / "names.json").read_text(encoding="utf-8")) if (d / "names.json").exists() else {}
    diffs = {int(r["topic"]): r for r in _csv(d / "diffs.csv")} if (d / "diffs.csv").exists() else {}
    corpus = corpus_override
    if corpus is None and (d / "params.json").exists():
        c = json.loads((d / "params.json").read_text(encoding="utf-8")).get("corpus")
        if c:
            corpus = Path(c) if Path(c).is_absolute() else Path(root or d.parents[1]) / c
    docs = load_docs(d, topics, corpus, extra_ids={i for x in (insights or []) for i in x.get("evidence_doc_ids", [])})
    return {"topics": topics, "shares": shares, "coords": coords, "insights": insights, "insight_notes": notes,
            "descriptions": {int(k): v.get("description") for k, v in names.get("topics", {}).items()},
            "diffs": diffs, "docs": docs, "corpus": str(corpus) if corpus else None}


def load_docs(result_dir, topics, corpus_path, extra_ids=()):
    """대표 문서(+인사이트 근거 문서)의 제목·날짜·링크·판정. 가짜 결과는 docs.json, 실제 결과는 판정 말뭉치에서 찾는다."""
    p = Path(result_dir) / "docs.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    want = {i for t in topics for i in t.get("representative_doc_ids", [])} | set(extra_ids)
    docs = {}
    if corpus_path and Path(corpus_path).exists():
        with open(corpus_path, encoding="utf-8") as f:
            for line in f:
                r = json.loads(line)
                if r.get("doc_id") in want:
                    docs[r["doc_id"]] = {k: r.get(k) for k in ("document_class", "date", "year", "title", "url", "doi", "judgment")}
    return docs


# ---------- 통계 ----------

def wilson(n, total):
    if total == 0:
        return 0.0, 0.0, 0.0
    p = n / total
    den = 1 + Z * Z / total
    centre = (p + Z * Z / (2 * total)) / den
    half = Z * math.sqrt(p * (1 - p) / total + Z * Z / (4 * total * total)) / den
    return p, max(0.0, centre - half), min(1.0, centre + half)


def newcombe(a, b):
    """두 독립 비율의 차이 a.share - b.share의 95% 구간 (뉴컴 방법 10)."""
    d = a["share"] - b["share"]
    lo = d - math.sqrt((a["share"] - a["lo"]) ** 2 + (b["hi"] - b["share"]) ** 2)
    hi = d + math.sqrt((a["hi"] - a["share"]) ** 2 + (b["share"] - b["lo"]) ** 2)
    return round(d, 4), round(lo, 4), round(hi, 4)


def trend_test(counts, totals):
    """코크란-아미티지 추세 검정. counts·totals = 연도별 (하위 주제 문서 수, 전체 문서 수). (기울기/년, z, p)."""
    ys = sorted(totals)
    N = sum(totals[y] for y in ys)
    if N == 0 or len(ys) < 3:
        return 0.0, 0.0, 1.0
    p = sum(counts.get(y, 0) for y in ys) / N
    ybar = sum(y * totals[y] for y in ys) / N
    sxx = sum(totals[y] * (y - ybar) ** 2 for y in ys)
    if sxx == 0 or p in (0, 1):
        return 0.0, 0.0, 1.0
    b = sum((y - ybar) * (counts.get(y, 0) - totals[y] * p) for y in ys) / sxx
    z = b / math.sqrt(p * (1 - p) / sxx)
    return b, z, math.erfc(abs(z) / math.sqrt(2))


def bh(ps):
    """벤야미니-호흐베르크 q값."""
    m = len(ps)
    order = sorted(range(m), key=lambda i: ps[i])
    q, prev = [1.0] * m, 1.0
    for rank in range(m, 0, -1):
        i = order[rank - 1]
        prev = min(prev, ps[i] * m / rank)
        q[i] = prev
    return q


TREND_Q = 0.05


def cell(n, total):
    p, lo, hi = wilson(n, total)
    return {"n": n, "total": total, "share": round(p, 4), "lo": round(lo, 4), "hi": round(hi, 4),
            "small": total < MIN_YEAR_TOTAL or n < MIN_CELL_N}


# ---------- 화면용 묶음 ----------

def build(data, srcs):
    """고른 출처(srcs)로 합친 숫자 묶음. 화면과 Markdown 보고서가 같이 쓴다."""
    srcs = [s for s in SOURCES if s in srcs] or list(SOURCES)
    shares = [r for r in data["shares"] if r["document_class"] in srcs]
    years = sorted({r["period"] for r in data["shares"]})
    topic_ids = sorted({r["topic"] for r in data["shares"]})

    # 연도별 전체 문서 수 (출처별 total은 하위 주제마다 같으므로 미분류 줄에서 읽는다)
    year_total = {y: sum(r["total"] for r in shares if r["period"] == y and r["topic"] == OUTLIER) for y in years}
    by_src_year = {s: {y: next((r["total"] for r in data["shares"] if r["document_class"] == s and r["period"] == y and r["topic"] == OUTLIER), 0)
                       for y in years} for s in SOURCES}
    n_of = {}
    for r in shares:
        n_of[(r["topic"], r["period"])] = n_of.get((r["topic"], r["period"]), 0) + r["n"]

    series = {k: [{"year": y, **cell(n_of.get((k, y), 0), year_total[y])} for y in years] for k in topic_ids}
    grand = sum(year_total.values())
    overall = {k: cell(sum(n_of.get((k, y), 0) for y in years), grand) for k in topic_ids}
    ok_years = [y for y in years if year_total[y] >= MIN_YEAR_TOTAL] or years
    first, last = ok_years[0], ok_years[-1]

    meta = {t["topic"]: t for t in data["topics"]}
    rows = []
    for k in topic_ids:
        if k == OUTLIER:
            continue
        t = meta.get(k, {"name": f"하위 주제 {k}", "keywords": [], "representative_doc_ids": [], "name_verified": False})
        a, b = next(c for c in series[k] if c["year"] == last), next(c for c in series[k] if c["year"] == first)
        d, lo, hi = newcombe(a, b)
        slope, z, pv = trend_test({y: n_of.get((k, y), 0) for y in ok_years}, {y: year_total[y] for y in ok_years})
        rows.append({"topic": k, "name": t["name"], "name_verified": t.get("name_verified", False),
                     "keywords": t.get("keywords", []), "description": data["descriptions"].get(k),
                     "representative_doc_ids": t.get("representative_doc_ids", []),
                     "n": overall[k]["n"], "share": overall[k]["share"], "lo": overall[k]["lo"], "hi": overall[k]["hi"],
                     "change": {"from_year": first, "to_year": last, "from": b["share"], "to": a["share"],
                                "diff": d, "lo": lo, "hi": hi, "clear": lo > 0 or hi < 0,
                                "slope": round(slope, 5), "z": round(z, 3), "p": pv},
                     "single_source": _single_source(data, k),
                     "borderline_share": t.get("borderline_share"), "borderline_heavy": bool(t.get("borderline_heavy"))})
    qs = bh([r["change"]["p"] for r in rows])
    for r, q in zip(rows, qs):
        c = r["change"]
        c["q"] = round(q, 4)
        c["label"] = ("증가" if c["z"] > 0 else "감소") if q < TREND_Q else "일정"
        c["p"] = round(c["p"], 4)
    rows.sort(key=lambda r: -r["n"])

    out = overall.get(OUTLIER, cell(0, grand))
    biggest = rows[0] if rows else None
    ups = [r for r in rows if r["change"]["label"] == "증가"]
    rising = max(ups, key=lambda r: r["change"]["z"]) if ups else None
    return {
        "sources": srcs, "years": years, "year_total": year_total, "by_src_year": by_src_year,
        "window": {"from": first, "to": last, "years": ok_years},
        "rows": rows, "series": {str(k): v for k, v in series.items()},
        "outlier": out,
        "kpis": {"docs": grand, "topics": len(rows), "outlier_share": out["share"],
                 "biggest": biggest and {"topic": biggest["topic"], "name": biggest["name"], "n": biggest["n"], "share": biggest["share"]},
                 "rising": rising and {"topic": rising["topic"], "name": rising["name"], **rising["change"]}},
    }


def _single_source(data, k):
    """이 하위 주제 문서 중 많은 쪽 출처의 비율 (합친 보기의 해석 주의 표시에 씀)."""
    n = {s: sum(r["n"] for r in data["shares"] if r["topic"] == k and r["document_class"] == s) for s in SOURCES}
    tot = sum(n.values())
    if not tot:
        return None
    s = max(n, key=n.get)
    return {"source": s, "ratio": round(n[s] / tot, 3)}


def source_compare(data):
    """출처별 비교 탭: 기간 전체 뉴스 비중 vs 논문 비중 (D-B10). B의 diffs.csv가 있으면 그 값(뉴컴 구간·BH q)을 쓴다."""
    out = []
    per = {s: build(data, [s]) for s in SOURCES}
    for r in per["news"]["rows"]:
        k = r["topic"]
        p = next(x for x in per["paper"]["rows"] if x["topic"] == k)
        if k in data["diffs"]:
            dd = data["diffs"][k]
            diff, lo, hi = float(dd["diff"]), float(dd["ci_low"]), float(dd["ci_high"])
            q = float(dd["q"]) if dd.get("q") not in (None, "") else None
        else:
            diff, lo, hi = newcombe(r, p)
            q = None
        out.append({"topic": k, "name": r["name"],
                    "news": {f: r[f] for f in ("n", "share", "lo", "hi")}, "paper": {f: p[f] for f in ("n", "share", "lo", "hi")},
                    "diff": diff, "lo": lo, "hi": hi, "q": q,
                    "clear": (q < 0.05) if q is not None else (lo > 0 or hi < 0)})
    out.sort(key=lambda x: -x["diff"])
    return {"rows": out, "totals": {s: per[s]["kpis"]["docs"] for s in SOURCES}, "from_b": bool(data["diffs"])}
