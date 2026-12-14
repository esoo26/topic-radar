# web/ — 토픽 레이더 분석 화면 (C 채팅, #12·#18)

탐색·분석 사이트 (D-C02). 13주차 ad-decision에서는 목적에 맞는 장치만 가져왔다: Flask 뼈대, (#18) 백그라운드 실행·진행 표시,
AI 글과 코드 숫자 구분, 실패해도 숫자 유지. 디자인: docs/DESIGN.md (D-C01).

실행 (맥 터미널)
    cd ~/topic-radar && source .venv/bin/activate
    pip install -r requirements.txt     # flask 포함
    python web/app.py                   # http://127.0.0.1:5001

페이지 (D-C03)
- /                      1 첫 화면 → 2 검색어 입력(주제 입력, 저장된 분석 목록) → 4 분석 방법 (한 페이지, 스크롤)
- /analysis?run=<실행 묶음 ID>   3 분석 결과. run이 없으면 가장 최근 완료된 묶음
- 웹에서 실행을 바로 시작하는 기능은 실행 중 화면(#23)과 함께. 지금은 2페이지가 터미널 명령을 보여 준다.

분석 화면 (3페이지, D-C03): 조건 바(주제·기간·출처 언론/학계 체크·검색식 보기·Markdown 다운로드) + 탭 4개 + 실행 기록 펼치기
- 기본은 언론+학계를 합친 결과. 체크를 풀면 한쪽 출처만.
- 요약: 지표 카드, 하위 주제 표(문서 수·비중·연도별 비중·변화), AI 인사이트(숫자 대조 결과)
- 하위 주제 지도: 원 크기 = 문서 수(넓이 비례), 위치 = coords.csv. 원을 누르면 설명·키워드·변화·실제 글(대표 문서)
- 시간에 따른 변화: 하위 주제 4개까지 골라 연도별 비중/건수, 95% 구간, 표본 작은 칸은 빈 점·점선
- 출처별 비교: 기간 전체 언론 비중 vs 학계 비중 (B의 diffs.csv가 있으면 그 값)
- Markdown 다운로드: 지금 고른 출처 기준의 요약·하위 주제 표·연도별 비중·인사이트 (report.py)

보여 줄 결과: 실행 묶음(runs/<ID>-pipeline/manifest.json, src/pipeline.py가 만듦)의 토픽 단계. 묶음이 없으면 가장 최근 토픽 결과 → 가짜 결과.
실행 기록은 묶음의 단계별 trace.jsonl을 차례로 이어 붙인다. 환경변수로 직접 고를 수도 있다 (비우면 자동):
- TOPIC_RESULT_DIR=runs/<토픽ID>
- RUN_DIR=runs/<실행ID>
- APPROVAL=runs/<수집계획ID>/approval.json   비우면 가장 최근 agent-collect 승인 기록
- CORPUS=data/<판정ID>/corpus.jsonl          대표 문서 제목. 비우면 토픽 결과의 params.json에 적힌 말뭉치
- TOPIC_LABEL="AI와 노동"
가짜 결과를 보여 줄 때는 화면 오른쪽 위에 '가짜 데이터' 표시가 뜬다.

파일
- app.py            결과 파일을 읽어 넘김 (계산 안 함)
- compare.py        화면용 숫자 (합친 비중, 윌슨 구간, 변화의 뉴컴 구간, 표본 작은 칸, 출처 비교) — 코드 계산, LLM 없음
- report.py         Markdown 보고서
- make_fixtures.py  가짜 결과 만들기: python3 web/make_fixtures.py → fixtures/
- static/           home.html·home.js(1·2·4페이지), analysis.html·app.js(3페이지, 그리기만), style.css

API
    GET /api/runs                    실행 묶음 목록 (2페이지)
    GET /api/result?src=news,paper&run=ID   토픽 결과 + 지표 + 화면용 숫자
    GET /api/report.md?src=...      Markdown 보고서 내려받기
    GET /api/run      실행 기록
    GET /api/query    승인된 수집 검색식
