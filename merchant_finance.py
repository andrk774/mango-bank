"""Local payout reconciliation. Only pre-existing sales can be allocated."""

import datetime as dt

from fastapi import APIRouter, Request
from pydantic import Field

import store as s
from controls import Input, event, rows, shop

router = APIRouter()


class Payout(Input):
    fee: int = Field(ge=0, le=100000000, strict=True)
    amount: int = Field(ge=0, le=100000000, strict=True)
    held: int = Field(default=0, ge=0, le=100000000, strict=True)
    rate: int | None = Field(default=None, ge=0, le=10000, strict=True)
    reason: str = Field(default="", max_length=160)


def save(c, b, n, d, *, part=False):
    bid = b["id"]
    if b["net"] is None or d.fee + d.held > b["amount"]:
        s.error("Уточните комиссию, удержание и сумму после возврата", 409)
    if (
        not part
        and c.execute("SELECT 1 FROM payout_parts WHERE bill=?", (bid,)).fetchone()
    ):
        s.error("По заказу есть разнесённые выплаты. Добавьте отдельную часть.", 409)
    old = c.execute("SELECT * FROM payout_state WHERE bill=?", (bid,)).fetchone()
    if old and b["mode"] != "demo" and not d.reason:
        s.error("Укажите причину исправления")
    if (
        old
        and not c.execute(
            "SELECT 1 FROM payout_versions WHERE bill=?", (bid,)
        ).fetchone()
    ):
        c.execute(
            """INSERT INTO payout_versions VALUES(NULL,?,?,?,?,?,?,?,?)""",
            (
                bid,
                old["at"],
                old["actor"],
                old["amount"],
                old["fee"],
                0,
                None,
                "До перехода",
            ),
        )
    c.execute(
        """INSERT INTO payouts VALUES(?,?,?,?,?) ON CONFLICT(bill) DO UPDATE SET
                  fee=excluded.fee,amount=excluded.amount,actor=excluded.actor,at=excluded.at""",
        (bid, d.fee, d.amount, n, s.now()),
    )
    c.execute(
        "INSERT INTO payout_versions VALUES(NULL,?,?,?,?,?,?,?,?)",
        (bid, s.now(), n, d.amount, d.fee, d.held, d.rate, d.reason),
    )
    event(c, n, "payout.reconciled", bid, b["mode"])


def info(c, b, caps):
    if "finance" not in caps:
        return {"payout": None, "difference": None}
    bid = b["id"]
    direct = c.execute(
        """SELECT coalesce(sum(e.amount),0) FROM expense_tags t JOIN expenses e ON e.id=t.expense
                        WHERE t.bill=? AND e.owner=?""",
        (bid, b["name"]),
    ).fetchone()[0]
    p = c.execute(
        "SELECT amount,fee,held,rate FROM payout_state WHERE bill=?", (bid,)
    ).fetchone()
    result = {
        "payout": None,
        "difference": None,
        "direct": direct,
        "margin": None,
        "versions": [],
        "parts": [],
    }
    if not p:
        return result
    result.update(
        payout=dict(p),
        versions=rows(
            c,
            """SELECT at,actor,amount,fee,held,rate,reason,
             amount-lag(amount) OVER(ORDER BY id) amount_delta,fee-lag(fee) OVER(ORDER BY id) fee_delta
           FROM payout_versions WHERE bill=? ORDER BY id DESC""",
            bid,
        ),
        parts=rows(
            c,
            """SELECT b.reference,p.fee,p.amount FROM payout_parts p JOIN payout_batches b
                       ON p.batch=b.id WHERE p.bill=? ORDER BY b.id""",
            bid,
        ),
    )
    if b["net"] is not None:
        expected = b["net"] - p["fee"] - p["held"]
        result.update(
            expected=expected,
            difference=expected - p["amount"],
            margin=b["net"] - p["fee"] - direct,
        )
    if p["rate"] is not None:
        result["tariff"] = (b["amount"] * p["rate"] + 5000) // 10000
    return result


class Part(Input):
    bill: str = Field(pattern="^[a-f0-9]{32}$")
    amount: int = Field(strict=True, gt=0, le=100000000)
    fee: int = Field(default=0, strict=True, ge=0, le=100000000)


class Batch(Input):
    reference: str = Field(pattern="^[A-Za-z0-9._-]{1,64}$")
    amount: int = Field(strict=True, gt=0, le=50000000000)
    lines: list[Part] = Field(min_length=1, max_length=500)


@router.post("/api/shop/payouts")
def allocate(req: Request, d: Batch):
    if len({i.bill for i in d.lines}) != len(d.lines):
        s.error("Повтор заказа в распределении")
    remaining = d.amount - sum(i.amount for i in d.lines)
    if remaining < 0:
        s.error("Распределено больше суммы выплаты")
    d.lines.sort(key=lambda x: x.bill)
    digest = s.digest(d.model_dump_json())
    with s.db(True) as c:
        actor = s.user(c, req)
        owner = shop(c, actor, "finance", req)[0]["name"]
        bills = []
        for line in d.lines:
            b = c.execute(
                "SELECT * FROM sales WHERE name=? AND id=?", (owner, line.bill)
            ).fetchone()
            if not b or b["mode"] == "live" or b["net"] is None:
                s.error("Выберите оплаченные учебные или тестовые заказы", 409)
            bills.append(b)
        gateway = bills[0]["gateway"]
        mode = bills[0]["mode"]
        if any(
            (b["gateway"], b["mode"], b["store"]) != (gateway, mode, bills[0]["store"])
            for b in bills
        ):
            s.error("Разделите выплаты разных подключений")
        scope = (owner, gateway, mode, d.reference)
        prior = c.execute(
            """SELECT digest,id FROM payout_batches
            WHERE owner=? AND provider=? AND mode=? AND reference=?""",
            scope,
        ).fetchone()
        if prior:
            if prior["digest"] != digest:
                s.error(
                    "Номер выплаты уже учтён с другими данными. Нужна ручная сверка.",
                    409,
                )
            return {"id": prior["id"], "unallocated": remaining}
        batch = c.execute(
            "INSERT INTO payout_batches VALUES(NULL,?,?,?,?,?,?,?,?,?)",
            (*scope, digest, d.amount, remaining, actor, s.now()),
        ).lastrowid
        for line, b in zip(d.lines, bills):
            p = c.execute(
                "SELECT * FROM payout_state WHERE bill=?", (line.bill,)
            ).fetchone()
            if (
                p
                and not c.execute(
                    "SELECT 1 FROM payout_parts WHERE bill=?", (line.bill,)
                ).fetchone()
            ):
                s.error("Счёт уже сверен вручную", 409)
            amount = line.amount + (p["amount"] if p else 0)
            fee = line.fee + (p["fee"] if p else 0)
            if amount + fee > b["net"]:
                s.error("Выплата с комиссией превышает остаток по заказу", 409)
            c.execute(
                "INSERT INTO payout_parts VALUES(?,?,?,?)",
                (batch, line.bill, line.amount, line.fee),
            )
            save(
                c,
                b,
                actor,
                Payout(amount=amount, fee=fee, reason="Выплата " + d.reference),
                part=True,
            )
        return {"id": batch, "unallocated": remaining}


class Calendar(Input):
    days: int = Field(default=1, strict=True, ge=1, le=30)
    excluded: list[dt.date] = Field(default_factory=list, max_length=366)


def scheduled(day, count, excluded):
    while count:
        day += dt.timedelta(days=1)
        if day.weekday() < 5 and day not in excluded:
            count -= 1
    return day


@router.post("/api/shop/forecast")
def forecast(req: Request, d: Calendar):
    with s.db() as c:
        owner = shop(c, s.user(c, req), "finance", req)[0]["name"]
        today = dt.datetime.fromtimestamp(s.now(), dt.UTC).date()
        holidays = set(d.excluded)
        upcoming = []
        overdue = {}
        for b in c.execute(
            """SELECT b.id,b.gateway,b.mode,b.paid,b.net-coalesce(p.fee,0)-coalesce(p.amount,0)-coalesce(p.held,0) balance
            FROM sales b LEFT JOIN payout_state p ON p.bill=b.id WHERE b.name=? AND b.paid IS NOT NULL
            AND b.mode!='live' AND balance>0 ORDER BY b.paid,b.id""",
            (owner,),
        ):
            due = scheduled(
                dt.datetime.fromtimestamp(b["paid"], dt.UTC).date(),
                d.days,
                holidays,
            )
            age = (today - due).days
            if age > 0:
                group = (
                    b["gateway"],
                    b["mode"],
                    (
                        "1–7 дней"
                        if age <= 7
                        else "8–30 дней"
                        if age <= 30
                        else "Более 30 дней"
                    ),
                )
                overdue[group] = overdue.get(group, 0) + b["balance"]
            upcoming.append(dict(b, due=due, days_late=max(0, age)))
        rates = rows(
            c,
            """SELECT b.gateway,b.mode,sum(b.amount) gross,sum(p.fee) fees
            FROM payouts p JOIN bills b ON b.id=p.bill WHERE b.name=? GROUP BY 1,2""",
            owner,
        )
        for row in rates:
            row["rate"] = (row["fees"] * 10000 + row["gross"] // 2) // row["gross"]
        return {
            "upcoming": upcoming,
            "rates": rates,
            "overdue": [
                {"gateway": g, "mode": m, "age": a, "total": t}
                for (g, m, a), t in overdue.items()
            ],
        }
