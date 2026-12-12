"""수집 누락 점검 (이슈 #7 부속): AI 서비스명(ChatGPT 등)으로만 AI를 언급하는 기사를 우리 검색식이 놓치는가?

맥에서 실행:  python src/screen_probe.py 20261212-185647-agent-collect     (가디언 호출 6회)
- 승인된 뉴스 검색식의 노동 단어는 그대로 두고, AI 단어 대신 서비스명으로 찾는다.
- 우리 검색식의 AI 단어(AI, artificial intelligence, chatbot 등)가 하나도 없는 기사만 센다
  → 서비스명을 검색식에 더했을 때 새로 늘어날 기사 수.
- 가디언 검색은 본문까지 찾으므로, 본문 어디에도 AI·chatbot이 없는 기사만 해당한다.
- 'Gemini', 'Claude'는 별자리·사람 이름과 겹쳐 'Google Gemini', 'Anthropic'으로 찾는다.
"""
import json
import re
import sys

from tools import YEARS, _guardian_get, guardian_params
from tracing import ROOT, Tracer
import time

SERVICES = ('(ChatGPT OR OpenAI OR "GPT-4" OR "GPT-5" OR Copilot OR Bard OR "Google Gemini" OR Anthropic '
            'OR Midjourney OR "Stable Diffusion" OR DeepSeek OR Grok)')


def main(approval_run):
    q = json.loads((ROOT / "runs" / approval_run / "approval.json").read_text())["queries"]["news_query"]
    ai_part, labour_part = re.match(r"^\s*(\(.*?\))\s+AND\s+(\(.*\))\s*$", q).groups()
    probe = f"{SERVICES} AND {labour_part} AND NOT {ai_part}"
    tr = Tracer("probe")
    print(f"점검 ID: {tr.run_id}\n검색식: {probe}\n")
    counts, left = {}, None
    for y in YEARS:
        t = time.time()
        resp, left = _guardian_get({**guardian_params(probe), "from-date": f"{y}-01-01", "to-date": f"{y}-12-31",
                                    "page-size": 1})
        counts[str(y)] = resp["total"]
        tr.log("점검", "guardian", f"{y}년 서비스명만 언급", {"기사": resp["total"]}, (time.time() - t) * 1000, calls=1)
    t = time.time()
    resp, left = _guardian_get({**guardian_params(probe), "from-date": f"{min(YEARS)}-01-01",
                                "to-date": f"{max(YEARS)}-12-31", "page-size": 30, "order-by": "relevance"})
    titles = [{"date": x["webPublicationDate"][:10], "title": x["webTitle"], "url": x["webUrl"]} for x in resp["results"]]
    tr.log("점검", "guardian", "예시 제목 30건", {"받음": len(titles), "남은 호출": left}, (time.time() - t) * 1000, calls=1)
    tr.save("probe", {"approval_run": approval_run, "query": probe, "by_year": counts, "examples": titles})
    tr.summary()
    print(f"\n연도별 새로 늘어날 기사 수: {counts}  (합계 {sum(counts.values())})")
    print("예시 제목:")
    for x in titles[:15]:
        print(f"  {x['date']}  {x['title'][:90]}")
    print(f"\n가디언 남은 호출: {left}\n기록: runs/{tr.run_id}/")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("사용법: python src/screen_probe.py <승인된 agent-collect 실행 ID>")
    main(sys.argv[1])
