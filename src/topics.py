"""토픽모델 (이슈 #8~#10): 판정된 말뭉치에서 하위 주제를 찾는다.

맥에서 실행:
  python src/topics.py embed data/dev-mitwal/corpus.jsonl     # 1단계: 문서 임베딩 계산·저장

- 말뭉치 형식: PROJECT_PLAN 4절 (2). relevant == true인 문서만 쓴다.
- 임베딩 모델: all-MiniLM-L6-v2 (D-B04). 한 번 계산해 말뭉치 옆에 저장하고 다시 쓴다.
  임베딩 = 문장의 뜻을 384개 숫자로 나타낸 좌표. 뜻이 비슷한 문서는 좌표도 가깝다(코사인 유사도).
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from tracing import ROOT, Tracer

EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
SEED = 42


def load_corpus(path):
    """말뭉치를 읽어 관련 문서만 남긴다. date는 문자열 그대로 둔다(연도만 있는 논문이 있음)."""
    rows = [json.loads(line) for line in open(path, encoding="utf-8")]
    df = pd.DataFrame(rows)
    df = df[df["relevant"] == True].drop_duplicates("doc_id").reset_index(drop=True)  # noqa: E712
    df["year"] = df["year"].astype(int)
    return df


def embed_paths(corpus_path):
    d = Path(corpus_path).resolve().parent  # 상대 경로로 받아도 저장소 기준 경로를 만들 수 있게
    name = EMBED_MODEL.split("/")[-1]
    return d / f"embeddings-{name}.npy", d / f"embeddings-{name}-ids.json"


def load_embeddings(corpus_path, df):
    """저장된 임베딩을 말뭉치 순서에 맞춰 불러온다. 문서 구성이 다르면 멈춘다."""
    npy, ids_path = embed_paths(corpus_path)
    ids = json.loads(ids_path.read_text())
    pos = {d: i for i, d in enumerate(ids)}
    missing = [d for d in df["doc_id"] if d not in pos]
    if missing:
        sys.exit(f"임베딩에 없는 문서 {len(missing)}건 → embed를 다시 실행하세요.")
    return np.load(npy)[[pos[d] for d in df["doc_id"]]]


def cmd_embed(corpus_path):
    from sentence_transformers import SentenceTransformer

    tr = Tracer("topics-embed")
    df = load_corpus(corpus_path)
    t = time.time()
    model = SentenceTransformer(EMBED_MODEL)
    # 모델이 읽는 최대 길이(토큰). 넘는 부분은 잘려서 임베딩에 반영되지 않는다.
    max_len = model.max_seq_length
    n_tok = [len(model.tokenizer(x, add_special_tokens=True)["input_ids"]) for x in df["text"]]
    cut = pd.Series(n_tok).gt(max_len).groupby(df["document_class"]).mean().round(3).to_dict()
    emb = model.encode(df["text"].tolist(), batch_size=64, show_progress_bar=True,
                       normalize_embeddings=True, convert_to_numpy=True).astype(np.float32)
    npy, ids_path = embed_paths(corpus_path)
    np.save(npy, emb)
    ids_path.write_text(json.dumps(df["doc_id"].tolist()))
    out = {"docs": len(df), "dim": int(emb.shape[1]), "max_tokens": max_len, "truncated_share": cut,
           "file": str(npy.relative_to(ROOT))}
    tr.log("임베딩", "sentence-transformers", {"corpus": corpus_path, "model": EMBED_MODEL}, out, (time.time() - t) * 1000)
    tr.save("embed", out)
    tr.summary()
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in {"embed"}:
        sys.exit(__doc__)
    {"embed": cmd_embed}[sys.argv[1]](sys.argv[2])
