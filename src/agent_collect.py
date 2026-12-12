"""수집 계획 에이전트: ReAct 루프 (이슈 #3).

생각(LLM이 검색 조건 제안·수정) → 행동(규모 미리보기 도구) → 관찰(연도별 수 + 표본 관련 비율) → … 최대 3회(종료 조건).
마지막에 사람이 검색 조건을 승인한다 (Human-in-the-loop).

맥에서 실행:  python src/agent_collect.py "AI와 노동"
"""
import json
import math
import re
import sys
import time

from pydantic import BaseModel

from llm import ask_json
from relevance import AI_LABOUR_DEFINITION, judge
from tools import YEARS, ToolError, guardian_counts_and_sample, guardian_tags, openalex_counts_and_sample
from tracing import Tracer

MAX_ROUNDS = 3  # 종료 조건

SYSTEM = """You design search queries for building a research corpus on a topic, from two sources:
1) The Guardian Content API (news). Boolean syntax: quoted phrases, uppercase AND/OR/NOT, parentheses.
   Two news queries are used and their results are merged:
   - news_query: a full boolean query searched in the whole article text.
   - news_tag + news_tag_query: articles carrying an editorial Guardian tag AND matching news_tag_query
     (news_tag_query should cover only the part of the topic the tag does not cover). Leave news_tag empty if none fits.
2) OpenAlex (scholarly papers, English, articles/preprints). Same boolean syntax, but NEVER use commas.
   - paper_query must appear in title or abstract; paper_title_query (optional) must ALSO appear in the title.
Targets: papers precision >= 0.6. News precision >= 0.3 is acceptable because an LLM screen removes irrelevant
documents later, but aim for as many relevant news articles per year as possible (ideally 50+ per year).
Recall matters more than precision here: a later LLM screen removes irrelevant documents, but documents missed by the
queries are lost for good. Rules:
- Use NOT only to remove homonyms (e.g. 'Labor' = Australian party, 'labor' = childbirth). NEVER use NOT on words that
  can appear in relevant documents (e.g. healthcare, scheduling, deepfake, data centre), and never on words that
  appeared only by chance in a small sample.
- Sample precision has wide confidence intervals. If the 95% intervals of two rounds overlap, treat them as NOT
  different; do not chase small differences. Prefer accepting when changes are within noise.
- Fix ambiguity with phrases, title restriction or a tag rather than long NOT lists.
Write the reason in Korean."""

QUERY_PROPS = {
    "news_query": {"type": "string"},
    "news_tag": {"type": "string", "description": "candidate tag id or empty string"},
    "news_tag_query": {"type": "string"},
    "paper_query": {"type": "string"},
    "paper_title_query": {"type": "string", "description": "may be empty"},
    "tag_search": {"type": "string", "description": "English keyword to look up Guardian tags"},
    "reason": {"type": "string", "description": "한국어 2~3문장"},
}
PLAN_SCHEMA = {"type": "object", "properties": QUERY_PROPS, "required": list(QUERY_PROPS)}
REVIEW_SCHEMA = {"type": "object",
                 "properties": {"decision": {"type": "string", "enum": ["accept", "revise"]}, **QUERY_PROPS},
                 "required": ["decision", *QUERY_PROPS]}


def clean(v):
    """LLM이 빈칸 대신 써넣는 '""', 'none' 같은 값을 진짜 빈 문자열로 바꾼다."""
    v = (v or "").strip()
    if v.strip('"\' ').lower() in ("", "none", "null", "n/a"):
        return ""
    if v[:1] == v[-1:] and v[:1] in ('"', "'") and " " not in v:   # "technology/..." → technology/... (태그처럼 공백 없는 값만)
        v = v[1:-1]
    return v


class Plan(BaseModel):
    news_query: str
    news_tag: str
    news_tag_query: str
    paper_query: str
    paper_title_query: str
    tag_search: str
    reason: str


class Review(Plan):
    decision: str


def wilson(k, n, z=1.96):
    """비율의 95% 윌슨 신뢰구간 (표본이 작을 때 정규근사보다 안정적)."""
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0, c - h), min(1, c + h))


def act_and_observe(q, tr, rnd, tag_ids):
    """행동: 미리보기 도구 실행 → 관찰: 표본 관련성 판정까지 해서 요약을 만든다.
    도구가 실패하면 멈추지 않고 실패 내용을 관찰로 남긴다 (LLM이 보고 고치도록)."""
    for f in ("news_tag", "news_tag_query", "paper_title_query"):  # 빈칸·따옴표 정규화
        setattr(q, f, clean(getattr(q, f)))
    obs = {"round": rnd, "queries": q.model_dump(exclude={"reason", "tag_search"}), "sources": {}, "errors": []}
    if q.news_tag and q.news_tag not in tag_ids:   # 출력 가드레일: 후보 목록에 없는 태그는 버린다
        obs["errors"].append(f"news_tag '{q.news_tag}' is not one of the candidate tags; ignored.")
        tr.log(f"{rnd}회차 검사", "guard", "태그 검증", {"버린 태그": q.news_tag}, 0)
        q.news_tag = ""
        obs["queries"]["news_tag"] = ""
    jobs = [("news_full", dict(query=q.news_query))]
    if q.news_tag:
        jobs.append(("news_tag", dict(query=q.news_tag_query or None, tag=q.news_tag)))
    for name, kw in jobs:
        t = time.time()
        try:
            r, n = guardian_counts_and_sample(**kw, seed=rnd)
            tr.log(f"{rnd}회차 행동", "guardian", f"{name}: {kw}", r["by_year"], (time.time() - t) * 1000, calls=n)
            obs["sources"][name] = r
        except ToolError as e:
            obs["errors"].append(f"{name} failed: {e}")
            tr.log(f"{rnd}회차 행동", "guardian", f"{name}: {kw}", {"실패": str(e)[:200]}, (time.time() - t) * 1000)
    t = time.time()
    try:
        r, n, cost = openalex_counts_and_sample(q.paper_query, q.paper_title_query or None, seed=rnd)
        tr.log(f"{rnd}회차 행동", "openalex", q.paper_query, r["by_year"], (time.time() - t) * 1000, calls=n, cost_usd=cost)
        obs["sources"]["papers"] = r
    except ToolError as e:
        obs["errors"].append(f"papers failed: {e}")
        tr.log(f"{rnd}회차 행동", "openalex", q.paper_query, {"실패": str(e)[:200]}, (time.time() - t) * 1000)

    for name, r in obs["sources"].items():
        res = judge(r["sample"], AI_LABOUR_DEFINITION, tracer=tr) if r["sample"] else {}
        k = sum(1 for v in res.values() if v["relevant"])
        m = sum(1 for v in res.values() if v["relevant"] is not None)
        lo, hi = wilson(k, m)
        total = sum(r["by_year"].values())
        r["precision"] = {"k": k, "n": m, "p": round(k / m, 2) if m else None, "ci95": [round(lo, 2), round(hi, 2)]}
        r["est_relevant_total"] = round(total * k / m) if m else None
        r["irrelevant_examples"] = [{"title": d["title"], "why": res[d["id"]]["reason"]}
                                    for d in r["sample"] if res.get(d["id"], {}).get("relevant") is False][:6]
        r["judgments"] = res
    return obs


def observation_text(obs, tags):
    lines = [f"Round {obs['round']} queries: {json.dumps(obs['queries'], ensure_ascii=False)}"]
    for name, r in obs["sources"].items():
        p = r["precision"]
        lines.append(f"- {name}: counts by year {r['by_year']}; sample precision {p['k']}/{p['n']} "
                     f"(95% CI {p['ci95']}); estimated relevant total {r['est_relevant_total']}")
        if name == "papers":
            lines.append(f"  abstract rate {r['abstract_rate']}; non-English in sample {r['non_english_in_sample']}/{r['sample_drawn']}")
        for e in r["irrelevant_examples"]:
            lines.append(f"  irrelevant: {e['title'][:100]} — {e['why']}")
    for e in obs.get("errors", []):
        lines.append(f"- ERROR: {e}")
    if tags:
        lines.append(f"Guardian tag candidates: {json.dumps(tags, ensure_ascii=False)}")
    return "\n".join(lines)


def run(topic):
    tr = Tracer("agent-collect")
    print(f"실행 ID: {tr.run_id} / 주제: {topic}\n")
    user0 = f"Topic: {topic}\n<definition>\n{AI_LABOUR_DEFINITION}\n</definition>\nPropose initial queries. Leave news_tag empty for now."
    q = ask_json(SYSTEM, user0, PLAN_SCHEMA, Plan, "propose_queries", "초기 검색 조건을 제안한다.", tracer=tr, step="0회차 생각")
    print(f"  생각: {q.reason}")
    tags, n = guardian_tags(q.tag_search)
    tr.log("0회차 행동", "guardian", f"태그 찾기: {q.tag_search}", tags, 0, calls=n)

    history = []
    for rnd in range(1, MAX_ROUNDS + 1):
        obs = act_and_observe(q, tr, rnd, {t["id"] for t in tags})
        history.append(obs)
        text = "\n\n".join(observation_text(o, tags) for o in history)
        for name, r in obs["sources"].items():
            p = r["precision"]
            print(f"  관찰 {rnd}회차 {name}: 연도별 {list(r['by_year'].values())}, 표본 관련 {p['k']}/{p['n']} "
                  f"(95% CI {p['ci95']}), 추정 관련 문서 {r['est_relevant_total']}")
        for e in obs["errors"]:
            print(f"  관찰 {rnd}회차 오류: {e[:200]}")
        if rnd == MAX_ROUNDS:
            print("  종료 조건: 최대 회차 도달")
            break
        rv = ask_json(SYSTEM, f"Topic: {topic}\n<definition>\n{AI_LABOUR_DEFINITION}\n</definition>\n\n"
                              f"Observations so far:\n{text}\n\nDecide: accept the latest queries, or revise them.",
                      REVIEW_SCHEMA, Review, "review_queries", "관찰을 보고 수용하거나 수정한다.", tracer=tr, step=f"{rnd}회차 생각")
        print(f"  생각 {rnd}회차: {rv.decision} — {rv.reason}")
        if rv.decision == "accept":
            break
        q = Plan(**rv.model_dump(exclude={"decision"}))

    loop_sec = round(time.time() - tr.t0, 1)   # 사람의 승인 시간은 빼고 잰다
    tr.save("agent_collect", {"topic": topic, "definition": AI_LABOUR_DEFINITION, "tag_candidates": tags,
                              "history": history, "loop_sec": loop_sec})
    print(f"\n=== 회차별 비교 (루프 {loop_sec}초) ===")
    for o in history:
        cells = []
        for name, r in o["sources"].items():
            p = r["precision"]
            cells.append(f"{name} {sum(r['by_year'].values()):,}건 관련 {p['k']}/{p['n']} {p['ci95']} 추정 {r['est_relevant_total']}")
        print(f"[{o['round']}회차] " + " | ".join(cells))
        nots = [f"{k}: NOT {m}" for k, v in o["queries"].items() for m in re.findall(r"NOT\s*(\([^)]*\)|\S+)", v or "")]
        for n_ in nots:
            print(f"      ⚠ 제외 조건 {n_}")
    choice = input("\n수집에 쓸 회차 번호를 입력하세요 (취소는 n): ").strip()   # Human-in-the-loop
    chosen = next((o for o in history if str(o["round"]) == choice), None)
    if chosen:
        print(json.dumps(chosen["queries"], ensure_ascii=False, indent=2))
    tr.save("approval", {"approved": bool(chosen), "round": chosen["round"] if chosen else None,
                         "queries": chosen["queries"] if chosen else None})
    s = tr.summary()
    print(f"\n승인: {bool(chosen)} (회차 {choice}). 루프 {loop_sec}초, 호출 {s['api_calls']}, 비용 ${s['cost_usd']}, 기록: runs/{tr.run_id}/")


if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) > 1 else "AI와 노동")
