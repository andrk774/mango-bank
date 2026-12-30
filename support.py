"""Owner or currently assigned agent only. The queue shows no private message bodies."""

import re
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import Response
from pydantic import Field

import store as s
from controls import TEAMS, Input, event, has, rows

router = APIRouter()
Topic = Literal["payment", "identity", "import", "general"]
Kind = Literal["request", "receipt"]
SLA = {"payment": 3600, "identity": 7200, "import": 14400, "general": 86400}


def ticket(c, n, tid, req=None):
    t = c.execute("SELECT * FROM tickets WHERE id=?", (tid,)).fetchone()
    if not t or not (
        t["client"] == n or t["assignee"] == n and has(c, n, "agent", t["topic"])
    ):
        s.error("Обращение не найдено", 404)
    if t["client"] != n and req is not None:
        import compare

        compare.staff_network(req)
    return dict(t)


def message(c, tid, n, channel, text):
    if channel != "system" and re.search(
        r"(?:\d[ -]?){13,19}|password\s*[:=]|пароль\s*[:=]", text, re.IGNORECASE
    ):
        s.error("Не отправляйте реквизиты и пароли")
    c.execute(
        "INSERT INTO messages(ticket,actor,at,channel,body) VALUES(?,?,?,?,?)",
        (tid, n, s.now(), channel, text),
    )


def queue(c, n, req=None):
    import compare

    staff = compare.allowed(req)
    lead = staff and has(c, n, "lead")
    teams = [t for t in sorted(TEAMS) if has(c, n, "agent", t)] if staff else []
    return {
        "teams": teams,
        "mine": rows(c, "SELECT * FROM tickets WHERE client=? ORDER BY id DESC", n),
        "queue": rows(
            c,
            """SELECT id,topic,assignee,created,due,revision,(SELECT agent FROM reserves WHERE ticket=t.id) standby FROM tickets t WHERE closed IS NULL
        AND (? OR EXISTS(SELECT 1 FROM grants g WHERE g.role='agent' AND g.scope=t.topic AND g.name=? AND (t.assignee IS NULL OR t.assignee=?))) ORDER BY due""",
            lead,
            n,
            n,
        )
        if teams or lead
        else [],
        "agents": (
            rows(c, "SELECT name,scope FROM grants WHERE role='agent' ORDER BY name")
            if teams or lead
            else []
        ),
    }


class New(Input):
    topic: Topic
    body: str = Field(min_length=3, max_length=1200)
    bill: str = Field(default="", max_length=32)


@router.post("/api/support")
def create(req: Request, d: New):
    with s.db(True) as c:
        n = s.user(c, req)
        topic = d.topic
        if d.bill:
            if not c.execute(
                "SELECT 1 FROM bills WHERE id=? AND name=?", (d.bill, n)
            ).fetchone():
                s.error("Счёт не найден", 404)
            topic = "payment"
        existing = c.execute(
            "SELECT id FROM tickets WHERE bill=? AND client=? AND closed IS NULL",
            (d.bill, n),
        ).fetchone()
        tid = (
            existing[0]
            if existing
            else c.execute(
                "INSERT INTO tickets(client,topic,bill,created,due) VALUES(?,?,?,?,?)",
                (n, topic, d.bill or None, s.now(), s.now() + SLA[topic]),
            ).lastrowid
        )
        message(c, tid, n, "web", d.body)
        return {"id": tid}


def draft(topic, status):
    if status == "paid":
        return "Сервер подтвердил оплату этого счёта. Для уточнения заказа назовите номер обращения."
    if topic == "payment":
        return "Проверьте статус у продавца. Не повторяйте оплату до уточнения результата и не сообщайте коды из СМС."
    if topic == "identity":
        return "При проблеме со входом проверьте способ входа и обратитесь к администратору. Не присылайте пароль."
    if topic == "import":
        return "Проверьте разделитель и номер строки в предварительном просмотре. Не отправляйте выписку в чат."
    return "Уточните шаг, на котором возникла проблема. Не прикладывайте реквизиты."


@router.get("/api/support/{tid}")
def details(req: Request, tid: int):
    import line_support

    with s.db() as c:
        n = s.user(c, req)
        t = ticket(c, n, tid, req)
        bill = c.execute(
            "SELECT id,amount,mode,status,gateway FROM bills WHERE id=? AND name=?",
            (t["bill"], t["client"]),
        ).fetchone()
        docs = rows(
            c,
            "SELECT kind,revision FROM documents WHERE ticket=? ORDER BY kind,revision DESC",
            tid,
        )
        staff = n == t["assignee"]
        line = line_support.context(c, t, staff)
        guide = (
            line_support.guidance(t, line, bill["status"] if bill else None)
            if staff and not t["closed"]
            else None
        )
        protected = line_support.protected(c, tid)
        return dict(
            **t,
            line=line,
            messages=rows(
                c,
                "SELECT * FROM messages WHERE ticket=? OR ticket IN (SELECT source FROM merges WHERE target=?) ORDER BY at,id",
                tid,
                tid,
            ),
            linked=rows(
                c,
                "SELECT source,target FROM merges WHERE source=? OR target=?",
                tid,
                tid,
            ),
            candidates=rows(
                c,
                "SELECT id FROM tickets WHERE id!=? AND client=? AND topic=? AND bill IS ? AND closed IS NULL AND assignee IS ? AND id NOT IN (SELECT ticket FROM line_cases UNION SELECT ticket FROM line_links UNION SELECT ticket FROM line_visits) ORDER BY id",
                tid,
                n,
                t["topic"],
                t["bill"],
                t["assignee"],
            )
            if n == t["client"] and not t["closed"] and not protected
            else [],
            payment=dict(bill) if bill else None,
            docs=docs,
            required=["request"] + (["receipt"] if bill else []),
            draft=guide["text"] if guide else None,
            draft_source=guide,
        )


class Reply(Input):
    guide_version: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    body: str = Field(min_length=1, max_length=1200)
    channel: Literal["web", "chat", "phone"] = "chat"


@router.post("/api/support/{tid}/reply")
def reply(req: Request, tid: int, d: Reply):
    with s.db(True) as c:
        n = s.user(c, req)
        t = ticket(c, n, tid, req)
        if t["closed"]:
            s.error("Обращение закрыто", 409)
        if d.channel == "phone" and n != t["assignee"]:
            s.error("Только оператор", 403)
        if d.guide_version:
            import line_support

            line_support.check_source(c, n, t, d.guide_version)
        message(c, tid, n, d.channel, d.body)
    return {"ok": True}


class Route(Input):
    topic: Topic
    agent: str = Field(default="", max_length=40)
    revision: int = Field(ge=0)
    standby: str = Field(default="", max_length=40)


@router.post("/api/support/{tid}/route")
def route(req: Request, tid: int, d: Route):
    import compare
    import line_support

    compare.staff_network(req)
    with s.db(True) as c:
        n = s.user(c, req)
        t = c.execute("SELECT * FROM tickets WHERE id=?", (tid,)).fetchone()
        if not t or not (
            has(c, n, "lead")
            or has(c, n, "agent", t["topic"])
            and (
                t["assignee"] == n
                or (not t["assignee"] and d.agent == n and d.topic == t["topic"])
            )
        ):
            s.error("Нет доступа к назначению", 403)
        if d.agent and (
            d.agent == t["client"] or not has(c, d.agent, "agent", d.topic)
        ):
            s.error("Нет такого оператора в очереди")
        if d.topic not in ("payment", "general"):
            line_support.require_recovery_path(c, tid)
        if not c.execute(
            "UPDATE tickets SET topic=?,assignee=?,revision=revision+1 WHERE id=? AND revision=? AND closed IS NULL",
            (d.topic, d.agent or None, tid, d.revision),
        ).rowcount:
            s.error("Очередь обновилась", 409)
        c.execute("DELETE FROM reserves WHERE ticket=?", (tid,))
        if d.standby:
            if (
                not d.agent
                or d.standby in (d.agent, t["client"])
                or not has(c, d.standby, "agent", d.topic)
            ):
                s.error("Проверьте резервного исполнителя")
            c.execute("INSERT INTO reserves VALUES(?,?)", (tid, d.standby))
        message(c, tid, n, "system", d.topic + " → " + (d.agent or "Общая очередь"))
        event(c, n, "ticket.route", tid)
    return {"ok": True}


@router.post("/api/support/{tid}/close")
def end(req: Request, tid: int):
    import line_support

    with s.db(True) as c:
        n = s.user(c, req)
        t = ticket(c, n, tid, req)
        if not t["closed"]:
            line_support.require_recovery_path(c, tid)
        c.execute(
            "UPDATE tickets SET closed=? WHERE id=? AND closed IS NULL", (s.now(), tid)
        )
    return {"ok": True}


class Document(Input):
    kind: Kind
    text: str = Field(min_length=3, max_length=12000)
    preview: bool = Field(strict=True)


@router.post("/api/support/{tid}/documents")
def save(req: Request, tid: int, d: Document):
    with s.db(True) as c:
        n = s.user(c, req)
        t = ticket(c, n, tid)
        if t["closed"] or t["client"] != n:
            s.error("Нельзя изменить документы", 403)
        if d.kind == "receipt" and not t["bill"]:
            s.error("У обращения нет счёта")
        if re.search(r"(?:\d[ -]?){13,19}", d.text):
            s.error("Не указывайте реквизиты")
        text = (
            "Mango Bank · "
            + ("Заявление" if d.kind == "request" else "Сведения об оплате")
            + "\nОбращение № "
            + str(tid)
            + "\nАвтор @"
            + n
            + "\n"
            + d.text
        )
        if d.preview:
            return {"text": text}
        last = c.execute(
            "SELECT * FROM documents WHERE ticket=? AND kind=? ORDER BY revision DESC LIMIT 1",
            (tid, d.kind),
        ).fetchone()
        version = last["revision"] if last else 0
        if not last or last["body"] != text:
            version += 1
            c.execute(
                "INSERT INTO documents VALUES(?,?,?,?)", (tid, d.kind, version, text)
            )
            event(c, n, "document.add", tid)
        return {"version": version}


@router.get("/api/support/{tid}/documents/{kind}/{version}")
def download(req: Request, tid: int, kind: Kind, version: int):
    with s.db(True) as c:
        n = s.user(c, req)
        ticket(c, n, tid, req)
        doc = c.execute(
            "SELECT body FROM documents WHERE ticket=? AND kind=? AND revision=?",
            (tid, kind, version),
        ).fetchone()
        if not doc:
            s.error("Нет документа", 404)
        event(c, n, "document.read", tid)
        return Response(
            doc[0],
            media_type="text/plain",
            headers={
                "Content-Disposition": f'attachment; filename="{kind}-{tid}-{version}.txt"'
            },
        )


class Merge(Input):
    source: int = Field(strict=True, gt=0, lt=2**63)


@router.post("/api/support/{tid}/merge")
def merge(req: Request, tid: int, d: Merge):
    import line_support

    with s.db(True) as c:
        n = s.user(c, req)
        a, b = ticket(c, n, tid), ticket(c, n, d.source)
        if a["client"] != n or b["client"] != n:
            s.error("Объединяет только автор", 403)
        if line_support.protected(c, tid) or line_support.protected(c, d.source):
            s.error("История обслуживания хранится в отдельном обращении", 409)
        if (
            tid == d.source
            or a["closed"]
            or b["closed"]
            or a["topic"] != b["topic"]
            or a["bill"] != b["bill"]
            or a["assignee"] != b["assignee"]
        ):
            s.error(
                "Нужны открытые обращения одного клиента, темы, счёта и исполнителя",
                409,
            )
        c.execute(
            "UPDATE tickets SET due=min(due,?),revision=revision+1 WHERE id=?",
            (b["due"], tid),
        )
        c.execute(
            "UPDATE tickets SET closed=?,revision=revision+1 WHERE id=?",
            (s.now(), d.source),
        )
        c.execute("DELETE FROM reserves WHERE ticket=?", (d.source,))
        c.execute("UPDATE merges SET target=? WHERE target=?", (tid, d.source))
        c.execute("INSERT INTO merges VALUES(?,?)", (d.source, tid))
        message(c, tid, n, "system", "Объединено с обращением № " + str(d.source))
        event(c, n, "support.merge", str(d.source) + "/" + str(tid))
        return {"id": tid}
