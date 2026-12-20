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
            if path not in ("/api/session","/api/state","/api/recipient","/api/action"):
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
                if path in ("/api/session","/api/state"):
                    return self.reply(200,database.state(uid))
                if path=="/api/recipient":
                    return self.reply(200,database.resolve(uid,body.get("card")))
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
