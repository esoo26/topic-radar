"""LLM 호출 래퍼 (이슈 #5). 모든 LLM 호출은 이 함수 하나를 거친다 (하네스).

- 모델은 .env의 LLM_MODEL로 고정한다.
- 답은 '도구 강제 호출'로 정해진 JSON 형식으로만 받는다 (Output Parser).
- 받은 JSON은 pydantic으로 검사하고, 틀리면 오류를 알려 주고 1회만 다시 요청한다 (출력 가드레일).
- 호출마다 토큰·비용·시간을 트레이서에 기록하고, 실행당 비용 상한을 넘으면 멈춘다 (실행 가드레일).
"""
import os
import time
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from pydantic import ValidationError

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

MODEL = os.getenv("LLM_MODEL", "claude-haiku-5-5")
# Haiku 5.5 단가(프롬프트 10만 토큰 이하): 입력 $0.10, 출력 $0.50 / 100만 토큰 (2026-11 공개 단가)
PRICE_IN, PRICE_OUT = 0.10 / 1e6, 0.50 / 1e6
RUN_BUDGET_USD = float(os.getenv("RUN_BUDGET_USD", "0.50"))
_client = None


class BudgetExceeded(RuntimeError):
    pass


def ask_json(system, user, schema, model_cls, tool_name, tool_desc, tracer=None, step="", max_tokens=8000,
             temperature=None):
    """LLM에게 schema 형식의 JSON으로 답하게 하고, model_cls(pydantic)로 검사한 결과를 돌려준다.

    temperature: 지정하면 그 값으로 고정(예: 판정은 0, D-A06). 지정하지 않으면 API 기본값(이전과 같은 동작).
    """
    global _client
    _client = _client or anthropic.Anthropic()
    if tracer and tracer.cost_usd >= RUN_BUDGET_USD:
        raise BudgetExceeded(f"실행당 비용 상한 ${RUN_BUDGET_USD} 도달")
    tool = {"name": tool_name, "description": tool_desc, "input_schema": schema}
    messages = [{"role": "user", "content": user}]
    err = None
    for attempt in (1, 2):
        t = time.time()
        extra = {} if temperature is None else {"temperature": temperature}
        resp = _client.messages.create(model=MODEL, max_tokens=max_tokens, system=system, tools=[tool],
                                       tool_choice={"type": "tool", "name": tool_name}, messages=messages, **extra)
        ms = (time.time() - t) * 1000
        u = resp.usage
        cost = u.input_tokens * PRICE_IN + u.output_tokens * PRICE_OUT
        block = next((b for b in resp.content if b.type == "tool_use"), None)
        try:
            if block is None:
                raise ValueError("도구 호출 없이 답함")
            parsed = model_cls.model_validate(block.input)
            ok = True
        except (ValidationError, ValueError) as e:
            ok, err = False, str(e)[:500]
        if tracer:
            tracer.log(step, "llm", f"{tool_name} (시도 {attempt})", {"형식 검사": "통과" if ok else f"실패: {err[:120]}"},
                       ms, calls=1, cost_usd=cost, tokens={"in": u.input_tokens, "out": u.output_tokens})
        if ok:
            return parsed
        if block is None:
            messages += [{"role": "assistant", "content": resp.content},
                         {"role": "user", "content": f"반드시 {tool_name} 도구로 답하세요."}]
        else:
            messages += [{"role": "assistant", "content": resp.content},
                         {"role": "user", "content": [{"type": "tool_result", "tool_use_id": block.id, "is_error": True,
                                                       "content": f"형식 오류: {err}. 같은 도구로 형식을 지켜 다시 답하세요."}]}]
    raise ValueError(f"LLM 출력 형식 검사 2회 실패: {err}")
