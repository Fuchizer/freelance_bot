#!/usr/bin/env bash
# Обновление из GitHub: sudo bash deploy/update.sh
set -euo pipefail
cd "$(dirname "$0")/.."
git pull --ff-only
venv/bin/pip install -r requirements.txt
PYTHONDONTWRITEBYTECODE=1 venv/bin/python -m unittest
systemctl restart freelance-bot
sleep 3
systemctl --no-pager status freelance-bot
