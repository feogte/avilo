"""Avilo Shop: Telegram launcher and server-backed Mini App."""
import logging
import re
import threading
import time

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
    with db.connection() as c:
        current_support=db._settings(c)["support"]
    from dataclasses import replace
    keyboard = menu(replace(settings,support=current_support), uid == settings.admin_id)
    if command == "/admin":
        if uid == settings.admin_id:
            bot.send(cid, "Avilo · управление магазином", keyboard)
        else:
            bot.send(cid, "Этот раздел доступен владельцу.", keyboard)
    elif command in ("/news_on","/news_off"):
        with db.connection(True) as c:
            if command=="/news_on" and not db._user(c,uid)["blocked"]:
                c.execute("INSERT OR IGNORE INTO news_optin VALUES(?)",(uid,))
            else:c.execute("DELETE FROM news_optin WHERE user_id=?",(uid,))
        bot.send(cid,"Рассылки включены." if command=="/news_on" else "Рассылки выключены.",keyboard)
    elif command == "/orders":
        if membership(bot,db,uid):
            bot.send(cid,"Подпишитесь на обязательные каналы в магазине.",keyboard);return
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
        {"command": "news_on", "description": "Включить рассылки"},
        {"command": "news_off", "description": "Отключить рассылки"},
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
    bot = Telegram(settings.token)
    server = build_server(settings, db, bot)
    threading.Thread(target=worker,args=(bot,db),daemon=True).start()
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
