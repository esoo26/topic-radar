# web/ — 토픽 레이더 화면 (C 채팅, #12·#18)

13주차 ad-decision(Flask + 정적 화면 + SQLite)의 뼈대를 토픽 레이더에 맞게 고친 것 (D-027). 디자인: docs/DESIGN.md (D-C01).

실행 (맥 터미널)
    cd ~/topic-radar && source .venv/bin/activate
    pip install flask            # 처음 한 번 (requirements.txt에 한 줄 추가 예정, PM 알림)
    python web/app.py            # http://127.0.0.1:5001

보여 줄 결과 고르기
- TOPIC_RESULT_DIR=runs/<토픽ID>  : 데이터 약속 (3) 토픽 결과. 비우면 runs/ 안에서 이름에 'topics'가 들어간 가장 최근 폴더(shares.csv 있는 것), 없으면 가짜 결과.
- RUN_DIR=runs/<실행ID>           : 데이터 약속 (4) 실행 기록. 비우면 이름에 'pipeline'이 들어간 가장 최근 폴더, 없으면 가짜 기록.
- 가짜 결과를 보여 줄 때는 화면 오른쪽 위에 '가짜 데이터' 표시가 뜬다.

파일
- app.py        서버. 결과 파일을 읽어 넘기고, 고른 하위 주제·이유·읽기 체크리스트를 db/app.db에 저장
- compare.py    결론(1)과 선택지(4)를 정하는 규칙 (코드 계산, LLM 없음)
- make_fixtures.py  가짜 결과 만들기: python3 web/make_fixtures.py → fixtures/
- static/       index.html, app.js(그리기만, 계산 안 함), style.css
- db/schema.sql 저장 형식

화면 흐름 (13주차 의사결정지원 화면 기준): 1 결론 · 2 근거(추이, 하위 주제 지도, 표) · 3 해석(AI, 숫자 대조 결과) · 실행 기록 · 4 선택지(규칙으로 세 방향) · 5 결정(이유 기록) · 6 실행 확인(대표 문서 읽기)

API
    GET   /api/result            토픽 결과 + 결론 + 선택지
    GET   /api/run               실행 기록(trace.jsonl, summary.json)
    GET   /api/state             마지막 결정과 체크리스트
    POST  /api/decisions  {option_kind, reason}
    PATCH /api/tasks/<id> {done}
