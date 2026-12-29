"""Capabilities belonging to exactly one merchant. Changes require fresh owner login."""

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import Field

import controls as ctl
import store as s

router = APIRouter()
PROFILES = {
    "cashier": {"read", "issue", "fulfill"},
    "accountant": {"read", "export", "finance"},
}


def owner(c, req):
    actor = s.user(c, req)
    profile, _ = ctl.shop(c, actor, "read", req)
    if profile["name"] != actor:
        s.error("Доступно только владельцу выбранного магазина", 403)
    return actor


def assignments(c, shop, name):
    return [
        row[0]
        for row in c.execute(
            """SELECT f.id FROM flags f JOIN bills b ON b.id=f.bill
               WHERE b.name=? AND f.reviewer=? AND f.decision IN ('review','escalate')
               ORDER BY f.id""",
            (shop, name),
        )
    ]


@router.get("/api/shop/access")
def members(req: Request):
    with s.db() as c:
        shop = owner(c, req)
        matrix = {}
        for name, role, expires, ceiling in c.execute(
            """SELECT g.name,g.role,l.expires,l.ceiling FROM grants g
               JOIN grants r ON r.scope=g.scope AND r.name=g.name AND r.role='read'
               LEFT JOIN shop_limits l ON l.owner=g.scope AND l.name=g.name
               WHERE g.scope=? AND (l.expires IS NULL OR l.expires>?)
               ORDER BY g.name,g.role""",
            (shop, s.now()),
        ):
            if role in ctl.RIGHTS:
                matrix.setdefault(
                    name,
                    {
                        "rights": [],
                        "expires": expires,
                        "ceiling": ceiling,
                        "usage": {"check": None, "export": None},
                        "tasks": [],
                    },
                )["rights"].append(role)
        for name, role, at in c.execute(
            "SELECT name,role,at FROM shop_usage WHERE owner=?", (shop,)
        ):
            if name in matrix:
                matrix[name]["usage"][role] = at
        for name, member in matrix.items():
            member["tasks"] = assignments(c, shop, name)
        return matrix


class Staff(ctl.Input):
    name: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,39}$")


class Limits(Staff):
    expires: int | None = Field(default=None, strict=True, gt=0, le=253402300799)
    ceiling: int | None = Field(default=None, strict=True, gt=0, le=100000000)


@router.post("/api/shop/limits")
def limits(req: Request, d: Limits):
    with s.db(True) as c:
        shop = owner(c, req)
        ctl.require_fresh(c, req)
        if not ctl.has(c, d.name, "read", shop):
            s.error("Сначала предоставьте право просмотра", 409)
        if d.expires is not None and d.expires <= s.now():
            s.error("Окончание смены уже прошло")
        c.execute(
            """INSERT OR REPLACE INTO shop_limits(name,owner,expires,ceiling)
               VALUES(?,?,?,?)""",
            (d.name, shop, d.expires, d.ceiling),
        )
        c.execute("DELETE FROM sessions WHERE name=?", (d.name,))
        ctl.event(c, shop, "shop.limits", d.name + "/" + shop)
        return {"ok": True}


class Profile(Staff):
    profile: Literal["cashier", "accountant"]
    confirm: str = Field(default="", max_length=64)


@router.post("/api/shop/profile")
def profile(req: Request, d: Profile):
    with s.db(True) as c:
        shop = owner(c, req)
        ctl.require_fresh(c, req)
        if not c.execute(
            """SELECT 1 FROM profiles a JOIN profiles b ON b.name=?
                            WHERE a.name=? AND a.merchant=0 AND a.example=b.example""",
            (shop, d.name),
        ).fetchone():
            s.error("Выберите сотрудника этого контура")
        before = {
            row[0]
            for row in c.execute(
                "SELECT role FROM grants WHERE scope=? AND name=?", (shop, d.name)
            )
            if row[0] in ctl.RIGHTS
        }
        after = PROFILES[d.profile]
        pending = assignments(c, shop, d.name) if "check" in before - after else []
        token = s.digest(str((shop, d.name, d.profile, sorted(before), pending)))
        if not d.confirm:
            return {
                "add": sorted(after - before),
                "remove": sorted(before - after),
                "tasks": pending,
                "confirm": token,
            }
        if token != d.confirm:
            s.error("Список прав или дел изменился. Повторите проверку.", 409)
        for role in before - after:
            ctl.change(c, d.name, role, shop, False, actor=shop)
        if "read" not in before:
            ctl.change(c, d.name, "read", shop, True, actor=shop)
            before = set()
        for role in after - before - {"read"}:
            ctl.change(c, d.name, role, shop, True, actor=shop)
        return {"ok": True}
