#!/bin/bash
# GitHub에 올리기. 맥 터미널에서 실행: bash ~/topic-radar/scripts/push.sh
# 토큰은 .env에서 읽어 이번 실행에만 쓰고, 어디에도 저장하지 않는다.
cd "$(dirname "$0")/.." || exit 1
TOKEN=$(grep '^GITHUB_TOKEN=' .env | cut -d= -f2-)
[ -z "$TOKEN" ] && { echo ".env에 GITHUB_TOKEN이 없어요"; exit 1; }
AUTH=$(printf 'x-access-token:%s' "$TOKEN" | base64 | tr -d '\n')
git -c http.extraHeader="Authorization: Basic $AUTH" push -u origin main --tags \
  && echo "올리기 완료: https://github.com/esoo26/topic-radar"
