import asyncio
import contextlib
import csv
import datetime as dt
import io
import json
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

import assistant
import bank_safety
import business
import client_services
import compare
import compare_control
import compare_ops
import connectors
import controls as ctl
import family
import handbook
import identity
import insights
import internet
import journal
import line_support
import operational_assurance
import operations
import payment_prefs
import payments
import personal
import planning
import planning_lab
import protection
import purchases
import services
import settlement
import shiftbook
import store as s
import study
import transfer_guard as tg
import transfer_schedules
import validation_lab
import workcases
from store import clean, profile
from transfers import Transfer, execute_transfer, party

BASE = Path(__file__).parent


@asynccontextmanager
async def lifespan(app):
    payments.validate_environment()
    s.setup()
    task = asyncio.create_task(settlement.worker())
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        await asyncio.to_thread(operational_assurance.flush_http, 1.0)


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
for routes in (
    bank_safety.router,
    client_services.router,
    internet.router,
    line_support.router,
    compare.router,
    identity.router,
    ctl.router,
    settlement.router,
    services.router,
    journal.router,
    personal.router,
    payment_prefs.router,
    business.router,
    connectors.router,
    operations.router,
    operational_assurance.router,
    planning.router,
    tg.router,
    transfer_schedules.router,
    study.router,
    protection.router,
    purchases.router,
    family.router,
    insights.router,
    assistant.router,
    planning_lab.router,
    shiftbook.router,
    validation_lab.router,
    workcases.router,
):
    app.include_router(routes)
app.include_router(compare_ops.router, dependencies=[Depends(compare.staff_network)])
app.include_router(
    compare_control.router, dependencies=[Depends(compare.staff_network)]
)
app.mount("/static", StaticFiles(directory=BASE / "public"), name="assets")


@app.middleware("http")
async def guard(req, call_next):
    if req.method not in ("GET", "HEAD"):
        headers = req.headers
        try:
            origin = headers.get("origin")
            valid = not origin or (
                urlsplit(origin).netloc.lower() == headers["host"].lower()
                and urlsplit(origin).scheme == ("https" if s.SECURE else "http")
            )
            size = int(headers["content-length"])
        except (KeyError, ValueError):
            valid = False
        if (
            not valid
            or (
                headers.get("x-mango") != "1"
                and not req.url.path.startswith("/hooks/yookassa/")
            )
            or "transfer-encoding" in headers
            or headers.get("sec-fetch-site") == "cross-site"
        ):
            return JSONResponse({"detail": "Запрос отклонён"}, 403)
        if not 0 <= size <= (4194304 if req.url.path == "/api/import" else 1048576):
            return JSONResponse({"detail": "Слишком большой запрос"}, 413)
    resp = await call_next(req)
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; object-src 'none'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'; style-src 'self'; connect-src 'self'"
    )
    return resp


app.middleware("http")(operational_assurance.observe)


@app.exception_handler(ValueError)
async def rejected(req, exc):
    return JSONResponse({"detail": "Проверьте формат данных"}, 400)


@app.exception_handler(RequestValidationError)
async def invalid(req, exc):
    return JSONResponse({"detail": "Проверьте длину и формат полей"}, 422)


@app.get("/")
def index():
    return FileResponse(BASE / "index.html")


@app.get("/health")
def health():
    with s.db() as c:
        c.execute("SELECT 1 FROM profiles LIMIT 1")
    return {"status": "ok", "version": handbook.VERSION}


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Input):
    name: str = Field(max_length=40)
    password: str = Field(max_length=128)


@app.post("/api/login")
def login(req: Request, d: Login, res: Response):
    raw = s.login(d.name.lower().strip(), d.password, req.client.host)
    compare_ops.remember_login(req, res, raw)
    s.cookie(res, raw)
    return {"ok": True}


@app.post("/api/logout")
def logout(req: Request, res: Response):
    with s.db(True) as c:
        c.execute(
            "DELETE FROM sessions WHERE hash=?",
            (s.digest(req.cookies.get(s.COOKIE, "")),),
        )
    res.delete_cookie(s.COOKIE, secure=s.SECURE)
    return {"ok": True}


def rows(c, sql, *args):
    return [dict(r) for r in c.execute(sql, args)]


def today():
    return dt.datetime.now(dt.UTC).date().isoformat()


def merchant(c, req, cap="read"):
    return ctl.shop(c, s.user(c, req), cap, req=req)[0]


def categories(c, table, name, month):
    return rows(
        c,
        f"SELECT category,-sum(amount) amount FROM {table} WHERE name=? AND substr(day,1,7)=? AND amount<0 GROUP BY category ORDER BY amount DESC",
        name,
        month,
    )


def period(raw):
    if not raw:
        return today()[:7]
    if dt.date.fromisoformat(raw + "-01").isoformat()[:7] != raw:
        s.error("Проверьте месяц")
    return raw


def public_bill(b):
    expires = b["created"] + payments.LINK_TTL
    result = {
        k: b[k]
        for k in (
            "id",
            "amount",
            "title",
            "mode",
            "gateway",
            "created",
            "status",
        )
    }
    result.update(url=None, can_open=False)
    if b["url"]:
        result["expires"] = expires
        result["domain"] = urlsplit(b["url"]).hostname
        result["can_open"] = b["status"] == "pending" and s.now() < expires
    return result


@app.get("/api/state")
def state(req: Request, month: str = ""):
    m = period(month)
    with s.db() as c:
        n = s.user(c, req)
        p = profile(c, n)
        owner, caps = ctl.shop(c, n, req=req)
        opts = payments.enabled(c, owner)
        contacts = rows(
            c,
            """SELECT name,label FROM profiles WHERE name<>? AND example=? AND
            (example=1 OR name IN (SELECT counterparty FROM ledger WHERE name=?)) ORDER BY label LIMIT 6""",
            n,
            p["example"],
            n,
        )
        safety_state = protection.status(c, n)
        safety_state.pop("now")
        return dict(
            palettes=study.designs(c, n),
            protection=safety_state,
            purchases_due=purchases.due(c, n),
            user={**dict(p), "merchant": bool(owner)},
            card_design=c.execute(
                "SELECT COALESCE((SELECT design FROM card_designs WHERE name=?),'ocean')",
                (n,),
            ).fetchone()[0],
            owner=owner["name"] if owner else None,
            **personal.summary(c, n),
            shops=[
                {
                    "name": k,
                    "label": x["label"],
                    "rights": sorted(r),
                    "modes": sorted({v[0] for v in payments.enabled(c, x).values()}),
                }
                for k, (x, r) in ctl.shops(c, n).items()
            ],
            rights=sorted(caps),
            roles=ctl.roles(c, n),
            compare_home=bool(
                c.execute(
                    "SELECT 1 FROM compare_prefs WHERE owner=? AND channel='home'", (n,)
                ).fetchone()
            ),
            preferences=ctl.preference(c, n),
            notices=rows(
                c,
                """SELECT * FROM notices WHERE owner=?
                   AND (kind!='meeting' OR CAST(ref AS INTEGER)>?)
                   ORDER BY id DESC LIMIT 8""",
                n,
                s.now() - services.MEETING_RETENTION,
            ),
            today=today(),
            month=m,
            contacts=contacts,
            balance=c.execute(
                "SELECT sum(amount) FROM ledger WHERE name=?", (n,)
            ).fetchone()[0],
            history=rows(
                c,
                "SELECT l.*,t.at AS transfer_at FROM ledger l LEFT JOIN transfer_clock t ON t.tx=l.tx AND (t.owner=l.name OR t.peer=l.name) WHERE l.name=? AND substr(l.day,1,7)=? ORDER BY l.day DESC,l.id DESC LIMIT 500",
                n,
                m,
            ),
            expenses=categories(c, "ledger", n, m),
            entries=rows(
                c,
                "SELECT id,day,amount,category,title FROM entries WHERE name=? AND substr(day,1,7)=? ORDER BY day DESC,id DESC LIMIT 500",
                n,
                m,
            ),
            totals=dict(
                c.execute(
                    "SELECT coalesce(sum(max(amount,0)),0) income,coalesce(-sum(min(amount,0)),0) spent,count(*) count FROM entries WHERE name=? AND substr(day,1,7)=?",
                    (n, m),
                ).fetchone()
            ),
            personal=categories(c, "entries", n, m),
            budgets=rows(
                c,
                "SELECT category,amount FROM budgets WHERE name=? AND month=? ORDER BY category",
                n,
                m,
            ),
            gateways={k: v[0] for k, v in opts.items()},
            checkout_revision=checkout_revision(owner, opts),
            bills=(
                [
                    (
                        public_bill(b)
                        if "issue" in caps
                        and opts.get(b["gateway"], ())[:2] == (b["mode"], b["store"])
                        else {**public_bill(b), "can_open": False}
                    )
                    for b in c.execute(
                        "SELECT * FROM bills WHERE name=? ORDER BY rowid DESC LIMIT 100",
                        (owner["name"],),
                    )
                ]
                if owner
                else []
            ),
        )


class CardDesign(Input):
    design: Literal["ocean", "lagoon", "sunset"]


@app.post("/api/card/design")
def card_design(req: Request, d: CardDesign):
    with s.db(True) as c:
        c.execute(
            """INSERT INTO card_designs(name, design) VALUES(?, ?)
               ON CONFLICT(name) DO UPDATE SET design=excluded.design""",
            (s.user(c, req), d.design),
        )
        c.execute("UPDATE palettes SET active=0 WHERE owner=?", (s.user(c, req),))
    return {"design": d.design}


class Card(Input):
    frozen: bool = Field(strict=True)


@app.post("/api/card")
def freeze(req: Request, d: Card):
    with s.db(True) as c:
        c.execute(
            "UPDATE profiles SET frozen=? WHERE name=?", (d.frozen, s.user(c, req))
        )
    return {"ok": True}


@app.post("/api/transfer/preview")
def preview(req: Request, d: Transfer):
    with s.db() as c:
        n = s.user(c, req)
        if d.pressure:
            return {"blocked": True, "warning": tg.STOP_MESSAGE, "alerts": ["pressure"]}
        at = s.now()
        target, balance, helper = party(c, profile(c, n), d, at)
        try:
            decision = tg.explain(c, n, d, balance, helper, at)
        except (TimeoutError, ConnectionError):
            s.error("Оценка риска недоступна. Перевод не отправлен", 503)
        return dict(label=target["label"], recipient=target["name"], **decision)


@app.post("/api/transfer")
def transfer(req: Request, d: Transfer):
    result = perform_transfer(req, d, review=False)
    return (
        {**result, "key": str(d.key)}
        if req.headers.get("X-Mango-Transfer-Keys") == "1"
        else result
    )


class TransferLookup(ctl.Input):
    key: uuid.UUID


@app.post("/api/transfer/lookup")
def lookup_transfer(req: Request, d: TransferLookup):
    key = str(d.key)
    with s.db() as c:
        owner = s.user(c, req)
        result = {"key": key}
        sent = c.execute(
            "SELECT tx FROM sent WHERE name=? AND k=?", (owner, key)
        ).fetchone()
        if sent:
            return {**result, "tx": sent[0]}
        for table, waiting, field in (
            ("permissions", "pending", "pending"),
            ("holds", "waiting", "hold"),
        ):
            row = c.execute(
                f"SELECT state,expires,id FROM {table} WHERE owner=? AND k=?",
                (owner, key),
            ).fetchone()
            if row:
                if row[0] == waiting and row[1] > s.now():
                    return {**result, field: row[2]}
                return {**result, "cancelled": True}
        return result


@app.post("/api/safety/recheck")
def recheck_transfer(req: Request, d: bank_safety.SafetyRecheck):
    order = bank_safety.review_order(req, d)
    if order is None:
        return {"cancelled": True}
    if d.action == "preview":
        return preview(req, order)
    return perform_transfer(req, order, review=True)


def perform_transfer(req, d, *, review):
    key = str(d.key)
    fingerprint = tg.fingerprint(d)
    with s.db(True) as c:
        n = s.user(c, req)
        if d.pressure:
            s.error(tg.STOP_MESSAGE, 409)
        old = c.execute("SELECT * FROM sent WHERE name=? AND k=?", (n, key)).fetchone()
        if old:
            if old["fingerprint"] != fingerprint:
                s.error("Запрос уже использован", 409)
            return {"tx": old["tx"]}
        prior = c.execute(
            "SELECT * FROM permissions WHERE owner=? AND k=?", (n, key)
        ).fetchone()
        if prior:
            if (
                prior["fingerprint"] != fingerprint
                or prior["state"] != "pending"
                or prior["expires"] <= s.now()
            ):
                s.error("Запрос завершён или изменён", 409)
            return {"pending": prior["id"]}
        waiting = planning.existing_hold(c, n, d)
        if waiting:
            return {"hold": waiting}
        waiting = bank_safety.check_review(c, n, key, fingerprint, review)
        if waiting:
            return waiting
        if review:
            ctl.require_fresh(c, req)
        at = s.now()
        target, balance, helper = party(c, profile(c, n), d, at)
        # Confirm and execute the same decision, even across a minute or UTC day boundary.
        try:
            decision = tg.explain(c, n, d, balance, helper, at)
        except (TimeoutError, ConnectionError):
            return bank_safety.risk_timeout(c, n, d, fingerprint, at)
        if d.expected is not None and d.expected != decision["expected"]:
            s.error(
                "Изменились условия перевода. Проверьте получателя и согласование заново",
                409,
            )
        if review:
            bank_safety.finish_review(c, n, key)
        if d.return_of:
            c.execute(
                "INSERT OR IGNORE INTO transfer_returns VALUES(?,?,?)",
                (n, key, d.return_of),
            )
        pid = planning.hold(c, n, d, decision["warning"], decision["ready"])
        if pid:
            compare_ops.correlate(c, req, n, at)
            return {"hold": pid}
        return complete_transfer(c, n, d, target, helper, at)


class Decision(Input):
    action: Literal["cancel", "confirm"]


@app.post("/api/holds/{pid}")
def decide_hold(req: Request, pid: str, d: Decision):
    with s.db(True) as c:
        n = s.user(c, req)
        at = s.now()
        h = c.execute(
            "SELECT * FROM holds WHERE owner=? AND id=? AND state='waiting' AND expires>?",
            (n, pid, at),
        ).fetchone()
        if not h:
            s.error("Заявка не найдена или закрыта", 404)
        c.execute("UPDATE holds SET state=? WHERE id=?", (d.action, pid))
        if d.action == "cancel":
            return {"cancelled": True}
        if at < h["ready"] or (h["amount"] >= tg.LARGE and tg.delay(c, n, at)):
            s.error("Время на отмену ещё не истекло", 409)
        order = Transfer(
            return_of=tg.original(c, n, h["k"]),
            key=h["k"],
            recipient=h["recipient"],
            amount=h["amount"],
            note=h["note"],
        )
        target, _, helper = party(c, profile(c, n), order, at)
        return complete_transfer(c, n, order, target, helper, at)


def complete_transfer(c, n, d, target, helper, at):
    key = str(d.key)
    fingerprint = tg.fingerprint(d)
    if helper:
        pid = uuid.uuid4().hex
        c.execute(
            "INSERT INTO permissions VALUES(?,?,?,?,?,?,?,?,?,'pending')",
            (
                pid,
                n,
                helper,
                key,
                fingerprint,
                d.recipient,
                d.amount,
                d.note,
                s.now() + 86400,
            ),
        )
        return {"pending": pid}
    return execute_transfer(c, n, d, target, at)


def guardian(c, n):
    row = c.execute("SELECT helper FROM guardians WHERE owner=?", (n,)).fetchone()
    return row[0] if row else None


class Guardian(Input):
    helper: str = Field(max_length=40)


@app.post("/api/guardian")
def set_guardian(req: Request, d: Guardian):
    with s.db(True) as c:
        n = s.user(c, req)
        ctl.require_fresh(c, req)
        if d.helper:
            other = profile(c, d.helper)
            if (
                not other
                or d.helper == n
                or other["example"] != profile(c, n)["example"]
            ):
                s.error("Выберите другого пользователя этого контура")
        if d.helper != guardian(c, n):
            c.execute(
                "UPDATE permissions SET state='revoked' WHERE owner=? AND state='pending'",
                (n,),
            )
            cfg = tg.options(c, n)
            if guardian(c, n) and cfg and cfg["cooldown"]:
                until = s.now() + 900
                c.execute("INSERT OR REPLACE INTO guard_delay VALUES(?,?)", (n, until))
                c.execute(
                    """UPDATE holds SET ready=max(ready,?),expires=max(expires,?)
                          WHERE owner=? AND state='waiting' AND expires>? AND amount>=?""",
                    (until, until + 120, n, s.now(), tg.LARGE),
                )
            c.execute("DELETE FROM guardians WHERE owner=?", (n,))
            if d.helper:
                c.execute("INSERT INTO guardians VALUES(?,?)", (n, d.helper))
                c.execute(
                    "INSERT INTO guard_consent VALUES(?,?,?)", (n, "invited", s.now())
                )
            ctl.event(c, n, "helper.changed")
        return {"ok": True}


@app.get("/api/guardian")
def requests(req: Request):
    with s.db() as c:
        n = s.user(c, req)
        consent = tg.helper_row(c, n)
        return {
            "helper": guardian(c, n),
            "status": consent["status"] if consent else None,
            "roles": rows(
                c,
                """SELECT g.owner,a.status FROM guardians g JOIN guard_consent a USING(owner)
                WHERE g.helper=? AND a.status!='left' ORDER BY g.owner""",
                n,
            ),
            "history": rows(
                c,
                """SELECT p.owner,p.recipient,p.amount,p.state,h.reason,h.decided
                FROM permissions p JOIN guard_history h ON h.id=p.id JOIN guard_visibility v ON v.id=p.id AND v.owner=p.owner
                JOIN guardians g ON g.owner=p.owner AND g.helper=p.helper
                JOIN guard_consent a ON a.owner=g.owner AND a.status='accepted'
                WHERE p.helper=? AND h.decided>=? AND h.decided>=a.updated AND p.state IN ('allow','deny','review')
                ORDER BY h.decided DESC,h.rowid DESC LIMIT 100""",
                n,
                s.now() - 604800,
            ),
            "incoming": rows(
                c,
                """SELECT id,owner,recipient,amount,expires FROM permissions
            WHERE helper=? AND state='pending' AND expires>? AND EXISTS (
              SELECT 1 FROM guardians g JOIN guard_consent a USING(owner)
              WHERE g.owner=permissions.owner AND g.helper=permissions.helper AND a.status='accepted'
            ) ORDER BY expires""",
                n,
                s.now(),
            ),
            "outgoing": rows(
                c,
                """SELECT p.id,helper,recipient,amount,expires,h.reason,(SELECT original FROM transfer_returns t WHERE t.owner=p.owner AND t.k=p.k) return_of,
            CASE WHEN state='pending' AND expires<=? THEN 'expired' ELSE state END state
            FROM permissions p LEFT JOIN guard_history h ON h.id=p.id WHERE p.owner=? AND
            ((p.state='pending' AND p.expires>?) OR p.id IN (SELECT id FROM permissions
              WHERE owner=? ORDER BY rowid DESC LIMIT 30)) ORDER BY p.rowid DESC""",
                s.now(),
                n,
                s.now(),
                n,
            ),
        }


class Approval(Input):
    decision: Literal["allow", "deny", "cancel", "review"]
    reason: Literal["", "recipient", "amount", "other"] = ""


@app.post("/api/guardian/{pid}")
def decide_transfer(req: Request, pid: str, d: Approval):
    with s.db(True) as c:
        n = s.user(c, req)
        at = s.now()
        r = c.execute(
            "SELECT * FROM permissions WHERE id=? AND state='pending' AND expires>?",
            (pid, at),
        ).fetchone()
        role = "owner" if d.decision == "cancel" else "helper"
        if not r or n != r[role] or guardian(c, r["owner"]) != r["helper"]:
            s.error("Запрос недоступен", 404)
        if role == "helper" and tg.helper_row(c, r["owner"])["status"] != "accepted":
            s.error("Согласие не подтверждено", 409)
        if d.decision == "allow":
            ctl.require_fresh(c, req)
            if r["recipient"] == n:
                s.error("Получатель не может одобрить перевод себе", 409)
            order = Transfer(
                return_of=tg.original(c, r["owner"], r["k"]),
                key=r["k"],
                recipient=r["recipient"],
                amount=r["amount"],
                note=r["note"],
            )
            if (
                tg.pause(c, r["owner"], order, at)[0].stop
                and not c.execute(
                    "SELECT 1 FROM holds WHERE owner=? AND k=? AND state='confirm'",
                    (r["owner"], r["k"]),
                ).fetchone()
            ):
                s.error("Требуется пауза. Повторите решение позже", 409)
            target, _, _ = party(c, profile(c, r["owner"]), order, at)
            execute_transfer(c, r["owner"], order, target, at)
        if d.reason and d.decision not in ("deny", "review"):
            s.error("Причина допустима только при отказе или уточнении")
        c.execute("INSERT INTO guard_history VALUES(?,?,?)", (pid, s.now(), d.reason))
        if role == "helper":
            c.execute("INSERT INTO guard_visibility VALUES(?,?)", (pid, r["owner"]))
        c.execute("UPDATE permissions SET state=? WHERE id=?", (d.decision, pid))
        ctl.event(c, n, "helper." + d.decision, pid, "demo")
        return {"ok": True}


class Entry(Input):
    day: dt.date
    title: str
    category: str
    amount: int = Field(strict=True, ge=-1000000000, le=1000000000)


class CreateEntry(Entry):
    key: str | None = Field(
        default=None,
        min_length=16,
        max_length=128,
        pattern=r"^[A-Za-z0-9_-]+$",
        description="Owner-scoped create key. Same normalized body replays the original id, even after deletion. Retained indefinitely; omit only for legacy independent creates.",
    )


def normalize(e):
    if not e.amount:
        s.error("Нужна ненулевая сумма")
    return {
        "day": e.day.isoformat(),
        "title": clean(e.title),
        "category": clean(e.category, 32),
        "amount": e.amount,
    }


def insert(c, n, e, batch=None):
    cur = c.execute(
        "INSERT INTO entries(name,day,title,category,amount,batch) VALUES(?,?,?,?,?,?)",
        (n, e["day"], e["title"], e["category"], e["amount"], batch),
    )

    if batch:
        c.execute(
            "INSERT INTO originals VALUES(?,?)", (cur.lastrowid, planning.signature(e))
        )
    return cur.lastrowid


@app.post("/api/entries/{id}/edit")
def edit_entry(req: Request, id: int, d: Entry):
    values = normalize(d)
    with s.db(True) as c:
        if not c.execute(
            "UPDATE entries SET day=:day,title=:title,category=:category,amount=:amount WHERE name=:name AND id=:id",
            dict(values, name=s.user(c, req), id=id),
        ).rowcount:
            s.error("Запись не найдена", 404)
        purchases.clear_stale(c, id, values)
        return {"ok": True}


@app.post("/api/entries")
def add(req: Request, d: CreateEntry):
    import entry_replay

    with s.db(True) as c:
        return entry_replay.create(c, s.user(c, req), normalize(d), d.key, insert)


@app.post("/api/entries/{id}/delete")
def remove(req: Request, id: int):
    with s.db(True) as c:
        if not c.execute(
            "DELETE FROM entries WHERE name=? AND id=?", (s.user(c, req), id)
        ).rowcount:
            s.error("Запись не найдена", 404)
    return {"ok": True}


class Budget(Input):
    month: str
    category: str
    amount: int = Field(strict=True, ge=0, le=1000000000)


@app.post("/api/budgets")
def budget(req: Request, d: Budget):
    with s.db(True) as c:
        args = (s.user(c, req), period(d.month), clean(d.category, 32))
        c.execute("DELETE FROM budgets WHERE name=? AND month=? AND category=?", args)
        if d.amount:
            c.execute("INSERT INTO budgets VALUES(?,?,?,?)", (*args, d.amount))
    return {"ok": True}


class Upload(Input):
    exclude: list[int] = Field(default_factory=list, max_length=500)
    text: str = Field(max_length=200000)
    confirm: str = ""
    overlap: Literal["skip", "keep"] | None = None


@app.post("/api/import")
def upload(req: Request, d: Upload):
    import re

    with s.db() as c:
        s.user(c, req)
    items = []
    line_numbers = []
    try:
        reader = csv.reader(
            io.StringIO(d.text.lstrip("\ufeff")), delimiter=";", strict=True
        )
        if next(reader, None) != ["date", "description", "amount", "category"]:
            s.error(
                "Ожидаются столбцы date, description, amount, category через точку с запятой"
            )
        for fields in reader:
            if not fields:
                continue
            line_numbers.append(reader.line_num)
            if len(fields) != 4:
                s.error("Нужно четыре поля с разделителем ;")
            day, title, amount, cat = fields
            try:
                date = dt.date.fromisoformat(day)
            except ValueError:
                s.error("Нужна корректная дата в формате ГГГГ-ММ-ДД")
            if not re.fullmatch(r"-?[0-9]{1,8}([.,][0-9]{1,2})?", amount):
                s.error("Проверьте сумму и количество знаков после запятой")
            rub, _, kop = amount.lstrip("-").replace(",", ".").partition(".")
            cents = (int(rub) * 100 + int(kop.ljust(2, "0"))) * (
                -1 if amount.startswith("-") else 1
            )
            items.append(
                normalize(
                    Entry(
                        day=date,
                        title=title,
                        amount=cents,
                        category=cat,
                    )
                )
            )
            if len(items) > 500:
                s.error("Допустимо до 500 операций")
    except HTTPException as exc:
        s.error(f"Строка {reader.line_num}. {exc.detail}")
    except ValueError:
        s.error(f"Строка {reader.line_num}. Проверьте предел суммы")
    except csv.Error:
        s.error(f"Строка {reader.line_num}. Проверьте кавычки и длину поля")
    if not items:
        s.error("В файле нет операций")
    batch = s.digest(json.dumps(items, sort_keys=True))
    with s.db(True) as c:
        n = s.user(c, req)
        if c.execute(
            "SELECT 1 FROM batches WHERE name=? AND fingerprint=?", (n, batch)
        ).fetchone():
            s.error("Эта выписка уже загружена", 409)
        matches = journal.overlap(c, n, items)
        fingerprint = s.digest(n + batch + json.dumps(matches))
        if not d.confirm:
            limits = {}
            for i, e in enumerate(items):
                if e["amount"] >= 0:
                    continue
                key = (e["day"][:7], e["category"])
                if key not in limits:
                    r = c.execute(
                        """SELECT amount FROM budgets WHERE name=? AND month=? AND category=?""",
                        (n, *key),
                    ).fetchone()
                    limits[key] = None
                    if r:
                        spent = c.execute(
                            "SELECT -coalesce(sum(amount),0) FROM entries WHERE name=? AND substr(day,1,7)=? AND category=? AND amount<0",
                            (n, *key),
                        ).fetchone()[0]
                        limits[key] = {
                            "month": key[0],
                            "category": key[1],
                            "limit": r[0],
                            "spent": spent,
                            "entries": [],
                        }
                if limits[key]:
                    limits[key]["entries"].append(
                        {"amount": -e["amount"], "line": line_numbers[i]}
                    )
            return {
                "limits": [v for v in limits.values() if v],
                "duplicates": [dict(items[i], line=line_numbers[i]) for i in matches],
                "count": len(items),
                "sample": items[:5],
                "total": sum(e["amount"] for e in items),
                "fingerprint": fingerprint,
            }
        if d.confirm != fingerprint:
            s.error("Выписка изменилась", 409)
        if matches and not d.overlap:
            s.error("Выберите действие для совпадающих операций", 409)
        omit = set(d.exclude)
        if omit and (
            d.overlap != "keep" or not omit.issubset({line_numbers[i] for i in matches})
        ):
            s.error("Исключать можно только совпадения из текущей проверки", 409)
        kept = [
            x
            for i, x in enumerate(items)
            if line_numbers[i] not in omit and (d.overlap != "skip" or i not in matches)
        ]
        if not kept:
            s.error("Все строки уже есть в журнале", 409)
        c.execute("INSERT INTO batches VALUES(?,?)", (n, batch))
        c.execute(
            "INSERT INTO imports VALUES(?,?,?,?,?,?,?)",
            (
                n,
                batch,
                s.now(),
                len(matches),
                len(items) - len(kept),
                len(kept),
                sum(e["amount"] for e in kept),
            ),
        )
        for e in kept:
            insert(c, n, e, batch)
        ctl.track(c, n, "import")
        ctl.event(c, n, "journal.import")
    return {"month": max(e["day"] for e in kept)[:7], "imported": len(kept)}


@app.get("/api/export")
def export(req: Request, month: str, category: str = ""):
    def safe(v):
        return "'" + v if v.startswith(("=", "+", "-", "@")) else v

    m = period(month)
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    writer.writerow(["date", "description", "amount", "category"])
    with s.db(True) as c:
        n = s.user(c, req)
        ctl.event(c, n, "journal.export")
        for e in c.execute(
            "SELECT * FROM entries WHERE name=? AND substr(day,1,7)=? AND (?='' OR category=?) ORDER BY day,id",
            (n, m, category, category),
        ):
            writer.writerow(
                [
                    e["day"],
                    safe(e["title"]),
                    ("-" if e["amount"] < 0 else "") + payments.value(abs(e["amount"])),
                    safe(e["category"]),
                ]
            )
    return Response(
        out.getvalue().encode("utf-8-sig"),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="mango-{m}-{today()}.csv"'
        },
    )


def checkout_revision(owner, opts):
    # No keys, passwords or payment URLs leave the server.
    return s.digest(
        repr(
            (
                owner["name"] if owner else "",
                sorted((gateway, cfg[0], cfg[1]) for gateway, cfg in opts.items()),
            )
        )
    )


class Invoice(Input):
    checkout_revision: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")
    cart: operations.Cart | None = None
    order: str = Field(
        default="", pattern=r"^(?:[A-Za-zА-Яа-яЁё0-9][A-Za-zА-Яа-яЁё0-9._/-]{0,63})?$"
    )
    key: uuid.UUID
    title: str = Field(min_length=1, max_length=80)
    amount: int = Field(strict=True, gt=0, le=100000000)
    gateway: Literal["demo", "yookassa", "tbank"]
    mode: Literal["demo", "test", "live"]
    confirm_live: bool = Field(default=False, strict=True)


def owned(c, p, bid):
    row = c.execute(
        "SELECT * FROM bills WHERE id=? AND name=?", (bid, p["name"])
    ).fetchone()
    if not row:
        s.error("Счёт не найден", 404)
    return dict(row)


@app.post("/api/bills")
def create_bill(req: Request, d: Invoice):
    key = str(d.key)
    title = clean(d.title)
    if d.cart:
        d.cart.validate_total(d.amount)
    with s.db(True) as c:
        actor = s.user(c, req)
        p = merchant(c, req, "issue")
        if d.mode == "live" and not d.confirm_live:
            s.error("Подтвердите рабочий режим", 403)
        opts = payments.enabled(c, p)
        if d.checkout_revision is not None and d.checkout_revision != checkout_revision(
            p, opts
        ):
            s.error(
                "Режим оплаты или магазин изменился. Закройте черновик и обновите страницу.",
                409,
            )
        cfg = opts.get(d.gateway)
        if not cfg or d.mode != cfg[0]:
            s.error("Провайдер или режим недоступен", 409)
        old = c.execute(
            "SELECT * FROM bills WHERE name=? AND k=?", (p["name"], key)
        ).fetchone()
        if not old and d.order:
            old = c.execute(
                """SELECT b.* FROM merchant_orders o JOIN bills b ON b.id=o.bill
                   WHERE o.owner=? AND b.name=o.owner AND o.external=?""",
                (p["name"], d.order),
            ).fetchone()
        if old:
            if (
                old["title"],
                old["amount"],
                old["gateway"],
                old["mode"],
                old["store"],
            ) != (title, d.amount, d.gateway, d.mode, cfg[1]):
                s.error("Этот запрос уже использован", 409)
            if operations.order_number(c, old["id"]) != d.order or operations.cart(
                c, old["id"]
            ) != (d.cart.model_dump(exclude_defaults=True) if d.cart else None):
                s.error("Состав изменился", 409)
            return public_bill(old)
        if d.gateway == "demo":
            bank_safety.authorize_demo(c, p["name"])
        if c.execute(
            "SELECT 1 FROM shop_limits WHERE name=? AND owner=? AND ceiling<?",
            (actor, p["name"], d.amount),
        ).fetchone():
            s.error("Сумма превышает лимит. Попросите владельца выставить счёт.", 403)
        bid = uuid.uuid4().hex
        c.execute(
            "INSERT INTO bills(id,name,k,amount,title,gateway,mode,store,status,created) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                bid,
                p["name"],
                key,
                d.amount,
                title,
                d.gateway,
                d.mode,
                cfg[1],
                "pending" if d.gateway == "demo" else "unknown",
                s.now(),
            ),
        )
        row = owned(c, p, bid)
        if d.order:
            c.execute(
                "INSERT INTO merchant_orders VALUES(?,?,?)", (p["name"], d.order, bid)
            )
        if d.cart:
            c.execute(
                "INSERT INTO itemization VALUES(?,?)",
                (bid, d.cart.model_dump_json(exclude_defaults=True)),
            )
        settlement.register(c, row, actor)
        if d.gateway == "demo":
            return public_bill(row)
        checkout_cfg = connectors.return_config(c, bid, cfg)
    try:
        remote, url = payments.checkout(row, checkout_cfg)
    except settlement.ERRORS:
        with s.db(True) as c:
            settlement.log(c, row, "checkout.unknown", actor)
            settlement.flag(c, bid, "timeout", "Создание не подтверждено")
        s.error(
            "Создание не подтверждено. Сверьте номер заказа с кабинетом продавца. Повтора не было.",
            502,
        )
    with s.db(True) as c:
        if c.execute(
            "SELECT 1 FROM bills WHERE gateway=? AND store=? AND remote=? AND id!=?",
            (row["gateway"], row["store"], remote, bid),
        ).fetchone():
            settlement.flag(c, bid, "identity", "ID уже связан")
        elif c.execute(
            "UPDATE bills SET remote=?,url=?,status='pending' WHERE id=? AND remote IS NULL",
            (remote, url, bid),
        ).rowcount:
            c.execute("UPDATE checks SET due=? WHERE bill=?", (s.now() + 20, bid))
            settlement.log(c, row, "checkout.pending", actor)
    with s.db() as c:
        return public_bill(owned(c, merchant(c, req, "issue"), bid))


class Mark(Input):
    result: Literal["paid", "cancelled"]


@app.post("/api/bills/{bid}/simulate")
def simulate(req: Request, bid: str, d: Mark):
    with s.db(True) as c:
        p = merchant(c, req, "check")
        row = owned(c, p, bid)
        if row["gateway"] != "demo" or row["status"] != "pending":
            s.error("Недоступно для этого счёта", 409)
        if d.result == "paid":
            bank_safety.authorize_demo(c, p["name"])
        settlement.mark(c, row, d.result, s.user(c, req))
        return public_bill(owned(c, p, bid))


class Check(Input):
    remote: str = Field(default="", max_length=64)


@app.post("/api/bills/{bid}/check")
def check_bill(req: Request, bid: str, d: Check):
    settlement.verify(bid, req, d.remote)
    with s.db() as c:
        owner = merchant(c, req, "check")
        row = owned(c, owner, bid)
        result = public_bill(row)
        if "issue" not in ctl.shop(c, s.user(c, req), req=req)[1] or payments.enabled(
            c, owner
        ).get(row["gateway"], ())[:2] != (row["mode"], row["store"]):
            result["can_open"] = False
        return result


@app.get("/return")
def landing():
    from fastapi.responses import HTMLResponse

    return HTMLResponse(
        '<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Mango Bank</title><script defer src="/static/return.js"></script><link rel="stylesheet" href="/static/app.css"><main class="panel"><h1>Возврат со страницы оплаты</h1><p>Итоговый статус проверьте у продавца или в приложении своего банка. Не повторяйте оплату до подтверждения.</p><a href="/">Открыть Mango Bank</a></main></html>'
    )


@app.get("/api/bills/{bid}")
def one_bill(req: Request, bid: str):
    with s.db() as c:
        p, caps = ctl.shop(c, s.user(c, req), "read", req=req)
        row = owned(c, p, bid)
        if "issue" not in caps or payments.enabled(c, p).get(row["gateway"], ())[
            :2
        ] != (row["mode"], row["store"]):
            row["url"] = None
        return dict(
            **public_bill(row),
            **operations.details(c, p, bid, caps),
            checked=c.execute(
                "SELECT checked FROM sales WHERE id=?", (bid,)
            ).fetchone()[0],
            timeline=rows(
                c,
                "SELECT at,event FROM audit WHERE ref=? AND (event LIKE 'status.%' OR event LIKE 'checkout.%' OR (? AND event LIKE 'check.%') OR event='bill.created') ORDER BY id",
                bid,
                "check" in caps,
            ),
            ticket=next(
                (
                    r[0]
                    for r in c.execute(
                        "SELECT id FROM tickets WHERE client=? AND bill=? AND closed IS NULL",
                        (s.user(c, req), bid),
                    )
                ),
                None,
            ),
        )


@app.get("/sw.js")
def service_worker():
    return FileResponse(BASE / "public" / "sw.js", media_type="text/javascript")
