"""Проверка парсеров без Telegram: python check_sources.py"""
import logging

import categories
import sources

logging.basicConfig(level=logging.WARNING)

for name, url, orders, error in sources.fetch_all():
    print(f"\n=== {name}  {url}")
    if orders is None:
        print("ОШИБКА:", error)
        continue
    print("Получено заказов:", len(orders))
    for o in orders[:3]:
        print(f"  - [{categories.detect(o.title, o.description)}] {o.title} | {o.budget} | {o.url}")
