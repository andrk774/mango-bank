"""Personal planning. Transfers between wallets never post to income/expense."""

import calendar
import datetime as dt
import json
import sqlite3
import uuid
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import Field

import store as s
import transfer_guard as tg
from controls import Input, event, rows
from personal import today

router = APIRouter()


class Wallet(Input):
    title: str = Field(min_length=1, max_length=40)
    opening: int = Field(strict=True, ge=0, le=1000000000)


@router.get("/api/wallets")
def wallets(req: Request):
    with s.db() as c:
        return rows(
            c,
            "SELECT id,title,balance FROM balances WHERE owner=? ORDER BY id",
            s.user(c, req),
        )


@router.post("/api/wallets")
def add(req: Request, d: Wallet):
    with s.db(True) as c:
        n = s.user(c, req)
        try:
            return {
                "id": c.execute(
                    "INSERT INTO wallets(owner,title,opening) VALUES(?,?,?)",
                    (n, d.title, d.opening),
                ).lastrowid
            }
        except sqlite3.IntegrityError:
            s.error("Уже есть кошелёк с таким названием", 409)


class Move(Input):
    key: uuid.UUID
    src: int = Field(strict=True, gt=0, lt=2**63)
    dst: int = Field(strict=True, gt=0, lt=2**63)
    amount: int = Field(strict=True, gt=0, le=1000000000)


@router.post("/api/wallets/move")
def move(req: Request, d: Move):
    with s.db(True) as c:
        n = s.user(c, req)
        key = (n, str(d.key))
        terms = (d.src, d.dst, d.amount)
        old = c.execute(
            "SELECT src,dst,amount FROM moves WHERE owner=? AND k=?", key
        ).fetchone()
        if old:
            if tuple(old) != terms:
                s.error("Условия изменились", 409)
        else:
            accounts = dict(
                c.execute(
                    "SELECT id,balance FROM balances WHERE owner=? AND id IN (?,?)",
                    (n, d.src, d.dst),
                )
            )
            if len(accounts) != 2:
                s.error("Нужны два своих кошелька")
            if accounts[d.src] < d.amount:
                s.error("В кошельке недостаточно средств", 409)
            c.execute("INSERT INTO moves VALUES(?,?,?,?,?,?)", (*key, *terms, s.now()))
        return {"key": d.key}


class Daily(Input):
    payday: dt.date
    reserve: int = Field(strict=True, ge=0, le=1000000000)


@router.post("/api/daily")
def daily(req: Request, d: Daily):
    start = today()
    days = (d.payday - start).days
    if not 1 <= days <= 366:
        s.error("До следующего дохода должно быть от 1 до 366 дней")
    with s.db() as c:
        n = s.user(c, req)
        balance = c.execute(
            "SELECT sum(balance) FROM balances WHERE owner=?", (n,)
        ).fetchone()[0]
        if balance is None:
            s.error("Укажите остаток хотя бы одного кошелька")
        items = []
        for r in rows(
            c, "SELECT * FROM plans WHERE owner=? AND day<?", n, str(d.payday)
        ):
            when = dt.date.fromisoformat(r["day"])
            while when < d.payday:
                if when >= start or r["kind"] == "obligation":
                    items.append(
                        {"title": r["title"], "day": when, "amount": r["amount"]}
                    )
                if r["kind"] != "subscription":
                    break
                year = when.year + when.month // 12
                month = when.month % 12 + 1
                when = dt.date(
                    year, month, min(r["anchor"], calendar.monthrange(year, month)[1])
                )
        free = balance - d.reserve - sum(r["amount"] for r in items)
        return {
            "balance": balance,
            "reserve": d.reserve,
            "items": sorted(items, key=lambda r: r["day"]),
            "free": free,
            "days": days,
            "daily": max(0, free) // days,
        }


def signature(entry):
    return s.digest(
        json.dumps([entry[k] for k in ("day", "title", "category", "amount")])
    )


class Undo(Input):
    confirm: str = Field(default="", max_length=64)
    edits: Literal["keep", "delete"] | None = None


@router.post("/api/imports/{batch}/undo")
def undo(req: Request, batch: str, d: Undo):
    with s.db(True) as c:
        n = s.user(c, req)
        if not c.execute(
            "SELECT 1 FROM batches WHERE name=? AND fingerprint=?", (n, batch)
        ).fetchone():
            s.error("Импорт не найден", 404)
        entries = rows(
            c,
            """SELECT e.*,o.signature FROM entries e LEFT JOIN originals o ON o.entry=e.id
         WHERE e.name=? AND e.batch=? ORDER BY e.id""",
            n,
            batch,
        )
        edited = [e for e in entries if signature(e) != e["signature"]]
        digest = s.digest(json.dumps([n, batch, entries], sort_keys=True))
        if not d.confirm:
            return {"confirm": digest, "count": len(entries), "edited": edited}
        if d.confirm != digest or (edited and not d.edits):
            s.error("Проверьте изменённые записи ещё раз", 409)
        if d.edits == "keep":
            c.executemany(
                "UPDATE entries SET batch=NULL WHERE id=?", [(e["id"],) for e in edited]
            )
            c.executemany(
                "DELETE FROM originals WHERE entry=?", [(e["id"],) for e in edited]
            )
        deleted = c.execute(
            "DELETE FROM entries WHERE name=? AND batch=?", (n, batch)
        ).rowcount
        c.execute("DELETE FROM imports WHERE owner=? AND batch=?", (n, batch))
        c.execute("DELETE FROM batches WHERE name=? AND fingerprint=?", (n, batch))
        event(c, n, "journal.undo")
        return {"deleted": deleted}


def existing_hold(c, n, d):
    key = str(d.key)
    fp = tg.fingerprint(d)
    prior = c.execute("SELECT * FROM holds WHERE owner=? AND k=?", (n, key)).fetchone()
    if prior:
        if (
            prior["state"] != "waiting"
            or prior["fingerprint"] != fp
            or prior["expires"] <= s.now()
        ):
            s.error("Заявка закрыта или изменена", 409)
        return prior["id"]


def hold(c, n, d, reason, ready):
    # Caller replays existing requests before checking the new preview.
    key = str(d.key)
    fp = tg.fingerprint(d)
    if reason:
        pid = uuid.uuid4().hex
        c.execute(
            "INSERT INTO holds VALUES(?,?,?,?,?,?,?,?,?,'waiting')",
            (
                pid,
                n,
                key,
                fp,
                d.recipient,
                d.amount,
                d.note,
                ready,
                max(s.now() + 900, ready + 120),
            ),
        )
        return pid


@router.get("/api/holds")
def pending(req: Request):
    with s.db() as c:
        now = s.now()
        items = rows(
            c,
            """SELECT h.id,h.recipient,h.amount,h.note,h.ready,h.expires,
              r.k IS NOT NULL AS is_return FROM holds h
              LEFT JOIN transfer_returns r ON r.owner=h.owner AND r.k=h.k
              WHERE h.owner=? AND h.state='waiting' AND h.expires>? ORDER BY h.ready""",
            s.user(c, req),
            now,
        )
        for item in items:
            item["is_return"] = bool(item["is_return"])
        return {"now": now, "items": items}


@router.get("/api/wallets/{wallet}/timeline")
def timeline(req: Request, wallet: int):
    """Local wallet statement. rowid orders movements within the same second."""
    with s.db() as c:
        owner = s.user(c, req)
        if not 0 < wallet < 2**63:
            s.error("Кошелёк недоступен", 404)
        account = c.execute(
            "SELECT title,opening FROM wallets WHERE owner=? AND id=?", (owner, wallet)
        ).fetchone()
        if not account:
            s.error("Кошелёк недоступен", 404)
        movements = rows(
            c,
            """SELECT m.k id,m.at,CASE WHEN m.src=? THEN -m.amount ELSE m.amount END delta,w.title peer
            FROM moves m JOIN wallets w ON w.id=CASE WHEN m.src=? THEN m.dst ELSE m.src END
            WHERE m.owner=? AND w.owner=? AND (m.src=? OR m.dst=?)
            ORDER BY m.at DESC,m.rowid DESC LIMIT 501""",
            wallet,
            wallet,
            owner,
            owner,
            wallet,
            wallet,
        )
        balance = c.execute(
            "SELECT balance FROM balances WHERE owner=? AND id=?", (owner, wallet)
        ).fetchone()[0]
        for movement in movements[:500]:
            movement["balance"] = balance
            balance -= movement["delta"]
        return {
            "title": account["title"],
            "initial": balance,
            "items": movements[:500][::-1],
            "limited": len(movements) > 500,
        }
