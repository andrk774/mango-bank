"""Recurring transfers within the local demo ledger. All dates are UTC."""

import calendar
import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field

import controls as ctl
import store as s
import transfer_guard as tg
from transfers import Transfer, destination, execute_transfer, party

router = APIRouter(prefix="/api/transfer-schedules")
DAY = 86400
SCHEMA = """
CREATE INDEX IF NOT EXISTS sent_by_tx ON sent(tx,name);
CREATE TABLE IF NOT EXISTS transfer_schedules(
 id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES profiles, k TEXT NOT NULL,
 tx TEXT NOT NULL, recipient TEXT NOT NULL REFERENCES profiles,
 amount INTEGER NOT NULL CHECK(amount BETWEEN 1 AND 100000000),
 period TEXT NOT NULL CHECK(period IN ('daily','weekly','monthly')),
 first_at INTEGER NOT NULL, next_at INTEGER,
 state TEXT NOT NULL CHECK(state IN ('active','paused','cancelled')),
 last_status TEXT CHECK(last_status IN ('sent','skipped')), last_at INTEGER,
 last_tx TEXT, reason TEXT NOT NULL DEFAULT '',
 UNIQUE(owner,k), CHECK(owner!=recipient), CHECK((state='active')=(next_at IS NOT NULL)),
 FOREIGN KEY(tx,owner) REFERENCES ledger(tx,name),
 FOREIGN KEY(last_tx,owner) REFERENCES ledger(tx,name));
CREATE TABLE IF NOT EXISTS schedule_terms(
 id TEXT PRIMARY KEY REFERENCES transfer_schedules ON DELETE CASCADE,
 quarterly INTEGER NOT NULL, ceiling INTEGER, paid INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS schedule_actions(
 id TEXT REFERENCES transfer_schedules ON DELETE CASCADE, due INTEGER,
 status TEXT, reason TEXT, PRIMARY KEY(id,due));
CREATE UNIQUE INDEX IF NOT EXISTS scheduled_payment
 ON transfer_schedules(owner,recipient,amount) WHERE state='active';
CREATE INDEX IF NOT EXISTS schedule_due ON transfer_schedules(next_at,id) WHERE state='active';
"""

VIEW = """
SELECT t.id,t.tx,t.recipient,p.label,t.amount,
       CASE WHEN m.quarterly THEN 'quarterly' ELSE t.period END period,
       m.ceiling,coalesce(m.paid,0) paid,t.first_at,t.next_at,t.state,
       t.last_status,t.last_at,t.last_tx,t.reason
FROM transfer_schedules t JOIN profiles p ON p.name=t.recipient LEFT JOIN schedule_terms m ON m.id=t.id WHERE t.owner=?
"""


class Schedule(ctl.Input):
    tx: str = Field(pattern="^[0-9a-f]{32}$")
    period: Literal["daily", "weekly", "monthly", "quarterly"]
    ceiling: int | None = Field(default=None, strict=True, gt=0, le=10**12)
    next_at: int = Field(strict=True, gt=0, le=4102444800)
    key: uuid.UUID


@router.get("")
def schedules(req: Request):
    with s.db() as c:
        owner = s.user(c, req)
        items = ctl.rows(
            c, VIEW + " ORDER BY t.next_at IS NULL,t.next_at,t.rowid DESC", owner
        )
        history = ctl.rows(
            c,
            """SELECT a.* FROM schedule_actions a JOIN transfer_schedules t ON t.id=a.id
            WHERE t.owner=? AND a.status='skipped' ORDER BY a.due DESC LIMIT 50""",
            owner,
        )
        return {"items": items, "now": s.now(), "history": history}


def source(c, owner, tx):
    entry = c.execute(
        """SELECT a.counterparty,-a.amount FROM ledger a
        JOIN ledger b ON b.name=a.counterparty AND b.tx=a.tx
          AND b.counterparty=a.name AND b.amount=-a.amount
        JOIN sent p ON p.name=a.name AND p.tx=a.tx
        LEFT JOIN transfer_returns r ON r.owner=p.name AND r.k=p.k
        WHERE a.name=? AND a.tx=? AND a.amount<0 AND r.k IS NULL""",
        (owner, tx),
    ).fetchone()
    if not entry:
        s.error("Исходящий перевод не найден или недоступен для повтора", 404)
    return tuple(entry)


@router.post("")
def create(req: Request, d: Schedule):
    with s.db(True) as c:
        owner = s.user(c, req)
        key = str(d.key)
        previous = c.execute(
            """SELECT t.id,t.tx,CASE WHEN m.quarterly THEN 'quarterly' ELSE t.period END,
            t.first_at,m.ceiling FROM transfer_schedules t LEFT JOIN schedule_terms m ON m.id=t.id WHERE owner=? AND k=?""",
            (owner, key),
        ).fetchone()
        if previous:
            if previous[1:] != (d.tx, d.period, d.next_at, d.ceiling):
                s.error("Запрос уже использован с другими условиями", 409)
            return dict(
                c.execute(VIEW + " AND t.id=?", (owner, previous["id"])).fetchone()
            )

        ctl.require_fresh(c, req)
        now = s.now()
        if not now < d.next_at <= now + 366 * DAY:
            s.error("Укажите будущее время в пределах года")
        recipient, amount = source(c, owner, d.tx)
        destination(c, s.profile(c, owner), recipient)
        if d.ceiling is not None and amount > d.ceiling:
            s.error("Лимит серии меньше первого перевода")
        sid = uuid.uuid4().hex
        if not c.execute(
            """INSERT INTO transfer_schedules
            (id,owner,k,tx,recipient,amount,period,first_at,next_at,state)
            VALUES(?,?,?,?,?,?,?,?,?,'active')
            ON CONFLICT(owner,recipient,amount) WHERE state='active' DO NOTHING""",
            (
                sid,
                owner,
                key,
                d.tx,
                recipient,
                amount,
                "monthly" if d.period == "quarterly" else d.period,
                d.next_at,
                d.next_at,
            ),
        ).rowcount:
            s.error("Автоперевод этому получателю на такую сумму уже есть", 409)
        c.execute(
            "INSERT INTO schedule_terms(id,quarterly,ceiling) VALUES(?,?,?)",
            (sid, d.period == "quarterly", d.ceiling),
        )
        ctl.event(c, owner, "schedule.created", sid, "demo")
        return dict(c.execute(VIEW + " AND t.id=?", (owner, sid)).fetchone())


class SkipDate(ctl.Input):
    due: int = Field(strict=True, gt=0)


@router.post("/{sid}/skip")
def skip(req: Request, sid: str, d: SkipDate):
    with s.db(True) as c:
        owner = s.user(c, req)
        ctl.require_fresh(c, req)
        row = c.execute(
            """SELECT t.*,coalesce(m.quarterly,0) quarterly FROM transfer_schedules t
           LEFT JOIN schedule_terms m ON t.id=m.id WHERE t.id=? AND t.owner=?""",
            (sid, owner),
        ).fetchone()
        if not row:
            s.error("Автоперевод не найден", 404)
        if row["next_at"] != d.due or d.due <= s.now():
            s.error("Дата уже изменилась. Обновите расписание.", 409)
        next_at = next_due(dict(row), d.due)
        c.execute("UPDATE transfer_schedules SET next_at=? WHERE id=?", (next_at, sid))
        c.execute(
            "INSERT INTO schedule_actions VALUES(?,?,'skipped',?)",
            (sid, d.due, "По решению владельца"),
        )
        ctl.event(c, owner, "schedule.skipped", sid, "demo")
        return {"next_at": next_at}


@router.post("/{sid}/cancel")
def cancel(req: Request, sid: str):
    with s.db(True) as c:
        owner = s.user(c, req)
        row = c.execute(
            "SELECT state FROM transfer_schedules WHERE owner=? AND id=?", (owner, sid)
        ).fetchone()
        if not row:
            s.error("Автоперевод не найден", 404)
        if row["state"] != "cancelled":
            c.execute(
                "UPDATE transfer_schedules SET state='cancelled',next_at=NULL WHERE id=?",
                (sid,),
            )
            ctl.event(c, owner, "schedule.cancelled", sid, "demo")
        return {"ok": True}


def revoke(c, owner=None):
    """Invalidate standing consent after emergency lock, reset or copy/restore."""
    c.execute(
        """UPDATE transfer_schedules SET state='cancelled',next_at=NULL
         WHERE state='active' AND (? IS NULL OR owner=?)""",
        (owner, owner),
    )


def next_due(row, now):
    """Jump directly to a future occurrence, preserving the original day and time."""
    due = row["next_at"]
    if row["period"] not in ("monthly", "quarterly"):
        step = DAY if row["period"] == "daily" else 7 * DAY
        return due + ((now - due) // step + 1) * step
    anchor = dt.datetime.fromtimestamp(row["first_at"], dt.UTC)
    current = dt.datetime.fromtimestamp(now, dt.UTC)

    def in_month(year, month):
        day = min(anchor.day, calendar.monthrange(year, month)[1])
        return int(anchor.replace(year=year, month=month, day=day).timestamp())

    step = 3 if row.get("quarterly") or row["period"] == "quarterly" else 1
    start = anchor.year * 12 + anchor.month - 1
    current_month = current.year * 12 + current.month - 1
    candidate = current_month - (current_month - start) % step
    at = in_month(candidate // 12, candidate % 12 + 1)
    if at > now:
        return at
    candidate += step
    return in_month(candidate // 12, candidate % 12 + 1)


def check(c, row, now):
    owner = row["owner"]
    recipient, amount = source(c, owner, row["tx"])
    if (recipient, amount) != (row["recipient"], row["amount"]):
        s.error("Условия исходного перевода изменились", 409)
    order = Transfer(key=uuid.uuid4(), recipient=recipient, amount=amount)
    target, balance, helper = party(c, s.profile(c, owner), order, now)
    decision = tg.explain(c, owner, order, balance, helper, now)
    if helper or decision["pause"]:
        s.error("Требуется ручное подтверждение перевода", 409)
    if decision["repeat"] and decision["repeat"]["tx"] not in (
        row["tx"],
        row["last_tx"],
    ):
        s.error("За последние сутки уже был такой перевод", 409)
    # A manual request may still be approved after the minute counter resets.
    if c.execute(
        """SELECT 1 FROM holds WHERE owner=?1 AND recipient=?2 AND amount=?3
              AND state='waiting' AND expires>?4
           UNION ALL
           SELECT 1 FROM permissions WHERE owner=?1 AND recipient=?2 AND amount=?3
              AND state='pending' AND expires>?4""",
        (owner, recipient, amount, now),
    ).fetchone():
        s.error("Такой перевод уже ожидает подтверждения", 409)
    if balance - tg.totals(c, owner) < amount:
        s.error("Недостаточно свободных демо-средств", 409)
    return order, target


def run_due(c):
    # settlement.tick holds BEGIN IMMEDIATE. Reading the due date, posting both
    # ledger entries and advancing the date share one commit, even across workers.
    now = s.now()
    due = ctl.rows(
        c,
        """SELECT t.*,m.quarterly,m.ceiling,m.paid FROM transfer_schedules t
            LEFT JOIN schedule_terms m ON t.id=m.id WHERE state='active' AND next_at<=?
            ORDER BY next_at,t.id LIMIT 32""",
        now,
    )
    for row in due:
        state, tx, reason = "active", None, ""
        upcoming = next_due(row, now)
        if now - row["next_at"] >= DAY:
            reason = "Пропущен срок перевода"
        elif (
            row["ceiling"] is not None and row["amount"] + row["paid"] > row["ceiling"]
        ):
            state, upcoming, reason = (
                "paused",
                None,
                "Достигнут лимит серии. Проверьте условия перед созданием нового расписания.",
            )
        else:
            try:
                order, target = check(c, row, now)
            except HTTPException as exc:
                state, upcoming, reason = "paused", None, exc.detail
            else:
                tx = execute_transfer(c, row["owner"], order, target, now)["tx"]
        status = "sent" if tx else "skipped"
        if tx:
            c.execute(
                "UPDATE schedule_terms SET paid=paid+? WHERE id=?",
                (row["amount"], row["id"]),
            )
        else:
            c.execute(
                "INSERT INTO schedule_actions VALUES(?,?,?,?)",
                (row["id"], row["next_at"], status, reason),
            )
        c.execute(
            """UPDATE transfer_schedules SET next_at=?,state=?,last_status=?,
               last_at=?,last_tx=?,reason=? WHERE id=?""",
            (upcoming, state, status, now, tx, reason, row["id"]),
        )
        ctl.event(c, row["owner"], "schedule." + status, row["id"], "demo")
