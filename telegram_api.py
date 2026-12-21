"""Minimal Telegram Bot API client, no third-party packages."""
import json
import urllib.request
import urllib.error


class TelegramError(Exception):
    pass


class TelegramBadRequest(TelegramError):
    """API explicitly rejected the request; safe to retry with new formatting."""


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
        except urllib.error.HTTPError as exc:
            if exc.code == 400:
                raise TelegramBadRequest(f"Telegram rejected method: {method}") from None
            raise TelegramError(f"Telegram request failed: {method}") from None
        except Exception:
            # Do not log request URL or token.
            raise TelegramError(f"Telegram request failed: {method}") from None
        if not out.get("ok"):
            if out.get("error_code") == 400:
                raise TelegramBadRequest(f"Telegram rejected method: {method}")
            raise TelegramError(f"Telegram rejected method: {method}")
        return out.get("result")

    def send(self, chat_id, text, keyboard=None):
        data = {"chat_id": chat_id, "text": text, "link_preview_options": {"is_disabled": True}}
        if keyboard:
            data["reply_markup"] = keyboard
        if isinstance(text, dict):
            # Private notification format. Plain strings (including logs) keep
            # their original path. Never retry ambiguous network failures.
            data["text"] = text["text"]
            data["entities"] = text["entities"]
            try:
                return self.call("sendMessage", **data)
            except TelegramBadRequest:
                if not any(e["type"] == "custom_emoji" for e in data["entities"]):
                    raise
                data["entities"] = [e for e in data["entities"] if e["type"] != "custom_emoji"]
                return self.call("sendMessage", **data)
        return self.call("sendMessage", **data)
