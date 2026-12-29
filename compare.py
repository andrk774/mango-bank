"""Mango Compare. All amounts in kopecks except the Travel API (whole RUB).
Local examples only. Nothing here moves funds or makes a partner application.
"""

import datetime as dt
import hmac
import ipaddress
import json
import os
import re
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    field_validator,
    model_validator,
)

import compare_insights as insights
import controls
import store as s
from planning_lab import rounded

router = APIRouter(prefix="/api/compare")
TARIFF = "2026.12-v1"
AS_OF = "2026-12-29"
DAY = 86400
PROVIDERS = {"lima": "Лима", "north": "Север", "wave": "Волна"}
Provider = Literal["lima", "north", "wave"]
Token = Annotated[str, Field(pattern="^[a-f0-9]{32}$")]
Version = Annotated[str, Field(min_length=1, max_length=48)]
Positive = Annotated[int, Field(strict=True, ge=1, le=100_000_000_000)]
SCHEMA = """
CREATE TABLE IF NOT EXISTS compare_sessions(
 id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES profiles, kind TEXT NOT NULL,
 source TEXT NOT NULL, created INTEGER NOT NULL, variant TEXT NOT NULL, quiz INTEGER, accepted INTEGER,
 event TEXT NOT NULL, payload TEXT NOT NULL, offers TEXT NOT NULL, version TEXT NOT NULL,
 expires INTEGER NOT NULL, reminded INTEGER, UNIQUE(owner,event));
CREATE INDEX IF NOT EXISTS compare_by_owner ON compare_sessions(owner,created);
CREATE TABLE IF NOT EXISTS compare_signals(
 session_id TEXT PRIMARY KEY REFERENCES compare_sessions(id) ON DELETE CASCADE,
 seen INTEGER, answer_order INTEGER UNIQUE, answered INTEGER, declined INTEGER, stale INTEGER);
CREATE TABLE IF NOT EXISTS compare_opened_terms(
 session_id TEXT PRIMARY KEY REFERENCES compare_sessions(id) ON DELETE CASCADE, opened INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS compare_choices(
 id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES compare_sessions,
 provider TEXT NOT NULL, created INTEGER NOT NULL, snapshot TEXT NOT NULL, UNIQUE(session_id,provider));
CREATE TABLE IF NOT EXISTS compare_prefs(
 owner TEXT PRIMARY KEY REFERENCES profiles, channel TEXT NOT NULL, follow_up INTEGER NOT NULL,
 policy TEXT, policy_seen TEXT, since INTEGER NOT NULL, opted_out INTEGER);
CREATE TABLE IF NOT EXISTS compare_trips(
 id TEXT PRIMARY KEY, digest TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS compare_expiry ON compare_trips(expires);
"""


def allowed(req):
    # Only use the peer address supplied by the server, never a forwarding header.
    raw = os.getenv("BANK_STAFF_NETWORKS", "").strip()
    if not raw:
        return True
    try:
        peer = ipaddress.ip_address(req.client.host)
        rules = [ipaddress.ip_network(item.strip()) for item in raw.split(",")]
        return any(peer in rule for rule in rules)
    except (AttributeError, ValueError):
        return False


# Annual loan, one-off insurance, annual deposit and acquiring rates in bps.
# The final field is the fixed monthly fee in kopecks.
TERMS = {
    "lima": (1490, 240, 1180, 165, 49000),
    "north": (1590, 95, 1260, 130, 149000),
    "wave": (1720, 50, 1210, 210, 0),
}


def calculate(kind, amount, months, *, terms=None):
    result = []
    rates = TERMS if terms is None else terms
    for provider, (loan, extra, savings, fee, fixed) in rates.items():
        premium = 0
        if kind == "loan":
            rate = loan
            total = sum(i["payment"] for i in insights.schedule(amount, months, rate))
            premium = rounded(amount * extra, 10000)
        elif kind == "deposit":
            rate = savings
            total = amount + rounded(amount * rate * months, 120000)
        else:
            rate = fee
            total = (rounded(amount * rate, 10000) + fixed) * months
        result.append(
            {
                "provider": provider,
                "title": PROVIDERS[provider],
                "rate_bps": rate,
                "without": total,
                "with_extra": total + premium,
                "extra": premium,
                "fixed": fixed if kind == "business" else 0,
            }
        )
    return sorted(result, key=lambda x: x["without"], reverse=kind == "deposit")


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Research(Input):
    event: Token
    kind: Literal["loan", "deposit", "business"]
    amount: int = Field(strict=True, ge=100000, le=1_000_000_000)
    months: int = Field(strict=True, ge=1, le=60)
    campaign: str = Field(default="", max_length=40)


class CompareSelection(Input):
    id: Token
    provider: Provider


class CompareChoice(CompareSelection):
    total: Positive
    version: Version
    extra: StrictBool
    consent: StrictBool


def detail(c, row):
    return {
        "declined": row["declined"] is not None,
        "seen": row["seen"] is not None,
        "id": row["id"],
        "created": row["created"],
        "expires": row["expires"],
        "version": row["version"],
        "current": row["version"] == TARIFF and row["expires"] > s.now(),
        "variant": row["variant"],
        "quiz": row["quiz"],
        "request": json.loads(row["payload"]),
        "offers": json.loads(row["offers"]),
        "choices": [
            json.loads(i[0])
            for i in c.execute(
                "SELECT snapshot FROM compare_choices WHERE session_id=? ORDER BY created",
                (row["id"],),
            )
        ],
    }


WITH_SIGNALS = """SELECT s.*,g.seen,g.declined FROM compare_sessions s
    LEFT JOIN compare_signals g ON g.session_id=s.id """


def session(c, owner, ref):
    r = c.execute(WITH_SIGNALS + "WHERE s.owner=? AND s.id=?", (owner, ref)).fetchone()
    if not r:
        s.error("Сравнение недоступно", 404)
    return r


def campaigns(c):
    import compare_ops

    return compare_ops.active(c)


@router.post("/start")
def start(req: Request, d: Research):
    with s.db(True) as c:
        n = s.user(c, req)
        payload = d.model_dump_json(exclude={"event"})
        row = c.execute(
            WITH_SIGNALS + "WHERE s.owner=? AND s.event=?", (n, d.event)
        ).fetchone()
        if row:
            if row["payload"] != payload:
                s.error("Номер уже использован для другого расчёта", 409)
            return detail(c, row)
        if (
            c.execute(
                "SELECT count(*) FROM compare_sessions WHERE owner=? AND created>?",
                (n, s.now() - DAY),
            ).fetchone()[0]
            >= 200
        ):
            s.error("До 200 сравнений за сутки", 429)
        ref = uuid.uuid4().hex
        source = (
            d.campaign
            if d.campaign and any(x["code"] == d.campaign for x in campaigns(c))
            else "direct"
        )
        variant = "AB"[int(s.digest(n)[0], 16) % 2]
        offers = calculate(d.kind, d.amount, d.months)
        now = s.now()
        c.execute(
            """INSERT INTO compare_sessions(id,owner,kind,source,created,variant,event,payload,offers,version,expires)
        VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (
                ref,
                n,
                d.kind,
                source,
                now,
                variant,
                d.event,
                payload,
                json.dumps(offers),
                TARIFF,
                now + 7 * DAY,
            ),
        )
        return detail(c, session(c, n, ref))


@router.post("/quiz")
def quiz(req: Request, d: CompareSelection):
    with s.db(True) as c:
        row = session(c, s.user(c, req), d.id)
        if (
            row["kind"] != "loan"
            or row["version"] != TARIFF
            or row["expires"] <= s.now()
            or row["declined"] is not None
            or row["quiz"] is not None
            or row["accepted"] is not None
        ):
            s.error("Задание закрыто", 409)
        offers = json.loads(row["offers"])
        correct = next(
            o["without"] for o in offers if o["provider"] == d.provider
        ) == min(o["without"] for o in offers)
        c.execute("UPDATE compare_sessions SET quiz=? WHERE id=?", (int(correct), d.id))
        c.execute(
            """INSERT INTO compare_signals(session_id,answered,answer_order)
            VALUES(?,?,(SELECT coalesce(max(answer_order),0)+1 FROM compare_signals))
            ON CONFLICT(session_id) DO UPDATE SET answered=excluded.answered,
            answer_order=excluded.answer_order""",
            (d.id, s.now()),
        )
        return {"correct": correct}


@router.post("/choose")
def choose(req: Request, d: CompareChoice):
    if not d.consent:
        s.error("Подтвердите условия выбранного поставщика")
    with s.db(True) as c:
        n = s.user(c, req)
        row = session(c, n, d.id)
        old = c.execute(
            "SELECT snapshot FROM compare_choices WHERE session_id=? AND provider=?",
            (d.id, d.provider),
        ).fetchone()
        if old:
            result = json.loads(old[0])
            if result["selection"] != d.model_dump():
                s.error("Для других условий начните новый расчёт", 409)
            return result
        if row["declined"] is not None:
            s.error("Сравнение закрыто. Начните новое.", 409)
        params = json.loads(row["payload"])
        offers = calculate(row["kind"], params["amount"], params["months"])
        option = next(o for o in offers if o["provider"] == d.provider)
        if d.extra and row["kind"] != "loan":
            s.error("Услуга недоступна")
        now = s.now()
        if (
            row["version"] != TARIFF
            or d.version != TARIFF
            or row["expires"] <= now
            or offers != json.loads(row["offers"])
            or d.total != option["with_extra" if d.extra else "without"]
        ):
            c.execute(
                """INSERT INTO compare_signals(session_id,stale) VALUES(?,?)
                ON CONFLICT(session_id) DO UPDATE SET stale=coalesce(stale,excluded.stale)""",
                (d.id, now),
            )
        else:
            result = {
                "id": uuid.uuid4().hex,
                "selection": d.model_dump(),
                "created": now,
                "offer": option,
                "params": params,
                "scope": "Учебная заявка выбранному поставщику внутри Mango Bank. Внешней передачи и списания нет.",
            }
            c.execute(
                "INSERT INTO compare_choices VALUES(?,?,?,?,?)",
                (result["id"], d.id, d.provider, now, json.dumps(result)),
            )
            c.execute(
                "UPDATE compare_sessions SET accepted=coalesce(accepted,?) WHERE id=?",
                (now, d.id),
            )
            return result
    # The diagnostic must survive the HTTP conflict. No choice was written.
    s.error("Цена или версия изменилась. Повторите расчёт.", 409)


class Reference(Input):
    id: Token


@router.post("/seen")
def seen(req: Request, d: Reference):
    with s.db(True) as c:
        row = session(c, s.user(c, req), d.id)
        if (
            not row["seen"]
            and row["declined"] is None
            and row["expires"] > s.now()
            and row["version"] == TARIFF
            and row["accepted"] is None
        ):
            c.execute(
                """INSERT INTO compare_signals(session_id,seen) VALUES(?,?)
                ON CONFLICT(session_id) DO UPDATE SET seen=coalesce(seen,excluded.seen)""",
                (d.id, s.now()),
            )
            return {"seen": True}
        return {"seen": row["seen"] is not None}


@router.post("/opened")
def opened(req: Request, d: Reference):
    with s.db(True) as c:
        row = session(c, s.user(c, req), d.id)
        if (
            row["declined"] is None
            and row["expires"] > s.now()
            and row["version"] == TARIFF
            and row["accepted"] is None
        ):
            c.execute(
                "INSERT OR IGNORE INTO compare_opened_terms VALUES(?,?)",
                (d.id, s.now()),
            )
        return {"ok": True}


@router.post("/decline")
def decline(req: Request, d: Reference):
    with s.db(True) as c:
        row = session(c, s.user(c, req), d.id)
        if row["declined"] is None:
            if (
                row["accepted"] is not None
                or row["expires"] <= s.now()
                or row["version"] != TARIFF
            ):
                s.error("Расчёт уже завершён или устарел", 409)
            c.execute(
                """INSERT INTO compare_signals(session_id,declined) VALUES(?,?)
                ON CONFLICT(session_id) DO UPDATE SET declined=excluded.declined""",
                (d.id, s.now()),
            )
        return {"declined": True}


class Scenario(CompareSelection):
    renewal_bps: int = Field(ge=0, le=10000, strict=True)
    early_bps: int = Field(ge=0, le=10000, strict=True)
    after: int = Field(ge=0, le=59, strict=True)


@router.post("/scenario")
def scenario(req: Request, d: Scenario):
    with s.db() as c:
        row = session(c, s.user(c, req), d.id)
        params = json.loads(row["payload"])
        if row["kind"] != "deposit" or d.after >= params["months"]:
            s.error("Выберите месяц до окончания вклада")
        offer = next(
            o for o in json.loads(row["offers"]) if o["provider"] == d.provider
        )
        return insights.deposit_example(
            params, offer, d.renewal_bps, d.early_bps, d.after
        )


@router.get("/explain/{ref}")
def explain(req: Request, ref: Token):
    with s.db() as c:
        row = session(c, s.user(c, req), ref)
        params = json.loads(row["payload"])
        offers = json.loads(row["offers"])
        if row["kind"] == "business":
            return {"changes": insights.changes_of_leader(offers)}
        if row["kind"] != "loan":
            s.error("Для вклада доступен расчёт сценариев")
        try:
            return {o["provider"]: insights.loan_details(params, o) for o in offers}
        except ValueError:
            s.error(
                "Сумма не сходится с сохранёнными условиями. Повторите расчёт.", 409
            )


class Preferences(Input):
    channel: Literal["off", "inbox", "home"]
    follow_up: StrictBool
    policy: dt.date | None = Field(strict=False, default=None)


class Visit(Input):
    channel: Literal["inbox", "home"]


@router.post("/preferences")
def preferences(req: Request, d: Preferences):
    if d.channel == "off" and (d.policy or d.follow_up):
        s.error("Отключите напоминания")
    if d.policy and not dt.date.today() <= d.policy <= dt.date.today() + dt.timedelta(
        days=3650
    ):
        s.error("Проверьте срок полиса")
    with s.db(True) as c:
        n = s.user(c, req)
        c.execute(
            """INSERT INTO compare_prefs(owner,channel,follow_up,policy,since) VALUES(?,?,?,?,?)
        ON CONFLICT(owner) DO UPDATE SET
        opted_out=CASE WHEN excluded.channel='off' AND channel!='off' THEN excluded.since ELSE opted_out END,
        policy_seen=CASE WHEN policy IS excluded.policy THEN policy_seen END,
        since=CASE WHEN NOT follow_up AND excluded.follow_up THEN excluded.since ELSE since END,
        channel=excluded.channel, follow_up=excluded.follow_up, policy=excluded.policy""",
            (
                n,
                d.channel,
                d.follow_up,
                d.policy.isoformat() if d.policy else None,
                s.now(),
            ),
        )
        return {"ok": True}


@router.post("/visit")
def visit(req: Request, d: Visit):
    with s.db(True) as c:
        n = s.user(c, req)
        p = c.execute(
            "SELECT * FROM compare_prefs WHERE owner=? AND channel=?", (n, d.channel)
        ).fetchone()
        if not p:
            return []
        alerts = []
        now = s.now()
        if (
            p["policy"]
            and p["policy"] != p["policy_seen"]
            and 0 <= (dt.date.fromisoformat(p["policy"]) - dt.date.today()).days <= 7
        ):
            c.execute("UPDATE compare_prefs SET policy_seen=policy WHERE owner=?", (n,))
            alerts.append(
                {
                    "text": "Проверьте полис. Указанный срок — "
                    + dt.date.fromisoformat(p["policy"]).strftime("%d.%m.%Y")
                }
            )
        if p["follow_up"]:
            row = c.execute(
                """SELECT id FROM (SELECT * FROM compare_sessions WHERE owner=?
                ORDER BY created DESC,rowid DESC LIMIT 20) WHERE created>=? AND created<=?
                AND accepted IS NULL AND reminded IS NULL AND id NOT IN
                (SELECT session_id FROM compare_signals WHERE declined IS NOT NULL) AND expires>? AND version=? ORDER BY created DESC LIMIT 1""",
                (n, p["since"], now - DAY, now, TARIFF),
            ).fetchone()
            if (
                row
                and not c.execute(
                    "SELECT 1 FROM compare_sessions WHERE owner=? AND reminded>?",
                    (n, now - DAY),
                ).fetchone()
            ):
                c.execute(
                    "UPDATE compare_sessions SET reminded=? WHERE id=?", (now, row[0])
                )
                alerts.append(
                    {"id": row[0], "text": "Осталось незавершённое сравнение"}
                )
        return alerts


@router.get("")
def index(req: Request):
    with s.db() as c:
        n = s.user(c, req)
        p = c.execute("SELECT * FROM compare_prefs WHERE owner=?", (n,)).fetchone()
        return {
            "channel": p["channel"] if p else "off",
            "policy": p["policy"] if p else None,
            "follow_up": bool(p and p["follow_up"]),
            "today": dt.date.today(),
            "as_of": AS_OF,
            "campaigns": campaigns(c),
            "staff_network": allowed(req),
            "sessions": [
                detail(c, r)
                for r in c.execute(
                    WITH_SIGNALS
                    + "WHERE s.owner=? ORDER BY s.created DESC,s.rowid DESC LIMIT 20",
                    (n,),
                )
            ],
        }


def staff_network(req: Request):
    if not allowed(req):
        s.error("Сеть не допущена к служебным данным Mango Compare", 403)


@router.get("/metrics", dependencies=[Depends(staff_network)])
def metrics(req: Request):
    with s.db() as c:
        controls.require(c, s.user(c, req), "manager")
        return insights.report(c, s.now(), TARIFF)


def travel_access(req: Request):
    secret = os.getenv("MANGO_COMPARE_TOKEN", "")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{32,128}", secret):
        s.error("Расчёт в Mango Compare не настроен", 503)
    if not hmac.compare_digest(
        req.headers.get("authorization", "").encode(), ("Bearer " + secret).encode()
    ):
        s.error("Нет доступа к расчёту", 401)


class Trip(Input):
    country: str = Field(min_length=1, max_length=100)
    start: dt.date
    nights: int = Field(strict=True, ge=1, le=90)
    adults: int = Field(strict=True, ge=1, le=12)
    ages: list[Annotated[int, Field(strict=True, ge=0, le=17)]] = Field(max_length=11)

    @field_validator("start", mode="before")
    @classmethod
    def iso_day(cls, value):
        if not isinstance(value, str) or not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value
        ):
            raise ValueError("Нужна дата в формате ГГГГ-ММ-ДД")
        return value

    @model_validator(mode="after")
    def valid(self):
        self.country = " ".join(self.country.split()).casefold()
        if (
            not self.country
            or len(self.ages) + self.adults > 12
            or not 0 <= (self.start - dt.date.today()).days <= 730
        ):
            raise ValueError("Проверьте страну, состав и даты поездки")
        return self

    def fingerprint(self):
        return s.digest(self.model_dump_json(include=set(Trip.model_fields)) + TARIFF)


class TripCheck(Trip):
    id: Token
    provider: Provider
    price: Positive
    version: Version


def trip_options(d):
    # Illustrative rates only. Child weights in tenths, including infants.
    people = 10 * d.adults + sum(
        12 if age < 3 else 7 if age < 12 else 9 for age in d.ages
    )
    zone = (
        8
        if d.country in ("россия", "рф")
        else 15
        if d.country in ("сша", "канада")
        else 10
    )
    for k, cost, cap, deductible, note in [
        ("lima", 90, 3000000, 3000, "Экстренная помощь"),
        ("north", 120, 4000000, 0, "Помощь без франшизы"),
        ("wave", 150, 5000000, 0, "Включён активный отдых"),
    ]:
        yield {
            "provider": k,
            "title": PROVIDERS[k],
            "price": rounded(people * zone * (d.nights + 1) * cost, 100),
            "coverage": cap,
            "deductible": deductible,
            "note": note,
        }


@router.post("/travel/quote", dependencies=[Depends(travel_access)])
def trip_quote(d: Trip):
    now = s.now()
    expires = now + 900
    ref = uuid.uuid4().hex
    with s.db(True) as c:
        c.execute("DELETE FROM compare_trips WHERE expires<=?", (now,))
        if c.execute("SELECT count(*) FROM compare_trips").fetchone()[0] >= 5000:
            s.error("Лимит активных расчётов", 429)
        c.execute(
            "INSERT INTO compare_trips VALUES(?,?,?)", (ref, d.fingerprint(), expires)
        )
    return {
        "id": ref,
        "version": TARIFF,
        "expires": expires,
        "offers": list(trip_options(d)),
    }


@router.post("/travel/check", dependencies=[Depends(travel_access)])
def trip_check(d: TripCheck):
    with s.db() as c:
        row = c.execute("SELECT * FROM compare_trips WHERE id=?", (d.id,)).fetchone()
        offer = next(o for o in trip_options(d) if o["provider"] == d.provider)
        if (
            not row
            or row["expires"] <= s.now()
            or d.version != TARIFF
            or d.fingerprint() != row["digest"]
            or d.price != offer["price"]
        ):
            s.error("Условия изменились. Повторите расчёт.", 409)
        return {
            "id": d.id,
            "version": TARIFF,
            "expires": row["expires"],
            "offer": offer,
        }
