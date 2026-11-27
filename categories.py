"""Категории из меню и определение категории заказа по ключевым словам."""
import re

GROUPS = [("ИИ 🤖", ["ai"]),
          ("Разработка и IT 💻", ["scripts", "desktop", "mobile", "sites", "backend", "layout",
                                  "parsing", "db", "devops", "bots", "builders"])]

CATEGORIES = {
    "ai": ("🤖", "AI Автоматизация"),
    "scripts": ("⚙️", "Скрипты и автоматизация"),
    "desktop": ("🖥", "Desktop приложения"),
    "mobile": ("📱", "Мобильная разработка"),
    "sites": ("🔑", "Сайты под ключ"),
    "backend": ("🔧", "Back-end"),
    "layout": ("🔨", "Верстка сайтов"),
    "parsing": ("🕷", "Парсинг и сбор данных"),
    "db": ("🗄", "Базы данных и SQL"),
    "devops": ("🛠", "DevOps и серверы"),
    "bots": ("🤖", "Чат-боты"),
    "builders": ("🧩", "Конструкторы сайтов"),
}

# Порядок важен: сначала узкие категории, потом широкие.
RULES = [
    ("ai", r"\bии\b|\bai\b|нейросет|искусственн\w+ интеллект|chatgpt|\bgpt|\bllm\b|машинн\w+ обучен|\bn8n\b|ии[- ]агент"),
    ("bots", r"чат[- ]?бот|телеграм\w*[- ]бот|telegram[- ]?бот|\bбот(а|ы|ов|у|ом)?\b|\bbot\b"),
    ("parsing", r"парс(ер|инг|ить)|спарсить|scrap|сбор\w* данных|собрать базу"),
    ("builders", r"тильд|\btilda\b|\bwix\b|конструктор\w* сайт|taplink|webflow|\bzero[- ]block"),
    ("mobile", r"мобильн\w+ (приложен|разработ)|\bandroid\b|\bios\b|flutter|react native|swift|kotlin"),
    ("desktop", r"десктоп|desktop|\bwpf\b|winforms|\bqt\b|electron|программ\w+ (для|под) (windows|пк|компьютер)"),
    ("devops", r"devops|docker|kubernetes|nginx|\bvps\b|сервер(а|е|ов|ы)?\b|ci/cd|настро\w+ хостинг"),
    ("db", r"баз\w* данных|\bsql\b|mysql|postgres|mongodb|clickhouse"),
    ("layout", r"в[её]рстк|свер(стать|стай)|\bhtml\b|\bcss\b|figma.{0,40}код"),
    ("sites", r"сайт\w* под ключ|(созда|разработ|сдела)\w* (\w+ )?(сайт|лендинг|интернет[- ]магазин)|лендинг|интернет[- ]магазин|wordpress|битрикс|bitrix|opencart"),
    ("backend", r"back[- ]?end|б[эе]к[- ]?енд|\bapi\b|django|fastapi|laravel|\bphp\b|node\.?js|golang|интеграц"),
    ("scripts", r"скрипт|автоматизац|автоматизир|макрос|\bpython\b|\bvba\b|google (sheets|таблиц)|плагин|расширени\w+ (для )?(браузер|chrome)"),
]
_RULES = [(key, re.compile(rx, re.IGNORECASE)) for key, rx in RULES]


def detect(title, description=""):
    """Сначала смотрим заголовок, затем описание. None — заказ не из наших категорий."""
    for text in (title, description):
        for key, rx in _RULES:
            if rx.search(text or ""):
                return key
    return None


def label(key):
    emoji, name = CATEGORIES[key]
    return f"{emoji} {name}"
