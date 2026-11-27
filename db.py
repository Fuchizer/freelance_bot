import sqlite3
import threading
import time

from categories import CATEGORIES

DAY = 86400


class DB:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.con = sqlite3.connect(path, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.con.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY, search_on INTEGER NOT NULL DEFAULT 1,
            categories TEXT NOT NULL, sub_until INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS orders(
            id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT, ext_id TEXT, title TEXT,
            description TEXT, url TEXT, budget TEXT, category TEXT, created INTEGER,
            UNIQUE(source, ext_id));
        CREATE TABLE IF NOT EXISTS deliveries(
            user_id INTEGER, order_id INTEGER, ts INTEGER, PRIMARY KEY(user_id, order_id));
        CREATE TABLE IF NOT EXISTS payments(
            charge_id TEXT PRIMARY KEY, user_id INTEGER, stars INTEGER, days INTEGER, ts INTEGER);
        CREATE TABLE IF NOT EXISTS seen_feeds(url TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT);
        """)
        # миграция: валюта платежа (XTR — звёзды, RUB — копейки в колонке stars)
        cols = [r["name"] for r in self.con.execute("PRAGMA table_info(payments)")]
        if "currency" not in cols:
            self.con.execute("ALTER TABLE payments ADD COLUMN currency TEXT NOT NULL DEFAULT 'XTR'")
            self.con.commit()

    def run(self, sql, args=()):
        with self.lock, self.con:
            return self.con.execute(sql, args)

    def all(self, sql, args=()):
        with self.lock:
            return self.con.execute(sql, args).fetchall()

    def one(self, sql, args=()):
        rows = self.all(sql, args)
        return rows[0] if rows else None

    def kv_get(self, key):
        row = self.one("SELECT value FROM kv WHERE key=?", (key,))
        return row["value"] if row else None

    def kv_set(self, key, value):
        self.run("INSERT INTO kv VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, str(value)))

    # --- пользователи
    def user(self, uid):
        self.run("INSERT OR IGNORE INTO users(id, categories) VALUES(?, ?)",
                 (uid, ",".join(CATEGORIES)))
        return self.one("SELECT * FROM users WHERE id=?", (uid,))

    def selected(self, uid):
        return set(filter(None, self.user(uid)["categories"].split(",")))

    def set_categories(self, uid, keys):
        self.run("UPDATE users SET categories=? WHERE id=?",
                 (",".join(k for k in CATEGORIES if k in keys), uid))

    def set_search(self, uid, on):
        self.run("UPDATE users SET search_on=? WHERE id=?", (int(on), uid))

    # --- подписка
    def has_sub(self, uid):
        return self.user(uid)["sub_until"] > time.time()

    def extend(self, uid, days):
        with self.lock:
            until = max(self.user(uid)["sub_until"], int(time.time())) + days * DAY
            self.run("UPDATE users SET sub_until=? WHERE id=?", (until, uid))
            return until

    def revoke(self, uid):
        self.run("UPDATE users SET sub_until=0 WHERE id=?", (uid,))

    def add_payment(self, charge_id, uid, amount, days, currency="XTR"):
        """Атомарно сохраняет платёж и продлевает подписку. False — уже был учтён."""
        with self.lock, self.con:
            self.con.execute("INSERT OR IGNORE INTO users(id, categories) VALUES(?, ?)",
                             (uid, ",".join(CATEGORIES)))
            cur = self.con.execute("INSERT OR IGNORE INTO payments"
                                   "(charge_id, user_id, stars, days, ts, currency) VALUES(?,?,?,?,?,?)",
                                   (charge_id, uid, amount, days, int(time.time()), currency))
            if not cur.rowcount:
                return False
            self.con.execute("UPDATE users SET sub_until=MAX(sub_until, ?) + ? WHERE id=?",
                             (int(time.time()), days * DAY, uid))
            return True

    # --- заказы
    def add_order(self, o, category):
        """id нового заказа или None, если такой уже есть."""
        cur = self.run("INSERT OR IGNORE INTO orders(source, ext_id, title, description, url,"
                       " budget, category, created) VALUES(?,?,?,?,?,?,?,?)",
                       (o.source, o.ext_id, o.title, o.description, o.url, o.budget,
                        category, int(time.time())))
        return cur.lastrowid if cur.rowcount else None

    def order(self, oid):
        return self.one("SELECT * FROM orders WHERE id=?", (oid,))

    def latest(self, keys, limit=5):
        if not keys:
            return []
        marks = ",".join("?" * len(keys))
        return self.all(f"SELECT * FROM orders WHERE category IN ({marks}) ORDER BY id DESC LIMIT ?",
                        (*keys, limit))

    def delivered(self, uid, oid):
        self.run("INSERT OR IGNORE INTO deliveries VALUES(?,?,?)", (uid, oid, int(time.time())))

    def today_count(self, uid, since):
        return self.one("SELECT COUNT(*) c FROM deliveries WHERE user_id=? AND ts>=?",
                        (uid, since))["c"]
