"""정답 라벨 표집과 라벨 페이지 (이슈 #7, D-026).

맥에서 실행:  python eval/labels_sample.py <판정ID>
- 출처(뉴스·논문)마다 LLM 판정(수작업 기준, D-018)으로 층을 나눠 관련 25건·무관 25건을 시드 고정으로 뽑는다.
- 층별 추출 확률(25 / 층 크기)은 정답 키 eval/labels_key.csv에만 남긴다. 정밀도·재현율 추정 때 가중치(1/확률)로 쓴다.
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

PER_STRATUM = 25
SEED = 2026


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
        for stratum in (True, False):
            pool = sorted((d for d in corpus if d["document_class"] == cls and d["relevant"] is stratum),
                          key=lambda d: d["doc_id"])
            k = min(PER_STRATUM, len(pool))
            for d in rng.sample(pool, k):
                picked.append(d)
                key.append({"doc_id": d["doc_id"], "document_class": cls, "llm_relevant": int(stratum),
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

    strata = {(k["document_class"], k["llm_relevant"]): k for k in key}
    for (cls, rel), k in strata.items():
        print(f"{cls} · LLM {'관련' if rel else '무관'} 층: {k['stratum_size']:,}건 중 {k['sampled']}건 (추출 확률 {k['prob']:.4f})")
    print(f"\n정답 키: eval/labels_key.csv\n라벨 페이지 열기:  open data/{screen_id}/label_page.html")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("사용법: python eval/labels_sample.py <판정ID>")
    main(sys.argv[1])
