"""정답 라벨 표집과 라벨 페이지 (이슈 #7, D-026).

맥에서 실행:  python eval/labels_sample.py <판정ID>
- 출처(뉴스·논문)마다 LLM 판정(수작업 기준, D-018)으로 층을 나눠 관련 25건·무관 25건을 시드 고정으로 뽑는다.
  뉴스 무관 층은 AI 태그 기사 15건 + 본문 검색에만 걸린 기사 10건으로 나눈다(D-A04).
- 층별 추출 확률(뽑은 수 / 층 크기)은 정답 키 eval/labels_key.csv에만 남긴다. 정밀도·재현율 추정 때 가중치(1/확률)로 쓴다.
- 라벨 페이지(data/<판정ID>/label_page.html)에는 LLM 판정을 넣지 않는다(기준점 효과 방지, D-016).
  출처 안에서 순서를 섞어 층이 드러나지 않게 한다. 원문 텍스트가 들어 있으므로 Git 제외 폴더(data/)에 둔다.
- 보여 주는 정보는 LLM 판정 입력과 같다(D-A01): 뉴스 제목+요약문, 논문 제목+초록. 애매하면 원문 링크를 열고, 열었는지 기록된다.
- 페이지에서 내려받은 labels_user.csv를 eval/로 옮기면 된다(문서 ID와 라벨만 있어 Git에 올려도 됨).
"""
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
# (층 이름, LLM 판정, 추가 조건, 뽑을 수). 뉴스 무관 층은 검색 경로로 한 번 더 나눈다(D-A04):
# 놓친 관련 기사는 AI 태그 기사에 몰려 있을 가능성이 커서 그쪽을 더 많이 본다. 추정은 층별 가중치로 되돌린다.
STRATA = {
    "news": [("relevant", True, ANY, 25),
             ("irrelevant_tag", False, TAG, 15),
             ("irrelevant_fullonly", False, lambda r: not TAG(r), 10)],
    "paper": [("relevant", True, ANY, 25),
              ("irrelevant", False, ANY, 25)],
}


def main(screen_id):
    corpus = [json.loads(l) for l in open(ROOT / "data" / screen_id / "corpus.jsonl", encoding="utf-8")]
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
        for name, rel, cond, n in STRATA[cls]:
            pool = sorted((d for d in corpus if d["document_class"] == cls and d["relevant"] is rel
                           and cond(raw[d["doc_id"]])), key=lambda d: d["doc_id"])
            k = min(n, len(pool))
            for d in rng.sample(pool, k):
                picked.append(d)
                key.append({"doc_id": d["doc_id"], "document_class": cls, "stratum": name, "llm_relevant": int(rel),
                            "stratum_size": len(pool), "sampled": k, "prob": round(k / len(pool), 6)})
        rng.shuffle(picked)                       # 출처 안에서 층이 섞이게
        for d in picked:
            r = raw[d["doc_id"]]
            news = cls == "news"
            link = r["url"] if news else (r.get("doi") or f"https://openalex.org/{r['doc_id']}")
            page.append({"doc_id": d["doc_id"], "cls": cls, "date": str(r["date"]), "title": r["title"],
                         "text": r["trail"] if news else r["abstract"], "link": link,
                         "venue": r.get("section") if news else r.get("venue")})

    with open(ROOT / "eval" / "labels_key.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(key[0]))
        w.writeheader()
        w.writerows(key)
    meta = {"screen_id": screen_id, "seed": SEED, "n": len(page)}
    html = (Path(__file__).with_name("labels_page_template.html").read_text(encoding="utf-8")
            .replace("__DOCS__", json.dumps(page, ensure_ascii=False).replace("</", "<\\/"))
            .replace("__META__", json.dumps(meta))
            .replace("__DEFINITION__", json.dumps(AI_LABOUR_DEFINITION).replace("</", "<\\/")))
    out = ROOT / "data" / screen_id / "label_page.html"
    out.write_text(html, encoding="utf-8")

    strata = {(k["document_class"], k["stratum"]): k for k in key}
    for (cls, name), k in strata.items():
        print(f"{cls} · {name}: {k['stratum_size']:,}건 중 {k['sampled']}건 (추출 확률 {k['prob']:.4f})")
    print(f"\n정답 키: eval/labels_key.csv\n라벨 페이지 열기:  open data/{screen_id}/label_page.html")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("사용법: python eval/labels_sample.py <판정ID>")
    main(sys.argv[1])
