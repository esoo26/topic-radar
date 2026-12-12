"""기간 비교 (이슈 #10): 토픽 비중을 출처별·기간별로 계산한다. 숫자는 모두 코드가 계산한다 (D-005).

맥에서 실행:  python src/topics_shares.py latest   (latest = 가장 최근 토픽 실행, 또는 runs/<실행ID>)
입력: 같은 폴더의 doc_topics.csv. 결과를 같은 폴더에 쓴다.

- shares.csv      출처 × 연도 × 토픽 비중 (데이터 약속 4절 + ci_low, ci_high, small)
                  share = n / total, total = 그 출처·연도의 관련 문서 전체(미분류 포함, D-B03)
                  se = √(p(1−p)/total), 95% 신뢰구간은 윌슨 구간(작은 표본에서도 0~1 안에 머문다)
                  small = 그 출처·연도 전체가 30건 미만이거나 토픽 문서가 5건 미만 → 화면에서 흐리게/빼기 (D-B10)
- shares_all.csv  출처 × 토픽 비중, 기간 전체 ('언론 vs 학계' 비교용, D-B10)
- diffs.csv       토픽별 뉴스 − 논문 비중 차이(기간 전체): 차이, 95% 구간(뉴컴 방법: 비중 0%에서도 구간이 0으로
                  줄지 않는다), 합동 비율 z검정 p, q(BH 보정, 미분류 제외)
- trends.csv      출처 × 토픽 연도 추세: 코크란-아미티지 추세 검정 z, p, q (모든 해를 표본 크기만큼 반영, 단조 추세만 잡음).
                  화면용 시작·끝 비중은 표본 적음이 아닌 해(전체 30건 이상) 중 처음과 마지막 해
"""
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from topics import resolve_run
from tracing import ROOT, Tracer

Z95 = 1.959964
SMALL_TOTAL, SMALL_N = 30, 5


def wilson(n, total, z=Z95):
    """윌슨 95% 구간. total이 0이면 (nan, nan)."""
    n, total = np.asarray(n, float), np.asarray(total, float)
    with np.errstate(divide="ignore", invalid="ignore"):
        p = n / total
        denom = 1 + z**2 / total
        centre = (p + z**2 / (2 * total)) / denom
        half = z * np.sqrt(p * (1 - p) / total + z**2 / (4 * total**2)) / denom
    return centre - half, centre + half


def p_two_sided(z):
    return np.array([math.erfc(abs(v) / math.sqrt(2)) if np.isfinite(v) else np.nan for v in np.atleast_1d(z)])


def bh(p):
    """벤야미니-호흐베르크 q값 (여러 토픽을 한꺼번에 검정하므로 거짓 발견 비율을 조절)."""
    p = np.asarray(p, float)
    ok = np.isfinite(p)
    q = np.full_like(p, np.nan)
    if ok.sum():
        ps = p[ok]
        order = np.argsort(ps)
        ranked = ps[order] * ok.sum() / (np.arange(ok.sum()) + 1)
        ranked = np.minimum.accumulate(ranked[::-1])[::-1]
        out = np.empty_like(ps)
        out[order] = np.minimum(ranked, 1)
        q[ok] = out
    return q


def share_table(dt, keys):
    """keys별 전체 문서 수(total)와 토픽별 문서 수(n)로 비중표를 만든다. 0건 칸도 채운다."""
    topics = sorted(dt["topic"].unique())
    total = dt.groupby(keys).size().rename("total")
    grid = pd.MultiIndex.from_product([*(sorted(dt[k].unique()) for k in keys), topics], names=[*keys, "topic"])
    n = dt.groupby([*keys, "topic"]).size().reindex(grid, fill_value=0).rename("n")
    t = n.reset_index().merge(total.reset_index(), on=keys)
    t = t[t["total"] > 0]
    t["share"] = t["n"] / t["total"]
    t["se"] = np.sqrt(t["share"] * (1 - t["share"]) / t["total"])
    t["ci_low"], t["ci_high"] = wilson(t["n"], t["total"])
    return t


def diffs(all_t):
    w = all_t.pivot(index="topic", columns="document_class", values=["n", "total"])
    n1, n2 = w[("n", "news")].to_numpy(float), w[("n", "paper")].to_numpy(float)
    N1, N2 = w[("total", "news")].to_numpy(float), w[("total", "paper")].to_numpy(float)
    p1, p2 = n1 / N1, n2 / N2
    d = pd.DataFrame({"topic": w.index, "share_news": p1, "share_paper": p2, "n_news": n1.astype(int),
                      "n_paper": n2.astype(int), "diff": p1 - p2})
    l1, u1 = wilson(n1, N1)
    l2, u2 = wilson(n2, N2)
    d["ci_low"] = d["diff"] - np.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2)   # 뉴컴(1998) 방법 10
    d["ci_high"] = d["diff"] + np.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2)
    pool = (n1 + n2) / (N1 + N2)
    with np.errstate(divide="ignore", invalid="ignore"):
        d["z"] = d["diff"] / np.sqrt(pool * (1 - pool) * (1 / N1 + 1 / N2))
    d["p"] = p_two_sided(d["z"].values)
    d["q"] = np.nan
    m = d["topic"] >= 0          # 미분류는 검정 묶음에서 뺀다
    d.loc[m, "q"] = bh(d.loc[m, "p"].values)
    return d


def trends(dt):
    """코크란-아미티지 추세 검정: 연도가 지날수록 비중이 늘거나 주는가 (출처마다)."""
    rows = []
    for cls, g in dt.groupby("document_class"):
        total = g.groupby("year").size()
        years = total.index.to_numpy(float)
        for t in sorted(dt["topic"].unique()):
            n = g[g["topic"] == t].groupby("year").size().reindex(total.index, fill_value=0).to_numpy(float)
            N = total.to_numpy(float)
            pbar = n.sum() / N.sum()
            s = years - np.average(years, weights=N)
            T = np.sum(s * (n - N * pbar))
            var = pbar * (1 - pbar) * (np.sum(N * s**2) - np.sum(N * s) ** 2 / N.sum())
            z = T / math.sqrt(var) if var > 0 else np.nan
            ok = np.where(N >= SMALL_TOTAL)[0]          # 화면용 시작·끝: 표본 적음이 아닌 해
            i0, i1 = (ok[0], ok[-1]) if len(ok) else (0, len(N) - 1)
            rows.append({"document_class": cls, "topic": t, "n": int(n.sum()), "z": z,
                         "first_year": int(years[i0]), "share_first": n[i0] / N[i0],
                         "last_year": int(years[i1]), "share_last": n[i1] / N[i1]})
    tr = pd.DataFrame(rows)
    tr["p"] = p_two_sided(tr["z"].values)
    tr["q"] = np.nan
    for cls in tr["document_class"].unique():
        m = (tr["document_class"] == cls) & (tr["topic"] >= 0)
        tr.loc[m, "q"] = bh(tr.loc[m, "p"].values)
    return tr


def compute(dt):
    """파이프라인에서 부르는 함수. dt = doc_topics.csv 내용 → 표 네 개."""
    yearly = share_table(dt, ["document_class", "period"])
    yearly["small"] = (yearly["total"] < SMALL_TOTAL) | (yearly["n"] < SMALL_N)
    overall = share_table(dt, ["document_class"])
    return yearly, overall, diffs(overall), trends(dt)


def main(run_dir):
    run_dir = resolve_run(run_dir)
    tr = Tracer("topics-shares")
    tr.dir.rmdir()
    tr.dir, tr.path, tr.run_id = run_dir, run_dir / "trace.jsonl", run_dir.name
    before = json.loads((run_dir / "summary.json").read_text()) if (run_dir / "summary.json").exists() else {}

    t = time.time()
    dt = pd.read_csv(run_dir / "doc_topics.csv", dtype={"doc_id": str})
    yearly, overall, d, trd = compute(dt)
    cols = ["document_class", "period", "topic", "n", "total", "share", "se", "ci_low", "ci_high", "small"]
    yearly[cols].round(4).to_csv(run_dir / "shares.csv", index=False)
    overall.round(4).to_csv(run_dir / "shares_all.csv", index=False)
    d.round(4).to_csv(run_dir / "diffs.csv", index=False)
    trd.round(4).to_csv(run_dir / "trends.csv", index=False)
    out = {"cells": len(yearly), "small_cells": int(yearly["small"].sum()),
           "diffs_q05": int((d["q"] < 0.05).sum()), "trends_q05": int((trd["q"] < 0.05).sum())}
    tr.log("기간 비교", "code", {"doc_topics": len(dt)}, out, (time.time() - t) * 1000)
    tr.save("summary", {**before, "total_sec": round(before.get("total_sec", 0) + time.time() - tr.t0, 1)})

    names = {x["topic"]: x["name"] for x in json.loads((run_dir / "topics.json").read_text())}
    print(f"  칸 {out['cells']}개 중 표본 적음 {out['small_cells']}개")
    print("  뉴스 − 논문 비중 차이 (기간 전체, q<0.05에 *):")
    for r in d[d["topic"] >= 0].sort_values("diff").itertuples():
        star = "*" if r.q < 0.05 else " "
        print(f"   {star} {r.topic:>3} {names.get(r.topic, '')[:22]:<22} 뉴스 {r.share_news:6.1%} 논문 {r.share_paper:6.1%}  차이 {r.diff:+6.1%} [{r.ci_low:+.1%}, {r.ci_high:+.1%}]")
    print("  연도 추세 (q<0.05만):")
    for r in trd[trd["q"] < 0.05].sort_values(["document_class", "z"]).itertuples():
        print(f"     {r.document_class:<5} {r.topic:>3} {names.get(r.topic, '')[:22]:<22} {r.first_year} {r.share_first:5.1%} → {r.last_year} {r.share_last:5.1%}  z={r.z:+.1f}")
    print(f"  기록: runs/{run_dir.name}/ (shares.csv, shares_all.csv, diffs.csv, trends.csv)")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1])
