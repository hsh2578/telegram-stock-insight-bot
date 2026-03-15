#!/bin/bash
# Oracle Cloud 서버 초기 세팅 스크립트
# 사용법: bash setup.sh

set -e

echo "=== 1. 시스템 업데이트 ==="
sudo apt update && sudo apt upgrade -y

echo "=== 2. Python 3.11+ 설치 ==="
sudo apt install -y python3 python3-pip python3-venv git

echo "=== 3. 프로젝트 디렉토리 생성 ==="
mkdir -p ~/telegram-bot/data/sessions
mkdir -p ~/telegram-bot/data/images
cd ~/telegram-bot

echo "=== 4. 가상환경 생성 ==="
python3 -m venv venv
source venv/bin/activate

echo "=== 5. 패키지 설치 ==="
pip install --upgrade pip
pip install -r requirements.txt

echo "=== 6. systemd 서비스 등록 ==="
sudo cp deploy/telegram-bot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable telegram-bot

echo ""
echo "=== 세팅 완료! ==="
echo ""
echo "다음 단계:"
echo "1. .env 파일을 ~/telegram-bot/.env 에 생성하세요"
echo "2. PC에서 data/sessions/ 폴더의 .session 파일을 서버로 복사하세요"
echo "3. sudo systemctl start telegram-bot 으로 봇을 시작하세요"
echo "4. sudo journalctl -u telegram-bot -f 로 로그를 확인하세요"
