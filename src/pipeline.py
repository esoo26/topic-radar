"""통합 실행 (#18a): 주제 하나를 넣으면 수집 계획부터 토픽 결과까지 한 번에 돌린다.

맥에서 실행:
  python src/pipeline.py run "기후변화"                       # 실시간 모드(기본): 주제 정의(질문 답하기)부터 상한 적용
  python src/pipeline.py run "기후변화" --definition <정의ID>  # 이미 확정한 판정 기준으로
  python src/pipeline.py run "AI와 노동" --mode full          # 상한 없이 (사례 주제는 relevance.AI_LABOUR_DEFINITION)
  python src/pipeline.py run "기후변화" --dry-run             # API 호출 없이 흐름만 시험
  python src/pipeline.py register "AI와 노동" --agent-collect ID --collect ID --screen ID --topics ID   # 이미 돌린 단계 묶기
  python src/pipeline.py list                                                        # 실행 묶음 목록

단계 (Agentic Workflow: 순서는 코드가 정하고, 단계 안의 판단만 LLM이 한다 — D-004)
  0 주제 정의  src/definition.py fast (A, #20): LLM 초안 + 경계 질문 → 사람이 답 → 판정 기준 확정 (Human-in-the-loop)
              --definition <정의ID>가 있으면 그것을 쓰고, 사례 주제 'AI와 노동'은 relevance.AI_LABOUR_DEFINITION
  1 수집 계획  src/agent_collect.py (ReAct 루프) → 사람이 출처별 회차 승인 (Human-in-the-loop)
  ─ 점검     승인된 검색식의 예상 가디언 호출 수 vs 오늘 남은 호출 수 (실행 가드레일, 공유 한도 하루 500회)
  2 본수집    src/collect.py
  3 판정     src/screen.py (실시간 모드는 판정할 문서 수에 상한: 무작위 추출, 시드 고정)
  4 토픽     src/topics.py run (B) → 토픽·이름·기간 비교·인사이트

기록: runs/<실행ID>-pipeline/ 에 manifest.json(데이터 약속 5절 (5)), trace.jsonl, summary.json, definition.txt.
화면(web/)은 manifest를 읽어 실행을 고르고, 실행 중이면 current_stage와 trace로 진행을 보여 준다.

A·B 단계는 공식 입구로 부른다: 판정 기준(--definition 정의ID), ReAct 최대 회차(--rounds).
공식 인자가 아직 없는 것만 실행할 때 바꿔 끼운다(아래 '설정 주입'): 논문 추출 수, 판정할 뉴스 상한, 승인 방식(자동·미리 정한 답).
"""
import argparse
import json
import math
import os
import random
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tracing                     # noqa: E402
from tracing import ROOT, Tracer, redact   # noqa: E402

STAGES = ["definition", "agent_collect", "collect", "screen", "topics"]
STAGE_NAMES = {"definition": "주제 정의", "agent_collect": "수집 계획", "check": "가디언 한도 점검",
               "collect": "본수집", "screen": "관련성 판정", "topics": "하위 주제 찾기"}
# 실시간 모드 기본값 (D-032: 10분 이내 목표). 12/14 밤 통합 실행에서 시간을 재고 다시 정한다.
LIVE = {"react_rounds": 2, "news": 1500, "papers": 800}     # ReAct 수정 1회(D-033) = 최대 2회차
FULL = {"react_rounds": 3, "news": None, "papers": 1500}
GUARDIAN_PAGE = 200
SEED = 42


# ---------- 실행 묶음 목록 (manifest) ----------

class Manifest:
    def __init__(self, path, data):
        self.path, self.data = Path(path), data
        self.write()

    def set(self, **kw):
        self.data.update(kw)
        self.data["updated"] = now()
        self.write()

    def stage(self, name, run_id):
        self.data["stages"][name] = run_id
        self.set()

    def write(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)        # 화면이 쓰다 만 파일을 읽지 않게 한 번에 바꾼다


def now():
    return datetime.now().isoformat(timespec="seconds")


def new_tracer():
    """실행 묶음 기록 폴더. 실행 ID가 초 단위라 같은 초에 두 번 시작하면 겹치므로, 이미 묶음이 있으면 1초 기다린다."""
    while True:
        tr = Tracer("pipeline")
        if not (tr.dir / "manifest.json").exists():
            return tr
        time.sleep(1)


def new_manifest(tr, topic, mode, caps):
    return Manifest(tr.dir / "manifest.json", {
        "run_id": tr.run_id, "topic": topic, "created": now(), "updated": now(), "mode": mode,
        "status": "running", "current_stage": None, "caps": caps, "definition": None,
        "stages": {k: None for k in STAGES}, "stage_sec": {}, "error": None})


# ---------- 각 단계가 만든 실행 ID 알아내기 ----------
# A·B의 단계 함수는 실행 ID를 돌려주지 않는다. 모두 tracing.Tracer로 기록하므로,
# Tracer가 만들어질 때마다 그 ID를 받아 적어 두면 어느 단계가 어떤 폴더에 기록했는지 알 수 있다.
CREATED = []
_orig_init = Tracer.__init__


def _recording_init(self, label):
    _orig_init(self, label)
    CREATED.append((label, self.run_id))


Tracer.__init__ = _recording_init


def last_created(label):
    ids = [r for l, r in CREATED if l == label]
    if not ids:
        raise RuntimeError(f"'{label}' 단계의 기록 폴더를 찾지 못했어요")
    return ids[-1]


# ---------- 단계 실행 틀 ----------

def run_stage(m, tr, key, fn):
    """단계 하나를 실행하고 시간·결과를 manifest와 파이프라인 trace에 남긴다."""
    m.set(current_stage=key)
    print(f"\n━━ [{STAGE_NAMES[key]}] ━━")
    t = time.time()
    out = fn()
    sec = round(time.time() - t, 1)
    m.data["stage_sec"][key] = sec
    m.set()
    tr.log(STAGE_NAMES[key], "pipeline", key, out if isinstance(out, dict) else {"결과": "완료"}, sec * 1000)
    return out


# ---------- 0 주제 정의 ----------

def is_case_topic(topic):
    return topic.replace(" ", "") in ("AI와노동", "AIandlabour", "AIandlabor")


def def_path(ref):
    """정의ID 또는 경로 → 저장소 기준 definition.json 경로 (manifest의 definition 칸)."""
    import definition
    p = definition.resolve(ref)
    return str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)


def get_definition(topic, ref, approve):
    """판정 기준을 정한다. 돌려주는 값: (정의ID 또는 경로, 기준 문장). 사례 주제는 (None, AI_LABOUR_DEFINITION)."""
    import definition
    if ref:
        text, where = definition.load_definition_text(ref)
        print(f"  이미 확정한 기준: {where}")
        return ref, text
    if is_case_topic(topic):
        from relevance import AI_LABOUR_DEFINITION
        print("  사례 주제: relevance.AI_LABOUR_DEFINITION (사람이 다듬은 기준, D-014~D-A05)")
        return None, AI_LABOUR_DEFINITION
    # 짧은 경로 (A의 definition.py fast): 초안·경계 질문(LLM) → 사람이 답(터미널) → 기준 확정
    argv = sys.argv
    sys.argv = ["definition.py", "fast", topic] + ([] if approve == "ask" else ["--defaults"])
    try:
        definition.main()
    finally:
        sys.argv = argv
    def_id = last_created("definition")
    return def_id, definition.load_definition_text(def_id)[0]


# ---------- 설정 주입 (A 단계 파일을 고치지 않고 이번 실행에만 적용) ----------

def inject(caps, approve):
    import agent_collect
    import collect
    import screen

    # 논문 무작위 추출 수 (collect.py에 아직 인자가 없어 이번 실행에만 바꾼다)
    collect.PAPER_SAMPLE = caps["papers"]
    # 판정 문서 상한: 본수집 결과에서 무작위로(시드 고정) 뽑아 판정한다. 비중은 무작위 표본이라 편향 없이 추정된다.
    orig_load = screen.load

    def capped_load(collect_id):
        news, papers = orig_load(collect_id)
        if caps["news"] and len(news) > caps["news"]:
            print(f"  [상한] 뉴스 {len(news):,}건 중 {caps['news']:,}건을 무작위로 판정합니다")
            news = random.Random(SEED).sample(news, caps["news"])
        return news, papers
    screen.load = capped_load
    # 승인 방식: ask = 터미널에서 사람이 입력 / auto = 마지막 회차(시험용) / "1 2" = 미리 정한 답
    if approve != "ask":
        def answer(prompt=""):
            if approve == "auto":
                print(prompt + "(자동 승인: 마지막 회차 — 시험용)")
                return _auto_choice(last_created("agent-collect"), str(caps["react_rounds"]))
            print(prompt + approve + "  (미리 정한 답)")
            return approve
        agent_collect.input = answer         # agent_collect 안의 input()만 바꾼다
    return agent_collect, collect, screen


def _auto_choice(run_id, fallback):
    """자동 승인: 기록된 마지막 회차를 두 출처 모두 고른다 (시험용, 실제 시연에서는 사람이 고른다)."""
    try:
        h = json.loads((ROOT / "runs" / run_id / "agent_collect.json").read_text(encoding="utf-8"))["history"]
        r = str(h[-1]["round"])
        return f"{r} {r}"
    except Exception:   # agent_collect.json은 승인 직전에 저장된다. 못 읽으면 최대 회차로
        return f"{fallback} {fallback}"


# ---------- 점검: 가디언 호출 수 ----------

def guardian_check(ac_id, budget):
    """승인된 회차의 연도별 건수로 본수집에 필요한 가디언 호출 수를 미리 계산하고, 오늘 남은 횟수와 비교한다."""
    d = ROOT / "runs" / ac_id
    ap = json.loads((d / "approval.json").read_text(encoding="utf-8"))
    hist = {str(o["round"]): o for o in json.loads((d / "agent_collect.json").read_text(encoding="utf-8"))["history"]}
    src = hist[str(ap["news_round"])]["sources"]
    n_full = sum(src.get("news_full", {}).get("by_year", {}).values())
    n_tag = sum(src.get("news_tag", {}).get("by_year", {}).values()) if ap["queries"].get("news_tag") else 0
    need = math.ceil(n_full / GUARDIAN_PAGE) + (math.ceil(n_tag / GUARDIAN_PAGE) if n_tag else 0)
    from tools import _guardian_get, guardian_params
    _, left = _guardian_get({**guardian_params("test"), "page-size": 1})
    out = {"뉴스 예상 건수": n_full + n_tag, "예상 호출": need, "오늘 남은 호출": left, "상한": budget}
    print(f"  뉴스 예상 {n_full + n_tag:,}건 → 가디언 약 {need}회 필요, 오늘 남은 {left}회 (이번 실행 상한 {budget}회)")
    if need > budget:
        raise RuntimeError(f"본수집에 가디언 약 {need}회가 필요해 이번 실행 상한({budget}회)을 넘어요. "
                           f"검색식을 좁히거나 --max-guardian-calls를 올리세요 (하루 500회 공유, D-003).")
    if left >= 0 and need + 10 > left:
        raise RuntimeError(f"오늘 남은 가디언 호출({left}회)이 부족해요 (필요 약 {need}회 + 여유 10회).")
    return out


# ---------- run ----------

def cmd_run(a):
    caps = dict(LIVE if a.mode == "live" else FULL)
    for k, v in (("news", a.news_cap), ("papers", a.paper_cap), ("react_rounds", a.rounds)):
        if v is not None:
            caps[k] = (v or None) if k == "news" else v
    tr = new_tracer()
    m = new_manifest(tr, a.topic, "live" if a.mode == "live" else "full", caps)
    m.set(approval=a.approve, dry_run=a.dry_run)
    print(f"실행 묶음: {tr.run_id} · 주제: {a.topic} · 모드: {a.mode} · 상한 {caps}"
          + (" · 시험(dry-run)" if a.dry_run else ""))
    try:
        if a.dry_run:
            return dry_run(m, tr, a)
        def_id, def_text = run_stage(m, tr, "definition", lambda: get_definition(a.topic, a.definition, a.approve))
        (tr.dir / "definition.txt").write_text(def_text, encoding="utf-8")   # 이번 실행이 쓴 기준 문장 (기록용)
        # 데이터 약속 (5): definition = 승인된 판정 기준 경로 (A의 정의 단계 결과 runs/<정의ID>/definition.json)
        m.set(definition=def_path(def_id) if def_id else "relevance.AI_LABOUR_DEFINITION")
        if def_id:
            m.stage("definition", Path(def_path(def_id)).parent.name)   # 정의 단계 실행 ID (실행 기록 이어 붙이기용)

        agent_collect, collect, screen = inject(caps, a.approve)
        import topics

        run_stage(m, tr, "agent_collect", lambda: agent_collect.run(a.topic, def_id, caps["react_rounds"]))
        ac = last_created("agent-collect")
        m.stage("agent_collect", ac)
        ap = json.loads((ROOT / "runs" / ac / "approval.json").read_text(encoding="utf-8"))
        if not ap.get("approved"):
            raise RuntimeError("검색 조건이 승인되지 않아 멈춥니다.")
        m.set(approved_rounds={"news": ap["news_round"], "papers": ap["paper_round"]})

        m.set(guardian=run_stage(m, tr, "check", lambda: guardian_check(ac, a.max_guardian_calls)))

        run_stage(m, tr, "collect", lambda: collect.main(ac))
        co = last_created("collect")
        m.stage("collect", co)

        def do_screen():
            argv = sys.argv
            sys.argv = ["screen.py", co, "--workers", str(a.workers)] + (["--definition", def_id] if def_id else [])
            try:
                screen.main()
            finally:
                sys.argv = argv
        run_stage(m, tr, "screen", do_screen)
        sc = last_created("screen")
        m.stage("screen", sc)
        corpus = ROOT / "data" / sc / "corpus.jsonl"
        if not corpus.exists():
            raise RuntimeError(f"판정이 끝나지 않아 말뭉치가 없어요. 이어서: python src/screen.py {co} --resume {sc}")

        run_stage(m, tr, "topics", lambda: topics.cmd_run(str(corpus.relative_to(ROOT)), a.topic))
        tp = last_created("topics")
        m.stage("topics", tp)

        m.set(status="done", current_stage=None)
        s = tr.summary()
        print(f"\n완료: {tr.run_id} · 총 {s['total_sec']}초 · 단계별 {m.data['stage_sec']}")
        print(f"화면: python web/app.py → http://127.0.0.1:5001/analysis?run={tr.run_id}")
    except (Exception, KeyboardInterrupt, SystemExit) as e:
        msg = "사용자가 중단했어요" if isinstance(e, KeyboardInterrupt) else redact(str(e))
        m.set(status="failed", error=msg)
        tr.summary()
        print(f"\n실패: {msg}\n기록: runs/{tr.run_id}/manifest.json")
        if not isinstance(e, (KeyboardInterrupt, SystemExit)):
            traceback.print_exc()
        sys.exit(1)


def dry_run(m, tr, a):
    """API를 부르지 않고 단계 흐름만 시험한다: 단계마다 잠깐 기다린 뒤 이미 있는 실행 ID를 적는다 (화면 시험용)."""
    pre = {"agent_collect": "20261212-185647-agent-collect", "collect": "20261212-194856-collect",
           "screen": "20261213-163109-screen", "topics": "20261214-100333-topics"}
    m.set(definition="(시험)")
    for key in ("definition", "agent_collect", "check", "collect", "screen", "topics"):
        run_stage(m, tr, key, lambda: time.sleep(a.dry_sec) or {"시험": "API 호출 없음"})
        if key in pre:
            m.stage(key, pre[key])
    m.set(status="done", current_stage=None)
    tr.summary()
    print(f"\n시험 완료: {tr.run_id} (단계 ID는 주제 A의 기존 실행을 빌려 적음)")


# ---------- register / list ----------

def cmd_register(a):
    """이미 돌린 단계들을 묶음으로 등록한다. --from <묶음ID>면 그 묶음의 단계·기준·상한·시간을 그대로 옮긴다(백업용)."""
    src = None
    if a.from_run:
        p = ROOT / "runs" / a.from_run / "manifest.json"
        if not p.exists():
            raise SystemExit(f"없음: {p}")
        src = json.loads(p.read_text(encoding="utf-8"))
        if src.get("status") != "done":
            raise SystemExit(f"{a.from_run}은 끝나지 않은 실행이에요 (status={src.get('status')})")
        stages = dict(src["stages"])
        if a.topics:                                  # 토픽 단계만 다시 돌린 판으로 바꿀 때 (예: B의 고친 이름·인사이트)
            stages["topics"] = a.topics
        topic = a.topic or src["topic"]
    else:
        if not (a.topic and a.agent_collect and a.collect and a.screen and a.topics):
            raise SystemExit("주제와 --agent-collect --collect --screen --topics를 모두 주거나, --from <묶음ID>를 주세요.")
        stages = {"agent_collect": a.agent_collect, "collect": a.collect, "screen": a.screen, "topics": a.topics}
        topic = a.topic
    for k, v in stages.items():
        if v and not (ROOT / "runs" / v).exists():
            raise SystemExit(f"없음: runs/{v} ({k})")
    tr = new_tracer()
    m = new_manifest(tr, topic, a.mode, (src or {}).get("caps") or {"news": None, "papers": None, "react_rounds": None})
    m.data["stages"] = {k: stages.get(k) for k in STAGES}
    if src:
        (tr.dir / "definition.txt").write_text((ROOT / "runs" / a.from_run / "definition.txt").read_text(encoding="utf-8")
                                              if (ROOT / "runs" / a.from_run / "definition.txt").exists() else "", encoding="utf-8")
        m.set(status="done", definition=src.get("definition"), source_run=a.from_run, stage_sec=src.get("stage_sec", {}),
              approved_rounds=src.get("approved_rounds"), guardian=src.get("guardian"))
    else:
        ac = json.loads((ROOT / "runs" / stages["agent_collect"] / "agent_collect.json").read_text(encoding="utf-8"))
        (tr.dir / "definition.txt").write_text(ac.get("definition", ""), encoding="utf-8")
        m.set(status="done", definition=f"runs/{tr.run_id}/definition.txt", definition_source="agent_collect.json")
    tr.log("묶기", "pipeline", f"이미 돌린 단계 묶기 ({a.mode})", {**m.data["stages"], "원본 묶음": a.from_run}, 0)
    tr.summary()
    print(f"묶음: {tr.run_id} ({a.mode}) → {m.data['stages']}")


def manifests():
    out = []
    for p in sorted((ROOT / "runs").glob("*-pipeline/manifest.json")):
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            continue
    return out


def cmd_list(_):
    for d in manifests():
        print(f"{d['run_id']}  {d['status']:8s} {d['mode']:12s} {d['topic']}  topics={d['stages'].get('topics')}")


def main():
    ap = argparse.ArgumentParser(description="토픽 레이더 통합 실행 (#18a)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="주제 하나를 처음부터 끝까지")
    r.add_argument("topic")
    r.add_argument("--mode", choices=["live", "full"], default="live", help="live = 실시간 상한 적용(기본), full = 상한 없음")
    r.add_argument("--definition", help="주제 정의 단계(#20)에서 확정한 정의ID (없으면 이번에 질문에 답해 정함)")
    r.add_argument("--approve", default="ask", help='사람 승인: ask(터미널에서 답, 기본) / auto(추천 보기·마지막 회차, 시험용) / "1 2"(검색 조건 회차를 미리 정함)')
    r.add_argument("--news-cap", type=int, help="판정할 뉴스 상한 (0 = 상한 없음)")
    r.add_argument("--paper-cap", type=int, help="무작위로 뽑을 논문 수")
    r.add_argument("--rounds", type=int, help="ReAct 최대 회차")
    r.add_argument("--workers", type=int, default=6, help="판정 동시 묶음 수")
    r.add_argument("--max-guardian-calls", type=int, default=120, help="본수집 가디언 호출 상한")
    r.add_argument("--dry-run", action="store_true", help="API 호출 없이 흐름만 시험")
    r.add_argument("--dry-sec", type=float, default=2.0)
    r.set_defaults(fn=cmd_run)
    g = sub.add_parser("register", help="이미 돌린 단계 실행 ID들을 묶음으로 등록")
    g.add_argument("topic", nargs="?")
    g.add_argument("--from", dest="from_run", help="이미 끝난 실행 묶음 ID: 그 단계들을 그대로 묶는다 (백업)")
    for k in ("--agent-collect", "--collect", "--screen", "--topics"):
        g.add_argument(k)
    g.add_argument("--mode", choices=["precomputed", "backup"], default="precomputed")
    g.set_defaults(fn=cmd_register)
    sub.add_parser("list").set_defaults(fn=cmd_list)
    a = ap.parse_args()
    os.chdir(ROOT)            # 단계 파일들이 data/, runs/ 상대 경로를 쓰므로 저장소 폴더에서 실행
    a.fn(a)


if __name__ == "__main__":
    main()
