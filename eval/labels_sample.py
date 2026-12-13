"""정답 라벨 표집과 라벨 페이지 (이슈 #7, D-026).

맥에서 실행:  python eval/labels_sample.py <판정ID>                 (1차: 100건, D-026·D-A04)
             python eval/labels_sample.py <판정ID> --round v3      (3판 평가: 새 30건, 앞 표본 제외, D-A06)
- 출처(뉴스·논문)마다 LLM 판정(수작업 기준, D-018)으로 층을 나눠 관련 25건·무관 25건을 시드 고정으로 뽑는다.
  뉴스 무관 층은 AI 태그 기사 15건 + 본문 검색에만 걸린 기사 10건으로 나눈다(D-A04).
- 층별 추출 확률(뽑은 수 / 층 크기)은 정답 키 eval/labels_key.csv에만 남긴다. 정밀도·재현율 추정 때 가중치(1/확률)로 쓴다.
- 라벨 페이지(data/<판정ID>/label_page.html)에는 LLM 판정을 넣지 않는다(기준점 효과 방지, D-016).
  출처 안에서 순서를 섞어 층이 드러나지 않게 한다. 원문 텍스트가 들어 있으므로 Git 제외 폴더(data/)에 둔다.
- 보여 주는 정보는 LLM 판정 입력과 같다(D-A01): 뉴스 제목+요약문, 논문 제목+초록. 애매하면 원문 링크를 열고, 열었는지 기록된다.
- 페이지에서 내려받은 labels_user.csv를 eval/로 옮기면 된다(문서 ID와 라벨만 있어 Git에 올려도 됨).
"""
import argparse
import csv
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from relevance import AI_LABOUR_DEFINITION  # noqa: E402
from tracing import ROOT  # noqa: E402

SEED = 2026
ANY = lambda r: True                                       # noqa: E731
TAG = lambda r: "news_tag" in r.get("matched_by", [])      # noqa: E731  AI 태그 검색에도 걸린 기사
REL = lambda c: c["relevant"]                              # noqa: E731  말뭉치 포함 여부
JUD = lambda lab: (lambda c: c.get("judgment") == lab)     # noqa: E731  3단계 판정
# 판(round)별 표집 설계: (층 이름, 말뭉치 조건, 수집 원문 조건, 뽑을 수). llm_relevant = 말뭉치 포함 여부.
DESIGNS = {
    # 1차(D-026, D-A04): 1판 판정. 뉴스 무관 층은 검색 경로로 하위 층화.
    "v1": {"news": [("relevant", REL, ANY, 25),
                    ("irrelevant_tag", lambda c: not c["relevant"], TAG, 15),
                    ("irrelevant_fullonly", lambda c: not c["relevant"], lambda r: not TAG(r), 10)],
           "paper": [("relevant", REL, ANY, 25),
                     ("irrelevant", lambda c: not c["relevant"], ANY, 25)]},
    # 3판 평가(D-A06): 3단계 판정으로 층화, 앞 표본 제외. 바꾼 핵심(경계·뉴스 재현율)에 뉴스 20건.
    "v3": {"news": [("relevant", JUD("relevant"), ANY, 5),
                    ("borderline", JUD("borderline"), ANY, 5),
                    ("irrelevant_tag", JUD("irrelevant"), TAG, 6),
                    ("irrelevant_fullonly", JUD("irrelevant"), lambda r: not TAG(r), 4)],
           "paper": [("relevant", JUD("relevant"), ANY, 4),
                     ("borderline", JUD("borderline"), ANY, 3),
                     ("irrelevant", JUD("irrelevant"), ANY, 3)]},
}


def main(screen_id, rnd):
    sfx = "" if rnd == "v1" else f"_{rnd}"
    corpus = [json.loads(l) for l in open(ROOT / "data" / screen_id / "corpus.jsonl", encoding="utf-8")]
    if rnd != "v1":   # 앞 판의 표본은 빼고 뽑는다(같은 라벨로 고친 기준을 평가하면 과대평가)
        used = {r["doc_id"] for f in (ROOT / "eval").glob("labels_key*.csv") for r in csv.DictReader(open(f, encoding="utf-8"))}
        corpus = [d for d in corpus if d["doc_id"] not in used]
        print(f"앞 표본 {len(used)}건 제외")
    collect_id = json.loads((ROOT / "runs" / screen_id / "screen_summary.json").read_text())["collect_id"]
    raw = {}
    for name in ("news.jsonl", "papers.jsonl"):
        for l in open(ROOT / "data" / collect_id / name, encoding="utf-8"):
            d = json.loads(l)
            raw[d["doc_id"]] = d

    rng = random.Random(SEED)
    key, page = [], []
    for cls in ("news", "paper"):
        picked = []
        for name, ccond, rcond, n in DESIGNS[rnd][cls]:
            pool = sorted((d for d in corpus if d["document_class"] == cls and ccond(d) and rcond(raw[d["doc_id"]])),
                          key=lambda d: d["doc_id"])
            k = min(n, len(pool))
            for d in rng.sample(pool, k):
                picked.append(d)
                key.append({"doc_id": d["doc_id"], "document_class": cls, "stratum": name, "llm_relevant": int(d["relevant"]),
                            "stratum_size": len(pool), "sampled": k, "prob": round(k / len(pool), 6)})
        rng.shuffle(picked)                       # 출처 안에서 층이 섞이게
        for d in picked:
            r = raw[d["doc_id"]]
            news = cls == "news"
            link = r["url"] if news else (r.get("doi") or f"https://openalex.org/{r['doc_id']}")
            page.append({"doc_id": d["doc_id"], "cls": cls, "date": str(r["date"]), "title": r["title"],
                         "text": r["trail"] if news else r["abstract"], "link": link,
                         "venue": r.get("section") if news else r.get("venue")})

    with open(ROOT / "eval" / f"labels_key{sfx}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(key[0]))
        w.writeheader()
        w.writerows(key)
    meta = {"screen_id": screen_id, "round": rnd, "seed": SEED, "n": len(page), "out_name": f"labels_user{sfx}.csv"}
    html = (Path(__file__).with_name("labels_page_template.html").read_text(encoding="utf-8")
            .replace("__DOCS__", json.dumps(page, ensure_ascii=False).replace("</", "<\\/"))
            .replace("__META__", json.dumps(meta))
            .replace("__DEFINITION__", json.dumps(AI_LABOUR_DEFINITION).replace("</", "<\\/")))
    out = ROOT / "data" / screen_id / f"label_page{sfx}.html"
    out.write_text(html, encoding="utf-8")

    strata = {(k["document_class"], k["stratum"]): k for k in key}
    for (cls, name), k in strata.items():
        print(f"{cls} · {name}: {k['stratum_size']:,}건 중 {k['sampled']}건 (추출 확률 {k['prob']:.4f})")
    print(f"\n정답 키: eval/labels_key{sfx}.csv (라벨을 다 매기기 전에는 열지 않기)\n라벨 페이지 열기:  open data/{screen_id}/label_page{sfx}.html")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("screen_id")
    ap.add_argument("--round", default="v1", choices=list(DESIGNS))
    a = ap.parse_args()
    main(a.screen_id, a.round)
