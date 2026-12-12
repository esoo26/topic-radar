"""작업 채팅 분할에 맞춰 GitHub 이슈를 정리한다 (2026-12-12 PM). 한 번만 실행."""
import os
import requests
from dotenv import load_dotenv

load_dotenv()
API = "https://api.github.com/repos/esoo26/topic-radar"
H = {"Authorization": f"Bearer {os.getenv('GITHUB_TOKEN')}", "Accept": "application/vnd.github+json"}

LABELS = {"A 수집·거르기": "1f77b4", "B 토픽모델": "2ca02c", "C 화면·통합": "ff7f0e", "D 평가·발표": "9467bd", "PM": "7f7f7f"}
for name, color in LABELS.items():
    r = requests.post(f"{API}/labels", headers=H, json={"name": name, "color": color})
    print("label", name, r.status_code)

MS = {1: "12/12(토)", 2: "12/13(일)", 3: "12/14(월)", 4: "12/15(화)", 5: "12/16(수) 데모데이"}
for num, title in MS.items():
    print("milestone", num, requests.patch(f"{API}/milestones/{num}", headers=H, json={"title": title}).status_code)

NEW = [
    ("보고서: 통합 데이터 인사이트 보고서", "데모데이 제출용. 수집 현실성(규모·정밀도·MIT-WAL 일치도), 하위 주제와 시기 변화, 뉴스-논문 차이, 성능 평가 6항목, 한계.", "D 평가·발표", 4),
    ("통합 실행과 실시간 모드", "주제 입력 → 수집 계획 루프 → 승인 → 수집 → 판정 → 토픽 → 화면을 한 번에. 실시간 모드의 문서 상한과 시간 측정.", "C 화면·통합", 3),
    ("개발용 말뭉치: MIT-WAL 변환", "MIT-WAL 데이터셋을 PROJECT_PLAN 4절 (2) 형식으로 바꿔 data/dev-mitwal/corpus.jsonl 생성. 실제 말뭉치 전까지 토픽모델 개발에 사용.", "B 토픽모델", 1),
]
for title, body, label, ms in NEW:
    r = requests.post(f"{API}/issues", headers=H, json={"title": title, "body": body, "labels": [label], "milestone": ms})
    print("new", r.status_code, r.json().get("number"), title)

ASSIGN = {6: ("A 수집·거르기", 1), 7: ("A 수집·거르기", 2), 16: ("A 수집·거르기", 3),
          8: ("B 토픽모델", 2), 9: ("B 토픽모델", 2), 10: ("B 토픽모델", 3), 11: ("B 토픽모델", 3),
          12: ("C 화면·통합", 2), 13: ("D 평가·발표", 4), 14: ("D 평가·발표", 4), 15: ("D 평가·발표", 5)}
for n, (label, ms) in ASSIGN.items():
    r = requests.patch(f"{API}/issues/{n}", headers=H, json={"labels": [label], "milestone": ms})
    print("assign", n, r.status_code)
for n in (1, 2, 3, 4, 5):
    requests.patch(f"{API}/issues/{n}", headers=H, json={"labels": ["PM"]})
