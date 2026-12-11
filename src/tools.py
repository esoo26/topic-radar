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


# ---------- 가디언 ----------
def _guardian_get(params):
    """가디언 호출 1회. 분당 60회 한도를 지키려고 호출 간격을 1.1초 이상 둔다 (실행 가드레일)."""
    global _last_guardian_call
    wait = 1.1 - (time.time() - _last_guardian_call)
    if wait > 0:
        time.sleep(wait)
    _last_guardian_call = time.time()
    r = requests.get(GUARDIAN, params={**params, "api-key": os.getenv("GUARDIAN_API_KEY")}, timeout=30)
    r.raise_for_status()
    return r.json()["response"], int(r.headers.get("X-RateLimit-Remaining-Day", -1))


def guardian_preview(query, years=YEARS, n_titles=5, seed=0):
    """연도별 기사 수와 무작위 표본 제목.

    연도마다 2회 호출: ① 1건만 요청해 전체 수(total)를 읽고 ② 무작위 쪽에서 제목 n건을 받는다.
    관련도순 맨 앞 제목만 보면 '검색어와 가장 닮은 기사'만 보게 되어 관련성을 과대평가하므로 무작위 쪽을 쓴다.
    """
    rng = random.Random(seed)
    out = {"by_year": {}, "samples": {}}
    calls = 0
    left = -1
    for y in years:
        base = {"q": query, "from-date": f"{y}-01-01", "to-date": f"{y}-12-31", "order-by": "newest"}
        resp, left = _guardian_get({**base, "page-size": 1})
        calls += 1
        total = resp["total"]
        out["by_year"][y] = total
        if total == 0:
            out["samples"][y] = []
            continue
        page = rng.randint(1, max(1, total // n_titles))
        resp, left = _guardian_get({**base, "page-size": n_titles, "page": page})
        calls += 1
        out["samples"][y] = [x["webTitle"] for x in resp["results"]]
    out["remaining_today"] = left
    return out, calls


def guardian_ai_baseline(years=YEARS):
    """기준선: 가디언 AI 태그가 붙은 전체 기사 수(연도별). 주제 기사 증가가 AI 보도 전체 증가 때문인지 구분하는 데 쓴다."""
    out = {}
    calls = 0
    for y in years:
        resp, _ = _guardian_get({"tag": GUARDIAN_AI_TAG, "from-date": f"{y}-01-01", "to-date": f"{y}-12-31", "page-size": 1})
        calls += 1
        out[y] = resp["total"]
    return out, calls


# ---------- OpenAlex ----------
def _openalex_get(params):
    r = requests.get(OPENALEX, params={**params, "api_key": os.getenv("OPENALEX_API_KEY")}, timeout=30)
    r.raise_for_status()
    return r.json()


def openalex_preview(query, years=YEARS, n_titles=5, seed=0):
    """연도별 논문 수, 초록 보유 수, 연도별 무작위 표본 제목.

    ① group_by로 연도별 수(1회) ② 초록 있는 논문만 다시 연도별 수(1회) ③ 연도마다 무작위 표본 n건(sample 기능).
    """
    y0, y1 = min(years), max(years)
    base = {"search": query}
    calls = 0
    g = _openalex_get({**base, "filter": f"publication_year:{y0}-{y1}", "group_by": "publication_year"})
    calls += 1
    by_year = {int(x["key"]): x["count"] for x in g["group_by"]}
    g = _openalex_get({**base, "filter": f"publication_year:{y0}-{y1},has_abstract:true", "group_by": "publication_year"})
    calls += 1
    with_abs = {int(x["key"]): x["count"] for x in g["group_by"]}
    out = {"by_year": {y: by_year.get(y, 0) for y in years},
           "abstract_rate": {y: round(with_abs.get(y, 0) / by_year[y], 3) if by_year.get(y) else None for y in years},
           "samples": {}}
    for y in years:
        if not by_year.get(y):
            out["samples"][y] = []
            continue
        j = _openalex_get({**base, "filter": f"publication_year:{y}", "sample": n_titles, "seed": seed, "per_page": n_titles})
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
