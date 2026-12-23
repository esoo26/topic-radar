"""제출용 읽기 모드 (R-08, #28): 서버 없이 정적 파일만으로 도는 dist/를 만든다.

화면 코드(web/static)는 서버 모드와 같은 것을 쓴다. 다른 점은 두 가지뿐이다.
- 화면이 부르던 API 응답을 세 결과에 대해 미리 받아 dist/data/에 파일로 저장한다 (Flask test_client로 서버 코드를 그대로 호출).
- dist/static-mode.js가 window.STATIC을 정하고, 화면의 /api/... 요청을 그 파일로 바꿔 읽는다.
  home.js는 window.STATIC이 있으면 새 주제 실행 대신 '미리 분석한 결과 보기' 버튼을 보여 준다.

지키는 것 (R-08 4·5·6):
- 글 목록에는 제목·링크·날짜·출처·섹션/게재처·인용 수·판정·하위 주제만. 본문·요약문·초록·분석용 text·판정 이유는 넣지 않는다(D-008).
  → 금지 키가 하나라도 있으면 멈춘다.
- 맥의 절대 경로(/Users/...)는 상대 경로로 바꾸고, .env의 키 값·키 흔적이 남지 않았는지 검사한다.
- 외부 자원은 Pretendard 글꼴(cdn.jsdelivr.net)만. Google Fonts 줄은 뺀다(막혀도 기본 글꼴로 보이게).

실행 (맥 터미널):  cd ~/topic-radar && source .venv/bin/activate && python web/export_static.py
확인:             cd dist && python3 -m http.server 8000   →  http://localhost:8000
"""
import json
import os
import re
import shutil
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
ROOT = APP_DIR.parent
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "dist"

# 보여 줄 결과 (R-08 사용자 결정): 대표 + '다른 결과 확인하기' 둘
MAIN = "20261214-145719-pipeline"          # AI와 노동 (precomputed)
RUNS = [MAIN, "20261215-195958-pipeline",  # 기후변화 (12/15 웹 리허설)
        "20261216-000420-pipeline"]        # 원격근무
SRCS = ["news,paper", "news", "paper"]     # 화면의 출처 체크 조합 (app.js srcParam 순서)
RUN_API = ["result", "report", "run", "query", "explore"]   # 실행마다 다른 응답

PAGES = {"home.html": "index.html", "analysis.html": "analysis.html"}   # run.html(실행 중 화면)은 읽기 모드에 없음
SKIP = {"run.html", "run.js"}
# 실행 결과(RUN_API 응답) 안 어디에도 있으면 안 되는 키. method.json·service_intro.json은 사람이 쓴 문장이라 검사하지 않는다.
# ('text'는 인사이트 제목 insights[].text에도 쓰여서 여기서 빼고, 글 목록은 아래 허용 키 목록으로 따로 막는다.)
FORBIDDEN_KEYS = {"body", "bodyText", "body_text", "trail", "trailText", "trail_text", "abstract",
                  "abstract_inverted_index", "reason", "reasons", "judgment_reason", "rationale"}
DOC_KEYS = {"id", "c", "date", "y", "t", "u", "j", "tp", "tn", "sec", "venue", "cb"}          # 데이터 살펴보기 글 목록
RESULT_DOC_KEYS = {"document_class", "date", "year", "title", "url", "doi", "judgment"}      # 다른 화면의 '실제 글'

os.environ["TOPIC_RADAR_ROOT"] = str(ROOT)
sys.path.insert(0, str(APP_DIR))
sys.path.insert(0, str(ROOT / "src"))
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")          # 키 값을 알아야 '남지 않았는지' 검사할 수 있다 (값은 어디에도 쓰지 않음)
except ImportError:
    pass
import app as server                    # noqa: E402  (web/app.py)
from tracing import SECRET_KEYS, redact  # noqa: E402  (src/tracing.py)

HOME_RE = re.compile(r"/Users/[^/\s\"'\\]+/")


def file_name(endpoint, run=None, src=None, ext=".json"):
    """static-mode.js의 staticUrl()과 같은 규칙: data/<API>[__<실행ID>][__<출처>].json"""
    f = "data/" + endpoint
    if run:
        f += "__" + run
    if src:
        f += "__" + src.replace(",", "-")
    return f + ext


def clean_text(s):
    s = redact(s)
    s = s.replace(str(ROOT) + "/", "").replace(str(ROOT), ".")
    return HOME_RE.sub("~/", s)


def clean(obj, strict=False):
    if isinstance(obj, dict):
        bad = FORBIDDEN_KEYS & set(obj) if strict else set()
        if bad:
            raise SystemExit(f"멈춤: 내보내면 안 되는 필드 {sorted(bad)}가 들어 있습니다 (D-008).")
        return {k: clean(v, strict) for k, v in obj.items()}
    if isinstance(obj, list):
        return [clean(v, strict) for v in obj]
    if isinstance(obj, str):
        return clean_text(obj)
    return obj


def check_docs(endpoint, j):
    if endpoint == "explore":
        for d in j.get("docs", []):
            extra = set(d) - DOC_KEYS
            if extra:
                raise SystemExit(f"멈춤: 데이터 살펴보기 글 목록에 허용하지 않은 필드 {sorted(extra)}")
    if endpoint == "result":
        for d in (j.get("docs") or {}).values():
            extra = set(d) - RESULT_DOC_KEYS
            if extra:
                raise SystemExit(f"멈춤: '실제 글'에 허용하지 않은 필드 {sorted(extra)}")


def main():
    client = server.app.test_client()
    written = set()

    def save(rel, data, binary=False):
        p = OUT / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if binary:
            p.write_bytes(data)
        else:
            p.write_text(data, encoding="utf-8")
        written.add(p.resolve())

    def get(url):
        r = client.get(url)
        if r.status_code != 200:
            raise SystemExit(f"멈춤: {url} → {r.status_code} {r.get_data(as_text=True)[:200]}")
        return r

    # 1) API 응답 → data/
    runs = [r for r in get("/api/runs").get_json()["runs"] if r["run_id"] in RUNS]
    runs.sort(key=lambda r: RUNS.index(r["run_id"]))
    missing = set(RUNS) - {r["run_id"] for r in runs}
    if missing:
        raise SystemExit(f"멈춤: 실행 묶음이 없습니다: {sorted(missing)}")
    save(file_name("runs"), json.dumps(clean({"runs": runs}, True), ensure_ascii=False))
    for ep in ("method", "intro"):
        save(file_name(ep), json.dumps(clean(get(f"/api/{ep}").get_json()), ensure_ascii=False))
    for run in RUNS:
        for ep in RUN_API:
            srcs = SRCS if ep in ("result", "report") else [None]
            for src in srcs:
                q = f"run={run}" + (f"&src={src}" if src else "")
                if ep == "report":
                    save(file_name(ep, run, src, ".md"), clean_text(get(f"/api/report.md?{q}").get_data(as_text=True)))
                else:
                    j = get(f"/api/{ep}?{q}").get_json()
                    check_docs(ep, j)
                    save(file_name(ep, run, src), json.dumps(clean(j, True), ensure_ascii=False, separators=(",", ":")))

    # 2) 화면 파일 → dist/ (페이지 이름만 바꾸고, 읽기 모드 스크립트를 맨 앞에 넣는다)
    static = APP_DIR / "static"
    for p in static.rglob("*"):
        if p.is_dir() or p.name in SKIP or p.name.startswith("."):
            continue
        rel = p.relative_to(static).as_posix()
        if rel in PAGES:
            html = p.read_text(encoding="utf-8")
            html = "\n".join(l for l in html.split("\n") if "fonts.googleapis.com" not in l)   # 외부 요청은 Pretendard만
            html = html.replace('href="/"', 'href="index.html"')
            html = html.replace("<script src=", '<script src="static-mode.js"></script>\n  <script src=', 1)
            save(PAGES[rel], html)
        else:
            save(rel, p.read_bytes(), binary=True)
    config = {"main": MAIN, "runs": [{"run_id": r["run_id"], "topic": r["topic"]} for r in runs]}
    save("static-mode.js", STATIC_JS.replace("__CONFIG__", json.dumps(config, ensure_ascii=False)))

    # 3) 지난번 내보내기에서 남은 파일 정리 (지울 수 없는 환경이면 알려만 준다)
    for p in sorted(OUT.rglob("*"), reverse=True):
        if p.is_file() and p.resolve() not in written:
            try:
                p.unlink()
            except OSError:
                print(f"  (남은 파일, 지우지 못함) {p.relative_to(OUT)}")

    # 4) 검사: 절대 경로·키 흔적·외부 요청
    problems = []
    secrets = [os.getenv(k) for k in SECRET_KEYS if os.getenv(k)]
    # sk-ant는 키 앞부분(sk-ant-api…)으로만 본다: 'elon-mu*sk-ant*onio' 같은 기사 주소가 걸리지 않게
    pat = re.compile(r"/Users/|api[-_]key|\bsk-ant-", re.I)
    for p in OUT.rglob("*"):
        if not p.is_file() or p.suffix not in (".json", ".md", ".js", ".html", ".css"):
            continue
        t = p.read_text(encoding="utf-8", errors="replace")
        for m in pat.finditer(t):
            problems.append(f"{p.relative_to(OUT)}: '{t[max(0, m.start() - 30):m.end() + 30]}'")
        if any(s in t for s in secrets):
            problems.append(f"{p.relative_to(OUT)}: .env의 키 값이 들어 있음")
        if p.suffix == ".html":
            for url in re.findall(r'(?:href|src)="(https?://[^"]+)"', t):
                if not url.startswith("https://cdn.jsdelivr.net/"):
                    problems.append(f"{p.relative_to(OUT)}: 외부 요청 {url}")
    total = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file())
    n = sum(1 for p in OUT.rglob("*") if p.is_file())
    print(f"dist: 파일 {n}개, {total / 1e6:.1f} MB → {OUT}")
    for r in runs:
        print(f"  {r['run_id']}  {r['topic']}")
    if problems:
        print("검사에 걸린 곳:")
        for x in problems[:30]:
            print("  " + x)
        raise SystemExit(1)
    print(f"검사 통과: /Users/·api_key·sk-ant- 0건, .env 키 값 {len(secrets)}개 대조 0건, 외부 요청은 Pretendard 글꼴만")


STATIC_JS = r"""// 읽기 모드 (R-08, #28). web/export_static.py가 만든다 — 직접 고치지 말 것.
// 화면의 /api/... 요청을 미리 저장한 data/ 파일로 바꿔 읽는다. 서버 모드에는 이 파일이 없다.
window.STATIC = __CONFIG__;
(function () {
  var realFetch = window.fetch.bind(window);
  var RUN_API = ["result", "report", "run", "query", "explore"];
  window.staticUrl = function (u) {
    var url = new URL(u, location.href);
    var m = url.pathname.match(/\/api\/([a-z]+)(\.md)?$/);
    if (!m) return null;
    var f = "data/" + m[1];
    if (RUN_API.indexOf(m[1]) >= 0) {
      f += "__" + (url.searchParams.get("run") || window.STATIC.main);
      var src = url.searchParams.get("src");
      if (src) f += "__" + src.split(",").join("-");
    }
    return f + (m[2] ? ".md" : ".json");
  };
  window.fetch = function (input, init) {
    var u = typeof input === "string" ? input : input.url;
    var s = window.staticUrl(u);
    if (!s) return realFetch(input, init);
    return realFetch(s).then(function (r) {
      if (r.ok) return r;
      return new Response(JSON.stringify({ error: "읽기 모드에서는 볼 수 없는 내용이에요." }),
        { status: 404, headers: { "Content-Type": "application/json" } });
    });
  };
})();
"""

if __name__ == "__main__":
    main()
