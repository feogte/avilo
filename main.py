"""Avilo Shop: Telegram launcher, Mini App server, /fuels stock and auto-delivery."""
import asyncio
import glob
import json
import logging
import os
import re
import sqlite3
import threading
import time
from dataclasses import replace

from backend import build_server
from database import Database
from settings import Settings, https_url, environment_token
from services import worker, membership
from telegram_api import Telegram, TelegramError

# ── Настройки хостинга ──
BOT_TOKEN = ""
APP_URL = "https://bot-1797798557-8723-fegote.bothost.tech/"
ADMIN_ID = 8872934046
SUPPORT_USERNAME = "kocetu"
HOST = "0.0.0.0"
PORT = 8080
DB_PATH = "data/avilo.sqlite3"
LOG_CHANNEL_ID = -1005823781460
TEST_PAYMENTS = False  # Never enable with the live database; test only.

SESSIONS_DIR = "data/fuel_sessions"
REVIEW_HANDLE = "@AviloRep"

# ── Тексты и логика бота ──
WELCOME = (
    "Avilo Shop\n\n"
    "Твой магазин в Telegram.\n"
    "Каталог, карта AVI, покупки, переводы и история — в одном приложении.\n\n"
    "AVI — внутренние единицы Avilo. Денежные пополнения пока не подключены."
)
HELP = (
    "Avilo · помощь\n\n"
    "1. Открой магазин.\n"
    "2. Выбери товар и количество.\n"
    "3. Подтверди заказ за AVI.\n"
    "4. Закрой приложение и проверь сообщение от Avilo.\n\n"
    "Для получения заказа следуйте инструкции владельца."
)

CANADA_AREA_CODES = {
    "204", "226", "236", "249", "250", "263", "289", "306", "343", "354",
    "365", "367", "368", "403", "416", "418", "428", "431", "437", "438",
    "450", "468", "474", "506", "514", "519", "548", "579", "581", "587",
    "604", "613", "639", "647", "672", "683", "705", "709", "742", "753",
    "778", "780", "782", "807", "819", "825", "867", "873", "902", "905",
    "942", "947",
}

COUNTRY_CODES = [
    ("998", "🇺🇿", "Узбекистан"), ("996", "🇰🇬", "Кыргызстан"), ("994", "🇦🇿", "Азербайджан"),
    ("993", "🇹🇲", "Туркменистан"), ("992", "🇹🇯", "Таджикистан"), ("976", "🇲🇳", "Монголия"),
    ("974", "🇶🇦", "Катар"), ("973", "🇧🇭", "Бахрейн"), ("972", "🇮🇱", "Израиль"),
    ("971", "🇦🇪", "ОАЭ"), ("966", "🇸🇦", "Саудовская Аравия"), ("965", "🇰🇼", "Кувейт"),
    ("964", "🇮🇶", "Ирак"), ("963", "🇸🇾", "Сирия"), ("962", "🇯🇴", "Иордания"),
    ("961", "🇱🇧", "Ливан"), ("960", "🇲🇻", "Мальдивы"), ("886", "🇹🇼", "Тайвань"),
    ("880", "🇧🇩", "Бангладеш"), ("856", "🇱🇦", "Лаос"), ("855", "🇰🇭", "Камбоджа"),
    ("853", "🇲🇴", "Макао"), ("852", "🇭🇰", "Гонконг"), ("380", "🇺🇦", "Украина"),
    ("375", "🇧🇾", "Беларусь"), ("374", "🇦🇲", "Армения"), ("373", "🇲🇩", "Молдова"),
    ("372", "🇪🇪", "Эстония"), ("371", "🇱🇻", "Латвия"), ("370", "🇱🇹", "Литва"),
    ("359", "🇧🇬", "Болгария"), ("358", "🇫🇮", "Финляндия"), ("357", "🇨🇾", "Кипр"),
    ("356", "🇲🇹", "Мальта"), ("355", "🇦🇱", "Албания"), ("354", "🇮🇸", "Исландия"),
    ("353", "🇮🇪", "Ирландия"), ("352", "🇱🇺", "Люксембург"), ("351", "🇵🇹", "Португалия"),
    ("350", "🇬🇮", "Гибралтар"), ("234", "🇳🇬", "Нигерия"), ("218", "🇱🇾", "Ливия"),
    ("216", "🇹🇳", "Тунис"), ("213", "🇩🇿", "Алжир"), ("212", "🇲🇦", "Марокко"),
    ("98", "🇮🇷", "Иран"), ("95", "🇲🇲", "Мьянма"), ("94", "🇱🇰", "Шри-Ланка"),
    ("93", "🇦🇫", "Афганистан"), ("92", "🇵🇰", "Пакистан"), ("91", "🇮🇳", "Индия"),
    ("90", "🇹🇷", "Турция"), ("86", "🇨🇳", "Китай"), ("84", "🇻🇳", "Вьетнам"),
    ("82", "🇰🇷", "Южная Корея"), ("81", "🇯🇵", "Япония"), ("66", "🇹🇭", "Таиланд"),
    ("65", "🇸🇬", "Сингапур"), ("64", "🇳🇿", "Новая Зеландия"), ("63", "🇵🇭", "Филиппины"),
    ("62", "🇮🇩", "Индонезия"), ("61", "🇦🇺", "Австралия"), ("60", "🇲🇾", "Малайзия"),
    ("58", "🇻🇪", "Венесуэла"), ("57", "🇨🇴", "Колумбия"), ("56", "🇨🇱", "Чили"),
    ("55", "🇧🇷", "Бразилия"), ("54", "🇦🇷", "Аргентина"), ("53", "🇨🇺", "Куба"),
    ("52", "🇲🇽", "Мексика"), ("51", "🇵🇪", "перу"), ("49", "🇩🇪", "Германия"),
    ("48", "🇵🇱", "Польша"), ("47", "🇳🇴", "Норвегия"), ("46", "🇸🇪", "Швеция"),
    ("45", "🇩🇰", "Дания"), ("44", "🇬🇧", "Великобритания"), ("43", "🇦🇹", "Австрия"),
    ("41", "🇨🇭", "Швейцария"), ("40", "🇷🇴", "Румыния"), ("39", "🇮🇹", "Италия"),
    ("36", "🇭🇺", "Венгрия"), ("34", "🇪🇸", "Испания"), ("33", "🇫🇷", "Франция"),
    ("32", "🇧🇪", "Бельгия"), ("31", "🇳🇱", "Нидерланды"), ("30", "🇬🇷", "Греция"),
    ("27", "🇿🇦", "ЮАР"), ("20", "🇪🇬", "Египет"), ("7", "🇷🇺", "Россия"),
]
def detect_country(phone: str) -> tuple[str, str]:
    digits = re.sub(r"\D", "", phone or "")
    if not digits:
        return ("🏳️", "Неизвестно")
    if digits.startswith("1") and len(digits) >= 4:
        npa = digits[1:4]
        if npa in CANADA_AREA_CODES:
            return ("🇨🇦", "Канада")
        return ("🇺🇸", "США")
    if digits.startswith("7") and len(digits) >= 4 and digits[1:4].startswith("7"):
        return ("🇰🇿", "Казахстан")
    for prefix, flag, name in COUNTRY_CODES:
        if digits.startswith(prefix):
            return (flag, name.capitalize())
    return ("🏳️", f"+{digits[:3]}")


def format_catalog_title(phone: str, spamblock: bool, price_rub: int | None = None) -> str:
    flag, name = detect_country(phone)
    sb_part = " {СБ}" if spamblock else ""
    if price_rub is not None:
        return f"{flag} {name}{sb_part} [{price_rub}₽]"
    return f"{flag} {name}{sb_part}"
  class BotClient:
    def __init__(self, base_bot: Telegram):
        self.base = base_bot

    def call(self, method: str, **payload):
        return self.base.call(method, **payload)

    def send(self, chat_id: int, text: str, reply_markup: dict | None = None):
        payload = {"chat_id": chat_id, "text": text}
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        return self.base.call("sendMessage", **payload)

    def edit(self, chat_id: int, message_id: int, text: str, reply_markup: dict | None = None):
        payload = {"chat_id": chat_id, "message_id": message_id, "text": text}
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        return self.base.call("editMessageText", **payload)

    def answer_callback(self, callback_query_id: str, text: str = "", show_alert: bool = False):
        return self.base.call(
            "answerCallbackQuery",
            callback_query_id=callback_query_id,
            text=text,
            show_alert=show_alert,
        )

    def download_file(self, file_id: str, dest_path: str) -> str:
        info = self.base.call("getFile", file_id=file_id)
        file_path = info.get("file_path")
        if not file_path:
            raise TelegramError("getFile не вернул file_path")
        url = f"https://api.telegram.org/file/bot{self.base.token}/{file_path}"
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        import urllib.request
        with urllib.request.urlopen(url, timeout=30) as resp, open(dest_path, "wb") as out:
            out.write(resp.read())
        return dest_path
      class FuelStore:
    def __init__(self, db_path: str):
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
        os.makedirs(SESSIONS_DIR, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _conn(self):
        c = sqlite3.connect(self.db_path, timeout=30)
        c.row_factory = sqlite3.Row
        return c

    def _init_schema(self):
        with self._lock, self._conn() as c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS fuel_uploads (
                    admin_id INTEGER PRIMARY KEY,
                    step TEXT NOT NULL DEFAULT 'idle',
                    spamblock INTEGER NOT NULL DEFAULT 0,
                    price_avi INTEGER NOT NULL DEFAULT 0,
                    files_json TEXT NOT NULL DEFAULT '[]',
                    updated_at INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS fuel_accounts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_path TEXT NOT NULL UNIQUE,
                    phone TEXT NOT NULL,
                    country_flag TEXT NOT NULL,
                    country_name TEXT NOT NULL,
                    spamblock INTEGER NOT NULL DEFAULT 0,
                    price_avi INTEGER NOT NULL DEFAULT 0,
                    price_rub INTEGER NOT NULL DEFAULT 40,
                    catalog_label TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'available',
                    order_code TEXT,
                    buyer_id INTEGER,
                    created_at INTEGER NOT NULL DEFAULT 0,
                    sold_at INTEGER
                );
                CREATE TABLE IF NOT EXISTS auto_deliveries (
                    order_code TEXT PRIMARY KEY,
                    buyer_id INTEGER NOT NULL,
                    qty INTEGER NOT NULL DEFAULT 1,
                    account_ids_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'pending_claim',
                    claimed_at INTEGER,
                    created_at INTEGER NOT NULL DEFAULT 0
                );
            """)
              def set_upload_state(self, admin_id: int, step: str, spamblock: int | None = None,
                         price_avi: int | None = None, files: list | None = None):
        with self._lock, self._conn() as c:
            row = c.execute("SELECT * FROM fuel_uploads WHERE admin_id=?", (admin_id,)).fetchone()
            cur_sb = row["spamblock"] if row else 0
            cur_price = row["price_avi"] if row else 0
            cur_files = json.loads(row["files_json"]) if row else []
            c.execute(
                """INSERT INTO fuel_uploads(admin_id, step, spamblock, price_avi, files_json, updated_at)
                   VALUES(?,?,?,?,?,?)
                   ON CONFLICT(admin_id) DO UPDATE SET
                     step=excluded.step,
                     spamblock=excluded.spamblock,
                     price_avi=excluded.price_avi,
                     files_json=excluded.files_json,
                     updated_at=excluded.updated_at""",
                (
                    admin_id,
                    step,
                    cur_sb if spamblock is None else int(spamblock),
                    cur_price if price_avi is None else int(price_avi),
                    json.dumps(cur_files if files is None else files, ensure_ascii=False),
                    int(time.time()),
                ),
            )

    def get_upload_state(self, admin_id: int) -> dict:
        with self._lock, self._conn() as c:
            row = c.execute("SELECT * FROM fuel_uploads WHERE admin_id=?", (admin_id,)).fetchone()
            if not row:
                return {"step": "idle", "spamblock": 0, "price_avi": 0, "files": []}
            return {
                "step": row["step"],
                "spamblock": int(row["spamblock"]),
                "price_avi": int(row["price_avi"]),
                "files": json.loads(row["files_json"] or "[]"),
            }

    def add_upload_file(self, admin_id: int, entry: dict):
        st = self.get_upload_state(admin_id)
        files = st["files"]
        files.append(entry)
        self.set_upload_state(admin_id, step="uploading_files", files=files)

    def publish_batch(self, admin_id: int) -> list[dict]:
        st = self.get_upload_state(admin_id)
        spamblock = bool(st["spamblock"])
        price_avi = int(st["price_avi"])
        created = []
        with self._lock, self._conn() as c:
            for item in st["files"]:
                phone = item.get("phone") or "+12345678901"
                session_path = item["session_path"]
                flag, country = detect_country(phone)
                label = format_catalog_title(phone, spamblock, price_rub=price_avi)
                c.execute(
                    """INSERT OR IGNORE INTO fuel_accounts
                       (session_path, phone, country_flag, country_name, spamblock, price_avi, price_rub, catalog_label, status, created_at)
                       VALUES(?,?,?,?,?,?,?,?, 'available', ?)""",
                    (session_path, phone, flag, country, int(spamblock), price_avi, price_avi, label, int(time.time())),
                )
                created.append({"phone": phone, "label": label, "price_avi": price_avi})
            c.execute("DELETE FROM fuel_uploads WHERE admin_id=?", (admin_id,))
        return created

    def stock_summary(self) -> list[sqlite3.Row]:
        with self._lock, self._conn() as c:
            return c.execute(
                """SELECT catalog_label, price_avi, spamblock, COUNT(*) AS cnt
                   FROM fuel_accounts WHERE status='available'
                   GROUP BY catalog_label, price_avi, spamblock
                   ORDER BY id DESC"""
            ).fetchall()

    def create_order_delivery(self, order_code: str, buyer_id: int, qty: int) -> dict:
        with self._lock, self._conn() as c:
            existing = c.execute("SELECT * FROM auto_deliveries WHERE order_code=?", (order_code,)).fetchone()
            if existing:
                return dict(existing)
            rows = c.execute(
                "SELECT id FROM fuel_accounts WHERE status='available' ORDER BY id ASC LIMIT ?",
                (max(1, int(qty)),),
            ).fetchall()
            ids = [r["id"] for r in rows]
            for acc_id in ids:
                c.execute(
                    "UPDATE fuel_accounts SET status='reserved', order_code=?, buyer_id=? WHERE id=?",
                    (order_code, buyer_id, acc_id),
                )
            c.execute(
                """INSERT INTO auto_deliveries(order_code, buyer_id, qty, account_ids_json, status, created_at)
                   VALUES(?,?,?,?, 'pending_claim', ?)""",
                (order_code, buyer_id, len(ids) or qty, json.dumps(ids), int(time.time())),
            )
            return {"order_code": order_code, "buyer_id": buyer_id, "qty": len(ids) or qty, "account_ids": ids}
          def _try_pyrogram():
    try:
        from pyrogram import Client  # type: ignore
        return Client
    except Exception:
        return None


def inspect_pyrogram_session(session_file_path: str) -> dict:
    """Читает номер телефона из Pyrogram .session (SQLite-сессии) без запуска сети."""
    phone = ""
    try:
        conn = sqlite3.connect(session_file_path, timeout=10)
        cur = conn.cursor()
        for query in ("SELECT phone_number FROM sessions LIMIT 1",):
            try:
                row = cur.execute(query).fetchone()
                if row and row[0]:
                    phone = str(row[0])
                    if not phone.startswith("+"):
                        phone = "+" + phone
                    break
            except sqlite3.Error:
                pass
        conn.close()
    except sqlite3.Error:
        pass
    return {"phone": phone, "session_path": session_file_path}


async def _fetch_telegram_login_code_async(session_file_path: str, api_id: int, api_hash: str) -> str | None:
    Client = _try_pyrogram()
    if Client is None or not api_id or not api_hash:
        return None
    workdir = os.path.dirname(session_file_path)
    name = os.path.splitext(os.path.basename(session_file_path))[0]
    app = Client(name, api_id=api_id, api_hash=api_hash, workdir=workdir)
    code = None
    try:
        await app.connect()
        async for msg in app.get_chat_history(777000, limit=5):
            text = (msg.text or msg.caption or "")
            m = re.search(r"\b(\d{5})\b", text)
            if m:
                code = m.group(1)
                break
    finally:
        try:
            await app.disconnect()
        except Exception:
            pass
    return code


def fetch_login_code(session_file_path: str) -> str | None:
    api_id = int(os.environ.get("TG_API_ID", "0") or "0")
    api_hash = os.environ.get("TG_API_HASH", "")
    try:
        return asyncio.run(_fetch_telegram_login_code_async(session_file_path, api_id, api_hash))
    except Exception:
        logging.exception("Не удалось прочитать код через Pyrogram для %s", session_file_path)
        return None
def send_order_confirmed(bot: BotClient, buyer_id: int, order_code: str, qty: int):
    text = (
        f"Ваш платеж подтвержден! (Заказ {order_code})\n"
        f"Количество аккаунтов: {qty} шт.\n"
        "Нажмите кнопку ниже для получения товара:"
    )
    kb = {"inline_keyboard": [[{"text": "Забрать аккаунт", "callback_data": f"claim:{order_code}"}]]}
    bot.send(buyer_id, text, kb)


def run_claim_flow(bot: BotClient, store: FuelStore, buyer_id: int, order_code: str):
    with store._lock, store._conn() as c:
        d = c.execute("SELECT * FROM auto_deliveries WHERE order_code=?", (order_code,)).fetchone()
        if not d:
            bot.send(buyer_id, f"Заказ {order_code} не найден.")
            return
        ids = json.loads(d["account_ids_json"] or "[]")
        if not ids:
            bot.send(buyer_id, f"По заказу {order_code} нет свободных аккаунтов на складе. Обратитесь в поддержку.")
            return
        acc = c.execute("SELECT * FROM fuel_accounts WHERE id=?", (ids[0],)).fetchone()
        c.execute(
            "UPDATE auto_deliveries SET status='claimed', claimed_at=? WHERE order_code=?",
            (int(time.time()), order_code),
        )
        c.execute("UPDATE fuel_accounts SET status='sold', sold_at=? WHERE id=?", (int(time.time()), ids[0]))

    msg = (
        "СПАСИБО ЗА ПОКУПКУ!\n"
        f"Пожалуйста, оставьте отзыв: {REVIEW_HANDLE}\n\n"
        "После входа на аккаунт ОБЯЗАТЕЛЬНО установите двухфакторный пароль (2FA) и привяжите почту.\n\n"
        "Если появляется ошибка «Лимит попыток», попробуйте войти позже (через ≈15 часов).\n\n"
        "Частая ошибка: Расход на смс\n"
        "Для устранения скачайте:\n"
        "• Android: DevGram (@DevGramRelease)\n"
        "• iOS: Nicegram (AppStore)\n\n"
        "[ Рекомендуется заходить с VPN/Proxy страны аккаунта ]\n\n"
        "Не меняйте имя, юзернейм и аватарку в течение первых суток."
    )
    bot.send(buyer_id, msg)
    time.sleep(3)

    phone = acc["phone"] if acc else "+12345678901"
    session_path = acc["session_path"] if acc else ""
    bot.send(
        buyer_id,
        f"Номер телефона: {phone}\n\n"
        "Код придет автоматически! Отправьте запрос на вход в приложении Telegram.",
    )

    code = fetch_login_code(session_path) if session_path else None
    if code:
        bot.send(buyer_id, f"Ваш код для входа в Telegram: {code}")
    else:
        bot.send(buyer_id, "Ожидаю код входа от Telegram... Если он не пришёл, нажмите кнопку ниже.")

    time.sleep(7)
    kb = {"inline_keyboard": [[{"text": "получить еще один код", "callback_data": f"recode:{order_code}:{acc['id'] if acc else 0}"}]]}
    bot.send(buyer_id, "Код не пришел или истек?", kb)
  def handle_fuels_command(bot: BotClient, store: FuelStore, cid: int, uid: int):
    if uid != ADMIN_ID:
        bot.send(cid, "Команда /fuels доступна только администратору.")
        return
    rows = store.stock_summary()
    lines = ["Avilo · склад (/fuels)", ""]
    if rows:
        for r in rows:
            lines.append(f"• {r['catalog_label']} — {r['cnt']} шт.")
    else:
        lines.append("Склад пока пуст.")
    lines.extend([
        "",
        "Добавить аккаунты в наличие:",
        "Этап 1: отправьте Pyrogram `.session` файлы (по одному или несколько).",
        "Когда закончите — напишите «далее».",
    ])
    store.set_upload_state(uid, step="uploading_files", spamblock=0, price_avi=0, files=[])
    bot.send(cid, "\n".join(lines))


def handle_callback(update, bot: BotClient, store: FuelStore):
    cq = update.get("callback_query")
    if not cq:
        return
    cq_id = cq.get("id")
    uid = cq.get("from", {}).get("id")
    cid = cq.get("message", {}).get("chat", {}).get("id")
    data = cq.get("data") or ""
    bot.answer_callback(cq_id)
    if not cid or not data:
        return

    if data.startswith("claim:"):
        order_code = data.split(":", 1)[1]
        threading.Thread(target=run_claim_flow, args=(bot, store, cid, order_code), daemon=True).start()
    elif data.startswith("recode:"):
        parts = data.split(":")
        order_code = parts[1] if len(parts) > 1 else ""
        acc_id = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
        with store._lock, store._conn() as c:
            acc = c.execute("SELECT session_path FROM fuel_accounts WHERE id=?", (acc_id,)).fetchone()
        session_path = acc["session_path"] if acc else ""
        code = fetch_login_code(session_path) if session_path else None
        if code:
            bot.send(cid, f"Новый код для входа в Telegram: {code}")
        else:
            bot.send(cid, "Новый код пока не поступил. Попробуйте запросить вход в Telegram ещё раз.")
        bot.send(cid, f"Спасибо за покупку! пожалуйста, оставьте отзыв [ {REVIEW_HANDLE} ]")
      def menu(settings, admin=False):
    rows = [[{"text": "Открыть Avilo Shop", "web_app": {"url": settings.app_url}}]]
    if re.fullmatch(r"[A-Za-z0-9_]{5,32}", settings.support):
        rows.append([{"text": "Поддержка", "url": f"https://t.me/{settings.support}"}])
    if admin:
        rows.append([{"text": "Управление", "web_app": {"url": settings.app_url + "/?admin=1"}}])
    return {"inline_keyboard": rows}


def handle(update, bot, settings, db, store: FuelStore | None = None):
    client = bot if isinstance(bot, BotClient) else BotClient(bot)
    if update.get("callback_query"):
        if store is not None:
            handle_callback(update, client, store)
        return

    msg = update.get("message", {})
    cid = msg.get("chat", {}).get("id")
    if not cid or msg.get("chat", {}).get("type") != "private":
        return
    identity = msg.get("from", {})
    if identity.get("id") != cid:
        return
    uid = db.register(identity)
    text = (msg.get("text") or "").strip()
    command = text.split(maxsplit=1)[0].split("@")[0].lower() if text else ""
    with db.connection() as c:
        current_support = db._settings(c)["support"]
    keyboard = menu(replace(settings, support=current_support), uid == settings.admin_id)

    # Этапы загрузки Pyrogram-файлов для админа в /fuels
    if store is not None and uid == settings.admin_id and command != "/fuels":
        st = store.get_upload_state(uid)
        doc = msg.get("document")
        if st["step"] == "uploading_files":
            if doc and (doc.get("file_name") or "").endswith(".session"):
                fname = os.path.basename(doc["file_name"])
                dest = os.path.join(SESSIONS_DIR, f"{uid}_{int(time.time())}_{fname}")
                client.download_file(doc["file_id"], dest)
                meta = inspect_pyrogram_session(dest)
                store.add_upload_file(uid, meta)
                flag, country = detect_country(meta["phone"])
                client.send(cid, f"Файл принят: {fname} ({flag} {country}, {meta['phone'] or 'номер не найден'}). Отправьте ещё или напишите «далее».")
                return
            if text.lower() in ("далее", "дальше", "готово"):
                store.set_upload_state(uid, step="waiting_spamblock")
                client.send(cid, "Этап 2: есть ли спамблок на аккаунтах? Напишите «СБ» или «нету».")
                return
        elif st["step"] == "waiting_spamblock":
            low = text.lower()
            if low in ("сб", "есть", "да"):
                store.set_upload_state(uid, step="waiting_price", spamblock=1)
                client.send(cid, "Этап 3: укажите цену в AVI-coins (числом):")
                return
            if low in ("нету", "нет", "без сб"):
                store.set_upload_state(uid, step="waiting_price", spamblock=0)
                client.send(cid, "Этап 3: укажите цену в AVI-coins (числом):")
                return
        elif st["step"] == "waiting_price" and text.isdigit():
            price_avi = int(text)
            store.set_upload_state(uid, step="publishing", price_avi=price_avi)
            published = store.publish_batch(uid)
            lines = [f"Выложено в каталог ({len(published)} шт.):"] + [f"• {p['label']}" for p in published]
            client.send(cid, "\n".join(lines), keyboard)
            return

    if command == "/fuels":
        if store is not None:
            handle_fuels_command(client, store, cid, uid)
        return
    if command == "/admin":
        if uid == settings.admin_id:
            client.send(cid, "Avilo · управление магазином", keyboard)
        else:
            client.send(cid, "Этот раздел доступен владельцу.", keyboard)
    elif command in ("/news_on", "/news_off"):
        with db.connection(True) as c:
            if command == "/news_on" and not db._user(c, uid)["blocked"]:
                c.execute("INSERT OR IGNORE INTO news_optin VALUES(?)", (uid,))
            else:
                c.execute("DELETE FROM news_optin WHERE user_id=?", (uid,))
        client.send(cid, "Рассылки включены." if command == "/news_on" else "Рассылки выключены.", keyboard)
    elif command == "/orders":
        if membership(bot, db, uid):
            client.send(cid, "Подпишитесь на обязательные каналы в магазине.", keyboard)
            return
        current = db.state(uid)
        if uid != settings.admin_id and (current["user"]["blocked"] or current["maintenance"]):
            client.send(cid, "Магазин временно недоступен. Обратитесь в поддержку.", keyboard)
            return
        orders = db.user_orders(uid)
        lines = ["Avilo · мои заказы", ""]
        lines.extend(f"{o['id']} · {o['title']} · {o['qty']} шт. · {o['status']}" for o in orders[:15])
        if not orders:
            lines.append("Пока нет заказов, зарегистрированных в боте.")
        client.send(cid, "\n".join(lines)[:3900], keyboard)
    elif command == "/help":
        client.send(cid, HELP, keyboard)
    elif command == "/support":
        client.send(cid, "Avilo · поддержка\n\nУкажи номер операции или заказа при обращении.", keyboard)
    else:
        client.send(cid, WELCOME, keyboard)


def poll(bot, settings, db, store: FuelStore | None = None):
    client = BotClient(bot)
    client.call("setMyCommands", commands=[
        {"command": "start", "description": "Открыть Avilo"},
        {"command": "orders", "description": "Мои заказы"},
        {"command": "help", "description": "Помощь"},
        {"command": "support", "description": "Поддержка"},
        {"command": "news_on", "description": "Включить рассылки"},
        {"command": "news_off", "description": "Отключить рассылки"},
    ])
    offset = 0
    while True:
        try:
            updates = client.call("getUpdates", offset=offset, timeout=25, allowed_updates=["message", "callback_query"])
            for update in updates:
                offset = update["update_id"] + 1
                try:
                    handle(update, client, settings, db, store)
                except (TelegramError, ValueError, TypeError):
                    logging.warning("Не удалось обработать сообщение")
        except TelegramError:
            logging.warning("Telegram недоступен, повтор через 5 секунд")
            time.sleep(5)
          def watch_paid_orders(bot: BotClient, db: Database, store: FuelStore):
    """Отслеживает новые оплаченные заказы AVI_ORDER_... и запускает автовыдачу."""
    seen = set()
    while True:
        try:
            with db.connection() as c:
                rows = c.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='orders'"
                ).fetchall()
                if rows:
                    cols = [r["name"] for r in c.execute("PRAGMA table_info(orders)").fetchall()]
                    if {"id", "user_id", "qty", "status"}.issubset(cols):
                        paid = c.execute(
                            "SELECT id, user_id, qty FROM orders WHERE status IN ('paid', 'completed', 'confirmed')"
                        ).fetchall()
                        for o in paid:
                            oid = str(o["id"])
                            if oid in seen:
                                continue
                            seen.add(oid)
                            with store._lock, store._conn() as sc:
                                exists = sc.execute("SELECT 1 FROM auto_deliveries WHERE order_code=?", (oid,)).fetchone()
                            if not exists:
                                qty = int(o["qty"] or 1)
                                store.create_order_delivery(oid, int(o["user_id"]), qty)
                                send_order_confirmed(bot, int(o["user_id"]), oid, qty)
        except Exception:
            logging.exception("Ошибка в наблюдателе автовыдачи")
        time.sleep(5)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        settings = Settings(
            token=BOT_TOKEN or environment_token(),
            app_url=https_url(APP_URL) if APP_URL else "",
            admin_id=int(ADMIN_ID),
            support=SUPPORT_USERNAME,
            host=HOST,
            port=int(PORT),
            database=DB_PATH,
        )
        if not 1 <= settings.port <= 65535:
            raise ValueError("PORT is out of range")
    except ValueError:
        raise SystemExit("Check APP_URL (HTTPS), ADMIN_ID and PORT in main.py.") from None
    if not settings.token or not settings.app_url or settings.admin_id <= 0:
        raise SystemExit("Set BOT_TOKEN, APP_URL (HTTPS) and ADMIN_ID before starting Avilo.")
    db = Database(settings.database, settings.admin_id, settings.support, test_payments=TEST_PAYMENTS, log_channel_id=LOG_CHANNEL_ID)
    store = FuelStore(settings.database)
    bot = Telegram(settings.token)
    client = BotClient(bot)
    server = build_server(settings, db, bot)
    threading.Thread(target=worker, args=(bot, db), daemon=True).start()
    threading.Thread(target=watch_paid_orders, args=(client, db, store), daemon=True).start()
    if settings.token and settings.app_url:
        def run_poll():
            while True:
                try:
                    poll(bot, settings, db, store)
                except TelegramError:
                    logging.warning("Бот пока недоступен; повтор через 5 сек.")
                    time.sleep(5)
        threading.Thread(target=run_poll, daemon=True).start()
        logging.info("Avilo: запускаем бота")
    else:
        logging.info("Avilo: отсутствует конфигурация")
    logging.info("Mini App: порт %s", settings.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
