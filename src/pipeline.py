"""통합 실행 (#18a): 주제 하나를 넣으면 수집 계획부터 토픽 결과까지 한 번에 돌린다.

맥에서 실행:
  python src/pipeline.py run "기후변화"                       # 실시간 모드(기본): 주제 정의(질문 답하기)부터 상한 적용
  python src/pipeline.py run "기후변화" --definition <정의ID>  # 이미 확정한 판정 기준으로
  python src/pipeline.py run "AI와 노동" --mode full          # 상한 없이 (사례 주제는 relevance.AI_LABOUR_DEFINITION)
  python src/pipeline.py run "기후변화" --dry-run             # 사전 점검 + 흐름만 시험 (데모 전 확인용, 가디언 1회)
  python src/pipeline.py run "기후변화" --definition <정의ID> --approve rule   # 웹과 같은 무인 실행 (D-034)
  python src/pipeline.py register "AI와 노동" --agent-collect ID --collect ID --screen ID --topics ID   # 이미 돌린 단계 묶기
  python src/pipeline.py list                                                        # 실행 묶음 목록

단계 (Agentic Workflow: 순서는 코드가 정하고, 단계 안의 판단만 LLM이 한다 — D-004)
  0 주제 정의  src/definition.py fast (A, #20): LLM 초안 + 경계 질문 → 사람이 답 → 판정 기준 확정 (Human-in-the-loop)
              --definition <정의ID>가 있으면 그것을 쓰고, 사례 주제 'AI와 노동'은 relevance.AI_LABOUR_DEFINITION
  ─ 사전 점검  가상환경·패키지·키·판정 기준·임베딩 모델·가디언 남은 호출 (API를 쓰기 전에, 실패하면 멈춤)
  1 수집 계획  src/agent_collect.py (ReAct 루프) → 출처별 회차 선택: 터미널(ask) 또는 판단 기준으로 자동(rule, D-034)
  ─ 점검     승인된 검색식의 예상 가디언 호출 수 vs 오늘 남은 호출 수 (실행 가드레일, 공유 한도 하루 500회)
  2 본수집    src/collect.py  (실시간 모드: 연도별 비례 배분 + 무작위 쪽 추출로 뉴스 목표 건수만, #24·D-A09)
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
STAGE_NAMES = {"preflight": "사전 점검", "definition": "주제 정의", "agent_collect": "수집 계획", "check": "규모·가디언 점검",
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
LIVE_MANIFEST = []          # 실행 중인 묶음: 단계가 기록 폴더를 만드는 즉시 manifest의 dirs에 적어 화면이 진행을 읽게 한다
_orig_init = Tracer.__init__


def _recording_init(self, label):
    _orig_init(self, label)
    CREATED.append((label, self.run_id))
    if LIVE_MANIFEST and label != "pipeline":
        m = LIVE_MANIFEST[0]
        m.data.setdefault("dirs", {})[label] = self.run_id
        m.set()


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


# ---------- 사전 점검 (preflight): API를 쓰기 전에 실행 환경을 확인한다 (실행 가드레일) ----------
# 12/14 첫 시도는 .venv를 켜지 않아 langdetect가 없었는데, 가디언을 9회 쓴 뒤에야 알았다. 그래서 시작 직후 먼저 본다.
PACKAGES = ["langdetect", "anthropic", "requests", "pydantic", "dotenv", "pandas", "numpy",
            "bertopic", "sentence_transformers", "umap", "hdbscan"]
KEYS = ["GUARDIAN_API_KEY", "OPENALEX_API_KEY", "ANTHROPIC_API_KEY", "LLM_MODEL"]
EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
LOOP_GUARDIAN = 40          # 수집 계획(ReAct 2회차)에서 쓰는 가디언 호출 어림값 (12/14 실행: 33회)


class PreflightError(RuntimeError):
    pass


def preflight(definition_ref, max_guardian_calls, check_guardian=True):
    """하나라도 실패하면 멈추고 고치는 방법을 알려 준다. 가디언 점검(호출 1회)만 네트워크를 쓴다."""
    import importlib
    problems, ok = [], {}
    venv = ROOT / ".venv"
    if str(venv) not in sys.prefix:
        problems.append(f"프로젝트 가상환경이 아닌 파이썬으로 실행 중이에요 ({sys.prefix}).\n"
                        f"    → cd {ROOT} && source .venv/bin/activate 후 다시 실행하세요.")
    ok["파이썬"] = sys.prefix
    missing = []
    for name in PACKAGES:
        try:
            importlib.import_module(name)
        except Exception as e:      # 설치 안 됨 또는 불러오다 실패
            missing.append(f"{name} ({type(e).__name__})")
    if missing:
        problems.append("패키지를 불러오지 못했어요: " + ", ".join(missing) + "\n    → pip install -r requirements.txt")
    ok["패키지"] = f"{len(PACKAGES) - len(missing)}/{len(PACKAGES)}"
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except Exception:
        pass
    no_keys = [k for k in KEYS if not os.getenv(k)]
    if no_keys:
        problems.append("`.env`에 값이 없어요: " + ", ".join(no_keys))
    ok["키"] = f"{len(KEYS) - len(no_keys)}/{len(KEYS)}"   # 값은 기록하지 않는다
    if definition_ref:
        if not (Path(definition_ref).suffix == ".json" and Path(definition_ref).exists()) and \
           not (ROOT / "runs" / definition_ref / "definition.json").exists():
            problems.append(f"판정 기준이 없어요: runs/{definition_ref}/definition.json")
        ok["판정 기준"] = definition_ref
    try:
        from huggingface_hub import try_to_load_from_cache
        cached = try_to_load_from_cache(EMBED_MODEL, "config.json")
        if not isinstance(cached, str):
            problems.append(f"임베딩 모델이 이 컴퓨터에 없어요(실행 중 내려받으면 느림).\n    → python -c \"from sentence_transformers "
                            f"import SentenceTransformer; SentenceTransformer('{EMBED_MODEL}')\" 로 한 번 받아 두세요.")
        ok["임베딩 모델"] = "있음" if isinstance(cached, str) else "없음"
    except Exception as e:
        problems.append(f"임베딩 모델 확인 실패: {type(e).__name__}")
    if check_guardian and not problems:        # 앞이 다 통과했을 때만 가디언을 부른다 (호출 1회)
        need = LOOP_GUARDIAN + max_guardian_calls
        try:
            from tools import _guardian_get, guardian_params
            _, left = _guardian_get({**guardian_params("test"), "page-size": 1})
            ok["가디언 남은 호출"] = left
            if 0 <= left < need:
                problems.append(f"오늘 남은 가디언 호출이 {left}회라 이번 실행 최대치(약 {need}회)보다 적어요. "
                                f"--max-guardian-calls를 낮추거나 내일 실행하세요 (하루 500회 공유).")
        except Exception as e:
            problems.append(f"가디언 접속 실패: {redact(str(e))[:200]}")
    for k, v in ok.items():
        print(f"  {k}: {v}")
    if problems:
        raise PreflightError("사전 점검에서 멈췄어요 (API는 아직 쓰지 않았어요):\n  - " + "\n  - ".join(problems))
    print("  사전 점검 통과")
    return ok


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

    # 뉴스 목표·논문 추출 수는 collect.main 인자로 넘긴다(#24, D-A09). 아래 판정 상한은 안전장치로 남긴다
    # (실시간 모드는 본수집에서 이미 목표 건수만 받으므로 보통 아무 일도 하지 않는다).
    orig_load = screen.load

    def capped_load(collect_id):
        news, papers = orig_load(collect_id)
        if caps["news"] and len(news) > caps["news"]:
            print(f"  [상한] 뉴스 {len(news):,}건 중 {caps['news']:,}건을 무작위로 판정합니다")
            news = random.Random(SEED).sample(news, caps["news"])
        return news, papers
    screen.load = capped_load
    # 승인 방식: ask = 터미널에서 사람이 입력 / rule(=auto) = 판단 기준으로 자동 선택(D-034, 웹 실행 기본) / "1 2" = 미리 정한 답
    if approve != "ask":
        def answer(prompt=""):
            if approve in ("rule", "auto"):
                n, p, why = choose_rounds(last_created("agent-collect"), caps["papers"])
                APPROVAL["reason"] = why
                print(prompt + f"{n} {p}  (자동 선택: {why})")
                return f"{n} {p}"
            print(prompt + approve + "  (미리 정한 답)")
            APPROVAL["reason"] = "미리 정한 답"
            return approve
        agent_collect.input = answer         # agent_collect 안의 input()만 바꾼다
    return agent_collect, collect, screen


APPROVAL = {"reason": None}
MIN_PAPER_PRECISION = 0.6     # D-020


def choose_rounds(ac_run_id, paper_cap):
    """검색 조건 회차 자동 선택 (D-034, 판단 기준 D-020).
    뉴스: 전부 모아 판정하므로 추정 관련 문서 수(전체 검색 + 태그 검색)가 가장 큰 회차.
    논문: 무작위 추출 후 판정하므로 정밀도 0.6 이상인 회차 중 '추출 수 × 정밀도'(남을 관련 논문)가 가장 큰 회차,
          0.6 이상이 없으면 정밀도가 가장 높은 회차."""
    hist = json.loads((ROOT / "runs" / ac_run_id / "agent_collect.json").read_text(encoding="utf-8"))["history"]
    news = []
    for o in hist:
        src = o["sources"]
        est = sum((src.get(k) or {}).get("est_relevant_total") or 0 for k in ("news_full", "news_tag"))
        news.append((est, o["round"]))
    n_est, n_round = max(news, key=lambda x: (x[0], -x[1]))          # 같으면 앞 회차
    papers = []
    for o in hist:
        r = o["sources"].get("papers") or {}
        p = (r.get("precision") or {}).get("p") or 0
        total = sum((r.get("by_year") or {}).values())
        papers.append((p, min(total, paper_cap) * p, o["round"]))
    good = [x for x in papers if x[0] >= MIN_PAPER_PRECISION]
    if good:
        p, keep, p_round = max(good, key=lambda x: (x[1], -x[2]))
        p_why = f"논문 {p_round}회차 = 정밀도 {p:.2f}(0.6 이상) 중 {paper_cap:,}건 추출 시 관련 약 {keep:.0f}건으로 최대"
    else:
        p, keep, p_round = max(papers, key=lambda x: (x[0], -x[2]))
        p_why = f"논문 {p_round}회차 = 정밀도 0.6 이상인 회차가 없어 정밀도 최대({p:.2f})"
    why = f"뉴스 {n_round}회차 = 추정 관련 문서 {n_est:,}건으로 최대; {p_why} (D-034·D-020)"
    return n_round, p_round, why


# ---------- 점검: 문서가 너무 적은 주제 (#27, D-C09) ----------
# 하위 주제와 5년 흐름을 보려면 관련 문서가 최소 150건 = 5년 × 해마다 30건(D-B10 '표본 작음' 기준) 필요하다.
# ① 수집 계획 직후: 읽어 본 표본의 정밀도로 '본수집·판정 뒤 남을 관련 문서'를 추정하고, 넉넉히(정밀도 95% 구간 위끝) 잡아도
#    150건이 안 되면 본수집 전에 멈춘다 — 가디언·LLM을 더 쓰지 않는다. 추정이 불확실하므로 위끝으로만 멈춘다(괜히 멈추지 않게).
# ② 판정 직후: 실제로 남은 문서가 150건 미만이면 토픽 단계 전에 멈춘다. ③ 토픽 단계의 안전망(B, D-B20)도 같은 '문서 부족'으로 처리.
MIN_DOCS = 150


class Insufficient(RuntimeError):
    """관련 문서가 너무 적어 분석을 멈춤. 메시지는 화면에 그대로 쓰는 문장, info는 숫자 기록."""

    def __init__(self, msg, info):
        super().__init__(msg)
        self.info = info


def expected_docs(ac_id, caps):
    """승인된 회차의 검색 결과 수와 표본 정밀도로, 본수집·판정 뒤 남을 관련 문서 수를 추정한다 (추정값, 95% 위끝)."""
    d = ROOT / "runs" / ac_id
    ap = json.loads((d / "approval.json").read_text(encoding="utf-8"))
    hist = {str(o["round"]): o for o in json.loads((d / "agent_collect.json").read_text(encoding="utf-8"))["history"]}
    ns = hist[str(ap["news_round"])]["sources"]
    jobs = [(k, ns.get(k) or {}) for k in ("news_full", "news_tag") if (k == "news_full" or ap["queries"].get("news_tag"))]
    tot = {k: sum((v.get("by_year") or {}).values()) for k, v in jobs}
    whole, target = sum(tot.values()), caps.get("news")
    news_est = news_hi = 0.0
    for k, v in jobs:
        pr = v.get("precision") or {}
        if pr.get("p") is None:
            continue
        got = tot[k] if not target or whole <= target else target * tot[k] / whole   # 실시간 모드: 목표를 검색별 비례 배분(#24)
        news_est += got * pr["p"]
        news_hi += got * (pr.get("ci95") or [0, pr["p"]])[1]
    ps = hist[str(ap["paper_round"])]["sources"].get("papers") or {}
    pr = ps.get("precision") or {}
    got = min(sum((ps.get("by_year") or {}).values()), caps.get("papers") or 10 ** 9)
    paper_est = got * (pr.get("p") or 0)
    paper_hi = got * ((pr.get("ci95") or [0, pr.get("p") or 0])[1])
    return {"news_est": round(news_est), "paper_est": round(paper_est), "est": round(news_est + paper_est),
            "hi": round(news_hi + paper_hi), "min_docs": MIN_DOCS}


def size_check(topic, ac_id, caps):
    e = expected_docs(ac_id, caps)
    print(f"  관련 문서 추정: 뉴스 약 {e['news_est']:,}건 + 논문 약 {e['paper_est']:,}건 = 약 {e['est']:,}건 "
          f"(넉넉히 {e['hi']:,}건, 필요 {MIN_DOCS}건)")
    if e["hi"] < MIN_DOCS:
        raise Insufficient(
            f"'{topic}'에 맞는 글이 충분히 모이지 않을 것 같아 본수집 전에 멈췄어요. 검색 결과에서 읽어 본 글로 추정하면 "
            f"관련 글은 뉴스 약 {e['news_est']:,}건, 논문 약 {e['paper_est']:,}건(넉넉히 잡아도 {e['hi']:,}건)인데, "
            f"하위 주제와 최근 5년 흐름을 보려면 {MIN_DOCS}건 이상이 필요해요. 더 넓은 주제로 다시 시도해 주세요.",
            {"stage": "check", **e})
    return e


def corpus_check(topic, corpus):
    n_news = n_paper = 0
    with open(corpus, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                d = json.loads(line)
                if not d.get("relevant"):          # corpus.jsonl에는 판정한 글 전부가 있다 → 분석 대상(관련+경계)만 센다
                    continue
                if d.get("document_class") == "news":
                    n_news += 1
                else:
                    n_paper += 1
    n = n_news + n_paper
    print(f"  판정을 통과한 문서: {n:,}건 (뉴스 {n_news:,}, 논문 {n_paper:,}) · 필요 {MIN_DOCS}건")
    if n < MIN_DOCS:
        raise Insufficient(
            f"'{topic}'에 맞는 글이 {n:,}건(뉴스 {n_news:,}건, 논문 {n_paper:,}건)만 남아 하위 주제를 찾기 전에 멈췄어요. "
            f"하위 주제와 최근 5년 흐름을 보려면 {MIN_DOCS}건 이상이 필요해요. 더 넓은 주제로 다시 시도해 주세요.",
            {"stage": "screen", "n_docs": n, "n_news": n_news, "n_paper": n_paper, "min_docs": MIN_DOCS})
    return {"n_docs": n, "n_news": n_news, "n_paper": n_paper}


# ---------- 점검: 가디언 호출 수 ----------

def guardian_check(ac_id, budget, news_target=None):
    """승인된 회차의 연도별 건수로 본수집에 필요한 가디언 호출 수를 미리 계산하고, 오늘 남은 횟수와 비교한다.
    실시간 모드(news_target)는 무작위 쪽만 받으므로 collect.planned_guardian_calls 상한과 전부 받을 때 중 작은 값(#24)."""
    d = ROOT / "runs" / ac_id
    ap = json.loads((d / "approval.json").read_text(encoding="utf-8"))
    hist = {str(o["round"]): o for o in json.loads((d / "agent_collect.json").read_text(encoding="utf-8"))["history"]}
    src = hist[str(ap["news_round"])]["sources"]
    n_full = sum(src.get("news_full", {}).get("by_year", {}).values())
    n_tag = sum(src.get("news_tag", {}).get("by_year", {}).values()) if ap["queries"].get("news_tag") else 0
    need = math.ceil(n_full / GUARDIAN_PAGE) + (math.ceil(n_tag / GUARDIAN_PAGE) if n_tag else 0)
    if news_target:
        import collect
        need = min(need, collect.planned_guardian_calls(news_target, 2 if ap["queries"].get("news_tag") else 1))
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
    m.set(approval=a.approve, dry_run=a.dry_run, pid=os.getpid())
    LIVE_MANIFEST.append(m)
    print(f"실행 묶음: {tr.run_id} · 주제: {a.topic} · 모드: {a.mode} · 상한 {caps}"
          + (" · 시험(dry-run)" if a.dry_run else ""))
    try:
        run_stage(m, tr, "preflight", lambda: preflight(a.definition, a.max_guardian_calls, check_guardian=not a.no_guardian_check))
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
        m.set(approved_rounds={"news": ap["news_round"], "papers": ap["paper_round"]},
              approval_reason=APPROVAL["reason"] or "사람이 터미널에서 선택")
        tr.log("검색 조건 승인", "pipeline", a.approve, {"뉴스 회차": ap["news_round"], "논문 회차": ap["paper_round"],
                                                     "이유": m.data["approval_reason"]}, 0)

        def do_check():
            m.set(expected=size_check(a.topic, ac, caps))           # 문서가 너무 적으면 본수집 전에 멈춤 (#27)
            return guardian_check(ac, a.max_guardian_calls, caps["news"])
        m.set(guardian=run_stage(m, tr, "check", do_check))

        run_stage(m, tr, "collect", lambda: collect.main(ac, news_target=caps["news"], paper_sample=caps["papers"]))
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
        m.set(corpus_size=corpus_check(a.topic, corpus))           # 판정 뒤 남은 문서가 너무 적으면 멈춤 (#27)

        def do_topics():
            try:
                return topics.cmd_run(str(corpus.relative_to(ROOT)), a.topic)
            except topics.TooFewTopics as e:                       # B의 안전망 (D-B20): 하위 주제 2개 미만
                raise Insufficient(str(e), {"stage": "topics", **(getattr(e, "info", None) or {})}) from e
        run_stage(m, tr, "topics", do_topics)
        tp = last_created("topics")
        m.stage("topics", tp)

        m.set(status="done", current_stage=None)
        s = tr.summary()
        print(f"\n완료: {tr.run_id} · 총 {s['total_sec']}초 · 단계별 {m.data['stage_sec']}")
        print(f"화면: python web/app.py → http://127.0.0.1:5001/analysis?run={tr.run_id}")
    except Insufficient as e:                                       # 오류가 아니라 '문서 부족' (#27): 화면이 안내로 보여 준다
        m.set(status="insufficient", error=str(e), insufficient=e.info)
        tr.log("문서 부족으로 멈춤", "pipeline", e.info.get("stage"), e.info, 0)
        tr.summary()
        print(f"\n멈춤(문서 부족): {e}\n기록: runs/{tr.run_id}/manifest.json")
        sys.exit(3)
    except (Exception, KeyboardInterrupt, SystemExit) as e:
        msg = "사용자가 중단했어요" if isinstance(e, KeyboardInterrupt) else redact(str(e))
        m.set(status="failed", error=msg)
        tr.summary()
        print(f"\n실패: {msg}\n기록: runs/{tr.run_id}/manifest.json")
        if not isinstance(e, (KeyboardInterrupt, SystemExit, PreflightError)):
            traceback.print_exc()
        sys.exit(1)


def dry_run(m, tr, a):
    """단계 흐름만 시험한다(사전 점검은 실제로 함, 가디언 1회): 단계마다 잠깐 기다린 뒤 이미 있는 실행 ID를 적는다 (데모 전 확인·화면 시험용)."""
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
    r.add_argument("--approve", default="ask", help='검색 조건 회차 승인: ask(터미널, 기본) / rule(판단 기준으로 자동, D-034, 웹 기본) / "1 2"(미리 정함). '
                                                     '주제 정의는 ask면 터미널 질문, 아니면 추천 보기')
    r.add_argument("--no-guardian-check", action="store_true", help="사전 점검에서 가디언 남은 호출 확인(호출 1회)을 건너뜀")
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
