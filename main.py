"""Avilo Shop: Telegram launcher and server-backed Mini App."""
import logging
import os
import re
import threading
import time

from backend import build_server
from database import Database
from settings import Settings, https_url
from telegram_api import Telegram, TelegramError

# ── Настройки хостинга (Bothost → Переменные окружения) ──
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
APP_URL = os.getenv("APP_URL", "").strip()
ADMIN_ID = os.getenv("ADMIN_ID", "0").strip()
SUPPORT_USERNAME = os.getenv("SUPPORT_USERNAME", "").strip().lstrip("@")
HOST = os.getenv("HOST", "0.0.0.0")
PORT = os.getenv("PORT", "8080")
DB_PATH = os.getenv("DB_PATH", "data/avilo.sqlite3")

# ── Тексты и логика бота ──

WELCOME = (
    "Avilo Shop\n\n"
    "Твой магазин в Telegram.\n"
    "Каталог, карта AVI, покупки, переводы и история — в одном приложении.\n\n"
    "AVI — бесплатные внутренние баллы, которые нельзя купить или вывести."
)
HELP = (
    "Avilo · помощь\n\n"
    "1. Открой магазин.\n"
    "2. Выбери товар и количество.\n"
    "3. Подтверди заказ за AVI.\n"
    "4. Закрой приложение и проверь сообщение от Avilo.\n\n"
    "AVI не имеют денежной стоимости. Для получения заказа следуйте инструкции владельца."
)


def menu(settings, admin=False):
    rows = [[{"text": "Открыть Avilo Shop", "web_app": {"url": settings.app_url}}]]
    if re.fullmatch(r"[A-Za-z0-9_]{5,32}", settings.support):
        rows.append([{"text": "Поддержка", "url": f"https://t.me/{settings.support}"}])
    if admin:
        rows.append([{"text": "Управление", "web_app": {"url": settings.app_url + "/?admin=1"}}])
    return {"inline_keyboard": rows}


def handle(update, bot, settings, db):
    msg = update.get("message", {})
    cid = msg.get("chat", {}).get("id")
    if not cid or msg.get("chat", {}).get("type") != "private":
        return
    identity = msg.get("from", {})
    if identity.get("id") != cid:
        return
    uid = db.register(identity)
    text = msg.get("text", "").strip()
    command = text.split(maxsplit=1)[0].split("@")[0].lower() if text else ""
    keyboard = menu(settings, uid == settings.admin_id)
    if command == "/admin":
        if uid == settings.admin_id:
            bot.send(cid, "Avilo · управление магазином", keyboard)
        else:
            bot.send(cid, "Этот раздел доступен владельцу.", keyboard)
    elif command == "/orders":
        current = db.state(uid)
        if uid != settings.admin_id and (current["user"]["blocked"] or current["maintenance"]):
            bot.send(cid, "Магазин временно недоступен. Обратитесь в поддержку.", keyboard)
            return
        orders = db.user_orders(uid)
        lines = ["Avilo · мои заказы", ""]
        lines.extend(f"{o['id']} · {o['title']} · {o['qty']} шт. · {o['status']}" for o in orders[:15])
        if not orders:
            lines.append("Пока нет заказов, зарегистрированных в боте.")
        bot.send(cid, "\n".join(lines)[:3900], keyboard)
    elif command == "/help":
        bot.send(cid, HELP, keyboard)
    elif command == "/support":
        bot.send(cid, "Avilo · поддержка\n\nУкажи номер операции или заказа при обращении.", keyboard)
    else:
        bot.send(cid, WELCOME, keyboard)


def poll(bot, settings, db):
    bot.call("setMyCommands", commands=[
        {"command": "start", "description": "Открыть Avilo"},
        {"command": "orders", "description": "Мои заказы"},
        {"command": "help", "description": "Помощь"},
        {"command": "support", "description": "Поддержка"},
    ])
    offset = 0
    while True:
        try:
            updates = bot.call("getUpdates", offset=offset, timeout=25, allowed_updates=["message"])
            for update in updates:
                offset = update["update_id"] + 1
                try:
                    handle(update, bot, settings, db)
                except (TelegramError, ValueError, TypeError):
                    logging.warning("Не удалось обработать сообщение")
        except TelegramError:
            logging.warning("Telegram недоступен, повтор через 5 секунд")
            time.sleep(5)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        settings = Settings(
            token=BOT_TOKEN,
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
        raise SystemExit("Check APP_URL (HTTPS), ADMIN_ID and PORT in environment variables.") from None
    if not settings.token or not settings.app_url or settings.admin_id <= 0:
        raise SystemExit("Set BOT_TOKEN, APP_URL (HTTPS) and ADMIN_ID before starting Avilo.")
    db = Database(settings.database, settings.admin_id, settings.support)
    bot = Telegram(settings.token)
    server = build_server(settings, db, bot)
    if settings.token and settings.app_url:
        def run_poll():
            while True:
                try:
                    poll(bot, settings, db)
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
