"""Isolated educational exercises. No wallet, ledger or payment provider access."""

import calendar
import datetime as dt
import json
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import Field, StrictBool

import lesson_market
import store as s
from controls import Input, has, require, rows

router = APIRouter(prefix="/api/planning-lab")

SCHEMA = """
CREATE TABLE IF NOT EXISTS pl_terms(
    owner TEXT REFERENCES profiles, version INTEGER, insurance_bps INTEGER NOT NULL,
    body TEXT NOT NULL, PRIMARY KEY(owner,version));
CREATE TABLE IF NOT EXISTS pl_offers(
    owner TEXT REFERENCES profiles, kind TEXT, token TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY(owner,kind));
CREATE TABLE IF NOT EXISTS pl_loans(
    id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES profiles, at INTEGER NOT NULL,
    version INTEGER NOT NULL, insured INTEGER NOT NULL, contract TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS pl_owner_version ON pl_loans(owner,version,at);
CREATE TABLE IF NOT EXISTS pl_repayments(
    loan TEXT REFERENCES pl_loans, revision INTEGER, principal INTEGER NOT NULL CHECK(principal>0),
    PRIMARY KEY(loan,revision));
CREATE TABLE IF NOT EXISTS pl_fx(
    offer TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES profiles, receipt TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pl_preferences(
    owner TEXT PRIMARY KEY REFERENCES profiles, enabled INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS pl_inbox(
    id INTEGER PRIMARY KEY, owner TEXT NOT NULL REFERENCES profiles,
    kind TEXT NOT NULL, at INTEGER NOT NULL, body TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS pl_inbox_by_owner ON pl_inbox(owner,kind,id);
CREATE TABLE IF NOT EXISTS pl_practice(
    id TEXT PRIMARY KEY, mentor TEXT NOT NULL REFERENCES profiles,
    student TEXT NOT NULL REFERENCES profiles, created INTEGER NOT NULL,
    submitted INTEGER, score INTEGER, corrections TEXT, CHECK(mentor<>student));
CREATE UNIQUE INDEX IF NOT EXISTS pl_pending ON pl_practice(mentor,student)
    WHERE submitted IS NULL;
CREATE INDEX IF NOT EXISTS pl_assigned ON pl_practice(student,submitted);
"""

Money = Annotated[int, Field(strict=True, ge=1, le=1_000_000_000)]
Nonnegative = Annotated[int, Field(strict=True, ge=0, le=1_000_000_000)]
Rate = Annotated[int, Field(strict=True, ge=0, le=10_000)]
Months = Annotated[int, Field(strict=True, ge=1, le=120)]
Version = Annotated[int, Field(strict=True, ge=1, le=2**31 - 1)]
Token = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]


def rounded(numerator, denominator):
    # All quantities are non-negative. Round half a kopeck up.
    return (2 * numerator + denominator) // (2 * denominator)


def monthly_interest(balance, rate_bps):
    return rounded(balance * rate_bps, 12 * 10_000)


def rubles(amount):
    whole, cents = divmod(amount, 100)
    return f"{whole:,}".replace(",", " ") + f",{cents:02d} ₽"


class Risk(Input):
    income: Money
    obligations: Nonnegative
    payment: Money
    expenses: Nonnegative


@router.post("/risk")
def evaluate(req: Request, d: Risk):
    with s.db() as c:
        s.user(c, req)
    total = d.obligations + d.payment
    free = d.income - total - d.expenses
    codes = []
    # Check the threshold before rounding the ratio for display.
    if total * 2 > d.income:
        codes.append("HIGH_LOAD")
    if free < 0:
        codes.append("CASH_GAP")
    return {
        "version": "demo-1",
        "ratio_bps": rounded(total * 10_000, d.income),
        "free": free,
        "codes": codes or ["WITHIN_LIMITS"],
    }


class Cashflow(Input):
    amount: Money
    rate_bps: Rate
    changed_bps: Rate
    change_month: Months
    months: Months


@router.post("/cashflow")
def cashflow(req: Request, d: Cashflow):
    with s.db() as c:
        s.user(c, req)
    if d.change_month > d.months:
        s.error("Месяц изменения ставки выходит за пределы периода")
    base, changed = [], []
    a = b = d.amount
    for month in range(1, d.months + 1):
        a += monthly_interest(a, d.rate_bps)
        b += monthly_interest(
            b, d.rate_bps if month < d.change_month else d.changed_bps
        )
        base.append(a)
        changed.append(b)
    return {
        "inputs": d.model_dump(),
        "assumptions": (
            "Ежемесячная капитализация по 1/12 годовой ставки, округление до копеек. "
            "Новая ставка действует с начала выбранного месяца. "
            "Без пополнений, снятий, комиссий и налогов."
        ),
        "base": base,
        "changed": changed,
        "difference": b - a,
    }


def terms(version, insurance_bps):
    rate = f"{insurance_bps // 100},{insurance_bps % 100:02d}"
    return {
        "version": version,
        "insurance_bps": insurance_bps,
        "body": (
            "Проценты за месяц начисляются на остаток долга по 1/12 годовой ставки. "
            "При изменении платежа остаток распределяется на оставшийся срок. "
            f"Добровольная страховка оплачивается один раз отдельно, {rate}% "
            "от исходной суммы, без начисления процентов на взнос. "
            "Все расчёты учебные, списаний и заключения договора нет."
        ),
    }


def current_terms(c, owner):
    row = c.execute(
        """SELECT version, insurance_bps, body FROM pl_terms
           WHERE owner=? ORDER BY version DESC LIMIT 1""",
        (owner,),
    ).fetchone()
    return dict(row) if row else terms(1, 100)


class NewTerms(Input):
    version: Version
    insurance_bps: int = Field(strict=True, ge=1, le=1000)


@router.post("/terms")
def update_terms(req: Request, d: NewTerms):
    with s.db(True) as c:
        owner = s.user(c, req)
        old = current_terms(c, owner)
        if d.version != old["version"]:
            s.error("Редакция уже изменилась. Обновите данные.", 409)
        if d.insurance_bps == old["insurance_bps"]:
            s.error("Укажите другой процент страхового взноса")
        new = terms(d.version + 1, d.insurance_bps)
        c.execute(
            "INSERT INTO pl_terms VALUES(?,?,?,?)",
            (owner, new["version"], new["insurance_bps"], new["body"]),
        )
        return new


def new_offer(c, owner, kind, payload):
    offer = uuid.uuid4().hex
    c.execute(
        """INSERT INTO pl_offers VALUES(?,?,?,?) ON CONFLICT(owner,kind)
           DO UPDATE SET token=excluded.token,payload=excluded.payload""",
        (owner, kind, offer, json.dumps(payload)),
    )
    return offer


def read_offer(c, owner, kind, token):
    row = c.execute(
        "SELECT payload FROM pl_offers WHERE owner=? AND kind=? AND token=?",
        (owner, kind, token),
    ).fetchone()
    if not row:
        s.error("Расчёт изменился. Запросите и проверьте новый.", 409)
    return json.loads(row[0])


class Loan(Input):
    amount: Money
    rate_bps: Rate
    months: Months
    first_due: dt.date = Field(ge=dt.date(2000, 1, 1), le=dt.date(2100, 12, 31))


class Confirmation(Input):
    offer: Token
    accepted: StrictBool


class AcceptLoan(Confirmation):
    insured: StrictBool = False


class Repayment(Input):
    revision: Version
    principal: Money


def due_date(first, offset):
    # Clamp to the last day of a short month, keeping the original anchor day.
    years, month = divmod(first.month - 1 + offset, 12)
    year = first.year + years
    day = min(first.day, calendar.monthrange(year, month + 1)[1])
    return dt.date(year, month + 1, day).isoformat()


def schedule(contract, paid):
    """Replay only payments known to the requested revision."""
    first = dt.date.fromisoformat(contract["first_due"])
    balance = contract["amount"]
    result = []
    for i in range(contract["months"]):
        if balance == 0:
            break
        interest = monthly_interest(balance, contract["rate_bps"])
        periods = contract["months"] - i
        # An uneven share differs by at most one kopeck. Close early if the
        # remaining balance is smaller than one kopeck per remaining period.
        principal = paid[i] if i < len(paid) else max(1, balance // periods)
        balance -= principal
        result.append(
            {
                "date": due_date(first, i),
                "principal": principal,
                "interest": interest,
                "due": principal + interest,
                "balance": balance,
                "paid": i < len(paid),
            }
        )
    return result


@router.post("/loans/preview")
def propose(req: Request, d: Loan):
    with s.db(True) as c:
        owner = s.user(c, req)
        if d.amount < d.months:
            s.error("На каждый месяц нужна хотя бы одна копейка основного долга")
        policy = current_terms(c, owner)
        premium = rounded(d.amount * policy["insurance_bps"], 10_000)
        contract = dict(**d.model_dump(mode="json"), terms=policy, premium=premium)
        offer = new_offer(c, owner, "loan", contract)
        plan = schedule(contract, [])
        total = sum(x["due"] for x in plan)
        return dict(
            **contract,
            offer=offer,
            schedule=plan,
            insured=False,
            without_insurance=total,
            with_insurance=total + premium,
        )


def loan_state(c, owner, loan, revision=None):
    record = c.execute(
        "SELECT * FROM pl_loans WHERE id=? AND owner=?", (loan, owner)
    ).fetchone()
    if not record:
        s.error("Учебный график не найден", 404)
    paid = [
        r[0]
        for r in c.execute(
            "SELECT principal FROM pl_repayments WHERE loan=? ORDER BY revision",
            (loan,),
        )
    ]
    if revision is not None:
        if not 1 <= revision <= len(paid) + 1:
            s.error("Редакция графика не найдена", 404)
        paid = paid[: revision - 1]
    contract = json.loads(record["contract"])
    plan = schedule(contract, paid)
    insurance = contract["premium"] if record["insured"] else 0
    next_row = plan[len(paid)] if len(paid) < len(plan) else None
    return dict(
        **contract,
        id=loan,
        at=record["at"],
        revision=1 + len(paid),
        insured=bool(record["insured"]),
        remaining=contract["amount"] - sum(paid),
        total=sum(x["due"] for x in plan) + insurance,
        next_date=next_row["date"] if next_row else None,
        schedule=plan,
    )


@router.post("/loans/confirm")
def accept(req: Request, d: AcceptLoan):
    with s.db(True) as c:
        owner = s.user(c, req)
        if not d.accepted:
            s.error("Подтвердите учебные условия")
        previous = c.execute(
            "SELECT insured FROM pl_loans WHERE owner=? AND id=?", (owner, d.offer)
        ).fetchone()
        if previous:
            if previous["insured"] != d.insured:
                s.error("Вариант уже выбран. Сделайте новый расчёт.", 409)
            return loan_state(c, owner, d.offer, 1)
        contract = read_offer(c, owner, "loan", d.offer)
        policy = contract["terms"]
        if policy != current_terms(c, owner):
            s.error(
                "Условия изменились. Сравните новые суммы и подтвердите заново.", 409
            )
        c.execute(
            "INSERT INTO pl_loans VALUES(?,?,?,?,?,?)",
            (
                d.offer,
                owner,
                s.now(),
                policy["version"],
                d.insured,
                json.dumps(contract),
            ),
        )
        state = loan_state(c, owner, d.offer)
        notify(
            c,
            owner,
            "receipt",
            f"Создан учебный график на {rubles(state['amount'])}. "
            f"Всего к оплате {rubles(state['total'])}. Условия №{policy['version']}.",
        )
        return state


@router.get("/loans/{loan}")
def read_loan(req: Request, loan: str, revision: int | None = None):
    with s.db() as c:
        return loan_state(c, s.user(c, req), loan, revision)


@router.post("/loans/{loan}/repay")
def repay(req: Request, loan: str, d: Repayment):
    with s.db(True) as c:
        owner = s.user(c, req)
        state = loan_state(c, owner, loan)
        if state["revision"] != d.revision or not state["remaining"]:
            s.error("График изменился или погашен. Обновите данные.", 409)
        if d.principal > state["remaining"]:
            s.error("Сумма превышает остаток основного долга")
        if d.revision == state["months"] and d.principal < state["remaining"]:
            s.error("Последний платёж должен закрыть остаток основного долга")
        c.execute(
            "INSERT INTO pl_repayments VALUES(?,?,?)",
            (loan, d.revision + 1, d.principal),
        )
        new = loan_state(c, owner, loan)
        paid = new["schedule"][d.revision - 1]
        notify(
            c,
            owner,
            "receipt",
            f"Учебный платёж {rubles(paid['due'])} на дату {paid['date']}. "
            f"Остаток долга {rubles(new['remaining'])}.",
        )
        return new


@router.get("/agreements")
def agreements(req: Request, version: int | None = None):
    with s.db() as c:
        owner = s.user(c, req)
        if version is not None and not 1 <= version < 2**31:
            s.error("Введите номер редакции")
        return [
            dict(
                id=r["id"],
                at=r["at"],
                insured=bool(r["insured"]),
                **json.loads(r["contract"]),
            )
            for r in c.execute(
                """SELECT * FROM pl_loans WHERE owner=? AND (? IS NULL OR version=?)
                   ORDER BY rowid DESC LIMIT 100""",
                (owner, version, version),
            )
        ]


class Exchange(Input):
    currency: Literal["EUR", "USD"]
    amount: Money


@router.post("/fx/preview")
def propose_fx(req: Request, d: Exchange):
    with s.db(True) as c:
        owner = s.user(c, req)
        now = s.now()
        # Fictional quotes in kopecks for one unit of a foreign currency.
        rate = {"EUR": 9900, "USD": 9000}[d.currency] + (now // 60) % 100
        foreign = rounded(d.amount * 100, rate)
        if not foreign:
            s.error("Сумма меньше минимальной единицы выбранной валюты")
        quote = {
            "at": now,
            "expires": now + 90,
            "amount": d.amount,
            "currency": d.currency,
            "rate": rate,
            "foreign": foreign,
        }
        return dict(**quote, offer=new_offer(c, owner, "fx", quote))


@router.post("/fx/confirm")
def accept_fx(req: Request, d: Confirmation):
    with s.db(True) as c:
        owner = s.user(c, req)
        if not d.accepted:
            s.error("Подтвердите обе суммы учебного обмена")
        receipt = c.execute(
            "SELECT receipt FROM pl_fx WHERE offer=? AND owner=?", (d.offer, owner)
        ).fetchone()
        if receipt:
            return json.loads(receipt[0])
        quote = read_offer(c, owner, "fx", d.offer)
        now = s.now()
        if not quote["at"] <= now < quote["expires"]:
            s.error(
                "Курс устарел. Запросите новый и подтвердите обе суммы заново.", 409
            )
        quote["accepted_at"] = now
        c.execute(
            "INSERT INTO pl_fx VALUES(?,?,?)", (d.offer, owner, json.dumps(quote))
        )
        whole, cents = divmod(quote["foreign"], 100)
        notify(
            c,
            owner,
            "receipt",
            f"Учебный обмен {rubles(quote['amount'])} на {whole},{cents:02d} {quote['currency']}.",
        )
        return quote


def advertising(c, owner):
    return bool(
        c.execute(
            "SELECT 1 FROM pl_preferences WHERE owner=? AND enabled=1", (owner,)
        ).fetchone()
    )


def notify(c, owner, kind, body):
    if kind == "promo" and not advertising(c, owner):
        return False
    c.execute(
        "INSERT INTO pl_inbox(owner,kind,at,body) VALUES(?,?,?,?)",
        (owner, kind, s.now(), body),
    )
    return True


class Preference(Input):
    enabled: StrictBool


@router.post("/notifications")
def preferences(req: Request, d: Preference):
    with s.db(True) as c:
        owner = s.user(c, req)
        c.execute(
            """INSERT INTO pl_preferences VALUES(?,?) ON CONFLICT(owner)
               DO UPDATE SET enabled=excluded.enabled""",
            (owner, d.enabled),
        )
        return {"marketing": d.enabled}


@router.post("/campaign")
def campaign(req: Request, d: Input):
    with s.db(True) as c:
        owner = s.user(c, req)
        return {
            "delivered": notify(
                c,
                owner,
                "promo",
                "Учебная реклама. Попробуйте сравнить два сценария накоплений.",
            )
        }


QUESTIONS = (
    (
        "Мария сравнила варианты кредита. Выбран ли страховой взнос до её решения?",
        ["Да, включён в сумму", "Нет, требуется её выбор"],
        1,
    ),
    (
        "Учебная котировка Никиты истекла. Как продолжить?",
        [
            "Показать обе суммы заново и получить новое согласие",
            "Применить свежий курс без вопроса",
        ],
        0,
    ),
    (
        "Оля отключила рекламу и подтвердила обмен. Что попадёт во входящие?",
        ["Реклама и квитанция", "Только квитанция"],
        1,
    ),
)


class Invite(Input):
    student: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,39}$")


class Submission(Input):
    id: Token
    answers: list[Annotated[int, Field(strict=True, ge=0, le=1)]] = Field(
        min_length=len(QUESTIONS), max_length=len(QUESTIONS)
    )


@router.post("/practice/invite")
def invite(req: Request, d: Invite):
    with s.db(True) as c:
        mentor = s.user(c, req)
        require(c, mentor, "hr")
        if (
            d.student == mentor
            or not c.execute(
                """SELECT 1 FROM profiles a JOIN profiles b ON a.example=b.example
               WHERE a.name=? AND b.name=?""",
                (mentor, d.student),
            ).fetchone()
        ):
            s.error("Выберите другого участника из своего контура")
        existing = c.execute(
            """SELECT id FROM pl_practice WHERE mentor=? AND student=?
               AND submitted IS NULL""",
            (mentor, d.student),
        ).fetchone()
        if existing:
            return {"id": existing["id"]}
        token = uuid.uuid4().hex
        c.execute(
            "INSERT INTO pl_practice(id,mentor,student,created) VALUES(?,?,?,?)",
            (token, mentor, d.student, s.now()),
        )
        return {"id": token}


@router.post("/practice/submit")
def submit(req: Request, d: Submission):
    with s.db(True) as c:
        actor = s.user(c, req)
        entry = c.execute(
            "SELECT * FROM pl_practice WHERE student=? AND id=?", (actor, d.id)
        ).fetchone()
        if not entry or not has(c, entry["mentor"], "hr"):
            s.error("Задание не найдено", 404)
        if entry["submitted"] is not None:
            s.error("Ответы уже отправлены", 409)
        missed = [
            i + 1
            for i, (question, value) in enumerate(zip(QUESTIONS, d.answers))
            if question[2] != value
        ]
        c.execute(
            "UPDATE pl_practice SET submitted=?, score=?, corrections=? WHERE id=?",
            (s.now(), len(QUESTIONS) - len(missed), json.dumps(missed), d.id),
        )
        return {"received": True}


@router.get("/practice/results")
def results(req: Request):
    with s.db() as c:
        mentor = s.user(c, req)
        require(c, mentor, "hr")
        assignments = rows(
            c,
            """SELECT student,created,submitted,score,corrections FROM pl_practice
               WHERE mentor=? ORDER BY rowid DESC LIMIT 100""",
            mentor,
        )
        for a in assignments:
            a["corrections"] = json.loads(a["corrections"] or "[]")
        return assignments


@router.get("")
def overview(req: Request):
    with s.db() as c:
        owner = s.user(c, req)

        def inbox(kind):
            return rows(
                c,
                """SELECT at,body FROM pl_inbox WHERE owner=? AND kind=?
                   ORDER BY id DESC LIMIT 20""",
                owner,
                kind,
            )

        return {
            "terms": current_terms(c, owner),
            "marketing": advertising(c, owner),
            "receipts": inbox("receipt"),
            "promotions": inbox("promo"),
            "mentor": has(c, owner, "hr"),
            "practice": rows(
                c,
                """SELECT a.id,a.mentor FROM pl_practice a
                   JOIN grants g ON a.mentor=g.name AND g.role='hr' AND g.scope=''
                   WHERE a.student=? AND a.submitted IS NULL ORDER BY a.rowid DESC""",
                owner,
            ),
            "questions": [{"text": q, "answers": a} for q, a, _ in QUESTIONS],
        }


# Rewards belong to the learner. A confirmed allocation is immutable and the
# adult bonus is computed exactly once from the learner's own dream envelope.
SCHEMA += """
CREATE TABLE IF NOT EXISTS pl_rewards(
 id TEXT PRIMARY KEY, mentor TEXT NOT NULL REFERENCES profiles, reviewer TEXT REFERENCES profiles,
 student TEXT NOT NULL REFERENCES profiles, title TEXT NOT NULL, amount INTEGER NOT NULL,
 bonus_percent INTEGER NOT NULL, approved_by TEXT REFERENCES profiles,
 gift INTEGER, dream INTEGER, bonus INTEGER, created INTEGER NOT NULL,
 CHECK(gift IS NULL OR (gift>=0 AND dream>=0 AND gift+dream<=amount)));
CREATE INDEX IF NOT EXISTS pl_rewards_student ON pl_rewards(student, created);
CREATE TABLE IF NOT EXISTS pl_collections(
 id TEXT PRIMARY KEY, mentor TEXT NOT NULL REFERENCES profiles, title TEXT NOT NULL,
 target INTEGER NOT NULL, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS pl_movements(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES pl_collections, kind TEXT NOT NULL,
 label TEXT NOT NULL, amount INTEGER NOT NULL);
"""


class Reward(Invite):
    title: str = Field(min_length=1, max_length=64)
    reviewer: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_.-]{1,39}$")
    amount: int = Field(strict=True, ge=1, le=10000)
    bonus_percent: int = Field(strict=True, ge=0, le=100)


class Allocation(Input):
    gift: int = Field(strict=True, ge=0, le=10000)
    dream: int = Field(strict=True, ge=0, le=10000)


@router.get("/rewards")
def rewards(req: Request):
    with s.db() as c:
        who = s.user(c, req)
        adult = has(c, who, "hr")
        return {
            "mentor": adult,
            "assigned": rows(
                c,
                """SELECT id,title,amount,bonus_percent,approved_by IS NOT NULL approved,
             gift,dream,bonus FROM pl_rewards WHERE student=? ORDER BY created DESC,rowid DESC""",
                who,
            ),
            "review": rows(
                c,
                """SELECT id,title,student,amount FROM pl_rewards
             WHERE (mentor=? OR reviewer=?) AND approved_by IS NULL ORDER BY created DESC,rowid DESC""",
                who,
                who,
            )
            if adult
            else [],
        }


@router.post("/rewards")
def assign_reward(req: Request, d: Reward):
    with s.db(True) as c:
        who = s.user(c, req)
        require(c, who, "hr")
        actors = [who, d.student] + ([d.reviewer] if d.reviewer else [])
        if (
            len(set(actors)) != len(actors)
            or any(
                not c.execute(
                    "SELECT 1 FROM profiles a JOIN profiles b ON a.example=b.example WHERE a.name=? AND b.name=?",
                    (who, n),
                ).fetchone()
                for n in actors[1:]
            )
            or (d.reviewer and not has(c, d.reviewer, "hr"))
        ):
            s.error("Проверьте ученика и второго наставника")
        key = uuid.uuid4().hex
        c.execute(
            """INSERT INTO pl_rewards(id,mentor,reviewer,student,title,amount,bonus_percent,created)
          VALUES(?,?,?,?,?,?,?,?)""",
            (
                key,
                who,
                d.reviewer,
                d.student,
                s.clean(d.title, 64),
                d.amount,
                d.bonus_percent,
                s.now(),
            ),
        )
        return {"id": key}


@router.post("/rewards/{item}/approve")
def approve_reward(req: Request, item: Token):
    with s.db(True) as c:
        who = s.user(c, req)
        require(c, who, "hr")
        changed = c.execute(
            """UPDATE pl_rewards SET approved_by=? WHERE id=? AND (mentor=? OR reviewer=?)
            AND student<>? AND approved_by IS NULL""",
            (who, item, who, who, who),
        )
        if not changed.rowcount:
            s.error("Поручение недоступно или уже принято", 409)
        c.execute("DELETE FROM pl_swaps WHERE first=? OR second=?", (item, item))
        return {"approved": True}


@router.post("/rewards/{item}/allocate")
def allocate_reward(req: Request, item: Token, d: Allocation):
    with s.db(True) as c:
        who = s.user(c, req)
        changed = c.execute(
            """UPDATE pl_rewards SET gift=?,dream=?,bonus=?*bonus_percent/100
           WHERE id=? AND student=? AND amount>=? AND approved_by IS NOT NULL AND dream IS NULL""",
            (d.gift, d.dream, d.dream, item, who, d.gift + d.dream),
        )
        if not changed.rowcount:
            s.error("Проверьте остаток и обновите список нераспределённых наград", 409)
        return {"allocated": True}


class Project(Input):
    title: str = Field(min_length=1, max_length=64)
    target: int = Field(strict=True, ge=1, le=1_000_000)


class ProjectMovement(Input):
    key: Token
    kind: Literal["contribute", "reserve"]
    amount: int = Field(strict=True, ge=1, le=1_000_000)
    label: str = Field(min_length=1, max_length=64)


def project_view(c, p):
    entries = rows(
        c,
        "SELECT kind,amount,label FROM pl_movements WHERE project=? ORDER BY rowid",
        p["id"],
    )
    total = sum(x["amount"] for x in entries if x["kind"] == "contribute")
    reserved = sum(x["amount"] for x in entries if x["kind"] == "reserve")
    return {
        **dict(p),
        "total": total,
        "reserve": reserved,
        "available": min(total, p["target"]) - reserved,
        "excess": max(0, total - p["target"]),
        "entries": entries,
    }


@router.get("/collections")
def collections(req: Request):
    with s.db() as c:
        who = s.user(c, req)
        require(c, who, "hr")
        return [
            project_view(c, p)
            for p in c.execute(
                "SELECT id,title,target FROM pl_collections WHERE mentor=? ORDER BY created DESC,rowid DESC",
                (who,),
            )
        ]


@router.post("/collections")
def new_collection(req: Request, d: Project):
    with s.db(True) as c:
        who = s.user(c, req)
        require(c, who, "hr")
        key = uuid.uuid4().hex
        c.execute(
            "INSERT INTO pl_collections VALUES(?,?,?,?,?)",
            (key, who, s.clean(d.title, 64), d.target, s.now()),
        )
        return {"id": key}


@router.post("/collections/{item}")
def record_movement(req: Request, item: Token, d: ProjectMovement):
    with s.db(True) as c:
        who = s.user(c, req)
        require(c, who, "hr")
        p = c.execute(
            "SELECT id,title,target FROM pl_collections WHERE id=? AND mentor=?",
            (item, who),
        ).fetchone()
        if not p:
            s.error("Сбор недоступен", 404)
        label = s.clean(d.label, 64)
        previous = c.execute(
            "SELECT project,kind,label,amount FROM pl_movements WHERE id=?", (d.key,)
        ).fetchone()
        if previous:
            if tuple(previous) != (item, d.kind, label, d.amount):
                s.error("Ключ уже использован для другой записи", 409)
            return project_view(c, p)
        if d.kind == "reserve" and project_view(c, p)["available"] < d.amount:
            s.error("Недостаточно свободных жетонов в пределах цели", 409)
        c.execute(
            "INSERT INTO pl_movements VALUES(?,?,?,?,?)",
            (d.key, item, d.kind, label, d.amount),
        )
        return project_view(c, p)


SCHEMA += """
CREATE TABLE IF NOT EXISTS pl_batches(
 id INTEGER PRIMARY KEY, owner TEXT NOT NULL REFERENCES profiles, token TEXT NOT NULL,
 recipe TEXT NOT NULL, total_mills INTEGER NOT NULL, good INTEGER NOT NULL,
 UNIQUE(owner,token));
CREATE INDEX IF NOT EXISTS pl_batch_history ON pl_batches(owner,id);
"""


class LessonBatch(Input):
    token: Token
    count: int = Field(strict=True, ge=1, le=10000)
    waste: int = Field(strict=True, ge=0, le=10000)
    grams: int = Field(strict=True, ge=1, le=100000)
    cost: int = Field(strict=True, ge=0, le=1000000)
    setup: int = Field(strict=True, ge=0, le=1000000)
    price: int = Field(strict=True, ge=0, le=1000000)
    share: int = Field(strict=True, ge=0, le=100)


def batch_history(c, owner):
    return [
        {
            "id": r["id"],
            "recipe": json.loads(r["recipe"]),
            "total_mills": r["total_mills"],
            "good": r["good"],
        }
        for r in c.execute(
            "SELECT * FROM pl_batches WHERE owner=? ORDER BY id DESC LIMIT 50", (owner,)
        )
    ]


@router.get("/batches")
def batches(req: Request):
    with s.db() as c:
        return batch_history(c, s.user(c, req))


@router.post("/batches")
def close_batch(req: Request, d: LessonBatch):
    if d.waste >= d.count:
        s.error("В партии нет пригодных изделий", 422)
    recipe = d.model_dump_json(exclude={"token"})
    total_mills = d.count * d.grams * d.cost + d.setup * 1000
    with s.db(True) as c:
        owner = s.user(c, req)
        c.execute(
            """INSERT INTO pl_batches(owner,token,recipe,total_mills,good) VALUES(?,?,?,?,?)
        ON CONFLICT(owner,token) DO NOTHING""",
            (owner, d.token, recipe, total_mills, d.count - d.waste),
        )
        if (
            c.execute(
                "SELECT recipe FROM pl_batches WHERE owner=? AND token=?",
                (owner, d.token),
            ).fetchone()[0]
            != recipe
        ):
            s.error("Закрытая партия не редактируется", 409)
        return batch_history(c, owner)


SCHEMA += lesson_market.SCHEMA
router.include_router(lesson_market.router)
