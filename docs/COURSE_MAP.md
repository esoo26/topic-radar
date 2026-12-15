# 수업 개념 지도

수업 개념이 어느 파일의 어느 부분에 구현됐는지 연결한다. 구현하면서 채운다.

| 개념 (출처) | 토픽 레이더에서 맡는 자리 | 구현 위치 |
|---|---|---|
| Agentic Workflow / 워크플로 vs 에이전트 (용어사전 테마 01) | 전체 단계 순서 고정, 단계 안의 판단은 LLM | src/pipeline.py (주제 정의 → 수집 계획 → 점검 → 본수집 → 판정 → 토픽, 순서는 코드) |
| ReAct, Tool-use, 종료 조건 (테마 01) | 수집 루프: 검색어 → 규모 미리보기 → 관찰 → 수정, 최대 3회 | src/agent_collect.py run() (생각: ask_json 제안·검토 → 행동·관찰: act_and_observe()가 미리보기 도구 실행 + 표본 판정·윌슨 구간 → 수용/수정, 종료 조건 MAX_ROUNDS·`--rounds`, '수정'인데 변경 없으면 수용) |
| Human-in-the-loop (테마 01) | 수집 전 검색어·규모 승인, 품질 평가 정답 라벨 | 인사이트 사람 검토: src/insight.py approve |
| Tool Schema, Search API (테마 02) | 가디언·OpenAlex 도구 정의 | src/tools.py (guardian_counts_and_sample·openalex_counts_and_sample·guardian_tags = 루프의 미리보기 도구, TOOL_SCHEMAS = 도구 설명·입력 스키마 형식); LLM 답은 src/llm.py ask_json에서 JSON 스키마 도구로 강제(tool_choice) |
| Python REPL 원칙 (테마 02) | 숫자는 코드가 계산 | src/topics_shares.py (비중·구간·검정 모두 코드, LLM은 숫자를 만들지 않음) |
| Single vs Multi-Agent (테마 02) | 싱글 에이전트 선택 근거 (D-004) | docs/DECISIONS.md |
| API 키, 환경변수, Git (테마 02) | .env, .gitignore, 기록 체계 | .env.example, .gitignore |
| 하네스 (안전과 통제 ①) | 고정 파이프라인, 모델명 고정, 시드 고정 | src/topics.py (시드 42, 설정값을 runs/<토픽ID>/params.json에 기록) |
| 입력 가드레일 (②) | 입력 검사, 수집 문서를 '자료'로 구분해 LLM에 전달 | src/topics_name.py (문서를 <topics> 자료로만 전달) |
| 실행 가드레일 (③) | 호출·비용·반복 상한, 시간 초과 | src/pipeline.py: 가디언 예상 호출 수 vs 남은 한도 점검, 실시간 모드 상한(ReAct 회차·논문 수·판정 뉴스 수); src/llm.py 실행당 비용 상한 |
| 출력 가드레일, Output Parser, 환각 (④) | JSON 검사·재요청, 숫자 대조 | src/topics_name.py check() (근거 ID·빈 이름·중복·누락 검사); src/insight.py (인사이트 숫자 대조, 3패턴 형식 검사, 실패 시 코드 기본 문장) |
| 검증된 결과 (⑤) | 통과 못 한 항목에 '미검증' 표시 | 화면 표시: web/static/app.js (인사이트 숫자 불일치, 토픽 이름 미검증); 생성: src/topics_name.py (name_verified) |
| 트레이싱·토큰·Latency·품질 (⑥) | runs/ 기록, 비용·시간 표, 품질 평가 | src/tracing.py; 토픽 단계 runs/<토픽ID>/trace.jsonl, diagnostics.json(이상치·쏠림·민감도) |
| 임베딩·유사도 (8주차 RAG) | 관련성 거르기 | 토픽모델: src/topics.py (임베딩·코사인 유사도·출처별 평균 빼기). 관련성 거르기는 LLM 판정으로 바뀜(D-015) |
| 저작권·API 비용 (15주차) | 원문 미공개, 비용 표시 | D-008 |
