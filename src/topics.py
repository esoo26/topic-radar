"""토픽모델 (이슈 #8~#10): 판정된 말뭉치에서 하위 주제를 찾는다.

맥에서 실행 (한 번에):
  python src/topics.py run data/<판정ID>/corpus.jsonl "AI와 노동"
  → 임베딩(없거나 문서가 바뀌었을 때만) → 토픽 찾기 → 이름(#9) → 기간 비교(#10) → 인사이트(#11),
    결과는 runs/<실행ID>-topics/
단계별로:
  python src/topics.py embed data/<판정ID>/corpus.jsonl       # 1단계: 문서 임베딩 계산·저장
  python src/topics.py fit data/<판정ID>/corpus.jsonl         # 2단계: 토픽 찾기

- 말뭉치 형식: PROJECT_PLAN 4절 (2). relevant == true인 문서만 쓴다.
- 임베딩 모델: all-MiniLM-L6-v2 (D-B04). 한 번 계산해 말뭉치 옆에 저장하고 다시 쓴다.
  임베딩 = 문장의 뜻을 384개 숫자로 나타낸 좌표. 뜻이 비슷한 문서는 좌표도 가깝다(코사인 유사도).
"""
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from tracing import ROOT, Tracer

EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
SEED = 42
# 군집 설정 (개발 데이터로 정한 임시값, 실제 말뭉치에서 다시 확인)
UMAP_PARAMS = dict(n_neighbors=15, n_components=5, min_dist=0.0, metric="cosine")
# 최소 군집 크기는 문서 수에 비례 (D-B08): 전체의 1.5%, 최소 15. 2,000건이면 약 30 → 토픽 약 14개.
# 어떤 주제를 넣든 '토픽 하나가 차지하는 몫의 하한'이 같아지게 한다.
MIN_CLUSTER_SHARE, MIN_CLUSTER_FLOOR, MIN_SAMPLES = 0.015, 15, 5
# 한 덩어리로 뭉친 결과 고치기 (D-B21): 가장 큰 하위 주제가 전체 문서의 40%를 넘으면,
# 민감도 후보(최소 묶음 크기를 0.8~1.5배로 바꾼 것) 중 가장 큰 묶음이 40% 이하이고 미분류가 35% 이하이며
# 하위 주제가 2개 이상인 설정을 고른다. 여럿이면 원래 크기에 가장 가까운 것, 같으면 미분류가 적은 것.
MAX_LARGEST_SHARE, MAX_OUTLIER_SHARE = 0.40, 0.35
CANDIDATE_FACTORS = [0.8, 0.9, 1.0, 1.1, 1.2, 1.35, 1.5]


def min_cluster_size(n_docs):
    return max(MIN_CLUSTER_FLOOR, round(n_docs * MIN_CLUSTER_SHARE))


# ---------------- 문서가 너무 적을 때 (#27, D-B20) ----------------
MIN_TOPICS = 2   # 하위 주제가 2개 미만이면 비교·흐름·인사이트가 성립하지 않는다


class TooFewTopics(RuntimeError):
    """관련 문서가 너무 적어 하위 주제를 나눌 수 없을 때. 메시지는 화면에 그대로 보여 줄 수 있는 문장이다.
    파이프라인(C)은 이 예외를 따로 잡아 '문서 부족'으로 구분할 수 있다. info = 숫자 기록(dict)."""

    def __init__(self, df, n_topics=None, detail=""):
        n = len(df)
        n_news = int((df["document_class"] == "news").sum())
        n_paper = n - n_news
        need = MIN_TOPICS * min_cluster_size(n)
        if n_topics is None and not detail:      # 묶기 전에 멈춤
            why = f"하위 주제 하나에 최소 {min_cluster_size(n)}건이 필요해 {MIN_TOPICS}개로 나누려면 {need}건 이상이 있어야 합니다"
        elif n_topics is None:                   # 묶는 중 단어 세기 오류(묶음 0~1개)
            why = f"뜻이 비슷한 글끼리 묶어 보니 하위 주제가 {MIN_TOPICS}개 미만으로 나왔습니다"
        else:                                    # 묶은 뒤 점검
            why = f"뜻이 비슷한 글끼리 묶어 보니 하위 주제가 {n_topics}개만 나왔습니다"
        self.info = {"n_docs": n, "n_news": n_news, "n_paper": n_paper, "n_topics": n_topics,
                     "min_cluster_size": min_cluster_size(n), "needed_docs": need, "detail": detail}
        super().__init__(f"관련 문서가 {n}건(뉴스 {n_news}, 논문 {n_paper})뿐이라 하위 주제를 나누기 어렵습니다. "
                         f"{why}. 더 넓은 주제로 다시 시도해 주세요.")


def check_enough_docs(df):
    """묶기 전 점검: 최소 묶음 크기 × 2보다 문서가 적으면 임베딩·묶기 전에 멈춘다."""
    if len(df) < MIN_TOPICS * min_cluster_size(len(df)):
        raise TooFewTopics(df)


def record_insufficient(tracer, err):
    """멈춘 이유를 실행 기록에 남긴다 (runs/<실행ID>/insufficient.json, trace.jsonl)."""
    tracer.log("토픽모델", "guard", err.info, {"멈춤": "문서 부족", "안내": str(err)}, 0)
    tracer.save("insufficient", {"message": str(err), **err.info})
    tracer.summary()
N_REP = 6   # 토픽 이름 짓기(#9)와 화면에 쓸 대표 문서 수. 출처 구성에 비례해 나눈다 (D-B09)
N_KEYWORDS = 10
# 경계 위주 토픽 (#22): 토픽 문서 중 판정이 '경계'인 비율이 이 값 이상이면 표시. 임시값, 실제 분포를 보고 확정.
BORDERLINE_HEAVY = 0.7
# 키워드에서만 빼는 장르 단어 (군집에는 영향 없음: 군집은 임베딩으로 한다)
GENRE_STOP = ["said", "says", "say", "told", "mr", "ms", "study", "paper", "research", "findings", "results",
              "proposed", "approach", "article", "using", "based"]


def load_corpus(path):
    """말뭉치를 읽어 관련 문서만 남긴다. date는 문자열 그대로 둔다(연도만 있는 논문이 있음)."""
    rows = [json.loads(line) for line in open(path, encoding="utf-8")]
    df = pd.DataFrame(rows)
    df = df[df["relevant"] == True].drop_duplicates("doc_id").reset_index(drop=True)  # noqa: E712
    df["year"] = df["year"].astype(int)
    return df


def resolve_run(arg):
    """토픽 실행 폴더를 찾는다. 'latest'면 가장 최근의 runs/*-topics 폴더."""
    if arg == "latest":
        runs = sorted(p for p in (ROOT / "runs").glob("*-topics") if (p / "topics.json").exists())
        if not runs:
            sys.exit("runs/ 안에 토픽 실행이 없어요. 먼저 fit을 실행하세요.")
        return runs[-1]
    p = Path(arg)
    p = p if p.is_absolute() else (ROOT / p).resolve()
    if not (p / "topics.json").exists():
        sys.exit(f"{p} 에 topics.json이 없어요. 실행 ID를 확인하거나 latest를 쓰세요.")
    return p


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


def center_by_source(emb, doc_class):
    """출처별 평균 빼기 (D-B06): 뉴스는 뉴스 평균을, 논문은 논문 평균을 빼고 다시 길이 1로 만든다.
    문체 차이로 같은 내용이 출처별로 갈라지는 것을 막는다(출처 고정효과 제거)."""
    out = emb.copy()
    for k in np.unique(doc_class):
        out[doc_class == k] -= emb[doc_class == k].mean(axis=0)
    return out / np.linalg.norm(out, axis=1, keepdims=True)


def build_model(n_docs, size=None, method="eom", reduced=False):
    """size: 최소 묶음 크기(없으면 규칙대로), reduced=True면 이미 줄인 UMAP 좌표를 받아 UMAP을 건너뛴다(D-B21 다시 묶기)."""
    import hdbscan
    import umap
    from bertopic import BERTopic
    from bertopic.dimensionality import BaseDimensionalityReduction
    from bertopic.vectorizers import ClassTfidfTransformer
    from sklearn.feature_extraction.text import CountVectorizer, ENGLISH_STOP_WORDS

    return BERTopic(
        embedding_model=None,  # 임베딩은 미리 계산한 것을 넣는다
        umap_model=(BaseDimensionalityReduction() if reduced
                    else umap.UMAP(**UMAP_PARAMS, random_state=SEED)),   # 384차원 → 5차원으로 줄이기
        hdbscan_model=hdbscan.HDBSCAN(min_cluster_size=size or min_cluster_size(n_docs), min_samples=MIN_SAMPLES,
                                      cluster_selection_method=method,
                                      prediction_data=True),           # 빽빽한 곳 찾기, 나머지는 -1(미분류)
        vectorizer_model=CountVectorizer(stop_words=list(ENGLISH_STOP_WORDS) + GENRE_STOP,
                                         ngram_range=(1, 2), min_df=2),  # 단어·두 단어 묶음 세기
        ctfidf_model=ClassTfidfTransformer(reduce_frequent_words=True),  # 토픽마다 두드러진 단어
        top_n_words=N_KEYWORDS, calculate_probabilities=False)


def allocate(counts, n):
    """n건을 출처별 문서 수에 비례해 나눈다. 토픽의 10% 이상인 출처는 최소 1건."""
    total = sum(counts.values())
    alloc = {k: round(n * c / total) for k, c in counts.items()}
    for k, c in counts.items():
        if c / total >= 0.1 and alloc[k] == 0:
            alloc[k] = 1
    while sum(alloc.values()) > n:
        alloc[max(alloc, key=alloc.get)] -= 1
    while sum(alloc.values()) < n and any(alloc[k] < counts[k] for k in counts):
        k = max((k for k in counts if alloc[k] < counts[k]), key=lambda k: counts[k] - alloc[k])
        alloc[k] += 1
    return {k: min(a, counts[k]) for k, a in alloc.items()}


def representatives(emb, topics, doc_class, doc_ids):
    """토픽 중심(평균 임베딩)에 가장 가까운 문서를 출처 구성에 비례해 N_REP건 고른다 (D-B09).
    출처별로 똑같이 뽑으면 소수 출처의 문서가 이름에 과하게 반영된다."""
    reps = {}
    for t in sorted(set(topics) - {-1}):
        idx = np.where(topics == t)[0]
        sim = emb[idx] @ emb[idx].mean(axis=0)
        counts = {k: int((doc_class[idx] == k).sum()) for k in np.unique(doc_class[idx])}
        chosen = []
        for k, a in allocate(counts, N_REP).items():
            mask = doc_class[idx] == k
            chosen += [doc_ids[i] for i in idx[mask][np.argsort(-sim[mask])[:a]]]
        reps[int(t)] = chosen
    return reps


def topic_coords(emb, topics):
    """하위 주제 지도용 2차원 좌표: 토픽 중심(평균 임베딩)들을 주성분 분석(PCA)으로 2차원에 펼친다.
    토픽이 수십 개라 UMAP보다 PCA가 안정적이고 매번 같은 결과가 나온다. 가까운 점 = 뜻이 비슷한 토픽."""
    ids = sorted(set(topics) - {-1})
    c = np.array([emb[topics == t].mean(axis=0) for t in ids])
    c = c - c.mean(axis=0)
    u, s, _ = np.linalg.svd(c, full_matrices=False)
    xy = u[:, :2] * s[:2]
    xy = xy * np.sign(xy[np.abs(xy).argmax(axis=0), [0, 1]])   # 축 방향 고정(부호가 실행마다 뒤집히지 않게)
    return pd.DataFrame({"topic": ids, "x": xy[:, 0].round(4), "y": xy[:, 1].round(4)})


def diagnostics(topics, doc_class):
    """이상치 비율(전체·출처별, D-B03)과 한 출처로 쏠린 토픽 비율(장르 분리 점검, D-B06)."""
    d = pd.DataFrame({"topic": topics, "cls": doc_class})
    out = {"n_topics": int(d.loc[d.topic >= 0, "topic"].nunique()),
           "outlier_share": round(float((d.topic == -1).mean()), 3),
           "outlier_share_by_source": d.assign(o=d.topic == -1).groupby("cls")["o"].mean().round(3).to_dict()}
    comp = d[d.topic >= 0].groupby("topic")["cls"].apply(lambda x: (x == "news").mean()).astype(float)
    # 묶음이 하나도 없으면(작은 말뭉치의 민감도 점검 등) 비율을 계산하지 않는다 (#27)
    out["single_source_topic_share"] = round(float(((comp >= 0.9) | (comp <= 0.1)).mean()), 3) if len(comp) else None
    out["news_share_by_topic"] = comp.round(3).to_dict()
    return out


def borderline_diag(topics, doc_class, judgment):
    """토픽별 '경계' 판정 비율 (#22, PM 8절 포함 문서 오염).
    expected = 그 토픽의 출처 구성으로 기대되는 경계 비율(출처별 전체 경계 비율의 가중 평균).
    관측이 기대보다 높으면 그 토픽에 애매한 문서가 몰렸다는 뜻."""
    d = pd.DataFrame({"topic": topics, "cls": doc_class, "b": judgment == "borderline"})
    rate = d.groupby("cls")["b"].mean()
    out = {}
    for t, g in d.groupby("topic"):
        exp = float(g["cls"].map(rate).mean())
        share = float(g["b"].mean())
        out[int(t)] = {"borderline_share": round(share, 3), "expected": round(exp, 3),
                       "heavy": bool(share >= BORDERLINE_HEAVY)}
    return out


def cluster_stats(z, doc_class, size, method="eom"):
    """UMAP 좌표에서 최소 묶음 크기 size로 묶어 본 결과(토픽 수, 미분류, 가장 큰 묶음 비율)."""
    import hdbscan

    lab = hdbscan.HDBSCAN(min_cluster_size=size, min_samples=MIN_SAMPLES, cluster_selection_method=method).fit_predict(z)
    d = diagnostics(lab, doc_class)
    largest = int(pd.Series(lab[lab >= 0]).value_counts().max()) if (lab >= 0).any() else 0
    return {"min_cluster_size": size, "method": method, "n_topics": d["n_topics"], "outlier_share": d["outlier_share"],
            "outlier_share_by_source": d["outlier_share_by_source"], "largest": largest,
            "largest_share": round(largest / len(lab), 3)}


def sensitivity(z, doc_class, n_docs):
    """최소 군집 크기를 고른 값의 0.8~1.2배로 바꿔 결과가 얼마나 흔들리는지 기록한다 (D-B08 보충).
    UMAP 좌표를 다시 쓰므로 몇 초면 된다. 토픽 수가 크게 바뀌면 고른 값이 경계에 있다는 뜻."""
    base = min_cluster_size(n_docs)
    return [cluster_stats(z, doc_class, size)
            for size in sorted({max(MIN_CLUSTER_FLOOR, round(base * f)) for f in [0.8, 0.9, 1.0, 1.1, 1.2]})]


def choose_clustering(z, doc_class, n_docs, first):
    """D-B21: 가장 큰 묶음이 40%를 넘으면 후보 중 기준을 만족하는 설정을 고른다. (선택, 기록)을 돌려준다.
    first = 처음 결과의 cluster_stats. 고를 것이 없으면 선택은 None."""
    base = first["min_cluster_size"]
    sizes = sorted({max(MIN_CLUSTER_FLOOR, round(base * f)) for f in CANDIDATE_FACTORS})
    cands = [cluster_stats(z, doc_class, s) for s in sizes if s != base]
    ok = lambda c: (c["n_topics"] >= MIN_TOPICS and c["largest_share"] <= MAX_LARGEST_SHARE
                    and c["outlier_share"] <= MAX_OUTLIER_SHARE)
    good = [c for c in cands if ok(c)]
    if not good:   # 크기만 바꿔서 안 되면 더 잘게 나누는 방식(leaf)도 본다
        leaf = [cluster_stats(z, doc_class, s, "leaf") for s in sizes]
        cands += leaf
        good = [c for c in leaf if ok(c)]
    pick = min(good, key=lambda c: (abs(c["min_cluster_size"] - base), c["outlier_share"])) if good else None
    rule = (f"가장 큰 하위 주제가 전체 문서의 {MAX_LARGEST_SHARE:.0%}를 넘으면, 후보 중 가장 큰 묶음 {MAX_LARGEST_SHARE:.0%} 이하·"
            f"미분류 {MAX_OUTLIER_SHARE:.0%} 이하·하위 주제 {MIN_TOPICS}개 이상인 설정에서 원래 크기에 가장 가까운 것")
    if pick:
        reason = (f"최소 묶음 {base}에서 가장 큰 하위 주제가 문서의 {first['largest_share']:.0%}({first['largest']}건)로 "
                  f"한 덩어리로 뭉쳤다. 기준을 만족하는 후보 중 원래 크기에 가장 가까운 최소 묶음 {pick['min_cluster_size']}"
                  f"({pick['method']})로 다시 묶었다: 하위 주제 {pick['n_topics']}개, 가장 큰 묶음 {pick['largest_share']:.0%}, "
                  f"미분류 {pick['outlier_share']:.0%}.")
    else:
        reason = (f"최소 묶음 {base}에서 가장 큰 하위 주제가 문서의 {first['largest_share']:.0%}로 뭉쳤지만 기준을 만족하는 "
                  f"후보가 없어 처음 결과를 그대로 둔다. 결과 해석에 주의.")
    return pick, {"rule": rule, "triggered": True, "initial": first, "candidates": cands, "chosen": pick, "reason": reason}


def cmd_fit(corpus_path):
    tr = Tracer("topics")
    df = load_corpus(corpus_path)
    emb = load_embeddings(corpus_path, df)
    cls, ids = df["document_class"].to_numpy(), df["doc_id"].tolist()
    x = center_by_source(emb, cls)

    t = time.time()
    try:
        check_enough_docs(df)
        model = build_model(len(df))
        try:
            topics, _ = model.fit_transform(df["text"].tolist(), embeddings=x)
        except ValueError as e:      # 묶음이 0~1개면 c-TF-IDF 단어 세기에서 sklearn 오류(min_df/max_df, 빈 어휘)가 난다
            if any(k in str(e) for k in ("min_df", "max_df", "empty vocabulary")):
                raise TooFewTopics(df, n_topics=None, detail=str(e)) from e
            raise
        topics = np.asarray(topics)
        z = model.umap_model.embedding_                    # 줄인 좌표(민감도·다시 묶기에 다시 씀)
        size_used, method_used = min_cluster_size(len(df)), "eom"
        first = cluster_stats(z, cls, size_used)
        first.update({"n_topics": len(set(topics) - {-1}), "outlier_share": round(float((topics == -1).mean()), 3),
                      "largest": int(pd.Series(topics[topics >= 0]).value_counts().max()) if (topics >= 0).any() else 0})
        first["largest_share"] = round(first["largest"] / len(topics), 3)
        choice = {"rule": "가장 큰 하위 주제 40% 이하 점검", "triggered": False, "initial": first}
        if first["largest_share"] > MAX_LARGEST_SHARE:     # D-B21: 한 덩어리로 뭉침 → 후보 중에서 다시 고르기
            pick, choice = choose_clustering(z, cls, len(df), first)
            tr.log("토픽모델", "guard", {"최소 묶음": size_used, "가장 큰 묶음": first["largest_share"]},
                   {"다시 묶기": bool(pick), "이유": choice["reason"]}, 0)
            if pick:
                size_used, method_used = pick["min_cluster_size"], pick["method"]
                model = build_model(len(df), size=size_used, method=method_used, reduced=True)
                topics, _ = model.fit_transform(df["text"].tolist(), embeddings=z)
                topics = np.asarray(topics)
        n_found = len(set(topics) - {-1})
        if n_found < MIN_TOPICS:
            raise TooFewTopics(df, n_topics=n_found)
    except TooFewTopics as e:
        record_insufficient(tr, e)
        raise
    diag = diagnostics(topics, cls)
    judg = df["judgment"].to_numpy() if "judgment" in df else np.full(len(df), "relevant")
    diag["borderline"] = borderline_diag(topics, cls, judg)
    tr.log("토픽모델", "bertopic", {"corpus": corpus_path, "docs": len(df)},
           {k: diag[k] for k in ["n_topics", "outlier_share", "outlier_share_by_source", "single_source_topic_share"]},
           (time.time() - t) * 1000)

    # topics.json (이름은 #9에서 채운다)
    reps = representatives(x, topics, cls, ids)
    sizes = pd.Series(topics).value_counts()
    # parent: 상위 토픽은 None, 세부 토픽은 상위 번호 (D-030). 세부 토픽은 확장 과제라 지금은 상위만.
    bd = diag["borderline"]
    topic_list = [{"topic": -1, "name": "미분류", "keywords": [], "size": int(sizes.get(-1, 0)),
                   "representative_doc_ids": [], "name_verified": False, "parent": None,
                   "borderline_share": bd.get(-1, {}).get("borderline_share"), "borderline_heavy": False}]
    for tid in sorted(reps):
        topic_list.append({"topic": tid, "name": "", "keywords": [w for w, _ in model.get_topic(tid)],
                           "size": int(sizes[tid]), "representative_doc_ids": reps[tid], "name_verified": False,
                           "parent": None,  # 세부 토픽은 하지 않음(D-033)
                           # 추가 칸(하위 호환): 경계 판정 비율과 경계 위주 표시 (#22)
                           "borderline_share": bd[tid]["borderline_share"], "borderline_heavy": bd[tid]["heavy"]})
    tr.save("topics", topic_list)

    # doc_topics.csv: 기간 = 연도 (D-B05), prob = 배정된 토픽의 소속 강도 (D-B01)
    prob = np.asarray(model.probabilities_) if model.probabilities_ is not None else np.full(len(df), np.nan)
    pd.DataFrame({"doc_id": ids, "document_class": cls, "year": df["year"], "period": df["year"],
                  "topic": topics, "prob": np.round(prob, 4), "subtopic": ""}).to_csv(tr.dir / "doc_topics.csv", index=False)

    topic_coords(x, topics).to_csv(tr.dir / "coords.csv", index=False)

    tr.save("params", {"corpus": corpus_path, "embed_model": EMBED_MODEL, "center_by_source": True, "seed": SEED,
                       "umap": UMAP_PARAMS, "hdbscan": {"min_cluster_size": size_used, "method": method_used, "rule_size": min_cluster_size(len(df)),
                                   "share": MIN_CLUSTER_SHARE, "floor": MIN_CLUSTER_FLOOR, "min_samples": MIN_SAMPLES,
                                   "chosen_by": "D-B21 다시 묶기" if size_used != min_cluster_size(len(df)) or method_used != "eom" else "규칙"},
                       "genre_stop_words": GENRE_STOP, "borderline_heavy": BORDERLINE_HEAVY})
    diag["sensitivity"] = sensitivity(z, cls, len(df))
    diag["cluster_choice"] = choice
    tr.save("diagnostics", diag)
    tr.summary()
    print(f"  토픽 {diag['n_topics']}개, 미분류 {diag['outlier_share']:.1%} (출처별 {diag['outlier_share_by_source']}), "
          f"한 출처 쏠림 토픽 {diag['single_source_topic_share'] or 0:.0%}")
    if choice["triggered"]:
        print(f"  다시 묶기(D-B21): {choice['reason']}")
    print("  민감도(최소 군집 크기 → 토픽 수, 미분류): " + " / ".join(
        f"{r['min_cluster_size']}→{r['n_topics']}개 {r['outlier_share']:.0%}" for r in diag["sensitivity"]))
    print(f"  기록: runs/{tr.run_id}/")
    for tp in topic_list[1:]:
        b = bd[tp["topic"]]
        mark = "  ← 경계 위주" if b["heavy"] else ""
        print(f"  {tp['topic']:>3} ({tp['size']:>3}건, 뉴스 {diag['news_share_by_topic'][tp['topic']]:.0%}, "
              f"경계 {b['borderline_share']:.0%}/기대 {b['expected']:.0%}) {', '.join(tp['keywords'][:6])}{mark}")
    return tr.dir


def embeddings_ready(corpus_path):
    """임베딩 파일이 있고 지금 말뭉치의 문서를 모두 담고 있으면 True."""
    npy, ids_path = embed_paths(corpus_path)
    if not (npy.exists() and ids_path.exists()):
        return False
    have = set(json.loads(ids_path.read_text()))
    return set(load_corpus(corpus_path)["doc_id"]) <= have


def cmd_run(corpus_path, subject):
    """한 번에: 임베딩(필요할 때만) → 토픽 찾기 → 이름 → 기간 비교 → 인사이트."""
    import insight
    import topics_name
    import topics_shares

    check_enough_docs(load_corpus(corpus_path))      # 임베딩(30초)도 하기 전에 멈춘다 (#27)
    if embeddings_ready(corpus_path):
        print("  [임베딩] 저장된 임베딩을 다시 씀")
    else:
        cmd_embed(corpus_path)
    run_dir = cmd_fit(corpus_path)
    topics_name.main(str(run_dir), subject)
    topics_shares.main(str(run_dir))
    insight.main(str(run_dir), subject)


COMMANDS = {"embed": cmd_embed, "fit": cmd_fit}

if __name__ == "__main__":
    try:
        if len(sys.argv) >= 4 and sys.argv[1] == "run":
            cmd_run(sys.argv[2], sys.argv[3])
        elif len(sys.argv) >= 3 and sys.argv[1] in COMMANDS:
            COMMANDS[sys.argv[1]](sys.argv[2])
        else:
            sys.exit(__doc__)
    except TooFewTopics as e:        # 오류 추적 대신 안내 문장만, 종료 코드 3 = 문서 부족 (#27)
        print(f"\n멈춤(문서 부족): {e}")
        sys.exit(3)
