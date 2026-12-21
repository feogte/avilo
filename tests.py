import hashlib
import hmac
import json
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from backend import verify_init_data, build_server
from database import Database, ShopError, card
from main import handle
from settings import Settings


def sign(fields, token):
    check="\n".join(f"{key}={value}" for key,value in sorted(fields.items()))
    secret=hmac.new(b"WebAppData",token.encode(),hashlib.sha256).digest()
    signature=hmac.new(secret,check.encode(),hashlib.sha256).hexdigest()
    return urlencode(dict(fields,hash=signature))


class FakeBot:
    def __init__(self):self.sent=[]
    def send(self,*args):self.sent.append(args)


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/"test.sqlite"
        self.db=Database(self.path,100)
        self.settings=Settings("TEST_TOKEN","https://example.com",100,"","127.0.0.1",0,str(self.path))
        self.db.register({"id":101,"first_name":"Buyer","username":"buyer"})
        self.db.register({"id":102,"first_name":"Recipient"})
        self.counter=0

    def tearDown(self):
        self.temp.cleanup()

    def action(self,uid,verb,data,key=None):
        self.counter+=1
        return self.db.action(uid,verb,data,key or f"test_request_{self.counter:08d}")

    def fund(self,uid=101,delta=250000):
        return self.action(100,"admin.adjust",{"user":uid,"delta":delta,"reason":"Free points"})

    def product(self,stock=4):
        self.action(100,"admin.product",{"title":"Licensed demo asset","description":"Example","category":"Asset","price":6900,"stock":stock,"emoji":"📦"})
        return self.db.state(100)["products"][0]["id"]

    def test_auth(self):
        fields={"auth_date":"1000","user":json.dumps({"id":100})}
        signed=sign(fields,self.settings.token)
        self.assertEqual(verify_init_data(signed,self.settings.token,now=1010)["id"],100)
        for raw,token,when in [(signed,"wrong",1010),(signed,self.settings.token,5000),(signed+"&auth_date=1000",self.settings.token,1010)]:
            with self.assertRaises(ValueError):verify_init_data(raw,token,now=when)
        with self.assertRaises(ValueError):verify_init_data(sign({"auth_date":"1000","user":'{"id":true}'},self.settings.token),self.settings.token,now=1010)

    def test_profiles_owner_reserved_and_persistence(self):
        a,b,owner=(self.db.state(i)["user"] for i in (101,102,100))
        self.assertEqual([a["card"],b["card"],owner["card"]],[card(2),card(3),card(1)])
        self.assertEqual(a["balance"],0)
        self.assertEqual(self.db.state(101)["products"],[])
        self.db.register({"id":101,"first_name":"Renamed"})
        reopened=Database(self.path,100)
        self.assertEqual(reopened.state(101)["user"]["card"],card(2))
        self.assertEqual(reopened.state(101)["user"]["name"],"Renamed")
        with self.assertRaises(RuntimeError):Database(self.path,999)

    def test_purchase_and_idempotency(self):
        self.fund()
        p=self.product()
        data={"product":p,"quantity":2,"expected_price":6900}
        first=self.action(101,"purchase",data,"same_request_123456789")
        again=self.action(101,"purchase",data,"same_request_123456789")
        self.assertEqual(first["id"],again["id"])
        self.assertTrue(again["duplicate"])
        self.assertEqual(self.db.state(101)["user"]["balance"],236200)
        self.assertEqual(self.db.state(101)["user"]["spent"],13800)
        self.assertEqual(self.db.state(102)["products"][0]["stock"],2)
        self.assertEqual(self.db.state(102)["orders"],[])
        self.assertEqual(len(self.db.user_orders(101)),1)
        with self.assertRaises(ShopError):self.action(101,"purchase",{**data,"quantity":1},"same_request_123456789")
        self.action(100,"admin.order_done",{"id":first["id"]})
        self.assertEqual(self.db.user_orders(101)[0]["status"],"Выполнен")

    def test_stock_price_hidden_and_balance_checks(self):
        p=self.product(stock=1)
        data={"product":p,"quantity":1,"expected_price":6900}
        with self.assertRaises(ShopError):self.action(101,"purchase",data)
        self.fund()
        with self.assertRaises(ShopError):self.action(101,"purchase",{**data,"expected_price":1})
        self.action(100,"admin.hide",{"id":p,"hidden":True})
        self.assertEqual(self.db.state(101)["products"],[])
        with self.assertRaises(ShopError):self.action(101,"purchase",data)
        self.action(100,"admin.hide",{"id":p,"hidden":False})
        self.action(101,"purchase",data)
        with self.assertRaises(ShopError):self.action(101,"purchase",data)
        self.assertEqual(self.db.state(101)["user"]["balance"],243100)

    def test_transfer_atomic_and_fee(self):
        self.fund()
        self.assertEqual(self.db.resolve(101,card(3))["name"],"Recipient")
        self.action(101,"transfer",{"card":card(3),"amount":120000})
        self.assertEqual(self.db.state(101)["user"]["balance"],127600)
        self.assertEqual(self.db.state(102)["user"]["balance"],120000)
        self.assertEqual(self.db.state(100)["user"]["balance"],2400)
        self.assertEqual(self.db.state(100)["stats"]["fees"],2400)
        with self.assertRaises(ShopError):self.action(101,"transfer",{"card":card(3),"amount":127000})
        self.assertEqual(self.db.state(101)["user"]["balance"],127600)
        self.assertEqual(self.db.state(102)["user"]["balance"],120000)
        self.action(101,"transfer",{"card":card(3),"amount":100000})
        self.assertEqual(self.db.state(100)["user"]["balance"],2400)

    def test_admin_permissions_block_maintenance(self):
        self.fund()
        p=self.product()
        with self.assertRaises(ShopError) as e:
            self.action(101,"admin.adjust",{"user":101,"delta":100,"reason":"x"})
        self.assertEqual(e.exception.status,403)
        self.assertNotIn("users",self.db.state(101))
        self.action(100,"admin.block",{"user":101,"blocked":True})
        b=self.db.state(101);self.assertEqual(b["products"],[]);self.assertNotIn("balance",b["user"])
        with self.assertRaises(ShopError):self.action(101,"purchase",{"product":p,"quantity":1,"expected_price":6900})
        self.action(100,"admin.block",{"user":101,"blocked":False})
        self.assertEqual(self.db.state(101)["user"]["balance"],250000)
        self.action(100,"admin.settings",{"maintenance":True})
        with self.assertRaises(ShopError):self.action(101,"transfer",{"card":card(3),"amount":1000})
        self.action(100,"admin.settings",{"maintenance":False})
        self.assertEqual(self.db.state(101)["user"]["balance"],250000)

    def test_concurrent_orders(self):
        self.fund(101);self.fund(102);p=self.product(stock=1)
        def buy(uid):
            try:return self.db.action(uid,"purchase",{"product":p,"quantity":1,"expected_price":6900},f"concurrent_request_{uid}")
            except ShopError:return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            result=list(pool.map(buy,(101,102)))
        self.assertEqual(sum(r is not None for r in result),1)
        self.assertEqual(self.db.state(100)["products"][0]["stock"],0)

    def test_number_history_empty_then_only_owner_of_order(self):
        self.fund()
        self.action(100,"admin.product",{"title":"Licensed phone service","description":"Allocated by an authorized operator","category":"Phone service","price":6900,"stock":3,"emoji":"📱","calling_code":"+1"})
        p=self.db.state(100)["products"][0]["id"]
        order=self.action(101,"purchase",{"product":p,"quantity":2,"expected_price":6900})
        o=self.db.state(101)["orders"][0]
        self.assertEqual(o["calling_code"],"+1")
        self.assertEqual(o["numbers"],[])
        self.assertEqual(o["cost"],13800)
        self.assertTrue(o["date"])
        # Reserved fictional numbers are used only inside this temporary test.
        numbers=["+12025550100","+12025550101"]
        bad={"id":order["id"],"numbers":numbers}
        with self.assertRaises(ShopError):self.action(100,"admin.order_done",bad)
        with self.assertRaises(ShopError):self.action(100,"admin.order_done",{**bad,"authorized_assignment":True,"numbers":["+12025550100"]})
        with self.assertRaises(ShopError):self.action(102,"admin.order_done",{**bad,"authorized_assignment":True})
        self.assertEqual(self.db.state(101)["orders"][0]["numbers"],[])
        self.action(100,"admin.order_done",{**bad,"authorized_assignment":True})
        self.assertEqual(self.db.state(101)["orders"][0]["numbers"],numbers)
        self.assertEqual(self.db.state(102)["orders"],[])
        self.assertNotIn(numbers[0],json.dumps(self.db.state(102)))
        self.assertNotIn(numbers[0],json.dumps(self.db.state(100)["logs"]))
        self.assertNotIn(numbers[0],json.dumps(self.db.state(100)["all_orders"]))
        reopened=Database(self.path,100)
        self.assertEqual(reopened.state(101)["orders"][0]["numbers"],numbers)

    def test_restored_features_and_live_payment_gate(self):
        self.action(100,"admin.promo_create",{"code":"BONUS","pct":1000,"limit":1})
        self.action(101,"promo.select",{"code":"BONUS"})
        self.assertEqual(self.db.state(101)["promo"]["pct"],1000)
        with self.assertRaises(ShopError):self.action(101,"deposit.create",{"method":"RUB","source":10000})
        self.assertEqual(self.db.state(101)["user"]["balance"],0)
        with self.assertRaises(ShopError):self.action(101,"admin.promo_create",{"code":"NO","pct":100,"limit":1})

    def test_isolated_deposit_and_bonus_once(self):
        path=Path(self.temp.name)/"payments-test.sqlite"
        db=Database(path,100,test_payments=True)
        for i in [101,102]:db.register({"id":i,"first_name":"Test"})
        def act(uid,verb,data):
            self.counter+=1
            return db.action(uid,verb,data,f"test_deposit_{self.counter:08d}")
        act(100,"admin.promo_create",{"code":"BONUS","pct":1000,"limit":1})
        act(101,"promo.select",{"code":"BONUS"})
        act(102,"promo.select",{"code":"BONUS"})
        first=act(101,"deposit.create",{"method":"KZT","source":80000})
        self.assertEqual(db.state(101)["user"]["balance"],0)
        self.assertEqual(db.state(101)["history"][0]["status"],"pending")
        act(100,"admin.deposit",{"id":first["id"],"decision":"approve"})
        self.assertEqual(db.state(101)["user"]["balance"],11000)
        second=act(102,"deposit.create",{"method":"STARS","source":10000})
        act(100,"admin.deposit",{"id":second["id"],"decision":"approve"})
        self.assertEqual(db.state(102)["user"]["balance"],9000)
        with self.assertRaises(ShopError):act(100,"admin.deposit",{"id":first["id"],"decision":"approve"})
        with self.assertRaises(RuntimeError):Database(path,100)

    def test_private_log_queue_and_broadcast_optin(self):
        from services import deliver_log, deliver_broadcast, membership
        db=Database(Path(self.temp.name)/"logs.sqlite",100,log_channel_id=-1001234567890)
        db.register({"id":101,"first_name":"One"})
        db.register({"id":102,"first_name":"Two"})
        class Bot:
            def __init__(self):self.sent=[]
            def call(self,method,**payload):
                if method=="getChat":return {"type":"channel"}
                if method=="getChatMember":return {"status":"member" if payload["user_id"]==101 else "left"}
                self.sent.append((method,payload));return {}
            def send(self,cid,txt):self.sent.append((cid,txt))
        def act(uid,verb,data):
            self.counter+=1
            return db.action(uid,verb,data,f"logs_broadcast_{self.counter:08d}")
        act(100,"admin.adjust",{"user":101,"delta":1000,"reason":"Private reason +12025550100"})
        bot=Bot()
        self.assertTrue(deliver_log(bot,db));self.assertIn("AVI_ADMIN",bot.sent[0][1])
        self.assertNotIn("+12025550100",bot.sent[0][1]);self.assertFalse(deliver_log(bot,db))
        act(100,"admin.channel_add",{"chat":"@examplechannel","link":"https://t.me/examplechannel"})
        self.assertEqual(membership(bot,db,101),[])
        self.assertEqual(len(membership(bot,db,102)),1)
        act(101,"news.optin",{"enabled":True})
        act(100,"admin.broadcast",{"text":"News","media":"","emoji":"","button":"","url":""})
        self.assertTrue(deliver_broadcast(bot,db));self.assertEqual(bot.sent[-1][1]["chat_id"],101)
        self.assertFalse(deliver_broadcast(bot,db))
        self.assertEqual(db.state(100)["broadcasts"][0]["sent"],1)

    def test_encrypted_backup(self):
        from services import backup
        from cryptography.fernet import Fernet
        from unittest.mock import patch
        key=Fernet.generate_key()
        with patch.dict("os.environ",{"BACKUP_KEY":key.decode()}):
            output=backup(self.db)
        self.assertNotIn(b"SQLite format 3",output.read_bytes())
        self.assertTrue(Fernet(key).decrypt(output.read_bytes()).startswith(b"SQLite format 3"))

    def test_bot_brand_admin_and_orders(self):
        bot=FakeBot()
        def message(uid,txt):
            handle({"message":{"chat":{"id":uid,"type":"private"},"from":{"id":uid},"text":txt}},bot,self.settings,self.db)
        message(101,"/start");self.assertIn("Avilo Shop",bot.sent[-1][1])
        message(101,"/admin");self.assertIn("доступен владельцу",bot.sent[-1][1])
        message(100,"/admin");self.assertIn("управление",bot.sent[-1][1])
        message(101,"/orders");self.assertIn("Пока нет",bot.sent[-1][1])

    def check_private_notice(self, result, index, uid, emoji_id, title, *, transaction=True):
        target, payload=result["notify"][index]
        self.assertEqual(target,uid)
        text=payload["text"]
        raw=text.encode("utf-16-le")
        def value(entity):
            return raw[2*entity["offset"]:2*(entity["offset"]+entity["length"])].decode("utf-16-le")
        entities=payload["entities"]
        self.assertEqual(entities[0]["type"],"custom_emoji")
        self.assertEqual(entities[0]["custom_emoji_id"],emoji_id)
        self.assertEqual(value(entities[1]),title)
        self.assertEqual(entities[1]["type"],"bold")
        bold=[value(e) for e in entities if e["type"]=="bold"]
        self.assertIn("ID пользователя:",bold)
        copied=[value(e) for e in entities if e["type"]=="code"]
        self.assertIn(str(uid),copied)
        if transaction:
            self.assertIn(result["id"],copied)
            self.assertIn("Транзакция:",bold)
        else:
            self.assertNotIn("Транзакция:",bold)
        return text,bold,copied

    def test_private_purchase_transfer_and_admin_notices(self):
        funded=self.action(100,"admin.adjust",{"user":101,"delta":500000,"reason":"Проверка 🧪 <>&"})
        txt,bold,_=self.check_private_notice(funded,0,101,"5472030678633684592","Баланс изменен!")
        self.assertIn("Зачислено: 5000 AVI",txt)
        self.assertIn("Причина: Проверка 🧪 <>&",txt)
        self.assertIn("Причина:",bold)
        debit=self.fund(delta=-123)
        txt,_,_=self.check_private_notice(debit,0,101,"5472030678633684592","Баланс изменен!")
        self.assertIn("Снято: 1.23 AVI",txt)
        self.action(100,"admin.product",{"title":"Licensed demo asset","description":"Example","category":"Asset","price":6900,"stock":4,"emoji":"📦","calling_code":"+1"})
        p=self.db.state(100)["products"][0]["id"]
        order=self.action(101,"purchase",{"product":p,"quantity":3,"expected_price":6900})
        txt,bold,_=self.check_private_notice(order,0,101,"5444856076954520455","Покупка оформлена!")
        self.assertIn("Товар: +1 х3",txt)
        self.assertIn("Списано с баланса: 207 AVI",txt)
        self.assertIn("Товар:",bold)
        transfer=self.action(101,"transfer",{"card":card(3),"amount":120001})
        txt,_,copied=self.check_private_notice(transfer,0,101,"5472250091332993630","Перевод доставлен!")
        self.assertIn("Сумма: 1200.01 AVI",txt)
        self.assertIn("Комиссия: 24 AVI",txt)
        self.assertIn("102",copied)
        txt,_,copied=self.check_private_notice(transfer,1,102,"5472250091332993630","Пополнение получено!")
        self.assertIn("Отправитель: 101",txt)
        self.assertIn("101",copied)
        self.assertNotIn("Комиссия",txt)
        for status,eid,title in [(True,"5240241223632954241","Вы заблокированы"),(False,"5339112148175959615","Вы были разблокированы")]:
            result=self.action(100,"admin.block",{"user":101,"blocked":status})
            self.check_private_notice(result,0,101,eid,title,transaction=False)

    def test_private_deposit_notices_are_explicitly_test_only(self):
        db=Database(Path(self.temp.name)/"notice-test.sqlite",100,test_payments=True)
        db.register({"id":101,"first_name":"Test"})
        def act(uid,verb,data):
            self.counter+=1
            return db.action(uid,verb,data,f"notice_deposit_{self.counter:08d}")
        act(100,"admin.promo_create",{"code":"BONUS","pct":1000,"limit":1})
        act(101,"promo.select",{"code":"BONUS"})
        request=act(101,"deposit.create",{"method":"KZT","source":80000})
        txt,bold,_=self.check_private_notice(request,0,101,"5386367538735104399","Заявка на пополнение отправлена")
        self.assertIn("Сумма: 800 ₸",txt)
        self.assertIn("Сумма к зачислению: 110 AVI",txt)
        self.assertIn("Тестовый режим. Реального платежа не было.",txt)
        self.assertIn("Сумма к зачислению:",bold)
        approved=act(100,"admin.deposit",{"id":request["id"],"decision":"approve"})
        txt,_,_=self.check_private_notice(approved,0,101,"5314682799398090174","Пополнение подтверждено!")
        self.assertIn("Зачислено: 110 AVI",txt)
        self.assertIn("Реального платежа не было",txt)
        request=act(101,"deposit.create",{"method":"STARS","source":10000})
        rejected=act(100,"admin.deposit",{"id":request["id"],"decision":"reject"})
        txt,_,_=self.check_private_notice(rejected,0,101,"5386367538735104399","Пополнение отменено")
        self.assertIn("Реального платежа не было",txt)
        request=act(101,"deposit.create",{"method":"RUB","source":5000})
        blocked=act(100,"admin.deposit",{"id":request["id"],"decision":"block"})
        self.check_private_notice(blocked,0,101,"5386367538735104399","Пополнение отменено")
        self.check_private_notice(blocked,1,101,"5240241223632954241","Вы заблокированы",transaction=False)
        with db.connection() as c:
            self.assertEqual(db._user(c,101)["balance"],11000)
            self.assertEqual(db._user(c,101)["blocked"],1)

    def test_telegram_private_entities_and_safe_fallback(self):
        from unittest.mock import patch
        from telegram_api import Telegram, TelegramBadRequest, TelegramError
        import notifications
        payload=notifications.adjustment(101,"AVI_ADMIN_0000001",123,"🧪 <>&")
        bot=Telegram("TEST_TOKEN")
        with patch.object(bot,"call",side_effect=[TelegramBadRequest("rejected"),{}]) as call:
            bot.send(101,payload)
            first,second=[c.kwargs for c in call.call_args_list]
            self.assertEqual(first["entities"],payload["entities"])
            self.assertEqual(second["text"],first["text"])
            self.assertEqual(second["entities"],[e for e in first["entities"] if e["type"]!="custom_emoji"])
            self.assertEqual(first["chat_id"],101)
        with patch.object(bot,"call",side_effect=TelegramError("network")) as call:
            with self.assertRaises(TelegramError):bot.send(101,payload)
            call.assert_called_once()
        with patch.object(bot,"call",return_value={}) as call:
            bot.send(-1005823781460,"Plain log")
            self.assertEqual(call.call_args.kwargs,{"chat_id":-1005823781460,"text":"Plain log","link_preview_options":{"is_disabled":True}})

    def test_http_signed_session_and_api_permissions(self):
        bot=FakeBot()
        server=build_server(self.settings,self.db,bot)
        t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
        root=f"http://127.0.0.1:{server.server_port}"
        def post(path,uid,body,token=None):
            data=sign({"auth_date":str(int(time.time())),"user":json.dumps({"id":uid,"first_name":"HTTP User"})},token or self.settings.token)
            req=Request(root+path,data=json.dumps({"initData":data,**body}).encode(),headers={"Content-Type":"application/json"})
            with urlopen(req,timeout=5) as r:return json.load(r)
        try:
            with urlopen(root+"/") as r:self.assertIn(b"avilo",r.read())
            with urlopen(root+"/app.js") as r:self.assertIn(b"initialize",r.read())
            with urlopen(root+"/health") as r:self.assertEqual(json.load(r)["payments"],False)
            self.assertTrue(post("/api/session",100,{})["admin"])
            self.assertFalse(post("/api/session",101,{})["admin"])
            with self.assertRaises(HTTPError) as e:post("/api/session",100,{},token="wrong")
            self.assertEqual(e.exception.code,401)
            with self.assertRaises(HTTPError) as e:post("/api/action",101,{"action":"admin.adjust","data":{"user":101,"delta":1000,"reason":"forged"},"key":"forged_request_123456"})
            self.assertEqual(e.exception.code,403)
            res=post("/api/action",100,{"action":"admin.adjust","data":{"user":101,"delta":1000,"reason":"Free points"},"key":"valid_request_123456"})
            self.assertTrue(res["id"].startswith("AVI_ADMIN_"))
            self.assertEqual(len(bot.sent),1)
            self.assertEqual(bot.sent[0][0],101)
            self.assertEqual(bot.sent[0][1]["entities"][0]["custom_emoji_id"],"5472030678633684592")
            self.assertNotIn("notify",res)
            again=post("/api/action",100,{"action":"admin.adjust","data":{"user":101,"delta":1000,"reason":"Free points"},"key":"valid_request_123456"})
            self.assertTrue(again["duplicate"])
            self.assertEqual(len(bot.sent),1)
            self.assertEqual(post("/api/state",101,{})["user"]["balance"],1000)
        finally:server.shutdown();server.server_close();t.join()


if __name__=="__main__":
    unittest.main()
