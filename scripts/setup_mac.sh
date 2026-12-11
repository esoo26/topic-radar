#!/bin/bash
# 맥에서 한 번만 실행: bash ~/topic-radar/scripts/setup_mac.sh
# 파이썬 3.10 이상을 찾아 프로젝트 전용 가상환경(.venv)을 만들고 패키지를 설치한 뒤 키를 점검한다.
cd "$(dirname "$0")/.." || exit 1
PY=""
for c in python3.12 python3.11 python3.10 \
         "$HOME/anaconda3/bin/python3" "$HOME/opt/anaconda3/bin/python3" /opt/anaconda3/bin/python3 \
         "$HOME/.homebrew/bin/python3" /opt/homebrew/bin/python3 python3; do
  if command -v "$c" >/dev/null 2>&1 && [ "$("$c" -c 'import sys;print(sys.version_info>=(3,10))' 2>/dev/null)" = "True" ]; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then echo "파이썬 3.10 이상을 찾지 못했어요. 이 메시지를 Claude에게 알려 주세요."; exit 1; fi
echo "사용할 파이썬: $PY ($("$PY" --version))"
"$PY" -m venv .venv || exit 1
source .venv/bin/activate
pip install -q --upgrade pip
echo "패키지 설치 중... (5~10분)"
pip install -q -r requirements.txt || { echo "설치 실패. 위 오류를 Claude에게 알려 주세요."; exit 1; }
echo; echo "=== 키 점검 ==="
python src/check_env.py
