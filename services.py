"""Private log delivery, subscription verification, opted-in broadcasts and encrypted backups."""
import io,json,logging,os,re,sqlite3,tempfile,time
from pathlib import Path
from datetime import datetime,timezone,timedelta
from telegram_api import TelegramError

def membership(bot,db,uid):
    if uid==db.admin_id:return []
    with db.connection() as c: channels=db._settings(c).get("channels",[])
    missing=[]
    for item in channels:
        if not isinstance(item,dict):continue
        chat=item["chat"]
        try:
            member=bot.call("getChatMember",chat_id=int(chat) if chat.startswith("-") else chat,user_id=uid)
            if member.get("status") in ("member","administrator","creator") or member.get("status")=="restricted" and member.get("is_member"):continue
        except (TelegramError,AttributeError):pass
        missing.append(item)
    return missing

def validate_channel(bot,chat):
    from database import ShopError
    try:
        target=int(chat) if chat.startswith("-") else chat
        me=bot.call("getMe")
        member=bot.call("getChatMember",chat_id=target,user_id=me["id"])
        if member.get("status") not in ("administrator","creator"):raise ShopError("Добавьте бота администратором канала.")
    except (TelegramError,KeyError,AttributeError,ValueError,TypeError):
        raise ShopError("Не удалось проверить доступ бота к каналу.")

def log_message(row):
    # Only structured operation data; exclude user-written reasons, phone numbers and credentials.
    fields=[]
    for line in row["detail"].splitlines():
        if re.fullmatch(r"(?:ID |Отправитель: |Получатель: )[0-9]{1,20}",line) or re.fullmatch(r"(?:Списано|Зачислено|Баланс|Сумма|К зачислению|Комиссия|Изменение): [0-9.+-]+(?: AVI)?",line) or re.fullmatch(r"(?:Количество|Метод): (?:[0-9]+|RUB|KZT|STARS)",line):
            fields.append(line)
    return "\n".join([row["title"],row["operation"],*fields,row["date"]])

def deliver_log(bot,db):
    channel=db.log_channel_id
    if not channel:return False
    with db.connection() as c:
        row=c.execute("SELECT l.* FROM log_outbox o JOIN logs l ON l.id=o.log_id WHERE o.sent=0 ORDER BY o.log_id LIMIT 1").fetchone()
    if not row:return False
    chat=bot.call("getChat",chat_id=channel)
    if chat.get("type")!="channel" or chat.get("username") or chat.get("active_usernames"):
        raise TelegramError("Logging requires a private channel")
    bot.send(channel,log_message(row))
    with db.connection(True) as c:c.execute("UPDATE log_outbox SET sent=1 WHERE log_id=?",(row["id"],))
    return True

def deliver_broadcast(bot,db):
    with db.connection() as c:
        row=c.execute("""SELECT b.*,j.user_id FROM broadcast_jobs j JOIN broadcasts b ON b.id=j.id WHERE j.status='pending' ORDER BY b.date LIMIT 1""").fetchone()
        if not row:return False
        subscribed=c.execute("SELECT 1 FROM news_optin n JOIN users u ON u.id=n.user_id WHERE n.user_id=? AND u.blocked=0",(row["user_id"],)).fetchone()
    status="failed"
    if subscribed:
        try:
            message=row["text"];entities=[]
            for e in row["emoji"].split(","):
                if not e:continue
                message+=" ";offset=len(message.encode("utf-16-le"))//2;message+="⭐"
                entities.append({"type":"custom_emoji","offset":offset,"length":1,"custom_emoji_id":e})
            payload={"chat_id":row["user_id"]}
            if row["button"]:payload["reply_markup"]={"inline_keyboard":[[{"text":row["button"],"url":row["url"]}]]}
            if row["media"]:
                bot.call("sendPhoto",**payload,photo=row["media"],caption=message,caption_entities=entities)
            else:bot.call("sendMessage",**payload,text=message,entities=entities)
            status="sent"
        except TelegramError:pass
    with db.connection(True) as c:c.execute("UPDATE broadcast_jobs SET status=? WHERE id=? AND user_id=?",(status,row["id"],row["user_id"]))
    return True

def backup_key():
    return os.environ.get("BACKUP_KEY","").strip()

def backup(db,label=None):
    from database import ShopError
    from cryptography.fernet import Fernet
    key=backup_key()
    if not key:raise ShopError("BACKUP_KEY не настроен.",503)
    try: cipher=Fernet(key.encode())
    except ValueError:raise ShopError("Некорректный BACKUP_KEY.",503) from None
    directory=Path(db.path).resolve().parent/"backups";directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    directory.chmod(0o700)
    label=label or datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    output=directory/("avilo-"+label+".sqlite3.fernet")
    # SQLite consistent snapshot, protected temporary file, encrypted before publication.
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        plain=Path(tmp)/"snapshot.sqlite3"
        source=sqlite3.connect(db.path,timeout=15);dest=sqlite3.connect(plain)
        try:source.backup(dest)
        finally:dest.close();source.close()
        plain.chmod(0o600)
        encrypted=cipher.encrypt(plain.read_bytes())
        stage=Path(tmp)/"encrypted";stage.write_bytes(encrypted);stage.chmod(0o600);os.replace(stage,output)
    return output

def worker(bot,db):
    last_error=0;last_backup=0;last_log_check=0
    msk=timezone(timedelta(hours=3))
    while True:
        try:
            if time.monotonic()>=last_log_check:
                try:
                    if not deliver_log(bot,db):last_log_check=time.monotonic()+10
                except TelegramError:
                    last_log_check=time.monotonic()+60
                    logging.warning("Канал логов недоступен; записи оставлены в очереди.")
            deliver_broadcast(bot,db)
            if backup_key() and time.monotonic()>=last_backup:
                last_backup=time.monotonic()+60
                label=datetime.now(msk).strftime("%Y-%m-%d")
                output=Path(db.path).resolve().parent/"backups"/("avilo-"+label+".sqlite3.fernet")
                if not output.exists():backup(db,label)
        except Exception:
            if time.monotonic()-last_error>60:
                logging.warning("Фоновая задача временно недоступна.");last_error=time.monotonic()
        time.sleep(1)
