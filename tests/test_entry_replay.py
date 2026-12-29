"""The personal journal has its own owner-scoped create replay contract."""

import os
import sys
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main
import store as db


class EntryReplay(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(db, "HOME", Path(tmp)))
        self.enterContext(patch.dict(os.environ, PAYMENT_MODE="offline"))
        db.setup()
        self.clients = []
        for name in ("alice", "bob"):
            password = uuid.uuid4().hex
            db.account(name, password)
            client = self.enterContext(TestClient(main.app))
            client.headers["X-Mango"] = "1"
            client.post(
                "/api/login", json={"name": name, "password": password}
            ).raise_for_status()
            self.clients.append(client)
        self.a, self.b = self.clients
        self.entry = {
            "day": main.today(),
            "title": "Личный расход",
            "category": "Дом",
            "amount": -12345,
            "key": uuid.uuid4().hex,
        }

    def add(self, body=None, client=None):
        return (client or self.a).post("/api/entries", json=body or self.entry)

    def count(self, owner="alice"):
        with db.db() as conn:
            return conn.execute(
                "SELECT count(*) FROM entries WHERE name=?", (owner,)
            ).fetchone()[0]

    def test_lost_response_replay_returns_original_id_and_survives_restart(self):
        initial = self.add()
        self.assertEqual(initial.status_code, 200, initial.text)
        original_id = initial.json()["id"]
        # The caller did not receive the first response; database setup cannot
        # expire the receipt or let the same create request run again.
        db.setup()
        replay = self.add()
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(
            replay.json(),
            {"ok": True, "id": original_id, "replayed": True, "deleted": False},
        )
        self.assertEqual(self.count(), 1)

    def test_parallel_same_key_creates_one_row(self):
        def send(_):
            with TestClient(
                main.app, cookies=self.a.cookies, headers={"X-Mango": "1"}
            ) as client:
                response = self.add(client=client)
                return response.status_code, response.json()

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(send, range(4)))
        self.assertEqual([status for status, _ in results], [200] * 4, results)
        self.assertEqual(len({body["id"] for _, body in results}), 1)
        self.assertEqual(sum(not body["replayed"] for _, body in results), 1)
        self.assertEqual(self.count(), 1)

    def test_normalized_replay_and_changed_body_conflict(self):
        first = self.add(dict(self.entry, title="  Личный расход  ", category=" Дом "))
        self.assertEqual(first.status_code, 200, first.text)
        replay = self.add()
        self.assertEqual(replay.json()["id"], first.json()["id"])
        for field, value in [
            ("title", "Другой расход"),
            ("category", "Кафе"),
            ("amount", -100),
            ("day", "2025-01-01"),
        ]:
            with self.subTest(field=field):
                self.assertEqual(
                    self.add(dict(self.entry, **{field: value})).status_code, 409
                )
        self.assertEqual(self.count(), 1)

    def test_different_keys_and_owners_are_independent(self):
        initial = self.add()
        other_key = self.add(dict(self.entry, key=uuid.uuid4().hex))
        other_owner = self.add(client=self.b)
        for response in (initial, other_key, other_owner):
            self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            len({r.json()["id"] for r in (initial, other_key, other_owner)}), 3
        )
        self.assertEqual((self.count(), self.count("bob")), (2, 1))
        # Store scopes and client-supplied actor hints cannot select another owner.
        scoped = self.a.post(
            "/api/entries", json=self.entry, headers={"X-Mango-Shop": "bob"}
        )
        self.assertEqual(scoped.status_code, 200)
        self.assertEqual(scoped.json()["id"], initial.json()["id"])
        self.assertEqual(
            self.a.post(
                "/api/entries", json=self.entry, headers={"X-Mango-User": "bob"}
            ).status_code,
            409,
        )
        self.assertEqual(self.add(dict(self.entry, owner="bob")).status_code, 422)

    def test_deleted_receipt_is_retained_and_does_not_recreate(self):
        first = self.add()
        self.assertEqual(first.status_code, 200, first.text)
        entry_id = first.json()["id"]
        url = f"/api/entries/{entry_id}/delete"
        self.assertEqual(self.b.post(url, json={}).status_code, 404)
        self.a.post(url, json={}).raise_for_status()
        replay = self.add()
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(
            replay.json(),
            {"ok": True, "id": entry_id, "replayed": True, "deleted": True},
        )
        self.assertEqual(self.add(dict(self.entry, amount=-1)).status_code, 409)
        self.assertEqual(self.count(), 0)

    def test_edit_does_not_change_original_create_receipt(self):
        first = self.add()
        self.assertEqual(first.status_code, 200, first.text)
        entry_id = first.json()["id"]
        edited = {k: v for k, v in self.entry.items() if k != "key"}
        edited["title"] = "Уточнённая запись"
        self.a.post(f"/api/entries/{entry_id}/edit", json=edited).raise_for_status()
        self.assertEqual(self.add().json()["id"], entry_id)
        with db.db() as conn:
            self.assertEqual(
                conn.execute(
                    "SELECT title FROM entries WHERE id=?", (entry_id,)
                ).fetchone()[0],
                edited["title"],
            )

    def test_keyless_clients_remain_independent_and_validation_does_not_claim_key(self):
        legacy = {k: v for k, v in self.entry.items() if k != "key"}
        first, second = self.add(legacy), self.add(legacy)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertNotEqual(first.json()["id"], second.json()["id"])
        for invalid_key in ("", "short", "!" * 32, "x" * 129):
            self.assertEqual(
                self.add(dict(self.entry, key=invalid_key)).status_code, 422
            )
        self.assertEqual(self.add(dict(self.entry, amount=0)).status_code, 400)
        self.assertEqual(self.add().status_code, 200)
        self.assertEqual(self.count(), 3)

    def test_journal_creation_does_not_change_demo_balance(self):
        before = self.a.get("/api/state").json()["balance"]
        response = self.add()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.a.get("/api/state").json()["balance"], before)

    def test_receipt_failure_rolls_back_entry_and_allows_same_request(self):
        with db.db(True) as conn:
            conn.execute(
                """CREATE TRIGGER reject_test_receipt BEFORE INSERT ON entry_receipts
                BEGIN SELECT RAISE(ABORT, 'injected receipt failure'); END"""
            )
        with TestClient(
            main.app,
            cookies=self.a.cookies,
            headers={"X-Mango": "1"},
            raise_server_exceptions=False,
        ) as client:
            response = self.add(client=client)
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.count(), 0)
        with db.db(True) as conn:
            conn.execute("DROP TRIGGER reject_test_receipt")
        retry = self.add()
        self.assertEqual(retry.status_code, 200, retry.text)
        self.assertFalse(retry.json()["replayed"])
        self.assertEqual(self.count(), 1)


if __name__ == "__main__":
    unittest.main()
