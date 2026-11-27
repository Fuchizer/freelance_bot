"""Парсеры бирж. Каждый возвращает список Order."""
import html
import json
import logging
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass

import requests

import config

log = logging.getLogger("parser")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/130.0 Safari/537.36",
    "Accept-Language": "ru-RU,ru;q=0.9",
}


@dataclass
class Order:
    source: str
    ext_id: str
    title: str
    description: str
    url: str
    budget: str = ""


def clean(text):
    text = html.unescape(str(text or ""))
    text = re.sub(r"<br\s*/?>|</p>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text).replace("\r", "")
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def parse_rss(content, source):
    orders = []
    for item in ET.fromstring(content).iter("item"):
        title = clean(item.findtext("title"))
        url = (item.findtext("link") or "").strip()
        if not title or not url.startswith(("http://", "https://")):
            continue
        budget = ""
        m = re.search(r"\(\s*Бюджет:\s*([^)]*)\)", title, flags=re.I)
        if m:
            budget = m.group(1).strip()
            title = (title[:m.start()] + title[m.end():]).strip()
        number = re.search(r"/projects/(\d+)", url)
        ext_id = number.group(1) if number else (item.findtext("guid") or url).strip()
        orders.append(Order(source, ext_id, title, clean(item.findtext("description")), url, budget))
    return orders


def _find_wants(node):
    """Ищет список заказов 'wants' на любой глубине: вложенность у Kwork менялась."""
    if isinstance(node, dict):
        wants = node.get("wants")
        if isinstance(wants, list) and wants and isinstance(wants[0], dict):
            return wants
        children = node.values()
    elif isinstance(node, list):
        children = node
    else:
        return []
    for child in children:
        found = _find_wants(child)
        if found:
            return found
    return []


def parse_kwork(page):
    m = re.search(r"window\.stateData\s*=\s*", page)
    if not m:
        raise ValueError("на странице Kwork нет window.stateData (капча или изменилась разметка)")
    data, _ = json.JSONDecoder().raw_decode(page, m.end())
    orders = []
    for want in _find_wants(data):
        if not want.get("id") or not want.get("name"):
            continue
        try:
            budget = f"{int(float(want['priceLimit']))} ₽"
        except (KeyError, TypeError, ValueError):
            budget = ""
        orders.append(Order("Kwork", str(want["id"]), clean(want["name"]),
                            clean(want.get("description")),
                            f"https://kwork.ru/projects/{int(want['id'])}/view", budget))
    return orders


def parse_tg(page, channel):
    """Публичный канал через веб-превью t.me/s/<канал>. Отдаём новые посты первыми."""
    if "tgme_widget_message" not in page:
        raise ValueError("нет веб-превью t.me/s/ (канал закрыт, это группа или имя неверное)")
    orders = []
    for chunk in re.split(r'(?=data-post=")', page)[1:]:
        post = re.match(r'data-post="[^"/]+/(\d+)"', chunk)
        body = re.search(r'<div class="[^"]*js-message_text[^"]*"[^>]*>(.*?)</div>', chunk, flags=re.S)
        if not post or not body:
            continue
        text = clean(body.group(1))
        if not text:
            continue
        first = text.split("\n", 1)[0]
        title = first if len(first) <= 120 else first[:117].rstrip() + "…"
        orders.append(Order(f"@{channel}", post.group(1), title, text,
                            f"https://t.me/{channel}/{post.group(1)}"))
    return orders[::-1]


def parse_habr(page):
    """Habr Freelance: берём ссылки /tasks/<id>. Описания в списке нет, категория — по заголовку."""
    titles = {}
    for m in re.finditer(r'<a[^>]+href="(?:https://freelance\.habr\.com)?/tasks/(\d+)"[^>]*>(.*?)</a>',
                         page, flags=re.S | re.I):
        title = clean(m.group(2))
        if len(title) >= 6 and len(title) > len(titles.get(m.group(1), "")):
            titles[m.group(1)] = title
    if not titles:
        raise ValueError("на странице Habr Freelance нет ссылок /tasks/ (защита или изменилась разметка)")
    return [Order("Habr Freelance", i, t, "", f"https://freelance.habr.com/tasks/{i}")
            for i, t in titles.items()]


def _get(url):
    proxies = {"http": config.PARSER_PROXY, "https": config.PARSER_PROXY} if config.PARSER_PROXY else None
    r = requests.get(url, headers=HEADERS, timeout=25, proxies=proxies)
    r.raise_for_status()
    return r


def jobs():
    for url in config.FL_FEEDS:
        yield "FL.ru", url, lambda u: parse_rss(_get(u).content, "FL.ru")
    for url in config.KWORK_URLS:
        yield "Kwork", url, lambda u: parse_kwork(_get(u).text)
    for url in config.HABR_URLS:
        yield "Habr Freelance", url, lambda u: parse_habr(_get(u).text)
    for channel in config.TG_CHANNELS:
        yield f"@{channel}", f"https://t.me/s/{channel}", lambda u, c=channel: parse_tg(_get(u).text, c)
    for name, url in config.EXTRA_RSS:
        yield name, url, lambda u, n=name: parse_rss(_get(u).content, n)


def fetch_all():
    """[(название, url, заказы | None, текст ошибки)] — сбой одной биржи не мешает другим."""
    result = []
    for name, url, load in jobs():
        try:
            orders = load(url)
            log.info("%s: получено %d", name, len(orders))
            result.append((name, url, orders, ""))
        except Exception as e:  # noqa: BLE001
            log.warning("%s (%s): %s", name, url, e)
            result.append((name, url, None, str(e)))
        time.sleep(config.SOURCE_DELAY)
    return result
