"""키와 접속 점검. 키 값은 출력하지 않는다.
실행: python3 src/check_env.py
"""
import os
from pathlib import Path
import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")


def mask(v):
    return "(비어 있음)" if not v else f"{v[:6]}… ({len(v)}자)"


def check(name, fn):
    try:
        print(f"[OK]   {name}: {fn()}")
    except Exception as e:
        msg = str(e)
        for k in ["OPENALEX_API_KEY", "GUARDIAN_API_KEY", "ANTHROPIC_API_KEY", "GITHUB_TOKEN"]:
            if os.getenv(k):
                msg = msg.replace(os.getenv(k), "***")  # 입력 가드레일: 로그에 키 노출 방지
        print(f"[실패] {name}: {type(e).__name__}: {msg[:200]}")


def openalex():
    r = requests.get("https://api.openalex.org/works",
                     params={"search": "artificial intelligence labor", "per_page": 1,
                             "api_key": os.getenv("OPENALEX_API_KEY")}, timeout=20)
    r.raise_for_status()
    left = r.headers.get("X-RateLimit-Remaining-USD") or r.headers.get("X-RateLimit-Remaining")
    return f"검색 결과 {r.json()['meta']['count']:,}건, 남은 일일 예산 {left}"


def guardian():
    r = requests.get("https://content.guardianapis.com/search",
                     params={"q": '"artificial intelligence"', "page-size": 1,
                             "api-key": os.getenv("GUARDIAN_API_KEY")}, timeout=20)
    r.raise_for_status()
    h = {k: v for k, v in r.headers.items() if "ratelimit" in k.lower()}
    return f"검색 결과 {r.json()['response']['total']:,}건, 한도 헤더 {h}"


def anthropic_():
    import anthropic
    c = anthropic.Anthropic()
    m = c.messages.create(model=os.getenv("LLM_MODEL"), max_tokens=10,
                          messages=[{"role": "user", "content": "Reply with: ok"}])
    return f"모델 {m.model}, 응답 '{m.content[0].text.strip()}', 토큰 입력 {m.usage.input_tokens}/출력 {m.usage.output_tokens}"


def github():
    r = requests.get("https://api.github.com/repos/esoo26/topic-radar",
                     headers={"Authorization": f"Bearer {os.getenv('GITHUB_TOKEN')}"}, timeout=20)
    r.raise_for_status()
    j = r.json()
    return f"{j['full_name']}, 비공개={j['private']}, 쓰기권한={j['permissions'].get('push')}"


if __name__ == "__main__":
    for k in ["OPENALEX_API_KEY", "GUARDIAN_API_KEY", "ANTHROPIC_API_KEY", "GITHUB_TOKEN", "LLM_MODEL"]:
        print(f"{k}: {mask(os.getenv(k)) if 'KEY' in k or 'TOKEN' in k else os.getenv(k)}")
    print()
    check("OpenAlex", openalex)
    check("가디언", guardian)
    check("Claude", anthropic_)
    check("GitHub", github)
