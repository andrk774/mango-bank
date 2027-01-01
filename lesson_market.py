"""Classroom-only stock, token pledges and task swaps scoped to one teacher."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import Field

import store as s
from controls import Input, has, require, rows

router = APIRouter()
Token = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Label = Annotated[str, Field(min_length=1, max_length=96)]
SCHEMA = """
CREATE TABLE IF NOT EXISTS pl_swaps(
 id TEXT PRIMARY KEY, first TEXT NOT NULL REFERENCES pl_rewards, second TEXT NOT NULL REFERENCES pl_rewards,
 a TEXT NOT NULL REFERENCES profiles,b TEXT NOT NULL REFERENCES profiles,signer TEXT REFERENCES profiles);
CREATE TABLE IF NOT EXISTS pl_market(
 id TEXT PRIMARY KEY, mentor TEXT NOT NULL REFERENCES profiles, title TEXT NOT NULL,
 kind TEXT NOT NULL, goal INTEGER NOT NULL, stock INTEGER NOT NULL, until INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS pl_purchases(
 item TEXT NOT NULL REFERENCES pl_market, buyer TEXT NOT NULL REFERENCES profiles, amount INTEGER NOT NULL,
 reason TEXT NOT NULL, at INTEGER NOT NULL, vote TEXT,PRIMARY KEY(item,buyer));
CREATE TABLE IF NOT EXISTS pl_outcome(
 item TEXT NOT NULL REFERENCES pl_market, title TEXT NOT NULL, amount INTEGER NOT NULL,PRIMARY KEY(item,title));
CREATE INDEX IF NOT EXISTS pl_market_owner ON pl_market(mentor);
CREATE INDEX IF NOT EXISTS pl_buyer ON pl_purchases(buyer);
"""


class Pair(Input):
    first: Token
    second: Token


@router.post("/swaps")
def start_swap(req: Request, d: Pair):
    with s.db(True) as c:
        who = s.user(c, req)
        require(c, who, "hr")
        pair = rows(
            c,
            "SELECT id,student,reviewer FROM pl_rewards WHERE id IN (?,?) AND mentor=? AND approved_by IS NULL",
            d.first,
            d.second,
            who,
        )
        if (
            len(pair) != 2
            or len({x["student"] for x in pair}) != 2
            or any(x["student"] == y["reviewer"] for x in pair for y in pair)
        ):
            s.error(
                "Нужны два разных ученика и незавершённые поручения одного наставника",
                409,
            )
        if c.execute(
            "SELECT 1 FROM pl_swaps WHERE first IN (?,?) OR second IN (?,?)",
            (d.first, d.second, d.first, d.second),
        ).fetchone():
            s.error("Поручение уже участвует в обмене", 409)
        key = uuid.uuid4().hex
        a, b = pair
        c.execute(
            "INSERT INTO pl_swaps VALUES(?,?,?,?,?,NULL)",
            (key, a["id"], b["id"], a["student"], b["student"]),
        )
        return {"id": key}


@router.post("/swaps/{key}/{action}")
def decide_swap(req: Request, key: Token, action: Literal["accept", "decline"]):
    with s.db(True) as c:
        who = s.user(c, req)
        swap = c.execute(
            "SELECT * FROM pl_swaps WHERE id=? AND ? IN (a,b)", (key, who)
        ).fetchone()
        if not swap:
            s.error("Обмен не найден", 404)
        if action == "accept":
            if not swap["signer"] or swap["signer"] == who:
                c.execute("UPDATE pl_swaps SET signer=? WHERE id=?", (who, key))
                return {"state": "waiting"}
            if (
                c.execute(
                    """UPDATE pl_rewards SET student=CASE student WHEN ? THEN ? ELSE ? END
            WHERE approved_by IS NULL AND ((id=? AND student=?) OR (id=? AND student=?))""",
                    (
                        swap["a"],
                        swap["b"],
                        swap["a"],
                        swap["first"],
                        swap["a"],
                        swap["second"],
                        swap["b"],
                    ),
                ).rowcount
                != 2
            ):
                s.error("Поручение больше недоступно", 409)
        c.execute("DELETE FROM pl_swaps WHERE id=?", (key,))
        return {"state": action}


class Offer(Input):
    title: Label
    type: Literal["item", "project"]
    goal: int = Field(strict=True, ge=1, le=1000000)
    stock: int = Field(strict=True, ge=1, le=1000)
    days: int = Field(strict=True, ge=1, le=30)


def funds(c, who, mentor, now):
    granted = c.execute(
        "SELECT COALESCE(SUM(amount-gift-dream),0) FROM pl_rewards WHERE student=? AND mentor=? AND approved_by IS NOT NULL",
        (who, mentor),
    ).fetchone()[0]
    used = c.execute(
        """SELECT COALESCE(SUM(p.amount),0) FROM pl_purchases p JOIN pl_market m ON m.id=p.item
        WHERE p.buyer=? AND m.mentor=? AND (m.kind='item' OR m.until>? OR
        (SELECT SUM(amount) FROM pl_purchases q WHERE q.item=m.id)>=m.goal)""",
        (who, mentor, now),
    ).fetchone()[0]
    return granted - used


@router.post("/market")
def list_item(req: Request, d: Offer):
    with s.db(True) as c:
        who = s.user(c, req)
        require(c, who, "hr")
        key = uuid.uuid4().hex
        c.execute(
            "INSERT INTO pl_market VALUES(?,?,?,?,?,?,?)",
            (
                key,
                who,
                s.clean(d.title, 96),
                d.type,
                d.goal,
                d.stock,
                s.now() + d.days * 86400,
            ),
        )
        return {"id": key}


def find(c, who, item):
    offer = c.execute(
        """SELECT * FROM pl_market m WHERE m.id=? AND
     (m.mentor=? OR EXISTS (SELECT 1 FROM pl_rewards WHERE mentor=m.mentor AND student=? AND approved_by IS NOT NULL))""",
        (item, who, who),
    ).fetchone()
    if not offer:
        s.error("Нет такой позиции", 404)
    return offer


def state(c, m, who, now):
    total, count, yes, no = c.execute(
        """SELECT COALESCE(sum(amount),0),count(*),count(CASE WHEN vote='save' THEN 1 END),
       count(CASE WHEN vote='gift' THEN 1 END) FROM pl_purchases WHERE item=?""",
        (m["id"],),
    ).fetchone()
    purchased = c.execute(
        "SELECT vote FROM pl_purchases WHERE item=? AND buyer=?", (m["id"], who)
    ).fetchone()
    outcomes = rows(c, "SELECT title,amount FROM pl_outcome WHERE item=?", m["id"])
    spent = sum(x["amount"] for x in outcomes)
    locked = now >= m["until"]
    project = m["kind"] == "project"
    active = project and total >= m["goal"]
    voting = active and locked and total > spent
    result = (
        "открыто"
        if yes + no < count or yes == no
        else "в резерв"
        if yes > no
        else "на подарок"
    )
    return {
        **dict(m),
        "total": total,
        "left": m["stock"] - count,
        "expired": locked,
        "refund": project and locked and not active,
        "remaining": total - spent,
        "can_buy": not locked
        and who != m["mentor"]
        and not purchased
        and (project or count < m["stock"]),
        "can_spend": active and not locked and who == m["mentor"],
        "can_vote": voting and purchased is not None and not purchased["vote"],
        "result": result if voting else None,
        "outcomes": outcomes,
    }


class Purchase(Input):
    amount: int = Field(strict=True, ge=1, le=1000000)
    reason: Label


@router.post("/market/{item}/claim")
def claim(req: Request, item: Token, d: Purchase):
    with s.db(True) as c:
        who = s.user(c, req)
        now = s.now()
        m = find(c, who, item)
        summary = state(c, m, who, now)
        if (
            not summary["can_buy"]
            or (m["kind"] == "item" and m["goal"] != d.amount)
            or funds(c, who, m["mentor"], now) < d.amount
        ):
            s.error("Проверьте наличие товара, срок, цену и остаток жетонов", 409)
        c.execute(
            "INSERT INTO pl_purchases VALUES(?,?,?,?,?,NULL)",
            (item, who, d.amount, s.clean(d.reason, 96), now),
        )
        return {"accepted": True}


@router.post("/market/{item}/spend")
def spend(req: Request, item: Token, d: Purchase):
    with s.db(True) as c:
        who = s.user(c, req)
        require(c, who, "hr")
        summary = state(c, find(c, who, item), who, s.now())
        if not summary["can_spend"] or summary["remaining"] < d.amount:
            s.error(
                "Нельзя потратить жетоны до достижения цели, после срока или сверх остатка",
                409,
            )
        if not c.execute(
            "INSERT OR IGNORE INTO pl_outcome VALUES(?,?,?)",
            (item, s.clean(d.reason, 96), d.amount),
        ).rowcount:
            s.error("Такая покупка уже указана", 409)
        return {"accepted": True}


@router.post("/market/{item}/vote/{vote}")
def vote_balance(req: Request, item: Token, vote: Literal["save", "gift"]):
    with s.db(True) as c:
        who = s.user(c, req)
        if not state(c, find(c, who, item), who, s.now())["can_vote"]:
            s.error("Нельзя проголосовать", 409)
        c.execute(
            "UPDATE pl_purchases SET vote=? WHERE item=? AND buyer=?", (vote, item, who)
        )
        return {"accepted": True}


@router.get("/market")
def dashboard(req: Request):
    with s.db() as c:
        who = s.user(c, req)
        now = s.now()
        mentors = [
            r[0]
            for r in c.execute(
                "SELECT DISTINCT mentor FROM pl_rewards WHERE student=? AND approved_by IS NOT NULL",
                (who,),
            )
        ]
        admin = has(c, who, "hr")
        groups = mentors + ([who] if admin else [])
        return {
            "studies": rows(
                c,
                """SELECT id,title, CASE WHEN author=? THEN a ELSE b END my_vote,
             CASE WHEN a IS NULL OR b IS NULL THEN 'waiting' WHEN a!=b THEN 'disputed' ELSE a END result
             FROM pl_review WHERE author=? OR peer=? ORDER BY rowid DESC""",
                who,
                who,
                who,
            )
            if admin
            else [],
            "funds": {m: funds(c, who, m, now) for m in mentors},
            "offers": [
                state(c, m, who, now)
                for group in groups
                for m in c.execute(
                    "SELECT * FROM pl_market WHERE mentor=? ORDER BY rowid DESC",
                    (group,),
                )
            ],
            "choices": rows(
                c,
                """SELECT m.title,p.reason FROM pl_purchases p JOIN pl_market m ON p.item=m.id
                  WHERE (p.buyer=? OR (m.mentor=? AND ?)) AND p.at>=? ORDER BY p.at DESC,p.rowid DESC LIMIT 3""",
                who,
                who,
                admin,
                now - 7 * 86400,
            ),
            "swaps": rows(
                c,
                """SELECT x.id, a.title task_a,a.amount amount_a,b.title task_b,b.amount amount_b,
             coalesce(x.signer=?,0) signed FROM pl_swaps x
             JOIN pl_rewards a ON a.id=x.first JOIN pl_rewards b ON b.id=x.second
             WHERE ? IN (x.a,x.b)""",
                who,
                who,
            ),
        }


SCHEMA += """
CREATE TABLE IF NOT EXISTS pl_review(
 id TEXT PRIMARY KEY, author TEXT NOT NULL REFERENCES profiles, peer TEXT NOT NULL REFERENCES profiles,
 title TEXT NOT NULL, a TEXT, b TEXT, CHECK(author<>peer));
"""


class CaseStudy(Input):
    title: Label
    peer: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,39}$")


@router.post("/peer-review")
def propose(req: Request, d: CaseStudy):
    with s.db(True) as c:
        who = s.user(c, req)
        require(c, who, "hr")
        if (
            who == d.peer
            or not c.execute(
                "SELECT 1 FROM profiles a JOIN profiles b ON a.example=b.example WHERE a.name=? AND b.name=?",
                (who, d.peer),
            ).fetchone()
            or not has(c, d.peer, "hr")
        ):
            s.error("Укажите другого наставника своей учебной среды.", 409)
        identity = uuid.uuid4().hex
        c.execute(
            "INSERT INTO pl_review(id,author,peer,title) VALUES(?,?,?,?)",
            (identity, who, d.peer, s.clean(d.title, 96)),
        )
        return {"id": identity}


@router.post("/peer-review/{item}/{verdict}")
def rate_case(req: Request, item: Token, verdict: Literal["check", "clear"]):
    with s.db(True) as c:
        who = s.user(c, req)
        require(c, who, "hr")
        changed = c.execute(
            """UPDATE pl_review SET a=CASE WHEN author=? THEN ? ELSE a END,
            b=CASE WHEN peer=? THEN ? ELSE b END
            WHERE id=? AND ((author=? AND a IS NULL) OR (peer=? AND b IS NULL))""",
            (who, verdict, who, verdict, item, who, who),
        )
        if changed.rowcount != 1:
            s.error("Оценка уже дана или нет доступа.", 409)
        return {"accepted": True}


# A private classroom ledger. Amounts here are whole *example* roubles.
SCHEMA += """
CREATE TABLE IF NOT EXISTS practice_gifts(
 id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES profiles,
 cost INTEGER NOT NULL, face INTEGER NOT NULL, balance INTEGER NOT NULL,
 replacement TEXT REFERENCES practice_gifts, previous TEXT REFERENCES practice_gifts,
 CHECK(balance BETWEEN 0 AND face));
CREATE INDEX IF NOT EXISTS practice_gift_owner ON practice_gifts(owner);
CREATE TABLE IF NOT EXISTS practice_sales(
 id TEXT PRIMARY KEY, card TEXT NOT NULL REFERENCES practice_gifts,
 goods INTEGER NOT NULL, delivery INTEGER NOT NULL, used INTEGER NOT NULL,
 remaining INTEGER NOT NULL, cancelled INTEGER);
CREATE INDEX IF NOT EXISTS practice_sales_by_card ON practice_sales(card);
"""
GiftValue = Annotated[int, Field(strict=True, ge=0, le=1000000)]


class GiftIssue(Input):
    cost: GiftValue
    face: GiftValue


class GiftPurchase(Input):
    card: Token
    goods: GiftValue
    delivery: GiftValue
    use: GiftValue


def own_gift(c, owner, card):
    item = c.execute(
        "SELECT * FROM practice_gifts WHERE owner=? AND id=?", (owner, card)
    ).fetchone()
    if not item:
        s.error("Сертификат не найден", 404)
    return item


@router.get("/gifts")
def gifts(req: Request):
    with s.db() as c:
        owner = s.user(c, req)
        cards = rows(
            c, "SELECT * FROM practice_gifts WHERE owner=? ORDER BY rowid DESC", owner
        )
        sales = rows(
            c,
            """SELECT p.* FROM practice_sales p JOIN practice_gifts g ON g.id=p.card
            WHERE g.owner=? ORDER BY p.rowid DESC""",
            owner,
        )
        return {
            "cards": cards,
            "sales": sales,
            "liability": sum(card["balance"] for card in cards),
            "revenue": sum(row["goods"] for row in sales if not row["cancelled"]),
            "demo": sum(
                row["goods"] + row["delivery"] - row["used"]
                for row in sales
                if not row["cancelled"]
            ),
        }


@router.post("/gifts")
def issue_gift(req: Request, d: GiftIssue):
    with s.db(True) as c:
        owner = s.user(c, req)
        if not d.face:
            s.error("Укажите положительный номинал.")
        card = uuid.uuid4().hex
        c.execute(
            "INSERT INTO practice_gifts VALUES(?,?,?,?,?,NULL,NULL)",
            (card, owner, d.cost, d.face, d.face),
        )
        return {"card": card}


@router.post("/gifts/pay")
def gift_sale(req: Request, d: GiftPurchase):
    with s.db(True) as c:
        owner = s.user(c, req)
        gift = own_gift(c, owner, d.card)
        if gift["replacement"] or not 0 < d.use <= min(gift["balance"], d.goods):
            s.error("Примените действующий остаток только к товарам.", 409)
        remaining = gift["balance"] - d.use
        c.execute("UPDATE practice_gifts SET balance=? WHERE id=?", (remaining, d.card))
        sale = uuid.uuid4().hex
        c.execute(
            "INSERT INTO practice_sales VALUES(?,?,?,?,?,?,NULL)",
            (sale, d.card, d.goods, d.delivery, d.use, remaining),
        )
        return {
            "sale": sale,
            "remaining": remaining,
            "demo": d.goods - d.use + d.delivery,
        }


@router.post("/gifts/{card}/replace")
def replace_gift(req: Request, card: Token):
    with s.db(True) as c:
        owner = s.user(c, req)
        old = own_gift(c, owner, card)
        if old["replacement"] or not old["balance"]:
            s.error("Нет действующего остатка.", 409)
        new = uuid.uuid4().hex
        c.execute(
            "INSERT INTO practice_gifts VALUES(?,?,0,?,?,NULL,?)",
            (new, owner, old["balance"], old["balance"], card),
        )
        c.execute(
            "UPDATE practice_gifts SET balance=0,replacement=? WHERE id=?", (new, card)
        )
        return {"card": new, "balance": old["balance"]}


@router.post("/gifts/{sale}/cancel")
def cancel_gift_sale(req: Request, sale: Token):
    with s.db(True) as c:
        owner = s.user(c, req)
        row = c.execute("SELECT * FROM practice_sales WHERE id=?", (sale,)).fetchone()
        if not row:
            s.error("Покупка не найдена", 404)
        gift = own_gift(c, owner, row["card"])
        if not row["cancelled"]:
            while gift["replacement"]:
                gift = own_gift(c, owner, gift["replacement"])
            # A refund after reissue increases the available value of the live card.
            c.execute(
                "UPDATE practice_gifts SET balance=balance+?,face=max(face,balance+?) WHERE id=?",
                (row["used"], row["used"], gift["id"]),
            )
            c.execute(
                "UPDATE practice_sales SET cancelled=? WHERE id=?", (s.now(), sale)
            )
        return {
            "gift": row["used"],
            "demo": row["goods"] - row["used"] + row["delivery"],
        }
