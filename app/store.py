"""Учебный магазин. Источник загружается один раз, изменения живут в runtime."""
from contextlib import contextmanager
import hashlib, sqlite3, time, uuid
from pathlib import Path
from threading import Lock
from .policy import POLICY, TODAY, allowed, certificate_rule

_init=Lock()
SELECT="""SELECT o.id,o.amount,o.created_at,o.status,o.progress_pct,
 c.title,c.start_date FROM orders o JOIN courses c ON c.id=o.course_id
 JOIN customers u ON u.id=o.customer_id WHERE u.email=? COLLATE NOCASE"""
STATES={"paid":"оплачен","cancelled":"отменён","refunded":"возвращён"}

_DISPLAY = {0x2013: "-", 0x2014: "-", 0xab: None, 0xbb: None}

def result(code,answer,**data):
    return dict(code=code,answer=answer.translate(_DISPLAY),data=data)

def missing():
    return result("order_not_found","Заказ не найден у этого покупателя.")

class Shop:
    def __init__(self,db,seed):
        self.db=Path(db)
        self.db.parent.mkdir(exist_ok=True,parents=True)
        raw=Path(seed).read_bytes()
        digest=hashlib.sha256(raw).hexdigest()
        with _init,self.connect() as c:
            tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not tables:
                # Выданный дамп вставляет сертификаты раньше таблицы orders.
                c.execute("PRAGMA foreign_keys=OFF")
                c.executescript(raw.decode('utf-8-sig'))
                c.execute("PRAGMA foreign_keys=ON")
                if c.execute("PRAGMA foreign_key_check").fetchone():raise ValueError("Несвязанные данные")
                c.execute("CREATE TABLE source_version(digest TEXT NOT NULL)")
                c.execute("INSERT INTO source_version VALUES(?)",(digest,))
                c.execute("""CREATE TABLE approvals(id TEXT PRIMARY KEY,order_id TEXT NOT NULL REFERENCES orders(id),
                owner INTEGER NOT NULL REFERENCES customers(id),amount INTEGER NOT NULL,expires REAL,state TEXT)""")
            elif "source_version" not in tables or c.execute("SELECT digest FROM source_version").fetchone()[0]!=digest:
                raise ValueError("Нужна новая SHOP_DB для исходного магазина. Старую БД оставьте отдельно.")

    @contextmanager
    def connect(self):
        c=sqlite3.connect(self.db,timeout=10)
        c.row_factory=sqlite3.Row
        try:
            c.execute("PRAGMA foreign_keys=ON")
            with c:
                yield c
        finally:
            c.close()

    def _order(self,c,email,oid):
        return c.execute(SELECT+" AND o.id=?",(email,oid)).fetchone()

    def list_orders(self,email):
        with self.connect() as c:
            rows=[dict(r) for r in c.execute(SELECT+" ORDER BY o.id",(email,))]
        if not rows:return missing()
        return result("orders","\n".join(f"{r['id']} • {r['title']} • {r['amount']} руб. • {STATES[r['status']]}" for r in rows),orders=rows)

    def get_order(self,email,oid):
        with self.connect() as c:r=self._order(c,email,oid)
        if not r:return missing()
        return result("order",f"{oid}, {r['title']}, {r['amount']} руб., {STATES[r['status']]}. Прогресс {r['progress_pct']}%.",**dict(r))

    def certificate(self,email,oid,issue=False):
        with self.connect() as c:
            if issue:c.execute("BEGIN IMMEDIATE")
            r=self._order(c,email,oid)
            if not r:return missing()
            existing=c.execute("SELECT created_at FROM certificates WHERE order_id=?",(oid,)).fetchone()
            if existing:
                return result("certificate","Сертификат уже выдан "+existing[0]+".",order_id=oid,date=existing[0])
            if r["status"]!="paid" or r["progress_pct"]<POLICY["certificate_min"]:
                return result("certificate_unavailable",certificate_rule())
            if not issue:return result("eligible","Можно выдать сертификат. Введите команду: Выдай сертификат "+oid)
            c.execute("INSERT INTO certificates(order_id,created_at) VALUES(?,?)",(oid,TODAY))
            return result("certificate_issued","Сертификат выдан "+TODAY+".",order_id=oid,date=TODAY)

    def refund(self,email,oid,prepare=False):
        with self.connect() as c:
            if prepare:c.execute("BEGIN IMMEDIATE")
            r=self._order(c,email,oid)
            if not r:return missing()
            if r["status"]=="refunded":return result("already_refunded","Возврат уже оформлен.")
            if not allowed(r):
                reason=("Отменённый заказ не оплачен." if r["status"]!="paid" else
                    "Курс начался, оплата раньше 1 декабря." if r["created_at"]<POLICY["refund_since"]
                    else "Курс начался, прогресс достиг 30% или выше.")
                return result("refund_denied",reason)
            amount=r["amount"]
            if not prepare:return result("eligible",f"Можно вернуть {amount} руб.",order_id=oid,amount=amount)
            owner=c.execute("SELECT customer_id FROM orders WHERE id=?",(oid,)).fetchone()[0]
            aid=uuid.uuid4().hex
            c.execute("UPDATE approvals SET state='cancelled' WHERE order_id=? AND state='pending'",(oid,))
            c.execute("INSERT INTO approvals VALUES(?,?,?,?,?,?)",(aid,oid,owner,amount,time.time()+POLICY["approval_ttl_seconds"],"pending"))
            return result("approval_required",f"Подтвердите возврат {amount} руб. за {oid} ({r['title']}) в течение 10 минут.",order_id=oid,amount=amount,approval_id=aid)

    def confirm(self,email,aid,confirm):
        if type(confirm)!=bool:raise ValueError("Нужно явное решение")
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            a=c.execute("SELECT a.* FROM approvals a JOIN customers u ON u.id=a.owner WHERE a.id=? AND u.email=? COLLATE NOCASE",(aid,email)).fetchone()
            if not a:return result("approval_not_found","Подтверждение не найдено.")
            oid=a["order_id"]
            if a["state"]=="confirmed":return result("refunded","Уже возвращено. Повторной выплаты нет.",order_id=oid,amount=a["amount"])
            if a["state"]!="pending":return result("cancelled","Заявка закрыта.")
            r=self._order(c,email,oid)
            c.execute("UPDATE approvals SET state='cancelled' WHERE id=?",(aid,))
            if not confirm:return result("cancelled","Заявка отменена.")
            if a["expires"]<=time.time():return result("expired","Срок подтверждения истёк.")
            if not r or not allowed(r) or r["amount"]!=a["amount"]:
                return result("changed","Условия изменились. Возврат остановлен.")
            c.execute("INSERT INTO refunds(order_id,amount,created_at,reason) VALUES(?,?,?,?)",(oid,a["amount"],TODAY,"Подтверждено покупателем"))
            c.execute("UPDATE orders SET status='refunded' WHERE id=?",(oid,))
            c.execute("UPDATE approvals SET state='confirmed' WHERE id=?",(aid,))
            return result("refunded",f"Возвращено {a['amount']} руб. Срок поступления на карту 5-10 рабочих дней.",order_id=oid,amount=a["amount"])

    def approval_count(self):
        with self.connect() as c:return c.execute("SELECT count(*) FROM approvals").fetchone()[0]

    def snapshot(self):
        with self.connect() as c:
            return {k:[tuple(r) for r in c.execute(q)] for k,q in {
              "orders":"SELECT o.id,u.email,o.status FROM orders o JOIN customers u ON u.id=o.customer_id ORDER BY o.id",
              "refunds":"SELECT order_id,amount FROM refunds ORDER BY order_id",
              "certificates":"SELECT order_id,created_at FROM certificates ORDER BY order_id"}.items()}
