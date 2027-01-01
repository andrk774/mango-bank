"""Server-side controls for demo transfers. No scoring or authorisation of bank cards."""

import re
from datetime import UTC, datetime
from typing import Literal, NamedTuple

from fastapi import APIRouter, Request
from pydantic import Field

import controls as ctl
import store as s

router = APIRouter()
LARGE = 8_000_000


class Settings(ctl.Input):
    daily: int = Field(default=0, ge=0, le=1_000_000_000, strict=True)
    minute: int = Field(default=0, ge=0, le=100_000_000, strict=True)
    helper_limit: int = Field(default=0, ge=0, le=1_000_000_000, strict=True)
    only: bool = Field(default=False, strict=True)
    cooldown: bool = Field(default=False, strict=True)
    allowed: list[str] = Field(default_factory=list, max_length=100)
    blocked: list[str] = Field(default_factory=list, max_length=100)


def utc_day(at=None):
    return datetime.fromtimestamp(s.now() if at is None else at, UTC).date().isoformat()


def spent(c, owner, at=None):
    return c.execute(
        """SELECT coalesce(-sum(amount),0) FROM ledger
        WHERE name=? AND day=? AND counterparty IS NOT NULL AND amount<0""",
        (owner, utc_day(at)),
    ).fetchone()[0]


def totals(c, n):
    return c.execute(
        """SELECT coalesce(sum(amount),0) FROM (
          SELECT amount FROM holds WHERE owner=? AND state='waiting' AND expires>?
          UNION ALL SELECT amount FROM permissions WHERE owner=? AND state='pending' AND expires>?)""",
        (n, s.now(), n, s.now()),
    ).fetchone()[0]


def options(c, n):
    return c.execute("SELECT * FROM transfer_options WHERE owner=?", (n,)).fetchone()


class Revision(Settings):
    version: str = Field(pattern="^[0-9a-f]{64}$")


def revision(c, n):
    current = options(c, n)
    peers = c.execute(
        "SELECT kind,peer FROM transfer_contacts WHERE owner=? ORDER BY kind,peer", (n,)
    )
    return s.digest(
        repr((n, tuple(current) if current else None, list(map(tuple, peers))))
    )


@router.get("/api/transfer-controls")
def read(req: Request):
    with s.db() as c:
        n = s.user(c, req)
        row = options(c, n)
        result = Settings().model_dump()
        if row:
            result.update(
                daily=row["daily"],
                minute=row["minute"],
                helper_limit=row["helper_limit"],
                only=bool(row["list_only"]),
                cooldown=bool(row["cooldown"]),
            )
            for peer, kind in c.execute(
                "SELECT peer,kind FROM transfer_contacts WHERE owner=? ORDER BY peer",
                (n,),
            ):
                result[kind].append(peer)
        pending = totals(c, n)
        balance = c.execute(
            "SELECT SUM(amount) FROM ledger WHERE name=?", (n,)
        ).fetchone()[0]
        return dict(
            **result,
            version=revision(c, n),
            pending=pending,
            available=balance - pending,
            spent=spent(c, n),
            delay=delay(c, n),
            day=utc_day(),
        )


@router.post("/api/transfer-controls")
def save(req: Request, d: Revision):
    with s.db(True) as c:
        n = s.user(c, req)
        ctl.require_fresh(c, req)
        if d.version != revision(c, n):
            s.error("Защита изменена в другой вкладке. Откройте настройки заново", 409)
        if d.only and not d.allowed:
            s.error("Укажите разрешённых получателей")
        c.execute("DELETE FROM transfer_contacts WHERE owner=?", (n,))
        for kind in ("allowed", "blocked"):
            for login in sorted(set(getattr(d, kind))):
                if (
                    not re.fullmatch("[a-z][a-z0-9_.-]{1,39}", login)
                    or login == n
                    or not c.execute(
                        """SELECT 1 FROM profiles p JOIN profiles me ON me.name=?
                       WHERE p.name=? AND p.example=me.example""",
                        (n, login),
                    ).fetchone()
                ):
                    s.error("Проверьте логины в списках")
                c.execute(
                    "INSERT INTO transfer_contacts VALUES(?,?,?)", (n, login, kind)
                )
        c.execute(
            """INSERT OR REPLACE INTO transfer_options VALUES(?,?,?,?,?,?)""",
            (n, d.daily, d.minute, d.helper_limit, int(d.only), int(d.cooldown)),
        )
        ctl.event(c, n, "transfer.controls.updated", mode="demo")
        return {"ok": True}


def delay(c, n, at=None):
    r = c.execute(
        "SELECT until_at FROM guard_delay WHERE owner=? AND until_at>?",
        (n, s.now() if at is None else at),
    ).fetchone()
    return r[0] if r else 0


def helper_row(c, n):
    return c.execute(
        """SELECT g.helper,coalesce(a.status,'invited') AS status
        FROM guardians g LEFT JOIN guard_consent a ON g.owner=a.owner WHERE g.owner=?""",
        (n,),
    ).fetchone()


def need_helper(c, n, d, cfg, daily_total):
    guardian = helper_row(c, n)
    if not guardian:
        return None
    if guardian["status"] != "accepted":
        s.error(
            "Помощник не подтвердил участие. Проверьте раздел «Второе подтверждение»",
            409,
        )
    if cfg and cfg["helper_limit"] and daily_total < cfg["helper_limit"]:
        return None
    if guardian["helper"] == d.recipient:
        s.error(
            "Помощник не может одобрять перевод себе. Выберите другого помощника", 409
        )
    return guardian["helper"]


def validate(c, n, d, at):
    if d.return_of and d.amount > remaining(c, n, d.return_of, d.recipient):
        s.error("Сумма больше невозвращённого остатка", 409)
    cfg = options(c, n)
    if (
        cfg
        and cfg["list_only"]
        and not c.execute(
            "SELECT 1 FROM transfer_contacts WHERE owner=? AND kind='allowed' AND peer=?",
            (n, d.recipient),
        ).fetchone()
    ):
        s.error("Получателя нет в разрешённом списке", 409)
    if c.execute(
        "SELECT 1 FROM transfer_contacts WHERE owner=? AND kind='blocked' AND peer=?",
        (d.recipient, n),
    ).fetchone():
        s.error("Перевод этому получателю недоступен", 409)
    daily_total = d.amount
    if cfg and (cfg["daily"] or cfg["helper_limit"]):
        daily_total += spent(c, n, at)
    if cfg and cfg["daily"] and daily_total > cfg["daily"]:
        s.error("Дневной лимит демо-переводов исчерпан или будет превышен", 409)
    return need_helper(c, n, d, cfg, daily_total)


RULE_VERSION = "guard-2"
EARLY_PERCENT = 90
PAUSE_REASONS = {
    "cooldown": "После отключения помощника действует задержка",
    "large": "Первый крупный перевод этому получателю",
    "series": "Достигнут порог серии переводов за минуту",
}
RISK_REASONS = {
    "pressure": "Отправитель сообщил о давлении или просьбе незнакомца",
    "velocity": f"Серия за минуту достигла {EARLY_PERCENT}% порога или больше. Крупных переводов этому получателю ещё не было",
    "change": "Первый крупный перевод во время задержки после отключения помощника",
}
STOP_MESSAGE = (
    "Не переводите деньги под давлением. Завершите разговор и свяжитесь "
    "с получателем или банком по известному вам номеру."
)


class Assessment(NamedTuple):
    mandatory: tuple[str, ...]
    alerts: tuple[str, ...]

    @property
    def stop(self):
        return bool(self.mandatory or self.alerts)


def assess(
    amount,
    *,
    delay_active,
    first_large,
    previous,
    threshold,
    pressure,
    early_percent=EARLY_PERCENT,
):
    """Only observable facts enter this decision. Mandatory holds are unconditional."""
    mandatory = []
    alerts = []
    if pressure:
        alerts.append("pressure")
    if amount >= LARGE:
        if delay_active:
            mandatory.append("cooldown")
        if first_large:
            mandatory.append("large")
        if delay_active and first_large:
            alerts.append("change")
    if threshold and previous:
        total = previous + amount
        if total >= threshold:
            mandatory.append("series")
        if first_large and total * 100 >= threshold * early_percent:
            alerts.append("velocity")
    return Assessment(tuple(mandatory), tuple(alerts))


def pause(c, n, d, at):
    large = d.amount >= LARGE
    until = delay(c, n, at) if large else 0
    cfg = options(c, n)
    threshold = cfg["minute"] if cfg else 0
    prior = 0
    if threshold:
        prior = c.execute(
            """SELECT coalesce(sum(amount),0) FROM transfer_clock
              WHERE owner=? AND peer=? AND at>? AND at<=?""",
            (n, d.recipient, at - 60, at),
        ).fetchone()[0]
    needs_history = large or prior > 0
    first = (
        needs_history
        and not c.execute(
            "SELECT 1 FROM ledger WHERE name=? AND counterparty=? AND amount<=?",
            (n, d.recipient, -LARGE),
        ).fetchone()
    )
    findings = assess(
        d.amount,
        delay_active=bool(until),
        first_large=first,
        previous=prior,
        threshold=threshold,
        pressure=d.pressure,
    )
    return findings, until


def one_edit(a, b):
    if abs(len(a) - len(b)) > 1 or a == b:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = next((j for j, (x, y) in enumerate(zip(a, b)) if x != y), len(a))
    if len(a) < len(b):
        return a[i:] == b[i + 1 :]
    return a[i + 1 :] == b[i + 1 :] or (
        a[i : i + 2] == b[i : i + 2][::-1] and a[i + 2 :] == b[i + 2 :]
    )


def explain(c, n, d, balance, helper, at):
    repeat = c.execute(
        """SELECT tx,at FROM transfer_clock WHERE owner=? AND peer=?
             AND amount=? AND at>? AND at<=? ORDER BY at DESC,rowid DESC LIMIT 1""",
        (n, d.recipient, d.amount, at - 86400, at),
    ).fetchone()
    peers = c.execute(
        """SELECT counterparty FROM ledger WHERE name=? AND amount<0
            AND counterparty IS NOT NULL ORDER BY id DESC LIMIT 100""",
        (n,),
    )
    names = dict.fromkeys(r[0] for r in peers)
    similar = (
        []
        if d.recipient in names
        else [v for v in names if one_edit(v, d.recipient)][:3]
    )
    findings, until = pause(c, n, d, at)
    reasons = [PAUSE_REASONS[k] for k in findings.mandatory]
    reasons.extend(RISK_REASONS[k] for k in findings.alerts)
    return {
        "expected": s.digest(
            repr(
                (
                    fingerprint(d),
                    balance,
                    RULE_VERSION,
                    findings,
                    until,
                    helper,
                    repeat["tx"] if repeat else None,
                    similar,
                )
            )
        ),
        "after": balance - d.amount,
        "blocked": False,
        "pause": findings.stop,
        "alerts": findings.alerts,
        "mandatory": findings.mandatory,
        "warning": ". ".join(reasons),
        "ready": max(until, at + 60) if findings.stop else 0,
        "repeat": dict(repeat) if repeat else None,
        "similar": similar,
        "helper": helper,
    }


@router.get("/api/transfer-receipt/{tx}")
def receipt(req: Request, tx: str):
    with s.db() as c:
        n = s.user(c, req)
        r = c.execute(
            """SELECT l.tx,l.amount,l.counterparty,l.day,t.at,p.label,
               EXISTS(SELECT 1 FROM transfer_returns r
                    JOIN sent s ON s.name=r.owner AND s.k=r.k
                    WHERE r.owner=CASE WHEN l.amount<0 THEN l.name ELSE l.counterparty END
                      AND s.tx=l.tx) AS is_return
             FROM ledger l LEFT JOIN transfer_clock t ON t.tx=l.tx
             LEFT JOIN profiles p ON p.name=l.counterparty
             WHERE l.name=? AND l.tx=? AND l.counterparty IS NOT NULL""",
            (n, tx),
        ).fetchone()
        if not r:
            s.error("Квитанция не найдена", 404)
        out = dict(r, fee=0, is_return=bool(r["is_return"]))
        # Only link posted rows in the requesting user's own ledger.
        if r["is_return"]:
            linked = c.execute(
                """SELECT l.tx,l.amount FROM transfer_returns r
                   JOIN sent p ON p.name=r.owner AND p.k=r.k
                   JOIN ledger l ON l.tx=r.original AND l.name=? AND l.counterparty=?
                   WHERE p.tx=? AND r.owner=?""",
                (n, r["counterparty"], tx, n if r["amount"] < 0 else r["counterparty"]),
            ).fetchone()
            if linked:
                payer = n if linked["amount"] > 0 else r["counterparty"]
                peer = r["counterparty"] if payer == n else n
                out["pair"] = {
                    "tx": linked["tx"],
                    "amount": abs(linked["amount"]),
                    "outstanding": remaining(c, payer, linked["tx"], peer),
                }
        if r["amount"] > 0:
            out["remaining"] = remaining(c, n, tx, r["counterparty"])
        return out


class Answer(ctl.Input):
    action: Literal["accept", "leave"]


@router.post("/api/helper/{owner}")
def answer(req: Request, owner: str, d: Answer):
    with s.db(True) as c:
        n = s.user(c, req)
        ctl.require_fresh(c, req)
        current = helper_row(c, owner)
        if not current or current["helper"] != n or current["status"] == "left":
            s.error("Приглашение не найдено", 404)
        if d.action == "accept" and current["status"] != "invited":
            s.error("Приглашение уже обработано", 409)
        status = "accepted" if d.action == "accept" else "left"
        c.execute(
            "UPDATE guard_consent SET status=?,updated=? WHERE owner=?",
            (status, s.now(), owner),
        )
        c.execute("DELETE FROM guard_visibility WHERE owner=?", (owner,))
        if status == "left":
            c.execute(
                "UPDATE permissions SET state='revoked' WHERE owner=? AND state='pending'",
                (owner,),
            )
        ctl.event(c, n, "helper." + status, owner, "demo")
        return {"ok": True}


def fingerprint(d):
    # Keep stored keys compatible with transfers created before linked returns.
    return s.digest(d.model_dump_json(exclude=set() if d.return_of else {"return_of"}))


def original(c, owner, key):
    row = c.execute(
        "SELECT original FROM transfer_returns WHERE owner=? AND k=?", (owner, key)
    ).fetchone()
    return row[0] if row else ""


def remaining(c, owner, tx, peer):
    entry = c.execute(
        """SELECT amount FROM ledger
        WHERE tx=? AND name=? AND counterparty=? AND amount>0""",
        (tx, owner, peer),
    ).fetchone()
    if not entry:
        s.error("Исходное зачисление не найдено", 409)
    spent = c.execute(
        """SELECT coalesce(sum(l.amount),0) FROM transfer_returns r
        JOIN sent s ON s.name=r.owner AND s.k=r.k JOIN ledger l ON l.name=s.name AND l.tx=s.tx
        WHERE r.owner=? AND r.original=?""",
        (owner, tx),
    ).fetchone()[0]
    return entry[0] + spent


@router.post("/api/transfer-receipt/{tx}/hide-note")
def hide_note(req: Request, tx: str):
    """Remove the note only from the recipient's own copy of the transfer."""
    with s.db(True) as c:
        n = s.user(c, req)
        if not c.execute(
            """UPDATE ledger SET title=(SELECT label FROM profiles WHERE name=ledger.counterparty)
            WHERE name=? AND tx=? AND amount>0 AND counterparty IS NOT NULL""",
            (n, tx),
        ).rowcount:
            s.error("Входящий перевод не найден", 404)
        return {"ok": True}
