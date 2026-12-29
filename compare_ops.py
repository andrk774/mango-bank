"""Local Compare partner onboarding, campaign measurements and safety signals."""

import datetime as dt
import re
import secrets
from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import Field, StrictBool

import compare
import controls as ctl
import store as s

router = APIRouter(prefix="/api/compare/ops")
DAY = 86400
WINDOW = 1800
PROBE_AMOUNT = 10_000_000
PROBE_MONTHS = 12

SCHEMA = """
CREATE TABLE IF NOT EXISTS mc_partners(
    provider TEXT PRIMARY KEY, merchant TEXT NOT NULL REFERENCES profiles,
    revision TEXT NOT NULL, tariff TEXT NOT NULL, reviewed INTEGER NOT NULL,
    tested INTEGER, test_total INTEGER, receipt TEXT);
CREATE TABLE IF NOT EXISTS mc_campaigns(
    code TEXT PRIMARY KEY, provider TEXT NOT NULL,
    merchant TEXT NOT NULL REFERENCES profiles, revision TEXT NOT NULL,
    title TEXT NOT NULL, material TEXT NOT NULL, cost INTEGER NOT NULL,
    ends TEXT NOT NULL, manager TEXT NOT NULL REFERENCES profiles,
    created INTEGER NOT NULL, stopped INTEGER, request_id TEXT NOT NULL,
    UNIQUE(manager,request_id));
CREATE INDEX IF NOT EXISTS mc_owner ON mc_campaigns(merchant,created);
CREATE INDEX IF NOT EXISTS mc_active ON mc_campaigns(ends) WHERE stopped IS NULL;
CREATE INDEX IF NOT EXISTS mc_origin ON compare_sessions(source, created);
CREATE TABLE IF NOT EXISTS mc_browser(
    owner TEXT PRIMARY KEY REFERENCES profiles, marker TEXT NOT NULL, seen INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS mc_browser_seen ON mc_browser(seen);
CREATE TABLE IF NOT EXISTS mc_changes(
    session TEXT PRIMARY KEY REFERENCES sessions(hash) ON DELETE CASCADE, changed INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS mc_changes_at ON mc_changes(changed);
CREATE TABLE IF NOT EXISTS mc_signals(at INTEGER NOT NULL, lag INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS mc_recent_signals ON mc_signals(at);
CREATE UNIQUE INDEX IF NOT EXISTS mc_check ON mc_signals(lag) WHERE lag=-1;
"""


def remember_login(req, response, raw):
    """A pseudonymous cookie is a hint, never a credential or an approval."""
    cookie = "__Host-mgb_browser" if s.SECURE else "mgb_browser"
    tag = req.cookies.get(cookie, "")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{43}", tag):
        tag = s.token()
    at = s.now()
    signature = s.digest(raw)
    with s.db(True) as c:
        who = c.execute(
            "SELECT name FROM sessions WHERE hash=?", (signature,)
        ).fetchone()
        if not who:
            s.error("Повторите вход", 401)
        name = who[0]
        marker = s.digest(name + ":" + tag)
        previous = c.execute(
            "SELECT marker,seen FROM mc_browser WHERE owner=?", (name,)
        ).fetchone()
        if previous and previous[0] != marker and 0 <= at - previous[1] <= 90 * DAY:
            c.execute("INSERT INTO mc_changes VALUES(?,?)", (signature, at))
        c.execute("INSERT OR REPLACE INTO mc_browser VALUES(?,?,?)", (name, marker, at))
    response.set_cookie(
        cookie,
        tag,
        max_age=90 * DAY,
        httponly=True,
        secure=s.SECURE,
        samesite="lax",
        path="/",
    )


def emit(c, at, lag):
    # A single synthetic record (-1) exercises the same log without storing
    # a new row each tick or treating idle hours as lost security events.
    c.execute("INSERT OR REPLACE INTO mc_signals VALUES(?,?)", (at, lag))


def correlate(c, req, owner, at):
    """Run only for a new transfer put on hold by transfer_guard."""
    changed = c.execute(
        """SELECT m.changed FROM mc_changes m JOIN sessions s ON s.hash=m.session
        WHERE m.session=? AND s.name=? AND m.changed BETWEEN ? AND ?""",
        (s.digest(req.cookies.get(s.COOKIE, "")), owner, at - WINDOW, at),
    ).fetchone()
    if changed:
        emit(c, at, at - changed[0])
        c.execute(
            "INSERT INTO notices(owner,kind,ref,at) VALUES(?,'compare_device','',?)",
            (owner, at),
        )


def maintenance(c):
    now = s.now()
    emit(c, now, -1)
    c.execute("DELETE FROM mc_signals WHERE at<?", (now - 30 * DAY,))
    c.execute("DELETE FROM mc_browser WHERE seen<?", (now - 90 * DAY,))
    c.execute("DELETE FROM mc_changes WHERE changed<?", (now - WINDOW,))


def status(c):
    at = s.now()
    last = c.execute("SELECT at FROM mc_signals WHERE lag=-1").fetchone()
    return {
        "last": last[0] if last else None,
        "stale": not last or not 0 <= at - last[0] <= 180,
        "signals": ctl.rows(
            c,
            """SELECT at,lag FROM mc_signals
            WHERE lag >= 0 AND at BETWEEN ? AND ? ORDER BY at DESC LIMIT 20""",
            at - 30 * DAY,
            at,
        ),
    }


@router.get("/pulse")
def pulse(req: Request):
    with s.db() as c:
        ctl.require(c, s.user(c, req), "ops")
        return status(c)


def today():
    return dt.datetime.fromtimestamp(s.now(), dt.UTC).date()


def active(c):
    """Only fields approved for the public advertisement block."""
    return ctl.rows(
        c,
        """
        SELECT a.code,a.provider,a.title,a.material,a.ends
        FROM mc_campaigns a JOIN mc_partners p
          ON a.provider=p.provider AND a.revision=p.revision AND a.merchant=p.merchant
        JOIN profiles u ON u.name=p.merchant AND u.merchant=1
        WHERE a.stopped IS NULL AND a.ends>=? AND p.tested IS NOT NULL AND p.tariff=?
        ORDER BY a.created DESC,a.code""",
        today().isoformat(),
        compare.TARIFF,
    )


def manager(c, req):
    name = s.user(c, req)
    ctl.require(c, name, "manager")
    ctl.require_fresh(c, req)
    return name


Revision = Annotated[str, Field(pattern=r"^[a-f0-9]{24}$")]


class Review(ctl.Input):
    provider: compare.Provider
    merchant: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,39}$")
    tariff: str = Field(min_length=1, max_length=40)
    approved: StrictBool


@router.post("/review")
def review(req: Request, d: Review):
    with s.db(True) as c:
        name = manager(c, req)
        p = s.profile(c, d.merchant)
        if not p or not p["merchant"]:
            s.error("Проверьте логин владельца магазина")
        if not d.approved or d.tariff != compare.TARIFF:
            s.error("Подтвердите актуальную версию условий", 409)
        rev = secrets.token_hex(12)
        if not c.execute(
            """INSERT OR IGNORE INTO mc_partners
            (provider,merchant,tariff,reviewed,revision) VALUES(?,?,?,?,?)""",
            (d.provider, d.merchant, d.tariff, s.now(), rev),
        ).rowcount:
            s.error("Партнёр уже подключается. Обновите данные", 409)
        ctl.event(c, name, "compare.review", d.provider, "demo")
        return {"revision": rev}


class Partner(ctl.Input):
    provider: compare.Provider
    revision: Revision


def current(c, d):
    p = c.execute(
        """SELECT * FROM mc_partners WHERE provider=? AND revision=?""",
        (d.provider, d.revision),
    ).fetchone()
    if not p:
        s.error("Подключение изменилось. Обновите данные", 409)
    return p


@router.post("/probe")
def probe(req: Request, d: Partner):
    """The test quote is kept outside customer sessions and all payment tables."""
    with s.db(True) as c:
        name = manager(c, req)
        p = current(c, d)
        if p["tariff"] != compare.TARIFF or not s.profile(c, p["merchant"])["merchant"]:
            s.error("Подключите партнёра заново после изменения условий", 409)
        if p["receipt"]:
            return {"receipt": p["receipt"], "total": p["test_total"]}
        quote = next(
            (
                x
                for x in compare.calculate("loan", PROBE_AMOUNT, PROBE_MONTHS)
                if x["provider"] == d.provider
            ),
            None,
        )
        if not quote or quote["without"] < PROBE_AMOUNT:
            s.error("Тестовый расчёт по тарифу недоступен", 409)
        receipt = secrets.token_hex(8)
        c.execute(
            """UPDATE mc_partners SET tested=?, receipt=?, test_total=?
                  WHERE provider=?""",
            (s.now(), receipt, quote["without"], d.provider),
        )
        ctl.event(c, name, "compare.probe", d.provider, "demo")
        return {"receipt": receipt, "total": quote["without"]}


@router.post("/disconnect")
def disconnect(req: Request, d: Partner):
    with s.db(True) as c:
        name = manager(c, req)
        current(c, d)
        c.execute(
            """UPDATE mc_campaigns SET stopped=? WHERE provider=?
                   AND stopped IS NULL""",
            (s.now(), d.provider),
        )
        c.execute("DELETE FROM mc_partners WHERE provider=?", (d.provider,))
        ctl.event(c, name, "compare.disconnect", d.provider, "demo")
        return {"ok": True}


class Campaign(Partner):
    title: str = Field(min_length=1, max_length=60)
    material: str = Field(min_length=1, max_length=180)
    ends: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    cost: int = Field(strict=True, ge=0, le=1_000_000_000)
    approved: StrictBool
    request_id: str = Field(pattern=r"^[a-f0-9]{32}$")


@router.post("/campaign")
def publish(req: Request, d: Campaign):
    with s.db(True) as c:
        name = manager(c, req)
        p = current(c, d)
        if (
            not d.approved
            or not p["tested"]
            or p["tariff"] != compare.TARIFF
            or not s.profile(c, p["merchant"])["merchant"]
        ):
            s.error("Проверьте согласование и тестовую заявку", 409)
        fields = (
            d.provider,
            d.revision,
            s.clean(d.title, 60),
            s.clean(d.material, 180),
            d.cost,
            d.ends,
        )
        old = c.execute(
            """SELECT code,provider,revision,title,material,cost,ends
            FROM mc_campaigns WHERE manager=? AND request_id=?""",
            (name, d.request_id),
        ).fetchone()
        if old:
            if old[1:] != fields:
                s.error("Идентификатор уже использован для другой кампании", 409)
            return {"code": old[0]}
        if not 0 <= (dt.date.fromisoformat(d.ends) - today()).days <= 366:
            s.error("Срок действия должен быть в пределах следующего года")
        if len(active(c)) >= 12:
            s.error("Сначала остановите одну из 12 активных кампаний", 409)
        code = "mc-" + secrets.token_hex(6)
        c.execute(
            """INSERT INTO mc_campaigns(code,provider,revision,title,material,cost,
            ends,manager,merchant,created,request_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (code, *fields, name, p["merchant"], s.now(), d.request_id),
        )
        ctl.event(c, name, "compare.publish", code, "demo")
        return {"code": code}


class Stop(ctl.Input):
    code: str = Field(pattern=r"^mc-[a-f0-9]{12}$")


@router.post("/stop")
def stop(req: Request, d: Stop):
    with s.db(True) as c:
        name = manager(c, req)
        if not c.execute(
            """UPDATE mc_campaigns SET stopped=? WHERE code=? AND
                       stopped IS NULL""",
            (s.now(), d.code),
        ).rowcount:
            s.error("Кампания не найдена или уже остановлена", 409)
        ctl.event(c, name, "compare.stop", d.code, "demo")
        return {"ok": True}


def campaigns(c, name, is_manager):
    """Acquisition is attributed once, to the first comparison in this product.

    Use the rowid tie-break when several comparisons were recorded in one second.
    A complete observation window avoids counting immature cohorts as lost.
    """
    reports = ctl.rows(
        c,
        """
       WITH visible AS (
          SELECT a.* FROM mc_campaigns a
          WHERE ?1 OR (a.merchant=?2 AND EXISTS (
              SELECT 1 FROM mc_partners p WHERE p.provider=a.provider AND
                p.merchant=a.merchant AND p.revision=a.revision AND p.tested IS NOT NULL))
          ORDER BY (a.stopped IS NULL AND a.ends>=?3) DESC,a.created DESC,a.code LIMIT 100
       ), entries AS (
          SELECT a.code,s.owner,s.created,
            EXISTS(SELECT 1 FROM compare_choices x
              WHERE x.session_id=s.id AND x.provider=a.provider) AS selected,
            s.rowid=(SELECT z.rowid FROM compare_sessions z WHERE z.owner=s.owner
                     ORDER BY z.created,z.rowid LIMIT 1) AS first
          FROM visible a JOIN compare_sessions s ON s.source=a.code
       ), totals AS (
          SELECT code, count(*) AS sessions,count(DISTINCT owner) AS visitors,
            sum(selected) AS choices, sum(first) AS acquired,
            sum(first AND created<=?4) AS mature,
            sum(first AND created<=?4 AND EXISTS(
                SELECT 1 FROM compare_sessions r
                 WHERE r.owner=e.owner AND r.created>=e.created+30*86400
                   AND r.created<e.created+37*86400)) AS returned
          FROM entries e GROUP BY code
       )
       SELECT a.code,a.provider,a.title,a.material,a.ends,a.cost,a.manager,a.created,
              a.stopped,a.merchant,t.sessions,t.visitors,t.choices,t.acquired,t.mature,t.returned
       FROM visible a LEFT JOIN totals t ON t.code=a.code
       ORDER BY (a.stopped IS NULL AND a.ends>=?3) DESC,a.created DESC,a.code""",
        is_manager,
        name,
        today().isoformat(),
        s.now() - 37 * DAY,
    )
    live = {a["code"] for a in active(c)}
    result = []
    for r in reports:
        public = {k: r[k] for k in ("code", "title", "material", "provider", "ends")}
        public["live"] = r["code"] in live
        public["provider_title"] = compare.PROVIDERS.get(r["provider"], r["provider"])
        if is_manager:
            public.update(
                manager=r["manager"],
                merchant=r["merchant"],
                cost=r["cost"],
                created=r["created"],
                stopped=r["stopped"],
            )
        if is_manager or (r["visitors"] or 0) >= 3:
            stats = {k: r[k] or 0 for k in ("sessions", "choices", "visitors")}
            if is_manager:
                acquired = r["acquired"] or 0
                stats.update(
                    acquired=acquired,
                    mature=r["mature"] or 0,
                    returned=r["returned"] or 0,
                    cac=(r["cost"] + acquired // 2) // acquired if acquired else None,
                )
            public["metrics"] = stats
        result.append(public)
    return result


def providers(c):
    samples = {
        offer["provider"]: offer
        for offer in compare.calculate("loan", PROBE_AMOUNT, PROBE_MONTHS)
    }
    details = {r["provider"]: dict(r) for r in c.execute("SELECT * FROM mc_partners")}
    activity = {
        r["provider"]: dict(r)
        for r in c.execute(
            """SELECT provider,
          count(*) AS choices,max(created) AS last_choice,
          sum(created>=?) AS recent FROM compare_choices GROUP BY provider""",
            (s.now() - 30 * DAY,),
        )
    }
    return [
        {
            "provider": k,
            "title": v,
            "sample": samples.get(k),
            "onboarding": details.get(k),
            "activity": activity.get(k),
        }
        for k, v in compare.PROVIDERS.items()
    ]


@router.get("")
def overview(req: Request):
    with s.db() as c:
        n = s.user(c, req)
        curator = ctl.has(c, n, "manager")
        ops = ctl.has(c, n, "ops")
        merchant = bool(s.profile(c, n)["merchant"])
        if not (curator or ops or merchant):
            s.error("Нет доступа к отчётам партнёров", 403)
        result = {}
        if ops:
            result["monitor"] = status(c)
        if curator:
            result.update(
                providers=providers(c),
                tariff=compare.TARIFF,
                updated=compare.AS_OF,
                today=today().isoformat(),
            )
        if curator or merchant:
            result["campaigns"] = campaigns(c, n, curator)
        return result
