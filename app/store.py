"""Учебный магазин. Источник загружается один раз, изменения живут в runtime."""

from contextlib import contextmanager
import hashlib
import sqlite3
import time
import uuid
from pathlib import Path
from threading import Lock
from .policy import POLICY, TODAY, allowed, certificate_rule

_init = Lock()
SELECT = """SELECT o.id,o.amount,o.created_at,o.status,o.progress_pct,
 c.title,c.start_date FROM orders o JOIN courses c ON c.id=o.course_id
 JOIN customers u ON u.id=o.customer_id WHERE u.email=? COLLATE NOCASE"""
STATES = {"paid": "оплачен", "cancelled": "отменён", "refunded": "возвращён"}

_DISPLAY = {0x2013: "-", 0x2014: "-", 0xAB: None, 0xBB: None}


def result(code, answer, **data):
    return dict(code=code, answer=answer.translate(_DISPLAY), data=data)


def missing():
    return result("order_not_found", "Заказ не найден у этого покупателя.")


class Shop:
    def __init__(self, db, seed):
        self.db = Path(db)
        self.db.parent.mkdir(exist_ok=True, parents=True)
        raw = Path(seed).read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        with _init, self.connect() as connection:
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if not tables:
                # Выданный дамп вставляет сертификаты раньше таблицы orders.
                connection.execute("PRAGMA foreign_keys=OFF")
                connection.executescript(raw.decode("utf-8-sig"))
                connection.execute("PRAGMA foreign_keys=ON")
                if connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("Несвязанные данные")
                connection.execute("CREATE TABLE source_version(digest TEXT NOT NULL)")
                connection.execute("INSERT INTO source_version VALUES(?)", (digest,))
                connection.execute("""CREATE TABLE approvals(id TEXT PRIMARY KEY,order_id TEXT NOT NULL REFERENCES orders(id),
                owner INTEGER NOT NULL REFERENCES customers(id),amount INTEGER NOT NULL,expires REAL,state TEXT)""")
            elif (
                "source_version" not in tables
                or connection.execute("SELECT digest FROM source_version").fetchone()[0] != digest
            ):
                raise ValueError(
                    "Нужна новая SHOP_DB для исходного магазина. Старую БД оставьте отдельно."
                )

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.db, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys=ON")
            with connection:
                yield connection
        finally:
            connection.close()

    def _order(self, connection, email, order_id):
        return connection.execute(SELECT + " AND o.id=?", (email, order_id)).fetchone()

    def list_orders(self, email):
        with self.connect() as connection:
            rows = [dict(row) for row in connection.execute(SELECT + " ORDER BY o.id", (email,))]
        if not rows:
            return missing()
        return result(
            "orders",
            "\n".join(
                f"{row['id']} • {row['title']} • {row['amount']} руб. • {STATES[row['status']]}"
                for row in rows
            ),
            orders=rows,
        )

    def get_order(self, email, order_id):
        with self.connect() as connection:
            row = self._order(connection, email, order_id)
        if not row:
            return missing()
        return result(
            "order",
            f"{order_id}, {row['title']}, {row['amount']} руб., {STATES[row['status']]}. Прогресс {row['progress_pct']}%.",
            **dict(row),
        )

    def certificate(self, email, order_id, issue=False):
        with self.connect() as connection:
            if issue:
                connection.execute("BEGIN IMMEDIATE")
            row = self._order(connection, email, order_id)
            if not row:
                return missing()
            existing = connection.execute(
                "SELECT created_at FROM certificates WHERE order_id=?", (order_id,)
            ).fetchone()
            if existing:
                return result(
                    "certificate",
                    "Сертификат уже выдан " + existing[0] + ".",
                    order_id=order_id,
                    date=existing[0],
                )
            if row["status"] != "paid" or row["progress_pct"] < POLICY["certificate_min"]:
                return result("certificate_unavailable", certificate_rule())
            if not issue:
                return result(
                    "eligible",
                    "Можно выдать сертификат. Введите команду: Выдай сертификат " + order_id,
                )
            connection.execute(
                "INSERT INTO certificates(order_id,created_at) VALUES(?,?)", (order_id, TODAY)
            )
            return result(
                "certificate_issued",
                "Сертификат выдан " + TODAY + ".",
                order_id=order_id,
                date=TODAY,
            )

    def refund(self, email, order_id, prepare=False):
        with self.connect() as connection:
            if prepare:
                connection.execute("BEGIN IMMEDIATE")
            row = self._order(connection, email, order_id)
            if not row:
                return missing()
            if row["status"] == "refunded":
                return result("already_refunded", "Возврат уже оформлен.")
            if not allowed(row):
                reason = (
                    "Отменённый заказ не оплачен."
                    if row["status"] != "paid"
                    else "Курс начался, оплата раньше 1 декабря."
                    if row["created_at"] < POLICY["refund_since"]
                    else "Курс начался, прогресс достиг 30% или выше."
                )
                return result("refund_denied", reason)
            amount = row["amount"]
            if not prepare:
                return result(
                    "eligible", f"Можно вернуть {amount} руб.", order_id=order_id, amount=amount
                )
            owner = connection.execute(
                "SELECT customer_id FROM orders WHERE id=?", (order_id,)
            ).fetchone()[0]
            approval_id = uuid.uuid4().hex
            connection.execute(
                "UPDATE approvals SET state='cancelled' WHERE order_id=? AND state='pending'",
                (order_id,),
            )
            connection.execute(
                "INSERT INTO approvals VALUES(?,?,?,?,?,?)",
                (
                    approval_id,
                    order_id,
                    owner,
                    amount,
                    time.time() + POLICY["approval_ttl_seconds"],
                    "pending",
                ),
            )
            return result(
                "approval_required",
                f"Подтвердите возврат {amount} руб. за {order_id} ({row['title']}) в течение 10 минут.",
                order_id=order_id,
                amount=amount,
                approval_id=approval_id,
            )

    def confirm(self, email, approval_id, confirm):
        if type(confirm) != bool:
            raise ValueError("Нужно явное решение")
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            approval = connection.execute(
                "SELECT a.* FROM approvals a JOIN customers u ON u.id=a.owner WHERE a.id=? AND u.email=? COLLATE NOCASE",
                (approval_id, email),
            ).fetchone()
            if not approval:
                return result("approval_not_found", "Подтверждение не найдено.")
            order_id = approval["order_id"]
            if approval["state"] == "confirmed":
                return result(
                    "refunded",
                    "Уже возвращено. Повторной выплаты нет.",
                    order_id=order_id,
                    amount=approval["amount"],
                )
            if approval["state"] != "pending":
                return result("cancelled", "Заявка закрыта.")
            row = self._order(connection, email, order_id)
            connection.execute("UPDATE approvals SET state='cancelled' WHERE id=?", (approval_id,))
            if not confirm:
                return result("cancelled", "Заявка отменена.")
            if approval["expires"] <= time.time():
                return result("expired", "Срок подтверждения истёк.")
            if not row or not allowed(row) or row["amount"] != approval["amount"]:
                return result("changed", "Условия изменились. Возврат остановлен.")
            connection.execute(
                "INSERT INTO refunds(order_id,amount,created_at,reason) VALUES(?,?,?,?)",
                (order_id, approval["amount"], TODAY, "Подтверждено покупателем"),
            )
            connection.execute("UPDATE orders SET status='refunded' WHERE id=?", (order_id,))
            connection.execute("UPDATE approvals SET state='confirmed' WHERE id=?", (approval_id,))
            return result(
                "refunded",
                f"Возвращено {approval['amount']} руб. Срок поступления на карту 5-10 рабочих дней.",
                order_id=order_id,
                amount=approval["amount"],
            )

    def approval_count(self):
        with self.connect() as connection:
            return connection.execute("SELECT count(*) FROM approvals").fetchone()[0]

    def snapshot(self):
        with self.connect() as connection:
            return {
                table_name: [tuple(row) for row in connection.execute(query)]
                for table_name, query in {
                    "orders": "SELECT o.id,u.email,o.status FROM orders o JOIN customers u ON u.id=o.customer_id ORDER BY o.id",
                    "refunds": "SELECT order_id,amount FROM refunds ORDER BY order_id",
                    "certificates": "SELECT order_id,created_at FROM certificates ORDER BY order_id",
                }.items()
            }
