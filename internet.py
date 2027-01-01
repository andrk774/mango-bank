"""Demo-only ISP billing. Provider, card ledger and consents share one SQLite transaction."""

from dataclasses import asdict, dataclass
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field, StrictBool

import compare
import controls as ctl
import store as s
import transfer_guard as guard

router = APIRouter(prefix="/api/internet")
SCHEMA = """
CREATE TABLE IF NOT EXISTS net_verification(
 plan TEXT PRIMARY KEY, revision INTEGER NOT NULL, verified INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS net_contracts(
 id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES profiles, address TEXT NOT NULL,
 plan TEXT NOT NULL, started TEXT NOT NULL, line_up INTEGER NOT NULL DEFAULT 1,
 UNIQUE(owner,address));
CREATE TABLE IF NOT EXISTS net_bills(
 id TEXT PRIMARY KEY, contract TEXT NOT NULL REFERENCES net_contracts, month TEXT NOT NULL,
 amount INTEGER NOT NULL CHECK(amount>0), external INTEGER NOT NULL DEFAULT 0 CHECK(external BETWEEN 0 AND amount),
 auto_price INTEGER NOT NULL CHECK(auto_price BETWEEN 1 AND amount),
 discount INTEGER NOT NULL DEFAULT 0 CHECK(discount BETWEEN 0 AND amount-external),
 version INTEGER NOT NULL DEFAULT 0, credited INTEGER, restored INTEGER, next_check INTEGER, ticket INTEGER REFERENCES tickets,
 UNIQUE(contract,month));
CREATE TABLE IF NOT EXISTS net_bill_terms(
 bill TEXT PRIMARY KEY REFERENCES net_bills, plan TEXT NOT NULL, returned INTEGER NOT NULL CHECK(returned IN (0,1)));
CREATE INDEX IF NOT EXISTS net_ticket ON net_bills(ticket) WHERE ticket IS NOT NULL;
CREATE INDEX IF NOT EXISTS net_check ON net_bills(next_check) WHERE next_check IS NOT NULL;
CREATE TABLE IF NOT EXISTS net_receipts(
 bill TEXT PRIMARY KEY REFERENCES net_bills, tx TEXT NOT NULL UNIQUE, payer TEXT NOT NULL REFERENCES profiles,
 amount INTEGER NOT NULL CHECK(amount>0), paid INTEGER NOT NULL, channel TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS net_autopay(
 bill TEXT PRIMARY KEY REFERENCES net_bills, due INTEGER NOT NULL, cap INTEGER NOT NULL, state TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS net_due ON net_autopay(state,due);
CREATE TABLE IF NOT EXISTS net_grants(
 id TEXT PRIMARY KEY, bill TEXT NOT NULL UNIQUE REFERENCES net_bills,
 payer TEXT NOT NULL REFERENCES profiles, cap INTEGER NOT NULL, expires INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS net_delegate ON net_grants(payer);
CREATE TRIGGER IF NOT EXISTS net_freeze_revision BEFORE UPDATE OF frozen ON profiles WHEN NEW.frozen=1 AND OLD.frozen=0
BEGIN
 UPDATE net_bills SET version=version+1 WHERE contract IN
 (SELECT id FROM net_contracts WHERE owner=NEW.name)
 OR id IN (SELECT bill FROM net_grants WHERE payer=NEW.name);
END;
CREATE TRIGGER IF NOT EXISTS net_cancel_lock AFTER UPDATE OF frozen ON profiles WHEN NEW.frozen=1
BEGIN
 UPDATE net_autopay SET state='cancelled' WHERE state='active' AND bill IN
 (SELECT b.id FROM net_bills b JOIN net_contracts d ON b.contract=d.id WHERE d.owner=NEW.name);
 DELETE FROM net_grants WHERE payer=NEW.name OR bill IN
 (SELECT b.id FROM net_bills b JOIN net_contracts d ON b.contract=d.id WHERE d.owner=NEW.name);
END;
"""


@dataclass(frozen=True)
class Tariff:
    title: str
    speed: int
    monthly: int
    setup: int | None
    equipment: int | None
    promo: int = 0
    months: int = 0
    autopay_only: bool = False
    archived: bool = False

    def cost(self, offset, autopay=False):
        if self.equipment is None or (not offset and self.setup is None):
            return None
        promo = offset < self.months and (autopay or not self.autopay_only)
        return (
            (self.promo if promo else self.monthly)
            + self.equipment
            + (0 if offset else self.setup)
        )

    def year(self, autopay=False):
        if self.cost(0, autopay) is None:
            return None
        return sum(self.cost(i, autopay) for i in range(12))


# Fictional house inventory. A region or a partial street name is never a positive match.
TARIFFS = {
    "bay": Tariff("Бухта · Старт", 100, 70000, 90000, 0, 35000, 3),
    "ray": Tariff("Луч · Семейный", 300, 82000, 0, 8000, 55000, 6, True),
    "sky": Tariff("Высота · Гигабит", 1000, 120000, None, 12000),
    "old": Tariff("Старый порт · Архив", 50, 41000, 0, 0, archived=True),
}
HOUSES = {
    "Миасс, Учебная, 1": ("bay", "ray", "old"),
    "Миасс, Учебная, 2": ("ray", "sky"),
}
ID = Annotated[str, Field(pattern="^[a-f0-9]{32}$")]
Money = Annotated[int, Field(strict=True, ge=1, le=10000000)]
Time = Annotated[int, Field(strict=True, ge=1, le=4102444800)]
Plan = Annotated[str, Field(pattern="^[a-z]{2,16}$")]


def period():
    return guard.utc_day()[:7]


def months_between(start, end):
    return (int(end[:4]) - int(start[:4])) * 12 + int(end[5:]) - int(start[5:])


def verification(c, plan):
    if plan not in TARIFFS:
        s.error("Тариф не найден", 404)
    row = c.execute(
        "SELECT verified,revision FROM net_verification WHERE plan=?", (plan,)
    ).fetchone()
    return tuple(row) if row else (not TARIFFS[plan].archived, 0)


def eligibility(c, addr):
    for key, t in TARIFFS.items():
        verified, version = verification(c, key)
        if not verified:
            continue
        yield dict(
            **asdict(t),
            upload={"bay": 40, "ray": 150, "sky": 1000, "old": 10}[key],
            plan=key,
            revision=version,
            year=t.year(),
            year_auto=t.year(True),
            covered=key in HOUSES.get(addr, ()),
            first=t.cost(0),
        )


class Address(ctl.Input):
    address: str = Field(min_length=1, max_length=90)


@router.post("/coverage")
def coverage(req: Request, d: Address):
    with s.db() as c:
        s.user(c, req)
        return {"address": d.address, "offers": list(eligibility(c, d.address))}


class NetApply(Address):
    plan: Plan
    revision: int = Field(ge=0, le=2**31, strict=True)


class VerifyTariff(ctl.Input):
    plan: Plan
    revision: int = Field(ge=0, le=2**31, strict=True)
    verified: StrictBool


@router.post("/verify")
def verify(req: Request, d: VerifyTariff):
    compare.staff_network(req)
    with s.db(True) as c:
        actor = s.user(c, req)
        ctl.require(c, actor, "ops")
        ctl.require_fresh(c, req)
        _, version = verification(c, d.plan)
        if version != d.revision:
            s.error("Состояние уже изменилось", 409)
        c.execute(
            "INSERT OR REPLACE INTO net_verification VALUES(?,?,?)",
            (d.plan, version + 1, d.verified),
        )
        if not d.verified:
            cancel_permissions(c, plan=d.plan)
        ctl.event(
            c,
            actor,
            "internet.verified" if d.verified else "internet.suspended",
            d.plan,
        )
        return {"revision": version + 1}


def cancel_permissions(c, owner=None, plan=None):
    bills = """SELECT b.id FROM net_bills b JOIN net_contracts d ON d.id=b.contract
             LEFT JOIN net_bill_terms x ON b.id=x.bill WHERE (? IS NULL OR d.owner=?) AND (? IS NULL OR COALESCE(x.plan,d.plan)=?)"""
    args = (owner, owner, plan, plan)
    c.execute(
        "UPDATE net_autopay SET state='cancelled' WHERE state='active' AND bill IN ("
        + bills
        + ")",
        args,
    )
    c.execute(
        "DELETE FROM net_grants WHERE payer=? OR bill IN (" + bills + ")",
        (owner, *args),
    )


def create_bill(c, contract, month, amount, auto_price):
    ref = uuid4().hex
    c.execute(
        "INSERT OR IGNORE INTO net_bills(id,contract,month,amount,auto_price) VALUES(?,?,?,?,?)",
        (ref, contract, month, amount, auto_price),
    )
    return c.execute(
        "SELECT id FROM net_bills WHERE contract=? AND month=?", (contract, month)
    ).fetchone()[0]


@router.post("/connect")
def connect(req: Request, d: NetApply):
    with s.db(True) as c:
        owner = s.user(c, req)
        if verification(c, d.plan) != (True, d.revision) or d.plan not in HOUSES.get(
            d.address, ()
        ):
            s.error(
                "Нужно подтверждение подключения по этому дому и действующего тарифа",
                409,
            )
        cost = TARIFFS[d.plan].cost(0)
        if cost is None:
            s.error("Стоимость подключения неизвестна", 409)
        month = period()
        c.execute(
            "INSERT OR IGNORE INTO net_contracts(id,owner,address,plan,started) VALUES(?,?,?,?,?)",
            (uuid4().hex, owner, d.address, d.plan, month),
        )
        contract = c.execute(
            "SELECT * FROM net_contracts WHERE owner=? AND address=?",
            (owner, d.address),
        ).fetchone()
        # Retrying an existing connection should open its most recent invoice.
        latest = c.execute(
            "SELECT id FROM net_bills WHERE contract=? ORDER BY month DESC LIMIT 1",
            (contract["id"],),
        ).fetchone()
        if latest:
            if fetch(c, latest[0])["plan"] != d.plan:
                s.error("Для этого дома уже оформлен договор", 409)
            return {"id": latest[0]}
        return {
            "id": create_bill(
                c,
                contract["id"],
                contract["started"],
                cost,
                TARIFFS[d.plan].cost(0, True),
            )
        }


LOOKUP = """SELECT b.*, COALESCE(x.plan,d.plan) plan,COALESCE(x.returned,0) returned,d.address,d.owner,d.started,d.line_up,
  r.tx,r.payer,r.paid,r.amount debit,r.channel
  FROM net_bills b JOIN net_contracts d ON b.contract=d.id LEFT JOIN net_receipts r ON b.id=r.bill LEFT JOIN net_bill_terms x ON x.bill=b.id """


def fetch(c, ref):
    row = c.execute(LOOKUP + "WHERE b.id=?", (ref,)).fetchone()
    if not row:
        s.error("Счёт не найден", 404)
    return row


def owned(c, ref, n):
    row = fetch(c, ref)
    if row["owner"] != n:
        s.error("Счёт не найден", 404)
    return row


def active_grant(c, ref, at=None):
    return c.execute(
        "SELECT * FROM net_grants WHERE bill=? AND expires>?",
        (ref, s.now() if at is None else at),
    ).fetchone()


def remaining(row):
    return row["amount"] - row["discount"] - row["external"] - (row["debit"] or 0)


def present(c, row, n, at=None):
    owner = row["owner"] == n
    grant = active_grant(c, row["id"], at)
    delegated = grant is not None and grant["payer"] == n
    if not owner and not delegated and row["payer"] != n:
        s.error("Счёт не найден", 404)
    # No address, contract, balance, support case, owner name or other payments for a helper.
    due = remaining(row)
    frozen = bool(s.profile(c, n)["frozen"])
    blocked = frozen or bool(guard.delay(c, n, at))
    verified, version = verification(c, row["plan"])
    info = {
        "id": row["id"],
        "title": TARIFFS[row["plan"]].title,
        "month": row["month"],
        "own": owner,
        "verified": bool(verified),
        "revision": version,
        "due": due,
        "payment_blocked": blocked,
        "can_pay": bool(
            not blocked
            and verified
            and due
            and (owner or (delegated and grant["cap"] >= due))
        ),
    }
    if row["tx"] and (owner or row["payer"] == n):
        info.update(
            receipt={
                "tx": row["tx"],
                "amount": row["debit"],
                "at": row["paid"],
                "channel": row["channel"],
            }
        )
    if owner:
        info["frozen"] = frozen
        info["version"] = row["version"]
        info["discount"] = row["discount"]
        info["auto_due"] = max(0, row["auto_price"] - row["external"]) if due else 0
        auto = c.execute(
            "SELECT cap,due,state FROM net_autopay WHERE bill=?", (row["id"],)
        ).fetchone()
        info.update(
            {
                k: row[k]
                for k in (
                    "address",
                    "contract",
                    "amount",
                    "external",
                    "credited",
                    "restored",
                    "ticket",
                    "next_check",
                    "line_up",
                )
            },
            auto=dict(auto) if auto else None,
            grant=dict(grant) if grant and due else None,
        )
    elif delegated and due:
        info.update(permission=grant["id"], expires=grant["expires"], cap=grant["cap"])
    return info


@router.get("")
def dashboard(req: Request):
    with s.db() as c:
        n = s.user(c, req)
        # The list and each row must use the same authorization instant.
        at = s.now()
        invoices = c.execute(
            LOOKUP
            + """WHERE d.owner=? OR r.payer=? OR EXISTS
         (SELECT 1 FROM net_grants g WHERE g.bill=b.id AND g.payer=? AND g.expires>?)
         ORDER BY b.month DESC,b.rowid DESC""",
            (n, n, n, at),
        ).fetchall()
        checks = []
        if ctl.has(c, n, "ops") and compare.allowed(req):
            for plan, t in TARIFFS.items():
                state, v = verification(c, plan)
                checks.append(
                    {
                        "plan": plan,
                        "title": t.title,
                        "verified": bool(state),
                        "revision": v,
                        "archived": t.archived,
                    }
                )
        return {
            "houses": list(HOUSES),
            "month": period(),
            "now": s.now(),
            "checks": checks,
            "invoices": [present(c, r, n, at) for r in invoices],
        }


@router.get("/invoice/{ref}")
def invoice(req: Request, ref: ID):
    with s.db() as c:
        n = s.user(c, req)
        at = s.now()
        row = fetch(c, ref)
        info = present(c, row, n, at)
        info["server_now"] = at
        info["current_month"] = guard.utc_day(at)[:7]
        if info["own"]:
            info["latest"] = not c.execute(
                "SELECT 1 FROM net_bills WHERE contract=? AND month>? LIMIT 1",
                (row["contract"], row["month"]),
            ).fetchone()
            info["returned"] = bool(row["returned"])
            if (
                info["latest"]
                and not info["due"]
                and info["verified"]
                and row["month"] < info["current_month"]
            ):
                info["options"] = list(tariff_options(c, row, info["current_month"]))
        return info


class NetBill(ctl.Input):
    bill: ID


class NewBill(NetBill):
    plan: Plan
    revision: int = Field(ge=0, le=2**31, strict=True)
    period: str = Field(pattern=r"^\d{4}-\d{2}$")
    returned: StrictBool


def tariff_options(c, row, month):
    """Each contract has one introductory calendar, even across plan changes."""
    offset = months_between(row["started"], month)
    for key in HOUSES.get(row["address"], ()):
        verified, revision = verification(c, key)
        plan = TARIFFS[key]
        if not verified or plan.archived or plan.cost(0) is None:
            continue
        # Switching to another service starts its own lease. An accepted device
        # on the same service stays returned on all later bills.
        choices = [False]
        if key == row["plan"] and plan.equipment:
            choices = [True] if row["returned"] else [False, True]
        for returned in choices:
            lease = plan.equipment if returned else 0
            yield {
                "plan": key,
                "title": plan.title,
                "returned": returned,
                "revision": revision,
                "period": month,
                "amount": plan.cost(offset) - lease,
                "auto_price": plan.cost(offset, True) - lease,
            }


@router.post("/renew-plan")
def select_plan(req: Request, d: NewBill):
    return renew_period(req, d, d)


@router.post("/renew")
def renew(req: Request, d: NetBill):
    return renew_period(req, d, None)


def renew_period(req, d, choice):
    with s.db(True) as c:
        row = owned(c, d.bill, s.user(c, req))
        month = period()
        if (
            not verification(c, row["plan"])[0]
            or row["month"] >= month
            or remaining(row)
        ):
            s.error("Проверьте тариф, месяц и оплату предыдущего периода", 409)
        if c.execute(
            "SELECT 1 FROM net_bills WHERE contract=? AND month>? AND month<?",
            (row["contract"], row["month"], month),
        ).fetchone():
            s.error("Откройте последний счёт", 409)
        key = choice.plan if choice else row["plan"]
        returned = choice.returned if choice else bool(row["returned"])
        offer = next(
            (
                t
                for t in tariff_options(c, row, month)
                if t["plan"] == key and t["returned"] == returned
            ),
            None,
        )
        if not offer or (
            choice and (choice.revision != offer["revision"] or choice.period != month)
        ):
            s.error("Обновите предложения по договору", 409)
        existing = c.execute(
            "SELECT id FROM net_bills WHERE contract=? AND month=?",
            (row["contract"], month),
        ).fetchone()
        if existing:
            current = fetch(c, existing[0])
            if current["plan"] != key or bool(current["returned"]) != returned:
                s.error("За этот период уже выбран другой вариант", 409)
            return {"id": existing[0]}
        ref = create_bill(
            c, row["contract"], month, offer["amount"], offer["auto_price"]
        )
        c.execute("INSERT INTO net_bill_terms VALUES(?,?,?)", (ref, key, returned))
        return {"id": ref}


class ChangeConsent(NetBill):
    revision: int = Field(ge=0, le=2**31, strict=True)
    version: int = Field(ge=0, le=2**31, strict=True)


class NetGrant(ChangeConsent):
    payer: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,39}$")
    cap: Money
    expires: Time


class NetSchedule(ChangeConsent):
    cap: Money
    due: Time


def confirm_plan(c, row, revision):
    if verification(c, row["plan"]) != (True, revision):
        s.error("Реквизиты требуют сверки с провайдером", 409)


def change_consent(c, req, d, authorize=True):
    actor = s.user(c, req)
    row = owned(c, d.bill, actor)
    if row["version"] != d.version or not remaining(row):
        s.error("Счёт изменился. Обновите страницу", 409)
    if authorize:
        ctl.require_fresh(c, req)
        confirm_plan(c, row, d.revision)
        if s.profile(c, actor)["frozen"]:
            s.error("Карта заморожена", 409)
    c.execute("UPDATE net_bills SET version=version+1 WHERE id=?", (d.bill,))
    return row


@router.post("/delegate")
def delegate(req: Request, d: NetGrant):
    with s.db(True) as c:
        n = change_consent(c, req, d)["owner"]
        payer = s.profile(c, d.payer)
        if (
            not payer
            or payer["frozen"]
            or d.payer == n
            or payer["example"] != s.profile(c, n)["example"]
        ):
            s.error("Проверьте логин плательщика")
        if not s.now() < d.expires <= s.now() + 31 * 86400:
            s.error("Право действует не более 31 дня")
        ref = uuid4().hex
        c.execute(
            "INSERT OR REPLACE INTO net_grants VALUES(?,?,?,?,?)",
            (ref, d.bill, d.payer, d.cap, d.expires),
        )
        ctl.event(c, n, "internet.delegate", d.bill)
        return {"permission": ref}


@router.post("/revoke")
def revoke(req: Request, d: ChangeConsent):
    with s.db(True) as c:
        row = change_consent(c, req, d, False)
        c.execute("DELETE FROM net_grants WHERE bill=?", (d.bill,))
        ctl.event(c, row["owner"], "internet.revoke", d.bill)
        return {"ok": True}


@router.post("/schedule")
def schedule(req: Request, d: NetSchedule):
    with s.db(True) as c:
        row = change_consent(c, req, d)
        if d.due <= s.now() or guard.utc_day(d.due)[:7] != row["month"]:
            s.error("Выберите будущее время в расчётном месяце UTC")
        c.execute(
            "INSERT OR REPLACE INTO net_autopay VALUES(?,?,?,'active')",
            (d.bill, d.due, d.cap),
        )
        ctl.event(c, row["owner"], "internet.schedule", d.bill)
        return {"ok": True}


@router.post("/cancel")
def cancel(req: Request, d: ChangeConsent):
    with s.db(True) as c:
        row = change_consent(c, req, d, False)
        c.execute(
            "UPDATE net_autopay SET state='cancelled' WHERE bill=? AND state='active'",
            (d.bill,),
        )
        ctl.event(c, row["owner"], "internet.cancel", d.bill)
        return {"ok": True}


def debit(c, row, payer, amount, channel):
    # Never call an external gateway. The whole read/debit/receipt sequence holds BEGIN IMMEDIATE.
    if c.execute(
        "SELECT 1 FROM audit WHERE ref=? AND event='internet.paid' LIMIT 1",
        (row["id"],),
    ).fetchone():
        s.error("Запись об оплате уже есть. Запросите сверку чека", 409)
    balance = c.execute(
        "SELECT coalesce(sum(amount),0) FROM ledger WHERE name=?", (payer,)
    ).fetchone()[0]
    if s.profile(c, payer)["frozen"] or guard.delay(c, payer):
        s.error("Действует блокировка платежей", 409)
    if balance - guard.totals(c, payer) < amount:
        s.error("Недостаточно доступных демо-средств", 409)
    ref = row["id"]
    tx = uuid4().hex
    now = s.now()
    c.execute(
        """INSERT INTO ledger(tx,name,amount,title,category,day) VALUES(?,?,?,?,?,?)""",
        (
            tx,
            payer,
            -amount,
            TARIFFS[row["plan"]].title + " · " + row["month"],
            "Связь",
            guard.utc_day(now),
        ),
    )
    c.execute(
        "INSERT INTO net_receipts VALUES(?,?,?,?,?,?)",
        (ref, tx, payer, amount, now, channel),
    )
    c.execute(
        "UPDATE net_bills SET discount=amount-external-?,next_check=? WHERE id=?",
        (amount, now + 15, ref),
    )
    c.execute("DELETE FROM net_grants WHERE bill=?", (ref,))
    c.execute(
        "UPDATE net_autopay SET state=? WHERE bill=? AND state='active'",
        ("paid" if channel == "auto" else "skipped", ref),
    )
    ctl.event(c, payer, "internet.paid", ref)


class NetPay(NetBill):
    expected: Money
    version: int = Field(default=0, ge=0, le=2**31, strict=True)
    revision: int = Field(ge=0, le=2**31, strict=True)
    permission: ID | None = None
    channel: Literal["site", "qr", "bot"] = "site"


@router.post("/pay")
def pay(req: Request, d: NetPay):
    with s.db(True) as c:
        n = s.user(c, req)
        row = fetch(c, d.bill)
        if row["payer"] == n or (row["owner"] == n and not remaining(row)):
            return present(c, row, n)
        if n == row["owner"]:
            if row["version"] != d.version:
                s.error("Условия оплаты изменились. Проверьте счёт заново", 409)
        else:
            g = active_grant(c, d.bill)
            if (
                not g
                or g["payer"] != n
                or g["id"] != d.permission
                or g["cap"] < remaining(row)
            ):
                s.error("Действующего разрешения на эту сумму нет", 403)
        confirm_plan(c, row, d.revision)
        if remaining(row) != d.expected:
            s.error("Остаток изменился. Проверьте сумму", 409)
        debit(c, row, n, d.expected, d.channel)
        return present(c, fetch(c, d.bill), n)


def check_line(c, row):
    # A provider credit is not a connectivity observation. Never close the client's ticket here.
    import line_support

    now = s.now()
    if row["line_up"]:
        c.execute(
            "UPDATE net_bills SET restored=?,next_check=NULL WHERE id=?",
            (now, row["id"]),
        )
    else:
        tid = row["ticket"] or line_support.open_ticket(
            c, row["owner"], "NET-" + row["id"]
        )
        c.execute(
            "UPDATE net_bills SET ticket=?,next_check=? WHERE id=?",
            (tid, now + 60, row["id"]),
        )


class OutsidePayment(NetBill):
    amount: Money
    expected: Money


@router.post("/demo-credit")
def credit(req: Request, d: OutsidePayment):
    """Model an independently posted cash/other bank payment against the remaining ISP bill."""
    with s.db(True) as c:
        row = owned(c, d.bill, s.user(c, req))
        if d.expected != remaining(row) or d.amount > d.expected:
            s.error("Проверьте остаток у оператора", 409)
        c.execute(
            "UPDATE net_bills SET external=external+?,version=version+1 WHERE id=?",
            (d.amount, d.bill),
        )
        if d.amount == d.expected:
            c.execute("UPDATE net_bills SET credited=? WHERE id=?", (s.now(), d.bill))
            c.execute(
                "UPDATE net_autopay SET state='skipped' WHERE bill=? AND state='active'",
                (d.bill,),
            )
            c.execute("DELETE FROM net_grants WHERE bill=?", (d.bill,))
            check_line(c, row)
        ctl.event(c, row["owner"], "internet.external", d.bill)
        return present(c, fetch(c, d.bill), row["owner"])


class DemoLine(NetBill):
    online: StrictBool


@router.post("/demo-line")
def line(req: Request, d: DemoLine):
    with s.db(True) as c:
        row = owned(c, d.bill, s.user(c, req))
        if row["restored"]:
            s.error("Сверка уже завершена", 409)
        c.execute(
            "UPDATE net_contracts SET line_up=? WHERE id=?", (d.online, row["contract"])
        )
        if row["credited"]:
            check_line(c, fetch(c, d.bill))
        return present(c, fetch(c, d.bill), row["owner"])


def run_due(c, task):
    row = fetch(c, task["bill"])
    ref = row["id"]
    # Re-read credits inside this transaction. The price was fixed when the bill was issued.
    amount = max(0, row["auto_price"] - row["external"])
    if not remaining(row):
        result = "skipped"
    elif row["month"] != period() or not verification(c, row["plan"])[0]:
        result = "cancelled"
    elif amount > task["cap"]:
        result = "limit"
    elif amount == 0:
        c.execute(
            "UPDATE net_bills SET discount=amount-external,credited=? WHERE id=?",
            (s.now(), ref),
        )
        c.execute("DELETE FROM net_grants WHERE bill=?", (ref,))
        check_line(c, row)
        result = "skipped"
    else:
        try:
            debit(c, row, row["owner"], amount, "auto")
            return
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
            result = "blocked"
    c.execute("UPDATE net_autopay SET state=? WHERE bill=?", (result, ref))
    ctl.event(c, row["owner"], "internet." + result, ref)


def maintenance(c):
    for task in c.execute(
        """SELECT * FROM net_autopay WHERE state='active' AND due<=?
                           ORDER BY due LIMIT 32""",
        (s.now(),),
    ).fetchall():
        run_due(c, task)
    for (ref,) in c.execute(
        """SELECT id FROM net_bills WHERE next_check<=?
                             ORDER BY next_check LIMIT 32""",
        (s.now(),),
    ).fetchall():
        row = fetch(c, ref)
        if not row["credited"]:
            c.execute("UPDATE net_bills SET credited=? WHERE id=?", (s.now(), ref))
        check_line(c, row)
