"""분석 방법 페이지용 화면 캡처 (D-C10): 실제 화면을 찍고, 설명할 부분의 위치(번호 표시)를 함께 기록한다.

화면이 바뀌면 다시 찍는다:  python web/make_method_shots.py [http://127.0.0.1:5001] [실행묶음ID]
결과: web/static/method/step-N[-k].png + web/static/method/shots.json (화면 주소 /method/...)
  shots.json = {"run": 묶음ID, "steps": {"1": [{"src", "caption", "link", "markers": [{"n", "x", "y", "w", "h", "label"}]}]}}
  x·y·w·h는 이미지 안 비율(0~1). 번호 상자와 라벨은 분석 방법 카드가 그림 위에 겹쳐 그린다.
playwright가 필요하다 (pip install playwright && python -m playwright install chromium).
실행 중 화면(2~4단계)은 지금 돌고 있는 실행이 있어야 찍힌다 — 없으면 MOCKS의 묶음 ID를 실행 중 상태 manifest로 만들어 쓴다(시험용).
"""
import asyncio
import json
import sys
from pathlib import Path

from playwright.async_api import async_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5001"
RUN = sys.argv[2] if len(sys.argv) > 2 else "20261215-201009-pipeline"
MOCKS = {"check": "20261215-235901-pipeline", "collect": "20261215-235902-pipeline", "screen": "20261215-235903-pipeline"}
OUT = Path(__file__).resolve().parent / "static" / "method"
W, H = 1280, 1700          # 세로를 넉넉히: 찍을 영역이 창 밖으로 잘리면 번호 위치가 어긋난다


async def shoot(pg, name, clip_sel, marks, pad=12, max_h=None):
    """clip_sel 영역을 찍고, marks의 (선택자, 라벨) 위치를 그 영역 안 비율로 바꾼다."""
    await pg.wait_for_timeout(1600)                       # 실행 중 화면은 1초마다 다시 그려지므로 자리 잡을 때까지
    await pg.evaluate("window.scrollTo(0, 0)")
    box = await pg.locator(clip_sel).first.bounding_box()
    clip = {"x": max(0, box["x"] - pad), "y": max(0, box["y"] - pad), "width": min(W, box["width"] + 2 * pad), "height": min(box["height"] + 2 * pad, max_h or 10 ** 5)}
    out = []
    for i, (sel, label) in enumerate(marks, 1):
        sels = sel if isinstance(sel, (list, tuple)) else [sel]          # 선택자 여러 개면 모두 감싸는 상자 (D, 12/16)
        bs = [await pg.locator(x).first.bounding_box() for x in sels if await pg.locator(x).count()]
        bs = [x for x in bs if x]
        b = ({"x": min(x["x"] for x in bs), "y": min(x["y"] for x in bs),
              "width": max(x["x"] + x["width"] for x in bs) - min(x["x"] for x in bs),
              "height": max(x["y"] + x["height"] for x in bs) - min(x["y"] for x in bs)} if bs else None)
        if not b:
            print("  ! 찾지 못함:", sel)
            continue
        x, y = (b["x"] - clip["x"]) / clip["width"], (b["y"] - clip["y"]) / clip["height"]
        w, h = min(b["width"] / clip["width"], 1 - x), min(b["height"] / clip["height"], 1 - y)   # 잘린 영역 밖으로 나가지 않게
        out.append({"n": i, "label": label, "x": round(x, 4), "y": round(y, 4), "w": round(w, 4), "h": round(h, 4)})
    await pg.screenshot(path=str(OUT / f"{name}.png"), clip=clip)
    from PIL import Image
    ih = Image.open(OUT / f"{name}.png").size[1] / 2
    if abs(ih - clip["height"]) > 2:
        raise SystemExit(f"{name}: 찍힌 높이 {ih:.0f}px가 계산한 {clip['height']:.0f}px와 달라 번호 위치가 어긋납니다 (창 높이 H를 늘리세요)")
    print("  찍음:", name, f"{int(clip['width'])}×{int(clip['height'])}", len(out), "곳")
    return out


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    steps = {}
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": W, "height": H}, device_scale_factor=2)
        await pg.route("**/*", lambda r: r.abort() if ("googleapis" in r.request.url or "jsdelivr" in r.request.url) else r.continue_())
        A = f"{BASE}/analysis?run={RUN}"

        # 1 주제 정의: 경계 질문 화면
        await pg.goto(f"{BASE}/#start", wait_until="networkidle")
        await pg.fill("#topic", "기후변화")
        await pg.click("#start-form button[type=submit]")
        await pg.wait_for_selector("#go", timeout=60000)
        await pg.evaluate("document.querySelectorAll('fieldset.q').forEach((f,i)=>{ if(i>0) f.style.display='none' })")   # 질문 1개만 보이게 (화면 크기)
        m = await shoot(pg, "step-1", "#start-result", [
            (".core", "판정 기준 초안 쓰기"), ("fieldset.q", "경계 질문 만들기"),
            ("fieldset.q .tag-code", "추천 보기 미리 고르기"), ("#go", "기준을 고정하고 분석 시작")])
        steps["1"] = [{"src": "step-1.png", "caption": "2페이지 · 주제를 넣으면 나오는 경계 질문 (질문 3개 중 1개만 보임)", "link": "/#start", "markers": m}]

        # 2 수집 계획: 실행 중 화면 (수집 계획 직후)
        await pg.goto(f"{BASE}/run?run={MOCKS['check']}", wait_until="networkidle")
        m = await shoot(pg, "step-2", ".run-grid", [
            ("#activity", "생각 → 행동 → 관찰"),
            (["#activity li:nth-child(5)", "#activity li:nth-child(6)", "#activity li:nth-child(7)"], "관찰을 보고 고쳐 최대 2회차까지 반복"),
            ("#reason", "최종 검색식 선정")])   # 번호 = 처리 순서 (D, 12/16)
        steps["2"] = [{"src": "step-2.png", "caption": "실행 중 화면 · 수집 계획이 끝난 직후", "link": None, "markers": m}]

        # 3 본수집
        await pg.goto(f"{BASE}/run?run={MOCKS['collect']}", wait_until="networkidle")
        m = await shoot(pg, "step-3", ".run-grid", [
            ("#activity li:first-child", "가디언·OpenAlex API로 기사·논문 받기"), ("#now", "기사 1,500건·논문 800건"),
            (".stage-list .st.running", "받은 글 정리")])   # 번호 = 처리 순서 (D, 12/16)
        steps["3"] = [{"src": "step-3.png", "caption": "실행 중 화면 · 본수집", "link": None, "markers": m}]

        # 4 관련성 판정: 실행 중 화면 + 지도 옆 패널의 실제 글
        await pg.goto(f"{BASE}/run?run={MOCKS['screen']}", wait_until="networkidle")
        m1 = await shoot(pg, "step-4", ".run-grid", [
            ("#activity", "LLM에게 글 보내기"), ("#now", "관련·경계·무관으로 판정"),
            (".stage-list .st.running", "통과한 글만 다음 단계로")])   # 번호 = 처리 순서 (D, 12/16)
        await pg.goto(A + "#map", wait_until="networkidle")
        if await pg.locator("#explain-x").count():
            await pg.click("#explain-x")
        G = '#map svg g[style="cursor:pointer"]'                        # 원(하위 주제) 묶음만
        for k in range(await pg.locator(G).count()):                     # '경계' 글이 보이는 하위 주제를 고른다
            await pg.locator(G).nth(k).dispatch_event("click")
            await pg.wait_for_timeout(150)
            if await pg.locator(".doclist .tag-warn").count():
                break
        m2 = await shoot(pg, "step-4-2", "#map-side", [(".doclist", "대표 글 6건과 원문 링크"), (".doclist .tag-warn", "'경계' 표시")])
        steps["4"] = [{"src": "step-4.png", "caption": "실행 중 화면 · 관련성 판정", "link": None, "markers": m1},
                      {"src": "step-4-2.png", "caption": "하위 주제 지도 · 원을 누르면 나오는 실제 글", "link": f"/analysis?run={RUN}#map", "markers": m2}]

        # 5 하위 주제 찾기: 지도
        await pg.goto(A + "#map", wait_until="networkidle")
        if await pg.locator("#explain-x").count():
            await pg.click("#explain-x")
        await pg.locator('#map svg g[style="cursor:pointer"]').nth(0).dispatch_event("click")
        m = await shoot(pg, "step-5", "#map-layout", [
            ("#map svg", "뜻이 가까운 글끼리 묶기"), ("#map-side .kw", "키워드 계산"),
            ("#map-side .side-head h3", "AI가 이름 붙이기"), ("#map-side dl", "문서 수·최근 5년 변화·출처 구성")])   # 번호 = 처리 순서 (D, 12/16)
        steps["5"] = [{"src": "step-5.png", "caption": "분석 화면 · 하위 주제 지도", "link": f"/analysis?run={RUN}#map", "markers": m}]

        # 6 흐름 계산·인사이트: 요약 + 시간에 따른 변화
        await pg.goto(A, wait_until="networkidle")
        await pg.click("[data-tab=summary]")
        m1 = await shoot(pg, "step-6", "[data-panel=summary]", [
            ("#kpis .kpi:nth-child(4)", "비중과 5년 추세 계산"), ("#insights .insight", "AI 인사이트"),
            ("#insight-notes", "읽을 때 주의할 점")], pad=4)
        await pg.click("[data-tab=trend]")
        m2 = await shoot(pg, "step-6-2", "[data-panel=trend]", [("#trend-chips", "비교할 하위 주제 고르기"), ("#trend svg", "해마다 비중")], pad=4)
        steps["6"] = [{"src": "step-6.png", "caption": "분석 화면 · 요약", "link": f"/analysis?run={RUN}#summary", "markers": m1},
                      {"src": "step-6-2.png", "caption": "분석 화면 · 시간에 따른 변화", "link": f"/analysis?run={RUN}#trend", "markers": m2}]

        # 7 안전과 통제: 실행 기록
        await pg.click("[data-tab=summary]")
        await pg.click("#run-btn")
        m = await shoot(pg, "step-7", "#run-panel", [("#run-steps", "단계마다 한 줄씩 기록"),
                                           ("#run-stats", "모아서 본 시간·비용·호출")], pad=0, max_h=760)
        steps["7"] = [{"src": "step-7.png", "caption": "분석 화면 · 실행 기록", "link": f"/analysis?run={RUN}", "markers": m}]
        await b.close()
    old = json.loads((OUT / "shots.json").read_text(encoding="utf-8")) if (OUT / "shots.json").exists() else {}
    if "0" in old.get("steps", {}):      # 00단계(정답 라벨 페이지)는 손으로 넣은 그림이라 다시 찍지 않고 그대로 둔다 (D, 12/16)
        steps = {"0": old["steps"]["0"], **steps}
    (OUT / "shots.json").write_text(json.dumps({"run": RUN, "steps": steps}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("저장:", OUT / "shots.json")


if __name__ == "__main__":
    asyncio.run(main())
