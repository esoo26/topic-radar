"""화면의 결론(1)과 선택지(4)를 만드는 계산. LLM을 쓰지 않는다 (D-005: 숫자는 코드).

입력은 데이터 약속 (3)의 shares.csv와 topics.json뿐이다.

비교 방식 (화면 표시용 규칙, B의 #10 기간 비교 결과가 나오면 그쪽 기준에 맞춘다):
- 출처마다 '시작 연도' = 그 출처에서 문서가 MIN_TOTAL건 이상인 첫 해, '끝 연도' = 마지막 해.
  (2022년처럼 문서가 적은 해는 비중이 크게 흔들리므로 시작점으로 쓰지 않는다.)
- 변화 = 끝 연도 비중 - 시작 연도 비중 (%p).
- 95% 구간 = 변화 ± 1.96 × √(se_시작² + se_끝²). 두 해의 문서는 서로 다른 문서라 독립으로 본다.
- 구간이 0을 포함하지 않으면 '뚜렷함', 포함하면 '불확실'.
"""
import csv
import json
import math
from pathlib import Path

MIN_TOTAL = 50
Z = 1.96
OUTLIER = -1


def load(result_dir):
    d = Path(result_dir)
    topics = json.loads((d / "topics.json").read_text(encoding="utf-8"))
    with open(d / "shares.csv", encoding="utf-8") as f:
        shares = [{"document_class": r["document_class"], "period": int(r["period"]), "topic": int(r["topic"]),
                   "n": int(r["n"]), "total": int(r["total"]), "share": float(r["share"]), "se": float(r["se"])}
                  for r in csv.DictReader(f)]
    with open(d / "coords.csv", encoding="utf-8") as f:
        coords = {int(r["topic"]): (float(r["x"]), float(r["y"])) for r in csv.DictReader(f)}
    insights = json.loads((d / "insights.json").read_text(encoding="utf-8"))
    docs_path = d / "docs.json"
    docs = json.loads(docs_path.read_text(encoding="utf-8")) if docs_path.exists() else {}
    return topics, shares, coords, insights, docs


def window(shares, cls):
    """출처별 비교 시작·끝 연도와 연도별 문서 수."""
    totals = {}
    for r in shares:
        if r["document_class"] == cls:
            totals[r["period"]] = r["total"]
    years = sorted(totals)
    start = next((y for y in years if totals[y] >= MIN_TOTAL), years[0])
    return start, years[-1], totals


def change(shares, cls, topic):
    start, end, _ = window(shares, cls)
    a = next(r for r in shares if r["document_class"] == cls and r["period"] == start and r["topic"] == topic)
    b = next(r for r in shares if r["document_class"] == cls and r["period"] == end and r["topic"] == topic)
    diff = b["share"] - a["share"]
    half = Z * math.sqrt(a["se"] ** 2 + b["se"] ** 2)
    lo, hi = diff - half, diff + half
    return {"from_year": start, "to_year": end, "from": a["share"], "to": b["share"],
            "diff": round(diff, 4), "lo": round(lo, 4), "hi": round(hi, 4),
            "clear": lo > 0 or hi < 0}


def summarize(topics, shares):
    rows = []
    for t in topics:
        rows.append({"topic": t["topic"], "name": t["name"], "name_verified": t.get("name_verified", False),
                     "size": t["size"], "news": change(shares, "news", t["topic"]),
                     "paper": change(shares, "paper", t["topic"])})
    return rows


def pct(x, signed=False):
    v = round(x * 100, 1)
    return (f"{v:+.1f}" if signed else f"{v:.1f}") + ("%p" if signed else "%")


def conclusion(rows):
    """1 결론: 뉴스에서 가장 많이 뜬 하위 주제와 그때 학계의 움직임, 가장 많이 줄어든 하위 주제."""
    up = max(rows, key=lambda r: r["news"]["diff"])
    down = min(rows, key=lambda r: r["news"]["diff"])
    n, p = up["news"], up["paper"]
    verb = lambda x: "늘었습니다" if x > 0 else "줄었습니다" if x < 0 else "그대로입니다"
    lines = [
        f"언론에서 가장 많이 뜬 하위 주제는 '{up['name']}'입니다",
        f"뉴스 비중이 {n['from_year']}년 {pct(n['from'])}에서 {n['to_year']}년 {pct(n['to'])}로 "
        f"{pct(n['diff'], True)} {verb(n['diff'])}"
        + ("." if n["clear"] else " (표본 흔들림 안쪽이라 불확실)."),
        f"같은 기간 학계(논문) 비중은 {pct(p['diff'], True)} {verb(p['diff'])}"
        + (" — 언론과 같은 방향입니다." if (p["diff"] > 0) == (n["diff"] > 0) and p["clear"] else
           " — 학계에서는 뚜렷한 변화가 아닙니다." if not p["clear"] else " — 언론과 반대 방향입니다."),
    ]
    if down["news"]["diff"] < 0:
        d = down["news"]
        lines.append(f"뉴스에서 가장 많이 줄어든 하위 주제는 '{down['name']}'({pct(d['diff'], True)})입니다"
                     + ("." if d["clear"] else " (불확실)."))
    return {"lines": lines, "headline_topic": up["topic"],
            "stats": [{"label": f"뉴스 비중 · {n['from_year']}→{n['to_year']}", "value": f"{pct(n['from'])} → {pct(n['to'])}"},
                      {"label": f"논문 비중 · {p['from_year']}→{p['to_year']}", "value": f"{pct(p['from'])} → {pct(p['to'])}"}]}


def options(rows, topics):
    """4 선택지: 방향이 다른 세 가지 '먼저 들여다볼 하위 주제'. 규칙은 코드, 고르는 것은 사람."""
    by_id = {t["topic"]: t for t in topics}
    lenses = [
        ("rising", "언론에서 뜨는 주제", "지금 대중의 관심이 몰리는 곳. 서비스 설명·홍보 프레임을 정할 때 먼저 본다.",
         lambda r: -r["news"]["diff"]),
        ("academic_lead", "학계가 앞선 주제", "논문 비중이 뉴스보다 높은 곳. 아직 언론이 덜 다룬 근거·논점이 있다.",
         lambda r: -(r["paper"]["to"] - r["news"]["to"])),
        ("fading", "관심이 식는 주제", "뉴스 비중이 가장 줄어든 곳. 지난 프레임이 낡았는지 확인한다.",
         lambda r: r["news"]["diff"]),
    ]
    out, used = [], set()
    for kind, title, why, key in lenses:
        r = next(x for x in sorted(rows, key=key) if x["topic"] not in used)   # 세 안이 서로 다른 주제가 되게
        used.add(r["topic"])
        t = by_id[r["topic"]]
        out.append({"kind": kind, "title": title, "why": why, "topic": r["topic"], "name": r["name"],
                    "evidence": [f"뉴스 {r['news']['from_year']}→{r['news']['to_year']}: {pct(r['news']['diff'], True)}"
                                 + ("" if r["news"]["clear"] else " (불확실)"),
                                 f"논문 {r['paper']['from_year']}→{r['paper']['to_year']}: {pct(r['paper']['diff'], True)}"
                                 + ("" if r["paper"]["clear"] else " (불확실)")],
                    "read_docs": t.get("representative_doc_ids", [])[:3]})
    return out
