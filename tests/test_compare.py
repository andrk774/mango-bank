"""Real HTTP handlers and a disposable SQLite database. No partner credentials."""

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from unittest.mock import patch

from test_release import Lab

import compare
import store


class Compare(Lab):
    def setUp(self):
        super().setUp()
        self.inputs = {
            "event": uuid.uuid4().hex,
            "kind": "loan",
            "amount": 10000000,
            "months": 12,
        }
        self.trip = {
            "country": "Турция",
            "start": (date.today() + timedelta(days=2)).isoformat(),
            "nights": 5,
            "adults": 2,
            "ages": [9],
        }
        self.enterContext(patch.dict(os.environ, MANGO_COMPARE_TOKEN="j" * 40))
        self.auth = {"Authorization": "Bearer " + "j" * 40}

    def test_same_event_one_result_and_one_consent_per_recipient(self):
        def send(_):
            return self.post(self.a, "compare/start", **self.inputs)

        with ThreadPoolExecutor(3) as pool:
            results = list(pool.map(send, range(3)))
        row = results[0]
        self.assertEqual(results, [row] * 3)
        self.assertEqual(len(self.a.get("/api/compare").json()["sessions"]), 1)
        self.assertEqual(self.b.get("/api/compare").json()["sessions"], [])
        self.assertEqual(
            self.a.post(
                "/api/compare/start", json={**self.inputs, "months": 9}
            ).status_code,
            409,
        )
        offer = row["offers"][0]
        self.assertGreater(offer["with_extra"], offer["without"])
        body = {
            "id": row["id"],
            "provider": offer["provider"],
            "extra": True,
            "version": row["version"],
            "total": offer["with_extra"],
            "consent": True,
        }
        for delta, code in [
            ({"total": 5}, 409),
            ({"consent": False}, 400),
            ({"consent": "yes"}, 422),
            ({"provider": "bad"}, 422),
            ({"version": "old"}, 409),
        ]:
            self.assertEqual(
                self.a.post("/api/compare/choose", json={**body, **delta}).status_code,
                code,
            )
        self.assertEqual(self.b.post("/api/compare/choose", json=body).status_code, 404)
        choice = self.post(self.a, "compare/choose", **body)
        self.assertEqual(choice, self.post(self.a, "compare/choose", **body))
        self.assertEqual(
            self.a.post(
                "/api/compare/choose", json={**body, "extra": False}
            ).status_code,
            409,
        )
        with store.db() as c:
            self.assertEqual(
                c.execute("SELECT count(*) FROM compare_choices").fetchone()[0], 1
            )
            self.assertEqual(c.execute("SELECT count(*) FROM bills").fetchone()[0], 0)

    def test_math_sort_and_feedback(self):
        loan = compare.calculate("loan", 1000000, 1)
        self.assertEqual(
            loan[0]["without"], 1000000 + round(1000000 * loan[0]["rate_bps"] / 120000)
        )
        dep = compare.calculate("deposit", 1000000, 12)
        self.assertEqual(dep[0]["without"], 1000000 + dep[0]["rate_bps"] * 100)
        self.assertTrue(dep[0]["without"] > dep[-1]["without"])
        self.assertGreater(compare.calculate("business", 1000000, 12)[0]["without"], 0)
        row = self.post(self.a, "compare/start", **self.inputs)
        result = self.post(
            self.a, "compare/quiz", id=row["id"], provider=row["offers"][0]["provider"]
        )
        self.assertTrue(result["correct"])
        self.assertEqual(
            self.a.post(
                "/api/compare/quiz",
                json={"id": row["id"], "provider": row["offers"][-1]["provider"]},
            ).status_code,
            409,
        )
        self.assertEqual(self.b.get("/api/compare/metrics").status_code, 403)
        manager = self.add("boss", False, "manager")
        self.assertEqual(
            manager.get("/api/compare/metrics").json()["variants"][0]["correct"], 1
        )

    def test_network_guard_and_stale_terms(self):
        with patch.dict(os.environ, BANK_STAFF_NETWORKS="10.0.0.0/8"):
            self.assertEqual(
                self.a.get(
                    "/api/compare/ops", headers={"X-Forwarded-For": "10.0.0.1"}
                ).status_code,
                403,
            )
            self.assertEqual(self.a.get("/api/compare").status_code, 200)
        row = self.post(self.a, "compare/start", **self.inputs)
        offer = row["offers"][0]
        with patch.object(store, "now", return_value=row["expires"]):
            self.a = self.session("owner")
            self.assertEqual(
                self.a.post(
                    "/api/compare/choose",
                    json={
                        "id": row["id"],
                        "provider": offer["provider"],
                        "version": row["version"],
                        "extra": False,
                        "total": offer["without"],
                        "consent": True,
                    },
                ).status_code,
                409,
            )

    def test_one_reminder_and_opt_out(self):
        self.post(
            self.a,
            "compare/preferences",
            channel="home",
            follow_up=True,
            policy=date.today().isoformat(),
        )
        row = self.post(self.a, "compare/start", **self.inputs)
        self.assertEqual(self.post(self.a, "compare/visit", channel="inbox"), [])
        with patch.object(store, "now", return_value=row["created"] + 86401):
            self.a = self.session("owner")
            reminders = self.post(self.a, "compare/visit", channel="home")
            self.assertEqual(len(reminders), 2)
            self.assertEqual(self.post(self.a, "compare/visit", channel="home"), [])
            self.post(
                self.a,
                "compare/preferences",
                channel="off",
                follow_up=False,
                policy=None,
            )
            self.assertEqual(self.post(self.a, "compare/visit", channel="home"), [])
        self.assertEqual(
            self.session("client").get("/api/compare").json()["channel"], "off"
        )

    def test_travel_revalidation(self):
        path = "/api/compare/travel/"
        self.assertEqual(self.a.post(path + "quote", json=self.trip).status_code, 401)

        def send(method, **data):
            return self.a.post(
                path + method, json={**self.trip, **data}, headers=self.auth
            )

        for delta in [
            {"ages": [18]},
            {"adults": 0},
            {"adults": 12},
            {"start": "2020-01-01"},
            {"name": "x"},
            {"ages": [True]},
        ]:
            self.assertEqual(send("quote", **delta).status_code, 422)
        q = send("quote").raise_for_status().json()
        chosen = q["offers"][0]
        check = {
            "provider": chosen["provider"],
            "id": q["id"],
            "version": q["version"],
            "price": chosen["price"],
        }
        self.assertEqual(send("check", **check).json()["offer"], chosen)
        for delta in [
            {"country": "Россия"},
            {"nights": 3},
            {"ages": [8]},
            {"price": 1},
            {"version": "other"},
        ]:
            self.assertEqual(send("check", **{**check, **delta}).status_code, 409)
        with patch.object(store, "now", return_value=q["expires"]):
            self.assertEqual(send("check", **check).status_code, 409)
