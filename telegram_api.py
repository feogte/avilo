"""Minimal Telegram Bot API client, no third-party packages."""
import json
import urllib.request


class TelegramError(Exception):
    pass


class Telegram:
    def __init__(self, token: str):
        self.token = token

    def call(self, method, **payload):
        if not self.token:
            raise TelegramError("BOT_TOKEN is not set")
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{self.token}/{method}",
            data=json.dumps(payload, ensure_ascii=False).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=40) as response:
                out = json.load(response)
        except Exception as exc:
            # Do not log request URL or token.
            raise TelegramError(f"Telegram request failed: {method}") from None
        if not out.get("ok"):
            raise TelegramError(f"Telegram rejected method: {method}")
        return out.get("result")

    def send(self, chat_id, text, keyboard=None):
        data = {"chat_id": chat_id, "text": text, "link_preview_options": {"is_disabled": True}}
        if keyboard:
            data["reply_markup"] = keyboard
        return self.call("sendMessage", **data)
