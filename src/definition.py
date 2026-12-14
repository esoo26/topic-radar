"""주제 정의 단계 (이슈 #20, D-023·D-025): 새 주제의 관련성 판정 기준을 만들고 사람이 확정한다.

왜 필요한가: 판정 기준이 'AI와 노동'으로 고정돼 있으면 다른 주제(예: 기후변화)를 넣어도 AI·노동 기준으로 판정한다.
사람이 기준을 다듬은 과정(D-014 → D-016 → D-018 → D-A05)을 서비스 단계로 만든다.

흐름
  1. 초안 (LLM)      주제 → 기준 초안(핵심·포함·제외) + 경계 질문(객관식). 보기마다 '고르면 기준에 들어갈 문장'이 붙어 있다.
  2. 답 반영 (코드)  고른 보기의 문장을 기준에 덧붙인다. LLM이 아니라 코드가 붙여 추적이 된다(D-005).
                     ── 짧은 경로는 여기서 끝(시연용, 1~2분, D-032).
  3. 애매한 문서     수집된 문서 일부를 새 기준으로 3단계 판정 → LLM이 '경계'라 한 문서를 골라 라벨 페이지로(LLM 판정 가림).
  4. 1회 수정 (LLM)  사용자 판정과 엇갈린 문서를 보고 기준에 더하거나 바꿀 문장을 제안 → 코드가 반영 → 고정(D-025).

맥에서 실행 (터미널)
  짧은 경로:  python src/definition.py fast "기후변화"                   질문에 답하면 기준 확정 (Enter = 추천 보기)
              python src/definition.py fast "기후변화" --defaults        답하지 않고 추천 보기로 (무인 시험용)
  긴 경로:    python src/definition.py full "AI와 노동" --collect 20261212-194856-collect
              → 라벨 페이지에서 판정, CSV를 data/<정의ID>/로 옮긴 뒤
              python src/definition.py revise <정의ID>
  화면용(C):  python src/definition.py draft "기후변화"                   → runs/<정의ID>/draft.json (질문)
              python src/definition.py apply <정의ID> --answers '{"q1":"a","q2":"b","q3":"a"}'
                                                                         → runs/<정의ID>/definition.json
  보기:       python src/definition.py show <정의ID>
  #21 재료:   python src/definition.py eval-labels <정의ID>   이 기준으로 정답 라벨 문서를 판정하고 1차 100건 가중 추정

다른 단계에서 쓰기:  python src/agent_collect.py "기후변화" --definition <정의ID>
                     python src/screen.py <수집ID> --definition <정의ID>
함수로 쓰기:  draft_definition(topic) → apply_answers(draft, answers) → save_definition(defn, run_dir)
              load_definition_text(정의ID 또는 경로) → 판정 기준 문장(relevance.judge의 definition 인자)
"""
import argparse
import csv
import hashlib
import json
import random
import sys
import time
from pathlib import Path

from pydantic import BaseModel

from llm import ask_json
from relevance import judge
from tracing import ROOT, Tracer

N_QUESTIONS = 3        # 짧은 경로는 2~3개 (D-032)
POOL_PER_SOURCE = 60   # 애매한 문서를 찾으려고 판정해 볼 문서 수(출처마다)
K_AMBIGUOUS = 12       # 사용자에게 보여 줄 애매한 문서 수
SEED = 7

DRAFT_SYSTEM = """You help a researcher define the scope of a topic for screening news articles and scholarly papers.
The definition will be used by another model that labels each document, from its title and a short excerpt,
as relevant, borderline or irrelevant. Make it concrete and testable. Write the definition in English:
- topic_en: the topic in English.
- core: what the topic is, in 1-2 sentences.
- include: 4-8 kinds of documents that count (concrete subtopics, actors, effects).
- exclude: 3-6 kinds of documents that look related but do not count.

Then write boundary questions: decisions on which reasonable people disagree and which would change the label of
MANY documents. Do not ask about trivia. Typical kinds of boundary (use the ones that fit; do not force them):
1) Scope of the core concept: what counts as the topic's central object.
2) Main subject vs tool, method or background: documents that only use the topic's object as a method or setting.
3) Unit or level of analysis: individuals vs organisations vs countries; local vs global.
4) Main vs secondary theme: documents where the topic is a substantive but not the main theme.
5) Adjacent topics that are easily confused with the topic.
For each question give 2-3 options. Each option has a short Korean label and an English clause: the exact
instruction to add to the definition if the option is chosen ("INCLUDE ..." or "EXCLUDE ..."). The clauses of
different options must lead to different labels for the documents the question is about.
Each option must be decidable from a document's title and a short excerpt (the screening model never sees the full
text), so do not refer to "anywhere in the body" or to details only the full text would show.
Set recommended to the option that gives a broad but coherent corpus.
Write question, why and option labels in Korean: short, concrete, with an everyday example in the question."""

DRAFT_SCHEMA = {
    "type": "object",
    "properties": {
        "topic_en": {"type": "string"},
        "core": {"type": "string"},
        "include": {"type": "array", "items": {"type": "string"}},
        "exclude": {"type": "array", "items": {"type": "string"}},
        "questions": {"type": "array", "items": {"type": "object", "properties": {
            "id": {"type": "string"},
            "question": {"type": "string", "description": "한국어 질문, 예시 포함"},
            "why": {"type": "string", "description": "한국어 한 문장: 이 경계가 왜 많은 문서를 가르는가"},
            "options": {"type": "array", "items": {"type": "object", "properties": {
                "id": {"type": "string"},
                "label": {"type": "string", "description": "한국어 보기"},
                "clause": {"type": "string", "description": "English instruction added to the definition"}},
                "required": ["id", "label", "clause"]}},
            "recommended": {"type": "string", "description": "추천 보기 id"}},
            "required": ["id", "question", "why", "options", "recommended"]}},
    },
    "required": ["topic_en", "core", "include", "exclude", "questions"],
}


class Option(BaseModel):
    id: str
    label: str
    clause: str


class Question(BaseModel):
    id: str
    question: str
    why: str
    options: list[Option]
    recommended: str


class Draft(BaseModel):
    topic_en: str
    core: str
    include: list[str]
    exclude: list[str]
    questions: list[Question]


REVISE_SYSTEM = """You revise a screening definition after a researcher labelled some ambiguous documents.
You get the current definition and documents with the screening model's label and the researcher's label.
Propose the smallest set of changes so that the definition would lead to the researcher's labels, especially on the
documents where they disagree. Prefer adding a clarification that states the general rule behind the researcher's
choices (not the specific document). Replace an existing line only if it directly contradicts the researcher.
Each change: action "add" (new clarification) or "replace" (give the exact old line and its new wording),
target list (include, exclude, boundary, clarifications), and a one-sentence Korean reason.
Write new lines in English as instructions to the screening model. Write summary in Korean."""

REVISE_SCHEMA = {
    "type": "object",
    "properties": {
        "changes": {"type": "array", "items": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["add", "replace"]},
            "target": {"type": "string", "enum": ["include", "exclude", "boundary", "clarifications"]},
            "old": {"type": "string", "description": "replace일 때 바꿀 기존 줄 그대로, add면 빈 문자열"},
            "new": {"type": "string"},
            "reason": {"type": "string", "description": "한국어 한 문장"}},
            "required": ["action", "target", "old", "new", "reason"]}},
        "summary": {"type": "string", "description": "한국어 2~3문장"},
    },
    "required": ["changes", "summary"],
}


class Change(BaseModel):
    action: str
    target: str
    old: str
    new: str
    reason: str


class Revision(BaseModel):
    changes: list[Change]
    summary: str


# ---------------------------------------------------------------- 1. 초안 (LLM)
def draft_definition(topic, n_questions=N_QUESTIONS, tracer=None):
    """주제 → 초안 dict (JSON으로 그대로 저장·전달 가능). 질문 수·보기 id·추천 보기는 코드가 검사·정리한다."""
    user = (f"Topic (as the researcher wrote it): {topic}\n"
            f"Write the definition and exactly {n_questions} boundary questions.")
    d = ask_json(DRAFT_SYSTEM, user, DRAFT_SCHEMA, Draft, "record_definition_draft",
                 "판정 기준 초안과 경계 질문을 기록한다.", tracer=tracer, step="주제 정의 초안")
    qs = []
    for i, q in enumerate(d.questions[:n_questions], 1):          # 출력 가드레일: 개수·id 정리
        opts = [o for o in q.options if o.clause.strip()][:3]
        if len(opts) < 2:
            continue                                               # 보기가 하나뿐이면 질문이 아님
        ids = [chr(ord("a") + j) for j in range(len(opts))]
        rec = next((ids[j] for j, o in enumerate(opts) if o.id == q.recommended), ids[0])
        qs.append({"id": f"q{i}", "question": q.question, "why": q.why, "recommended": rec,
                   "options": [{"id": ids[j], "label": o.label, "clause": o.clause.strip()} for j, o in enumerate(opts)]})
    return {"topic": topic, "topic_en": d.topic_en, "core": d.core,
            "include": [x for x in d.include if x.strip()], "exclude": [x for x in d.exclude if x.strip()],
            "questions": qs}


# ---------------------------------------------------------------- 2. 답 반영 (코드)
def apply_answers(draft, answers=None):
    """answers: {질문 id: 보기 id}. 빠진 질문은 추천 보기. 고른 보기의 문장을 기준에 덧붙인다(코드, D-005)."""
    answers = answers or {}
    boundary, record = [], {}
    for q in draft["questions"]:
        oid = answers.get(q["id"])
        default = oid not in {o["id"] for o in q["options"]}
        if default:
            oid = q["recommended"]
        opt = next(o for o in q["options"] if o["id"] == oid)
        boundary.append(opt["clause"])
        record[q["id"]] = {"question": q["question"], "option": oid, "label": opt["label"], "default": default}
    defn = {k: draft[k] for k in ("topic", "topic_en", "core", "include", "exclude")}
    defn.update({"boundary": boundary, "clarifications": [], "answers": record, "revisions": [], "frozen": False})
    return defn


def definition_text(defn):
    """구조화된 기준 → relevance.judge에 넘길 기준 문장. 같은 입력이면 항상 같은 문장."""
    lines = [f"Topic: {defn['topic_en']}.", defn["core"], "INCLUDE documents about:"]
    lines += [f"- {x}" for x in defn["include"]]
    lines += ["EXCLUDE documents about:"] + [f"- {x}" for x in defn["exclude"]]
    if defn["boundary"]:
        lines += ["Boundary decisions (set by the researcher):"] + [f"- {x}" for x in defn["boundary"]]
    if defn["clarifications"]:
        lines += ["Clarifications (after the researcher reviewed ambiguous documents):"]
        lines += [f"- {x}" for x in defn["clarifications"]]
    if defn["boundary"] or defn["clarifications"]:
        lines.append("When a boundary decision or clarification conflicts with the general lists above, follow the "
                     "boundary decision or clarification (the researcher set them).")
    lines.append("If the title and excerpt do not show that the document is about the topic, EXCLUDE.")
    return "\n".join(lines)


def save_definition(defn, run_dir):
    run_dir = Path(run_dir)
    text = definition_text(defn)
    out = {**defn, "text": text, "sha256": hashlib.sha256(text.encode()).hexdigest()[:12]}
    (run_dir / "definition.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return run_dir / "definition.json"


def resolve(ref):
    """정의ID(runs/ 아래 폴더 이름) 또는 파일 경로 → definition.json 경로."""
    p = Path(ref)
    if p.suffix == ".json" and p.exists():
        return p
    p = ROOT / "runs" / ref / "definition.json"
    if not p.exists():
        sys.exit(f"없음: {p} — 정의ID를 확인하세요.")
    return p


def load_definition_text(ref):
    """다른 단계(agent_collect·screen·C의 파이프라인)가 쓰는 입구: 판정 기준 문장과 출처를 돌려준다."""
    p = resolve(ref)
    d = json.loads(p.read_text(encoding="utf-8"))
    return d["text"], str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)


# ---------------------------------------------------------------- 3. 애매한 문서
def load_pool(collect_id, per_source=POOL_PER_SOURCE, seed=SEED, exclude_ids=()):
    """수집 결과에서 출처마다 무작위로 뽑는다. 판정 입력은 본판정과 같다(뉴스 제목+요약문, 논문 제목+초록, D-A01)."""
    d = ROOT / "data" / collect_id
    pool = []
    for name, cls in (("news.jsonl", "news"), ("papers.jsonl", "paper")):
        docs = [json.loads(l) for l in open(d / name, encoding="utf-8")]
        docs = [x for x in docs if x["doc_id"] not in exclude_ids]
        for x in random.Random(seed).sample(docs, min(per_source, len(docs))):
            news = cls == "news"
            pool.append({"id": x["doc_id"], "cls": cls, "title": x["title"], "date": str(x["date"]),
                         "text": x["trail"] if news else x["abstract"],
                         "link": x["url"] if news else (x.get("doi") or f"https://openalex.org/{x['doc_id']}"),
                         "venue": x.get("section") if news else x.get("venue")})
    return pool


def pick_ambiguous(defn, pool, k=K_AMBIGUOUS, tracer=None, seed=SEED):
    """새 기준으로 판정해 LLM이 '경계'라 한 문서(망설인 문서)를 출처별 반반 고른다. 모자라면 나머지에서 무작위로 채운다."""
    res = judge([{"id": d["id"], "title": d["title"], "text": d["text"]} for d in pool],
                definition=definition_text(defn), tracer=tracer)
    rng = random.Random(seed)
    picked = []
    for cls in ("news", "paper"):
        mine = [d for d in pool if d["cls"] == cls and res.get(d["id"], {}).get("label")]
        border = [d for d in mine if res[d["id"]]["label"] == "borderline"]
        rest = [d for d in mine if res[d["id"]]["label"] != "borderline"]
        rng.shuffle(border)
        rng.shuffle(rest)
        picked += (border + rest)[: k // 2]
    for d in picked:
        d["llm_label"], d["llm_reason"] = res[d["id"]]["label"], res[d["id"]]["reason"]
    counts = {lab: sum(1 for v in res.values() if v.get("label") == lab) for lab in ("relevant", "borderline", "irrelevant")}
    return picked, counts


def write_page(defn, docs, run_id):
    """라벨 페이지(eval/labels_page_template.html 재사용). LLM 판정은 넣지 않는다(기준점 효과 방지, D-016)."""
    page = [{"doc_id": d["id"], "cls": d["cls"], "date": d["date"], "title": d["title"], "text": d["text"],
             "link": d["link"], "venue": d["venue"]} for d in docs]
    meta = {"screen_id": run_id, "round": "definition", "seed": SEED, "n": len(page), "out_name": "definition_user.csv"}
    html = ((ROOT / "eval" / "labels_page_template.html").read_text(encoding="utf-8")
            .replace("__DOCS__", json.dumps(page, ensure_ascii=False).replace("</", "<\\/"))
            .replace("__META__", json.dumps(meta))
            .replace("__DEFINITION__", json.dumps(definition_text(defn)).replace("</", "<\\/")))
    out = ROOT / "data" / run_id / "definition_page.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return out


# ---------------------------------------------------------------- 4. 1회 수정 (LLM)
def revise_definition(defn, marked, tracer=None):
    """marked: [{title, text, llm_label, llm_reason, user_label(0/1), note}] → 수정된 기준(고정). 바꾼 내역을 남긴다."""
    def disagree(m):   # 말뭉치 포함 규칙과 같게: 관련·경계는 포함(D-A06·D-A07)
        return int(m["llm_label"] in ("relevant", "borderline")) != m["user_label"]
    lines = []
    for i, m in enumerate(marked, 1):
        flag = "DISAGREE" if disagree(m) else "agree"
        lines.append(json.dumps({"n": i, "status": flag, "title": m["title"], "excerpt": (m["text"] or "")[:500],
                                 "model_label": m["llm_label"], "model_reason": m["llm_reason"],
                                 "researcher": "relevant" if m["user_label"] else "irrelevant",
                                 "researcher_note": m.get("note", "")}, ensure_ascii=False))
    user = (f"<definition>\n{definition_text(defn)}\n</definition>\n\n"
            f"Note: the corpus INCLUDES documents labelled relevant or borderline.\n\n<documents>\n" + "\n".join(lines) +
            "\n</documents>")
    r = ask_json(REVISE_SYSTEM, user, REVISE_SCHEMA, Revision, "record_revision", "기준 수정안을 기록한다.",
                 tracer=tracer, step="주제 정의 수정")
    new = json.loads(json.dumps(defn))
    applied = []
    for c in r.changes:                       # 코드가 반영: 바꿀 줄이 정확히 있을 때만 교체, 아니면 덧붙임
        target = c.target if c.target in ("include", "exclude", "boundary", "clarifications") else "clarifications"
        if c.action == "replace" and c.old.strip() in new[target]:
            new[target][new[target].index(c.old.strip())] = c.new.strip()
            applied.append({**c.model_dump(), "applied": "replace"})
        else:
            new["clarifications"].append(c.new.strip())
            applied.append({**c.model_dump(), "applied": "add" if c.action == "add" else "add (바꿀 줄을 찾지 못해 덧붙임)"})
    new["revisions"] = defn["revisions"] + [{"summary": r.summary, "changes": applied,
                                             "disagreements": sum(disagree(m) for m in marked), "n_docs": len(marked)}]
    new["frozen"] = True                      # 1회 수정 후 고정 (D-025)
    return new


# ---------------------------------------------------------------- #21 재료: 정답 라벨 문서 판정
def weighted_eval(rows, pred):
    """rows: [{doc_id, document_class, stratum_size, sampled, label}] (층화 표본), pred: {doc_id: 0/1}
    → 출처별 가중 정밀도·재현율(점추정). 가중치 = 층 크기 / 뽑은 수(D-026, D-A04)."""
    out = {}
    for cls in ("news", "paper"):
        rs = [r for r in rows if r["document_class"] == cls and r["doc_id"] in pred]
        w = {r["doc_id"]: int(r["stratum_size"]) / int(r["sampled"]) for r in rs}
        tp = sum(w[r["doc_id"]] for r in rs if pred[r["doc_id"]] and r["label"])
        fp = sum(w[r["doc_id"]] for r in rs if pred[r["doc_id"]] and not r["label"])
        fn = sum(w[r["doc_id"]] for r in rs if not pred[r["doc_id"]] and r["label"])
        prec = tp / (tp + fp) if tp + fp else None
        rec = tp / (tp + fn) if tp + fn else None
        f1 = 2 * prec * rec / (prec + rec) if prec and rec else None
        out[cls] = {k: (round(v, 3) if v is not None else None) for k, v in
                    {"precision": prec, "recall": rec, "f1": f1}.items()} | {"n": len(rs)}
    return out


def label_rows(sfx=""):
    """정답 라벨(사용자 판정 + 수정 내역 반영)과 층 정보."""
    key = {r["doc_id"]: r for r in csv.DictReader(open(ROOT / "eval" / f"labels_key{sfx}.csv", encoding="utf-8"))}
    user = {r["doc_id"]: r for r in csv.DictReader(open(ROOT / "eval" / f"labels_user{sfx}.csv", encoding="utf-8-sig"))}
    rev = ROOT / "eval" / f"labels_revisions{sfx}.csv"
    if rev.exists():
        for r in csv.DictReader(open(rev, encoding="utf-8")):
            user[r["doc_id"]]["label"] = r["new_label"]
    return [{**key[k], "label": int(user[k]["label"])} for k in key]


# ---------------------------------------------------------------- 터미널 명령
def ask_terminal(draft):
    print("\n경계 질문 — 번호를 고르세요 (Enter = 추천 보기)\n")
    answers = {}
    for q in draft["questions"]:
        print(f"[{q['id']}] {q['question']}\n     ({q['why']})")
        for o in q["options"]:
            star = "  ← 추천" if o["id"] == q["recommended"] else ""
            print(f"   {o['id']}) {o['label']}{star}")
        while True:
            a = input("   답: ").strip().lower()
            if a == "" or a in {o["id"] for o in q["options"]}:
                answers[q["id"]] = a or q["recommended"]
                break
            print("   보기 중에서 골라 주세요.")
        print()
    return answers


def show(defn_path):
    d = json.loads(Path(defn_path).read_text(encoding="utf-8"))
    print(f"주제: {d['topic']}  (고정: {d['frozen']}, 해시 {d['sha256']})")
    for qid, a in d["answers"].items():
        print(f"  {qid} {a['question']}\n     → {a['label']}{' (추천 보기 그대로)' if a['default'] else ''}")
    print("\n" + d["text"])


def summary_merge(tr):
    """이어서 실행한 단계의 시간·비용을 같은 정의 실행의 summary.json에 더한다."""
    p = tr.dir / "summary.json"
    old = json.loads(p.read_text()) if p.exists() else {"api_calls": {}, "cost_usd": 0.0, "total_sec": 0}
    calls = dict(old["api_calls"])
    for k, v in tr.calls.items():
        calls[k] = calls.get(k, 0) + v
    s = {"run_id": tr.run_id, "total_sec": round(old["total_sec"] + time.time() - tr.t0, 1), "api_calls": calls,
         "cost_usd": round(old["cost_usd"] + tr.cost_usd, 6)}
    p.write_text(json.dumps(s, ensure_ascii=False, indent=2))
    return s


def reopen(run_id):
    """기존 정의 실행 폴더에 이어서 기록하는 트레이서 (공용 tracing.py는 그대로)."""
    tr = Tracer.__new__(Tracer)
    tr.run_id, tr.dir = run_id, ROOT / "runs" / run_id
    if not tr.dir.exists():
        sys.exit(f"없음: runs/{run_id}/")
    tr.path, tr.calls, tr.cost_usd, tr.t0 = tr.dir / "trace.jsonl", {}, 0.0, time.time()
    return tr


def main():
    ap = argparse.ArgumentParser(description="주제 정의 단계 (#20)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("fast", "draft", "full"):
        p = sub.add_parser(name)
        p.add_argument("topic")
        p.add_argument("--questions", type=int, default=N_QUESTIONS)
        if name == "fast":
            p.add_argument("--defaults", action="store_true", help="답하지 않고 추천 보기로")
        if name == "full":
            p.add_argument("--collect", required=True, help="애매한 문서를 찾을 수집 ID")
            p.add_argument("--k", type=int, default=K_AMBIGUOUS)
    p = sub.add_parser("apply")
    p.add_argument("run_id")
    p.add_argument("--answers", default="{}", help='JSON, 예: {"q1":"a","q2":"b"}')
    p = sub.add_parser("revise")
    p.add_argument("run_id")
    p.add_argument("--labels", help="라벨 CSV (기본: data/<정의ID>/definition_user.csv)")
    p = sub.add_parser("show")
    p.add_argument("run_id")
    p = sub.add_parser("eval-labels")
    p.add_argument("run_id")
    p.add_argument("--collect", help="정답 라벨 문서의 수집 ID (기본: 긴 경로에서 쓴 수집 ID)")
    a = ap.parse_args()

    if a.cmd in ("fast", "draft", "full"):
        tr = Tracer("definition")
        t0 = time.time()
        d = draft_definition(a.topic, a.questions, tracer=tr)
        tr.save("draft", d)
        print(f"정의 ID: {tr.run_id} · 초안 {time.time() - t0:.1f}초 · 질문 {len(d['questions'])}개")
        if a.cmd == "draft":
            tr.summary()
            print(f"질문: runs/{tr.run_id}/draft.json → 답을 받아 apply로")
            return
        answers = {} if getattr(a, "defaults", False) else ask_terminal(d)
        defn = apply_answers(d, answers)
        if a.cmd == "fast":
            defn["frozen"] = True             # 짧은 경로: 답 반영으로 확정 (D-032)
            path = save_definition(defn, tr.dir)
            s = tr.summary()
            print(f"\n확정: {path.relative_to(ROOT)} · 총 {s['total_sec']}초, 비용 ${s['cost_usd']}")
            print(f"다음: python src/agent_collect.py \"{a.topic}\" --definition {tr.run_id}")
            return
        # full: 애매한 문서
        used = {r["doc_id"] for f in (ROOT / "eval").glob("labels_key*.csv")
                for r in csv.DictReader(open(f, encoding="utf-8"))}   # 정답 라벨 문서는 빼고(#21 평가를 깨끗하게)
        pool = load_pool(a.collect, exclude_ids=used)
        print(f"\n애매한 문서 찾기: {len(pool)}건 판정 중 (정답 라벨 문서 {len(used)}건 제외)")
        picked, counts = pick_ambiguous(defn, pool, a.k, tracer=tr)
        save_definition(defn, tr.dir)
        tr.save("ambiguous", {"collect_id": a.collect, "pool": len(pool), "pool_judgments": counts,
                              "docs": [{"doc_id": x["id"], "cls": x["cls"], "llm_label": x["llm_label"],
                                        "llm_reason": x["llm_reason"]} for x in picked]})
        (ROOT / "data" / tr.run_id).mkdir(parents=True, exist_ok=True)
        (ROOT / "data" / tr.run_id / "ambiguous_docs.json").write_text(json.dumps(picked, ensure_ascii=False), encoding="utf-8")
        page = write_page(defn, picked, tr.run_id)
        s = tr.summary()
        print(f"  판정 결과 {counts} → {len(picked)}건 골라 라벨 페이지로 (경계 우선)")
        print(f"\n총 {s['total_sec']}초, 비용 ${s['cost_usd']}")
        print(f"다음:\n  open {page.relative_to(ROOT)}\n  (판정 후 CSV 내려받기 → mv ~/Downloads/definition_user.csv data/{tr.run_id}/)\n"
              f"  python src/definition.py revise {tr.run_id}")
        return

    if a.cmd == "apply":
        d = json.loads((ROOT / "runs" / a.run_id / "draft.json").read_text(encoding="utf-8"))
        defn = apply_answers(d, json.loads(a.answers))
        defn["frozen"] = True
        path = save_definition(defn, ROOT / "runs" / a.run_id)
        print(path.relative_to(ROOT))
        return

    if a.cmd == "revise":
        tr = reopen(a.run_id)
        defn = json.loads((tr.dir / "definition.json").read_text(encoding="utf-8"))
        if defn["frozen"]:
            sys.exit("이미 고정된 기준이에요(수정은 1회, D-025).")
        docs = {d["id"]: d for d in json.loads((ROOT / "data" / a.run_id / "ambiguous_docs.json").read_text(encoding="utf-8"))}
        lab = Path(a.labels) if a.labels else ROOT / "data" / a.run_id / "definition_user.csv"
        rows = [r for r in csv.DictReader(open(lab, encoding="utf-8-sig")) if r["label"] != ""]
        marked = [{**docs[r["doc_id"]], "user_label": int(r["label"]), "note": r["note"]} for r in rows if r["doc_id"] in docs]
        new = revise_definition(defn, marked, tracer=tr)
        save_definition(new, tr.dir)
        s = summary_merge(tr)
        rv = new["revisions"][-1]
        print(f"엇갈린 문서 {rv['disagreements']}/{rv['n_docs']}건 → 수정 {len(rv['changes'])}건 반영, 기준 고정\n{rv['summary']}")
        for c in rv["changes"]:
            print(f"  [{c['applied']}] {c['new']}\n      ({c['reason']})")
        print(f"\n비용 누계 ${s['cost_usd']}\n다음: python src/agent_collect.py \"{new['topic']}\" --definition {a.run_id}")
        return

    if a.cmd == "show":
        show(resolve(a.run_id))
        return

    if a.cmd == "eval-labels":
        tr = reopen(a.run_id)
        text, _ = load_definition_text(a.run_id)
        amb = tr.dir / "ambiguous.json"
        collect = a.collect or (json.loads(amb.read_text())["collect_id"] if amb.exists() else None)
        if not collect:
            sys.exit("--collect <수집ID>를 주세요.")
        sets = {"v1": label_rows(""), "v3": label_rows("_v3")}
        ids = {r["doc_id"] for rows in sets.values() for r in rows}
        docs = []
        for name, cls in (("news.jsonl", "news"), ("papers.jsonl", "paper")):
            for l in open(ROOT / "data" / collect / name, encoding="utf-8"):
                x = json.loads(l)
                if x["doc_id"] in ids:   # 판정 입력은 본판정과 같게(D-A01)
                    docs.append({"id": x["doc_id"], "title": x["title"], "text": x["trail"] if cls == "news" else x["abstract"]})
        print(f"정답 라벨 문서 {len(docs)}건을 이 기준으로 판정 중")
        res = judge(docs, definition=text, tracer=tr)
        tr.save("labels_judgments", {"collect_id": collect, "definition_sha256": json.loads((tr.dir / "definition.json").read_text())["sha256"],
                                     "judgments": {k: {"label": v["label"], "reason": v["reason"]} for k, v in res.items()}})
        rows = sets["v1"]
        strict = {k: int(v["label"] == "relevant") for k, v in res.items() if v["label"]}
        loose = {k: int(v["label"] in ("relevant", "borderline")) for k, v in res.items() if v["label"]}
        manual = {r["doc_id"]: int(r["llm_relevant"]) for r in rows}      # 수작업 기준 1판 판정(층을 정한 판정)
        result = {"labels": "1차 100건(고친 라벨), 층화 가중 점추정 — 구간은 D(#21)가 계산",
                  "manual_v1": weighted_eval(rows, manual),
                  "auto_relevant_only": weighted_eval(rows, strict),
                  "auto_relevant_or_borderline": weighted_eval(rows, loose),
                  "auto_label_counts": {lab: sum(1 for v in res.values() if v["label"] == lab)
                                        for lab in ("relevant", "borderline", "irrelevant")}}
        tr.save("labels_eval", result)
        s = summary_merge(tr)
        print(f"판정 {result['auto_label_counts']} · 비용 누계 ${s['cost_usd']}")
        print("\n1차 100건 가중 점추정 (정밀도 / 재현율 / F1)")
        for name, key_ in (("수작업 기준 1판", "manual_v1"), ("자동 기준, 관련만", "auto_relevant_only"),
                           ("자동 기준, 관련+경계", "auto_relevant_or_borderline")):
            r = result[key_]
            print(f"  {name:16s} 뉴스 {r['news']['precision']} / {r['news']['recall']} / {r['news']['f1']}   "
                  f"논문 {r['paper']['precision']} / {r['paper']['recall']} / {r['paper']['f1']}")
        print(f"기록: runs/{a.run_id}/labels_judgments.json, labels_eval.json")


if __name__ == "__main__":
    main()
