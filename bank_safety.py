"""Safety desk. Amounts are integer kopecks, exercise records never credit a wallet."""

import calendar
import datetime as dt
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import BeforeValidator, Field

import compare
import controls as ctl
import settlement
import store as s
import support
from transfers import Transfer

router = APIRouter(prefix="/api/safety")
SCHEMA = """
CREATE TABLE IF NOT EXISTS safety_calls(
 id INTEGER PRIMARY KEY, ticket INTEGER NOT NULL REFERENCES tickets,
 operator TEXT NOT NULL REFERENCES profiles, reason TEXT NOT NULL, expires INTEGER NOT NULL,
 acknowledged INTEGER, closed INTEGER);
CREATE INDEX IF NOT EXISTS safety_calls_ticket ON safety_calls(ticket,expires);
CREATE TRIGGER IF NOT EXISTS safety_close_on_reassignment AFTER UPDATE OF assignee,topic,closed ON tickets
 WHEN NEW.assignee IS NOT OLD.assignee OR NEW.topic IS NOT OLD.topic OR NEW.closed IS NOT NULL
 BEGIN UPDATE safety_calls SET closed=unixepoch() WHERE ticket=OLD.id AND closed IS NULL; END;
CREATE TRIGGER IF NOT EXISTS safety_close_on_revocation AFTER DELETE ON grants WHEN OLD.role='agent'
 BEGIN UPDATE safety_calls SET closed=unixepoch() WHERE operator=OLD.name AND closed IS NULL
       AND ticket IN (SELECT id FROM tickets WHERE topic=OLD.scope); END;
CREATE TABLE IF NOT EXISTS safety_shops(
 owner TEXT PRIMARY KEY REFERENCES profiles, domain TEXT NOT NULL, company TEXT NOT NULL,
 revision INTEGER NOT NULL, approved_by TEXT REFERENCES profiles, CHECK(owner!=approved_by));
CREATE TABLE IF NOT EXISTS safety_groups(
 owner TEXT PRIMARY KEY REFERENCES profiles, ceiling INTEGER NOT NULL CHECK(ceiling>0));
CREATE TABLE IF NOT EXISTS safety_reserves(
 owner TEXT REFERENCES safety_groups, k TEXT, actor TEXT NOT NULL REFERENCES profiles,
 branch TEXT NOT NULL, amount INTEGER NOT NULL CHECK(amount>0), created INTEGER NOT NULL,
 cancelled INTEGER, PRIMARY KEY(owner,k));
CREATE TABLE IF NOT EXISTS safety_reviews(
 owner TEXT REFERENCES profiles, k TEXT, fingerprint TEXT NOT NULL, payload TEXT NOT NULL,
 created INTEGER NOT NULL, state TEXT NOT NULL CHECK(state IN ('waiting','complete','cancelled')),
 PRIMARY KEY(owner,k));
CREATE TABLE IF NOT EXISTS safety_deposits(
 owner TEXT REFERENCES profiles, k TEXT, principal INTEGER NOT NULL CHECK(principal>0),
 bps INTEGER NOT NULL CHECK(bps>0), opened TEXT NOT NULL, PRIMARY KEY(owner,k));
CREATE TABLE IF NOT EXISTS safety_accruals(
 owner TEXT, k TEXT, day TEXT, interest INTEGER NOT NULL CHECK(interest>=0),
 PRIMARY KEY(owner,k,day), FOREIGN KEY(owner,k) REFERENCES safety_deposits(owner,k));
CREATE TABLE IF NOT EXISTS safety_disputes(
 owner TEXT, tx TEXT, ticket INTEGER NOT NULL UNIQUE REFERENCES tickets, PRIMARY KEY(owner,tx),
 FOREIGN KEY(tx,owner) REFERENCES ledger(tx,name));
CREATE TABLE IF NOT EXISTS safety_drills(
 incident INTEGER PRIMARY KEY REFERENCES incidents, author TEXT NOT NULL REFERENCES profiles,
 assignee TEXT NOT NULL REFERENCES profiles, author_shift TEXT NOT NULL, next_shift TEXT NOT NULL,
 closed INTEGER, CHECK(author!=assignee AND author_shift!=next_shift));
CREATE TABLE IF NOT EXISTS safety_attempts(
 id INTEGER PRIMARY KEY, incident INTEGER NOT NULL REFERENCES safety_drills,
 at INTEGER NOT NULL, success INTEGER NOT NULL, reason TEXT NOT NULL);
"""
Positive = Annotated[int, Field(gt=0, strict=True, le=1_000_000_000)]
Login = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_.-]{1,39}$")]
Code = Annotated[str, Field(pattern="^[0-9a-f]{32}$")]


def staff(c, req, actor):
    if not compare.allowed(req):
        s.error("Сеть не допущена к служебным данным", 403)
    ctl.require(c, actor, "ops")


def owner_shop(c, req):
    actor = s.user(c, req)
    shop, _ = ctl.shop(c, actor, "read", req)
    if shop["name"] != actor:
        s.error("Доступно только владельцу магазина", 403)
    ctl.require_fresh(c, req)
    return actor


class SafetyCall(ctl.Input):
    ticket: Positive
    action: Literal["start", "acknowledge", "finish"]
    reason: Literal["transfer", "login", "support"] = "support"
    minutes: int = Field(default=10, strict=True, ge=1, le=30)
    call: Positive | None = None


@router.post("/calls")
def verification_call(req: Request, d: SafetyCall):
    with s.db(True) as c:
        n = s.user(c, req)
        t = support.ticket(c, n, d.ticket)
        if t["closed"] is not None:
            s.error("Обращение уже закрыто", 409)
        now = s.now()
        current = c.execute(
            "SELECT * FROM safety_calls WHERE ticket=? AND closed IS NULL AND expires>? ORDER BY id DESC LIMIT 1",
            (d.ticket, now),
        ).fetchone()
        if d.action == "acknowledge":
            if (
                t["client"] != n
                or not current
                or current["id"] != d.call
                or t["assignee"] != current["operator"]
                or not ctl.has(c, current["operator"], "agent", t["topic"])
            ):
                s.error("Проверка недоступна", 404)
            c.execute(
                "UPDATE safety_calls SET acknowledged=coalesce(acknowledged,?) WHERE id=?",
                (now, d.call),
            )
            return {"acknowledged": True}
        if n == t["client"] or t["assignee"] != n or not compare.allowed(req):
            s.error("Требуется назначенный оператор", 403)
        ctl.require_fresh(c, req)
        if d.action == "start":
            if current:
                if current["operator"] != n or current["reason"] != d.reason:
                    s.error("Завершите предыдущую проверку", 409)
                return {"call": current["id"]}
            call = c.execute(
                "INSERT INTO safety_calls(ticket,operator,reason,expires) VALUES(?,?,?,?)",
                (d.ticket, n, d.reason, now + 60 * d.minutes),
            ).lastrowid
            ctl.event(c, n, "safety.call.start", d.ticket, "demo")
            return {"call": call}
        if not current or current["id"] != d.call:
            s.error("Проверка завершена или недоступна", 409)
        c.execute("UPDATE safety_calls SET closed=? WHERE id=?", (now, d.call))
        ctl.event(c, n, "safety.call.finish", d.ticket, "demo")
        return {"closed": True}


class SafetyShop(ctl.Input):
    domain: str = Field(
        max_length=253,
        pattern=r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$",
    )
    company: str = Field(min_length=2, max_length=80)
    revision: int = Field(ge=0, le=1_000_000_000, strict=True)
    approve_for: Login | None = None


@router.post("/shop")
def shop_profile(req: Request, d: SafetyShop):
    with s.db(True) as c:
        company = s.clean(d.company)
        if d.approve_for:
            n = s.user(c, req)
            staff(c, req, n)
            ctl.require_fresh(c, req)
            if n == d.approve_for:
                s.error("Проверку выполняет другой сотрудник", 403)
            changed = c.execute(
                """UPDATE safety_shops SET approved_by=?
              WHERE owner=? AND domain=? AND company=? AND revision=? AND approved_by IS NULL
              AND EXISTS (SELECT 1 FROM profiles p WHERE p.name=owner AND p.merchant=1
              AND p.example=(SELECT example FROM profiles WHERE name=?))""",
                (n, d.approve_for, d.domain, company, d.revision, n),
            )
            if not changed.rowcount:
                s.error("Редакция не найдена или больше не требует проверки", 409)
            ctl.event(c, n, "safety.shop.approved", d.approve_for, "demo")
            return {"approved": True}
        n = owner_shop(c, req)
        cur = c.execute("SELECT * FROM safety_shops WHERE owner=?", (n,)).fetchone()
        if (cur["revision"] if cur else 0) != d.revision:
            s.error("Данные изменились. Обновите страницу", 409)
        if cur and (cur["domain"], cur["company"]) == (d.domain, company):
            return {"revision": d.revision}
        c.execute(
            """INSERT INTO safety_shops VALUES(?,?,?,?,NULL)
            ON CONFLICT(owner) DO UPDATE SET domain=excluded.domain,company=excluded.company,
              revision=excluded.revision,approved_by=NULL""",
            (n, d.domain, company, d.revision + 1),
        )
        ctl.event(c, n, "safety.shop.submitted", n, "demo")
        return {"revision": d.revision + 1}


def authorize_demo(c, owner):
    # Existing demo shops remain usable until explicitly enrolled in review.
    if c.execute(
        "SELECT 1 FROM safety_shops WHERE owner=? AND approved_by IS NULL", (owner,)
    ).fetchone():
        s.error(
            "Учебный приём оплат приостановлен. Домен и компания требуют проверки", 409
        )


class SafetyRefund(ctl.Input):
    bill: Code


@router.post("/refund")
def demo_refund(req: Request, d: SafetyRefund):
    with s.db(True) as c:
        n = owner_shop(c, req)
        row = c.execute(
            "SELECT * FROM bills WHERE id=? AND name=? AND gateway='demo' AND mode='demo'",
            (d.bill, n),
        ).fetchone()
        if not row:
            s.error("Учебный счёт не найден", 404)
        if row["status"] == "refunded":
            return {"refunded": True}
        if row["status"] != "paid":
            s.error("Счёт не оплачен", 409)
        settlement.confirmed_refund(c, row, "refunded", 0, row["amount"])
        settlement.mark(c, row, "refunded", n)
        return {"refunded": True}


class SafetyGroup(ctl.Input):
    ceiling: Positive


def reserved(c, owner):
    return c.execute(
        "SELECT coalesce(sum(amount),0) FROM safety_reserves WHERE owner=? AND cancelled IS NULL",
        (owner,),
    ).fetchone()[0]


@router.post("/group")
def set_ceiling(req: Request, d: SafetyGroup):
    with s.db(True) as c:
        n = owner_shop(c, req)
        if reserved(c, n) > d.ceiling:
            s.error("Лимит ниже текущих резервов", 409)
        c.execute(
            "INSERT INTO safety_groups VALUES(?,?) ON CONFLICT(owner) DO UPDATE SET ceiling=excluded.ceiling",
            (n, d.ceiling),
        )
        ctl.event(c, n, "safety.group.limit", n, "demo")
        return {"ceiling": d.ceiling}


class SafetyReservation(ctl.Input):
    key: uuid.UUID
    amount: Positive
    branch: str = Field(min_length=2, max_length=64)


@router.post("/reserve")
def reserve(req: Request, d: SafetyReservation):
    with s.db(True) as c:
        n = s.user(c, req)
        shop, _ = ctl.shop(c, n, "finance", req)
        ctl.require_fresh(c, req)
        owner = shop["name"]
        key = str(d.key)
        branch = s.clean(d.branch)
        old = c.execute(
            "SELECT actor,amount,branch,cancelled FROM safety_reserves WHERE owner=? AND k=?",
            (owner, key),
        ).fetchone()
        if old:
            if tuple(old) != (n, d.amount, branch, None):
                s.error("Заявка изменена или отменена", 409)
            return {"key": key}
        ceiling = c.execute(
            "SELECT ceiling FROM safety_groups WHERE owner=?", (owner,)
        ).fetchone()
        if not ceiling or reserved(c, owner) + d.amount > ceiling[0]:
            s.error("Недостаточно общего лимита группы", 409)
        c.execute(
            "INSERT INTO safety_reserves VALUES(?,?,?,?,?,?,NULL)",
            (owner, key, n, branch, d.amount, s.now()),
        )
        ctl.event(c, n, "safety.group.reserve", key, "demo")
        return {"key": key}


class SafetyCancel(ctl.Input):
    key: uuid.UUID


@router.post("/cancel")
def cancel_reservation(req: Request, d: SafetyCancel):
    with s.db(True) as c:
        actor = s.user(c, req)
        shop, _ = ctl.shop(c, actor, "finance", req)
        ctl.require_fresh(c, req)
        key = str(d.key)
        row = c.execute(
            "SELECT * FROM safety_reserves WHERE owner=? AND k=?", (shop["name"], key)
        ).fetchone()
        if not row or actor not in (row["owner"], row["actor"]):
            s.error("Заявка не найдена", 404)
        if row["cancelled"] is None:
            c.execute(
                "UPDATE safety_reserves SET cancelled=? WHERE owner=? AND k=?",
                (s.now(), shop["name"], key),
            )
            ctl.event(c, actor, "safety.group.cancel", key, "demo")
        return {"cancelled": True}


class SafetyRecheck(ctl.Input):
    key: uuid.UUID
    action: Literal["cancel", "preview", "confirm"]
    expected: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")


def risk_timeout(c, n, d, fingerprint, at):
    key = str(d.key)
    changed = c.execute(
        "INSERT OR IGNORE INTO safety_reviews VALUES(?,?,?,?,?,'waiting')",
        (n, key, fingerprint, d.model_dump_json(), at),
    )
    if changed.rowcount:
        ctl.event(c, n, "safety.transfer.unknown", key, "demo")
    return {"review": key}


def check_review(c, n, key, fingerprint, review):
    row = c.execute(
        "SELECT state,fingerprint FROM safety_reviews WHERE owner=? AND k=?", (n, key)
    ).fetchone()
    if row:
        if row["state"] != "waiting" or row["fingerprint"] != fingerprint:
            s.error("Заявка завершена или изменена", 409)
        if not review:
            return {"review": key}
    elif review:
        s.error("Заявка не найдена", 404)


def review_order(req, d):
    with s.db(True) as c:
        n = s.user(c, req)
        key = str(d.key)
        r = c.execute(
            "SELECT * FROM safety_reviews WHERE owner=? AND k=?", (n, key)
        ).fetchone()
        if not r:
            s.error("Заявка не найдена", 404)
        if d.action == "cancel":
            if r["state"] == "complete":
                s.error("Заявка уже передана на исполнение", 409)
            if r["state"] == "waiting":
                c.execute(
                    "UPDATE safety_reviews SET state='cancelled',payload='' WHERE owner=? AND k=?",
                    (n, key),
                )
                ctl.event(c, n, "safety.transfer.cancel", key, "demo")
            return None
        if r["state"] == "cancelled" or (
            d.action == "preview" and r["state"] != "waiting"
        ):
            s.error("Заявка уже закрыта", 409)
        if d.action == "confirm" and not d.expected:
            s.error("Получите свежую оценку риска", 409)
        order = Transfer.model_validate_json(r["payload"])
        order.expected = d.expected
        return order


def finish_review(c, n, key):
    c.execute(
        "UPDATE safety_reviews SET state='complete' WHERE owner=? AND k=?", (n, key)
    )
    ctl.event(c, n, "safety.transfer.rechecked", key, "demo")


def iso_day(value):
    if (
        not isinstance(value, str)
        or len(value) != 10
        or value[4] != "-"
        or value[7] != "-"
    ):
        raise ValueError("Укажите календарную дату")
    return value


CalendarDay = Annotated[dt.date, BeforeValidator(iso_day)]


class SafetyOpenDeposit(ctl.Input):
    key: uuid.UUID
    principal: Positive
    bps: int = Field(strict=True, ge=1, le=10_000)
    opened: CalendarDay


class SafetyCloseDay(ctl.Input):
    key: uuid.UUID
    day: CalendarDay


@router.post("/deposit")
def open_deposit(req: Request, d: SafetyOpenDeposit):
    with s.db(True) as c:
        n = s.user(c, req)
        key = str(d.key)
        opened = d.opened.isoformat()
        existing = c.execute(
            "SELECT principal,bps,opened FROM safety_deposits WHERE owner=? AND k=?",
            (n, key),
        ).fetchone()
        if existing:
            if tuple(existing) != (d.principal, d.bps, opened):
                s.error("Параметры вклада уже зафиксированы", 409)
        else:
            c.execute(
                "INSERT INTO safety_deposits VALUES(?,?,?,?,?)",
                (n, key, d.principal, d.bps, opened),
            )
        return {"key": key}


@router.post("/deposit/close")
def close_day(req: Request, d: SafetyCloseDay):
    """ACT/ACT, simple interest. Round half up once per day in integer kopecks."""
    with s.db(True) as c:
        n = s.user(c, req)
        key = str(d.key)
        item = c.execute(
            "SELECT * FROM safety_deposits WHERE owner=? AND k=?", (n, key)
        ).fetchone()
        if not item:
            s.error("Учебный вклад не найден", 404)
        day = d.day.isoformat()
        booked = c.execute(
            "SELECT interest FROM safety_accruals WHERE owner=? AND k=? AND day=?",
            (n, key, day),
        ).fetchone()
        if booked:
            return {"day": day, "interest": booked[0]}
        last = c.execute(
            "SELECT max(day) FROM safety_accruals WHERE owner=? AND k=?", (n, key)
        ).fetchone()[0]
        if (not last and day != item["opened"]) or (
            last and (d.day - dt.date.fromisoformat(last)).days != 1
        ):
            s.error("Закрывайте дни подряд, начиная с даты открытия", 409)
        divisor = 10_000 * (366 if calendar.isleap(d.day.year) else 365)
        interest = (item["principal"] * item["bps"] + divisor // 2) // divisor
        c.execute(
            "INSERT INTO safety_accruals VALUES(?,?,?,?)", (n, key, day, interest)
        )
        return {"day": day, "interest": interest}


class SafetyDispute(ctl.Input):
    tx: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")


@router.post("/dispute")
def dispute(req: Request, d: SafetyDispute):
    with s.db(True) as c:
        n = s.user(c, req)
        r = c.execute(
            """SELECT l.day,l.amount,t.at FROM ledger l LEFT JOIN transfer_clock t ON l.tx=t.tx
            WHERE l.name=? AND l.tx=? AND l.amount<0""",
            (n, d.tx),
        ).fetchone()
        if not r:
            s.error("Списание не найдено", 404)
        existing = c.execute(
            "SELECT ticket FROM safety_disputes WHERE owner=? AND tx=?", (n, d.tx)
        ).fetchone()
        if existing:
            ticket = existing[0]
        else:
            now = s.now()
            ticket = c.execute(
                "INSERT INTO tickets(client,topic,created,due) VALUES(?,'payment',?,?)",
                (n, now, now + support.SLA["payment"]),
            ).lastrowid
            c.execute("INSERT INTO safety_disputes VALUES(?,?,?)", (n, d.tx, ticket))
            support.message(
                c,
                ticket,
                n,
                "web",
                "Проверка учебного списания. Сумма в копейках — "
                + str(-r["amount"])
                + ", дата — "
                + r["day"],
            )
        t = c.execute(
            "SELECT created,closed FROM tickets WHERE id=?", (ticket,)
        ).fetchone()
        timeline = [
            {"event": "Списание", "at": r["at"], "day": r["day"]},
            {"event": "Открыто обращение", "at": t["created"]},
        ]
        if t["closed"] is not None:
            timeline.append({"event": "Обращение закрыто", "at": t["closed"]})
        # No ledger title, raw transaction id, message body, card or counterparty.
        return {
            "ticket": ticket,
            "receipt": {
                "reference": s.digest(n + "|" + d.tx)[:16],
                "amount": -r["amount"],
                "currency": "RUB",
                "unit": "kopeck",
                "day": r["day"],
            },
            "timeline": timeline,
        }


class SafetyExercise(ctl.Input):
    incident: Positive
    shift: Literal["day", "night"]
    action: Literal[
        "assign", "reconcile", "deduplicate", "monitor", "restrict", "restore"
    ]


# Synthetic fixtures independent of payment, credential and recovery services.
EXERCISES = {
    "timeout": (
        "Провайдер принял запрос. Ответ потерян.",
        "reconcile",
        "Сначала сверьте статус по исходному номеру.",
    ),
    "duplicate": (
        "Повторно поступило событие с тем же номером.",
        "deduplicate",
        "Нужно исключить повтор события.",
    ),
    "delay": (
        "Возраст очереди растёт при штатных ответах.",
        "monitor",
        "Проверьте задержку и настройте оповещение.",
    ),
    "denied": (
        "Уволенному сотруднику всё ещё доступна панель.",
        "restrict",
        "Нужно отозвать полномочия.",
    ),
    "restore": (
        "База повреждена, есть резервная копия.",
        "restore",
        "Проверьте восстановление в отдельной базе.",
    ),
}


@router.post("/drill")
def exercise(req: Request, d: SafetyExercise):
    with s.db(True) as c:
        n = s.user(c, req)
        staff(c, req, n)
        case = c.execute("SELECT * FROM incidents WHERE id=?", (d.incident,)).fetchone()
        if not case or case["scenario"] not in EXERCISES:
            s.error("Инцидент не найден", 404)
        row = c.execute(
            "SELECT * FROM safety_drills WHERE incident=?", (d.incident,)
        ).fetchone()
        if d.action == "assign":
            if n != case["owner"] or n == case["backup"]:
                s.error("Требуется ответственный за инцидент", 403)
            ctl.require(c, case["backup"], "ops")
            if row and (row["author"] != n or row["author_shift"] != d.shift):
                s.error("Упражнение уже назначено", 409)
            if not row:
                next_shift = "day" if d.shift == "night" else "night"
                c.execute(
                    "INSERT INTO safety_drills VALUES(?,?,?,?,?,NULL)",
                    (d.incident, n, case["backup"], d.shift, next_shift),
                )
                ctl.event(c, n, "safety.drill.assign", d.incident, "demo")
            return {"assigned": True}
        if (
            not row
            or row["assignee"] != n
            or n == row["author"]
            or row["next_shift"] != d.shift
        ):
            s.error("Повтор выполняет назначенный сотрудник другой смены", 403)
        if row["closed"] is not None:
            s.error("Мера уже закрыта", 409)
        _, expected, explanation = EXERCISES[case["scenario"]]
        ok = d.action == expected
        reason = "" if ok else explanation
        now = s.now()
        c.execute(
            "INSERT INTO safety_attempts(incident,at,success,reason) VALUES(?,?,?,?)",
            (d.incident, now, ok, reason),
        )
        if ok:
            c.execute(
                "UPDATE safety_drills SET closed=? WHERE incident=?", (now, d.incident)
            )
        ctl.event(
            c, n, "safety.drill.pass" if ok else "safety.drill.fail", d.incident, "demo"
        )
        return {"closed": ok, "reason": reason}


def active_calls(c, n, now, network):
    return ctl.rows(
        c,
        """SELECT a.id,a.ticket,a.reason,a.expires,a.acknowledged,
          t.client=? AS mine FROM safety_calls a JOIN tickets t ON t.id=a.ticket
          JOIN grants g ON g.name=a.operator AND g.role='agent' AND g.scope=t.topic
          WHERE t.closed IS NULL AND t.assignee=a.operator AND a.expires>? AND a.closed IS NULL
          AND (t.client=? OR (a.operator=? AND ?)) ORDER BY a.id DESC LIMIT 100""",
        n,
        now,
        n,
        n,
        network,
    )


def group_status(c, n, shop):
    owner = shop["name"]
    group = c.execute(
        "SELECT ceiling FROM safety_groups WHERE owner=?", (owner,)
    ).fetchone()
    if not group:
        return None
    items = ctl.rows(
        c,
        """SELECT k,amount,branch FROM safety_reserves WHERE owner=? AND cancelled IS NULL
                     AND (actor=? OR owner=?) ORDER BY created,k LIMIT 100""",
        owner,
        n,
        n,
    )
    total = reserved(c, owner)
    return {
        "ceiling": group[0],
        "reserved": total,
        "free": group[0] - total,
        "items": items,
    }


def assignments(c, n):
    result = ctl.rows(
        c,
        """SELECT i.id,i.scenario,i.owner,i.backup,d.author,d.assignee,d.next_shift,d.closed,
                      (SELECT reason FROM safety_attempts a WHERE a.incident=i.id ORDER BY id DESC LIMIT 1) reason
                      FROM incidents i LEFT JOIN safety_drills d ON i.id=d.incident
                      WHERE (d.author=? OR d.assignee=? OR (d.incident IS NULL AND i.owner=?))
                      ORDER BY i.id DESC LIMIT 100""",
        n,
        n,
        n,
    )
    return [
        dict(r, question=EXERCISES[r["scenario"]][0])
        for r in result
        if r["scenario"] in EXERCISES
    ]


@router.get("")
def safety_state(req: Request):
    with s.db() as c:
        n = s.user(c, req)
        network = compare.allowed(req)
        ops = network and ctl.has(c, n, "ops")
        shop, caps = ctl.shop(c, n, req=req)
        merchant = bool(shop and shop["name"] == n)
        reviews = []
        for row in c.execute(
            "SELECT k,payload,created FROM safety_reviews WHERE owner=? AND state='waiting' ORDER BY created,k LIMIT 100",
            (n,),
        ):
            order = Transfer.model_validate_json(row["payload"])
            reviews.append(
                {
                    "key": row["k"],
                    "recipient": order.recipient,
                    "amount": order.amount,
                    "created": row["created"],
                }
            )
        return {
            "calls": active_calls(c, n, s.now(), network),
            "tickets": ctl.rows(
                c,
                """SELECT t.id,t.topic FROM tickets t JOIN grants g ON t.assignee=g.name
                     AND g.role='agent' AND t.topic=g.scope WHERE t.assignee=? AND t.client!=? AND t.closed IS NULL ORDER BY t.id DESC LIMIT 100""",
                n,
                n,
            )
            if network
            else [],
            "reviews": reviews,
            "debits": ctl.rows(
                c,
                "SELECT tx,day,amount FROM ledger WHERE name=? AND amount<0 ORDER BY id DESC LIMIT 100",
                n,
            ),
            "deposits": ctl.rows(
                c,
                """SELECT d.k,d.opened,d.bps,d.principal,max(a.day) last,
               coalesce(sum(a.interest),0) interest,count(a.day) days FROM safety_deposits d
               LEFT JOIN safety_accruals a ON a.owner=d.owner AND a.k=d.k
               WHERE d.owner=? GROUP BY d.k ORDER BY d.rowid DESC LIMIT 100""",
                n,
            ),
            "merchant": merchant,
            "shop": ctl.rows(c, "SELECT * FROM safety_shops WHERE owner=?", n)
            if merchant
            else [],
            "to_approve": ctl.rows(
                c,
                """SELECT a.* FROM safety_shops a JOIN profiles p ON a.owner=p.name
                       WHERE p.merchant=1 AND a.owner<>? AND a.approved_by IS NULL AND p.example=(SELECT example FROM profiles WHERE name=?) LIMIT 100""",
                n,
                n,
            )
            if ops
            else [],
            "paid": ctl.rows(
                c,
                "SELECT id,amount,created FROM bills WHERE name=? AND gateway='demo' AND mode='demo' AND status='paid' ORDER BY created DESC LIMIT 100",
                n,
            )
            if merchant
            else [],
            "group": group_status(c, n, shop) if shop and "finance" in caps else None,
            "drills": assignments(c, n) if ops else [],
        }
