"""전체 관련성 판정 (이슈 #7): 수집한 문서를 모두 판정해 B에게 넘길 말뭉치(corpus.jsonl)를 만든다.

맥에서 실행:
  시험(출처마다 40건, 기록은 runs/ 밖):  python src/screen.py 20261212-194856-collect --limit 40
  전체:                                   python src/screen.py 20261212-194856-collect
  끊겼을 때 이어서:                        python src/screen.py 20261212-194856-collect --resume <이전 판정ID>

- 판정 입력(D-A01): 뉴스 = 제목 + 요약문, 논문 = 제목 + 초록. 기준은 relevance.AI_LABOUR_DEFINITION(2판, D-A05).
  어느 판의 기준을 썼는지 요약에 해시로 남긴다.
- 40건씩 묶어 여러 묶음을 동시에 판정한다(--workers). 묶음마다 바로 저장해 끊겨도 이어서 돌릴 수 있다.
- 묶음 안에서는 짧은 번호(n0001, p0001)로 넘긴다: 64자 해시 ID를 LLM이 옮겨 적다 틀리는 일을 막는다.
- 출처 안에서 문서 순서를 시드 고정으로 섞은 뒤 묶는다: 같은 연도끼리 묶여 묶음 효과와 연도 효과가 섞이는 것을 막는다.
- 판정은 3단계(관련·경계·무관)(D-A06). 말뭉치의 relevant는 출처별 포함 규칙(INCLUDE)으로 정한다:
  두 출처 모두 경계까지 포함(뉴스 D-A06, 논문 D-A07: 관련만 넣으면 재현율 0.47). 3단계 판정은 judgment 칸에 남긴다.
- 포함 규칙만 바꿀 때는 --resume <판정ID>로 이미 받은 판정에서 말뭉치만 다시 만든다(LLM 호출 없음).
- 새 주제: --definition <정의ID>로 주제 정의 단계(#20, src/definition.py)에서 확정한 기준을 쓴다.
- 판정이 빠진 문서는 한 번 더 판정한다. 그래도 남으면 말뭉치를 만들지 않는다(데이터 약속: relevant는 참/거짓).
- 말뭉치(원문 포함)는 data/<판정ID>/ (Git 제외), 요약과 관련 문서 ID 목록은 runs/<판정ID>/ (Git 포함).
"""
import argparse
import hashlib
import json
import os
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from llm import BudgetExceeded, RUN_BUDGET_USD
from relevance import AI_LABOUR_DEFINITION, judge
from tracing import ROOT, Tracer

BATCH = 40
SEED = 42
BODY_WORDS = 150   # 분석용 텍스트에 넣을 본문 앞부분 (PROJECT_PLAN 4절)
INCLUDE = {"news": {"relevant", "borderline"}, "paper": {"relevant", "borderline"}}   # 말뭉치에 넣을 판정 (D-A06, 논문 경계 포함 D-A07)


def included(doc, j):
    return j["label"] in INCLUDE[doc["document_class"]]


class BatchTracer:
    """여러 묶음이 동시에 기록해도 비용 합계가 어긋나지 않게 한 번에 하나씩 기록한다 (공용 tracing.py는 그대로)."""
    lock = threading.Lock()

    def __init__(self, base, label):
        self.base, self.label = base, label

    @property
    def cost_usd(self):          # llm.ask_json이 비용 상한을 확인할 때 쓴다
        return self.base.cost_usd

    def log(self, step, *a, **k):
        with self.lock:
            self.base.log(f"관련성 판정 {self.label}", *a, **k)


def load(collect_id):
    d = ROOT / "data" / collect_id
    if not d.exists():
        sys.exit(f"없음: data/{collect_id}/ — 수집 ID를 확인하세요.")
    read = lambda name: [json.loads(l) for l in open(d / name, encoding="utf-8")]
    return read("news.jsonl"), read("papers.jsonl")


def judge_input(doc):
    """판정 입력 (D-A01)."""
    if doc["document_class"] == "news":
        return doc["trail"]
    return doc["abstract"]


def analysis_text(doc):
    """B가 토픽모델에 쓸 텍스트 (PROJECT_PLAN 4절, D-A01)."""
    if doc["document_class"] == "news":
        lead = " ".join(doc["body"].split()[:BODY_WORDS])
        return "\n".join([doc["title"], doc["trail"], lead])
    return "\n".join([doc["title"], doc["abstract"]])


def corpus_row(doc, j):
    news = doc["document_class"] == "news"
    row = {"doc_id": doc["doc_id"], "document_class": doc["document_class"], "date": str(doc["date"]),
           "year": int(str(doc["date"])[:4]) if news else int(doc["year"]), "title": doc["title"],
           "text": analysis_text(doc), "relevant": included(doc, j), "judgment": j["label"], "reason": j["reason"]}
    row["url" if news else "doi"] = doc["url"] if news else doc["doi"]
    return row


def make_batches(docs, prefix, size):
    docs = docs[:]
    random.Random(SEED).shuffle(docs)
    return [docs[i:i + size] for i in range(0, len(docs), size)], prefix


def run_batches(batches, tr, workers, save, definition=AI_LABOUR_DEFINITION):
    """batches: [(이름, [문서])] → {doc_id: 판정}. 실패한 묶음 이름 목록도 돌려준다."""
    results, failed, stop = {}, [], threading.Event()

    def one(name, docs):
        if stop.is_set():
            return name, None, "중단(비용 상한)"
        short = {f"{name[0]}{i:04d}": d for i, d in enumerate(docs)}
        payload = [{"id": k, "title": d["title"], "text": judge_input(d)} for k, d in short.items()]
        try:
            out = judge(payload, definition=definition, tracer=BatchTracer(tr, name), batch_size=len(payload))
        except BudgetExceeded as e:
            stop.set()
            return name, None, str(e)
        except Exception as e:  # API 오류·형식 검사 2회 실패 → 이 묶음만 실패로 남기고 계속
            return name, None, f"{type(e).__name__}: {str(e)[:200]}"
        return name, {short[k].get("doc_id"): v for k, v in out.items()}, None

    done = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(one, n, d) for n, d in batches]
        for f in as_completed(futs):
            name, got, err = f.result()
            done += 1
            if err:
                failed.append(name)
                print(f"  ✗ {name} 실패: {err}")
                continue
            judged = {k: v for k, v in got.items() if v.get("label") is not None}
            results.update(judged)
            save(judged)
            if done % 10 == 0 or done == len(batches):
                print(f"  진행 {done}/{len(batches)}묶음 · 누적 비용 ${tr.cost_usd:.3f}")
    return results, failed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("collect_id")
    ap.add_argument("--limit", type=int, help="시험: 출처마다 이 수만 판정 (기록은 runs/ 밖)")
    ap.add_argument("--workers", type=int, default=4, help="동시에 판정할 묶음 수")
    ap.add_argument("--resume", help="이전 판정ID: 이미 판정한 문서는 건너뛴다")
    ap.add_argument("--definition", help="주제 정의 단계(#20)의 정의ID 또는 definition.json 경로 (없으면 AI·노동 기준)")
    a = ap.parse_args()
    if a.definition:
        from definition import load_definition_text
        def_text, def_ref = load_definition_text(a.definition)
    else:
        def_text, def_ref = AI_LABOUR_DEFINITION, "AI_LABOUR_DEFINITION 2판 (D-A05)"

    if a.limit and not os.getenv("TRACE_DIR"):
        os.environ["TRACE_DIR"] = "/tmp/topic-radar-test"   # 시험 기록은 runs/ 밖에 (12/12 일지)
    news, papers = load(a.collect_id)
    if a.limit:
        news = random.Random(SEED).sample(news, min(a.limit, len(news)))
        papers = random.Random(SEED).sample(papers, min(a.limit, len(papers)))
    docs = {d["doc_id"]: d for d in news + papers}

    tr = Tracer("screen")
    out = (tr.dir / "data") if a.limit else (ROOT / "data" / tr.run_id)
    out.mkdir(parents=True, exist_ok=True)
    jpath = out / "judgments.jsonl"
    print(f"판정 ID: {tr.run_id} (수집: {a.collect_id}) · 뉴스 {len(news):,}건, 논문 {len(papers):,}건 · "
          f"동시 {a.workers}묶음 · 비용 상한 ${RUN_BUDGET_USD}\n")

    results = {}
    if a.resume:
        old = ROOT / "data" / a.resume / "judgments.jsonl"
        for l in open(old, encoding="utf-8"):
            r = json.loads(l)
            label = r.get("label") or ("relevant" if r["relevant"] else "irrelevant")   # 2판 이전 기록 호환
            results[r["doc_id"]] = {"label": label, "relevant": label == "relevant", "reason": r["reason"]}
        print(f"  이어서: {a.resume}에서 {len(results):,}건 가져옴")

    lock = threading.Lock()

    def save(judged):
        with lock, open(jpath, "a", encoding="utf-8") as f:
            for k, v in judged.items():
                f.write(json.dumps({"doc_id": k, **v}, ensure_ascii=False) + "\n")

    if results:
        save(results)

    t0 = time.time()
    failed = []
    for attempt, size in ((1, BATCH), (2, BATCH // 2)):        # 2회차: 빠진 문서만 20건 묶음으로 다시
        todo_news = [d for d in news if d["doc_id"] not in results]
        todo_pap = [d for d in papers if d["doc_id"] not in results]
        if not todo_news and not todo_pap:
            break
        if attempt == 2:
            print(f"\n  빠진 문서 다시 판정: 뉴스 {len(todo_news)}건, 논문 {len(todo_pap)}건")
        batches = []
        for group, prefix in ((todo_news, "n"), (todo_pap, "p")):
            chunks, _ = make_batches(group, prefix, size)
            batches += [(f"{prefix}{attempt}-{i + 1:03d}", c) for i, c in enumerate(chunks)]
        got, failed = run_batches(batches, tr, a.workers, save, def_text)
        results.update(got)
    sec = time.time() - t0

    missing = [k for k in docs if k not in results]
    by = lambda cls: [d for d in docs.values() if d["document_class"] == cls]

    def table(cls):
        t = {}
        for d in by(cls):
            j = results.get(d["doc_id"])
            if j is None:
                continue
            y = str(d["date"])[:4]
            t.setdefault(y, [0, 0])
            t[y][0] += included(d, j)
            t[y][1] += 1
        return {y: {"relevant": r, "judged": n, "share": round(r / n, 3)} for y, (r, n) in sorted(t.items())}

    summary = {"collect_id": a.collect_id, "limit": a.limit, "resume": a.resume, "seed": SEED, "batch": BATCH,
               "workers": a.workers, "judge_input": "뉴스 제목+요약문, 논문 제목+초록 (D-A01)",
               "definition": f"{def_ref}, 3단계 판정, 관련+경계 포함 (D-A06·D-A07)",
               "definition_sha256": hashlib.sha256(def_text.encode()).hexdigest()[:12],
               "judge_sec": round(sec, 1),
               "inclusion": {k: sorted(v) for k, v in INCLUDE.items()},
               "judgment_counts": {cls: {lab: sum(1 for d in by(cls) if results.get(d["doc_id"], {}).get("label") == lab)
                                         for lab in ("relevant", "borderline", "irrelevant")} for cls in ("news", "paper")}, "missing": len(missing), "failed_batches": failed,
               "news": table("news"), "papers": table("paper")}
    for cls in ("news", "papers"):
        rows = summary[cls].values()
        r, n = sum(x["relevant"] for x in rows), sum(x["judged"] for x in rows)
        summary[cls + "_total"] = {"relevant": r, "judged": n, "share": round(r / n, 3) if n else None}
    tr.save("screen_summary", summary)
    tr.save("relevant_ids", sorted(k for k, v in results.items() if included(docs[k], v)))  # 재현용 (원문 대신, D-008)

    print(f"\n뉴스: 판정 {summary['news_total']['judged']:,}건 중 관련 {summary['news_total']['relevant']:,}건 "
          f"({summary['news_total']['share']})")
    print(f"논문: 판정 {summary['papers_total']['judged']:,}건 중 관련 {summary['papers_total']['relevant']:,}건 "
          f"({summary['papers_total']['share']})")
    print("3단계 판정", summary["judgment_counts"], "· 포함 규칙", summary["inclusion"])
    print("연도별 관련 수 뉴스", {y: v["relevant"] for y, v in summary["news"].items()},
          "/ 논문", {y: v["relevant"] for y, v in summary["papers"].items()})

    if missing:
        print(f"\n⚠ 판정 안 된 문서 {len(missing)}건 → 말뭉치를 만들지 않았어요. 이어서 돌리세요:\n"
              f"  python src/screen.py {a.collect_id} --resume {tr.run_id}")
    else:
        with open(out / "corpus.jsonl", "w", encoding="utf-8") as f:
            for d in news + papers:
                f.write(json.dumps(corpus_row(d, results[d["doc_id"]]), ensure_ascii=False) + "\n")
        print(f"\n말뭉치: {out / 'corpus.jsonl'}")
    s = tr.summary()
    print(f"총 {s['total_sec']}초, 호출 {s['api_calls']}, 비용 ${s['cost_usd']}\n기록: {tr.dir}")


if __name__ == "__main__":
    main()
