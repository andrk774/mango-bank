"""Read-only gateway polling. Neither a redirect nor a register changes payment state."""

import asyncio
import contextlib
import datetime as dt
import json
import logging
import os
import secrets
import time
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import Field

import payments as pay
import store as s
from controls import Input, event, rows, shop, shops

logger = logging.getLogger(__name__)
router = APIRouter()
ALLOWED = {
    "unknown": {"pending", "paid", "cancelled", "partial_refund", "refunded"},
    "pending": {"paid", "cancelled", "partial_refund", "refunded"},
    "paid": {"partial_refund", "refunded"},
    "partial_refund": {"refunded"},
    "refunded": set(),
    "cancelled": set(),
}
ERRORS = (pay.Unverified, TypeError, ValueError, KeyError, OSError, AttributeError)
RETRIES = (30, 90, 300, 900, 1800, 3600, 10800, 21600, 43200)
RULES = {
    "mismatch": 1,
    "retry": 1,
    "amount": 1,
    "timeout": 1,
    "transition": 1,
    "store": 1,
    "identity": 1,
    "late_refund": 1,
}
CRITICAL = {"mismatch", "amount", "transition", "store", "identity", "late_refund"}


def used(c, owner, actor, role):
    c.execute(
        "INSERT OR REPLACE INTO shop_usage VALUES(?,?,?,?)",
        (owner, actor, role, s.now()),
    )


def evaluate(rule, version, inputs):
    if version != 1:
        return None
    if rule == "retry":
        return inputs["repetitions"] >= 3 and inputs["window"] <= 60
    if rule == "amount":
        return inputs["new"] >= max(100000, inputs["previous"] * 10)
    return bool(inputs["mismatch"])


def flag(c, bid, rule, signal, inputs=None):
    if rule in os.getenv("BANK_DISABLED_RULES", "").split(","):
        return
    if inputs is None:
        inputs = {"mismatch": signal}
    if not evaluate(rule, RULES[rule], inputs):
        return
    encoded = json.dumps(inputs, sort_keys=True)
    case = c.execute(
        "SELECT * FROM flags WHERE bill=? AND rule=? AND version=?",
        (bid, rule, RULES[rule]),
    ).fetchone()
    if not case:
        c.execute(
            "INSERT INTO flags(bill,rule,version,evidence,inputs,opened) VALUES(?,?,?,?,?,?)",
            (bid, rule, RULES[rule], signal, encoded, s.now()),
        )
    elif rule in CRITICAL and (
        case["decision"] in ("dismiss", "resolved") or encoded != case["inputs"]
    ):
        if encoded == case["inputs"] and signal.startswith("Реестр · "):
            return
        if (
            case["decision"] in ("dismiss", "resolved")
            and not c.execute(
                "SELECT 1 FROM risk_history WHERE flag=?", (case["id"],)
            ).fetchone()
        ):
            # Keep the decision on a case that predates the history table.
            c.execute(
                """INSERT INTO risk_history(flag,opened,evidence,inputs,decision,reviewer)
                   SELECT id,opened,evidence,inputs,decision,reviewer FROM flags WHERE id=?""",
                (case["id"],),
            )
        # An earlier decision or first vote must never release a new discrepancy.
        c.execute("DELETE FROM risk_votes WHERE flag=?", (case["id"],))
        c.execute(
            """UPDATE flags SET decision=NULL,reviewer=NULL,evidence=?,inputs=?,opened=?
               WHERE id=?""",
            (signal, encoded, s.now(), case["id"]),
        )


def confirmed_refund(c, current, status, previous, cumulative):
    if status not in {"partial_refund", "refunded"}:
        return
    if status == "refunded":
        cumulative = current["amount"]
    if status == current["status"] and (cumulative is None or previous == cumulative):
        return
    bid = current["id"]
    c.execute(
        "INSERT INTO refund_changes(bill,at,amount,cumulative) VALUES(?,?,?,?)",
        (
            bid,
            s.now(),
            cumulative - (previous or 0) if cumulative else None,
            cumulative,
        ),
    )
    issued = c.execute("SELECT number FROM fulfillment WHERE bill=?", (bid,)).fetchone()
    if issued:
        signal = f"Возврат после выдачи № {issued[0]}"
        flag(c, bid, "late_refund", signal, {"mismatch": signal, "total": cumulative})


def log(c, b, stage, actor="worker"):
    event(c, actor, stage, b["id"], b["mode"])


def record(c, b, phase):
    if b["gateway"] != "demo":
        c.execute("INSERT OR IGNORE INTO funnel VALUES(?,?)", (b["id"], phase))


def register(c, b, actor):
    c.execute("INSERT INTO checks(bill) VALUES(?)", (b["id"],))
    log(c, b, "bill.created", actor)
    record(c, b, "created")
    if b["gateway"] == "demo":
        return
    hist = rows(
        c,
        "SELECT id,amount,created FROM bills WHERE name=? AND gateway=? AND mode=? AND store=? AND id!=? ORDER BY rowid DESC LIMIT 1",
        b["name"],
        b["gateway"],
        b["mode"],
        b["store"],
        b["id"],
    )
    if hist:
        flag(
            c,
            b["id"],
            "amount",
            "Рост ≥10× и сумма ≥1000 ₽",
            {"new": b["amount"], "previous": hist[0]["amount"]},
        )
    # Anchor a burst on its earliest equal amount, even after unrelated orders.
    series = rows(
        c,
        """SELECT id,created FROM bills
        WHERE name=? AND gateway=? AND mode=? AND store=? AND amount=?
        AND created BETWEEN ? AND ? AND id!=? ORDER BY created,rowid LIMIT 2""",
        b["name"],
        b["gateway"],
        b["mode"],
        b["store"],
        b["amount"],
        b["created"] - 60,
        b["created"],
        b["id"],
    )
    if len(series) == 2:
        flag(
            c,
            series[0]["id"],
            "retry",
            "≥3 одинаковых сумм за 60 секунд",
            {
                "repetitions": len(series) + 1,
                "window": b["created"] - series[0]["created"],
            },
        )


def mark(c, b, status, actor):
    bid = b["id"]
    c.execute(
        "UPDATE bills SET status=?,url=CASE WHEN ?='pending' THEN url ELSE NULL END WHERE id=?",
        (status, status, bid),
    )
    if status in pay.FINAL:
        c.execute("DELETE FROM reminders WHERE bill=?", (bid,))
        c.execute("DELETE FROM notices WHERE kind='bill' AND ref=?", (bid,))
    if status == "paid":
        c.execute(
            "UPDATE checks SET paid=coalesce(paid,?) WHERE bill=?", (s.now(), bid)
        )
        record(c, b, "paid")
    if status == "partial_refund":
        c.execute(
            "UPDATE checks SET paid=coalesce(paid,?) WHERE bill=?", (s.now(), bid)
        )
    c.execute(
        """INSERT INTO delivery(id,bill,status,created,due)
        SELECT ?,bill,?,?,? FROM partners WHERE bill=?""",
        (secrets.token_hex(16), status, s.now(), s.now(), bid),
    )
    log(c, b, "status." + status, actor)


def verify(bid, req=None, remote=""):
    """Claim in one transaction, call provider outside SQLite, compare and set."""
    lease = secrets.token_hex(16)
    with s.db(True) as c:
        actor = s.user(c, req) if req else "worker"
        if req:
            p, _ = shop(c, actor, "check", req=req)
        else:
            p = c.execute(
                "SELECT p.* FROM bills b JOIN profiles p ON p.name=b.name WHERE b.id=? AND p.merchant=1",
                (bid,),
            ).fetchone()
            if not p:
                return
        b = c.execute(
            "SELECT * FROM bills WHERE name=? AND id=?", (p["name"], bid)
        ).fetchone()
        if not b:
            s.error("Счёт не найден", 404)
        b = dict(b)
        job = c.execute("SELECT * FROM checks WHERE bill=?", (bid,)).fetchone()
        if not job:
            c.execute("INSERT INTO checks(bill) VALUES(?)", (bid,))
            job = c.execute("SELECT * FROM checks WHERE bill=?", (bid,)).fetchone()
        if not req and (not job["due"] or job["due"] > s.now()):
            return
        cfg = pay.enabled(c, p).get(b["gateway"])
        if not cfg or b["gateway"] == "demo" or cfg[:2] != (b["mode"], b["store"]):
            if req:
                s.error("Проверьте режим и настройки магазина", 409)
            c.execute(
                "UPDATE checks SET due=?,failures=failures+1 WHERE bill=?",
                (s.now() + 900, bid),
            )
            flag(c, bid, "store", "Профиль магазина не совпал")
            return
        if not b["remote"] and not req:
            # Never trust an ID in a notification until the merchant API has
            # matched the store, order, mode, currency and exact amount.
            candidate = c.execute(
                """SELECT ref FROM inbox WHERE bill=? AND delivered IS NOT NULL
                   AND kind LIKE 'payment.%' ORDER BY delivered DESC,rowid DESC LIMIT 1""",
                (bid,),
            ).fetchone()
            if not candidate:
                c.execute("UPDATE checks SET due=NULL WHERE bill=?", (bid,))
                return
            remote = candidate[0]
        if not b["remote"]:
            b["remote"] = remote
        if not b["remote"]:
            s.error("Укажите ID платежа из кабинета продавца")
        if remote and remote != b["remote"]:
            s.error("ID не совпадает", 409)
        if job["until_at"] > s.now():
            if req:
                s.error("Сверка уже выполняется", 409)
            return
        c.execute(
            "UPDATE checks SET until_at=?,lease=? WHERE bill=?",
            (s.now() + 90, lease, bid),
        )
        log(c, b, "check.start", actor)
        if req:
            used(c, p["name"], actor, "check")
        # Freeze the exact set before the request. A notification can arrive
        # during the provider read, even within the same UTC second.
        hints = c.execute(
            """SELECT i.ref FROM inbox i LEFT JOIN refund_checks r USING(bill,kind,ref)
               WHERE i.bill=? AND i.kind='refund.succeeded' AND r.checked IS NULL""",
            (bid,),
        ).fetchall()
    failure = None
    started = time.monotonic_ns()
    try:
        status = pay.reconcile(b, cfg)
    except ERRORS as exc:
        failure = (
            "timeout"
            if isinstance(exc, OSError) or isinstance(exc.__cause__, OSError)
            else "mismatch"
        )
    elapsed = max(0, (time.monotonic_ns() - started) // 1000000)
    with s.db(True) as c:
        current = c.execute(
            "SELECT b.*,j.lease,j.tries FROM bills b JOIN checks j ON b.id=j.bill WHERE b.id=?",
            (bid,),
        ).fetchone()
        if not current or current["lease"] != lease:
            if req:
                s.error("Статус обновился. Повторите проверку", 409)
            return
        active = c.execute(
            "SELECT * FROM profiles WHERE name=? AND merchant=1", (current["name"],)
        ).fetchone()
        if pay.enabled(c, active).get(b["gateway"], ())[:2] != (b["mode"], b["store"]):
            failure = "store"
        if not failure:
            if current["remote"] and current["remote"] != b["remote"]:
                failure = "identity"
            elif (
                status != current["status"] and status not in ALLOWED[current["status"]]
            ):
                failure = "transition"
            elif c.execute(
                "SELECT 1 FROM bills WHERE id!=? AND gateway=? AND store=? AND remote=?",
                (bid, b["gateway"], b["store"], b["remote"]),
            ).fetchone():
                failure = "identity"
        if not failure:
            prior = c.execute("SELECT refund FROM sales WHERE id=?", (bid,)).fetchone()[
                0
            ]
        if not failure and "_refund" in b:
            if prior and prior > b["_refund"]:
                failure = "mismatch"
            else:
                c.execute(
                    "INSERT INTO refunds VALUES(?,?) ON CONFLICT(bill) DO UPDATE SET amount=excluded.amount",
                    (bid, b["_refund"]),
                )
        if not failure:
            confirmed_refund(c, current, status, prior, b.get("_refund"))
            for hint in hints:
                c.execute(
                    """INSERT OR IGNORE INTO refund_checks
                       SELECT bill,kind,ref,? FROM inbox
                       WHERE bill=? AND kind='refund.succeeded' AND ref=?""",
                    (s.now(), bid, hint[0]),
                )
                c.execute(
                    """UPDATE inbox SET delivered=coalesce(delivered,?)
                       WHERE bill=? AND kind='refund.succeeded' AND ref=?""",
                    (s.now(), bid, hint[0]),
                )
            c.execute("UPDATE bills SET remote=? WHERE id=?", (b["remote"], bid))
            if current["status"] != status:
                mark(c, b, status, actor)
            elif status == "paid":
                c.execute(
                    "UPDATE checks SET paid=coalesce(paid,?) WHERE bill=?",
                    (s.now(), bid),
                )
            if b["mode"] == "test" and status == "paid":
                c.execute(
                    "UPDATE vendors SET review=? WHERE gateway=?",
                    (s.now(), b["gateway"]),
                )
        else:
            status = current["status"]
            flag(
                c,
                bid,
                failure,
                (
                    "Ошибка сверки"
                    if failure != "transition"
                    else "Недопустимый переход из " + status
                ),
            )
            log(c, b, "check." + failure, actor)
        c.execute(
            """INSERT INTO gateway_metrics VALUES(?,?,?,1,?,?,?)
            ON CONFLICT(hour,gateway,mode) DO UPDATE SET calls=calls+1,
            errors=errors+excluded.errors,total_ms=total_ms+excluded.total_ms,
            peak_ms=max(peak_ms,excluded.peak_ms)""",
            (
                s.now() // 3600,
                b["gateway"],
                b["mode"],
                int(bool(failure)),
                elapsed,
                elapsed,
            ),
        )
        attempt = current["tries"] if not req else 0
        due = (
            None
            if (status in pay.FINAL and not (not req and failure == "timeout"))
            or attempt >= len(RETRIES)
            or (not current["remote"] and failure and (req or failure != "timeout"))
            else s.now() + RETRIES[attempt]
        )
        c.execute(
            """UPDATE checks SET due=?,tries=?,until_at=0,lease=NULL,
            checked=?,failures=CASE WHEN ? THEN failures+1 ELSE 0 END WHERE bill=?""",
            (due, attempt + 1, s.now(), int(bool(failure)), bid),
        )
        if not failure:
            log(c, b, "check.confirmed", actor)
        if (
            due is None
            and attempt >= len(RETRIES)
            and (failure or status not in pay.FINAL)
        ):
            log(c, b, "check.exhausted", actor)
    if failure and req:
        s.error(
            "Ответ не подтверждён. Проверьте заказ у провайдера.",
            409 if failure == "transition" else 502,
        )


def health(c):
    groups = rows(
        c,
        """SELECT b.name,b.gateway,b.mode,
      min(CASE WHEN b.status IN ('pending','unknown') THEN b.created END) oldest,
      max(CASE WHEN b.status IN ('pending','unknown') THEN j.failures ELSE 0 END) errors
      FROM bills b JOIN checks j ON b.id=j.bill WHERE b.gateway!='demo' GROUP BY 1,2,3""",
    )
    for g in groups:
        where = (g["name"], g["gateway"], g["mode"])
        for kind, active in [
            ("lag", g["oldest"] is not None and s.now() - g["oldest"] >= 900),
            ("api", g["errors"] > 0),
        ]:
            if active:
                c.execute(
                    "INSERT OR IGNORE INTO alerts(owner,gateway,mode,kind,opened) VALUES(?,?,?,?,?)",
                    (*where, kind, s.now()),
                )
            else:
                c.execute(
                    "UPDATE alerts SET closed=? WHERE owner=? AND gateway=? AND mode=? AND kind=? AND closed IS NULL",
                    (s.now(), *where, kind),
                )


def tick():
    import compare_ops
    import internet
    from connectors import dispatch
    from services import maintenance

    with s.db(True) as c:
        maintenance(c)
        compare_ops.maintenance(c)
        internet.maintenance(c)
        dispatch(c)
        health(c)
        jobs = rows(
            c,
            "SELECT bill FROM checks WHERE due<=? AND until_at<=? ORDER BY due LIMIT 8",
            s.now(),
            s.now(),
        )
    for j in jobs:
        verify(j["bill"])
    with s.db(True) as c:
        if jobs:
            health(c)
        c.execute("INSERT OR REPLACE INTO heartbeat VALUES(1,?)", (s.now(),))
        from operational_assurance import flush_http, monitor_worker

        monitor_worker(c)
    flush_http()


async def worker():
    while True:
        try:
            # Cancellation cannot stop a Python thread. Finish its bounded tick
            # before lifespan shutdown returns, preserving the claim/commit pair.
            running = asyncio.create_task(asyncio.to_thread(tick))
            try:
                await asyncio.shield(running)
            except asyncio.CancelledError:
                with contextlib.suppress(Exception):
                    await running
                raise
        except Exception as exc:
            # Keep the worker alive without exposing gateway responses in the log.
            # Preserve the call stack, but discard the original message and chain.
            safe = RuntimeError(type(exc).__name__).with_traceback(exc.__traceback__)
            logger.exception("bank maintenance failed", exc_info=safe)
        await asyncio.sleep(15)


@router.post("/api/bills/{bid}/open")
def open_payment(req: Request, bid: str, copy: bool = False):
    with s.db(True) as c:
        n = s.user(c, req)
        p, _ = shop(c, n, "issue", req=req)
        b = c.execute(
            "SELECT * FROM bills WHERE id=? AND name=?", (bid, p["name"])
        ).fetchone()
        if (
            not b
            or not b["url"]
            or b["status"] != "pending"
            or s.now() >= b["created"] + pay.LINK_TTL
        ):
            s.error("Оплата недоступна", 404)
        if pay.enabled(c, p).get(b["gateway"], ())[:2] != (b["mode"], b["store"]):
            s.error("Профиль изменился", 409)
        if not copy:
            record(c, b, "opened")
        log(c, b, "link.copy" if copy else "link.open", n)
        return {"url": b["url"]}


class StatementRow(Input):
    order: str = Field(pattern="^[a-f0-9]{32}$")
    remote: str = Field(pattern=r"^[a-zA-Z0-9_-]{0,64}$")
    shop: str = Field(pattern=r"^[a-zA-Z0-9_.-]{1,80}$")
    amount: int = Field(strict=True, gt=0, le=100000000)
    refund: int | None = Field(default=None, strict=True, ge=0, le=100000000)
    currency: str = Field(max_length=3)
    status: Literal["paid", "cancelled", "refunded", "partial_refund", "pending"]


class Statement(Input):
    provider: Literal["tbank", "yookassa"]
    mode: Literal["test", "live"]
    lines: list[StatementRow] = Field(max_length=500)
    day: dt.date | None = None
    offset_minutes: int = Field(default=0, strict=True, ge=-720, le=840)
    complete: bool = Field(default=False, strict=True)
    declared_count: int | None = Field(default=None, ge=0, strict=True)
    declared_total: int | None = Field(default=None, ge=0, strict=True)


def registry_versions(c, owner, d, store):
    scope = (owner, d.provider, d.mode, store, str(d.day), d.offset_minutes)
    row = c.execute(
        """SELECT fingerprints FROM shop_registers WHERE owner=? AND provider=?
           AND mode=? AND shop=? AND day=? AND offset_minutes=? ORDER BY id DESC LIMIT 1""",
        scope,
    ).fetchone()
    before = json.loads(row[0]) if row else {}
    after = {x.order: s.digest(x.model_dump_json()) for x in d.lines}
    if not row or before != after:
        c.execute(
            "INSERT INTO shop_registers VALUES(NULL,?,?,?,?,?,?,?,?)",
            (*scope, json.dumps(after), s.now()),
        )
    if row:
        return {
            "added": sorted(after.keys() - before.keys()),
            "removed": sorted(before.keys() - after.keys()),
            "changed": sorted(
                k for k in before.keys() & after.keys() if before[k] != after[k]
            ),
        }


@router.post("/api/registry")
def compare(req: Request, d: Statement):
    if (not d.lines or d.complete or d.offset_minutes) and not d.day:
        s.error("Для полного или пустого реестра укажите день")
    count = len(d.lines)
    total = sum(x.amount for x in d.lines)
    incomplete = d.declared_count not in (None, count) or d.declared_total not in (
        None,
        total,
    )
    result = []
    seen = set()
    with s.db(True) as c:
        n = s.user(c, req)
        p, _ = shop(c, n, "check", req=req)
        cfg = pay.enabled(c, p).get(d.provider)
        if not cfg or cfg[0] != d.mode:
            s.error("Нет такого подключения", 409)
        scope = (p["name"], d.provider, d.mode, cfg[1])
        for x in d.lines:
            if x.order in seen:
                s.error("Дублирующийся заказ")
            seen.add(x.order)
            b = c.execute(
                "SELECT * FROM sales WHERE id=? AND name=? AND gateway=? AND mode=? AND store=?",
                (x.order, *scope),
            ).fetchone()
            if not b:
                result.append(
                    {"order": x.order, "issues": ["unknown"], "differences": {}}
                )
                continue
            expected = {
                "currency": "RUB",
                "shop": b["store"],
                "amount": b["amount"],
                "remote": b["remote"],
                "status": b["status"],
            }
            if x.refund is not None or x.status in ("partial_refund", "refunded"):
                expected["refund"] = b["refund"]
            differences = {}
            for key, value in expected.items():
                actual = getattr(x, key)
                if value != actual or key == "refund" and value is None:
                    diff = {"expected": value, "actual": actual}
                    if key in ("amount", "refund") and None not in (actual, value):
                        diff["delta"] = actual - value
                    differences[key] = diff
            if differences:
                signal = "Реестр · " + ", ".join(differences)
                flag(
                    c,
                    x.order,
                    "mismatch",
                    signal,
                    {"mismatch": signal, "differences": differences},
                )
            result.append(
                {
                    "order": x.order,
                    "issues": list(differences),
                    "differences": differences,
                }
            )
        if d.complete and not incomplete:
            start = (
                int(dt.datetime.combine(d.day, dt.time(), tzinfo=dt.UTC).timestamp())
                - 60 * d.offset_minutes
            )
            for (bid,) in c.execute(
                """SELECT id FROM sales WHERE name=? AND gateway=? AND mode=? AND store=?
                   AND paid>=? AND paid<? AND status IN ('paid','partial_refund','refunded')
                   ORDER BY paid,id""",
                (*scope, start, start + 86400),
            ):
                if bid not in seen:
                    result.append(
                        {"order": bid, "issues": ["missing"], "differences": {}}
                    )
                    flag(c, bid, "mismatch", "Нет в полном реестре за " + str(d.day))
        fingerprint = s.digest(d.model_dump_json() + json.dumps(result))
        if c.execute(
            "INSERT OR IGNORE INTO registers VALUES(?,?,?)",
            (p["name"], fingerprint, json.dumps(result)),
        ).rowcount:
            event(c, n, "registry.checked", fingerprint[:12], d.mode)
        used(c, p["name"], n, "check")
        if d.day or d.declared_count is not None or d.declared_total is not None:
            return {
                "rows": result,
                "count": count,
                "total": total,
                "incomplete": incomplete,
                "revisions": (
                    registry_versions(c, p["name"], d, cfg[1])
                    if d.day and not incomplete
                    else None
                ),
            }
        return result


class Verdict(Input):
    reason: Literal["review", "dismiss", "escalate", "resolved"]
    revision: str = Field(default="", max_length=64)


def risk_revision(c, f):
    latest = c.execute(
        "SELECT max(id) FROM risk_history WHERE flag=?", (f["id"],)
    ).fetchone()[0]
    return s.digest(
        json.dumps(
            [f[k] for k in ("id", "opened", "inputs", "decision", "reviewer")]
            + [latest]
        )
    )


@router.post("/api/risk/{fid}")
def decide(req: Request, fid: int, d: Verdict):
    with s.db(True) as c:
        n = s.user(c, req)
        p, _ = shop(c, n, "check", req=req)
        f = c.execute(
            """SELECT f.*,b.mode,b.id AS bid FROM flags f JOIN bills b ON b.id=f.bill
               WHERE f.id=? AND b.name=?""",
            (fid, p["name"]),
        ).fetchone()
        if not f:
            s.error("Сигнал не найден", 404)
        if f["decision"] in ("resolved", "dismiss"):
            s.error("Проверка уже закрыта", 409)
        if d.revision and d.revision != risk_revision(c, f):
            s.error("Материалы сигнала изменились. Проверьте решение ещё раз.", 409)
        assigned = f["reviewer"]
        if (
            assigned
            and "check" not in shops(c, assigned).get(p["name"], (None, set()))[1]
        ):
            c.execute("DELETE FROM risk_votes WHERE flag=?", (fid,))
            assigned = None
        pending = c.execute("SELECT * FROM risk_votes WHERE flag=?", (fid,)).fetchone()
        closing = d.reason in ("dismiss", "resolved")
        if pending:
            if pending["actor"] == n or pending["decision"] != d.reason:
                s.error("Нужно совпадающее решение другого проверяющего", 409)
            c.execute("DELETE FROM risk_votes WHERE flag=?", (fid,))
        elif f["decision"] == "review" and assigned and assigned != n:
            s.error("Сигнал уже взят в работу", 409)
        used(c, p["name"], n, "check")
        if closing and not pending and f["rule"] in CRITICAL:
            c.execute(
                "INSERT INTO risk_votes VALUES(?,?,?,?)", (fid, n, d.reason, s.now())
            )
            c.execute(
                "UPDATE flags SET decision='review',reviewer=? WHERE id=?", (n, fid)
            )
            event(c, n, f"risk.{fid}.propose.{d.reason}", f["bill"], f["mode"])
            return {"ok": True, "pending": True}
        if closing:
            c.execute(
                """INSERT INTO risk_history(flag,opened,closed,evidence,inputs,decision,reviewer,first_reviewer)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (
                    fid,
                    f["opened"],
                    s.now(),
                    f["evidence"],
                    f["inputs"],
                    d.reason,
                    n,
                    pending["actor"] if pending else None,
                ),
            )
        c.execute(
            "UPDATE flags SET decision=?,reviewer=? WHERE id=?", (d.reason, n, fid)
        )
        event(c, n, f"risk.{fid}.{d.reason}", f["bill"], f["mode"])
        return {"ok": True, "pending": False}


@router.get("/api/risk/{fid}/replay")
def replay(req: Request, fid: int):
    with s.db() as c:
        p, _ = shop(c, s.user(c, req), "check", req=req)
        f = c.execute(
            "SELECT f.* FROM flags f JOIN bills b ON b.id=f.bill WHERE b.name=? AND f.id=?",
            (p["name"], fid),
        ).fetchone()
        if not f:
            s.error("Сигнал не найден", 404)
        history = rows(
            c,
            """SELECT opened,closed,evidence,inputs,decision,reviewer,first_reviewer
                              FROM risk_history WHERE flag=? ORDER BY id DESC""",
            fid,
        )
        for entry in history:
            entry["differences"] = json.loads(entry.pop("inputs")).get(
                "differences", {}
            )
        inputs = json.loads(f["inputs"])
        return {
            "rule": f["rule"],
            "version": f["version"],
            "match": evaluate(f["rule"], f["version"], inputs),
            "differences": inputs.get("differences", {}),
            "history": history,
            "revision": risk_revision(c, f),
            "critical": f["rule"] in CRITICAL,
        }


def report(c, p, day, caps):
    owner = p["name"]
    start = int(dt.datetime.combine(day, dt.time(), tzinfo=dt.UTC).timestamp())
    return {
        "owner": owner,
        "gateways": list(pay.enabled(c, p)),
        "summary": rows(
            c,
            """SELECT b.gateway,b.mode,b.store,count(*) count,sum(b.net) total,sum(b.net IS NULL) unknown FROM sales b
         WHERE b.name=? AND b.paid>=? AND b.paid<? AND b.status IN ('paid','partial_refund') GROUP BY 1,2,3""",
            owner,
            start,
            start + 86400,
        ),
        "funnel": rows(
            c,
            "SELECT gateway,mode,store,event,count(*) count FROM funnel f JOIN bills b ON b.id=f.bill WHERE name=? GROUP BY 1,2,3,4",
            owner,
        ),
        "refunds": rows(
            c,
            """SELECT gateway,mode,store,count(*) count,sum(r.amount) total,sum(r.amount IS NULL) unknown
               FROM refund_changes r JOIN bills b ON b.id=r.bill
               WHERE b.name=? AND r.at>=? AND r.at<? GROUP BY 1,2,3""",
            owner,
            start,
            start + 86400,
        ),
        "cohorts": rows(
            c,
            """SELECT date(created,'unixepoch','-6 days','weekday 1') week,gateway,mode,
                      count(*) count,sum(status IN ('paid','partial_refund','refunded')) paid
               FROM bills WHERE name=? GROUP BY 1,2,3 ORDER BY week DESC LIMIT 52""",
            owner,
        ),
        "delays": (
            rows(
                c,
                """SELECT b.mode,b.gateway,
               CASE WHEN b.remote IS NULL THEN 'Нет номера у провайдера'
                    WHEN j.failures>0 THEN 'Ошибка сверки' ELSE 'Ждём ответа' END reason,
               CASE WHEN ?-b.created<900 THEN 'До 15 минут'
                    WHEN ?-b.created<3600 THEN '15–59 минут' ELSE 'Час и более' END age,
               count(*) count,sum(b.amount) total FROM bills b LEFT JOIN checks j ON b.id=j.bill
               WHERE b.name=? AND b.status IN ('unknown','pending') AND b.gateway!='demo'
               GROUP BY 1,2,3,4""",
                s.now(),
                s.now(),
                owner,
            )
            if "check" in caps
            else []
        ),
        "paid": (
            rows(
                c,
                """SELECT b.id,b.title,b.gateway,b.mode,b.paid,b.checked FROM sales b
               WHERE b.name=? AND b.status='paid' AND b.mode='test'
               ORDER BY b.checked,b.id LIMIT 50""",
                owner,
            )
            if "check" in caps
            else []
        ),
        "signals": (
            rows(
                c,
                """SELECT f.id,f.rule,f.version,f.bill,f.decision,f.evidence,f.opened,f.reviewer,
                      v.decision proposed FROM flags f JOIN bills b ON b.id=f.bill
               LEFT JOIN risk_votes v ON v.flag=f.id WHERE b.name=?
               ORDER BY coalesce(f.decision IN ('dismiss','resolved'),0),f.opened DESC,f.id DESC LIMIT 100""",
                owner,
            )
            if "check" in caps
            else []
        ),
        "alerts": (
            rows(
                c, "SELECT * FROM alerts WHERE owner=? ORDER BY id DESC LIMIT 50", owner
            )
            if "check" in caps
            else []
        ),
        "queue": (
            rows(
                c,
                """SELECT b.id,b.gateway,b.mode,j.due,j.tries,j.failures,j.checked,? - b.created age FROM bills b JOIN checks j ON b.id=j.bill WHERE b.name=? AND b.status IN ('unknown','pending') AND b.gateway!='demo' ORDER BY b.created LIMIT 100""",
                s.now(),
                owner,
            )
            if "check" in caps
            else []
        ),
        "traces": (
            rows(
                c,
                "SELECT a.at,a.event,a.ref,a.environment FROM audit a JOIN bills b ON b.id=a.ref WHERE b.name=? ORDER BY a.id DESC LIMIT 100",
                owner,
            )
            if "check" in caps
            else []
        ),
    }
