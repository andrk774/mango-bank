"""Manual merchant records. No endpoints in this module can issue money."""

import calendar
import csv
import datetime as dt
import io
import re
import uuid
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import Field

import store as s
from controls import Input, event, rows, shop
from personal import today

router = APIRouter()


CostType = Literal["purchase", "rent", "marketing", "delivery", "other"]
CostMode = Literal["demo", "test", "live"]


class Expense(Input):
    bill: str = Field(default="", pattern="^(?:[a-f0-9]{32})?$")
    mode: CostMode = "demo"
    category: CostType = "other"
    key: uuid.UUID
    day: dt.date
    amount: int = Field(gt=0, le=1000000000, strict=True)
    title: str = Field(min_length=1, max_length=80)
    original: int = Field(default=0, ge=0)


@router.post("/api/expenses")
def expense(req: Request, d: Expense):
    with s.db(True) as c:
        actor = s.user(c, req)
        owner = shop(c, actor, "finance", req)[0]["name"]
        if d.day > today():
            s.error("Расход ещё не наступил")
        tags = (d.mode, d.bill or None, d.category)
        if d.original:
            source = c.execute(
                """SELECT coalesce(t.mode,'demo'),t.bill,coalesce(t.category,'other')
                   FROM expenses e LEFT JOIN expense_tags t ON t.expense=e.id
                   WHERE e.id=? AND e.owner=?""",
                (d.original, owner),
            ).fetchone()
            if not source:
                s.error("Проверьте исходный расход", 409)
            tags = tuple(source)
            # Clients without a filter inherit the mode of the original expense.
            if "mode" in d.model_fields_set and d.mode != tags[0]:
                s.error("Режим исходного расхода не совпадает с выбранным", 409)
        elif (
            d.bill
            and not c.execute(
                "SELECT 1 FROM bills WHERE id=? AND name=? AND mode=?",
                (d.bill, owner, d.mode),
            ).fetchone()
        ):
            s.error("Проверьте номер заказа и режим", 409)
        values = (
            str(d.day),
            d.title,
            (-d.amount if d.original else d.amount),
            d.original or None,
        )
        old = c.execute(
            "SELECT id,day,title,amount,original FROM expenses WHERE owner=? AND k=?",
            (owner, str(d.key)),
        ).fetchone()
        if old:
            previous = c.execute(
                "SELECT mode,bill,category FROM expense_tags WHERE expense=?", (old[0],)
            ).fetchone()
            if old[1:] != values or tuple(previous or ("demo", None, "other")) != tags:
                s.error("Этот запрос уже использован", 409)
            return {"id": old[0]}
        if d.original:
            row = c.execute(
                """SELECT day,amount+coalesce((SELECT sum(amount) FROM expenses WHERE original=e.id),0) remaining
                         FROM expenses e WHERE id=? AND owner=? AND original IS NULL""",
                (d.original, owner),
            ).fetchone()
            if not row or row["day"] > str(d.day) or row["remaining"] < d.amount:
                s.error("Проверьте исходный расход, дату и остаток возврата", 409)
        eid = c.execute(
            "INSERT INTO expenses(owner,actor,day,title,amount,original,k) VALUES(?,?,?,?,?,?,?)",
            (owner, actor, *values, str(d.key)),
        ).lastrowid
        c.execute("INSERT INTO expense_tags VALUES(?,?,?,?)", (eid, *tags))
        event(c, actor, "expense.refund" if d.original else "expense.add", eid)
        return {"id": eid}


class Budget(Input):
    category: CostType
    mode: CostMode
    month: str = Field(pattern=r"^[0-9]{4}-(?:0[1-9]|1[0-2])$")
    amount: int = Field(strict=True, gt=0, le=1000000000)


@router.post("/api/shop/budget")
def budget(req: Request, d: Budget):
    with s.db(True) as c:
        n = s.user(c, req)
        owner = shop(c, n, "finance", req)[0]["name"]
        c.execute(
            "INSERT OR REPLACE INTO shop_budgets VALUES(?,?,?,?,?)",
            (owner, d.month, d.category, d.mode, d.amount),
        )
        event(c, n, "shop.budget", owner, d.mode)
        return {"ok": True}


class BreakEven(Input):
    margin: int = Field(strict=True, gt=0, le=1000000000)
    fixed: int = Field(strict=True, ge=0, le=1000000000)


@router.post("/api/shop/break-even")
def break_even(req: Request, d: BreakEven):
    with s.db() as c:
        shop(c, s.user(c, req), "finance", req)
        return {"count": (d.fixed + d.margin - 1) // d.margin}


class Rate(Input):
    rate: int = Field(strict=True, ge=0, le=100)


@router.post("/api/reserve")
def reserve(req: Request, d: Rate):
    with s.db(True) as c:
        n = s.user(c, req)
        owner = shop(c, n, "finance", req)[0]["name"]
        c.execute("INSERT OR REPLACE INTO reserve_rate VALUES(?,?)", (owner, d.rate))
        event(c, n, "reserve.set", owner)
    return {"ok": True}


@router.get("/api/business")
def business(req: Request, mode: CostMode | None = None):
    with s.db() as c:
        p, caps = shop(c, s.user(c, req), "read", req)
        owner = p["name"]
        now = today()
        first = now.replace(day=1)
        previous = (first - dt.timedelta(days=1)).replace(day=1)
        days = min(now.day, calendar.monthrange(previous.year, previous.month)[1])
        periods = []
        extra_days = None
        month_expenses = None
        rate = c.execute(
            "SELECT rate FROM reserve_rate WHERE owner=?", (owner,)
        ).fetchone()
        rate = rate[0] if rate else 0
        income = rows(
            c,
            """SELECT mode,gateway,count(*) count,sum(net) total,sum(net IS NULL) unknown FROM sales
           WHERE name=? AND (? IS NULL OR mode=?) AND status IN ('paid','partial_refund') AND paid IS NOT NULL AND date(paid,'unixepoch') BETWEEN ? AND ?
           GROUP BY mode,gateway ORDER BY mode,gateway""",
            owner,
            mode,
            mode,
            str(first),
            str(now),
        )
        for item in income:
            item["reserve"] = (
                (item["total"] * rate + 50) // 100
                if item["total"] is not None
                else None
            )
        if "finance" in caps:

            def expense_period(start, end):
                items = rows(
                    c,
                    """SELECT id,day,title,amount,original,actor,t.mode,t.bill,t.category FROM expenses e
                       LEFT JOIN expense_tags t ON t.expense=e.id
                       WHERE owner=? AND (? IS NULL OR t.mode=?) AND day BETWEEN ? AND ? ORDER BY day DESC,id DESC""",
                    owner,
                    mode,
                    mode,
                    str(start),
                    str(end),
                )
                return {
                    "start": start,
                    "end": end,
                    "items": items,
                    "total": sum(i["amount"] for i in items),
                }

            # Compare like-for-like days without hiding later entries in a longer month.
            periods = [
                expense_period(start, start.replace(day=days))
                for start in (first, previous)
            ]
            month_expenses = periods[0]["total"]
            if now.day > days:
                extra_days = expense_period(first.replace(day=days + 1), now)
                month_expenses += extra_days["total"]
        return {
            "periods": periods,
            "extra_days": extra_days,
            "month_expenses": month_expenses,
            "budgets": (
                rows(
                    c,
                    """SELECT b.*,coalesce((SELECT sum(e.amount) FROM expenses e
              JOIN expense_tags t ON t.expense=e.id WHERE e.owner=b.owner AND t.category=b.category
              AND t.mode=b.mode AND substr(e.day,1,7)=b.month),0) spent
              FROM shop_budgets b WHERE owner=? AND (? IS NULL OR mode=?) ORDER BY month DESC""",
                    owner,
                    mode,
                    mode,
                )
                if "finance" in caps
                else []
            ),
            "rate": rate,
            "income": income,
            "start": first,
            "cutoff": now,
            "refundable": (
                rows(
                    c,
                    """SELECT e.id,e.title,e.day,t.mode,
                              e.amount+coalesce(sum(r.amount),0) available
                       FROM expenses e LEFT JOIN expense_tags t ON t.expense=e.id
                       LEFT JOIN expenses r ON r.original=e.id
                       WHERE e.owner=? AND e.original IS NULL AND (? IS NULL OR t.mode=?)
                       GROUP BY e.id HAVING available>0 ORDER BY e.day DESC,e.id DESC""",
                    owner,
                    mode,
                    mode,
                )
                if "finance" in caps
                else []
            ),
            "reviews": (
                rows(
                    c,
                    """SELECT o.*,coalesce(t.days,90) days,
                       julianday(?)-julianday(coalesce(o.day,date(o.created,'unixepoch')))>=coalesce(t.days,90) stale
                       FROM opinions o LEFT JOIN review_terms t ON t.review=o.id WHERE owner=? ORDER BY id DESC""",
                    str(now),
                    owner,
                )
                if "check" in caps
                else []
            ),
        }


class Review(Input):
    days: int = Field(default=90, strict=True, gt=0, le=3650)
    party: str = Field(min_length=1, max_length=80)
    source: str = Field(max_length=150)
    day: dt.date | None = None
    reason: str = Field(min_length=3, max_length=200)


@router.post("/api/reviews")
def review(req: Request, d: Review):
    with s.db(True) as c:
        n = s.user(c, req)
        owner = shop(c, n, "check", req)[0]["name"]
        if bool(d.source) != bool(d.day) or d.day and d.day > today():
            s.error("Укажите источник вместе с фактической датой данных")
        rid = c.execute(
            "INSERT INTO opinions(owner,party,source,day,reason,actor,created) VALUES(?,?,?,?,?,?,?)",
            (
                owner,
                d.party,
                d.source,
                str(d.day) if d.day else None,
                d.reason,
                n,
                s.now(),
            ),
        ).lastrowid
        c.execute("INSERT INTO review_terms VALUES(?,?)", (rid, d.days))
        event(c, n, "review.add", rid)
        return {"id": rid}


class Removal(Input):
    reason: str = Field(min_length=3, max_length=200)


@router.post("/api/reviews/{rid}/remove")
def remove(req: Request, rid: int, d: Removal):
    with s.db(True) as c:
        n = s.user(c, req)
        owner = shop(c, n, "check", req)[0]["name"]
        if not c.execute(
            "UPDATE opinions SET removed_at=?,removed_by=?,removal=? WHERE id=? AND owner=? AND removed_at IS NULL",
            (s.now(), n, d.reason, rid, owner),
        ).rowcount:
            s.error("Нет активной отметки", 404)
        event(c, n, "review.remove", rid)
    return {"ok": True}


class Payroll(Input):
    previous: str = Field(default="", max_length=30000)
    text: str = Field(max_length=30000)
    expected: int = Field(gt=0, le=50000000000, strict=True)


@router.post("/api/payroll")
def payroll(req: Request, d: Payroll):
    with s.db() as c:
        shop(c, s.user(c, req), "payroll", req)
    current, errors = parse_payroll(d.text)
    total = sum(current.values())
    if total != d.expected:
        errors.append("Контрольная сумма не совпадает")
    result = {"count": len(current), "total": total, "errors": errors}
    if d.previous:
        prior, issues = parse_payroll(d.previous)
        errors.extend(["Предыдущий реестр · " + x for x in issues])
        missing = sorted(prior.keys() - current.keys())
        if missing:
            errors.append("Пропущены коды · " + ", ".join(missing))
        result.update(
            missing=missing,
            added=sorted(current.keys() - prior.keys()),
            changed=sorted(
                k for k in prior.keys() & current.keys() if prior[k] != current[k]
            ),
        )
    return dict(result, ok=not errors)


def parse_payroll(text):
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")), delimiter=";", strict=True)
    ids = {}
    errors = []
    try:
        if next(reader, None) != ["code", "kopecks"]:
            s.error("Заголовок должен быть code;kopecks")
        for line in reader:
            if reader.line_num > 501:
                s.error("До 500 строк")
            if (
                len(line) != 2
                or not re.fullmatch("TEST-[0-9]{3,6}", line[0])
                or not re.fullmatch("[1-9][0-9]{0,7}", line[1])
            ):
                errors.append(
                    f"Строка {reader.line_num}. Нужен код TEST-001 и целое число копеек до 99 999 999"
                )
            elif line[0] in ids:
                errors.append(f"Строка {reader.line_num}. Повтор кода")
            else:
                ids[line[0]] = int(line[1])
    except csv.Error:
        s.error("Проверьте кавычки в CSV")
    return ids, errors
