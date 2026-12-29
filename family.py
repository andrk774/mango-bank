"""Invite-only household journals. A new invite always has its own opaque id."""

import datetime as dt
import json
import re
import uuid
from typing import Literal

from fastapi import APIRouter, Query, Request
from pydantic import Field

import store as s
from controls import Input, event, require_fresh, rows

router = APIRouter(prefix="/api/families")
INVITE_LIFETIME = 7 * 86400


def new_id():
    return uuid.uuid4().hex


def today():
    return dt.datetime.fromtimestamp(s.now(), dt.UTC).date().isoformat()


def attendees(c, fid):
    return rows(
        c,
        """SELECT a.id,a.member,coalesce(x.alias,a.member) display_name,
               coalesce(t.since,'') since,coalesce(t.until_day,'') until_day
               FROM family_access a LEFT JOIN family_scopes t ON a.id=t.invitation
               LEFT JOIN family_aliases x ON x.family=a.family AND x.member=a.member
               WHERE a.family=? AND a.accepted IS NOT NULL AND (coalesce(t.until_day,'')='' OR t.until_day>=?)
               ORDER BY a.id""",
        fid,
        today(),
    )


def access(c, name, fid, *, owner_only=False, write=False, day=None):
    row = c.execute(
        """SELECT f.* FROM families f WHERE f.id=? AND
      (owner=? OR (?=0 AND EXISTS(
        SELECT 1 FROM family_access a WHERE a.family=f.id AND a.member=? AND a.accepted IS NOT NULL)))""",
        (fid, name, owner_only, name),
    ).fetchone()
    if not row:
        s.error("Семейный журнал недоступен", 404)
    result = dict(row)
    result.update(
        since="",
        until_day="",
        read_only=False,
        archived=bool(
            c.execute("SELECT 1 FROM family_archive WHERE family=?", (fid,)).fetchone()
        ),
    )
    if name != row["owner"]:
        scope = c.execute(
            """SELECT t.since,t.until_day,t.read_only FROM family_access a
              JOIN family_scopes t ON t.invitation=a.id WHERE a.family=? AND a.member=?""",
            (fid, name),
        ).fetchone()
        if scope:
            result.update(dict(scope))
            if scope["until_day"] and scope["until_day"] < today():
                s.error("Семейный журнал недоступен", 404)
    if write and (
        result["archived"] or result["read_only"] or (day and day < result["since"])
    ):
        s.error("В этом журнале или периоде доступно только чтение", 403)
    return result


class NewFamily(Input):
    title: str = Field(min_length=1, max_length=48, pattern=r"^[^\x00-\x1f]+$")


@router.get("")
def overview(req: Request):
    with s.db() as c:
        n = s.user(c, req)
        return {
            "journals": rows(
                c,
                """SELECT f.id,f.owner,f.title FROM families f
             LEFT JOIN family_access a ON a.family=f.id AND a.member=?
             LEFT JOIN family_scopes t ON t.invitation=a.id
             WHERE f.owner=? OR (a.accepted IS NOT NULL AND (coalesce(t.until_day,'')='' OR t.until_day>=?)) ORDER BY f.created""",
                n,
                n,
                today(),
            ),
            "blocked": [
                r[0]
                for r in c.execute(
                    "SELECT owner FROM family_blocks WHERE member=?", (n,)
                )
            ],
            "invites": rows(
                c,
                """SELECT a.id,f.title,f.owner,a.expires,t.since,t.until_day,t.read_only FROM family_access a
             LEFT JOIN family_scopes t ON t.invitation=a.id
             JOIN families f ON f.id=a.family WHERE a.member=? AND a.accepted IS NULL
             AND a.expires>? ORDER BY a.expires""",
                n,
                s.now(),
            ),
        }


@router.post("")
def create(req: Request, d: NewFamily):
    with s.db(True) as c:
        n = s.user(c, req)
        fid = new_id()
        if not c.execute(
            "INSERT INTO families VALUES(?,?,?,?) ON CONFLICT(owner) DO NOTHING",
            (fid, n, d.title, s.now()),
        ).rowcount:
            s.error("У вас уже есть свой семейный журнал", 409)
        event(c, n, "family.create", fid)
        return {"id": fid}


@router.get("/{fid}")
def journal(
    req: Request,
    fid: str,
    page: int = Query(0, ge=0, le=1000000),
    author: str = Query("", max_length=40),
    category: str = Query("", max_length=32),
):
    with s.db() as c:
        n = s.user(c, req)
        f = access(c, n, fid)
        readers = attendees(c, fid)
        offer = c.execute(
            """SELECT h.invitation FROM family_handover h JOIN family_access a ON a.id=h.invitation
            WHERE h.family=? AND h.expires>? AND (a.member=? OR ?=?)""",
            (fid, s.now(), n, n, f["owner"]),
        ).fetchone()
        query = """ FROM family_entries e LEFT JOIN family_aliases x ON e.family=x.family AND e.author=x.member
         WHERE e.family=? AND e.day>=? AND (?='' OR coalesce(x.alias,e.author)=?) AND (?='' OR e.category=?)"""
        args = (fid, f["since"], author, author, category, category)
        entries = rows(
            c,
            """SELECT e.id,coalesce(x.alias,e.author) author,e.author=? mine,e.day,e.title,e.category,e.amount"""
            + query
            + " ORDER BY e.day DESC,e.id DESC LIMIT 51 OFFSET ?",
            n,
            *args,
            page * 50,
        )
        total = c.execute("SELECT coalesce(sum(amount),0)" + query, args).fetchone()[0]
        members = (
            rows(
                c,
                """SELECT a.id,a.member,a.accepted,a.expires,t.since,t.until_day,t.read_only
              FROM family_access a LEFT JOIN family_scopes t ON a.id=t.invitation
              WHERE family=? AND (accepted IS NOT NULL OR expires>?) ORDER BY member""",
                fid,
                s.now(),
            )
            if n == f["owner"]
            else []
        )
        return {
            "id": fid,
            "title": f["title"],
            "owner": f["owner"],
            "offer": offer[0] if offer else None,
            "members": members,
            "since": f["since"],
            "until_day": f["until_day"],
            "archived": f["archived"],
            "read_only": bool(f["read_only"] or f["archived"]),
            "readers": [
                {"name": r["display_name"], "since": r["since"]} for r in readers
            ],
            "audience": s.digest(json.dumps(readers)),
            "balance": total,
            "entries": entries[:50],
            "more": len(entries) > 50,
        }


class Invite(Input):
    since: dt.date | None = None
    until: dt.date | None = None
    read_only: bool = Field(default=False, strict=True)

    def check(self):
        if self.until and (
            self.until.isoformat() < today() or (self.since and self.since > self.until)
        ):
            s.error("Проверьте срок доступа")

    login: str = Field(pattern="^[a-z][a-z0-9_.-]{1,39}$")


@router.post("/{fid}/visibility")
def visibility(req: Request, fid: str, d: Invite):
    with s.db() as c:
        access(c, s.user(c, req), fid, owner_only=True, write=True)
        d.check()
        count = c.execute(
            "SELECT count(*) FROM family_entries WHERE family=? AND day>=?",
            (fid, str(d.since or "")),
        ).fetchone()[0]
        return {
            "count": count,
            "since": d.since,
            "until": d.until,
            "read_only": d.read_only,
        }


@router.post("/{fid}/invite")
def invite(req: Request, fid: str, d: Invite):
    with s.db(True) as c:
        n = s.user(c, req)
        access(c, n, fid, owner_only=True, write=True)
        require_fresh(c, req)
        d.check()
        if c.execute(
            "SELECT 1 FROM family_blocks WHERE member=? AND owner=?", (d.login, n)
        ).fetchone():
            s.error("Приглашение недоступно", 409)
        c.execute(
            """DELETE FROM family_access WHERE family=? AND member=? AND id IN (
                 SELECT invitation FROM family_scopes WHERE until_day!='' AND until_day<?)""",
            (fid, d.login, today()),
        )
        if (
            n == d.login
            or not c.execute(
                """SELECT 1 FROM profiles a JOIN profiles b ON a.example=b.example
            WHERE a.name=? AND b.name=?""",
                (n, d.login),
            ).fetchone()
        ):
            s.error("Укажите другой логин из вашего контура")
        iid = new_id()
        now = s.now()
        if not c.execute(
            """INSERT INTO family_access VALUES(?,?,?,?,NULL)
            ON CONFLICT(family,member) DO UPDATE SET id=excluded.id,expires=excluded.expires
            WHERE family_access.accepted IS NULL AND family_access.expires<=?""",
            (
                iid,
                fid,
                d.login,
                min(
                    now + INVITE_LIFETIME,
                    int(
                        dt.datetime.combine(
                            d.until, dt.time.max, tzinfo=dt.UTC
                        ).timestamp()
                    )
                    + 1,
                )
                if d.until
                else now + INVITE_LIFETIME,
                now,
            ),
        ).rowcount:
            s.error("Пользователь уже приглашён или участвует в журнале", 409)
        c.execute(
            "INSERT OR REPLACE INTO family_scopes VALUES(?,?,?,?)",
            (iid, str(d.since or ""), str(d.until or ""), int(d.read_only)),
        )
        event(c, n, "family.invite", fid)
        return {"id": iid}


class Answer(Input):
    action: Literal["accept", "decline", "block"]


@router.post("/invitations/{iid}")
def answer(req: Request, iid: str, d: Answer):
    with s.db(True) as c:
        n = s.user(c, req)
        now = s.now()
        query = (
            "UPDATE family_access SET accepted=?"
            if d.action == "accept"
            else "DELETE FROM family_access"
        )
        args = (now,) if d.action == "accept" else ()
        row = c.execute(
            query
            + " WHERE id=? AND member=? AND accepted IS NULL AND expires>? RETURNING family",
            (*args, iid, n, now),
        ).fetchone()
        if not row:
            s.error("Приглашение недоступно или истекло", 404)
        if d.action == "block":
            c.execute(
                "INSERT OR IGNORE INTO family_blocks SELECT ?,owner FROM families WHERE id=?",
                (n, row["family"]),
            )
        event(c, n, "family." + d.action, row["family"])
        return {"id": row["family"]}


@router.post("/{fid}/remove/{iid}")
def remove(req: Request, fid: str, iid: str):
    with s.db(True) as c:
        n = s.user(c, req)
        access(c, n, fid, owner_only=True)
        if not c.execute(
            "DELETE FROM family_access WHERE id=? AND family=?", (iid, fid)
        ).rowcount:
            s.error("Участник не найден", 404)
        event(c, n, "family.revoke", fid)
        return {"ok": True}


class Alias(Input):
    alias: str = Field(max_length=30, pattern=r"^[^\x00-\x1f]*$")


@router.post("/{fid}/alias")
def set_alias(req: Request, fid: str, d: Alias):
    with s.db(True) as c:
        n = s.user(c, req)
        f = access(c, n, fid, write=True)
        if n == f["owner"]:
            s.error("Логин владельца виден участникам")
        c.execute("DELETE FROM family_aliases WHERE family=? AND member=?", (fid, n))
        if d.alias:
            if (
                re.fullmatch("[a-z][a-z0-9_.-]{1,39}", d.alias.strip())
                or d.alias != d.alias.strip()
            ):
                s.error(
                    "Псевдоним не должен выглядеть как логин. Используйте заглавную букву или кириллицу",
                    409,
                )
            if c.execute(
                "SELECT 1 FROM family_aliases WHERE family=? AND alias=?",
                (fid, d.alias),
            ).fetchone():
                s.error("Псевдоним занят", 409)
            c.execute("INSERT INTO family_aliases VALUES(?,?,?)", (fid, n, d.alias))
        return {"ok": True}


@router.post("/unblock/{login}")
def unblock(req: Request, login: str):
    with s.db(True) as c:
        c.execute(
            "DELETE FROM family_blocks WHERE member=? AND owner=?",
            (s.user(c, req), login),
        )
        return {"ok": True}


@router.post("/{fid}/archive")
def archive(req: Request, fid: str):
    with s.db(True) as c:
        n = s.user(c, req)
        access(c, n, fid, owner_only=True, write=True)
        require_fresh(c, req)
        c.execute("DELETE FROM family_handover WHERE family=?", (fid,))
        c.execute("INSERT INTO family_archive VALUES(?,?)", (fid, s.now()))
        c.execute(
            "DELETE FROM family_access WHERE family=? AND accepted IS NULL", (fid,)
        )
        event(c, n, "family.archive", fid)
        return {"ok": True}


class Leave(Input):
    redact: bool = Field(False, strict=True)


@router.post("/{fid}/leave")
def leave(req: Request, fid: str, d: Leave | None = None):
    with s.db(True) as c:
        n = s.user(c, req)
        if not c.execute(
            "DELETE FROM family_access WHERE family=? AND member=? AND accepted IS NOT NULL",
            (fid, n),
        ).rowcount:
            s.error("Участие не найдено", 404)
        if d is not None and d.redact:
            c.execute(
                "UPDATE family_entries SET title='Семейная операция' WHERE family=? AND author=?",
                (fid, n),
            )
        event(c, n, "family.leave", fid)
        return {"ok": True}


class SharedEntry(Input):
    audience: str | None = Field(None, max_length=64)
    key: uuid.UUID
    day: dt.date
    title: str = Field(min_length=1, max_length=80, pattern=r"^[^\x00-\x1f]+$")
    category: str = Field(min_length=1, max_length=32, pattern=r"^[^\x00-\x1f]+$")
    amount: int = Field(strict=True, ge=-1000000000, le=1000000000)


@router.post("/{fid}/entries")
def add(req: Request, fid: str, d: SharedEntry):
    with s.db(True) as c:
        n = s.user(c, req)
        access(c, n, fid, write=True, day=d.day.isoformat())
        if d.audience != s.digest(json.dumps(attendees(c, fid))):
            s.error(
                "Состав участников изменился. Откройте журнал и проверьте получателей заново",
                409,
            )
        if d.amount == 0:
            s.error("Укажите ненулевую сумму")
        args = (fid, n, str(d.key))
        fields = (d.day.isoformat(), d.title, d.category, d.amount)
        old = c.execute(
            "SELECT id,day,title,category,amount FROM family_entries WHERE family=? AND author=? AND k=?",
            args,
        ).fetchone()
        if old:
            if old[1:] != fields:
                s.error("Условия изменены", 409)
            return {"id": old[0]}
        rid = c.execute(
            "INSERT INTO family_entries(family,author,k,day,title,category,amount) VALUES(?,?,?,?,?,?,?)",
            args + fields,
        ).lastrowid
        return {"id": rid}


@router.post("/{fid}/entries/{eid}/delete")
def delete(req: Request, fid: str, eid: int):
    with s.db(True) as c:
        n = s.user(c, req)
        f = access(c, n, fid, write=True)
        if not c.execute(
            "DELETE FROM family_entries WHERE family=? AND author=? AND id=? AND day>=?",
            (fid, n, eid, f["since"]),
        ).rowcount:
            s.error("Своя запись не найдена", 404)
        return {"ok": True}


class Handover(Input):
    action: Literal["offer", "cancel", "accept", "decline"]
    invitation: str = Field(pattern=r"^[0-9a-f]{32}$")


@router.post("/{fid}/handover")
def handover(req: Request, fid: str, d: Handover):
    with s.db(True) as c:
        n = s.user(c, req)
        owner_action = d.action in ("offer", "cancel")
        f = access(c, n, fid, owner_only=owner_action, write=True)
        require_fresh(c, req)
        row = c.execute(
            """SELECT a.member, h.expires FROM family_access a
            LEFT JOIN family_handover h ON h.invitation=a.id
            WHERE a.family=? AND a.id=? AND a.accepted IS NOT NULL""",
            (fid, d.invitation),
        ).fetchone()
        if (
            not row
            or (not owner_action and row["member"] != n)
            or (d.action != "offer" and (row["expires"] or 0) <= s.now())
        ):
            s.error("Передача недоступна", 404)
        member = row["member"]
        if d.action in ("offer", "accept"):
            target = access(c, member, fid)
            if (
                target["since"]
                or target["read_only"]
                or target["until_day"]
                or c.execute(
                    "SELECT 1 FROM families WHERE owner=?", (member,)
                ).fetchone()
                or c.execute(
                    "SELECT 1 FROM family_aliases WHERE family=? AND member=?",
                    (fid, member),
                ).fetchone()
            ):
                s.error(
                    "Нужен участник без ограничений, псевдонима и своего журнала", 409
                )
        c.execute("DELETE FROM family_handover WHERE family=?", (fid,))
        if d.action == "offer":
            c.execute(
                "INSERT INTO family_handover VALUES(?,?,?)",
                (fid, d.invitation, s.now() + 86400),
            )
        elif d.action == "accept":
            c.execute(
                "DELETE FROM family_access WHERE family=? AND (accepted IS NULL OR member=?)",
                (fid, n),
            )
            c.execute("UPDATE families SET owner=? WHERE id=?", (n, fid))
            c.execute(
                "INSERT INTO family_access VALUES(?,?,?,?,?)",
                (new_id(), fid, f["owner"], 0, s.now()),
            )
        event(c, n, "family.handover." + d.action, fid)
        return {"ok": True}
