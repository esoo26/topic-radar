"""분석 결과를 Markdown으로 내보내기. 화면과 같은 숫자(compare.build)를 쓴다."""
from datetime import datetime

NAMES = {"news": "언론(가디언 뉴스)", "paper": "학계(OpenAlex 논문)"}


def pct(x):
    return f"{x * 100:.1f}%"


def pp(x):
    v = round(x * 100, 1)
    return f"{v:+.1f}%p" if v else "±0.0%p"


def markdown(data, v, topic_label, source_label, fake=False):
    srcs = " + ".join(NAMES[s] for s in v["sources"])
    k = v["kpis"]
    w = v["window"]
    L = [f"# 토픽 레이더 분석: {topic_label}", ""]
    if fake:
        L += ["> 주의: 화면 개발용 가짜 데이터로 만든 보고서입니다.", ""]
    L += [f"- 출처: {srcs}",
          f"- 기간: 기본값 최근 5년 ({v['years'][0]}–{v['years'][-1]}, 연 단위)",
          f"- 결과 폴더: `{source_label}`",
          f"- 내보낸 시각: {datetime.now():%Y-%m-%d %H:%M}", "",
          "## 요약", "",
          f"- 관련 문서 {k['docs']:,}건, 하위 주제 {k['topics']}개 (어느 하위 주제에도 묶이지 않은 미분류 {pct(k['outlier_share'])})"]
    if k["biggest"]:
        L.append(f"- 가장 큰 하위 주제: {k['biggest']['name']} ({k['biggest']['n']}건, {pct(k['biggest']['share'])})")
    if k["rising"]:
        r = k["rising"]
        L.append(f"- 최근 5년 가장 뚜렷하게 늘어난 하위 주제: {r['name']} ({r['from_year']} {pct(r['from'])} → {r['to_year']} {pct(r['to'])})")
    L += ["", "## 하위 주제", "",
          "| 하위 주제 | 문서 수 | 비중 | 최근 5년 변화 |", "|---|---:|---:|:---:|"]
    for r in v["rows"]:
        c = r["change"]
        L.append(f"| {r['name']} | {r['n']} | {pct(r['share'])} | {c['label']} |")
    years = v["years"]
    L += ["", "## 연도별 비중", "", "| 하위 주제 | " + " | ".join(map(str, years)) + " |", "|---|" + "---:|" * len(years)]
    for r in v["rows"]:
        cells = v["series"][str(r["topic"])]
        L.append(f"| {r['name']} | " + " | ".join(pct(c["share"]) + ("*" if c["small"] else "") for c in cells) + " |")
    L.append("| (연도별 전체 문서 수) | " + " | ".join(str(v["year_total"][y]) for y in years) + " |")
    L += ["", "\\* 표본 작음: 그 해 전체 문서 30건 미만 또는 하위 주제 문서 5건 미만 (D-B10).",
          "최근 5년 변화: 연도별 비중의 추세 검정(코크란-아미티지, 하위 주제 여러 개라 BH 보정 q < 0.05)이 뚜렷하면 증가·감소, "
          "아니면 일정(뚜렷한 증감이 확인되지 않음)."]
    if data.get("insights"):
        L += ["", "## AI 인사이트", ""]
        for i in data["insights"]:
            hr = i.get("human_review") or {}
            L.append(f"### {(i.get('kind') + ': ') if i.get('kind') else ''}{i['text']}")
            if not i.get("verified"):
                L.append("_숫자 불일치_")
            L += [f"- {x}" for x in i.get("details", [])]
            L.append("- " + ("사람 검토 완료" if hr.get("status") == "approved" else "사람 검토 전"))
            if i.get("interpretation_reason") and i.get("interpretation") != "supported":
                L.append(f"- (해석 확인) {i['interpretation_reason']}")
            L.append("")
        if data.get("insight_notes"):
            L += ["인사이트 읽는 법:"] + [f"- {n}" for n in data["insight_notes"]]
    L += ["", "## 읽는 법과 한계", "",
          "- 비중 = 그 해 관련 문서 중 이 하위 주제를 주로 다룬 문서의 비율 (한 문서 한 하위 주제, 미분류 포함 분모).",
          "- 변화는 전체 문서 30건 이상인 해 중 처음과 마지막 해를 비교한 값이고, 95% 구간은 뉴컴 방법(윌슨 구간 결합).",
          "- 두 출처를 합친 비중은 해마다 뉴스·논문 구성이 달라 출처 구성의 영향을 받는다. 한 출처에 몰린 하위 주제는 출처별로 따로 확인한다.",
          "- 뉴스는 가디언 한 매체 기준이며, 논문은 초록이 있는 것만 포함한다.", ""]
    return "\n".join(L)
