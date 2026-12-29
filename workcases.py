"""Assigned training cases. No writes to ledger, payment, transfer or card tables."""

import json
import sqlite3
from typing import Annotated

from fastapi import APIRouter, Path, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool

import controls as ctl
import store as s

router = APIRouter(prefix="/api/workcases")
CaseID = Annotated[int, Path(gt=0, le=9223372036854775807)]

SCHEMA = """
CREATE TABLE IF NOT EXISTS workcases(
 id INTEGER PRIMARY KEY, owner TEXT NOT NULL REFERENCES profiles,
 agent TEXT REFERENCES profiles, team TEXT NOT NULL, kind TEXT NOT NULL, topic TEXT NOT NULL,
 state TEXT NOT NULL, created INTEGER NOT NULL, due INTEGER NOT NULL, revision INTEGER NOT NULL,
 tx TEXT, channel TEXT, slot INTEGER, checks TEXT NOT NULL, valid_until INTEGER,
 consent INTEGER NOT NULL DEFAULT 0, followup INTEGER, result TEXT, closed INTEGER,
 FOREIGN KEY(tx,owner) REFERENCES ledger(tx,name), CHECK(owner<>agent));
CREATE INDEX IF NOT EXISTS wc_owner_due ON workcases(owner,due);
CREATE INDEX IF NOT EXISTS wc_agent_due ON workcases(agent,due);
CREATE UNIQUE INDEX IF NOT EXISTS wc_live_question ON workcases(owner,tx,kind)
 WHERE tx IS NOT NULL AND closed IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS wc_agent_slot ON workcases(agent,slot)
 WHERE slot IS NOT NULL AND closed IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS wc_owner_slot ON workcases(owner,slot)
 WHERE slot IS NOT NULL AND closed IS NULL;
CREATE TABLE IF NOT EXISTS workcase_events(
 case_id INTEGER NOT NULL REFERENCES workcases, revision INTEGER NOT NULL, at INTEGER NOT NULL,
 actor TEXT NOT NULL REFERENCES profiles, action TEXT NOT NULL, reason TEXT,
 agent TEXT REFERENCES profiles, state TEXT NOT NULL, channel TEXT, slot INTEGER,
 checks TEXT NOT NULL, valid_until INTEGER, due INTEGER NOT NULL,
 consent INTEGER NOT NULL, followup INTEGER,
 PRIMARY KEY(case_id,revision));
CREATE TABLE IF NOT EXISTS workcase_issues(
 case_id INTEGER PRIMARY KEY REFERENCES workcases, issued INTEGER NOT NULL,
 agent TEXT NOT NULL REFERENCES profiles);
"""

TRANSITIONS = {
    "open": ("active", "closed", "cancelled"),
    "active": ("returned", "fixed", "closed", "open", "cancelled"),
    "returned": ("open", "cancelled"),
    "fixed": ("closed", "open"),
    "closed": ("open",),  # Only for an incident with a reason for reopening.
    "cancelled": (),
}
STATES = {
    "open": "Ожидает приёма",
    "active": "В работе",
    "returned": "Нужно дополнить",
    "fixed": "Ждёт проверки",
    "closed": "Завершена",
    "cancelled": "Отменена",
}
CHANNELS = {"chat": "Чат", "phone": "Телефон", "office": "Офис"}
CANCEL = {
    "changed": "Планы изменились",
    "duplicate": "Повторная заявка",
    "unavailable": "Встреча не состоялась",
}
RETURN = {
    "incomplete": "Не хватает подтверждений",
    "mismatch": "Есть расхождения",
    "expired": "Подтверждение устарело",
}
REOPEN = {"recurred": "Проблема повторилась", "failed": "Проверка выявила ошибку"}
ACTIONS = {
    "create": "Создать заявку",
    "assign": "Передать сотруднику",
    "accept": "Принять в работу",
    "channel": "Сменить канал",
    "amend": "Подать повторно",
    "send_back": "Вернуть на доработку",
    "close": "Завершить",
    "cancel": "Отменить заявку",
    "reschedule": "Перенести встречу",
    "issue": "Подтвердить выдачу",
    "receive": "Подтвердить получение",
    "fix": "Зафиксировать исправление",
    "verify": "Подтвердить проверку",
    "reopen": "Открыть повторно",
    "withdraw": "Отозвать согласие",
    "contacted": "Завершить повторный контакт",
}
TIPS = {
    "receipt": ["DEMO-01", "Откройте историю и выберите квитанцию нужной операции."],
    "repeat": [
        "DEMO-02",
        "Сверьте номера в истории. До проверки не повторяйте поручение.",
    ],
    "display": [
        "DEMO-03",
        "Обновите историю и проверьте фильтр дат. Если запись не видна, передайте код оператору.",
    ],
}
CHECKLISTS = {
    "profile": {
        "purpose": "Цель обслуживания",
        "source": "Источник средств",
        "identity": "Личность подтверждена",
    },
    "mortgage": {
        "application": "Заявление",
        "property": "Документы на объект",
        "income": "Подтверждение дохода",
    },
    "meeting": {
        "identity": "Личность сверена",
        "package": "Комплект документов получен",
        "signed": "Подпись получена",
    },
}


def kind(label, team, hours, topics, results=None):
    return {
        "label": label,
        "team": team,
        "hours": hours,
        "topics": topics,
        "results": results or {},
    }


KINDS = {
    "support": kind(
        "Вопрос по операции",
        "payment",
        1,
        {
            "receipt": "Квитанция",
            "repeat": "Возможный повтор",
            "display": "Запись в истории",
        },
        {"explained": "Дано разъяснение", "checked": "Запись сверена"},
    ),
    "diagnostic": kind(
        "ИТ-диагностика",
        "payment",
        2,
        {
            "receipt": "Нет квитанции",
            "repeat": "Повтор запроса",
            "display": "Запись не видна",
        },
        {"restored": "Отображение восстановлено", "advised": "Даны инструкции"},
    ),
    "profile": kind(
        "Проверка анкеты",
        "identity",
        4,
        {"initial": "Новая анкета", "update": "Уточнение сведений"},
        {"verified": "Сведения проверены", "declined": "Сведения не подтверждены"},
    ),
    "mortgage": kind(
        "Документы по ипотеке",
        "identity",
        48,
        {"flat": "Квартира", "house": "Дом"},
        {"complete": "Комплект проверен"},
    ),
    "meeting": kind(
        "Встреча и выдача карты", "general", 0, {"office": "Офис", "visit": "Выезд"}
    ),
    "incident": kind(
        "Внутренний инцидент",
        "general",
        2,
        {
            "access": "Ошибка доступа",
            "data": "Расхождение данных",
            "failure": "Сбой сервиса",
        },
        {"corrected": "Ошибка устранена", "restored": "Сервис восстановлен"},
    ),
    "task": kind(
        "Задача сотруднику",
        "general",
        24,
        {
            "report": "Подготовить отчёт",
            "review": "Проверить процесс",
            "training": "Пройти практикум",
        },
        {"done": "Задача выполнена", "blocked": "Нужны дополнительные ресурсы"},
    ),
    "consult": kind(
        "Консультация",
        "general",
        24,
        {"card": "Карта", "deposit": "Вклад", "service": "Обслуживание"},
        {
            "explained": "Условия разъяснены",
            "interested": "Есть интерес к продукту",
            "declined": "Клиент отказался",
        },
    ),
    "document": kind(
        "Передача документа",
        "general",
        8,
        {"contract": "Учебный договор", "act": "Акт сверки", "request": "Заявление"},
    ),
    "equipment": kind(
        "Обслуживание оборудования",
        "general",
        8,
        {"atm": "Банкомат № 1", "printer": "Принтер № 2", "terminal": "Терминал № 3"},
        {"repaired": "Оборудование исправлено", "replaced": "Оборудование заменено"},
    ),
}
LINKED = {"support", "diagnostic"}
FORMS = {"profile", "mortgage"}
SLOT = 1800
HORIZON = 90 * 86400


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    agent: str = Field(default="", max_length=40)
    channel: str = Field(default="", max_length=12)
    slot: int | None = Field(default=None, gt=0, le=4102444800, strict=True)
    checks: list[str] = Field(default_factory=list, max_length=3)
    valid_until: int | None = Field(default=None, gt=0, le=4102444800, strict=True)


class New(Payload):
    kind: str = Field(max_length=16)
    topic: str = Field(max_length=20)
    tx: str = Field(default="", max_length=128)
    consent: StrictBool = False
    due: int | None = Field(default=None, gt=0, le=4102444800, strict=True)


class Change(Payload):
    revision: int = Field(ge=0, strict=True)
    action: str = Field(max_length=16)
    reason: str = Field(default="", max_length=24)
    followup: int | None = Field(default=None, gt=0, le=4102444800, strict=True)


def validate_fields(d, allowed):
    if d.model_fields_set - set(allowed):
        s.error("У этого действия другой набор полей")


def agent_list(c, n):
    return ctl.rows(
        c,
        """SELECT g.name, g.scope AS team FROM grants g
        JOIN profiles p ON p.name=g.name JOIN profiles me ON me.name=? AND p.example=me.example
        WHERE g.role='agent' AND g.scope IN ('general','payment','identity') AND g.name<>?
        AND NOT EXISTS(SELECT 1 FROM grants a WHERE a.name=g.name AND a.role='auditor')
        ORDER BY g.name,g.scope""",
        n,
        n,
    )


def valid_agent(c, case, name):
    return any(
        x["name"] == name and x["team"] == case["team"]
        for x in agent_list(c, case["owner"])
    )


def visible(c, n, auditor, case_id=None):
    # Filter on the server even when a client supplies an ID directly.
    return ctl.rows(
        c,
        """SELECT w.* FROM workcases w JOIN profiles p ON p.name=w.owner
        JOIN profiles me ON me.name=? AND p.example=me.example
        WHERE (? IS NULL OR w.id=?) AND
        (w.owner=? OR ? OR (w.agent=? AND EXISTS(
          SELECT 1 FROM grants g WHERE g.name=w.agent AND g.role='agent' AND g.scope=w.team)))
        ORDER BY w.closed IS NOT NULL,w.due,w.id""",
        n,
        case_id,
        case_id,
        n,
        auditor,
        n,
    )


def lookup(c, n, auditor, case_id):
    found = visible(c, n, auditor, case_id)
    if not found:
        s.error("Заявка не найдена", 404)
    return found[0]


def actions(case, n, auditor):
    if auditor:
        return []
    owner = n == case["owner"]
    state, k = case["state"], case["kind"]
    allowed = []
    if owner and case["consent"]:
        allowed.append("withdraw")
    if state == "cancelled":
        return []
    if state == "closed":
        if not owner and case["followup"] and case["consent"]:
            allowed.append("contacted")
        return allowed + (["reopen"] if k == "incident" else [])
    if k != "document" or owner:
        allowed.append("assign")
    if (owner or k == "meeting") and k != "incident":
        allowed.append("cancel")
    if k in LINKED:
        allowed.append("channel")
    if k == "meeting":
        allowed.append("reschedule")
    if owner:
        if state == "returned":
            allowed.append("amend")
        return allowed
    if state == "open":
        allowed.append("receive" if k == "document" else "accept")
    elif state == "active":
        if k in FORMS:
            allowed.append("send_back")
        allowed.append({"incident": "fix", "meeting": "issue"}.get(k, "close"))
    elif state == "fixed":
        allowed.extend(["verify", "reopen"])
    return allowed


def missing(case, now):
    k = case["kind"]
    checked = json.loads(case["checks"])
    need = [v for key, v in CHECKLISTS.get(k, {}).items() if key not in checked]
    if k == "mortgage" and (case["valid_until"] or 0) <= now:
        need.append("Действующий срок подтверждения")
    return need


def describe(case, n, auditor, now):
    owner = case["owner"] == n
    item = dict(case)
    item.update(
        mine=owner,
        overdue=case["closed"] is None and case["due"] <= now,
        actions=actions(case, n, auditor),
        checks=json.loads(case["checks"]),
        missing=missing(case, case["closed"] or now),
        tip=TIPS.get(case["topic"]) if case["kind"] in LINKED else None,
    )
    if not owner:
        item.pop("tx")
        if case["kind"] != "document":
            item.pop("owner")
    if case["kind"] == "equipment":
        item["downtime"] = max(0, (case["closed"] or now) - case["created"])
    return item


def history(c, case, n):
    events = ctl.rows(
        c, "SELECT * FROM workcase_events WHERE case_id=? ORDER BY revision", case["id"]
    )
    aliases = {}
    for e in events:
        e["checks"] = json.loads(e["checks"])
        if case["kind"] == "incident":
            for key in ("actor", "agent"):
                name = e[key]
                if name == case["owner"]:
                    e[key] = "Заявитель"
                elif name:
                    e[key] = aliases.setdefault(name, f"Сотрудник № {len(aliases) + 1}")
        elif (
            case["kind"] != "document"
            and e["actor"] == case["owner"]
            and n != case["owner"]
        ):
            e["actor"] = "Заявитель"
    return events


def log(c, case, n, action, reason=None):
    c.execute(
        """INSERT INTO workcase_events
        (case_id,revision,at,actor,action,reason,agent,state,channel,slot,checks,valid_until,due,consent,followup)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            case["id"],
            case["revision"],
            s.now(),
            n,
            action,
            reason,
            case["agent"],
            case["state"],
            case["channel"],
            case["slot"],
            case["checks"],
            case["valid_until"],
            case["due"],
            case["consent"],
            case["followup"],
        ),
    )
    ctl.event(c, n, "workcase." + action, case["id"], "demo")


def check_docs(k, d, now):
    allowed = CHECKLISTS[k]
    if set(d.checks) - set(allowed) or len(set(d.checks)) != len(d.checks):
        s.error("Проверьте список подтверждений")
    if k == "mortgage" and d.valid_until is not None and d.valid_until <= now:
        s.error("Срок подтверждения истёк", 409)
    return json.dumps(sorted(d.checks))


def check_time(value, now):
    if not value or not now < value <= now + HORIZON:
        s.error("Выберите будущее время в пределах 90 дней")
    return value


def meeting_slot(slot, now):
    check_time(slot, now)
    if slot % SLOT:
        s.error("Начало встречи должно приходиться на начало часа или на 30 минут")
    return slot


def require_writer(c, n):
    if ctl.has(c, n, "auditor"):
        s.error("Ревизору доступен только просмотр", 403)


@router.get("")
def queue(req: Request):
    with s.db() as c:
        n = s.user(c, req)
        auditor = ctl.has(c, n, "auditor")
        now = s.now()
        return {
            "now": now,
            "auditor": auditor,
            "kinds": KINDS,
            "states": STATES,
            "channels": CHANNELS,
            "checklists": CHECKLISTS,
            "labels": ACTIONS,
            "reasons": {"cancel": CANCEL, "send_back": RETURN, "reopen": REOPEN},
            "agents": [] if auditor else agent_list(c, n),
            "operations": []
            if auditor
            else ctl.rows(
                c,
                "SELECT tx,day,category FROM ledger WHERE name=? ORDER BY id DESC LIMIT 60",
                n,
            ),
            "items": [describe(x, n, auditor, now) for x in visible(c, n, auditor)],
        }


@router.get("/{case_id}")
def detail(req: Request, case_id: CaseID):
    with s.db() as c:
        n = s.user(c, req)
        auditor = ctl.has(c, n, "auditor")
        case = lookup(c, n, auditor, case_id)
        data = describe(case, n, auditor, s.now())
        if "assign" in data["actions"]:
            data["candidates"] = [
                a["name"]
                for a in agent_list(c, case["owner"])
                if a["team"] == case["team"] and a["name"] != case["agent"]
            ]
        return dict(**data, events=history(c, case, n))


@router.post("")
def create(req: Request, d: New):
    with s.db(True) as c:
        n = s.user(c, req)
        require_writer(c, n)
        k = d.kind
        config = KINDS.get(k)
        if not config or d.topic not in config["topics"]:
            s.error("Выберите тип заявки и тему из списка")
        fields = {"kind", "topic", "agent"}
        now = s.now()
        due = now + config["hours"] * 3600
        state, checks = "open", "[]"
        if k in LINKED:
            fields.update(("tx", "channel"))
            if not c.execute(
                "SELECT 1 FROM ledger WHERE tx=? AND name=?", (d.tx, n)
            ).fetchone():
                s.error("Учебная операция не найдена", 404)
            if d.channel not in CHANNELS:
                s.error("Выберите канал связи")
            validate_fields(d, fields)
            existing = c.execute(
                "SELECT id FROM workcases WHERE owner=? AND tx=? AND kind=? AND closed IS NULL",
                (n, d.tx, k),
            ).fetchone()
            if existing:
                return {"id": existing[0], "existing": True}
        elif k in FORMS:
            fields.add("checks")
            if k == "mortgage":
                fields.add("valid_until")
            checks = check_docs(k, d, now)
            if missing(
                {"kind": k, "checks": checks, "valid_until": d.valid_until}, now
            ):
                state = "returned"
        elif k == "meeting":
            fields.add("slot")
            due = meeting_slot(d.slot, now) + SLOT
        elif k == "consult":
            fields.add("consent")
        elif k == "task":
            fields.add("due")
            if d.due is not None:
                due = check_time(d.due, now)
        validate_fields(d, fields)
        if d.agent and not valid_agent(
            c, {"owner": n, "team": config["team"]}, d.agent
        ):
            s.error("Выберите доступного сотрудника другой учётной записи")
        try:
            cid = c.execute(
                """INSERT INTO workcases
                (owner,agent,team,kind,topic,state,created,due,revision,tx,channel,slot,checks,valid_until,consent)
                VALUES(?,?,?,?,?,?,?,?,0,?,?,?,?,?,?)""",
                (
                    n,
                    d.agent or None,
                    config["team"],
                    k,
                    d.topic,
                    state,
                    now,
                    due,
                    d.tx or None,
                    d.channel or None,
                    d.slot,
                    checks,
                    d.valid_until,
                    d.consent,
                ),
            ).lastrowid
        except sqlite3.IntegrityError:
            if k != "meeting":
                raise
            s.error("Время уже занято. Выберите другой получасовой интервал", 409)
        case = lookup(c, n, False, cid)
        log(c, case, n, "create", "incomplete" if state == "returned" else None)
        return {"id": cid}


def transition(c, case, d, now):
    k, a = case["kind"], d.action
    fields = {"revision", "action"}
    reason = d.reason
    choices = {
        "cancel": CANCEL,
        "send_back": RETURN,
        "reopen": REOPEN,
        "close": KINDS[k]["results"],
        "fix": KINDS[k]["results"],
    }
    if a in choices:
        fields.add("reason")
        if reason not in choices[a]:
            s.error("Укажите причину или результат из списка")
    if a == "assign":
        fields.add("agent")
        if d.agent == case["agent"] or not valid_agent(c, case, d.agent):
            s.error("Выберите другого сотрудника с действующими правами")
        case["agent"] = d.agent
        if case["state"] == "active":
            case["state"] = "open"
    elif a == "accept":
        case["state"] = "active"
    elif a == "channel":
        fields.add("channel")
        if d.channel not in CHANNELS or d.channel == case["channel"]:
            s.error("Выберите другой канал связи")
        case["channel"] = d.channel
    elif a == "reschedule":
        fields.add("slot")
        if d.slot == case["slot"]:
            s.error("Выберите новое время встречи")
        case["slot"] = meeting_slot(d.slot, now)
        case["due"] = case["slot"] + SLOT
    elif a == "send_back":
        case["state"] = "returned"
    elif a == "amend":
        fields.add("checks")
        if k == "mortgage":
            fields.add("valid_until")
        case.update(checks=check_docs(k, d, now), valid_until=d.valid_until)
        if missing(case, now):
            s.error("Дополните все обязательные поля")
        case["state"] = "open"
    elif a == "fix":
        case["state"] = "fixed"
    elif a == "reopen":
        case.update(state="open", closed=None, result=None)
    elif a == "withdraw":
        case.update(consent=False, followup=None)
    elif a == "contacted":
        case["followup"] = None
    elif a == "cancel":
        case.update(state="cancelled", result=reason, closed=now, consent=False)
    elif a in ("issue", "receive", "verify", "close"):
        if a == "issue":
            fields.add("checks")
            if not case["slot"] <= now < case["slot"] + SLOT:
                s.error("Выдача доступна только во время встречи", 409)
            case["checks"] = check_docs(k, d, now)
            if missing(case, now):
                s.error("Проверьте весь комплект перед выдачей")
        if k in FORMS and missing(case, now):
            s.error("Нет действующих подтверждений. Верните комплект на доработку", 409)
        if k == "consult" and d.followup is not None:
            fields.add("followup")
            if not case["consent"] or reason != "interested":
                s.error("Напоминание требует согласия и интереса клиента", 409)
            case["followup"] = check_time(d.followup, now)
        case.update(state="closed", closed=now, result=reason or a)
    validate_fields(d, fields)


@router.post("/{case_id}")
def update(req: Request, case_id: CaseID, d: Change):
    with s.db(True) as c:
        n = s.user(c, req)
        require_writer(c, n)
        case = lookup(c, n, False, case_id)
        if d.revision != case["revision"]:
            s.error("Заявка изменилась. Обновите её перед действием", 409)
        if d.action not in actions(case, n, False):
            s.error("Действие недоступно для этой роли или этапа", 403)
        before = case["state"]
        now = s.now()
        transition(c, case, d, now)
        if before != case["state"] and case["state"] not in TRANSITIONS[before]:
            s.error("Переход недоступен", 409)
        case["revision"] += 1
        try:
            c.execute(
                """UPDATE workcases SET agent=:agent,state=:state,channel=:channel,
                slot=:slot,due=:due,checks=:checks,valid_until=:valid_until,
                revision=:revision,consent=:consent,followup=:followup,result=:result,
                closed=:closed WHERE id=:id""",
                case,
            )
        except sqlite3.IntegrityError:
            if case["kind"] != "meeting":
                raise
            s.error("Время уже занято. Выберите другой получасовой интервал", 409)
        if d.action == "issue":
            c.execute("INSERT INTO workcase_issues VALUES(?,?,?)", (case_id, now, n))
        log(c, case, n, d.action, d.reason or None)
        return {"id": case_id, "revision": case["revision"], "state": case["state"]}
