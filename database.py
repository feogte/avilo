"""Server-owned non-purchasable AVI points, catalog, orders and audit records."""
import features
import notifications
import hashlib
import json
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timezone

MAX_POINTS = 10**12  # hundredths; bounds internal arithmetic, not a financial limit
CARD_PREFIX = "8877"
INITIAL_SETTINGS = {"maintenance": False, "support": "", "reviews": "", "channels": [], "log_channel_id": 0}


class ShopError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def now():
    return datetime.now(timezone.utc).isoformat()


def text(value, limit, required=True):
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ShopError("Проверьте текстовое поле.")
    return value.strip()


def integer(value, low=0, high=MAX_POINTS):
    if type(value) is not int or not low <= value <= high:
        raise ShopError("Некорректное число.")
    return value


def card(number):
    return CARD_PREFIX + str(number).zfill(12)


def serial(value):
    if not isinstance(value, str):
        raise ShopError("Укажите номер карты.")
    value = value.replace(" ", "")
    if not re.fullmatch(r"8877[0-9]{12}", value):
        raise ShopError("Неверный номер карты.")
    return int(value[4:])


class Database:
    def __init__(self, path, admin_id, support="", *, test_payments=False, log_channel_id=0):
        self.path = str(path)
        self.test_payments = bool(test_payments)
        self.initial_log_channel_id = log_channel_id
        if self.test_payments and "test" not in Path(self.path).name.lower():
            raise ValueError("Test payments require a separate test database")
        self.admin_id = integer(admin_id, 1, 2**53-1)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path,timeout=15) as bootstrap:
            bootstrap.execute("PRAGMA journal_mode=WAL")
        with self.connection() as conn:
            conn.executescript("""
            CREATE TABLE IF NOT EXISTS users(
                id INTEGER PRIMARY KEY, number INTEGER NOT NULL UNIQUE,
                name TEXT NOT NULL, username TEXT NOT NULL DEFAULT '',
                balance INTEGER NOT NULL DEFAULT 0 CHECK(balance BETWEEN 0 AND 1000000000000),
                spent INTEGER NOT NULL DEFAULT 0,
                blocked INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS products(
                id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
                description TEXT NOT NULL, category TEXT NOT NULL, price INTEGER NOT NULL CHECK(price>0),
                stock INTEGER NOT NULL CHECK(stock>=0), emoji TEXT NOT NULL,
                hidden INTEGER NOT NULL DEFAULT 0,
                calling_code TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS counters(prefix TEXT PRIMARY KEY, value INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS orders(
                id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
                product_id INTEGER REFERENCES products(id), title TEXT NOT NULL,
                qty INTEGER NOT NULL, cost INTEGER NOT NULL, date TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Оформлен',
                calling_code TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS assigned_numbers(
                order_id TEXT NOT NULL REFERENCES orders(id),
                position INTEGER NOT NULL,
                number TEXT NOT NULL UNIQUE,
                PRIMARY KEY(order_id,position)
            );
            CREATE TABLE IF NOT EXISTS ledger(
                id INTEGER PRIMARY KEY AUTOINCREMENT, operation TEXT NOT NULL,
                user_id INTEGER NOT NULL REFERENCES users(id), type TEXT NOT NULL,
                title TEXT NOT NULL, detail TEXT NOT NULL, delta INTEGER NOT NULL,
                balance INTEGER NOT NULL, date TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS notices(
                id INTEGER PRIMARY KEY AUTOINCREMENT, operation TEXT NOT NULL,
                user_id INTEGER NOT NULL REFERENCES users(id), title TEXT NOT NULL,
                message TEXT NOT NULL, date TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS logs(
                id INTEGER PRIMARY KEY AUTOINCREMENT, operation TEXT NOT NULL,
                title TEXT NOT NULL, detail TEXT NOT NULL, date TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS requests(
                user_id INTEGER NOT NULL, key TEXT NOT NULL, fingerprint TEXT NOT NULL,
                result TEXT NOT NULL, PRIMARY KEY(user_id,key)
            );
            """)
            conn.executescript(features.SCHEMA)
            # Additive migration for the existing v1 database; historical orders stay unchanged.
            for table in ("products","orders"):
                if not any(r["name"]=="calling_code" for r in conn.execute(f"PRAGMA table_info({table})")):
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN calling_code TEXT NOT NULL DEFAULT ''")
            for key, value in INITIAL_SETTINGS.items():
                conn.execute("INSERT OR IGNORE INTO settings VALUES(?,?)", (key, json.dumps(support if key=="support" else log_channel_id if key=="log_channel_id" else value)))
            mode="test" if self.test_payments else "live"
            saved=conn.execute("SELECT value FROM settings WHERE key='installation_mode'").fetchone()
            if saved and json.loads(saved["value"])!=mode:
                raise RuntimeError("Cannot switch a database between live and test mode")
            if self.test_payments and not saved and conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
                raise RuntimeError("Test mode requires a new isolated database")
            conn.execute("INSERT OR IGNORE INTO settings VALUES('installation_mode',?)",(json.dumps(mode),))
            owner = conn.execute("SELECT id FROM users WHERE number=1").fetchone()
            if owner and owner["id"] != self.admin_id:
                raise RuntimeError("ADMIN_ID does not match the existing database owner.")
            existing = conn.execute("SELECT number FROM users WHERE id=?", (self.admin_id,)).fetchone()
            if existing and existing["number"] != 1:
                raise RuntimeError("Cannot change database owner.")
            conn.execute("INSERT OR IGNORE INTO users(id,number,name) VALUES(?,1,'Avilo · Администратор')", (self.admin_id,))
        try:
            Path(self.path).chmod(0o600)
        except OSError:
            pass

    @contextmanager
    def connection(self, write=False):
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def register(self, user):
        uid = integer(user.get("id"), 1, 2**53-1)
        name = " ".join(str(user.get(k) or "").strip() for k in ("first_name", "last_name")).strip()[:100] or "Пользователь"
        username = str(user.get("username") or "")[:64]
        with self.connection(True) as c:
            old = c.execute("SELECT id FROM users WHERE id=?", (uid,)).fetchone()
            if old:
                c.execute("UPDATE users SET name=?,username=? WHERE id=?", (name, username, uid))
            else:
                number = c.execute("SELECT COALESCE(MAX(number),1)+1 FROM users").fetchone()[0]
                c.execute("INSERT INTO users(id,number,name,username) VALUES(?,?,?,?)", (uid, number, name, username))
        return uid

    def _user(self, c, uid):
        user = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if not user:
            raise ShopError("Пользователь не найден.", 404)
        return user

    def _public_user(self, u):
        return dict(id=str(u["id"]), card=card(u["number"]), name=u["name"], username=u["username"],
                    balance=u["balance"], spent=u["spent"], blocked=bool(u["blocked"]))

    def _settings(self, c):
        return {r["key"]: json.loads(r["value"]) for r in c.execute("SELECT * FROM settings")}

    @property
    def log_channel_id(self):
        with self.connection() as c:return self._settings(c).get("log_channel_id",0)

    def _available(self, c, uid):
        if self._user(c, uid)["blocked"]:
            raise ShopError("Доступ заблокирован.", 403)
        if self._settings(c)["maintenance"]:
            raise ShopError("Магазин временно закрыт.", 403)

    def _op(self, c, prefix):
        c.execute("INSERT INTO counters VALUES(?,1) ON CONFLICT(prefix) DO UPDATE SET value=value+1", (prefix,))
        n = c.execute("SELECT value FROM counters WHERE prefix=?", (prefix,)).fetchone()[0]
        if n>9999999:
            raise ShopError("Счётчик операций исчерпан.", 503)
        return f"AVI_{prefix}_{n:07d}"

    def _log(self, c, op, title, detail):
        cur=c.execute("INSERT INTO logs(operation,title,detail,date) VALUES(?,?,?,?)", (op,title,detail,now()))
        if self._settings(c).get("log_channel_id"):
            c.execute("INSERT INTO log_outbox(log_id) VALUES(?)",(cur.lastrowid,))

    def _notice(self, c, op, uid, title, message):
        c.execute("INSERT INTO notices(operation,user_id,title,message,date) VALUES(?,?,?,?,?)", (op,uid,title,message,now()))

    def _change(self, c, uid, op, kind, title, detail, delta):
        u = self._user(c, uid)
        balance = u["balance"] + delta
        if not 0 <= balance <= MAX_POINTS:
            raise ShopError("Недостаточно AVI или превышено техническое ограничение.")
        c.execute("UPDATE users SET balance=? WHERE id=?", (balance,uid))
        c.execute("INSERT INTO ledger(operation,user_id,type,title,detail,delta,balance,date) VALUES(?,?,?,?,?,?,?,?)",
                  (op,uid,kind,title,detail,delta,balance,now()))
        return balance

    def _orders(self,c,uid,limit):
        orders=[dict(r) for r in c.execute("SELECT id,title,qty,cost,date,status,calling_code FROM orders WHERE user_id=? ORDER BY date DESC LIMIT ?",(uid,limit))]
        for o in orders:
            o["numbers"]=[r["number"] for r in c.execute("SELECT number FROM assigned_numbers WHERE order_id=? ORDER BY position",(o["id"],))]
        return orders

    def user_orders(self, uid):
        with self.connection() as c:
            return self._orders(c,uid,100)

    def state(self, uid):
        with self.connection() as c:
            u = self._user(c, uid)
            cfg = self._settings(c)
            admin = uid == self.admin_id
            locked = bool(u["blocked"] or cfg["maintenance"])
            # A locked customer sees no catalog, balances or other customer records.
            result = {"user":self._public_user(u), "admin":admin, "maintenance":cfg["maintenance"],
                      "support":cfg["support"], "reviews":cfg["reviews"], "payments":False,
                      "products":[], "leaders":[], "orders":[], "history":[], "notices":[], "rank":None,
                      "order_count":0}
            if locked and not admin:
                result["user"].pop("balance",None)
                result["user"].pop("spent",None)
                return result
            result["products"] = [dict(r) for r in c.execute("SELECT * FROM products "+("" if admin else "WHERE hidden=0")+" ORDER BY id")]
            result["orders"] = self._orders(c,uid,200)
            result["order_count"] = c.execute("SELECT COUNT(*) FROM orders WHERE user_id=?",(uid,)).fetchone()[0]
            result["history"] = [dict(r) for r in c.execute("SELECT operation AS id,type,title,detail,delta,balance,date FROM ledger WHERE user_id=? ORDER BY id DESC LIMIT 200",(uid,))]
            result["notices"] = [dict(r) for r in c.execute("SELECT operation AS id,title,message,date FROM notices WHERE user_id=? ORDER BY id DESC LIMIT 200",(uid,))]
            # Only public display names and totals are available in the ranking.
            result["leaders"] = [dict(name=r["name"],spent=r["spent"],me=r["id"]==uid) for r in c.execute("SELECT id,name,spent FROM users WHERE blocked=0 ORDER BY spent DESC, number LIMIT 10")]
            result["rank"] = c.execute("SELECT COUNT(*)+1 FROM users WHERE blocked=0 AND (spent>? OR (spent=? AND number<?))",(u["spent"],u["spent"],u["number"])).fetchone()[0]
            if admin:
                result["users"] = [self._public_user(r) for r in c.execute("SELECT * FROM users ORDER BY number LIMIT 1000")]
                result["logs"] = [dict(r) for r in c.execute("SELECT operation AS id,title,detail,date FROM logs ORDER BY id DESC LIMIT 500")]
                result["settings"] = cfg
                result["all_orders"] = [dict(r) for r in c.execute("SELECT id,user_id,title,qty,cost,date,status,calling_code FROM orders ORDER BY date DESC LIMIT 500")]
                result["stats"] = dict(c.execute("SELECT COUNT(*) AS users,COALESCE(SUM(balance),0) AS balances,COALESCE(SUM(spent),0) AS turnover FROM users").fetchone())
                result["stats"]["orders"] = c.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
                result["stats"]["fees"] = c.execute("SELECT COALESCE(SUM(delta),0) FROM ledger WHERE type='fee'").fetchone()[0]
            return features.state_extra(self,c,uid,result,admin)

    def resolve(self, uid, value):
        num=serial(value)
        with self.connection() as c:
            self._available(c,uid)
            u=c.execute("SELECT id,name,blocked FROM users WHERE number=?", (num,)).fetchone()
            if not u or u["id"]==uid or u["blocked"]:
                raise ShopError("Карта недоступна для перевода.",404)
            return {"card":card(num),"name":u["name"]}

    def action(self, uid, verb, data, key):
        if not isinstance(data, dict) or not isinstance(key,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{16,80}",key):
            raise ShopError("Недопустимый запрос.")
        if not isinstance(verb,str):
            raise ShopError("Недопустимое действие.")
        admin = verb.startswith("admin.")
        allowed={"purchase","transfer","admin.adjust","admin.block","admin.product","admin.hide",
                 "admin.settings","admin.order_done"} | features.VERBS
        if verb not in allowed:
            raise ShopError("Действие недоступно.",404)
        if admin and uid != self.admin_id:
            raise ShopError("Доступ только владельцу.",403)
        fingerprint = hashlib.sha256(json.dumps([verb,data],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        with self.connection(True) as c:
            previous=c.execute("SELECT fingerprint,result FROM requests WHERE user_id=? AND key=?",(uid,key)).fetchone()
            if previous:
                if previous["fingerprint"] != fingerprint:
                    raise ShopError("Номер запроса уже использован.",409)
                result=json.loads(previous["result"])
                result["duplicate"]=True
                return result
            if not admin and not (verb=="news.optin" and data.get("enabled") is False):
                self._available(c,uid)
            result=self._mutate(c,uid,verb,data)
            c.execute("INSERT INTO requests VALUES(?,?,?,?)",(uid,key,fingerprint,json.dumps(result,ensure_ascii=False)))
            return result

    def _mutate(self,c,uid,verb,d):
        if verb=="purchase":
            pid=integer(d.get("product"),1,2**53-1)
            qty=integer(d.get("quantity"),1,1000)
            p=c.execute("SELECT * FROM products WHERE id=? AND hidden=0",(pid,)).fetchone()
            if not p or p["stock"]<qty:
                raise ShopError("Товар закончился или скрыт.",409)
            if integer(d.get("expected_price"),1)!=p["price"]:
                raise ShopError("Цена изменилась. Обновите каталог.",409)
            cost=p["price"]*qty
            op=self._op(c,"ORDER")
            balance=self._change(c,uid,op,"purchase","Покупка",p["title"],-cost)
            c.execute("UPDATE products SET stock=stock-? WHERE id=?",(qty,pid))
            c.execute("UPDATE users SET spent=spent+? WHERE id=?",(cost,uid))
            c.execute("INSERT INTO orders(id,user_id,product_id,title,qty,cost,date,calling_code) VALUES(?,?,?,?,?,?,?,?)",(op,uid,pid,p["title"],qty,cost,now(),p["calling_code"]))
            self._log(c,op,"Покупка",f"ID {uid}\nТовар: {p['title']}\nКоличество: {qty}\nСписано: {cost/100:g} AVI")
            msg=f"Заказ {op} оформлен. Остаток: {balance/100:g} AVI. Для получения разрешённого товара обратитесь к владельцу."
            self._notice(c,op,uid,"Покупка оформлена",msg)
            return {"id":op,"message":msg,"notify":[[uid,notifications.purchase(uid,op,p["calling_code"] or p["title"],qty,cost)]]}
        if verb=="transfer":
            amount=integer(d.get("amount"),1000)
            number=serial(d.get("card"))
            target=c.execute("SELECT * FROM users WHERE number=?",(number,)).fetchone()
            if not target or target["id"]==uid or target["blocked"]:
                raise ShopError("Карта недоступна для перевода.")
            fee=(amount*2+50)//100 if amount>100000 else 0
            if self._user(c,uid)["balance"]<amount+fee:
                raise ShopError("Недостаточно AVI.")
            op=self._op(c,"TRANS")
            balance=self._change(c,uid,op,"transfer","Перевод",f"Получатель: {target['name']} · {card(number)}; комиссия {fee/100:g} AVI",-amount-fee)
            dest=self._change(c,target["id"],op,"transfer","Входящий перевод",f"Отправитель: {card(self._user(c,uid)['number'])}",amount)
            if fee:
                owner_balance=self._change(c,self.admin_id,op,"fee","Комиссия",op,fee)
                if uid==self.admin_id:
                    balance=owner_balance
                if target["id"]==self.admin_id:
                    dest=owner_balance
            self._log(c,op,"Перевод",f"Отправитель: {uid}\nПолучатель: {target['id']}\nСумма: {amount/100:g} AVI\nКомиссия: {fee/100:g} AVI")
            msg=f"{op}: перевод {amount/100:g} AVI выполнен, комиссия {fee/100:g}. Остаток {balance/100:g} AVI."
            received=f"{op}: получено {amount/100:g} AVI. Остаток {dest/100:g} AVI."
            self._notice(c,op,uid,"Перевод выполнен",msg)
            self._notice(c,op,target["id"],"Входящий перевод",received)
            return {"id":op,"message":msg,"notify":[[uid,notifications.transfer(uid,op,target["id"],amount,fee=fee)],[target["id"],notifications.transfer(target["id"],op,uid,amount,incoming=True)]]}
        if verb=="admin.adjust":
            target=integer(d.get("user"),1,2**53-1)
            self._user(c,target)
            delta=integer(d.get("delta"),-MAX_POINTS,MAX_POINTS)
            if not delta: raise ShopError("Сумма не может быть нулевой.")
            reason=text(d.get("reason"),300)
            op=self._op(c,"ADMIN")
            bal=self._change(c,target,op,"adjust","Изменение баланса",reason,delta)
            msg=f"{op}: {delta/100:+g} AVI. Причина: {reason}. Остаток: {bal/100:g} AVI."
            self._log(c,op,"Коррекция баланса",f"ID {target}\nИзменение: {delta/100:+g} AVI\nБаланс: {bal/100:g} AVI\nПричина: {reason}")
            self._notice(c,op,target,"Баланс изменён",msg)
            return {"id":op,"message":"Баланс изменён.","notify":[[target,notifications.adjustment(target,op,delta,reason)]]}
        if verb=="admin.block":
            target=integer(d.get("user"),1,2**53-1)
            self._user(c,target)
            if target==self.admin_id: raise ShopError("Нельзя заблокировать владельца.")
            blocked=d.get("blocked")
            if type(blocked) is not bool: raise ShopError("Неверный статус.")
            c.execute("UPDATE users SET blocked=? WHERE id=?",(int(blocked),target))
            op=self._op(c,"BLOCK")
            label="Доступ заблокирован" if blocked else "Доступ восстановлен"
            self._log(c,op,label,f"ID {target}. Баланс сохранён.")
            self._notice(c,op,target,label,"Баланс сохранён.")
            return {"id":op,"message":label,"notify":[[target,notifications.block(target,blocked)]]}
        if verb=="admin.product":
            pid=d.get("id")
            code=text(d.get("calling_code",""),4,False)
            if code and not re.fullmatch(r"\+[1-9][0-9]{0,2}",code):
                raise ShopError("Код страны должен иметь формат +7 или +1.")
            fields=(text(d.get("title"),100),text(d.get("description"),500,False),text(d.get("category"),80),
                    integer(d.get("price"),1),integer(d.get("stock"),0,1000000),text(d.get("emoji"),16,False) or "🌐",code)
            if pid is None:
                c.execute("INSERT INTO products(title,description,category,price,stock,emoji,calling_code) VALUES(?,?,?,?,?,?,?)",fields)
            else:
                pid=integer(pid,1,2**53-1)
                if not c.execute("UPDATE products SET title=?,description=?,category=?,price=?,stock=?,emoji=?,calling_code=? WHERE id=?",(*fields,pid)).rowcount:
                    raise ShopError("Товар не найден.",404)
            op=self._op(c,"SYS")
            self._log(c,op,"Каталог изменён",fields[0])
            return {"id":op,"message":"Товар сохранён."}
        if verb=="admin.hide":
            pid=integer(d.get("id"),1,2**53-1)
            if type(d.get("hidden")) is not bool: raise ShopError("Неверный статус.")
            if not c.execute("UPDATE products SET hidden=? WHERE id=?",(int(d["hidden"]),pid)).rowcount:
                raise ShopError("Товар не найден.",404)
            op=self._op(c,"SYS")
            self._log(c,op,"Видимость товара",str(pid))
            return {"id":op,"message":"Каталог обновлён."}
        if verb=="admin.settings":
            cfg=self._settings(c)
            if not d or any(k not in {"maintenance","support","reviews"} for k in d):
                raise ShopError("Неизвестная настройка.")
            for k,v in d.items():
                if k=="maintenance" and type(v) is not bool:
                    raise ShopError("Неверный статус.")
                if k!="maintenance":
                    v=text(v,33,False).lstrip("@")
                    if v and not re.fullmatch(r"[A-Za-z0-9_]{5,32}",v): raise ShopError("Некорректный username.")
                c.execute("UPDATE settings SET value=? WHERE key=?",(json.dumps(v,ensure_ascii=False),k))
            op=self._op(c,"SYS")
            self._log(c,op,"Настройки изменены",", ".join(d))
            return {"id":op,"message":"Настройки сохранены."}
        if verb=="admin.order_done":
            op=text(d.get("id"),32)
            item=c.execute("SELECT user_id,status,calling_code,qty FROM orders WHERE id=?",(op,)).fetchone()
            if not item or item["status"]!="Оформлен":
                raise ShopError("Заказ не найден или уже обработан.")
            if item["calling_code"]:
                # These are numbers legally assigned to the purchaser by an authorized provider,
                # not credentials, sessions, or telephone numbers linked to someone else's account.
                numbers=d.get("numbers")
                if d.get("authorized_assignment") is not True:
                    raise ShopError("Подтвердите законное предоставление номеров покупателю.")
                if not isinstance(numbers,list) or len(numbers)!=item["qty"]:
                    raise ShopError("Укажите фактически присвоенный номер для каждой позиции.")
                normalized=[]
                for raw in numbers:
                    if not isinstance(raw,str) or len(raw)>40:
                        raise ShopError("Неверный формат номера.")
                    number=re.sub(r"[ ()-]","",raw.strip())
                    if not re.fullmatch(r"\+[1-9][0-9]{7,14}",number) or not number.startswith(item["calling_code"]):
                        raise ShopError("Проверьте международный формат и код страны.")
                    normalized.append(number)
                if len(set(normalized))!=len(normalized):
                    raise ShopError("Номера не должны повторяться.")
                try:
                    c.executemany("INSERT INTO assigned_numbers(order_id,position,number) VALUES(?,?,?)",
                                  [(op,i,n) for i,n in enumerate(normalized,1)])
                except sqlite3.IntegrityError:
                    raise ShopError("Один из номеров уже был присвоен другому заказу.",409) from None
            elif d.get("numbers"):
                raise ShopError("Для этого товара телефонные номера не предусмотрены.")
            c.execute("UPDATE orders SET status='Выполнен' WHERE id=?",(op,))
            msg=f"Заказ {op} отмечен выполненным. Если есть вопросы, обратитесь в поддержку."
            self._log(c,op,"Заказ выполнен",f"ID {item['user_id']}")
            self._notice(c,op,item["user_id"],"Заказ выполнен",msg)
            return {"id":op,"message":"Заказ выполнен.","notify":[[item["user_id"],msg]]}
        return features.mutate(self,c,uid,verb,d)
