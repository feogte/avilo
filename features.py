"""Restored administration and explicitly isolated payment testing."""
import json,re,sqlite3
import notifications
from datetime import datetime,timezone
from urllib.parse import urlparse

SCHEMA="""
CREATE TABLE IF NOT EXISTS promos(code TEXT PRIMARY KEY,pct INTEGER NOT NULL,lim INTEGER NOT NULL,active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS promo_selected(user_id INTEGER PRIMARY KEY,code TEXT NOT NULL REFERENCES promos(code));
CREATE TABLE IF NOT EXISTS promo_used(code TEXT NOT NULL,user_id INTEGER NOT NULL,deposit_id TEXT NOT NULL UNIQUE,PRIMARY KEY(code,user_id));
CREATE TABLE IF NOT EXISTS deposits(id TEXT PRIMARY KEY,user_id INTEGER NOT NULL,method TEXT NOT NULL,source INTEGER NOT NULL,base INTEGER NOT NULL,bonus INTEGER NOT NULL DEFAULT 0,code TEXT NOT NULL DEFAULT '',status TEXT NOT NULL,date TEXT NOT NULL,balance INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS log_outbox(log_id INTEGER PRIMARY KEY REFERENCES logs(id),sent INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS news_optin(user_id INTEGER PRIMARY KEY REFERENCES users(id));
CREATE TABLE IF NOT EXISTS broadcasts(id TEXT PRIMARY KEY,text TEXT NOT NULL,media TEXT NOT NULL,emoji TEXT NOT NULL,button TEXT NOT NULL,url TEXT NOT NULL,date TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS broadcast_jobs(id TEXT NOT NULL REFERENCES broadcasts(id),user_id INTEGER NOT NULL REFERENCES users(id),status TEXT NOT NULL DEFAULT 'pending',PRIMARY KEY(id,user_id));
"""
VERBS={"promo.select","promo.clear","deposit.create","admin.deposit","admin.promo_create","admin.promo_toggle","admin.channel_add","admin.channel_remove","admin.log_channel","news.optin","admin.broadcast"}
METHODS={"RUB":("RUB",100),"KZT":("KZT",800),"STARS":("ST",100)}
def now():return datetime.now(timezone.utc).isoformat()
def promo_info(c,uid):
    r=c.execute("""SELECT p.*, (SELECT COUNT(*) FROM promo_used WHERE code=p.code) AS used FROM promos p JOIN promo_selected s ON s.code=p.code WHERE s.user_id=? AND p.active=1 AND NOT EXISTS(SELECT 1 FROM promo_used WHERE code=p.code AND user_id=?)""",(uid,uid)).fetchone()
    return dict(r) if r and r["used"]<r["lim"] else None
def quote(method,source):
    from database import ShopError,integer
    if not isinstance(method,str) or method not in METHODS:raise ShopError("Неизвестный метод.")
    source=integer(source,1)
    if method=="STARS" and source%100:raise ShopError("Stars — только целое число.")
    if source<{"RUB":5000,"KZT":40000,"STARS":5600}[method]:raise ShopError("Минимум 50 AVI до бонуса.")
    base=source if method=="RUB" else (source+4)//8 if method=="KZT" else (source*9)//10
    return base
def state_extra(db,c,uid,result,admin):
    result["test_payments"]=db.test_payments
    result["promo"]=promo_info(c,uid)
    result["news_optin"]=bool(c.execute("SELECT 1 FROM news_optin WHERE user_id=?",(uid,)).fetchone())
    result["channels"]=db._settings(c).get("channels",[])
    # History: confirmed rows come from the ledger; pending/rejected requests retain their true status.
    extra=[dict(id=r["id"],type="deposit",title="Тестовое пополнение",detail=r["method"],delta=0,balance=r["balance"],date=r["date"],status=r["status"]) for r in c.execute("SELECT * FROM deposits WHERE user_id=? AND status!='approved' ORDER BY date DESC LIMIT 200",(uid,))]
    result["history"]=sorted(result["history"]+extra,key=lambda r:r["date"],reverse=True)[:200]
    if admin:
        result["promos"]=[dict(r) for r in c.execute("SELECT p.*,(SELECT COUNT(*) FROM promo_used WHERE code=p.code) AS used FROM promos p ORDER BY code")]
        result["deposits"]=[dict(r) for r in c.execute("SELECT * FROM deposits ORDER BY date DESC LIMIT 500")]
        result["stats"]["deposits"]={m:c.execute("SELECT COALESCE(SUM(base+bonus),0) FROM deposits WHERE method=? AND status='approved'",(m,)).fetchone()[0] for m in METHODS}
        result["broadcasts"]=[dict(r) for r in c.execute("""SELECT b.*,(SELECT COUNT(*) FROM broadcast_jobs j WHERE j.id=b.id) total,(SELECT COUNT(*) FROM broadcast_jobs j WHERE j.id=b.id AND status='sent') sent,(SELECT COUNT(*) FROM broadcast_jobs j WHERE j.id=b.id AND status='failed') failed FROM broadcasts b ORDER BY date DESC LIMIT 100""")]
        result["log_pending"]=c.execute("SELECT COUNT(*) FROM log_outbox WHERE sent=0").fetchone()[0]
    return result
def mutate(db,c,uid,verb,d):
    from database import ShopError,text,integer,MAX_POINTS
    if verb=="promo.select":
        code=text(d.get("code"),32).upper()
        p=c.execute("SELECT * FROM promos WHERE code=? AND active=1",(code,)).fetchone()
        if not p or c.execute("SELECT 1 FROM promo_used WHERE code=? AND user_id=?",(code,uid)).fetchone() or c.execute("SELECT COUNT(*) FROM promo_used WHERE code=?",(code,)).fetchone()[0]>=p["lim"]:raise ShopError("Промокод недоступен.")
        c.execute("INSERT INTO promo_selected VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET code=excluded.code",(uid,code))
        return {"message":"Промокод выбран."}
    if verb=="promo.clear":
        c.execute("DELETE FROM promo_selected WHERE user_id=?",(uid,));return {"message":"Промокод убран."}
    if verb=="admin.promo_create":
        code=text(d.get("code"),32).upper()
        if not re.fullmatch(r"[A-Z0-9_-]{1,32}",code):raise ShopError("Неверный код.")
        if c.execute("SELECT 1 FROM promos WHERE code=?",(code,)).fetchone():raise ShopError("Промокод уже существует.")
        c.execute("INSERT INTO promos(code,pct,lim) VALUES(?,?,?)",(code,integer(d.get("pct"),1,10000),integer(d.get("limit"),1,100000000)))
        op=db._op(c,"SYS");db._log(c,op,"Промокод создан",code);return {"message":"Промокод создан."}
    if verb=="admin.promo_toggle":
        code=text(d.get("code"),32)
        if type(d.get("active")) is not bool:raise ShopError("Неверный статус.")
        if not c.execute("UPDATE promos SET active=? WHERE code=?",(int(d["active"]),code)).rowcount:raise ShopError("Промокод не найден.")
        op=db._op(c,"SYS");db._log(c,op,"Промокод изменён",code);return {"message":"Промокод обновлён."}
    if verb=="deposit.create":
        # Strictly isolated tests. No means of recording or approving real money.
        if not db.test_payments:raise ShopError("Платёжные интеграции не подключены.",403)
        method=d.get("method");source=d.get("source");base=quote(method,source)
        p=promo_info(c,uid);code=p["code"] if p else "";op=db._op(c,METHODS[method][0])
        bal=db._user(c,uid)["balance"]
        c.execute("INSERT INTO deposits VALUES(?,?,?,?,?,?,?,?,?,?)",(op,uid,method,source,base,0,code,"pending",now(),bal))
        db._log(c,op,"Тестовая заявка на пополнение",f"ID {uid}\nМетод: {method}\nСумма: {source/100:g}\nК зачислению: {base/100:g} AVI")
        bonus=(base*p["pct"]+5000)//10000 if p else 0
        return {"id":op,"message":"Тестовая заявка создана. Реальный платёж не производился.","notify":[[uid,notifications.deposit_request(uid,op,method,source,base+bonus,bonus=bonus)]]}
    if verb=="admin.deposit":
        if not db.test_payments:raise ShopError("Тестовые пополнения отключены.",403)
        op=text(d.get("id"),32);action=d.get("decision")
        r=c.execute("SELECT * FROM deposits WHERE id=? AND status='pending'",(op,)).fetchone()
        if not r or action not in ("approve","reject","block"):raise ShopError("Заявка недоступна.")
        target=r["user_id"];u=db._user(c,target)
        if action=="approve":
            if u["blocked"]:raise ShopError("Пользователь заблокирован.")
            p=c.execute("SELECT * FROM promos WHERE code=? AND active=1",(r["code"],)).fetchone()
            bonus=0
            if p and not c.execute("SELECT 1 FROM promo_used WHERE code=? AND user_id=?",(p["code"],target)).fetchone() and c.execute("SELECT COUNT(*) FROM promo_used WHERE code=?",(p["code"],)).fetchone()[0]<p["lim"]:
                bonus=(r["base"]*p["pct"]+5000)//10000
                c.execute("INSERT INTO promo_used VALUES(?,?,?)",(p["code"],target,op))
                c.execute("DELETE FROM promo_selected WHERE user_id=? AND code=?",(target,p["code"]))
            balance=db._change(c,target,op,"deposit","Тестовое пополнение",r["method"],r["base"]+bonus)
            c.execute("UPDATE deposits SET status='approved',bonus=?,balance=? WHERE id=?",(bonus,balance,op))
            msg=f"Тестовое пополнение {op}: { (r['base']+bonus)/100:g} AVI; остаток {balance/100:g}. Реальных денег нет."
            db._log(c,op,"Тестовое пополнение подтверждено",f"ID {target}\nМетод: {r['method']}\nЗачислено: {(r['base']+bonus)/100:g} AVI\nБаланс: {balance/100:g} AVI")
        else:
            c.execute("UPDATE deposits SET status='rejected' WHERE id=?",(op,))
            msg=f"Тестовая заявка {op} отклонена."
            db._log(c,op,"Тестовое пополнение отклонено",f"ID {target}")
            if action=="block":
                if target==db.admin_id:raise ShopError("Нельзя заблокировать владельца.")
                c.execute("UPDATE users SET blocked=1 WHERE id=?",(target,))
                db._log(c,db._op(c,"BLOCK"),"Доступ заблокирован",f"ID {target}")
        db._notice(c,op,target,"Тестовое пополнение",msg)
        notice=notifications.deposit_approved(target,op,r["base"]+bonus) if action=="approve" else notifications.deposit_rejected(target,op)
        private=[[target,notice]]
        if action=="block":private.append([target,notifications.block(target,True)])
        return {"id":op,"message":"Заявка обработана.","notify":private}
    if verb=="admin.log_channel":
        channel=integer(d.get("channel"),-10**15,-1000000000)
        c.execute("UPDATE settings SET value=? WHERE key='log_channel_id'",(json.dumps(channel),))
        db._log(c,db._op(c,"SYS"),"Канал логов изменён","");return {"message":"Канал логов сохранён."}
    if verb=="admin.channel_add":
        chat=text(d.get("chat"),64);link=text(d.get("link",""),200,False)
        if not re.fullmatch(r"@[A-Za-z0-9_]{5,32}|-100[0-9]{6,20}",chat):raise ShopError("Неверный ID/username канала.")
        if not link and chat.startswith("@"):link="https://t.me/"+chat[1:]
        u=urlparse(link)
        if u.scheme!="https" or u.hostname!="t.me" or not u.path or u.username or u.password:raise ShopError("Укажите ссылку вступления https://t.me/...")
        channels=db._settings(c).get("channels",[])
        if any(isinstance(v,dict) and v.get("chat")==chat for v in channels):raise ShopError("Канал уже добавлен.")
        channels.append({"chat":chat,"link":link});c.execute("UPDATE settings SET value=? WHERE key='channels'",(json.dumps(channels),));db._log(c,db._op(c,"SYS"),"Канал подписки добавлен","");return {"message":"Канал добавлен."}
    if verb=="admin.channel_remove":
        chat=text(d.get("chat"),64);channels=[v for v in db._settings(c).get("channels",[]) if isinstance(v,dict) and v.get("chat")!=chat]
        c.execute("UPDATE settings SET value=? WHERE key='channels'",(json.dumps(channels),));db._log(c,db._op(c,"SYS"),"Канал подписки удалён","");return {"message":"Канал удалён."}
    if verb=="news.optin":
        if type(d.get("enabled")) is not bool:raise ShopError("Неверное значение.")
        if d["enabled"]:c.execute("INSERT OR IGNORE INTO news_optin VALUES(?)",(uid,))
        else:c.execute("DELETE FROM news_optin WHERE user_id=?",(uid,))
        return {"message":"Настройка рассылок сохранена."}
    if verb=="admin.broadcast":
        message=text(d.get("text"),900);media=text(d.get("media",""),250,False);raw=text(d.get("emoji",""),250,False);button=text(d.get("button",""),60,False);url=text(d.get("url",""),300,False)
        if media and not re.fullmatch(r"[A-Za-z0-9_-]+",media):raise ShopError("Для фото укажите Telegram file_id.")
        emojis=[] if not raw else raw.split(",")
        if len(emojis)>10 or any(not re.fullmatch(r"[0-9]{5,25}",e.strip()) for e in emojis):raise ShopError("Некорректные ID emoji.")
        if bool(button)!=bool(url) or url and (urlparse(url).scheme!="https" or not urlparse(url).hostname):raise ShopError("Нужны текст кнопки и HTTPS-ссылка.")
        op=db._op(c,"MSG");c.execute("INSERT INTO broadcasts VALUES(?,?,?,?,?,?,?)",(op,message,media,','.join(e.strip() for e in emojis),button,url,now()))
        c.execute("INSERT INTO broadcast_jobs(id,user_id) SELECT ?,n.user_id FROM news_optin n JOIN users u ON u.id=n.user_id WHERE u.blocked=0",(op,))
        db._log(c,op,"Рассылка создана","");return {"id":op,"message":"Рассылка поставлена в очередь для согласившихся получателей."}
    raise ShopError("Действие недоступно.",404)
