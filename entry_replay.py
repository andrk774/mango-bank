"""Replay receipts for manual personal-journal creates, not demo transfers.

Receipts live for the lifetime of the database, including after entry deletion.
They intentionally have no entry foreign key: deleting a journal row must not
make a previously committed request runnable again. Legacy keyless callers
retain their old independent-create behavior. Call create inside BEGIN IMMEDIATE.
"""

import json

import store as s

SCHEMA = """
CREATE TABLE IF NOT EXISTS entry_receipts(
 owner TEXT NOT NULL REFERENCES profiles, request_key TEXT NOT NULL,
 fingerprint TEXT NOT NULL, entry_id INTEGER NOT NULL, created INTEGER NOT NULL,
 PRIMARY KEY(owner,request_key));
"""


def create(c, owner, values, key, insert):
    if key is None:
        return {"ok": True, "id": insert(c, owner, values)}
    fingerprint = "v1:" + s.digest(
        json.dumps(values, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    )
    receipt = c.execute(
        "SELECT fingerprint,entry_id FROM entry_receipts WHERE owner=? AND request_key=?",
        (owner, key),
    ).fetchone()
    if receipt:
        if receipt["fingerprint"] != fingerprint:
            s.error("Этот ключ уже использован для другой записи", 409)
        exists = c.execute(
            "SELECT 1 FROM entries WHERE name=? AND id=?", (owner, receipt["entry_id"])
        ).fetchone()
        return {
            "ok": True,
            "id": receipt["entry_id"],
            "replayed": True,
            "deleted": not bool(exists),
        }
    entry_id = insert(c, owner, values)
    c.execute(
        "INSERT INTO entry_receipts(owner,request_key,fingerprint,entry_id,created) VALUES(?,?,?,?,?)",
        (owner, key, fingerprint, entry_id, s.now()),
    )
    return {"ok": True, "id": entry_id, "replayed": False, "deleted": False}
