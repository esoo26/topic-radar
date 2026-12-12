"""개발용 말뭉치 (이슈 #19): MIT-WAL 데이터셋을 판정된 말뭉치 형식으로 바꾼다.

맥에서 실행:  python src/topics_devdata.py
- 실제 말뭉치(A의 #7 결과)가 나오기 전까지 토픽모델 코드를 개발하는 데 쓴다 (D-012, D-022).
- 실제 예상 규모에 맞춰 뉴스 1,000건 + 논문 950건을 시드 고정으로 무작위 추출한다 (D-B02).
  논문은 실제 수집 기간(2022~2026)에 맞춰 2022년 이후만 쓴다. MIT-WAL 뉴스는 2025~2026년뿐이다.
- 형식: PROJECT_PLAN 4절 (2). MIT-WAL 문서는 이미 관련 문서로 골라진 것이라 relevant=true로 둔다.
- text 규칙(A와 같게): 뉴스 = 제목 + 본문 앞 150단어 (MIT-WAL에는 요약문이 없다), 논문 = 제목 + 초록.
- 원문은 data/dev-mitwal/ (Git 제외, D-008), 추출한 문서 ID와 요약은 runs/<실행ID>/ (Git 포함, 재현용).
"""
import ast
import json
import time

import pandas as pd
from huggingface_hub import hf_hub_download

from tracing import ROOT, Tracer

REPO = "MIT-WAL/ai-jobs-news-articles-abstracts"
N_NEWS, N_PAPER, SEED = 1000, 950, 42
MIN_YEAR = 2022
BODY_WORDS = 150
OUT = ROOT / "data" / "dev-mitwal"


def first_words(s, n):
    return " ".join(str(s or "").split()[:n])


def main():
    tr = Tracer("topics-devdata")

    # 1) 내려받기: 허깅페이스 캐시(~/.cache/huggingface)에 한 번만 받는다
    t = time.time()
    path = hf_hub_download(REPO, "text_db.csv", repo_type="dataset")
    df = pd.read_csv(path, dtype={"doc_id": str, "date": str})
    tr.log("개발 말뭉치", "huggingface", REPO, {"전체": len(df)}, (time.time() - t) * 1000, calls=1)

    # 2) 정리: 연도, 중복 ID 제거, 논문은 2022년 이후
    df["year"] = pd.to_numeric(df["date"].str[:4], errors="coerce")
    df = df.dropna(subset=["year", "text"]).drop_duplicates("doc_id")
    df["year"] = df["year"].astype(int)
    news = df[df["document_class"] == "news"]
    paper = df[(df["document_class"] == "paper") & (df["year"] >= MIN_YEAR)]
    print(f"  후보: 뉴스 {len(news):,}건, 논문({MIN_YEAR}~) {len(paper):,}건")

    # 3) 시드 고정 무작위 추출
    s = pd.concat([news.sample(N_NEWS, random_state=SEED), paper.sample(N_PAPER, random_state=SEED)])

    # 4) 말뭉치 형식으로 쓰기
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for r in s.itertuples():
        title = "" if pd.isna(r.title) else str(r.title).strip()
        meta = ast.literal_eval(r.metadata) if isinstance(r.metadata, str) else {}
        if r.document_class == "news":
            text = f"{title}\n{first_words(r.text, BODY_WORDS)}"
            link = {"url": meta.get("DocumentIdentifier"), "outlet": meta.get("SourceCommonName")}
        else:
            text = f"{title}\n{str(r.text).strip()}"
            link = {"doi": None, "s2_paper_id": r.doc_id}
        rows.append({"doc_id": r.doc_id, "document_class": r.document_class, "date": r.date, "year": int(r.year),
                     "title": title, "text": text, "relevant": True, "reason": "MIT-WAL 개발용(판정 없음)", **link})
    with open(OUT / "corpus.jsonl", "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    # 5) 요약: 출처×연도·반기 건수, 뉴스 매체 상위 10, 텍스트 길이 (기간 단위 제안의 근거)
    c = pd.DataFrame(rows)
    c["words"] = c["text"].str.split().str.len()
    month = pd.to_numeric(c["date"].str[5:7], errors="coerce")  # 연도만 있는 논문은 반기를 알 수 없다
    c["half"] = c["year"].astype(str) + month.map(lambda m: "" if pd.isna(m) else ("H1" if m <= 6 else "H2"))

    def count(col):
        return {f"{k[0]}-{k[1]}": int(v) for k, v in c.groupby(["document_class", col]).size().items()}

    summary = {
        "source": REPO, "seed": SEED, "n": {"news": N_NEWS, "paper": N_PAPER}, "paper_min_year": MIN_YEAR,
        "by_year": count("year"), "by_halfyear": count("half"),
        "paper_year_only": int((c["document_class"].eq("paper") & month.isna()).sum()),
        "top_outlets": {k: int(v) for k, v in c["outlet"].value_counts().head(10).items()},
        "words_median": {k: float(v) for k, v in c.groupby("document_class")["words"].median().items()},
    }
    tr.save("devdata", summary)
    tr.save("doc_ids", {"news": c.loc[c.document_class == "news", "doc_id"].tolist(),
                        "paper": c.loc[c.document_class == "paper", "doc_id"].tolist()})
    tr.summary()
    print(f"  저장: {OUT / 'corpus.jsonl'} ({len(rows):,}건), 기록: runs/{tr.run_id}/")
    print(json.dumps({k: summary[k] for k in ["by_year", "paper_year_only", "words_median"]}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
