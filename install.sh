#!/usr/bin/env bash
# Первая установка на Ubuntu/Debian: sudo bash deploy/install.sh
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Запустите от root: sudo bash deploy/install.sh"; exit 1; }
DIR="$(cd "$(dirname "$0")/.." && pwd)"
case "$DIR" in
  *" "*|/root/*|/home/*) echo "Клонируйте репозиторий в /opt/freelance_bot (сейчас: $DIR)"; exit 1;;
esac

apt-get update
apt-get install -y python3 python3-venv git nano
id bot >/dev/null 2>&1 || useradd --system --user-group --home "$DIR" --shell /usr/sbin/nologin bot

python3 -m venv "$DIR/venv"
"$DIR/venv/bin/pip" install -r "$DIR/requirements.txt"

mkdir -p "$DIR/data"
# перенос базы, если бот раньше хранил её в корне папки
if [ -f "$DIR/bot.db" ] && [ ! -f "$DIR/data/bot.db" ]; then
  systemctl stop freelance-bot 2>/dev/null || true
  mv "$DIR"/bot.db* "$DIR/data/"
fi
chown -R bot:bot "$DIR/data"

[ -f "$DIR/.env" ] || cp "$DIR/.env.example" "$DIR/.env"
chown root:bot "$DIR/.env"
chmod 640 "$DIR/.env"

cat > /etc/systemd/system/freelance-bot.service <<UNIT
[Unit]
Description=Freelance Telegram bot
After=network-online.target
Wants=network-online.target

[Service]
User=bot
WorkingDirectory=$DIR
Environment=DB_PATH=$DIR/data/bot.db
ExecStart=$DIR/venv/bin/python bot.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable freelance-bot

if grep -Eq '^BOT_TOKEN=.+' "$DIR/.env"; then
  systemctl restart freelance-bot
  echo "Готово, бот запущен. Логи: journalctl -u freelance-bot -f"
else
  echo "Осталось: nano $DIR/.env  (впишите BOT_TOKEN), затем systemctl restart freelance-bot"
fi
