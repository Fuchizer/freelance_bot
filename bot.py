import html
import json
import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone

import requests

import ai
import categories as cat
import config
import sources
from db import DB

log = logging.getLogger("bot")
MSK = timezone(timedelta(hours=3))
LOCKED = "🔒 Откликнуться можно только с подпиской. Меню → 👤 Подписка"


class TelegramError(Exception):
    def __init__(self, code, text, retry_after=0):
        super().__init__(f"{code}: {text}")
        self.code, self.retry_after = code, retry_after


class Telegram:
    def __init__(self, token):
        self.base = f"https://api.telegram.org/bot{token}/"
        self.token = token

    def call(self, method, _timeout=30, **params):
        for attempt in range(3):
            try:
                data = requests.post(self.base + method, json=params, timeout=_timeout).json()
            except (requests.RequestException, ValueError) as e:
                # не даём токену попасть в лог вместе с URL
                raise TelegramError(0, str(e).replace(self.token, "***")) from None
            if data.get("ok"):
                return data["result"]
            wait = data.get("parameters", {}).get("retry_after", 0)
            if data.get("error_code") == 429 and attempt < 2:
                time.sleep(wait + 1)
                continue
            raise TelegramError(data.get("error_code"), data.get("description"), wait)


def esc(text):
    return html.escape(str(text), quote=False)


def hide_contacts(text):
    """Без подписки вырезаем из текста ссылки, почту, телефоны и ники."""
    for rx in (r"(?:https?://|www\.)\S+",
               r"\b(?:t\.me|wa\.me|vk\.com|vk\.me)/\S+",
               r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+",
               r"(?<!\w)@\w{4,}",
               r"(?:\+7|(?<!\d)8)[\s\-(]*\d{3}[\s\-)]*\d{3}[\s-]*\d{2}[\s-]*\d{2}(?!\d)",
               r"\+\d[\d\s\-()]{8,}\d",
               r"\b[\w-]+\.(?:ru|рф|com|net|org|su|io|me|pro|online|site)\b(?:/\S*)?"):
        text = re.sub(rx, "[скрыто]", text, flags=re.I)
    return text


def button(text, data):
    return {"text": text, "callback_data": data}


class Bot:
    def __init__(self, tg, db):
        self.tg, self.db = tg, db
        self.started = time.time()
        self.cycle = 0
        self.last = None               # итог последнего опроса
        self.new_total = self.sent_total = 0

    def send(self, chat, text, keyboard=None):
        params = {"chat_id": chat, "text": text, "parse_mode": "HTML",
                  "link_preview_options": {"is_disabled": True}}
        if keyboard:
            params["reply_markup"] = {"inline_keyboard": keyboard}
        return self.tg.call("sendMessage", **params)

    def edit(self, msg, text, keyboard):
        try:
            self.tg.call("editMessageText", chat_id=msg["chat"]["id"], message_id=msg["message_id"],
                         text=text, parse_mode="HTML", reply_markup={"inline_keyboard": keyboard})
        except TelegramError as e:
            if "not modified" not in str(e):
                raise

    # ---------- экраны
    def menu(self, uid):
        chosen = self.db.selected(uid)
        lines = ["<b>Главное меню</b> 🏠"]
        for group, keys in cat.GROUPS:
            picked = [f"      {cat.label(k)}" for k in keys if k in chosen]
            if picked:
                lines += ["", f"<b>{group}:</b>", *picked]
        if not chosen:
            lines += ["", "Категории не выбраны — загляните в настройки."]
        midnight = datetime.now(MSK).replace(hour=0, minute=0, second=0, microsecond=0)
        lines += ["", f"Уведомлений сегодня: <b>{self.db.today_count(uid, int(midnight.timestamp()))}</b>"]
        on = self.db.user(uid)["search_on"]
        keyboard = [[button("🔍 Поиск: Активен 🟢" if on else "🔍 Поиск: Выключен 🔴", "search")],
                    [button("📬 Последние заказы", "latest")],
                    [button("⚙️ Настройки", "settings")],
                    [button("👤 Подписка", "sub")]]
        return "\n".join(lines), keyboard

    def settings(self, uid):
        chosen = self.db.selected(uid)
        keyboard = [[button(("✅ " if k in chosen else "▫️ ") + cat.label(k), f"cat:{k}")]
                    for k in cat.CATEGORIES]
        keyboard.append([button("Выбрать все", "all:1"), button("Снять все", "all:0")])
        keyboard.append([button("⬅️ Меню", "menu")])
        return "⚙️ <b>Выберите категории</b>", keyboard

    def subscription(self, uid):
        until = self.db.user(uid)["sub_until"]
        if until > time.time():
            status = f"✅ Активна до <b>{datetime.fromtimestamp(until, MSK):%d.%m.%Y %H:%M}</b> МСК"
        else:
            status = "❌ Не активна"
        how = "картой (ЮKassa) или в Telegram Stars" if self.yk_enabled() else "в Telegram Stars"
        text = (f"👤 <b>Подписка</b>\n\n{status}\n\nС подпиской доступны: отклик на заказ, "
                "ссылка на объявление, источник, контакты и ИИ отклик.\n\n"
                f"Оплата {how}. Вопросы по оплате: {esc(config.SUPPORT)}")
        keyboard = []
        if self.yk_enabled():
            keyboard += [[button(f"💳 {days} дн. — {price} ₽", f"buyrub:{days}")]
                         for days, price in sorted(config.PLANS_RUB.items())]
        keyboard += [[button(f"⭐ {days} дн. — {price} звёзд", f"buy:{days}")]
                     for days, price in sorted(config.PLANS.items())]
        keyboard.append([button("⬅️ Меню", "menu")])
        return text, keyboard

    def card(self, uid, order):
        paid = self.db.has_sub(uid)
        title, desc = order["title"], order["description"]
        if not paid:
            title, desc = hide_contacts(title), hide_contacts(desc)
        if len(desc) > 2000:
            desc = desc[:2000].rstrip() + "…"
        lines = [f"<b>{esc(title[:250])}</b>", "",
                 f"📋 ID: <code>{order['id']}</code>",
                 f"🔗 Источник: <b>{esc(order['source']) if paid else 'Биржа'}</b>",
                 f"🎯 Категория: <b>{cat.label(order['category'])}</b>"]
        if order["budget"]:
            lines.append(f"💰 Бюджет: <b>{esc(order['budget'])}</b>")
        lines += ["", esc(desc)]
        if not paid:
            lines += ["", "❗ <i>Для отображения контактных данных и источника "
                          "необходимо приобрести подписку.</i>"]
        lock = "" if paid else "🔒 "
        # Ссылки в кнопках нет намеренно: подписка проверяется при каждом нажатии.
        keyboard = [[button(f"{lock}🤖 ИИ отклик", f"ai:{order['id']}")],
                    [button(f"{lock}🔗 Перейти к объявлению", f"go:{order['id']}"),
                     button("👎", "hide")]]
        return "\n".join(lines), keyboard

    # ---------- обработка обновлений
    def handle(self, update):
        if "pre_checkout_query" in update:
            self.pre_checkout(update["pre_checkout_query"])
        elif "callback_query" in update:
            self.callback(update["callback_query"])
        elif "message" in update:
            self.message(update["message"])

    def message(self, msg):
        if msg["chat"]["type"] != "private":
            return
        uid = msg["from"]["id"]
        if "successful_payment" in msg:
            return self.paid(uid, msg["successful_payment"])
        parts = (msg.get("text") or "").split()
        cmd = parts[0].lower() if parts else ""
        self.db.user(uid)
        if cmd == "/id":
            self.send(uid, f"Ваш ID: <code>{uid}</code>")
        elif cmd in ("/paysupport", "/support"):
            self.send(uid, f"По вопросам оплаты и возврата напишите: {esc(config.SUPPORT)}")
        elif cmd == "/terms":
            self.send(uid, "Подписка открывает доступ к ссылкам на объявления и откликам на выбранный "
                           "срок. Оплата картой проходит через ЮKassa, данные карты бот не видит. "
                           "Заказы публикуются на сторонних биржах; бот не гарантирует их "
                           "получение. Правила самих бирж действуют отдельно.")
        elif cmd == "/report" and uid in config.ADMIN_IDS:
            self.db.kv_set(f"report_msg:{uid}", "")   # новое сообщение внизу чата
            self.send_report([uid])
        elif cmd in ("/grant", "/revoke", "/stats") and uid in config.ADMIN_IDS:
            self.admin(uid, cmd, parts[1:])
        else:
            self.send(uid, *self.menu(uid))

    def admin(self, uid, cmd, args):
        try:
            if cmd == "/grant":
                target, days = int(args[0]), int(args[1])
                self.db.extend(target, days)
                self.send(uid, f"Выдано {days} дн. пользователю {target}")
            elif cmd == "/revoke":
                self.db.revoke(int(args[0]))
                self.send(uid, "Подписка отключена")
            else:
                users = self.db.one("SELECT COUNT(*) c, COALESCE(SUM(sub_until>?),0) s FROM users",
                                    (int(time.time()),))
                orders = self.db.one("SELECT COUNT(*) c FROM orders")["c"]
                stars = self.db.one("SELECT COALESCE(SUM(stars),0) s FROM payments "
                                    "WHERE currency='XTR'")["s"]
                rub = self.db.one("SELECT COALESCE(SUM(stars),0) s FROM payments "
                                  "WHERE currency='RUB'")["s"] / 100
                self.send(uid, f"Пользователей: {users['c']}\nС подпиской: {users['s']}\n"
                               f"Заказов в базе: {orders}\nПолучено звёзд: {stars}\n"
                               f"Получено рублей: {rub:.2f}")
        except (IndexError, ValueError, OverflowError):
            self.send(uid, "Формат: /grant ID ДНИ, /revoke ID, /stats")

    def callback(self, q):
        uid, data, msg = q["from"]["id"], q.get("data", ""), q.get("message")
        action, _, arg = data.partition(":")

        def answer(text="", alert=False):
            try:
                self.tg.call("answerCallbackQuery", callback_query_id=q["id"], text=text, show_alert=alert)
            except TelegramError as e:
                log.warning("callback: %s", e)

        if not msg or msg["chat"]["type"] != "private":
            return answer()
        self.db.user(uid)

        if action in ("ai", "go"):
            if not self.db.has_sub(uid):
                answer(LOCKED, True)
                return self.send(uid, *self.subscription(uid))
            order = self.db.order(int(arg)) if arg.isdigit() else None
            if not order:
                return answer("Заказ не найден", True)
            if action == "go":
                answer()
                return self.send(uid, f"🔗 <b>{esc(order['title'][:250])}</b>\nИсточник: {esc(order['source'])}",
                                 [[{"text": "Открыть и откликнуться ↗", "url": order["url"]}]])
            answer("Готовлю отклик…")
            # запрос к нейросети может идти долго — не тормозим остальных пользователей
            return self.background(self.send_reply, uid, order)

        if action == "hide":
            answer("Скрыто")
            try:
                self.tg.call("deleteMessage", chat_id=uid, message_id=msg["message_id"])
            except TelegramError as e:  # старые сообщения удалить нельзя
                log.info("delete: %s", e)
            return
        answer()
        if action == "buy" and arg.isdigit() and int(arg) in config.PLANS:
            days = int(arg)
            return self.tg.call("sendInvoice", chat_id=uid, title=f"Подписка на {days} дн.",
                                description="Отклики и ссылки на заказы фриланс-бирж",
                                payload=f"sub:{days}", provider_token="", currency="XTR",
                                prices=[{"label": f"{days} дн.", "amount": config.PLANS[days]}])
        if action == "buyrub" and arg.isdigit() and self.yk_enabled() and int(arg) in config.PLANS_RUB:
            return self.invoice_rub(uid, int(arg))
        if action == "latest":
            orders = self.db.latest(self.db.selected(uid))
            if not orders:
                return self.send(uid, "Пока нет заказов по вашим категориям.")
            for order in reversed(orders):
                self.send(uid, *self.card(uid, order))
            return
        if action == "search":
            self.db.set_search(uid, not self.db.user(uid)["search_on"])
        elif action == "cat" and arg in cat.CATEGORIES:
            self.db.set_categories(uid, self.db.selected(uid) ^ {arg})
        elif action == "all":
            self.db.set_categories(uid, set(cat.CATEGORIES) if arg == "1" else set())
        screen = {"settings": self.settings, "cat": self.settings, "all": self.settings,
                  "sub": self.subscription}.get(action, self.menu)
        self.edit(msg, *screen(uid))

    def background(self, func, *args):
        threading.Thread(target=func, args=args, daemon=True).start()

    def send_reply(self, uid, order):
        try:
            text = ai.reply(order)
            self.send(uid, f"🤖 <b>Черновик отклика</b> (нажмите, чтобы скопировать):\n\n"
                           f"<code>{esc(text[:3500])}</code>",
                      [[{"text": "Открыть и откликнуться ↗", "url": order["url"]}]])
        except TelegramError as e:
            log.warning("отклик для %s: %s", uid, e)

    # ---------- оплата
    PAYLOAD = re.compile(r"(sub|yk):(\d+)")      # sub — звёзды, yk — рубли через ЮKassa
    CURRENCY = {"sub": "XTR", "yk": "RUB"}

    @staticmethod
    def yk_enabled():
        return bool(config.YOOKASSA_TOKEN and config.PLANS_RUB)

    def invoice_rub(self, uid, days):
        rub = config.PLANS_RUB[days]
        params = dict(chat_id=uid, title=f"Подписка на {days} дн.",
                      description="Отклики и ссылки на заказы фриланс-бирж",
                      payload=f"yk:{days}", provider_token=config.YOOKASSA_TOKEN, currency="RUB",
                      prices=[{"label": f"{days} дн.", "amount": rub * 100}])  # в копейках
        if config.YK_RECEIPT:
            receipt = {"items": [{"description": f"Подписка на {days} дн.", "quantity": "1.00",
                                  "amount": {"value": f"{rub}.00", "currency": "RUB"},
                                  "vat_code": config.YK_VAT_CODE,
                                  "payment_mode": "full_prepayment", "payment_subject": "service"}]}
            if config.YK_TAX_SYSTEM:
                receipt["tax_system_code"] = config.YK_TAX_SYSTEM
            # чек уходит на e-mail покупателя, поэтому просим его в форме оплаты
            params.update(need_email=True, send_email_to_provider=True,
                          provider_data=json.dumps({"receipt": receipt}, ensure_ascii=False))
        return self.tg.call("sendInvoice", **params)

    @classmethod
    def plan_from(cls, payload, currency, amount):
        m = cls.PAYLOAD.fullmatch(payload or "")
        if not m or cls.CURRENCY[m.group(1)] != currency:
            return None
        days = int(m.group(2))
        if m.group(1) == "sub":
            return days if config.PLANS.get(days) == amount else None
        if not cls.yk_enabled():
            return None
        return days if config.PLANS_RUB.get(days, -1) * 100 == amount else None

    def pre_checkout(self, q):
        ok = self.plan_from(q["invoice_payload"], q["currency"], q["total_amount"]) is not None
        extra = {} if ok else {"error_message": "Тариф изменился. Откройте раздел «Подписка» заново."}
        self.tg.call("answerPreCheckoutQuery", pre_checkout_query_id=q["id"], ok=ok, **extra)

    def paid(self, uid, p):
        # Срок берём из payload: деньги уже списаны, даже если цены с тех пор поменялись.
        m = self.PAYLOAD.fullmatch(p.get("invoice_payload", ""))
        if not m or p.get("currency") != self.CURRENCY[m.group(1)]:
            log.error("неизвестный платёж от %s: %s", uid, p)
            return
        days = int(m.group(2))
        if self.db.add_payment(p["telegram_payment_charge_id"], uid, p["total_amount"], days,
                               p["currency"]):
            self.send(uid, f"✅ Оплата получена. Подписка продлена на {days} дн.")
            self.send(uid, *self.menu(uid))

    # ---------- сбор и рассылка заказов
    def collect(self, results):
        """Сохраняет новые заказы. При первом опросе ленты ничего не рассылает."""
        fresh = []
        for _name, url, orders, _error in results:
            if not orders:
                continue
            first = not self.db.one("SELECT 1 FROM seen_feeds WHERE url=?", (url,))
            for o in reversed(orders):  # старые раньше новых
                category = cat.detect(o.title, o.description)
                if not category:
                    continue
                oid = self.db.add_order(o, category)
                if oid and not first:
                    fresh.append(oid)
            self.db.run("INSERT OR IGNORE INTO seen_feeds VALUES(?)", (url,))
        return fresh

    def broadcast(self, order_ids):
        for oid in order_ids:
            order = self.db.order(oid)
            for user in self.db.all("SELECT id FROM users WHERE search_on=1"):
                uid = user["id"]
                if order["category"] not in self.db.selected(uid):
                    continue
                try:
                    self.send(uid, *self.card(uid, order))
                    self.db.delivered(uid, oid)
                    self.sent_total += 1
                except TelegramError as e:
                    if e.code == 403:  # пользователь заблокировал бота
                        self.db.set_search(uid, False)
                    else:
                        log.warning("отправка %s: %s", uid, e)
                time.sleep(0.05)

    def parser_loop(self):
        while True:
            started = time.time()
            try:
                results = sources.fetch_all()
                fresh = self.collect(results)
                self.record(results, fresh, started)
                self.broadcast(fresh)
            except Exception:  # noqa: BLE001
                log.exception("ошибка в цикле парсера")
            # интервал считаем от начала опроса, а не от конца
            time.sleep(max(1, config.CHECK_INTERVAL - (time.time() - started)))

    # ---------- отчёт админам
    def record(self, results, fresh, started):
        self.cycle += 1
        self.new_total += len(fresh)
        self.last = {"ts": time.time(), "took": time.time() - started, "new": len(fresh),
                     "results": [(n, u, None if o is None else len(o), e) for n, u, o, e in results]}

    def report(self):
        now = time.time()
        up = int(now - self.started)
        lines = [f"📊 <b>Отчёт</b> · {datetime.now(MSK):%d.%m %H:%M:%S} МСК", "",
                 f"⏱ Работает: {up // 86400} д {up % 86400 // 3600} ч {up % 3600 // 60} мин",
                 f"🔄 Опросов: {self.cycle} (каждые {config.CHECK_INTERVAL} с)"]
        if self.last:
            ok = sum(1 for r in self.last["results"] if r[2] is not None)
            lines += [f"🕐 Последний: {int(now - self.last['ts'])} с назад, шёл {self.last['took']:.0f} с",
                      f"🆕 В нём новых заказов: <b>{self.last['new']}</b>",
                      "", f"<b>Источники</b> ({ok}/{len(self.last['results'])} работают):"]
            for name, url, count, error in self.last["results"][:40]:
                lines.append(f"✅ {esc(name)}: {count}" if count is not None
                             else f"❌ {esc(name)} — {esc(error[:90])}")
        else:
            lines.append("⏳ Первый опрос ещё идёт…")
        users = self.db.one("SELECT COUNT(*) c, COALESCE(SUM(sub_until>?),0) s FROM users", (int(now),))
        lines += ["", f"📨 С запуска: новых {self.new_total}, отправлено {self.sent_total}",
                  f"🗂 Заказов в базе: {self.db.one('SELECT COUNT(*) c FROM orders')['c']}",
                  f"👥 Пользователей: {users['c']}, с подпиской: {users['s']}"]
        return "\n".join(lines)[:4000]

    def send_report(self, admins=None):
        """Одно сообщение на админа: правим его, а не шлём новое (без спама и уведомлений)."""
        text = self.report()
        for admin in admins or config.ADMIN_IDS:
            key = f"report_msg:{admin}"
            mid = self.db.kv_get(key)
            try:
                if mid:
                    self.tg.call("editMessageText", chat_id=admin, message_id=int(mid), text=text,
                                 parse_mode="HTML", link_preview_options={"is_disabled": True})
                    continue
                self.db.kv_set(key, self.send(admin, text)["message_id"])
            except TelegramError as e:
                gone = "not found" in str(e).lower() or "can't be edited" in str(e).lower()
                if mid and gone:                      # сообщение удалили — создадим заново
                    self.db.kv_set(key, "")
                elif "not modified" not in str(e):
                    log.warning("отчёт для %s: %s", admin, e)

    def report_loop(self):
        while True:
            time.sleep(config.REPORT_INTERVAL)
            try:
                self.send_report()
            except Exception:  # noqa: BLE001
                log.exception("ошибка отчёта")

    def poll(self):
        offset = 0
        while True:
            try:
                updates = self.tg.call("getUpdates", _timeout=40, offset=offset, timeout=30,
                                       allowed_updates=["message", "callback_query", "pre_checkout_query"])
            except TelegramError as e:
                log.warning("getUpdates: %s", e)
                time.sleep(5)
                continue
            for update in updates:
                try:
                    self.handle(update)
                except Exception:  # noqa: BLE001
                    log.exception("ошибка обработки обновления")
                    msg = update.get("message", {})
                    p = msg.get("successful_payment")
                    if p and not self.db.one("SELECT 1 FROM payments WHERE charge_id=?",
                                             (p["telegram_payment_charge_id"],)):
                        time.sleep(5)
                        break  # платёж не сохранён — получим это обновление ещё раз
                offset = update["update_id"] + 1


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not config.BOT_TOKEN:
        raise SystemExit("Заполните BOT_TOKEN в файле .env")
    bot = Bot(Telegram(config.BOT_TOKEN), DB(config.DB_PATH))
    me = bot.tg.call("getMe")
    log.info("запущен @%s", me["username"])
    threading.Thread(target=bot.parser_loop, daemon=True).start()
    if config.REPORT_INTERVAL and config.ADMIN_IDS:
        threading.Thread(target=bot.report_loop, daemon=True).start()
    try:
        bot.poll()
    except KeyboardInterrupt:
        log.info("остановлен")


if __name__ == "__main__":
    main()
