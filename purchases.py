"""Optional owner-only reminders. These tables have no payment authority."""

import datetime as dt
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import Field

import controls as ctl
import store as s

SCHEMA = """
CREATE TABLE IF NOT EXISTS purchase_notes(
 entry INTEGER PRIMARY KEY REFERENCES entries(id) ON DELETE CASCADE,
 owner TEXT NOT NULL REFERENCES profiles, version INTEGER NOT NULL,
 warranty TEXT, remind TEXT, uses INTEGER NOT NULL, place TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS purchase_due ON purchase_notes(owner,remind);
CREATE TABLE IF NOT EXISTS wish_list(
 id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL REFERENCES profiles,
 title TEXT NOT NULL, amount INTEGER NOT NULL, review TEXT NOT NULL,
 UNIQUE(owner,title,amount,review));
CREATE INDEX IF NOT EXISTS wish_due ON wish_list(owner,review);
"""
router = APIRouter(prefix="/api/purchases")


def today():
    return dt.datetime.now(dt.UTC).date()


def due(c, owner):
    day = today().isoformat()
    return c.execute(
        """SELECT
      (SELECT count(*) FROM purchase_notes WHERE owner=? AND remind<=?)
      +(SELECT count(*) FROM wish_list WHERE owner=? AND review<=?)""",
        (owner, day, owner, day),
    ).fetchone()[0]


def clear_stale(c, entry, values):
    c.execute(
        """DELETE FROM purchase_notes WHERE entry=? AND (? >= 0 OR warranty<? OR remind<?)""",
        (entry, values["amount"], values["day"], values["day"]),
    )


class PurchaseNote(ctl.Input):
    version: int = Field(strict=True, ge=0)
    start: dt.date
    amount: int = Field(strict=True, lt=0)
    warranty: dt.date | None = None
    remind: dt.date | None = None
    uses: int = Field(strict=True, ge=0, le=100000)
    place: Literal["", "Квартира", "Дача", "Дом", "Студия", "Гараж"] = ""


class Wish(ctl.Input):
    title: str = Field(min_length=1, max_length=60)
    amount: int = Field(strict=True, gt=0, le=1_000_000_000)
    review: dt.date


@router.get("")
def list_purchases(req: Request):
    with s.db() as c:
        owner = s.user(c, req)
        rows = c.execute(
            """SELECT p.entry,p.version,p.place,p.uses,p.remind,p.warranty,e.title,e.day,e.amount
          FROM purchase_notes p JOIN entries e ON e.id=p.entry AND e.name=p.owner
          WHERE p.owner=? AND e.amount<0 ORDER BY p.remind IS NULL,p.remind,e.day DESC LIMIT 501""",
            (owner,),
        ).fetchall()
        holds = c.execute(
            "SELECT id,title,amount,review FROM wish_list WHERE owner=? ORDER BY review,id",
            (owner,),
        )
        return {
            "notes": [dict(r) for r in rows[:500]],
            "limited": len(rows) > 500,
            "wishes": [dict(r) for r in holds],
            "today": today(),
        }


@router.post("/entry/{entry}")
def annotate(req: Request, entry: int, d: PurchaseNote):
    if not 0 < entry < 2**63:
        s.error("Покупка не найдена", 404)
    if d.warranty and d.warranty < d.start:
        s.error("Окончание гарантии раньше покупки")
    if d.remind and (not d.warranty or not d.start <= d.remind <= d.warranty):
        s.error("Выберите напоминание в пределах гарантии")
    with s.db(True) as c:
        owner = s.user(c, req)
        row = c.execute(
            """SELECT e.day,e.amount,COALESCE(n.version,0) AS version FROM entries e
           LEFT JOIN purchase_notes n ON n.entry=e.id WHERE e.id=? AND e.name=? AND e.amount<0""",
            (entry, owner),
        ).fetchone()
        if not row:
            s.error("Покупка не найдена", 404)
        if (
            row["amount"] != d.amount
            or row["day"] != d.start.isoformat()
            or row["version"] != d.version
        ):
            s.error("Запись изменилась. Обновите список.", 409)
        c.execute(
            """INSERT INTO purchase_notes VALUES(?,?,?,?,?,?,?) ON CONFLICT(entry) DO UPDATE SET
           version=excluded.version,warranty=excluded.warranty,remind=excluded.remind,
           uses=excluded.uses,place=excluded.place""",
            (
                entry,
                owner,
                d.version + 1,
                d.warranty.isoformat() if d.warranty else None,
                d.remind.isoformat() if d.remind else None,
                d.uses,
                d.place,
            ),
        )
        return {"version": d.version + 1}


@router.post("/wish")
def delay(req: Request, d: Wish):
    name = d.title.strip()
    if not name or any(not k.isprintable() for k in name):
        s.error("Проверьте название")
    if d.review <= today():
        s.error("Нужна будущая дата")
    with s.db(True) as c:
        owner = s.user(c, req)
        values = (owner, name, d.amount, d.review.isoformat())
        prior = c.execute(
            "SELECT id FROM wish_list WHERE owner=? AND title=? AND amount=? AND review=?",
            values,
        ).fetchone()
        if prior:
            return {"id": prior[0]}
        if (
            c.execute(
                "SELECT count(*) FROM wish_list WHERE owner=?", (owner,)
            ).fetchone()[0]
            >= 100
        ):
            s.error("Удалите ненужные покупки. В списке уже 100 записей")
        return {
            "id": c.execute(
                "INSERT INTO wish_list(owner,title,amount,review) VALUES(?,?,?,?)",
                values,
            ).lastrowid
        }


@router.post("/wish/{wish}/remove")
def discard(req: Request, wish: int):
    with s.db(True) as c:
        owner = s.user(c, req)
        if (
            not 0 < wish < 2**63
            or not c.execute(
                "DELETE FROM wish_list WHERE id=? AND owner=?", (wish, owner)
            ).rowcount
        ):
            s.error("Запись не найдена", 404)
        return {"ok": True}
