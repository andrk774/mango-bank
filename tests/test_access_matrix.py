"""Cross-role and cross-owner checks for the additional operator surfaces."""

import datetime as dt
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import main
import store


class AccessMatrix(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(store, "HOME", Path(tmp.name)))
        self.enterContext(patch.object(store, "SECURE", True))
        self.enterContext(
            patch.dict(os.environ, PAYMENT_MODE="offline", ENABLE_LIVE_PAYMENTS="0")
        )
        store.setup()
        self.clients = {}
        for name in ["alice", "bob", "reader"]:
            password = uuid.uuid4().hex
            store.account(name, password, merchant=name != "reader")
            client = TestClient(
                main.app, base_url="https://bank.example.org", headers={"X-Mango": "1"}
            )
            client.post(
                "/api/login", json={"name": name, "password": password}
            ).raise_for_status()
            self.addCleanup(client.close)
            self.clients[name] = client

    def test_operator_access_is_revoked_immediately_and_header_cannot_impersonate(self):
        client = self.clients["alice"]
        self.assertEqual(client.get("/api/operations/slo").status_code, 403)
        with store.db(True) as c:
            c.execute("INSERT INTO grants VALUES('alice','ops','')")
        self.assertEqual(client.get("/api/operations/slo").status_code, 200)
        self.assertEqual(
            client.get(
                "/api/operations/slo", headers={"X-Mango-User": "bob"}
            ).status_code,
            409,
        )
        with store.db(True) as c:
            c.execute("DELETE FROM grants WHERE name='alice' AND role='ops'")
        self.assertEqual(client.get("/api/operations/slo").status_code, 403)

    def test_anonymous_operator_views_are_closed(self):
        with TestClient(main.app, base_url="https://bank.example.org") as client:
            for path in [
                "/api/operations/slo",
                "/api/operations/metrics",
                "/api/operations/exhausted-checks",
                "/api/data-quality",
            ]:
                with self.subTest(path=path):
                    self.assertEqual(client.get(path).status_code, 401)

    def test_merchant_and_reader_cannot_resume_a_foreign_check(self):
        invoice = self.clients["alice"].post(
            "/api/bills",
            json={
                "key": str(uuid.uuid4()),
                "title": "Private order",
                "amount": 1250,
                "mode": "demo",
                "gateway": "demo",
            },
        )
        invoice.raise_for_status()
        bid = invoice.json()["id"]
        self.assertEqual(
            self.clients["bob"]
            .post(f"/api/bills/{bid}/resume-check", json={})
            .status_code,
            404,
        )
        with store.db(True) as c:
            c.execute("INSERT INTO grants VALUES('reader','read','alice')")
        self.assertEqual(
            self.clients["reader"]
            .post(f"/api/bills/{bid}/resume-check", json={})
            .status_code,
            403,
        )

    def test_quality_report_keeps_personal_journals_separate(self):
        today = dt.datetime.now(dt.UTC).date().isoformat()
        ids = {}
        for name, amount in [("alice", -1100), ("bob", -2200)]:
            result = self.clients[name].post(
                "/api/entries",
                json={
                    "day": today,
                    "title": name + " private",
                    "category": "test",
                    "amount": amount,
                },
            )
            result.raise_for_status()
            ids[name] = result.json()["id"]
        for name in ["alice", "bob"]:
            result = self.clients[name].get(
                "/api/data-quality", params={"start": today, "end": today}
            )
            result.raise_for_status()
            rows = result.json()["journal"]["rows"]
            self.assertEqual([row["id"] for row in rows], [ids[name]])


if __name__ == "__main__":
    unittest.main()
