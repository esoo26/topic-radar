"""정답 라벨로 LLM 판정의 정밀도·재현율 추정 (이슈 #7, D-026·D-A04).

실행:  python eval/labels_estimate.py <판정ID>      (표준 라이브러리만 사용)
입력: eval/labels_user.csv (사용자 판정 원본), eval/labels_key.csv (층·추출 확률·LLM 판정),
      eval/labels_revisions.csv (있으면: 경계 판단을 정한 뒤 고친 라벨, D-A05). 원본은 고치지 않는다.
출력: eval/labels_result.json (숫자만, Git 포함), data/<판정ID>/labels_disagreements.json (제목 포함, Git 제외)

방법
- 출처마다 층 h의 크기 N_h, 뽑은 수 n_h, 사용자 '관련' 수 y_h. 층 안 비율 p_h = y_h / n_h.
- 모집단 2×2 표 추정: TP = N_관련층·p, FP = N_관련층·(1−p), FN = Σ_무관층 N_h·p_h, TN = Σ_무관층 N_h·(1−p_h).
- 정밀도 = p_관련층, 재현율 = TP / (TP + FN), F1, 카파(추정 모집단 표에서).
- 구간: 층별 p_h ~ Beta(y_h + ½, n_h − y_h + ½)(제프리스 사후분포)에서 20,000번 뽑아 지표의 2.5~97.5% 구간.
  무관 층에서 관련 0건이어도 구간이 한 점으로 줄지 않는다. 정밀도는 윌슨 구간도 함께 낸다.
- 민감도: 사용자가 '애매함'으로 표시한 라벨을 뒤집었을 때의 점추정.
- 고친 라벨이 있으면 고친 라벨 기준이 주 결과, 원본 기준은 raw로 함께 남긴다.
  주의: 불일치 문서만 다시 봤으므로 고친 라벨 기준 결과는 일치 쪽으로 약간 낙관적일 수 있다.
"""
import csv
import json
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DRAWS, SEED = 20000, 7


def wilson(k, n, z=1.96):
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(c - h, 3), round(c + h, 3)]


def metrics(strata, p):
    """strata: [{name, N, llm}], p: {name: 비율} → 지표 dict."""
    tp = sum(s["N"] * p[s["name"]] for s in strata if s["llm"])
    fp = sum(s["N"] * (1 - p[s["name"]]) for s in strata if s["llm"])
    fn = sum(s["N"] * p[s["name"]] for s in strata if not s["llm"])
    tn = sum(s["N"] * (1 - p[s["name"]]) for s in strata if not s["llm"])
    n = tp + fp + fn + tn
    prec = tp / (tp + fp) if tp + fp else float("nan")
    rec = tp / (tp + fn) if tp + fn else float("nan")
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else float("nan")
    po = (tp + tn) / n
    pe = ((tp + fp) * (tp + fn) + (fn + tn) * (fp + tn)) / (n * n)
    kappa = (po - pe) / (1 - pe) if pe < 1 else float("nan")
    return {"precision": prec, "recall": rec, "f1": f1, "kappa": kappa, "accuracy": po,
            "est_true_relevant": tp + fn, "est_missed": fn, "est_false_pos": fp, "llm_relevant": tp + fp}


def pct(xs, q):
    xs = sorted(x for x in xs if not math.isnan(x))
    return xs[min(len(xs) - 1, int(q * len(xs)))]


def main(screen_id):
    key = {r["doc_id"]: r for r in csv.DictReader(open(ROOT / "eval" / "labels_key.csv", encoding="utf-8"))}
    user = {r["doc_id"]: r for r in csv.DictReader(open(ROOT / "eval" / "labels_user.csv", encoding="utf-8-sig"))}
    missing = [k for k in key if k not in user or user[k]["label"] == ""]
    if missing:
        sys.exit(f"판정 안 된 문서 {len(missing)}건이 있어요. 라벨 페이지에서 마저 매긴 뒤 CSV를 다시 내려받으세요.")

    corpus = {}
    cpath = ROOT / "data" / screen_id / "corpus.jsonl"
    if cpath.exists():
        for l in open(cpath, encoding="utf-8"):
            d = json.loads(l)
            if d["doc_id"] in key:
                corpus[d["doc_id"]] = d

    rev_path = ROOT / "eval" / "labels_revisions.csv"
    revisions = list(csv.DictReader(open(rev_path, encoding="utf-8"))) if rev_path.exists() else []
    revised = {k: dict(v) for k, v in user.items()}
    for r in revisions:
        assert revised[r["doc_id"]]["label"] == r["old_label"], f"고친 라벨의 원래 값이 다름: {r['doc_id']}"
        revised[r["doc_id"]]["label"] = r["new_label"]

    sources, disagreements = estimate(key, revised, corpus)
    result = {"screen_id": screen_id, "method": "층화 가중 추정, 구간은 제프리스 사후분포 모의 20,000회",
              "labels": f"고친 라벨 {len(revisions)}건 반영 (eval/labels_revisions.csv, D-A05)" if revisions else "원본",
              "sources": sources}
    if revisions:
        raw, _ = estimate(key, user, corpus)
        result["raw"] = {cls: {"point": r["point"], "ci95": r["ci95"]} for cls, r in raw.items()}
    finish(screen_id, result, disagreements)


def estimate(key, user, corpus):
    rng = random.Random(SEED)
    sources, disagreements = {}, []
    for cls in ("news", "paper"):
        rows = [r for r in key.values() if r["document_class"] == cls]
        names = sorted({r["stratum"] for r in rows}, key=lambda s: (s != "relevant", s))
        strata = []
        for nm in names:
            rs = [r for r in rows if r["stratum"] == nm]
            y = sum(int(user[r["doc_id"]]["label"]) for r in rs)
            y_flip = sum(int(user[r["doc_id"]]["label"]) ^ int(user[r["doc_id"]]["unsure"] == "1") for r in rs)
            strata.append({"name": nm, "llm": int(rs[0]["llm_relevant"]), "N": int(rs[0]["stratum_size"]),
                           "n": len(rs), "y": y, "y_unsure_flipped": y_flip,
                           "unsure": sum(user[r["doc_id"]]["unsure"] == "1" for r in rs),
                           "opened": sum(user[r["doc_id"]]["opened_original"] == "1" for r in rs)})
        point = metrics(strata, {s["name"]: s["y"] / s["n"] for s in strata})
        flipped = metrics(strata, {s["name"]: s["y_unsure_flipped"] / s["n"] for s in strata})
        sims = [metrics(strata, {s["name"]: rng.betavariate(s["y"] + .5, s["n"] - s["y"] + .5) for s in strata})
                for _ in range(DRAWS)]
        ci = {m: [round(pct([x[m] for x in sims], .025), 3), round(pct([x[m] for x in sims], .975), 3)]
              for m in ("precision", "recall", "f1", "kappa", "est_true_relevant", "est_missed")}
        rel = next(s for s in strata if s["llm"])
        agree = sum(int(user[r["doc_id"]]["label"]) == int(r["llm_relevant"]) for r in rows)
        sources[cls] = {
            "strata": strata,
            "point": {k: round(v, 3) for k, v in point.items()},
            "ci95": ci,
            "precision_wilson": wilson(rel["y"], rel["n"]),
            "unsure_flipped_point": {k: round(flipped[k], 3) for k in ("precision", "recall", "f1", "kappa")},
            "sample_agreement": f"{agree}/{len(rows)} (가중치 없는 표본 일치, 참고용)",
        }
        for r in rows:
            u = user[r["doc_id"]]
            if int(u["label"]) != int(r["llm_relevant"]):
                c = corpus.get(r["doc_id"], {})
                disagreements.append({"doc_id": r["doc_id"], "class": cls, "stratum": r["stratum"],
                                      "llm": int(r["llm_relevant"]), "user": int(u["label"]),
                                      "unsure": int(u["unsure"]), "opened": int(u["opened_original"]),
                                      "note": u["note"], "title": c.get("title"), "llm_reason": c.get("reason"),
                                      "date": c.get("date")})
    return sources, disagreements


def finish(screen_id, result, disagreements):
    (ROOT / "eval" / "labels_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (ROOT / "data" / screen_id / "labels_disagreements.json").write_text(
        json.dumps(disagreements, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"라벨: {result['labels']}")
    for cls, r in result["sources"].items():
        p, c = r["point"], r["ci95"]
        print(f"\n== {cls} ==  층: " + ", ".join(f"{s['name']} {s['y']}/{s['n']} (N={s['N']:,})" for s in r["strata"]))
        print(f"  정밀도 {p['precision']:.3f} [{c['precision'][0]}, {c['precision'][1]}]  (윌슨 {r['precision_wilson']})")
        print(f"  재현율 {p['recall']:.3f} [{c['recall'][0]}, {c['recall'][1]}]")
        print(f"  F1 {p['f1']:.3f} [{c['f1'][0]}, {c['f1'][1]}]   카파 {p['kappa']:.3f} [{c['kappa'][0]}, {c['kappa'][1]}]")
        print(f"  추정 실제 관련 {p['est_true_relevant']:,.0f} [{c['est_true_relevant'][0]:,.0f}, {c['est_true_relevant'][1]:,.0f}]"
              f" · 놓친 {p['est_missed']:,.0f} [{c['est_missed'][0]:,.0f}, {c['est_missed'][1]:,.0f}]"
              f" · LLM 관련 {p['llm_relevant']:,.0f} 중 오판 {p['est_false_pos']:,.0f}")
        print(f"  애매함 뒤집기: {r['unsure_flipped_point']}   {r['sample_agreement']}")
        if "raw" in result:
            q = result["raw"][cls]["point"]
            print(f"  (원본 라벨 기준: 정밀도 {q['precision']:.3f}, 재현율 {q['recall']:.3f}, 카파 {q['kappa']:.3f})")
    print(f"\n불일치 {len(disagreements)}건 → data/{screen_id}/labels_disagreements.json\n결과: eval/labels_result.json")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("사용법: python eval/labels_estimate.py <판정ID>")
    main(sys.argv[1])
