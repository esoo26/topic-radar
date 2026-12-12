# web/ — 토픽 레이더 분석 화면 (C 채팅, #12·#18)

탐색·분석 사이트 (D-C02). 13주차 ad-decision에서는 목적에 맞는 장치만 가져왔다: Flask 뼈대, (#18) 백그라운드 실행·진행 표시,
AI 글과 코드 숫자 구분, 실패해도 숫자 유지. 디자인: docs/DESIGN.md (D-C01).

실행 (맥 터미널)
    cd ~/topic-radar && source .venv/bin/activate
    pip install -r requirements.txt     # flask 포함
    python web/app.py                   # http://127.0.0.1:5001

화면: 조건 바(주제·기간·출처 켜기/끄기·검색식 보기) + 탭
- 요약: 지표 카드, 하위 주제 표(비중·변화·작은 추이), AI 리포트(숫자 대조 결과)
- 추이: 하위 주제를 4개까지 골라 연도별 비중/건수, 뉴스와 논문을 나란히 (95% 구간 켜기)
- 언론 vs 학계: 하위 주제마다 뉴스 비중과 논문 비중을 한 줄에 (전체 기간 또는 연도별)
- 하위 주제 지도: coords.csv 좌표, 점을 누르면 키워드·비중·바로가기
- 문서: 하위 주제의 대표 기사·논문
- 실행 기록: 단계·도구·시간·비용 (trace.jsonl, summary.json)

보여 줄 결과 (환경변수, 비우면 자동)
- TOPIC_RESULT_DIR=runs/<토픽ID>   비우면 runs/ 안에서 이름에 'topics'가 들어간 가장 최근 폴더(shares.csv 있는 것), 없으면 가짜 결과
- RUN_DIR=runs/<실행ID>            비우면 이름에 'pipeline'이 들어간 가장 최근 폴더, 없으면 가짜 기록
- APPROVAL=runs/<수집계획ID>/approval.json   비우면 가장 최근 agent-collect 승인 기록
- CORPUS=data/<판정ID>/corpus.jsonl          대표 문서 제목. 비우면 data/ 안에서 날짜로 시작하는 가장 최근 폴더
- TOPIC_LABEL="AI와 노동"
가짜 결과를 보여 줄 때는 화면 오른쪽 위에 '가짜 데이터' 표시가 뜬다.

파일
- app.py            결과 파일을 읽어 넘김 (계산 안 함)
- compare.py        화면용 비교 숫자 (변화와 95% 구간, 전체 기간 비중, 언론-학계 차이) — 코드 계산, LLM 없음
- make_fixtures.py  가짜 결과 만들기: python3 web/make_fixtures.py → fixtures/
- static/           index.html, app.js(그리기만), style.css

API
    GET /api/result   토픽 결과 + 지표 + 비교 숫자
    GET /api/run      실행 기록
    GET /api/query    승인된 수집 검색식
