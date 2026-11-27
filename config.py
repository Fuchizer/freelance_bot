import os
import re

from dotenv import load_dotenv

load_dotenv()


def _list(value, sep=","):
    return [x.strip() for x in value.split(sep) if x.strip()]


BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS = {int(x) for x in _list(os.getenv("ADMIN_IDS", ""))}
SUPPORT = os.getenv("SUPPORT", "администратору бота")
CHECK_INTERVAL = max(30, int(os.getenv("CHECK_INTERVAL") or 60))
# Отчёт админам: одно сообщение, которое бот правит раз в N секунд (0 — выключено).
REPORT_INTERVAL = max(10, int(os.getenv("REPORT_INTERVAL") or 30)) if os.getenv("REPORT_INTERVAL") != "0" else 0
SOURCE_DELAY = float(os.getenv("SOURCE_DELAY") or 1)  # пауза между запросами к источникам, с
DB_PATH = os.getenv("DB_PATH", "bot.db")

def _plans(value):
    return {int(d): int(p) for d, p in (x.split(":") for x in _list(value))}


# {дни: цена в Telegram Stars}
PLANS = _plans(os.getenv("PLANS") or "7:100,30:300,90:750")

# ЮKassa через Telegram Payments. Токен выдаёт @BotFather: /mybots → Payments → ЮKassa.
# {дни: цена в рублях}. Пустой YOOKASSA_TOKEN — оплата картой выключена.
YOOKASSA_TOKEN = os.getenv("YOOKASSA_TOKEN", "").strip()
PLANS_RUB = _plans(os.getenv("PLANS_RUB") or "7:199,30:499,90:1290")
# Чек по 54-ФЗ: включите, если в ЮKassa подключена онлайн-касса (чеки).
YK_RECEIPT = os.getenv("YK_RECEIPT", "0").strip() == "1"
YK_VAT_CODE = int(os.getenv("YK_VAT_CODE") or 1)          # 1 — без НДС
YK_TAX_SYSTEM = int(os.getenv("YK_TAX_SYSTEM") or 0)      # 1 ОСН, 2 УСН доходы, 3 УСН д-р, 0 — не передавать

FL_FEEDS = _list(os.getenv("FL_FEEDS", "https://www.fl.ru/rss/all.xml?category=5"), ";")
KWORK_URLS = _list(os.getenv("KWORK_URLS", "https://kwork.ru/projects?c=11"), ";")
HABR_URLS = _list(os.getenv("HABR_URLS", "https://freelance.habr.com/tasks"), ";")


def _channel(x):
    x = re.sub(r"^(https?://)?(t\.me/(s/)?)?@?", "", x.strip(), flags=re.I)
    return x.split("/")[0].split("?")[0]


# публичные Telegram-каналы с заказами: TG_CHANNELS=chan1,@chan2,https://t.me/chan3
TG_CHANNELS = [c for c in map(_channel, _list(os.getenv("TG_CHANNELS", ""))) if c]
EXTRA_RSS = [tuple(x.split("|", 1)) for x in _list(os.getenv("EXTRA_RSS", ""), ";") if "|" in x]
PARSER_PROXY = os.getenv("PARSER_PROXY", "").strip()

LLM_API_URL = os.getenv("LLM_API_URL", "")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "")
ABOUT_ME = os.getenv("ABOUT_ME", "")
