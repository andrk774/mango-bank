"""Local, ticket-scoped service visits, outages and operator guidance."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse
from pydantic import Field

import compare
import controls as ctl
import store as s
import support

router = APIRouter(prefix="/api/line-support")
SCHEMA = """
CREATE TABLE IF NOT EXISTS line_cases(
 ticket INTEGER PRIMARY KEY REFERENCES tickets ON DELETE CASCADE,
 owner TEXT NOT NULL REFERENCES profiles, reference TEXT NOT NULL,
 UNIQUE(owner,reference));
CREATE TABLE IF NOT EXISTS line_visits(
 ticket INTEGER PRIMARY KEY REFERENCES tickets ON DELETE CASCADE,
 code TEXT NOT NULL UNIQUE, street_mask TEXT NOT NULL, slot INTEGER NOT NULL,
 operator TEXT NOT NULL REFERENCES profiles, confirmed INTEGER, revoked INTEGER);
CREATE TRIGGER IF NOT EXISTS line_clear_visit AFTER UPDATE OF closed,topic,assignee ON tickets
 WHEN NEW.closed IS NOT NULL OR OLD.topic IS NOT NEW.topic OR OLD.assignee IS NOT NEW.assignee
 BEGIN UPDATE line_visits SET revoked=unixepoch() WHERE ticket=OLD.id AND revoked IS NULL; END;
CREATE TRIGGER IF NOT EXISTS line_clear_agent AFTER DELETE ON grants WHEN OLD.role='agent'
 BEGIN UPDATE line_visits SET revoked=unixepoch() WHERE operator=OLD.name AND revoked IS NULL
 AND ticket IN (SELECT id FROM tickets WHERE topic=OLD.scope); END;
CREATE TABLE IF NOT EXISTS line_incidents(
 id INTEGER PRIMARY KEY AUTOINCREMENT, node TEXT NOT NULL, opened INTEGER NOT NULL,
 expected INTEGER NOT NULL, restored INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS line_active_node ON line_incidents(node) WHERE restored IS NULL;
CREATE TABLE IF NOT EXISTS line_links(
 ticket INTEGER NOT NULL REFERENCES tickets ON DELETE CASCADE,
 incident INTEGER NOT NULL REFERENCES line_incidents,
 PRIMARY KEY(ticket,incident));
"""
PathID = Annotated[int, Field(ge=1, le=2**63 - 1)]
ID = Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]
Stamp = Annotated[int, Field(strict=True, ge=1, le=4102444800)]
Code = Annotated[str, Field(pattern=r"^[A-F0-9]{12}$")]
WINDOW = 7200


def sanitize(c):
    c.execute("UPDATE line_visits SET revoked=? WHERE revoked IS NULL", (s.now(),))


def open_ticket(c, owner, reference):
    """Called in the same transaction as a confirmed but still offline payment."""
    existing = c.execute(
        "SELECT ticket FROM line_cases WHERE owner=? AND reference=?",
        (owner, reference),
    ).fetchone()
    if existing:
        return existing[0]
    now = s.now()
    tid = c.execute(
        "INSERT INTO tickets(client,topic,created,due) VALUES(?,?,?,?)",
        (owner, "payment", now, now + support.SLA["payment"]),
    ).lastrowid
    c.execute("INSERT INTO line_cases VALUES(?,?,?)", (tid, owner, reference))
    support.message(
        c,
        tid,
        owner,
        "system",
        "Оплата зачислена, доступ к сети ещё не восстановлен. Не повторяйте оплату.",
    )
    ctl.event(c, owner, "line.ticket", tid, "demo")
    return tid


def protected(c, tid):
    return (
        c.execute(
            """SELECT ticket FROM line_cases WHERE ticket=?
        UNION ALL SELECT ticket FROM line_links WHERE ticket=?
        UNION ALL SELECT ticket FROM line_visits WHERE ticket=? LIMIT 1""",
            (tid, tid, tid),
        ).fetchone()
        is not None
    )


def operator(c, req, tid):
    compare.staff_network(req)
    n = s.user(c, req)
    t = support.ticket(c, n, tid)
    if t["assignee"] != n or t["topic"] not in ("general", "payment"):
        s.error("Нужен назначенный оператор поддержки", 403)
    if t["closed"] or t["bill"]:
        s.error("Нужно открытое обращение по связи без счёта магазина", 409)
    ctl.require_fresh(c, req)
    return n


def verified_call(c, tid, agent, now):
    return c.execute(
        """SELECT id FROM safety_calls WHERE ticket=? AND operator=? AND reason='support'
        AND closed IS NULL AND acknowledged IS NOT NULL AND expires>?""",
        (tid, agent, now),
    ).fetchone()


def visit(c, tid, now):
    v = c.execute("SELECT * FROM line_visits WHERE ticket=?", (tid,)).fetchone()
    if not v:
        return None
    end = v["slot"] + WINDOW
    return dict(v, end=end, active=v["revoked"] is None and now < end)


class Schedule(ctl.Input):
    call: ID
    # Accept only a short street prefix. Never request a house or apartment number.
    street: str = Field(pattern=r"^[а-яА-ЯёЁa-zA-Z]{1,3}$")
    slot: Stamp
    previous: Code | None = None


@router.post("/{tid}/visit")
def schedule(req: Request, tid: PathID, d: Schedule):
    with s.db(True) as c:
        n = operator(c, req, tid)
        now = s.now()
        call = verified_call(c, tid, n, now)
        if not call or call[0] != d.call:
            s.error("Нужен действующий звонок поддержки с отметкой клиента", 409)
        if not now < d.slot <= now + 30 * 86400:
            s.error("Выберите время в ближайшие 30 дней")
        previous = visit(c, tid, now)
        if (previous and previous["code"]) != d.previous:
            s.error("Наряд изменился. Обновите обращение", 409)
        code = uuid.uuid4().hex[:12].upper()
        c.execute(
            """INSERT INTO line_visits(ticket,code,street_mask,slot,operator) VALUES(?,?,?,?,?)
            ON CONFLICT(ticket) DO UPDATE SET code=excluded.code,street_mask=excluded.street_mask,
            slot=excluded.slot,operator=excluded.operator,confirmed=NULL,revoked=NULL""",
            (tid, code, d.street.capitalize() + "•••, д. ••", d.slot, n),
        )
        ctl.event(
            c, n, "line.visit.reschedule" if previous else "line.visit.new", tid, "demo"
        )
        return {"code": code}


class CheckVisit(ctl.Input):
    code: Code
    action: Literal["confirm", "revoke"]


@router.post("/{tid}/check")
def check(req: Request, tid: PathID, d: CheckVisit):
    with s.db(True) as c:
        n = s.user(c, req)
        t = support.ticket(c, n, tid)
        if n != t["client"]:
            if d.action != "revoke":
                s.error("Подтвердить наряд может только клиент", 403)
            operator(c, req, tid)
        now = s.now()
        v = visit(c, tid, now)
        if (
            not v
            or not v["active"]
            or v["code"] != d.code
            or t["closed"]
            or t["assignee"] != v["operator"]
            or not ctl.has(c, v["operator"], "agent", t["topic"])
        ):
            s.error("Наряд недействителен. Проверьте актуальные данные", 409)
        if d.action == "confirm":
            if not v["confirmed"]:
                c.execute(
                    "UPDATE line_visits SET confirmed=? WHERE ticket=?", (now, tid)
                )
                ctl.event(c, n, "line.visit.confirm", tid, "demo")
        else:
            c.execute("UPDATE line_visits SET revoked=? WHERE ticket=?", (now, tid))
            # A stale scheduling form must not recreate a visit against the old consent.
            c.execute(
                """UPDATE safety_calls SET closed=? WHERE ticket=? AND reason='support'
                AND closed IS NULL""",
                (now, tid),
            )
            ctl.event(c, n, "line.visit.revoke", tid, "demo")
        return {"ok": True}


@router.get("/visits")
def visits(req: Request):
    with s.db() as c:
        n = s.user(c, req)
        return ctl.rows(
            c,
            """SELECT v.ticket,v.slot,v.street_mask,v.code FROM line_visits v
            JOIN tickets t ON v.ticket=t.id AND t.assignee=v.operator
            JOIN grants g ON g.name=v.operator AND g.role='agent' AND g.scope=t.topic
            WHERE t.client=? AND t.closed IS NULL AND v.revoked IS NULL AND v.slot>?
            ORDER BY v.slot""",
            n,
            s.now() - WINDOW,
        )


def latest(c, tid):
    row = c.execute(
        """SELECT i.* FROM line_links l JOIN line_incidents i ON i.id=l.incident
        WHERE l.ticket=? ORDER BY l.rowid DESC LIMIT 1""",
        (tid,),
    ).fetchone()
    return dict(row) if row else None


def require_recovery_path(c, tid):
    """An operator must still have a case from which to record node recovery."""
    incident = latest(c, tid)
    if not incident or incident["restored"]:
        return
    if not c.execute(
        """SELECT 1 FROM line_links l JOIN tickets t ON t.id=l.ticket
        WHERE l.incident=? AND t.id!=? AND t.closed IS NULL AND t.bill IS NULL
        AND t.topic IN ('general','payment') LIMIT 1""",
        (incident["id"], tid),
    ).fetchone():
        s.error(
            "На узле ещё идут работы. Это последнее открытое обращение по аварии. "
            "Дождитесь отметки оператора о восстановлении связи.",
            409,
        )


class Outage(ctl.Input):
    node: str = Field(pattern=r"^[A-Za-z]{1,5}-[0-9]{1,5}$")
    expected: Stamp
    previous: ID | None = None


class Link(ctl.Input):
    incident: ID


class LinkRequest(Link):
    previous: ID | None = None


def attach(c, n, tid, incident, previous):
    prev = latest(c, tid)
    if prev and prev["id"] == incident:
        return {"incident": incident}
    if (prev and prev["id"]) != previous or (prev and not prev["restored"]):
        s.error("Авария изменилась. Обновите обращение и проверьте узел", 409)
    c.execute("INSERT INTO line_links VALUES(?,?)", (tid, incident))
    ctl.event(c, n, "line.incident.attach", f"{tid}/{incident}", "demo")
    return {"incident": incident}


@router.post("/{tid}/outage")
def outage(req: Request, tid: PathID, d: Outage):
    with s.db(True) as c:
        n = operator(c, req, tid)
        now = s.now()
        if not now < d.expected <= now + 30 * 86400:
            s.error("Укажите прогноз на ближайшие 30 дней")
        node = d.node.upper()
        if c.execute(
            "SELECT id FROM line_incidents WHERE node=? AND restored IS NULL", (node,)
        ).fetchone():
            s.error(
                "Авария на этом узле уже зарегистрирована. Выберите её из списка", 409
            )
        incident = c.execute(
            "INSERT INTO line_incidents(node,opened,expected) VALUES(?,?,?)",
            (node, now, d.expected),
        ).lastrowid
        ctl.event(c, n, "line.incident.new", incident, "demo")
        return attach(c, n, tid, incident, d.previous)


@router.post("/{tid}/link")
def link(req: Request, tid: PathID, d: LinkRequest):
    with s.db(True) as c:
        n = operator(c, req, tid)
        if not c.execute(
            "SELECT 1 FROM line_incidents WHERE id=? AND restored IS NULL",
            (d.incident,),
        ).fetchone():
            s.error("Активная авария не найдена", 404)
        return attach(c, n, tid, d.incident, d.previous)


@router.post("/{tid}/restore")
def restore(req: Request, tid: PathID, d: Link):
    with s.db(True) as c:
        n = operator(c, req, tid)
        if not c.execute(
            """UPDATE line_incidents SET restored=? WHERE id=? AND restored IS NULL
            AND EXISTS(SELECT 1 FROM line_links WHERE incident=? AND ticket=?)""",
            (s.now(), d.incident, d.incident, tid),
        ).rowcount:
            s.error("Проверьте активную аварию в этом обращении", 409)
        # Individual tickets stay open until customer-specific tests are complete.
        ctl.event(c, n, "line.incident.restore", d.incident, "demo")
        return {"ok": True}


def context(c, t, staff):
    tid = t["id"]
    ref = c.execute(
        """SELECT l.reference,b.restored,b.next_check FROM line_cases l
        LEFT JOIN net_bills b ON b.id=substr(l.reference,5) AND b.ticket=l.ticket
        WHERE l.ticket=?""",
        (tid,),
    ).fetchone()
    now = s.now()
    v = visit(c, tid, now)
    incident = latest(c, tid)
    editable = (
        staff
        and not t["closed"]
        and not t["bill"]
        and t["topic"] in ("payment", "general")
    )
    if not (editable or ref or v or incident):
        return None
    result = {
        "reference": ref["reference"] if ref else None,
        "line_restored": ref["restored"] if ref else None,
        "next_check": ref["next_check"] if ref else None,
        "visit": v,
        "incident": incident,
        "editable": editable,
    }
    if editable:
        call = verified_call(c, tid, t["assignee"], now)
        result["call"] = call[0] if call else None
        if not incident or incident["restored"]:
            result["active"] = ctl.rows(
                c,
                "SELECT id,node,expected FROM line_incidents WHERE restored IS NULL ORDER BY node",
            )
    return result


# Editorial versions are also bound to a digest of the actual content.
GUIDES = {
    "outage": (
        1,
        "Авария на узле",
        "Сверьте код узла, время открытия и прогноз. Не обещайте точное время восстановления.",
        "На узле зарегистрирована авария. Прогноз может измениться. Сохраним ваше обращение до проверки связи.",
    ),
    "restored": (
        1,
        "Проверка линии после аварии",
        "Дождитесь подтверждения от абонента. При сбое оставьте заявку открытой и проверьте линию отдельно.",
        "Работы на узле завершены. Проверьте подключение. Если доступа нет, продолжим диагностику в этом обращении.",
    ),
    "visit": (
        1,
        "Проверка наряда",
        "Проверьте актуальность наряда. Никогда не запрашивайте у клиента платёжные коды или полные реквизиты.",
        "Сравните номер наряда и время визита с карточкой в кабинете. Если они различаются, откажитесь от визита.",
    ),
    "online": (
        1,
        "Подтверждение доступа клиентом",
        "В момент проверки линия была доступна. Уточните у клиента, заработал ли интернет.",
        "При последней проверке линия была доступна. Сообщите, пожалуйста, есть ли подключение на вашем устройстве.",
    ),
    "waiting": (
        1,
        "Оплата и включение доступа",
        "Проверьте зачисление и состояние линии отдельно. Статус платежа не доказывает восстановление связи.",
        "Повторная оплата не требуется. Проверим, включён ли доступ на стороне провайдера.",
    ),
}


def guidance(t, line, bill_status):
    from quality_benchmarks import digest, support_guidance

    fallback = {"available": False, "manual": True, "text": None}
    event = (line or {}).get("incident")
    v = (line or {}).get("visit")
    key = None
    if event and not event["restored"]:
        key = "outage"
    elif v and v["active"]:
        key = "visit"
    elif event:
        key = "restored"
    elif line and line["reference"]:
        key = "online" if line["line_restored"] else "waiting"
    if key:
        entry = GUIDES.get(key)
        if not entry or len(entry) != 4 or not all(entry):
            return fallback
        revision, title, instruction, text = entry
        source = {
            "source": key,
            "revision": revision,
            "source_name": title,
            "instruction": instruction,
            "text": text,
            "available": True,
            "version": digest(entry),
        }
    else:
        try:
            source = support_guidance(t["topic"], bill_status)
        except OSError:
            return fallback
        if not source["available"] or not source["text"]:
            return fallback
        source["revision"] = source["version"][:12]
    fingerprint = digest(
        [source, t["id"], t["revision"], (event or {}).get("id"), (v or {}).get("code")]
    )
    source["url"] = f"/api/line-support/{t['id']}/guide/{fingerprint}"
    return source


def check_source(c, n, t, fingerprint):
    if t["assignee"] != n or t["closed"]:
        s.error("Нужен оператор открытого обращения", 403)
    bill = c.execute(
        "SELECT status FROM bills WHERE id=? AND name=?", (t["bill"], t["client"])
    ).fetchone()
    source = guidance(t, context(c, t, True), bill[0] if bill else None)
    if not source["available"] or source["url"].rsplit("/", 1)[1] != fingerprint:
        s.error("Памятка или ситуация изменилась. Обновите обращение", 409)
    return source


@router.get("/{tid}/guide/{fingerprint}", response_class=PlainTextResponse)
def guide(req: Request, tid: PathID, fingerprint: str):
    compare.staff_network(req)
    with s.db() as c:
        n = s.user(c, req)
        t = support.ticket(c, n, tid)
        source = check_source(c, n, t, fingerprint)
        return (
            f"{source['source_name']} · редакция {source['revision']}\n\n"
            + (
                source.get("instruction")
                or "Сверьте ситуацию с обращением и актуальным статусом счёта."
            )
            + "\n\nПример ответа\n"
            + source["text"]
            + "\n\nПроверьте ответ вручную перед отправкой."
        )
