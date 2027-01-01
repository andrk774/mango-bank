"""Client controls and exercises. No bank connectors, live cards or external messaging."""

import datetime as dt
import json
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import Field, StrictBool, model_validator

import assistant_capacity
import compare
import controls as ctl
import line_support
import store as s
import support

router = APIRouter(prefix="/api/client")
SCHEMA = """
CREATE TABLE IF NOT EXISTS cs_grants(
 owner TEXT REFERENCES profiles, bank TEXT, scope TEXT, expires INTEGER NOT NULL, refreshed INTEGER,
 snapshot TEXT, PRIMARY KEY(owner,bank,scope));
CREATE TABLE IF NOT EXISTS cs_trips(
 id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES profiles, card TEXT NOT NULL, purpose TEXT NOT NULL,
 start TEXT NOT NULL, finish TEXT NOT NULL, closed INTEGER);
CREATE INDEX IF NOT EXISTS cs_trip_owner ON cs_trips(owner);
CREATE TABLE IF NOT EXISTS cs_spend(
 id INTEGER PRIMARY KEY, trip TEXT NOT NULL REFERENCES cs_trips, event TEXT NOT NULL, amount INTEGER NOT NULL CHECK(amount>0),
 category TEXT NOT NULL, at INTEGER NOT NULL, refunded INTEGER, UNIQUE(trip,event));
CREATE TABLE IF NOT EXISTS cs_screen(
 ticket INTEGER PRIMARY KEY REFERENCES tickets ON DELETE CASCADE, operator TEXT NOT NULL, step TEXT NOT NULL, error TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE TRIGGER IF NOT EXISTS cs_drop_screen AFTER UPDATE OF assignee,topic,closed ON tickets
 BEGIN DELETE FROM cs_screen WHERE ticket=NEW.id; END;
CREATE TABLE IF NOT EXISTS cs_offers(
 id INTEGER PRIMARY KEY AUTOINCREMENT, campaign TEXT NOT NULL, title TEXT NOT NULL, terms TEXT NOT NULL,
 channels TEXT NOT NULL, starts INTEGER NOT NULL, ends INTEGER NOT NULL, author TEXT NOT NULL REFERENCES profiles,
 reviewer TEXT REFERENCES profiles, approved INTEGER);
CREATE INDEX IF NOT EXISTS cs_campaign_revision ON cs_offers(campaign,id) WHERE approved IS NOT NULL;
CREATE TABLE IF NOT EXISTS cs_applications(
 owner TEXT REFERENCES profiles, offer INTEGER REFERENCES cs_offers, at INTEGER NOT NULL, PRIMARY KEY(owner,offer));
CREATE TABLE IF NOT EXISTS cs_delivery(
 id TEXT PRIMARY KEY, owner TEXT NOT NULL UNIQUE REFERENCES meetings(owner) ON DELETE CASCADE,
 agent TEXT REFERENCES profiles, slot INTEGER NOT NULL, visited INTEGER, handed INTEGER);
CREATE TRIGGER IF NOT EXISTS cs_drop_rep AFTER DELETE ON grants WHEN OLD.role='manager'
 BEGIN DELETE FROM cs_delivery WHERE agent=OLD.name AND handed IS NULL; END;
"""
ID = Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]
Stamp = Annotated[int, Field(strict=True, ge=0, le=4102444800)]
Ref = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
Channel = Literal["home", "compare"]
BANKS = {
    "north": ("Север", 4280500, [("Кафе", -31500), ("Зарплата", 4250000)]),
    "lake": ("Озеро", 1500000, [("Перевод", 1800000), ("Отель", -300000)]),
}
PURPOSES = {
    "field": ["Проезд", "Гостиница", "Топливо"],
    "conference": ["Проезд", "Гостиница", "Участие"],
}
PathID = Annotated[int, Field(ge=1, le=2**63 - 1)]


def require_manager(c, n, req):
    compare.staff_network(req)
    ctl.require(c, n, "manager")


class Permission(ctl.Input):
    bank: Literal["north", "lake"]
    scope: Literal["balance", "operations"]
    expires: Stamp


@router.post("/permission")
def permission(req: Request, d: Permission):
    with s.db(True) as c:
        n = s.user(c, req)
        if d.expires and not s.now() < d.expires <= s.now() + 366 * 86400:
            s.error("Доступ можно выдать максимум на год")
        c.execute(
            "DELETE FROM cs_grants WHERE owner=? AND bank=? AND scope=?",
            (n, d.bank, d.scope),
        )
        if d.expires:
            c.execute(
                "INSERT INTO cs_grants(owner,bank,scope,expires) VALUES(?,?,?,?)",
                (n, d.bank, d.scope, d.expires),
            )
        ctl.event(
            c,
            n,
            "multibank.allow" if d.expires else "multibank.revoke",
            d.bank + "/" + d.scope,
        )
    return {"ok": True}


def merge_pages(pages):
    """A page boundary may include the previous transaction. Never dedupe by amount."""
    seen = {}
    for page in pages:
        for row in page:
            if row[0] in seen and seen[row[0]] != row:
                s.error("Расхождение в повторной операции. Обновите источник", 409)
            seen[row[0]] = row
    return list(seen.values())


def sample(bank, scope):
    # Each synthetic source uses stable identifiers. The mock second page
    # repeats the boundary entry, just like an inclusive pagination cursor.
    if scope == "balance":
        return BANKS[bank][1]
    records = [
        (f"{bank}-{i}", title, amount)
        for i, (title, amount) in enumerate(BANKS[bank][2], 1)
    ]
    return merge_pages([records[:1], records])


def balance_summary(connections, now):
    balances = [item for item in connections if item["scope"] == "balance"]
    if not balances:
        return None
    complete = all(
        r["snapshot"] is not None and r["refreshed"] is not None for r in balances
    )
    stamps = [r["refreshed"] for r in balances if r["refreshed"] is not None]
    return {
        "total": sum(r["snapshot"] for r in balances) if complete else None,
        "stale": not complete
        or len(set(stamps)) != 1
        or not 0 <= now - min(stamps) < 86400,
    }


@router.post("/sync")
def sync(req: Request):
    with s.db(True) as c:
        n = s.user(c, req)
        now = s.now()
        c.execute("DELETE FROM cs_grants WHERE owner=? AND expires<=?", (n, now))
        active = ctl.rows(c, "SELECT bank,scope FROM cs_grants WHERE owner=?", n)
        updated = 0
        for g in active:
            updated += c.execute(
                """UPDATE cs_grants SET refreshed=?,snapshot=?
                WHERE owner=? AND bank=? AND scope=? AND (refreshed IS NULL OR refreshed<=?)""",
                (
                    now,
                    json.dumps(sample(g["bank"], g["scope"])),
                    n,
                    g["bank"],
                    g["scope"],
                    now,
                ),
            ).rowcount
        return {"updated": updated}


class TripPlan(ctl.Input):
    purpose: Literal["field", "conference"]
    start: dt.date
    finish: dt.date

    @model_validator(mode="after")
    def interval(self):
        if not 0 <= (self.finish - self.start).days <= 365:
            raise ValueError("Неверный период поездки")
        return self


@router.post("/trips")
def trip(req: Request, d: TripPlan):
    with s.db(True) as c:
        n = s.user(c, req)
        tid = uuid.uuid4().hex
        c.execute(
            "INSERT INTO cs_trips VALUES(?,?,?,?,?,?,NULL)",
            (
                tid,
                n,
                "TR-" + tid[:8].upper(),
                d.purpose,
                d.start.isoformat(),
                d.finish.isoformat(),
            ),
        )
        return {"trip": tid}


class TripRef(ctl.Input):
    trip: Ref


def owned_trip(c, n, tid):
    row = c.execute(
        "SELECT * FROM cs_trips WHERE owner=? AND id=?", (n, tid)
    ).fetchone()
    if not row:
        s.error("Поездка не найдена", 404)
    return row


@router.post("/trips/close")
def close_trip(req: Request, d: TripRef):
    with s.db(True) as c:
        owned_trip(c, s.user(c, req), d.trip)
        c.execute(
            "UPDATE cs_trips SET closed=coalesce(closed,?) WHERE id=?",
            (s.now(), d.trip),
        )
    return {"ok": True}


class TripSpend(TripRef):
    amount: int = Field(strict=True, gt=0, le=100_000_000)
    category: Literal["Проезд", "Гостиница", "Топливо", "Участие"]
    event: Ref


@router.post("/trips/charge")
def charge(req: Request, d: TripSpend):
    with s.db(True) as c:
        t = owned_trip(c, s.user(c, req), d.trip)
        old = c.execute(
            "SELECT * FROM cs_spend WHERE trip=? AND event=?", (d.trip, d.event)
        ).fetchone()
        if old:
            if old["amount"] != d.amount or old["category"] != d.category:
                s.error("Ключ покупки уже использован", 409)
            return {"purchase": old["id"]}
        now = s.now()
        today = dt.datetime.fromtimestamp(now, dt.UTC).date().isoformat()
        if t["closed"] is not None or not t["start"] <= today <= t["finish"]:
            s.error("Период командировки не действует", 409)
        if d.category not in PURPOSES[t["purpose"]]:
            s.error("Эта категория не разрешена для цели поездки", 403)
        row = c.execute(
            "INSERT INTO cs_spend(trip,event,amount,category,at) VALUES(?,?,?,?,?)",
            (d.trip, d.event, d.amount, d.category, now),
        )
        return {"purchase": row.lastrowid}


class TripReturn(TripRef):
    purchase: ID


@router.post("/trips/refund")
def refund(req: Request, d: TripReturn):
    with s.db(True) as c:
        owned_trip(c, s.user(c, req), d.trip)
        if not c.execute(
            "UPDATE cs_spend SET refunded=coalesce(refunded,?) WHERE trip=? AND id=?",
            (s.now(), d.trip, d.purchase),
        ).rowcount:
            s.error("Покупка не найдена", 404)
    return {"ok": True}


def get_screen(c, t):
    if t["closed"] or not t["assignee"]:
        return None
    row = c.execute(
        "SELECT step,error,expires FROM cs_screen WHERE ticket=? AND operator=? AND expires>?",
        (t["id"], t["assignee"], s.now()),
    ).fetchone()
    return dict(row) if row else None


class ScreenConsent(ctl.Input):
    ticket: ID
    allow: StrictBool
    step: Literal[
        "home",
        "payments",
        "send",
        "budget",
        "bills",
        "compare",
        "serviceHub",
        "safety",
        "desk",
    ] = "home"
    error: Literal["NONE", "NETWORK", "VALIDATION", "WAITING", "DENIED"] = "NONE"


@router.post("/screen")
def authorize_screen(req: Request, d: ScreenConsent):
    with s.db(True) as c:
        n = s.user(c, req)
        t = support.ticket(c, n, d.ticket)
        if t["client"] != n:
            s.error("Требуется согласие клиента", 403)
        c.execute("DELETE FROM cs_screen WHERE ticket=?", (d.ticket,))
        if d.allow:
            if (
                t["closed"]
                or not t["assignee"]
                or not ctl.has(c, t["assignee"], "agent", t["topic"])
            ):
                s.error("Дождитесь назначения оператора", 409)
            c.execute(
                "INSERT INTO cs_screen VALUES(?,?,?,?,?)",
                (d.ticket, t["assignee"], d.step, d.error, s.now() + 300),
            )
        ctl.event(c, n, "screen.allow" if d.allow else "screen.revoke", str(d.ticket))
        return {"context": get_screen(c, t)}


def assigned(c, n, tid, req):
    compare.staff_network(req)
    t = support.ticket(c, n, tid)
    if t["assignee"] != n or t["closed"] or t["client"] == n:
        s.error("Нужно открытое обращение в работе", 403)
    return t


@router.get("/screen/{tid}")
def screen(req: Request, tid: PathID):
    with s.db() as c:
        t = assigned(c, s.user(c, req), tid, req)
        return {"context": get_screen(c, t)}


@router.get("/draft/{tid}")
async def reply_draft(req: Request, tid: PathID, with_source: bool = False):
    def generate(c, n):
        t = assigned(c, n, tid, req)
        row = c.execute(
            "SELECT status FROM bills WHERE id=? AND name=?", (t["bill"], t["client"])
        ).fetchone()
        # Only topic and controlled payment status cross the drafting boundary.
        guide = line_support.guidance(
            t, line_support.context(c, t, True), row[0] if row else None
        )
        result = {"ticket": tid, "draft": guide["text"]}
        if with_source:
            result["source"] = guide
        return result

    return await assistant_capacity.read(req, generate)


class ProductTerms(ctl.Input):
    campaign: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{1,35}$")
    title: str = Field(min_length=3, max_length=90)
    terms: str = Field(min_length=10, max_length=1200)
    channels: list[Channel] = Field(min_length=1, max_length=2)
    starts: Stamp
    ends: Stamp


@router.post("/offers")
def submit_terms(req: Request, d: ProductTerms):
    with s.db(True) as c:
        n = s.user(c, req)
        require_manager(c, n, req)
        if d.ends <= max(d.starts, s.now()) or d.ends - d.starts > 366 * 86400:
            s.error("Укажите действующий период до года")
        oid = c.execute(
            """INSERT INTO cs_offers(campaign,title,terms,channels,starts,ends,author)
          VALUES(?,?,?,?,?,?,?)""",
            (
                d.campaign,
                s.clean(d.title, 90),
                s.clean(d.terms, 1200),
                ",".join(sorted(set(d.channels))),
                d.starts,
                d.ends,
                n,
            ),
        ).lastrowid
        ctl.event(c, n, "offer.submit", str(oid))
    return {"id": oid}


class OfferRevision(ctl.Input):
    id: ID


@router.post("/offers/approve")
def approve_terms(req: Request, d: OfferRevision):
    with s.db(True) as c:
        n = s.user(c, req)
        compare.staff_network(req)
        ctl.require(c, n, "ops")
        now = s.now()
        if not c.execute(
            """UPDATE cs_offers SET reviewer=?,approved=? WHERE id=? AND approved IS NULL
          AND author!=? AND ends>? AND EXISTS(SELECT 1 FROM grants g WHERE g.name=cs_offers.author AND role='manager')
          AND NOT EXISTS(SELECT 1 FROM cs_offers other WHERE other.campaign=cs_offers.campaign AND other.id>cs_offers.id)""",
            (n, now, d.id, n, now),
        ).rowcount:
            s.error("Нужна актуальная редакция и независимая проверка", 409)
        ctl.event(c, n, "offer.approve", str(d.id))
    return {"ok": True}


def offer_record(c, n, ident, channel, now):
    r = c.execute(
        """SELECT id,campaign,title,terms,channels,starts,ends,
      (SELECT MIN(MAX(x.starts,x.approved)) FROM cs_offers x
       WHERE x.campaign=o.campaign AND x.approved IS NOT NULL AND x.id>o.id) AS replaced_at,
      EXISTS(SELECT 1 FROM cs_applications WHERE owner=? AND offer=o.id) AS requested
      FROM cs_offers o WHERE o.id=? AND approved IS NOT NULL AND starts<=?""",
        (n, ident, now),
    ).fetchone()
    if not r or channel not in r["channels"].split(","):
        s.error("Предложение не найдено", 404)
    # Preserve the published period for old links, but stop accepting applications
    # as soon as a newer approved revision goes live, even on a different channel.
    item = dict(r)
    replaced_at = item.pop("replaced_at")
    until = min(r["ends"], replaced_at) if replaced_at is not None else r["ends"]
    return {
        **item,
        "replaced": int(replaced_at is not None and replaced_at <= now),
        "effective_until": until,
        "active": until > now,
        "channel": channel,
        "now": now,
    }


@router.get("/banner")
def banner(req: Request, channel: Channel):
    with s.db() as c:
        n = s.user(c, req)
        now = s.now()
        row = c.execute(
            """SELECT id FROM cs_offers o WHERE approved IS NOT NULL AND starts<=? AND ends>?
            AND instr(','||channels||',', ','||?||',')>0 AND NOT EXISTS
            (SELECT 1 FROM cs_offers x WHERE x.campaign=o.campaign AND x.approved IS NOT NULL AND x.starts<=? AND x.id>o.id)
            ORDER BY approved DESC,id DESC LIMIT 1""",
            (now, now, channel, now),
        ).fetchone()
        return offer_record(c, n, row[0], channel, now) if row else None


@router.get("/offers/{ident}")
def offer(req: Request, ident: PathID, channel: Channel):
    with s.db() as c:
        return offer_record(c, s.user(c, req), ident, channel, s.now())


class ApplyOffer(OfferRevision):
    channel: Channel


@router.post("/offers/apply")
def apply(req: Request, d: ApplyOffer):
    with s.db(True) as c:
        n = s.user(c, req)
        item = offer_record(c, n, d.id, d.channel, s.now())
        if not item["active"]:
            s.error("Условия отправлены в архив", 409)
        c.execute(
            "INSERT OR IGNORE INTO cs_applications VALUES(?,?,?)",
            (n, d.id, item["now"]),
        )
    return {"requested": True}


class VisitRequest(ctl.Input):
    slot: Stamp


@router.post("/delivery/request")
def request_visit(req: Request, d: VisitRequest):
    with s.db(True) as c:
        n = s.user(c, req)
        if (
            d.slot <= s.now()
            or not c.execute(
                "SELECT 1 FROM meetings WHERE owner=? AND slot=?", (n, d.slot)
            ).fetchone()
        ):
            s.error("Выберите предстоящую встречу", 409)
        c.execute(
            "INSERT OR IGNORE INTO cs_delivery(id,owner,slot) VALUES(?,?,?)",
            (uuid.uuid4().hex, n, d.slot),
        )
        return {
            "id": c.execute(
                "SELECT id FROM cs_delivery WHERE owner=?", (n,)
            ).fetchone()[0]
        }


class VisitAction(ctl.Input):
    id: Ref
    action: Literal["assign", "visit", "receive"]


@router.post("/delivery")
def delivery(req: Request, d: VisitAction):
    with s.db(True) as c:
        n = s.user(c, req)
        now = s.now()
        if d.action == "receive":
            cursor = c.execute(
                """UPDATE cs_delivery SET handed=? WHERE id=? AND owner=? AND visited IS NOT NULL
              AND handed IS NULL AND slot<=? AND slot+1800>?""",
                (now, d.id, n, now, now),
            )
        else:
            require_manager(c, n, req)
            if d.action == "assign":
                cursor = c.execute(
                    "UPDATE cs_delivery SET agent=? WHERE id=? AND agent IS NULL AND owner!=? AND slot+1800>?",
                    (n, d.id, n, now),
                )
            else:
                cursor = c.execute(
                    """UPDATE cs_delivery SET visited=? WHERE id=? AND agent=? AND slot<=?
                  AND slot+1800>? AND visited IS NULL""",
                    (now, d.id, n, now, now),
                )
        if not cursor.rowcount:
            s.error("Встреча недоступна или её состояние изменилось", 409)
        ctl.event(c, n, "delivery." + d.action, d.id)
    return {"ok": True}


@router.get("")
def overview(req: Request):
    with s.db() as c:
        n = s.user(c, req)
        now = s.now()
        manager = compare.allowed(req) and ctl.has(c, n, "manager")
        reviewer = compare.allowed(req) and ctl.has(c, n, "ops")
        connections = ctl.rows(
            c,
            "SELECT bank,scope,expires,refreshed,snapshot FROM cs_grants WHERE owner=? AND expires>?",
            n,
            now,
        )
        for item in connections:
            if item["snapshot"] is not None:
                item["snapshot"] = json.loads(item["snapshot"])
                if item["scope"] == "operations":
                    records = item["snapshot"]
                    item["ids"] = [r[0] if len(r) == 3 else None for r in records]
                    item["snapshot"] = [r[-2:] for r in records]
        trips = ctl.rows(
            c, "SELECT * FROM cs_trips WHERE owner=? ORDER BY rowid DESC", n
        )
        index = {t["id"]: t for t in trips}
        for t in trips:
            t.update(purchases=[], total=0, categories=PURPOSES[t["purpose"]])
        for p in ctl.rows(
            c,
            """SELECT a.id,a.trip,a.amount,a.category,a.at,a.refunded FROM cs_spend a
          JOIN cs_trips t ON t.id=a.trip WHERE t.owner=? ORDER BY a.id DESC""",
            n,
        ):
            t = index[p["trip"]]
            t["purchases"].append(p)
            if p["refunded"] is None:
                t["total"] += p["amount"]
        tickets = ctl.rows(
            c,
            """SELECT id,topic,client=? AS mine,assignee FROM tickets t WHERE closed IS NULL
            AND (client=? OR (? AND assignee=? AND EXISTS(
            SELECT 1 FROM grants WHERE name=? AND role='agent' AND scope=t.topic))) ORDER BY id DESC""",
            n,
            n,
            compare.allowed(req),
            n,
            n,
        )
        meetings = ctl.rows(
            c,
            """SELECT m.slot,m.slot+1800 AS until_at,v.id,v.agent,v.visited,v.handed FROM meetings m LEFT JOIN cs_delivery v
           ON m.owner=v.owner WHERE m.owner=? AND m.slot+1800>?""",
            n,
            now,
        )
        visits = (
            ctl.rows(
                c,
                """SELECT id,owner,slot,slot+1800 AS until_at,agent,visited,handed FROM cs_delivery
           WHERE owner!=? AND (agent IS NULL OR agent=?) AND slot+1800>? ORDER BY slot""",
                n,
                n,
                now,
            )
            if manager
            else []
        )
        offers = (
            ctl.rows(
                c,
                """SELECT o.*,NOT EXISTS(SELECT 1 FROM cs_offers x WHERE x.campaign=o.campaign AND x.id>o.id) AS latest
           FROM cs_offers o WHERE author=? OR ? ORDER BY id DESC""",
                n,
                reviewer,
            )
            if reviewer or manager
            else []
        )
        return {
            "now": now,
            "connections": connections,
            "balance_summary": balance_summary(connections, now),
            "banks": {k: v[0] for k, v in BANKS.items()},
            "trips": trips,
            "purposes": PURPOSES,
            "tickets": tickets,
            "meetings": meetings,
            "visits": visits,
            "offers": offers,
            "manager": manager,
            "reviewer": reviewer,
        }
