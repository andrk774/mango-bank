"""Bank Compare. Fresh databases, previous data and synthetic feedback only."""

import os
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

from test_release import Lab

import compare
import compare_insights as analytics
import store


class CompareInsights(Lab):
    def setUp(self):
        super().setUp()
        self.curator = self.add("coach", False, "manager")

    def research(self, client=None, kind="loan", amount=10000001, months=12):
        return self.post(
            client or self.a,
            "compare/start",
            kind=kind,
            amount=amount,
            months=months,
            event=uuid4().hex,
        )

    def metrics(self):
        return self.curator.get("/api/compare/metrics").raise_for_status().json()

    def answer(self, client, row, correct):
        option = row["offers"][0 if correct else -1]
        response = self.post(
            client, "compare/quiz", id=row["id"], provider=option["provider"]
        )
        self.assertEqual(response["correct"], correct)

    def choice(self, row):
        o = row["offers"][0]
        return {
            "id": row["id"],
            "provider": o["provider"],
            "total": o["with_extra"],
            "consent": True,
            "extra": True,
            "version": row["version"],
        }

    def test_first_answer_and_attempts_are_different(self):
        # Use two independent test accounts in the same experimental group.
        second = next(
            f"tester{i}"
            for i in range(100)
            if int(store.digest(f"tester{i}")[0], 16) % 2
            == int(store.digest("owner")[0], 16) % 2
        )
        other = self.add(second)
        for _ in range(9):
            self.answer(self.a, self.research(), True)
        self.answer(other, self.research(other), False)
        self.research()
        v = self.metrics()["variants"][0]
        self.assertEqual(
            (v["first_correct"], v["first_answers"], v["correct"], v["answers"]),
            (1, 2, 9, 10),
        )
        self.assertEqual((v["created"], v["shown"], v["people"]), (11, 0, 2))

    def test_answer_order_and_legacy_uncertainty(self):
        first, second = self.research(), self.research()
        self.answer(self.a, second, False)
        self.answer(self.a, first, True)
        before = self.metrics()["variants"][0]
        self.assertEqual((before["first_answers"], before["first_correct"]), (1, 0))
        with store.db(True) as c:
            c.execute("DROP TABLE compare_signals")
        store.setup()
        store.setup()
        self.answer(self.a, self.research(), True)
        after = self.metrics()["variants"][0]
        self.assertEqual(
            (after["first_answers"], after["unknown_order"], after["answers"]),
            (0, 1, 3),
        )

    def test_distinct_views_and_cross_product_audience(self):
        row = self.research()
        self.research(kind="business")
        self.research(kind="deposit")
        self.research(self.b, kind="deposit")
        self.assertEqual(self.metrics()["variants"][0]["shown"], 0)
        with ThreadPoolExecutor(3) as pool:
            views = list(
                pool.map(
                    lambda _: self.post(self.a, "compare/seen", id=row["id"]), range(3)
                )
            )
        self.assertEqual(views, [{"seen": True}] * 3)
        m = self.metrics()
        self.assertEqual(m["variants"][0]["shown"], 1)
        self.assertEqual(m["people"], 2)
        self.assertEqual(
            m["coverage"], [{"products": 1, "people": 1}, {"products": 3, "people": 1}]
        )
        self.assertEqual(sum(g["people"] for g in m["products"]), 4)
        self.assertNotIn(row["id"], str(m))
        for _ in range(2):
            self.post(self.a, "compare/opened", id=row["id"])
        product = next(p for p in self.metrics()["products"] if p["kind"] == "loan")
        self.assertEqual(
            (product["no_signal"], product["viewed_open"], product["reviewing"]),
            (0, 0, 1),
        )
        for action in ("seen", "opened", "decline"):
            self.assertEqual(
                self.b.post(
                    "/api/compare/" + action, json={"id": row["id"]}
                ).status_code,
                404,
            )
        self.assertEqual(
            self.b.get("/api/compare/explain/" + row["id"]).status_code, 404
        )
        self.assertEqual(self.b.get("/api/compare/metrics").status_code, 403)
        with patch.dict(os.environ, BANK_STAFF_NETWORKS="127.0.0.1"):
            self.assertEqual(self.curator.get("/api/compare/metrics").status_code, 403)

    def test_disjoint_outcomes_and_no_reminder_after_refusal(self):
        self.post(
            self.a, "compare/preferences", channel="inbox", policy=None, follow_up=True
        )
        row = self.research()
        for _ in range(2):
            self.post(self.a, "compare/decline", id=row["id"])
        self.assertEqual(
            self.a.post("/api/compare/choose", json=self.choice(row)).status_code, 409
        )
        self.assertEqual(
            self.a.post(
                "/api/compare/quiz", json={"id": row["id"], "provider": "lima"}
            ).status_code,
            409,
        )
        with patch.object(store, "now", return_value=row["created"] + compare.DAY + 1):
            self.assertEqual(
                self.post(self.session("owner"), "compare/visit", channel="inbox"), []
            )
        # Advancing the clock invalidated both prior sessions.
        self.a, self.curator = self.session("owner"), self.session("coach")
        expired, changed, selected = self.research(), self.research(), self.research()
        with store.db(True) as c:
            c.execute(
                "UPDATE compare_sessions SET expires=0 WHERE id=?", (expired["id"],)
            )
            c.execute(
                "UPDATE compare_sessions SET version='old' WHERE id=?", (changed["id"],)
            )
        bad = {**self.choice(selected), "total": 1}
        self.assertEqual(self.a.post("/api/compare/choose", json=bad).status_code, 409)
        self.post(self.a, "compare/choose", **self.choice(selected))
        self.assertEqual(
            self.a.post(
                "/api/compare/decline", json={"id": selected["id"]}
            ).status_code,
            409,
        )
        m = self.metrics()
        g = m["products"][0]
        self.assertEqual(
            [
                g[k]
                for k in (
                    "chosen",
                    "declined",
                    "expired",
                    "changed",
                    "pending",
                    "price_rejections",
                )
            ],
            [1, 1, 1, 1, 0, 1],
        )
        self.assertEqual(
            m["extras"],
            {"decisions": 1, "insured": 1, "premiums": selected["offers"][0]["extra"]},
        )

    def test_payments_reconcile_frozen_quotes(self):
        for amount, months in [(100000, 1), (10000001, 17), (1000000000, 60)]:
            row = self.research(amount=amount, months=months)
            with patch.object(compare, "TERMS", {}):
                r = (
                    self.a.get("/api/compare/explain/" + row["id"])
                    .raise_for_status()
                    .json()
                )
            for offer in row["offers"]:
                lines = r[offer["provider"]]["payments"]
                self.assertEqual(len(lines), months)
                self.assertEqual(sum(p["principal"] for p in lines), amount)
                self.assertEqual(lines[-1]["balance"], 0)
                self.assertEqual(
                    sum(p["payment"] for p in lines) + offer["extra"],
                    offer["with_extra"],
                )
                self.assertEqual(
                    lines[0]["interest"], (amount * offer["rate_bps"] + 60000) // 120000
                )

    def test_turnover_leaders_and_parallel_prices(self):
        row = self.research(kind="business")
        changes = self.a.get("/api/compare/explain/" + row["id"]).json()["changes"]
        self.assertEqual(
            [(t["old"], t["new"]) for t in changes],
            [("wave", "lima"), ("lima", "north")],
        )
        self.assertEqual([t["threshold"] for t in changes], [10888889, 28571429])
        for t in changes:
            for key, leader in [("before", t["old"]), ("after", t["new"])]:
                sample = t[key]
                terms = compare.calculate("business", sample["turnover"], 1)
                self.assertEqual(terms[0]["provider"], leader)
                self.assertEqual(
                    sample["costs"], {o["provider"]: o["without"] for o in terms}
                )
        self.assertEqual(
            analytics.changes_of_leader([dict(o, rate_bps=100) for o in row["offers"]]),
            [],
        )

    def test_deposit_renewal_and_early_exit_do_not_mutate_the_choice(self):
        row = self.research(kind="deposit", amount=10000000)
        offer = row["offers"][0]
        choice = self.post(
            self.a, "compare/choose", **{**self.choice(row), "extra": False}
        )
        payload = {
            "id": row["id"],
            "provider": offer["provider"],
            "renewal_bps": 1000,
            "early_bps": 100,
            "after": 6,
        }
        trial = self.post(self.a, "compare/scenario", **payload)
        self.assertEqual(trial["maturity"], offer["without"])
        self.assertEqual(trial["early"], 10050000)
        self.assertEqual(trial["renewed"], offer["without"] * 11 // 10)
        for delta in [
            {"after": 12},
            {"renewal_bps": -1},
            {"early_bps": True},
            {"early_bps": 10001},
            {"after": 2.2},
        ]:
            self.assertIn(
                self.a.post(
                    "/api/compare/scenario", json={**payload, **delta}
                ).status_code,
                [400, 422],
            )
        self.assertEqual(
            self.b.post("/api/compare/scenario", json=payload).status_code, 404
        )
        self.assertEqual(
            self.a.get("/api/compare").json()["sessions"][0]["choices"], [choice]
        )
