"""Owner-controlled, fail-closed stop for the local demo ledger."""

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import Field

import controls as ctl
import store as s

router = APIRouter(prefix="/api/protection")
WAIT = 900
SCHEMA = """
CREATE TABLE IF NOT EXISTS trial_opinions(
 actor TEXT PRIMARY KEY REFERENCES profiles, decision TEXT NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS transfer_stop(
 owner TEXT PRIMARY KEY REFERENCES profiles,
 version INTEGER NOT NULL,
 stopped INTEGER NOT NULL CHECK(stopped IN (0,1)),
 release_at INTEGER,
 during_call INTEGER NOT NULL CHECK(during_call IN (0,1)),
 CHECK(stopped OR release_at IS NULL));
CREATE TABLE IF NOT EXISTS transfer_feedback(
 owner TEXT NOT NULL REFERENCES profiles, kind TEXT NOT NULL, reference TEXT NOT NULL,
 ticket INTEGER NOT NULL UNIQUE REFERENCES tickets,
 PRIMARY KEY(owner,kind,reference));
"""


def status(c, actor):
    row = c.execute("SELECT * FROM transfer_stop WHERE owner=?", (actor,)).fetchone()
    current = (
        dict(row)
        if row
        else {"version": 0, "stopped": 0, "release_at": None, "during_call": 0}
    )
    current.pop("owner", None)
    now = s.now()
    current.update(now=now, wait=WAIT)
    # Use the same assignment, expiry and permission checks as the call banner.
    import bank_safety

    current["in_call"] = any(
        call["mine"] for call in bank_safety.active_calls(c, actor, now, False)
    )
    current["blocked"] = bool(
        current["stopped"] or current["during_call"] and current["in_call"]
    )
    return current


def enforce(c, owner):
    config = c.execute(
        "SELECT stopped,during_call FROM transfer_stop WHERE owner=?", (owner,)
    ).fetchone()
    if not config:
        return
    if config["stopped"]:
        s.error("Включена экстренная остановка переводов", 409)
    if config["during_call"] and status(c, owner)["in_call"]:
        s.error("Переводы остановлены до завершения проверочного звонка", 409)


class ProtectionChange(ctl.Input):
    action: Literal["stop", "request", "release", "protect_calls", "allow_calls"]
    version: int = Field(ge=0, strict=True)


@router.post("")
def change(req: Request, d: ProtectionChange):
    with s.db(True) as c:
        owner = s.user(c, req)
        current = status(c, owner)
        action = d.action
        if action != "stop" and d.version != current["version"]:
            s.error("Правила уже изменились. Обновите страницу.", 409)
        stopped, at, calls = (
            current["stopped"],
            current["release_at"],
            current["during_call"],
        )
        if action == "stop":
            # Repeating a stop cancels even a mature unlock request. Never resume automatically.
            stopped, at = 1, None
            c.execute(
                """UPDATE transfer_schedules SET state='paused',next_at=NULL,
                      reason='Экстренная остановка. Для возобновления создайте расписание заново.'
                      WHERE owner=? AND state='active'""",
                (owner,),
            )
        elif action in ("request", "release"):
            ctl.require_fresh(c, req)
            if not stopped or current["in_call"]:
                s.error(
                    "Проверьте состояние остановки и завершите проверочный звонок", 409
                )
            if action == "request":
                at = at or current["now"] + WAIT
            else:
                if at is None or at > current["now"]:
                    s.error("Запросите снятие и дождитесь окончания задержки", 409)
                stopped, at = 0, None
        else:
            if action == "allow_calls":
                ctl.require_fresh(c, req)
                if current["in_call"]:
                    s.error("Завершите проверочный звонок перед снятием защиты", 409)
            calls = int(action == "protect_calls")
        c.execute(
            """INSERT INTO transfer_stop VALUES(?,?,?,?,?)
            ON CONFLICT(owner) DO UPDATE SET version=excluded.version,stopped=excluded.stopped,
            release_at=excluded.release_at,during_call=excluded.during_call""",
            (owner, current["version"] + 1, stopped, at, calls),
        )
        ctl.event(c, owner, "protection." + action, mode="demo")
        return status(c, owner)


class TransferFeedback(ctl.Input):
    kind: Literal["pressure", "false_hold"]
    reference: str = Field(pattern="^[a-f0-9]{32}$")


@router.post("/feedback")
def feedback(req: Request, d: TransferFeedback):
    import support

    with s.db(True) as c:
        owner = s.user(c, req)
        key = (owner, d.kind, d.reference)
        existing = c.execute(
            "SELECT ticket FROM transfer_feedback WHERE owner=? AND kind=? AND reference=?",
            key,
        ).fetchone()
        if existing:
            return {"ticket": existing["ticket"]}
        if d.kind == "pressure":
            row = c.execute(
                "SELECT -amount FROM ledger WHERE name=? AND tx=? AND amount<0 AND counterparty IS NOT NULL",
                (owner, d.reference),
            ).fetchone()
            body = "Сообщаю о давлении при выполненном учебном переводе."
        else:
            row = c.execute(
                "SELECT amount FROM holds WHERE owner=? AND id=?", (owner, d.reference)
            ).fetchone()
            body = "Прошу проверить ошибочную паузу учебного перевода."
        if not row:
            s.error("Операция недоступна", 404)
        now = s.now()
        ticket = c.execute(
            "INSERT INTO tickets(client,topic,created,due) VALUES(?,'payment',?,?)",
            (owner, now, now + support.SLA["payment"]),
        ).lastrowid
        c.execute("INSERT INTO transfer_feedback VALUES(?,?,?,?)", (*key, ticket))
        support.message(
            c,
            ticket,
            owner,
            "web",
            body
            + " Сумма в копейках — "
            + str(row[0])
            + ". Номер обращения — "
            + str(ticket),
        )
        return {"ticket": ticket}


# Two chronological cohorts from a fictitious ledger. "None" is unknown,
# not evidence of either fraud or legitimate use. Values here are kopecks.
# amount, sent this minute, has previous dealings, no large history, cooldown,
# reported pressure, risk label, simulated wait in seconds if held.
COHORTS = (
    (
        (11000, 0, False, True, False, False, False, 60),
        (8300000, 0, False, True, True, False, True, 900),
        (3400000, 2900000, True, True, False, False, True, 60),
        (2900000, 3100000, True, True, False, False, False, 60),
        (800000, 0, False, True, False, False, True, 60),
        (3100000, 4100000, True, True, False, False, False, 60),
        (750000, 0, False, True, False, True, True, 60),
        (9200000, 0, True, False, True, False, False, 900),
        (4400000, 1600000, True, True, False, False, None, 60),
        (4100000, 2100000, True, True, False, False, True, 60),
    ),
    (
        (3700000, 2000000, True, True, False, False, True, 60),
        (150000, 0, False, True, False, False, None, 60),
        (9100000, 0, False, True, True, False, False, 900),
        (6250000, 0, False, True, False, False, False, 60),
        (4400000, 2000000, True, True, False, False, False, 60),
        (5600000, 2100000, True, False, False, False, True, 60),
        (6100000, 0, True, False, False, True, True, 60),
        (3000000, 3150000, True, True, False, False, True, 60),
        (3150000, 2400000, True, True, False, False, False, 60),
        (2150000, 0, False, True, False, False, True, 60),
    ),
)


class Trial(ctl.Input):
    percent: int = Field(ge=60, le=100, strict=True)
    miss_cost: int = Field(ge=0, le=1_000_000, strict=True)
    minute_cost: int = Field(ge=0, le=100_000, strict=True)
    first: Literal["large", "series", "cooldown", "change", "velocity", "pressure"]
    second: Literal["large", "series", "cooldown", "change", "velocity", "pressure"]


def compare_rule(cohort, d, percent):
    import transfer_guard as tg

    known = missed = false_alarm = unresolved = risky = seconds = overlap = 0
    accuracy = {"new": [0, 0], "returning": [0, 0]}
    stops = []
    for amount, previous, history, first, cooldown, pressure, label, wait in cohort:
        result = tg.assess(
            amount,
            delay_active=cooldown,
            first_large=first,
            previous=previous,
            threshold=7_000_000,
            pressure=pressure,
            early_percent=percent,
        )
        hits = set(result.alerts + result.mandatory)
        overlap += int({d.first, d.second} <= hits)
        stops.append(result.stop)
        if label is None:
            unresolved += 1
            continue
        known += 1
        risky += label
        missed += label and not result.stop
        if result.stop and not label:
            false_alarm += 1
            seconds += wait
        group = accuracy["returning" if history else "new"]
        group[0] += result.stop == label
        group[1] += 1
    return {
        "percent": percent,
        "known": known,
        "unresolved": unresolved,
        "risky": risky,
        "missed": missed,
        "false_alarm": false_alarm,
        "seconds": seconds,
        "overlap": overlap,
        "cost": missed * d.miss_cost + seconds * d.minute_cost // 60,
        "accuracy": accuracy,
        "stops": stops,
    }


@router.post("/trial")
def trial(req: Request, d: Trial):
    import transfer_guard as tg

    with s.db() as c:
        s.user(c, req)
    if d.first == d.second:
        s.error("Выберите два разных правила")
    reports = []
    for cohort in COHORTS:
        base = compare_rule(cohort, d, tg.EARLY_PERCENT)
        candidate = compare_rule(cohort, d, d.percent)
        changed = [
            i
            for i, (a, b) in enumerate(
                zip(base.pop("stops"), candidate.pop("stops")), 1
            )
            if a != b
        ]
        reports.append({"base": base, "candidate": candidate, "changed": changed})
    return {"reports": reports, "version": tg.RULE_VERSION}


class SecondOpinion(ctl.Input):
    decision: Literal["pause", "pass"]


@router.post("/opinion")
def opinion(req: Request, d: SecondOpinion):
    import bank_safety

    with s.db(True) as c:
        actor = s.user(c, req)
        bank_safety.staff(c, req, actor)
        # Synthetic case only, no customer information and no names in results.
        own = c.execute(
            "SELECT * FROM trial_opinions WHERE actor=?", (actor,)
        ).fetchone()
        if own and own["decision"] != d.decision:
            s.error("Оценка уже зафиксирована", 409)
        if not own:
            c.execute(
                "INSERT INTO trial_opinions VALUES(?,?,?)", (actor, d.decision, s.now())
            )
        votes = ctl.rows(c, "SELECT decision FROM trial_opinions ORDER BY at,rowid")
        return {
            "first": votes[0]["decision"] if len(votes) > 1 else None,
            "mine": d.decision,
            "others": len(votes) - 1,
            "paused": sum(row["decision"] == "pause" for row in votes),
        }


@router.get("")
def view(req: Request):
    with s.db() as c:
        return status(c, s.user(c, req))
