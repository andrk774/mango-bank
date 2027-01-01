"""Practice cash and payroll journals. Bill reporting never writes payment data."""

import csv
import datetime as dt
import hmac
import io
import json
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from pydantic import Field

import business
import controls as ctl
import payments
import settlement
import store as s

router = APIRouter(prefix="/api/shiftbook")

SCHEMA = """
CREATE TABLE IF NOT EXISTS practice_shifts(
 id INTEGER PRIMARY KEY, owner TEXT NOT NULL REFERENCES profiles,
 opened_by TEXT NOT NULL REFERENCES profiles, opened INTEGER NOT NULL,
 opening INTEGER NOT NULL CHECK(opening>=0), closed INTEGER,
 closed_by TEXT REFERENCES profiles);
CREATE TABLE IF NOT EXISTS practice_transfer(
 previous INTEGER NOT NULL REFERENCES practice_shifts, actor TEXT NOT NULL REFERENCES profiles, counted INTEGER NOT NULL,
 expected INTEGER NOT NULL, next INTEGER REFERENCES practice_shifts, reason TEXT,PRIMARY KEY(previous,actor));
CREATE UNIQUE INDEX IF NOT EXISTS open_practice_shift ON practice_shifts(owner)
 WHERE closed IS NULL;
CREATE INDEX IF NOT EXISTS practice_shift_history ON practice_shifts(owner,id DESC);
CREATE TABLE IF NOT EXISTS practice_cash(
 id INTEGER PRIMARY KEY, shift INTEGER NOT NULL REFERENCES practice_shifts,
 actor TEXT NOT NULL REFERENCES profiles, at INTEGER NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('receipt','expense','correct','count')),
 amount INTEGER NOT NULL CHECK(amount>=0), delta INTEGER NOT NULL,
 entry INTEGER REFERENCES practice_cash, reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS practice_safe(
 entry INTEGER PRIMARY KEY REFERENCES practice_cash, receiver TEXT REFERENCES profiles,
 accepted INTEGER);
CREATE INDEX IF NOT EXISTS practice_events ON practice_cash(shift,id);
CREATE TABLE IF NOT EXISTS practice_registers(
 id INTEGER PRIMARY KEY, owner TEXT NOT NULL REFERENCES profiles,
 author TEXT NOT NULL REFERENCES profiles, created INTEGER NOT NULL,
 revision TEXT NOT NULL, payload TEXT NOT NULL,
 approved_by TEXT REFERENCES profiles, approved INTEGER,
 UNIQUE(owner,revision), CHECK(author<>approved_by),
 CHECK((approved IS NULL)=(approved_by IS NULL)));
CREATE INDEX IF NOT EXISTS practice_register_history ON practice_registers(owner,id DESC);
"""

Reference = Annotated[int, Path(gt=0, le=9223372036854775807)]
Cash = Annotated[int, Field(strict=True, ge=0, le=100000000)]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
CASHIER = {"issue", "fulfill"}


def access(c, req, right="read"):
    actor = s.user(c, req)
    shop, caps = ctl.shop(c, actor, right, req)
    return actor, shop["name"], caps


def cashier(c, req, amount):
    actor, owner, rights = access(c, req)
    if not CASHIER <= rights:
        s.error("Для движения наличных нужны права кассира", 403)
    if c.execute(
        "SELECT 1 FROM shop_limits WHERE owner=? AND name=? AND ceiling<?",
        (owner, actor, amount),
    ).fetchone():
        s.error("Сумма превышает лимит сотрудника", 403)
    return actor, owner


def cash_state(c, owner, sid):
    header = c.execute(
        "SELECT * FROM practice_shifts WHERE owner=? AND id=?", (owner, sid)
    ).fetchone()
    if not header:
        s.error("Смена не найдена", 404)
    events = ctl.rows(c, "SELECT * FROM practice_cash WHERE shift=? ORDER BY id", sid)
    expected, actual, revision = header["opening"], None, 0
    pending = set()
    amounts = {}
    for row in events:
        revision = row["id"]
        expected += row["delta"]
        row["expected"] = expected
        if row["kind"] == "count":
            actual = row["amount"]
            row["difference"] = actual - expected
            if actual == expected:
                pending.clear()
        else:
            target = row["entry"] or revision
            pending.add(target)
            amounts[target] = row["amount"]
            # A corrected journal needs a new physical count before closure.
            actual = None
    transfers = ctl.rows(
        c,
        """SELECT p.entry,p.receiver,p.accepted,e.actor FROM practice_safe p
        JOIN practice_cash e ON p.entry=e.id WHERE e.shift=? ORDER BY p.entry""",
        sid,
    )
    return dict(
        header,
        safe=[
            {**r, "amount": amounts[r["entry"]]}
            for r in transfers
            if amounts[r["entry"]]
        ],
        events=events,
        revision=revision,
        handoff=ctl.rows(
            c,
            "SELECT previous,counted,expected,reason FROM practice_transfer WHERE next=?",
            sid,
        ),
        expected=expected,
        actual=actual,
        difference=actual - expected if actual is not None else None,
        unmatched=sorted(pending),
        amounts=amounts,
    )


@router.get("")
def overview(req: Request):
    with s.db() as c:
        actor, owner, rights = access(c, req)
        active = c.execute(
            "SELECT id FROM practice_shifts WHERE owner=? AND closed IS NULL", (owner,)
        ).fetchone()
        registers = []
        if "payroll" in rights:
            registers = [
                register_data(row)
                for row in c.execute(
                    """SELECT * FROM practice_registers WHERE owner=?
                       ORDER BY approved IS NOT NULL, id DESC""",
                    (owner,),
                )
            ]
        return {
            "owner": owner,
            "actor": actor,
            "can_cash": CASHIER <= rights,
            "can_export": "export" in rights,
            "can_payroll": "payroll" in rights,
            "registry": registers,
            "cash": cash_state(c, owner, active[0]) if active else None,
            "history": ctl.rows(
                c,
                """SELECT id,opened,opened_by,closed,closed_by FROM practice_shifts
                   WHERE owner=? AND closed IS NOT NULL ORDER BY id DESC""",
                owner,
            ),
        }


@router.get("/consult/{bid}")
def consult(req: Request, bid: str):
    with s.db() as c:
        _, owner, _ = access(c, req)
        row = c.execute(
            """SELECT id,title,amount,status,refund,mode,created FROM sales
               WHERE name=? AND id=?""",
            (owner, bid),
        ).fetchone()
        if not row:
            s.error("Счёт не найден", 404)
        return dict(row)


class Opening(ctl.Input):
    opening: Cash
    reason: str = Field(default="", max_length=180)
    previous: int | None = Field(default=None, strict=True, ge=1, le=2**53 - 1)


def handover(c, owner, actor, d):
    last = c.execute(
        "SELECT id FROM practice_shifts WHERE owner=? AND closed IS NOT NULL ORDER BY id DESC LIMIT 1",
        (owner,),
    ).fetchone()
    if not last:
        return None
    expected = cash_state(c, owner, last[0])["expected"]
    c.execute(
        "INSERT OR IGNORE INTO practice_transfer(previous,actor,counted,expected) VALUES(?,?,?,?)",
        (last[0], actor, d.opening, expected),
    )
    counted = c.execute(
        "SELECT counted FROM practice_transfer WHERE previous=? AND actor=?",
        (last[0], actor),
    ).fetchone()[0]
    return {
        "previous": last[0],
        "first": counted,
        "expected": expected,
        "difference": d.opening - expected,
    }


@router.post("/handoff")
def prepare_shift(req: Request, d: Opening):
    with s.db(True) as c:
        actor, owner = cashier(c, req, d.opening)
        if c.execute(
            "SELECT 1 FROM practice_shifts WHERE owner=? AND closed IS NULL", (owner,)
        ).fetchone():
            s.error("Касса уже открыта", 409)
        return handover(c, owner, actor, d)


@router.post("/shifts")
def open_shift(req: Request, d: Opening):
    with s.db(True) as c:
        actor, owner = cashier(c, req, d.opening)
        if c.execute(
            "SELECT 1 FROM practice_shifts WHERE owner=? AND closed IS NULL", (owner,)
        ).fetchone():
            s.error("Сначала закройте текущую смену", 409)
        transfer = handover(c, owner, actor, d)
        if d.previous is not None and (
            not transfer or d.previous != transfer["previous"]
        ):
            s.error("Прошла другая смена. Повторите пересчёт", 409)
        if (
            transfer
            and (transfer["difference"] or transfer["first"] != transfer["expected"])
            and not d.reason.strip()
        ):
            s.error("Объясните расхождение с предыдущей сменой", 409)
        sid = c.execute(
            """INSERT INTO practice_shifts(owner,opened_by,opened,opening)
               VALUES(?,?,?,?)""",
            (owner, actor, s.now(), d.opening),
        ).lastrowid
        if transfer:
            c.execute(
                "UPDATE practice_transfer SET next=?,reason=? WHERE previous=? AND actor=?",
                (
                    sid,
                    s.clean(d.reason, 180) if d.reason.strip() else "",
                    transfer["previous"],
                    actor,
                ),
            )
        ctl.event(c, actor, "practice.open", sid, "demo")
        return cash_state(c, owner, sid)


@router.get("/shifts/{sid}")
def shift(req: Request, sid: Reference):
    with s.db() as c:
        return cash_state(c, access(c, req)[1], sid)


class CashAction(ctl.Input):
    kind: Literal["receipt", "expense", "correct", "count", "close"]
    to_safe: bool = Field(default=False, strict=True)
    revision: int = Field(strict=True, ge=0, le=9223372036854775807)
    amount: Cash | None = None
    entry: int | None = Field(default=None, strict=True, gt=0, le=9223372036854775807)
    reason: str = Field(default="", max_length=160)


@router.post("/shifts/{sid}")
def change_shift(req: Request, sid: Reference, d: CashAction):
    with s.db(True) as c:
        actor, owner = cashier(c, req, 0 if d.kind == "count" else d.amount or 0)
        state = cash_state(c, owner, sid)
        if state["closed"] is not None or state["revision"] != d.revision:
            s.error("Смена закрыта или журнал изменился. Обновите данные.", 409)
        if d.to_safe and d.kind != "expense":
            s.error("В сейф переводят только расход")
        if (d.kind == "correct") != (d.entry is not None):
            s.error("Укажите исходную операцию только для исправления")
        if d.kind == "close":
            if d.amount is not None or d.reason:
                s.error("Сумму и причину указывают при пересчёте")
            if state["difference"] != 0:
                s.error("Сверьте наличные и устраните расхождение перед закрытием", 409)
            c.execute(
                "UPDATE practice_shifts SET closed=?,closed_by=? WHERE id=?",
                (s.now(), actor, sid),
            )
        else:
            delta = 0
            if d.amount is None:
                s.error("Укажите сумму")
            if d.kind == "count":
                if d.amount != state["expected"] and not d.reason:
                    s.error("Опишите причину расхождения")
            else:
                if not d.reason:
                    s.error("Укажите основание операции")
                if d.kind == "correct":
                    original = next(
                        (r for r in state["events"] if r["id"] == d.entry), None
                    )
                    if d.entry not in state["amounts"]:
                        s.error("Выберите приход или расход этой смены", 404)
                    if c.execute(
                        "SELECT 1 FROM practice_safe WHERE entry=? AND accepted IS NOT NULL",
                        (d.entry,),
                    ).fetchone():
                        s.error("Принятую передачу нельзя исправлять.", 409)
                    delta = d.amount - state["amounts"][d.entry]
                    if original["kind"] == "expense":
                        delta = -delta
                    if abs(delta) > d.amount:
                        cashier(c, req, abs(delta))
                else:
                    delta = d.amount if d.kind == "receipt" else -d.amount
                if not delta:
                    s.error("Сумма операции не изменилась")
                if not 0 <= state["expected"] + delta <= 100000000:
                    s.error("Остаток должен быть от 0 до 1 000 000 ₽", 409)
            movement = c.execute(
                """INSERT INTO practice_cash(shift,actor,at,kind,amount,delta,entry,reason)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (sid, actor, s.now(), d.kind, d.amount, delta, d.entry, d.reason),
            )
            if d.to_safe:
                c.execute(
                    "INSERT INTO practice_safe(entry) VALUES(?)", (movement.lastrowid,)
                )
        ctl.event(c, actor, "practice." + d.kind, sid, "demo")
        return cash_state(c, owner, sid)


@router.post("/shifts/{sid}/safe/{entry}")
def accept_safe(req: Request, sid: Reference, entry: Reference):
    with s.db(True) as c:
        actor, owner = cashier(c, req, 0)
        state = cash_state(c, owner, sid)
        transfer = next((m for m in state["safe"] if m["entry"] == entry), None)
        if not transfer or transfer["accepted"] or transfer["actor"] == actor:
            s.error("Передачу один раз принимает другой кассир.", 409)
        c.execute(
            "UPDATE practice_safe SET receiver=?,accepted=? WHERE entry=?",
            (actor, s.now(), entry),
        )
        ctl.event(c, actor, "practice.safe", entry, "demo")
        return cash_state(c, owner, sid)


# The same semicolon CSV contract is used by the merchant's existing payroll preview.
class Payroll(ctl.Input):
    text: str = Field(min_length=1, max_length=30000)
    expected: int = Field(strict=True, gt=0, le=50000000000)


class Submission(Payroll):
    proof: Digest


class Decision(ctl.Input):
    revision: Digest


def inspect_register(c, req, owner, actor, d):
    values, errors = business.parse_payroll(d.text)
    skipped = len(errors)
    total = sum(values.values())
    if not values:
        errors.append("Нет корректных записей")
    if total != d.expected:
        errors.append("Контрольная сумма не совпадает")
    payload = json.dumps(values, sort_keys=True, separators=(",", ":"))
    revision = s.digest(payload)
    existing = c.execute(
        "SELECT id FROM practice_registers WHERE owner=? AND revision=?",
        (owner, revision),
    ).fetchone()
    return (
        {
            "count": len(values),
            "total": total,
            "skipped": skipped,
            "errors": errors,
            "checked": s.now(),
            "rows": values,
            "existing": existing[0] if existing else None,
            "proof": None
            if errors
            else hmac.digest(
                req.cookies[s.COOKIE].encode(),
                json.dumps([owner, actor, d.text, d.expected]).encode(),
                "sha256",
            ).hex(),
        },
        revision,
        payload,
    )


def register_data(row):
    values = json.loads(row["payload"])
    return {
        "id": row["id"],
        "author": row["author"],
        "created": row["created"],
        "revision": row["revision"],
        "approved": row["approved"],
        "approved_by": row["approved_by"],
        "count": len(values),
        "total": sum(values.values()),
        "rows": values,
    }


@router.post("/preview")
def preview(req: Request, d: Payroll):
    with s.db() as c:
        actor, owner, _ = access(c, req, "payroll")
        return inspect_register(c, req, owner, actor, d)[0]


@router.post("/registers")
def submit_register(req: Request, d: Submission):
    with s.db(True) as c:
        actor, owner, _ = access(c, req, "payroll")
        result, revision, payload = inspect_register(c, req, owner, actor, d)
        if not result["proof"] or not hmac.compare_digest(result["proof"], d.proof):
            s.error("Состав или сумма изменились. Проверьте реестр повторно.", 409)
        if not result["existing"]:
            rid = c.execute(
                """INSERT INTO practice_registers(owner,author,created,revision,payload)
                   VALUES(?,?,?,?,?)""",
                (owner, actor, s.now(), revision, payload),
            ).lastrowid
            ctl.event(c, actor, "practice.register", rid, "demo")
        return register_data(
            c.execute(
                "SELECT * FROM practice_registers WHERE owner=? AND revision=?",
                (owner, revision),
            ).fetchone()
        )


@router.post("/registers/{rid}/approve")
def approve(req: Request, rid: Reference, d: Decision):
    with s.db(True) as c:
        actor, owner, _ = access(c, req, "payroll")
        row = c.execute(
            "SELECT * FROM practice_registers WHERE owner=? AND id=?", (owner, rid)
        ).fetchone()
        if not row:
            s.error("Реестр не найден", 404)
        if row["author"] == actor:
            s.error("Нужен другой сотрудник с правом проверки реестров", 403)
        if d.revision != row["revision"] or s.digest(row["payload"]) != d.revision:
            s.error("Содержимое не совпадает с проверенной версией", 409)
        result = register_data(row)
        if row["approved"] is None:
            result.update(approved=s.now(), approved_by=actor)
            c.execute(
                "UPDATE practice_registers SET approved=?,approved_by=? WHERE id=?",
                (result["approved"], actor, rid),
            )
            ctl.event(c, actor, "practice.approve", rid, "demo")
        return result


def period(
    start: dt.date | None = None,
    end: dt.date | None = None,
    offset_minutes: Annotated[int, Query(ge=-720, le=840)] = 180,
    mode: Literal["demo", "test", "live"] = "demo",
):
    now = s.now()
    tz = dt.timezone(dt.timedelta(minutes=offset_minutes))
    today = dt.datetime.fromtimestamp(now, tz).date()
    end = end or today
    start = start or end.replace(day=1)
    if start.year < 1970 or end < start or (end - start).days >= 366 or end > today:
        s.error("Выберите до 366 дней включительно, не позднее сегодняшнего дня")
    return start, end, offset_minutes, mode, now, tz, today


def sales_report(c, owner, caps, filters):
    start, end, offset, mode, now, tz, today = filters
    since = int(dt.datetime.combine(start, dt.time(), tzinfo=tz).timestamp())
    until = since + ((end - start).days + 1) * 86400
    # Select the current state once per bill. Multiple notifications or refund
    # increments must never multiply either the sale or the cumulative refund.
    bills = c.execute(
        """SELECT b.id,b.title,b.gateway,b.status,b.created,b.paid,b.amount,b.refund,b.net,
                  r.id AS last_change,r.cumulative,
                  EXISTS(SELECT 1 FROM inbox i LEFT JOIN refund_checks h USING(bill,kind,ref)
                       WHERE i.bill=b.id AND i.kind='refund.succeeded' AND h.checked IS NULL)
                       AS refund_pending,
                  EXISTS(SELECT 1 FROM flags f WHERE f.bill=b.id
                     AND f.rule IN ('transition','identity','store','mismatch','amount','late_refund')
                     AND (f.decision IS NULL OR f.decision IN ('review','escalate'))) AS flagged
             FROM sales b LEFT JOIN refund_changes r
               ON r.id=(SELECT max(id) FROM refund_changes WHERE bill=b.id)
            WHERE b.name=? AND b.mode=? AND b.created>=? AND b.created<?
            ORDER BY b.created DESC,b.id""",
        (owner, mode, since, until),
    )
    details = []
    for b in bills:
        status = b["status"]
        paid = status in ("paid", "partial_refund", "refunded")
        returned = status in ("partial_refund", "refunded")
        overdue = status == "pending" and b["created"] + payments.LINK_TTL <= now
        refund = b["refund"]
        net = b["net"] if paid else 0
        problems = []
        if status == "unknown":
            problems.append("Статус оплаты не подтверждён")
        if not paid and b["paid"] is not None:
            problems.append("Дата оплаты противоречит статусу")
        if status == "partial_refund" and (
            refund is None or not 0 < refund < b["amount"]
        ):
            problems.append("Нет корректной суммы возврата")
            refund = net = None
        if returned and b["last_change"] is None:
            problems.append("Возврат отсутствует в журнале")
        elif b["last_change"] is not None and b["cumulative"] != refund:
            problems.append("Расхождение с журналом возвратов")
        if b["refund_pending"]:
            problems.append("Уведомление о возврате ожидает сверки")
        if "check" in caps and b["flagged"]:
            problems.append("Открыта проверка платежа")
        created = dt.datetime.fromtimestamp(b["created"], tz)
        details.append(
            {
                "id": b["id"],
                "title": b["title"],
                "gateway": b["gateway"],
                "created": created.isoformat(),
                "status": status,
                "amount": b["amount"],
                "gross": b["amount"] if paid else 0,
                "refund": refund,
                "net": net,
                "paid": paid,
                "cancelled": status == "cancelled",
                "overdue": overdue,
                "awaiting": status == "pending" and not overdue,
                "refunds": returned,
                "review": bool(problems),
                "issues": problems,
                "incomplete": created.date() == today,
            }
        )
    fields = (
        "paid",
        "cancelled",
        "awaiting",
        "overdue",
        "refunds",
        "review",
        "incomplete",
    )
    result = {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "offset_minutes": offset,
        "currency": "RUB",
        "mode": mode,
        "incomplete": end == today,
        "counts": dict(
            issued=len(details), **{k: sum(r[k] for r in details) for k in fields}
        ),
        "amount": sum(r["amount"] for r in details),
        "gross": sum(r["gross"] for r in details),
        "refund": sum(r["refund"] or 0 for r in details),
        "net": sum(r["net"] or 0 for r in details),
        "unknown_net": sum(r["net"] is None for r in details),
        "rows": details,
    }
    result["revision"] = s.digest(json.dumps([owner, result], sort_keys=True))
    result["updated"] = now
    return result


ReportFilters = Annotated[
    tuple[dt.date, dt.date, int, str, int, dt.timezone, dt.date], Depends(period)
]


@router.get("/report")
def report(req: Request, filters: ReportFilters):
    with s.db() as c:
        _, owner, caps = access(c, req)
        return sales_report(c, owner, caps, filters)


@router.get("/report.csv")
def export(req: Request, revision: str, filters: ReportFilters):
    with s.db(True) as c:
        actor, owner, caps = access(c, req, "export")
        result = sales_report(c, owner, caps, filters)
        if result["revision"] != revision:
            s.error("Отчёт изменился. Обновите его перед выгрузкой.", 409)
        settlement.used(c, owner, actor, "export")
        ctl.event(c, actor, "practice.report", revision, result["mode"])
    output = io.StringIO()
    fields = [
        "start",
        "end",
        "offset_minutes",
        "currency",
        "mode",
        "id",
        "created",
        "gateway",
        "status",
        "amount",
        "gross",
        "refund",
        "net",
        "paid",
        "cancelled",
        "awaiting",
        "overdue",
        "refunds",
        "review",
        "incomplete",
    ]
    writer = csv.DictWriter(output, fieldnames=fields, delimiter=";")
    writer.writeheader()
    # Omit free text and payment URLs. Currency amounts are integer kopecks.
    for row in result["rows"]:
        exported = {}
        for key in fields:
            value = row[key] if key in row else result[key]
            if isinstance(value, bool):
                value = int(value)
            if isinstance(value, str) and value.lstrip().startswith(
                ("=", "+", "-", "@")
            ):
                value = "'" + value
            exported[key] = value
        writer.writerow(exported)
    return Response(
        output.getvalue().encode("utf-8-sig"),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="shiftbook.csv"'},
    )
