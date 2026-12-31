"""Shared validation and paired ledger writes for internal demo transfers."""

import uuid

from pydantic import BaseModel, ConfigDict, Field

import protection
import store as s
import transfer_guard as tg


class Transfer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # A reported request cannot be submitted or saved. Keep historical fingerprints stable.
    pressure: bool = Field(default=False, strict=True, exclude=True)
    expected: str | None = Field(default=None, exclude=True, max_length=64)
    return_of: str = Field(default="", pattern="^([0-9a-f]{32})?$")
    key: uuid.UUID
    recipient: str = Field(pattern="^[a-z][a-z0-9_.-]{1,39}$")
    amount: int = Field(strict=True, gt=0, le=100000000)
    note: str = Field(default="", max_length=80)

    def clean_note(self):
        return s.clean(self.note) if self.note.strip() else ""


def destination(c, who, recipient):
    target = s.profile(c, recipient)
    if not target or target["example"] != who["example"]:
        s.error("Получатель не найден", 404)
    if target["name"] == who["name"]:
        s.error("Выберите другого получателя")
    protection.enforce(c, who["name"])
    if who["frozen"]:
        s.error("Демо-карта заморожена", 409)
    return target


def party(c, who, d, at):
    # Reject unusable drafts before saving a hold or asking a helper to approve.
    # Keep the original text intact for idempotent replays.
    d.clean_note()
    target = destination(c, who, d.recipient)
    balance = c.execute(
        "SELECT sum(amount) FROM ledger WHERE name=?", (who["name"],)
    ).fetchone()[0]
    if balance < d.amount:
        s.error("Недостаточно демо-средств", 409)
    return target, balance, tg.validate(c, who["name"], d, at)


def execute_transfer(c, n, d, target, at):
    note = d.clean_note()
    key = str(d.key)
    fingerprint = tg.fingerprint(d)
    who = s.profile(c, n)
    tx = uuid.uuid4().hex
    day = tg.utc_day(at)
    c.execute(
        "INSERT INTO transfer_clock VALUES(?,?,?,?,?)",
        (tx, n, d.recipient, at, d.amount),
    )
    c.execute("INSERT INTO sent VALUES(?,?,?,?)", (n, key, fingerprint, tx))
    for owner, peer, amount in [
        (n, target, -d.amount),
        (d.recipient, who, d.amount),
    ]:
        title = peer["label"] + (" · " + note if note else "")
        c.execute(
            "INSERT INTO ledger(tx,name,counterparty,amount,title,day,category) VALUES(?,?,?,?,?,?,'Переводы')",
            (tx, owner, peer["name"], amount, title, day),
        )
    return {"tx": tx}
