"""검색 도구: 가디언(뉴스)과 OpenAlex(논문).

에이전트(LLM)가 이 도구를 고를 수 있도록 Tool Schema도 함께 정의한다 (TOOL_SCHEMAS).
이 단계의 도구는 문서를 수집하지 않는다. '얼마나 있는지'와 '무엇이 섞이는지'만 본다.
"""
import os
import random
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

GUARDIAN = "https://content.guardianapis.com/search"
OPENALEX = "https://api.openalex.org/works"
OPENALEX_COST_PER_CALL = 0.001   # 검색 호출 1회 단가: 1,000회당 1달러 (OpenAlex 공개 단가, 2026-11)
GUARDIAN_AI_TAG = "technology/artificialintelligenceai"  # 가디언의 AI 기사 태그 (기준선용)
YEARS = [2022, 2023, 2024, 2025, 2026]
_last_guardian_call = 0.0


class ToolError(RuntimeError):
    """도구 호출 실패. 메시지에는 키가 들어가지 않는다."""


def _check(r, name):
    """HTTP 오류면 키를 지운 메시지로 ToolError를 낸다 (입력 가드레일: 오류 출력에 키 노출 방지)."""
    if r.ok:
        return
    from tracing import redact
    url = redact(r.url)
    body = redact(r.text[:300])
    raise ToolError(f"{name} {r.status_code}: {body} (요청: {url})")


# ---------- 가디언 ----------
def _guardian_get(params):
    """가디언 호출 1회. 분당 60회 한도를 지키려고 호출 간격을 1.1초 이상 둔다 (실행 가드레일)."""
    global _last_guardian_call
    wait = 1.1 - (time.time() - _last_guardian_call)
    if wait > 0:
        time.sleep(wait)
    _last_guardian_call = time.time()
    r = requests.get(GUARDIAN, params={**params, "api-key": os.getenv("GUARDIAN_API_KEY")}, timeout=30)
    _check(r, "가디언")
    return r.json()["response"], int(r.headers.get("X-RateLimit-Remaining-Day", -1))


def guardian_params(query=None, tag=None):
    """가디언 검색 조건. 영어 기사만, 라이브 블로그(tone/minutebyminute)는 API 단계에서 제외."""
    p = {"lang": "en", "tag": ",".join([t for t in [tag, "-tone/minutebyminute", "-tone/newsletter-tone"] if t])}
    if query:
        p["q"] = query
    return p


def guardian_preview(query=None, tag=None, years=YEARS, n_titles=5, seed=0):
    """연도별 기사 수와 무작위 표본 제목(+시리즈·톤 태그, 묶음 기사 여부).

    연도마다 2회 호출: ① 1건만 요청해 전체 수(total)를 읽고 ② 무작위 쪽에서 제목 n건을 받는다.
    관련도순 맨 앞 제목만 보면 '검색어와 가장 닮은 기사'만 보게 되어 관련성을 과대평가하므로 무작위 쪽을 쓴다.
    """
    from filters import is_roundup
    rng = random.Random(seed)
    out = {"by_year": {}, "samples": {}}
    calls = 0
    left = -1
    for y in years:
        base = {**guardian_params(query, tag), "from-date": f"{y}-01-01", "to-date": f"{y}-12-31", "order-by": "newest"}
        resp, left = _guardian_get({**base, "page-size": 1})
        calls += 1
        total = resp["total"]
        out["by_year"][y] = total
        if total == 0:
            out["samples"][y] = []
            continue
        page = rng.randint(1, max(1, total // n_titles))
        resp, left = _guardian_get({**base, "page-size": n_titles, "page": page, "show-tags": "series,tone"})
        calls += 1
        items = []
        for x in resp["results"]:
            tags = [t["id"] for t in x.get("tags", [])]
            items.append({"title": x["webTitle"], "tags": tags, "roundup": is_roundup(x["webTitle"], tags)})
        out["samples"][y] = items
    out["remaining_today"] = left
    return out, calls


def guardian_ai_baseline(years=YEARS):
    """기준선: 가디언 AI 태그가 붙은 전체 기사 수(연도별). 주제 기사 증가가 AI 보도 전체 증가 때문인지 구분하는 데 쓴다."""
    out = {}
    calls = 0
    for y in years:
        resp, _ = _guardian_get({**guardian_params(tag=GUARDIAN_AI_TAG), "from-date": f"{y}-01-01", "to-date": f"{y}-12-31", "page-size": 1})
        calls += 1
        out[y] = resp["total"]
    return out, calls


# ---------- OpenAlex ----------
def _openalex_get(params):
    r = requests.get(OPENALEX, params={**params, "api_key": os.getenv("OPENALEX_API_KEY")}, timeout=30)
    _check(r, "OpenAlex")
    return r.json()


def openalex_filter(query, title_query=None, years=YEARS):
    """OpenAlex 검색 조건: 영어, 학술 논문·프리프린트, 제목+초록 안에서만 검색.
    title_query가 있으면 그 검색식은 '제목'에 있어야 한다 (더 엄격).
    필터 문법상 쉼표는 조건 구분자라 검색식에서 지운다."""
    q = query.replace(",", " ")
    f = [f"publication_year:{min(years)}-{max(years)}", "language:en", "type:article|preprint",
         f"title_and_abstract.search:{q}"]
    if title_query:
        f.append(f"title.search:{title_query.replace(',', ' ')}")
    return ",".join(f)


def openalex_preview(query, title_query=None, years=YEARS, n_titles=5, seed=0):
    """연도별 논문 수, 초록 보유율, 연도별 무작위 표본 제목.

    ① group_by로 연도별 수(1회) ② 초록 있는 논문만 다시 연도별 수(1회) ③ 연도마다 무작위 표본 n건(sample 기능).
    """
    flt = openalex_filter(query, title_query, years)
    calls = 0
    g = _openalex_get({"filter": flt, "group_by": "publication_year"})
    calls += 1
    by_year = {int(x["key"]): x["count"] for x in g["group_by"]}
    g = _openalex_get({"filter": flt + ",has_abstract:true", "group_by": "publication_year"})
    calls += 1
    with_abs = {int(x["key"]): x["count"] for x in g["group_by"]}
    out = {"by_year": {y: by_year.get(y, 0) for y in years},
           "abstract_rate": {y: round(with_abs.get(y, 0) / by_year[y], 3) if by_year.get(y) else None for y in years},
           "samples": {}}
    for y in years:
        if not by_year.get(y):
            out["samples"][y] = []
            continue
        fy = flt.replace(f"publication_year:{min(years)}-{max(years)}", f"publication_year:{y}")
        j = _openalex_get({"filter": fy, "sample": n_titles, "seed": seed, "per_page": n_titles})
        calls += 1
        out["samples"][y] = [w.get("display_name") or w.get("title") for w in j["results"]]
    return out, calls, calls * OPENALEX_COST_PER_CALL


# ---------- 에이전트용 도구 명세 (Tool Schema) ----------
TOOL_SCHEMAS = [
    {
        "name": "preview_sources",
        "description": ("검색식 하나로 가디언 뉴스와 OpenAlex 논문의 연도별 문서 수, 논문 초록 보유율, "
                        "연도별 무작위 표본 제목을 돌려준다. 문서를 수집하지는 않는다. "
                        "검색식이 너무 넓은지(무관한 문서가 섞임) 좁은지(연도별 문서가 너무 적음) 판단할 때 쓴다."),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string",
                          "description": '불리언 검색식. 구문은 큰따옴표, 연산자는 대문자 AND/OR/NOT. '
                                         '예: "artificial intelligence" AND (jobs OR workers)'}
            },
            "required": ["query"],
        },
    }
]


# ---------- ReAct 루프용 도구 (이슈 #3) ----------
def guardian_tags(keyword, n=8):
    """가디언 키워드 태그 후보 찾기 (1회 호출). 예: 'artificial intelligence' → technology/artificialintelligenceai"""
    global _last_guardian_call
    wait = 1.1 - (time.time() - _last_guardian_call)
    if wait > 0:
        time.sleep(wait)
    _last_guardian_call = time.time()
    r = requests.get("https://content.guardianapis.com/tags",
                     params={"q": keyword, "type": "keyword", "page-size": n, "api-key": os.getenv("GUARDIAN_API_KEY")}, timeout=30)
    _check(r, "가디언 태그")
    return [{"id": t["id"], "name": t["webTitle"]} for t in r.json()["response"]["results"]], 1


def guardian_counts_and_sample(query=None, tag=None, years=YEARS, n_pages=2, page_size=10, seed=0):
    """연도별 기사 수(연도당 1회) + 전체 기간 무작위 쪽 n_pages개에서 표본(제목+요약문). 묶음 기사는 표본에서 제외."""
    from filters import is_roundup
    rng = random.Random(seed)
    by_year, calls = {}, 0
    for y in years:
        resp, _ = _guardian_get({**guardian_params(query, tag), "from-date": f"{y}-01-01", "to-date": f"{y}-12-31", "page-size": 1})
        calls += 1
        by_year[y] = resp["total"]
    total = sum(by_year.values())
    sample = []
    if total:
        pages = sorted(rng.sample(range(1, max(2, total // page_size + 1)), min(n_pages, max(1, total // page_size))))
        for pg in pages:
            resp, left = _guardian_get({**guardian_params(query, tag), "from-date": f"{min(years)}-01-01",
                                        "to-date": f"{max(years)}-12-31", "order-by": "newest", "page-size": page_size,
                                        "page": pg, "show-fields": "trailText", "show-tags": "series,tone"})
            calls += 1
            for x in resp["results"]:
                tags = [t["id"] for t in x.get("tags", [])]
                if not is_roundup(x["webTitle"], tags):
                    sample.append({"id": x["id"], "title": x["webTitle"],
                                   "text": (x.get("fields") or {}).get("trailText", ""), "date": x["webPublicationDate"][:10]})
    return {"by_year": by_year, "sample": sample}, calls


def _abstract(inv):
    """OpenAlex 초록(단어→위치 색인)을 문장으로 되돌린다."""
    if not inv:
        return ""
    pos = {i: w for w, idx in inv.items() for i in idx}
    return " ".join(pos[i] for i in sorted(pos))


def openalex_counts_and_sample(query, title_query=None, years=YEARS, n=20, seed=0):
    """연도별 논문 수(1회) + 초록 보유 수(1회) + 전체 기간 무작위 표본 n건(1회, 초록 포함). 영어가 아닌 초록은 표본에서 표시."""
    from filters import is_english
    flt = openalex_filter(query, title_query, years)
    g = _openalex_get({"filter": flt, "group_by": "publication_year"})
    by_year = {y: 0 for y in years} | {int(x["key"]): x["count"] for x in g["group_by"] if int(x["key"]) in years}
    g = _openalex_get({"filter": flt + ",has_abstract:true", "group_by": "publication_year"})
    n_abs = sum(x["count"] for x in g["group_by"])
    j = _openalex_get({"filter": flt, "sample": n, "seed": seed, "per_page": n})
    sample, non_en = [], 0
    for w in j["results"]:
        text = _abstract(w.get("abstract_inverted_index"))
        if not is_english(text):
            non_en += 1
            continue
        sample.append({"id": w["id"].split("/")[-1], "title": w.get("display_name") or "", "text": text,
                       "date": str(w.get("publication_year"))})
    total = sum(by_year.values())
    return {"by_year": by_year, "abstract_rate": round(n_abs / total, 3) if total else None,
            "sample": sample, "non_english_in_sample": non_en, "sample_drawn": len(j["results"])}, 3, 3 * OPENALEX_COST_PER_CALL
