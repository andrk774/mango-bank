"""Merchant tasks and partner event delivery. No charging or money movement."""

import datetime as dt
import json

from fastapi import APIRouter, Request, Response
from pydantic import Field

import connectors
import merchant_access
import merchant_finance
import payments
import settlement
import store as s
from controls import Input, event, rows, shop

router = APIRouter()
router.include_router(merchant_access.router)
router.include_router(merchant_finance.router)


@router.get("/health/worker")
def health_worker(response: Response):
    with s.db() as c:
        at = c.execute("SELECT max(at) FROM heartbeat").fetchone()[0]
        age = s.now() - at if at else None
        ok = age is not None and 0 <= age <= 180
        if not ok:
            response.status_code = 503
        return {"status": "ok" if ok else "stale", "age_seconds": age}


class Line(Input):
    sku: str = Field(default="", max_length=40, pattern=r"^[^\x00-\x1f]*$")
    grams: bool = Field(default=False, strict=True)
    discount: int = Field(default=0, strict=True, ge=0, le=100000000)
    title: str = Field(min_length=1, max_length=80, pattern=r"^[^\x00-\x1f]+$")
    quantity: int = Field(strict=True, gt=0, le=10000)
    price: int = Field(strict=True, gt=0, le=100000000)

    def subtotal(self):
        gross = self.price * self.quantity
        if self.grams:
            gross = (gross + 500) // 1000
        if self.discount > gross:
            s.error("Скидка больше стоимости товара")
        return gross - self.discount


class Cart(Input):
    lines: list[Line] = Field(min_length=1, max_length=50)
    discount: int = Field(strict=True, ge=0, le=100000000)
    delivery: int = Field(strict=True, ge=0, le=100000000)

    def validate_total(self, amount):
        subtotal = sum(line.subtotal() for line in self.lines)
        if (
            self.discount > subtotal
            or subtotal - self.discount + self.delivery != amount
        ):
            s.error("Перепроверьте состав, скидку и итог счёта")


def refund_estimates(details):
    # Allocate integer kopecks by largest remainder, preserving the exact total.
    prices = [Line(**x).subtotal() for x in details["lines"]]
    total = sum(prices)
    if not total:
        return prices
    cuts = [divmod(price * details["discount"], total) for price in prices]
    left = details["discount"] - sum(x[0] for x in cuts)
    extra = set(sorted(range(len(prices)), key=lambda i: -cuts[i][1])[:left])
    return [price - cuts[i][0] - int(i in extra) for i, price in enumerate(prices)]


def order_number(c, bid):
    result = c.execute(
        "SELECT external FROM merchant_orders WHERE bill=?", (bid,)
    ).fetchone()
    return result[0] if result else ""


def cart(c, bid):
    row = c.execute("SELECT details FROM itemization WHERE bill=?", (bid,)).fetchone()
    return json.loads(row[0]) if row else None


def sale(c, p, bid):
    row = c.execute(
        "SELECT * FROM sales WHERE id=? AND name=?", (bid, p["name"])
    ).fetchone()
    if not row:
        s.error("Счёт не найден", 404)
    return row


def held(c, p, b):
    if b["status"] != "paid":
        return True
    if b["gateway"] != "demo" and (
        not b["remote"]
        or b["failures"]
        or b["lease"]
        or not b["checked"]
        or not 0 <= s.now() - b["checked"] <= 900
        or payments.enabled(c, p).get(b["gateway"], ())[:2] != (b["mode"], b["store"])
    ):
        return True
    if c.execute(
        """SELECT 1 FROM inbox i LEFT JOIN refund_checks r USING(bill,kind,ref)
           WHERE i.bill=? AND i.kind='refund.succeeded' AND r.checked IS NULL""",
        (b["id"],),
    ).fetchone():
        return True
    return any(
        flag[0] in settlement.CRITICAL
        for flag in c.execute(
            """SELECT rule FROM flags WHERE bill=?
               AND coalesce(decision,'') NOT IN ('dismiss','resolved')""",
            (b["id"],),
        )
    )


def details(c, p, bid, caps):
    b = sale(c, p, bid)
    issuance = c.execute(
        "SELECT number,at FROM fulfillment WHERE bill=?", (bid,)
    ).fetchone()
    packed = c.execute("SELECT ready FROM packing WHERE bill=?", (bid,)).fetchone()
    items = cart(c, bid)
    claim = (
        c.execute("SELECT * FROM shop_disputes WHERE bill=?", (bid,)).fetchone()
        if "check" in caps
        else None
    )
    return dict(
        dispute=dict(claim) if claim else None,
        cart=items,
        estimates=refund_estimates(items) if items else [],
        order=order_number(c, bid),
        hold=held(c, p, b) if "fulfill" in caps else None,
        paid=b["paid"],
        ready=packed[0] if packed else None,
        issued=issuance["at"] if issuance else None,
        assembly=packed[0] - b["paid"] if packed and b["paid"] is not None else None,
        waiting=issuance["at"] - packed[0] if packed and issuance else None,
        refunds=rows(
            c,
            "SELECT at,amount,cumulative FROM refund_changes WHERE bill=? ORDER BY id",
            bid,
        ),
        net=b["net"],
        refund=b["refund"],
        number=issuance[0] if issuance else None,
        **merchant_finance.info(c, b, caps),
    )


@router.get("/api/fulfillment")
def outstanding(req: Request):
    with s.db() as c:
        p, _ = shop(c, s.user(c, req), "fulfill", req)
        return rows(
            c,
            """SELECT s.id,s.title,s.mode,s.paid,s.amount,k.ready,o.external
                  FROM sales s LEFT JOIN fulfillment f ON f.bill=s.id
                  LEFT JOIN packing k ON k.bill=s.id LEFT JOIN merchant_orders o ON o.bill=s.id
                  WHERE s.status='paid' AND s.name=? AND f.number IS NULL
                  ORDER BY s.paid,s.created,s.id""",
            p["name"],
        )


class Pack(Input):
    quantities: list[int] = Field(max_length=50, strict=True)


@router.post("/api/bills/{bid}/ready")
def ready(req: Request, bid: str, d: Pack):
    with s.db(True) as c:
        actor = s.user(c, req)
        p, _ = shop(c, actor, "fulfill", req)
        b = sale(c, p, bid)
        if (
            b["status"] != "paid"
            or c.execute("SELECT 1 FROM fulfillment WHERE bill=?", (bid,)).fetchone()
        ):
            s.error("Заказ недоступен для сборки", 409)
        lines = (cart(c, bid) or {}).get("lines", [])
        if len(lines) != len(d.quantities) or any(q < 0 for q in d.quantities):
            s.error("Сверьте количество позиций")
        missing = [line["quantity"] - q for line, q in zip(lines, d.quantities)]
        if any(missing):
            return {"ready": False, "missing": missing}
        if c.execute(
            "INSERT OR IGNORE INTO packing VALUES(?,?,?)", (bid, actor, s.now())
        ).rowcount:
            event(c, actor, "order.ready", bid, b["mode"])
        return {"ready": True}


class Handover(Input):
    suffix: str = Field(default="", max_length=4)


@router.post("/api/bills/{bid}/fulfill")
def fulfill(req: Request, bid: str, d: Handover):
    with s.db(True) as c:
        n = s.user(c, req)
        p, _ = shop(c, n, "fulfill", req)
        b = sale(c, p, bid)
        if (
            d.suffix or b["mode"] != "demo" or n != p["name"]
        ) and d.suffix.lower() != bid[-4:]:
            s.error("Последние четыре символа номера не совпадают", 409)
        prior = c.execute(
            "SELECT number FROM fulfillment WHERE bill=?", (bid,)
        ).fetchone()
        if prior:
            return {"number": prior[0]}
        if held(c, p, b):
            s.error("Выдача приостановлена. Обратитесь к проверяющему магазина.", 409)
        number = c.execute(
            "INSERT INTO fulfillment(bill,actor,at) VALUES(?,?,?)", (bid, n, s.now())
        ).lastrowid
        event(c, n, "order.fulfilled", bid, b["mode"])
        return {"number": number}


@router.post("/api/bills/{bid}/payout")
def payout(req: Request, bid: str, d: merchant_finance.Payout):
    with s.db(True) as c:
        n = s.user(c, req)
        p, caps = shop(c, n, "finance", req)
        b = sale(c, p, bid)
        merchant_finance.save(c, b, n, d)
        return details(c, p, bid, caps)


@router.get("/api/attention")
def attention(req: Request):
    with s.db() as c:
        n = s.user(c, req)
        p, caps = shop(c, n, req=req)
        tickets = rows(
            c,
            """SELECT id,topic,due,coalesce(assignee,client) responsible FROM tickets
         WHERE closed IS NULL AND topic='payment' AND (client=? OR (assignee=? AND EXISTS
         (SELECT 1 FROM grants WHERE name=? AND role='agent' AND scope='payment'))) ORDER BY due""",
            n,
            n,
            n,
        )
        issues = []
        if "check" in caps:
            issues = rows(
                c,
                """SELECT b.id,b.name responsible,b.created,b.status,b.due,
                CASE WHEN b.status='partial_refund' THEN 'Нет суммы возврата'
                     WHEN b.failures>0 THEN 'Не пройдена сверка'
                     WHEN b.remote IS NULL THEN 'Нет номера у провайдера'
                     ELSE 'Провайдер не подтвердил итог' END reason
                FROM sales b WHERE name=? AND ((status='partial_refund' AND net IS NULL)
                  OR (gateway!='demo' AND status IN ('pending','unknown') AND created<=?)) ORDER BY created""",
                p["name"],
                s.now() - 900,
            )
            issues += rows(
                c,
                """SELECT d.bill id,d.actor responsible,d.created,
                  unixepoch(min(d.internal,coalesce(d.partner,d.internal))) due,
                  CASE WHEN d.partner<d.internal THEN 'Ответить партнёру'
                  ELSE 'Разобрать заявку на возврат' END reason
                  FROM shop_disputes d JOIN bills b ON b.id=d.bill
                  WHERE b.name=? AND d.closed IS NULL ORDER BY due""",
                p["name"],
            )
            issues += rows(
                c,
                """SELECT d.bill id,p.owner responsible,d.created,d.due,
               'Нет подтверждения от '||p.partner||' · попыток '||d.tries reason
               FROM delivery d JOIN partners p ON d.bill=p.bill
               WHERE p.owner=? AND d.acked IS NULL AND (d.tries>1 OR d.due<=? AND d.tries>0 OR d.created<=?)""",
                p["name"],
                s.now(),
                s.now() - 900,
            )
        if "finance" in caps:
            issues += rows(
                c,
                """SELECT s.id,s.name responsible,p.at created,NULL due,'Расхождение выплаты' reason
             FROM sales s JOIN payout_state p ON p.bill=s.id WHERE s.name=? AND s.net!=p.fee+p.amount+p.held""",
                p["name"],
            )
        return {"tickets": tickets, "issues": issues}


@router.post("/api/partner/events/claim")
def claim(req: Request):
    with s.db(True) as c:
        scope = connectors.partner(c, req)
        row = c.execute(
            """SELECT d.id,d.bill,d.status,d.created,p.external,b.amount,b.mode FROM delivery d
          JOIN partners p ON p.bill=d.bill JOIN bills b ON b.id=p.bill
          WHERE p.owner=? AND p.partner=? AND d.acked IS NULL AND d.due<=?
          AND NOT EXISTS(SELECT 1 FROM delivery prev WHERE prev.bill=d.bill AND prev.acked IS NULL AND prev.rowid<d.rowid)
          ORDER BY d.due,d.rowid LIMIT 1""",
            (*scope, s.now()),
        ).fetchone()
        if not row:
            return {"event": None}
        c.execute(
            "UPDATE delivery SET tries=tries+1,due=? WHERE id=?",
            (s.now() + 60, row["id"]),
        )
        return {"event": dict(row)}


@router.post("/api/partner/events/{eid}/ack")
def ack(req: Request, eid: str):
    with s.db(True) as c:
        scope = connectors.partner(c, req)
        if not c.execute(
            """UPDATE delivery SET acked=coalesce(acked,?) WHERE id=? AND tries>0
          AND bill IN (SELECT bill FROM partners WHERE owner=? AND partner=?)""",
            (s.now(), eid, *scope),
        ).rowcount:
            s.error("Нет полученного события", 404)
        return {"ok": True}


class Unfinished(Input):
    sku: str = Field(max_length=40)
    title: str = Field(max_length=80)
    quantity: str = Field(max_length=10)
    price: str = Field(max_length=14)
    discount: str = Field(max_length=14)
    grams: bool = Field(strict=True)


class Draft(Input):
    title: str = Field(max_length=80)
    order: str = Field(max_length=64)
    discount: str = Field(max_length=14)
    delivery: str = Field(max_length=14)
    lines: list[Unfinished] = Field(max_length=50)


@router.post("/api/shop/draft")
def save_draft(req: Request, d: Draft):
    with s.db(True) as c:
        n = s.user(c, req)
        owner = shop(c, n, "issue", req)[0]["name"]
        c.execute(
            "INSERT OR REPLACE INTO shop_drafts VALUES(?,?,?)",
            (owner, n, d.model_dump_json()),
        )
        return {"ok": True}


@router.get("/api/shop/draft")
def draft(req: Request):
    with s.db() as c:
        n = s.user(c, req)
        owner = shop(c, n, "issue", req)[0]["name"]
        row = c.execute(
            "SELECT draft FROM shop_drafts WHERE owner=? AND actor=?", (owner, n)
        ).fetchone()
        if not row:
            s.error("Нет черновика этого магазина", 404)
        return json.loads(row[0])


class Product(Input):
    sku: str = Field(min_length=1, max_length=40, pattern=r"^[^\x00-\x1f]+$")
    title: str = Field(min_length=1, max_length=80, pattern=r"^[^\x00-\x1f]+$")
    price: int = Field(gt=0, le=100000000, strict=True)


@router.get("/api/shop/products")
def products(req: Request):
    with s.db() as c:
        owner = shop(c, s.user(c, req), "issue", req)[0]["name"]
        return rows(
            c,
            "SELECT sku,title,price FROM shop_products WHERE owner=? ORDER BY sku",
            owner,
        )


@router.post("/api/shop/products")
def add_product(req: Request, d: Product):
    with s.db(True) as c:
        owner = merchant_access.owner(c, req)
        c.execute(
            "INSERT OR REPLACE INTO shop_products VALUES(?,?,?,?)",
            (owner, d.sku, d.title, d.price),
        )
        event(c, owner, "product.save", owner)
        return {"ok": True}


class Dispute(Input):
    amount: int = Field(strict=True, gt=0, le=100000000)
    internal: dt.date
    partner: dt.date | None = None


@router.post("/api/bills/{bid}/dispute")
def dispute(req: Request, bid: str, d: Dispute):
    with s.db(True) as c:
        n = s.user(c, req)
        p, _ = shop(c, n, "check", req)
        b = sale(c, p, bid)
        if (
            b["mode"] == "live"
            or b["status"] not in ("paid", "partial_refund")
            or d.amount > b["amount"]
        ):
            s.error("Проверьте учебный заказ и запрошенную сумму", 409)
        if not c.execute(
            "INSERT OR IGNORE INTO shop_disputes VALUES(?,?,?,?,?,?,NULL)",
            (
                bid,
                d.amount,
                n,
                s.now(),
                str(d.internal),
                str(d.partner) if d.partner else None,
            ),
        ).rowcount:
            s.error("По этому заказу уже есть заявка", 409)
        event(c, n, "dispute.open", bid, b["mode"])
        return {"ok": True}


@router.post("/api/bills/{bid}/dispute/close")
def close_dispute(req: Request, bid: str):
    with s.db(True) as c:
        n = s.user(c, req)
        p, _ = shop(c, n, "check", req)
        b = sale(c, p, bid)
        if not c.execute(
            "UPDATE shop_disputes SET closed=? WHERE bill=? AND closed IS NULL",
            (s.now(), bid),
        ).rowcount:
            s.error("Нет открытого спора", 409)
        event(c, n, "dispute.close", bid, b["mode"])
        return {"ok": True}
