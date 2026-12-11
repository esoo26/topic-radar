"""GitHub 마일스톤과 이슈를 만든다 (계획 기록). 한 번만 실행.
실행: python3 scripts/setup_issues.py
"""
import os
import requests
from dotenv import load_dotenv

load_dotenv()
API = "https://api.github.com/repos/esoo26/topic-radar"
H = {"Authorization": f"Bearer {os.getenv('GITHUB_TOKEN')}", "Accept": "application/vnd.github+json"}

PLAN = {
    ("12/12 수집 루프", "2026-12-12"): [
        ("개발환경 점검과 저장소 설정", "키 점검(src/check_env.py), .env/.gitignore, GitHub 연결, 기록 체계"),
        ("가디언·OpenAlex 규모 미리보기 도구", "연도별 문서 수만 세는 저비용 호출. Tool Schema로 정의."),
        ("검색어 수정 ReAct 루프", "검색어 제안 → 규모 미리보기 → 표본 제목 관찰 → 수정. 종료 조건 최대 3회."),
        ("트레이싱 로거", "단계·도구·입력/결과 요약·토큰·시간을 runs/에 JSONL로 기록."),
        ("LLM 호출 래퍼와 Output Parser", "모델 고정, JSON 형식 검사, 실패 시 1회 재요청, 토큰·비용 기록."),
    ],
    ("12/13 수집·거르기", "2026-12-13"): [
        ("본수집", "출처당 상한, 연도별 무작위 쪽 추출, 중복 제거, 분석용 텍스트 생성."),
        ("관련성 거르기와 정답 라벨", "임베딩 유사도. 사용자 라벨 100건으로 정밀도·재현율과 기준값 결정."),
    ],
    ("12/14 토픽모델", "2026-12-14"): [
        ("BERTopic 모델", "두 출처 합쳐 모델 하나, 시드 고정, 이상치 비율 확인."),
        ("LLM 토픽 이름", "대표 문서·키워드 기반, JSON 출력, 근거 문서 ID 포함."),
        ("기간 비교와 뉴스-논문 차이 계산", "출처별·기간별 비중(코드 계산)."),
        ("인사이트 문장과 숫자 대조", "출력 가드레일: 문장 속 숫자를 표와 자동 대조, 불일치 시 미검증 표시."),
    ],
    ("12/15 화면·평가", "2026-12-15"): [
        ("Streamlit 화면", "주제 지도·목록·기간 비교·대표 문서·실행 기록·비용."),
        ("품질 평가", "관련성, 토픽 안정성, 근거 충실성. eval/에 결과 저장."),
        ("리허설과 백업", "실시간 실행 시간 측정, 사례 결과 저장, 실패 시 전환 절차."),
    ],
    ("12/16 데모데이", "2026-12-16"): [
        ("데모 발표", "실시간 실행 시연과 통합 데이터 인사이트 보고."),
    ],
}

existing = {m["title"]: m["number"] for m in requests.get(f"{API}/milestones?state=all", headers=H).json()}
for (title, due), issues in PLAN.items():
    num = existing.get(title) or requests.post(f"{API}/milestones", headers=H,
                                               json={"title": title, "due_on": f"{due}T23:59:59Z"}).json()["number"]
    for t, body in issues:
        r = requests.post(f"{API}/issues", headers=H, json={"title": t, "body": body, "milestone": num})
        print(r.status_code, f"#{r.json().get('number')}", t)
