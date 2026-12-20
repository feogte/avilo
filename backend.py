"""Serve Avilo and authenticate every API request."""
import hashlib
import hmac
import json
import logging
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlparse
from telegram_api import TelegramError
from database import ShopError
from services import membership,validate_channel,backup,backup_key

ROOT = Path(__file__).resolve().parent
MAX_BODY = 24 * 1024
ORDER_ID = re.compile(r"AVI_ORDER_[0-9]{7,16}\Z")
DEMO_ID = re.compile(r"[a-z0-9]{16,48}\Z")


def verify_init_data(raw, token, *, now=None, max_age=3600):
    """Validate signed Telegram initData; reject stale, duplicate or malformed fields."""
    if not isinstance(raw, str) or not raw or len(raw) > MAX_BODY or not token:
        raise ValueError("Authorization required")
    try:
        pairs = parse_qsl(raw, keep_blank_values=True, strict_parsing=True, max_num_fields=40)
        values = dict(pairs)
        if len(values) != len(pairs):
            raise ValueError
        supplied = values.pop("hash")
        check = "\n".join(f"{key}={value}" for key, value in sorted(values.items()))
        secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
        expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(supplied, expected):
            raise ValueError
        current = time.time() if now is None else now
        auth_date = int(values["auth_date"])
        if auth_date > current + 30 or current - auth_date > max_age:
            raise ValueError
        user = json.loads(values["user"])
        if type(user.get("id")) is not int or user["id"] <= 0:
            raise ValueError
        return user
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError("Invalid or expired Telegram session") from None


def build_server(settings, database, telegram):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            logging.info("HTTP %s", self.command)

        def reply(self, status, data, mime="application/json; charset=utf-8"):
            if not isinstance(data, bytes):
                data=json.dumps(data,ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type",mime)
            self.send_header("Content-Length",str(len(data)))
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Cache-Control","no-store")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self' https://telegram.org; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; object-src 'none'")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path=urlparse(self.path).path
            if path in ("/","/index.html"):
                self.reply(200,(ROOT/"index.html").read_bytes(),"text/html; charset=utf-8")
            elif path=="/app.js":
                self.reply(200,(ROOT/"app.js").read_bytes(),"text/javascript; charset=utf-8")
            elif path=="/health":
                self.reply(200,{"ok":True,"mode":"live","payments":False})
            else:
                self.reply(404,{"error":"Not found"})

        def do_POST(self):
            path=urlparse(self.path).path
            if path not in ("/api/session","/api/state","/api/recipient","/api/action","/api/backup"):
                return self.reply(404,{"error":"Not found"})
            try:
                length=int(self.headers.get("Content-Length","0"))
                if not 0<length<=MAX_BODY:
                    return self.reply(413,{"error":"Недопустимый размер запроса."})
                body=json.loads(self.rfile.read(length))
                user=verify_init_data(body.get("initData"),settings.token)
            except (ValueError,TypeError,AttributeError,UnicodeError):
                return self.reply(401,{"error":"Откройте магазин заново через Telegram."})
            try:
                uid=database.register(user)
                missing=membership(telegram,database,uid)
                if path in ("/api/session","/api/state"):
                    result=database.state(uid)
                    result["required_channels"]=missing
                    if missing:
                        for k in ("products","orders","history","notices","leaders"):result[k]=[]
                        result["user"].pop("balance",None);result["user"].pop("spent",None)
                    if result["admin"]:result["backup_enabled"]=bool(backup_key());result["log_channel_id"]=str(database.log_channel_id)
                    return self.reply(200,result)
                if missing and not (body.get("action")=="news.optin" and body.get("data",{}).get("enabled") is False):
                    raise ShopError("Подпишитесь на обязательные каналы.",403)
                if path=="/api/backup":
                    if uid!=settings.admin_id:raise ShopError("Доступ только владельцу.",403)
                    return self.reply(200,backup(database).read_bytes(),"application/octet-stream")
                if path=="/api/recipient":
                    return self.reply(200,database.resolve(uid,body.get("card")))
                if uid==settings.admin_id and body.get("action")=="admin.channel_add":
                    chat=body.get("data",{}).get("chat")
                    if not isinstance(chat,str):raise ShopError("Укажите канал.")
                    validate_channel(telegram,chat)
                if uid==settings.admin_id and body.get("action")=="admin.log_channel":
                    channel=body.get("data",{}).get("channel")
                    if type(channel) is not int or channel>=0:raise ShopError("Неверный ID канала.")
                    try:
                        chat=telegram.call("getChat",chat_id=channel)
                        if chat.get("type")!="channel" or chat.get("username") or chat.get("active_usernames"):raise ShopError("Канал логов должен быть закрытым.")
                        validate_channel(telegram,str(channel))
                    except TelegramError:raise ShopError("Бот не имеет доступа к каналу.") from None
                result=database.action(uid,body.get("action"),body.get("data"),body.get("key"))
                notifications=result.pop("notify",[])
                failed=0
                if not result.get("duplicate"):
                    for target,msg in notifications:
                        try:
                            telegram.send(target,msg)
                        except TelegramError:
                            failed+=1
                result["notification_failed"]=failed
                return self.reply(200,result)
            except ShopError as exc:
                return self.reply(exc.status,{"error":str(exc)})
            except Exception:
                logging.exception("API processing failed")
                self.reply(500,{"error":"Ошибка сервера. Повторите запрос."})

    return ThreadingHTTPServer((settings.host,settings.port),Handler)
