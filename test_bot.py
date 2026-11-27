import json
import time
import unittest

import categories
import config
import sources
from bot import Bot, hide_contacts
from db import DB

RSS = """<?xml version="1.0" encoding="windows-1251"?><rss><channel><item>
<title>Нужен телеграм бот (Бюджет: 5000 &#8381;)</title>
<link>https://www.fl.ru/projects/123/bot.html</link>
<description><![CDATA[Сделать бота. Пишите @ivan_petrov]]></description></item></channel></rss>""".encode("cp1251")

KWORK = '<script>window.stateData=' + json.dumps({"a": {"wants": [{
    "id": 7, "name": "Парсер сайта", "description": "Нужно &quot;собрать&quot;", "priceLimit": "1500.00"}]}}) + \
    ';window.firebaseConfig={};</script>'


TG_PAGE = """<div class="tgme_widget_message_wrap"><div class="tgme_widget_message" data-post="jobs/10">
<a class="tgme_widget_message_reply"><div class="tgme_widget_message_text js-message_reply_text">ЧУЖОЙ ОТВЕТ</div></a>
<div class="tgme_widget_message_text js-message_text" dir="auto">Нужен <b>телеграм бот</b><br/>Бюджет 5000, писать @ivan_petrov</div></div></div>
<div class="tgme_widget_message_wrap"><div class="tgme_widget_message" data-post="jobs/11">
<div class="tgme_widget_message_photo_wrap"></div></div></div>
<div class="tgme_widget_message_wrap"><div class="tgme_widget_message" data-post="jobs/12">
<div class="tgme_widget_message_text js-message_text" dir="auto">Спарсить каталог</div></div></div>"""

HABR = """<a href="/tasks/501">3 отклика</a><a href="/tasks/501" class="x">Нужен парсер маркетплейса</a>
<a href="https://freelance.habr.com/tasks/502">Сделать лендинг</a>"""


class FakeTG:
    def __init__(self):
        self.calls = []

    def call(self, method, **kw):
        self.calls.append((method, kw))
        return {"message_id": 77}

    def dump(self):
        return json.dumps(self.calls, ensure_ascii=False)


class T(unittest.TestCase):
    def setUp(self):
        config.PLANS, config.ADMIN_IDS, config.LLM_API_KEY = {30: 300}, {1}, ""
        self.tg, self.db = FakeTG(), DB(":memory:")
        self.bot = Bot(self.tg, self.db)
        self.bot.background = lambda f, *a: f(*a)

    def order(self):
        return self.db.add_order(sources.Order("FL.ru", "1", "Бот", "пишите @ivan_petrov",
                                               "https://www.fl.ru/projects/1/x.html"), "bots")

    def press(self, data, uid=5):
        self.tg.calls.clear()
        self.bot.handle({"callback_query": {"id": "q", "from": {"id": uid}, "data": data,
                                            "message": {"message_id": 1, "chat": {"id": uid, "type": "private"}}}})
        return self.tg.dump()

    def test_parsers(self):
        o = sources.parse_rss(RSS, "FL.ru")[0]
        self.assertEqual((o.ext_id, o.title, o.budget), ("123", "Нужен телеграм бот", "5000 ₽"))
        k = sources.parse_kwork(KWORK)[0]
        self.assertEqual((k.ext_id, k.budget, k.description), ("7", "1500 ₽", 'Нужно "собрать"'))
        with self.assertRaises(ValueError):
            sources.parse_kwork("<html>captcha</html>")

    def test_categories(self):
        for title, key in [("Агент ИИ в области стройки", "ai"), ("Нужен чат-бот", "bots"),
                           ("Спарсить каталог", "parsing"), ("Сверстать макет", "layout"),
                           ("Лендинг на Тильде", "builders"), ("Работа для копирайтера", None)]:
            self.assertEqual(categories.detect(title), key, title)

    def test_hide_contacts(self):
        out = hide_contacts("a@mail.ru @ivan_petrov +7 (999) 123-45-67 89991234567 https://x.ru/a site.com t.me/abc")
        for secret in ("mail", "ivan", "999", "x.ru", "site.com", "t.me"):
            self.assertNotIn(secret, out)
        self.assertEqual(hide_contacts("бюджет 15000 рублей"), "бюджет 15000 рублей")

    def test_locked_without_subscription(self):
        oid = self.order()
        card = json.dumps(self.bot.card(5, self.db.order(oid)), ensure_ascii=False)
        for secret in ("fl.ru", "FL.ru", "ivan_petrov"):
            self.assertNotIn(secret, card)
        for data in (f"go:{oid}", f"ai:{oid}"):
            out = self.press(data)
            self.assertIn("только с подпиской", out)
            self.assertNotIn("fl.ru", out)
            self.assertNotIn("Черновик", out)

    def test_open_with_subscription_and_expiry(self):
        oid = self.order()
        self.db.extend(5, 1)
        self.assertIn("https://www.fl.ru/projects/1", self.press(f"go:{oid}"))
        self.assertIn("Черновик", self.press(f"ai:{oid}"))
        self.db.run("UPDATE users SET sub_until=1 WHERE id=5")
        self.assertNotIn("fl.ru", self.press(f"go:{oid}"))

    def test_payment(self):
        q = {"id": "p", "invoice_payload": "sub:30", "currency": "XTR", "total_amount": 1}
        self.bot.handle({"pre_checkout_query": q})
        self.assertFalse(self.tg.calls[-1][1]["ok"])
        self.bot.handle({"pre_checkout_query": {**q, "total_amount": 300}})
        self.assertTrue(self.tg.calls[-1][1]["ok"])
        self.assertFalse(self.db.has_sub(5))
        msg = {"message": {"from": {"id": 5}, "chat": {"type": "private"}, "successful_payment": {
            "invoice_payload": "sub:30", "currency": "XTR", "total_amount": 300,
            "telegram_payment_charge_id": "c1"}}}
        self.bot.handle(msg)
        until = self.db.user(5)["sub_until"]
        self.bot.handle(msg)  # повтор не продлевает
        self.assertEqual(self.db.user(5)["sub_until"], until)
        self.assertTrue(self.db.has_sub(5))
        self.assertIn("sendInvoice", self.press("buy:30"))

    def test_yookassa(self):
        config.YOOKASSA_TOKEN, config.PLANS_RUB, config.YK_RECEIPT = "tok", {30: 499}, True
        config.YK_VAT_CODE, config.YK_TAX_SYSTEM = 1, 2
        self.assertIn("499 ₽", json.dumps(self.bot.subscription(5), ensure_ascii=False))
        out = self.press("buyrub:30")
        self.assertIn("sendInvoice", out)
        kw = self.tg.calls[-1][1]
        self.assertEqual((kw["currency"], kw["prices"][0]["amount"], kw["payload"]), ("RUB", 49900, "yk:30"))
        receipt = json.loads(kw["provider_data"])["receipt"]
        self.assertEqual(receipt["items"][0]["amount"]["value"], "499.00")
        self.assertEqual(receipt["tax_system_code"], 2)
        self.assertNotIn("sendInvoice", self.press("buyrub:7"))  # тарифа нет — счёта нет
        q = {"id": "p", "invoice_payload": "yk:30", "currency": "RUB", "total_amount": 49900}
        self.bot.handle({"pre_checkout_query": q})
        self.assertTrue(self.tg.calls[-1][1]["ok"])
        for bad in ({**q, "total_amount": 100}, {**q, "currency": "XTR"}):
            self.bot.handle({"pre_checkout_query": bad})
            self.assertFalse(self.tg.calls[-1][1]["ok"])
        msg = {"message": {"from": {"id": 5}, "chat": {"type": "private"}, "successful_payment": {
            "invoice_payload": "yk:30", "currency": "RUB", "total_amount": 49900,
            "telegram_payment_charge_id": "r1"}}}
        self.bot.handle(msg)
        self.bot.handle(msg)  # повтор не продлевает
        self.assertTrue(self.db.has_sub(5))
        self.assertLess(self.db.user(5)["sub_until"], time.time() + 31 * 86400)
        row = self.db.one("SELECT currency, stars FROM payments WHERE charge_id='r1'")
        self.assertEqual((row["currency"], row["stars"]), ("RUB", 49900))
        config.YOOKASSA_TOKEN = ""  # выключено — рубли не принимаются
        self.assertIsNone(Bot.plan_from("yk:30", "RUB", 49900))
        self.assertNotIn("buyrub", json.dumps(self.bot.subscription(5)))
        config.YK_RECEIPT = False

    def test_new_sources(self):
        posts = sources.parse_tg(TG_PAGE.encode().decode(), "jobs")
        self.assertEqual([p.ext_id for p in posts], ["12", "10"])  # новые первыми, фото без текста пропущено
        self.assertEqual((posts[1].title, posts[1].url), ("Нужен телеграм бот", "https://t.me/jobs/10"))
        self.assertIn("@ivan_petrov", posts[1].description)
        self.assertNotIn("ЧУЖОЙ", posts[1].description)
        with self.assertRaises(ValueError):
            sources.parse_tg("<html>nope</html>", "jobs")
        h = sources.parse_habr(HABR)
        self.assertEqual([(o.ext_id, o.title) for o in h],
                         [("501", "Нужен парсер маркетплейса"), ("502", "Сделать лендинг")])
        with self.assertRaises(ValueError):
            sources.parse_habr("<html></html>")
        self.assertEqual(config._channel("https://t.me/s/Jobs_chan/"), "Jobs_chan")
        self.assertEqual(config._channel("@jobs"), "jobs")

    def test_report(self):
        config.ADMIN_IDS = {1}
        self.assertIn("Первый опрос", self.bot.report())
        res = [("FL.ru", "u", [0] * 30, ""), ("Kwork", "u2", None, "капча")]
        self.bot.record(res, [1, 2], time.time() - 3)
        text = self.bot.report()
        for part in ("Опросов: 1", "новых заказов: <b>2</b>", "1/2 работают", "FL.ru: 30", "Kwork — капча"):
            self.assertIn(part, text)
        self.tg.calls.clear()
        self.bot.send_report()                       # первого сообщения нет — отправляем
        self.assertEqual(self.tg.calls[-1][0], "sendMessage")
        self.assertEqual(self.db.kv_get("report_msg:1"), "77")
        self.bot.send_report()                       # дальше только правим
        self.assertEqual(self.tg.calls[-1][0], "editMessageText")
        self.assertEqual(self.tg.calls[-1][1]["message_id"], 77)

    def test_grant_admin_only(self):
        def say(uid, text):
            self.bot.handle({"message": {"from": {"id": uid}, "chat": {"type": "private"}, "text": text}})
        say(5, "/grant 5 30")
        self.assertFalse(self.db.has_sub(5))
        say(1, "/grant 5 30")
        self.assertTrue(self.db.has_sub(5))

    def test_collect_and_broadcast(self):
        self.db.user(5)
        a = sources.Order("X", "1", "Нужен бот", "", "https://x/1")
        b = sources.Order("X", "2", "Нужен парсер", "", "https://x/2")
        self.assertEqual(self.bot.collect([("X", "u", [a], "")]), [])
        new = self.bot.collect([("X", "u", [b, a], "")])
        self.assertEqual(len(new), 1)
        self.bot.broadcast(new)
        self.assertEqual(self.db.today_count(5, 0), 1)
        self.assertEqual(self.bot.collect([("X", "u", [b, a], "")]), [])

    def test_menu_settings(self):
        self.assertIn("Главное меню", self.bot.menu(5)[0])
        self.press("cat:ai")
        self.assertNotIn("ai", self.db.selected(5))
        self.press("all:0")
        self.assertEqual(self.db.selected(5), set())
        self.press("search")
        self.assertEqual(self.db.user(5)["search_on"], 0)


if __name__ == "__main__":
    unittest.main()
