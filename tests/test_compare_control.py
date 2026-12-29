"""Acceptance tests for offline analytics, reconciliation and policy replay."""

import datetime as dt
import os
from unittest.mock import patch

from test_release import Lab, uid

import compare
import compare_checks as checks
import compare_ops
import controls
import store as s

PATH = "/api/compare/control"


class CompareControl(Lab):
    def setUp(self):
        super().setUp()
        self.manager = self.add("vera", False, "manager")

    def report(self):
        return self.manager.get(PATH).raise_for_status().json()

    def submit(self, method, **params):
        return self.post(self.manager, "compare/control/" + method, **params)

    def test_staff_only_and_fresh_session(self):
        for user in (self.b, self.a, self.add("watcher", False, "ops")):
            self.assertEqual(user.get(PATH).status_code, 403)
            self.assertEqual(user.post(PATH + "/benchmark", json={}).status_code, 403)
        with patch.dict(os.environ, {"BANK_STAFF_NETWORKS": "10.0.0.0/8"}):
            self.assertEqual(self.manager.get(PATH).status_code, 403)
            self.assertEqual(
                self.manager.post(PATH + "/benchmark", json={}).status_code, 403
            )
        with s.db(True) as c:
            c.execute("DELETE FROM confirmations")
        self.assertEqual(
            self.manager.post(PATH + "/preview", json=self.scenario()).status_code, 428
        )
        with s.db(True) as c:
            controls.change(c, "vera", "manager", grant=False)
        self.assertEqual(self.manager.get(PATH).status_code, 401)

    def test_loss_boundaries_and_round_once(self):
        groups = [
            {"ead": 200_000_000, "pd": 0, "lgd": 10000},
            {"ead": 101, "pd": 5000, "lgd": 5000},
            {"ead": 100_000_000, "pd": 400, "lgd": 3500},
        ]
        data = self.submit("loss", groups=groups)
        self.assertEqual([r["loss"] for r in data["groups"]], [0, 25, 1_400_000])
        self.assertEqual(data["total"], 1_400_025)
        for delta in ({"pd": False}, {"lgd": 10001}, {"ead": -20}, {"owner": "client"}):
            self.assertGreaterEqual(
                self.manager.post(
                    PATH + "/loss", json={"groups": [groups[0] | delta]}
                ).status_code,
                400,
            )

    def scenario(self):
        return {
            "provider": "lima",
            "revision": 0,
            "loan": 1490,
            "deposit": 1180,
            "extra": 240,
            "fee": 165,
            "fixed": 49100,
        }

    def test_draft_bound_to_curator_terms_and_base(self):
        expected = compare.calculate("business", 10_000_000, 12)
        proposal = self.scenario()
        trial = self.submit("preview", **proposal)
        self.assertEqual([v["diff"] for v in trial["examples"]], [0, 0, 0, 1200])
        payload = {"ref": trial["ref"], "approved": True}
        other = self.add("alex", False, "manager")
        other_draft = self.post(other, "compare/control/preview", **proposal)
        self.assertEqual(other.post(PATH + "/publish", json=payload).status_code, 409)
        self.assertEqual(
            self.manager.post(
                PATH + "/publish", json=payload | {"approved": False}
            ).status_code,
            409,
        )
        self.submit("publish", **payload)
        self.assertEqual(
            self.manager.post(PATH + "/publish", json=payload).status_code, 409
        )
        self.assertEqual(
            other.post(
                PATH + "/publish", json=payload | {"ref": other_draft["ref"]}
            ).status_code,
            409,
        )
        proposal.update(revision=1, fixed=-1)
        self.assertGreaterEqual(
            self.manager.post(PATH + "/preview", json=proposal).status_code, 400
        )
        self.assertEqual(self.report()["rates"]["lima"][-1], 49100)
        self.assertEqual(compare.calculate("business", 10_000_000, 12), expected)
        proposal.update(fixed=51000)
        ref = self.submit("preview", **proposal)["ref"]
        with s.db(True) as c:
            c.execute("UPDATE mc_draft SET at=at-600")
        self.assertEqual(
            self.manager.post(
                PATH + "/publish", json={"ref": ref, "approved": True}
            ).status_code,
            409,
        )
        with patch.object(compare, "TARIFF", "later"):
            self.assertEqual(self.report()["revision"], 0)

    def test_campaign_month_end_zero_and_previous_version(self):
        now = int(dt.datetime(2026, 1, 18, tzinfo=dt.UTC).timestamp())
        with patch.object(s, "now", return_value=now):
            self.manager = self.session("vera")
            acct = self.session("client")
            invite = self.post(
                self.manager,
                "compare/ops/review",
                provider="lima",
                merchant="owner",
                approved=True,
                tariff=compare.TARIFF,
            )
            self.post(self.manager, "compare/ops/probe", provider="lima", **invite)
            code = self.post(
                self.manager,
                "compare/ops/campaign",
                provider="lima",
                **invite,
                title="Сравнение",
                material="Учебное",
                cost=20001,
                ends="2026-03-01",
                approved=True,
                request_id=uid().replace("-", ""),
            )["code"]
            plan = {
                "month": "2026-01",
                "target": 2,
                "code": code,
                "previous": 0,
                "approved": True,
            }
            ref = self.submit("plan", **plan)["id"]
            self.assertEqual(
                self.manager.post(PATH + "/plan", json=plan).status_code, 409
            )
            r = self.report()["plans"][0]
            self.assertIsNone(r["actual"])
            self.assertEqual(r["planned"], 10001)
            self.submit("plan", **(plan | {"previous": ref, "target": 5}))
            for _ in range(2):
                self.post(
                    acct,
                    "compare/start",
                    campaign=code,
                    kind="deposit",
                    amount=100000,
                    months=7,
                    event=uid().replace("-", ""),
                )
            self.assertEqual(self.report()["plans"][0]["actual"], 20001)
        with patch.object(s, "now", return_value=now + 20 * 86400):
            self.manager = self.session("vera")
            self.assertEqual(
                self.manager.post(PATH + "/plan", json=plan).status_code, 409
            )
            self.submit("plan", **(plan | {"month": "2026-02", "target": 6}))
            self.post(
                self.session("owner"),
                "compare/start",
                campaign=code,
                kind="loan",
                amount=120000,
                months=7,
                event=uid().replace("-", ""),
            )
            plans = self.report()["plans"]
            self.assertEqual(
                [(p["target"], p["acquired"], p["latest"]) for p in plans],
                [(6, 2, 1), (5, 1, 1), (2, 1, 0)],
            )

    def test_report_errors_and_worker_staleness(self):
        q = self.report()["quality"]
        self.assertTrue(q["stale"])
        self.assertTrue(
            all(t["last"] is None and t["count"] == 0 for t in q["reports"])
        )
        self.post(
            self.b,
            "compare/start",
            kind="loan",
            amount=120000,
            months=6,
            event=uid().replace("-", ""),
        )
        with s.db(True) as c:
            compare_ops.maintenance(c)
            c.execute("UPDATE compare_sessions SET accepted=created,source='orphan'")
        q = self.report()["quality"]
        self.assertFalse(q["stale"])
        problems = {t["title"] for t in q["reports"] if t["issues"]}
        self.assertEqual(problems, {"Переходы из рекламы", "Выбор клиента"})
        with s.db(True) as c:
            c.execute("UPDATE mc_signals SET at=at-181 WHERE lag=-1")
        self.assertTrue(self.report()["quality"]["stale"])

    def test_policy_replay_and_review_audit(self):
        rules = self.submit("policy", threshold=10_000_000)
        self.assertEqual(
            [(r["missed"], r["fp"]) for r in rules], [(0, 3), (5999999, 2)]
        )
        case = {
            "threshold": 10_000_000,
            "rule": rules[1]["version"],
            "sample": 2,
            "days": 3,
            "decision": "pass",
            "previous": 0,
        }
        bad = case | {"rule": rules[0]["version"]}
        self.assertEqual(self.manager.post(PATH + "/review", json=bad).status_code, 409)
        ref = self.submit("review", **case)["id"]
        self.assertEqual(
            self.manager.post(PATH + "/review", json=case).status_code, 409
        )
        self.submit(
            "review", **(case | {"previous": ref, "decision": "pause", "days": 7})
        )
        data = self.report()
        self.assertEqual([x["decision"] for x in data["reviews"]], ["pause", "pass"])
        self.assertNotIn("manager", data["reviews"][0])
        self.assertEqual(data["reviews"][0]["due"] - data["reviews"][0]["at"], 604800)
        self.assertTrue(all(not t["issues"] for t in data["quality"]["reports"]))
        with s.db() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM holds").fetchone()[0], 0)
            self.assertEqual(
                c.execute(
                    "SELECT count(*) FROM audit WHERE event='compare.review_case'"
                ).fetchone()[0],
                2,
            )

    def test_assistant_versions_and_sums(self):
        first = self.submit("benchmark")
        baseline, candidate = first["reports"]
        self.assertEqual(
            [r["q"] for r in candidate["tests"]], [r["q"] for r in baseline["tests"]]
        )
        self.assertEqual(candidate["accuracy"], 1)
        self.assertEqual(candidate["errors"], 0)
        self.assertGreaterEqual(candidate["p95_us"], candidate["median_us"])
        self.assertTrue(all(t["delta"] == 0 for t in candidate["tests"]))
        self.assertTrue(all(t["delta"] is None for t in baseline["tests"]))
        modified = (*checks.QUESTIONS[0][:-1], 32_421_249)
        with patch.object(checks, "QUESTIONS", (modified,)):
            second = self.submit("benchmark")["reports"][1]
            self.assertEqual(second["accuracy"], 0)
            self.assertEqual(second["tests"][0]["delta"], 1)
        runs = self.report()["benchmarks"]
        self.assertEqual(runs[1]["reports"][1]["correct"], 8)
        self.assertEqual(runs[0]["reports"][1]["correct"], 0)

    def test_assistant_read_only(self):
        result = self.post(self.b, "assistant", q="Эквайринг 130 000 на 1 месяц")
        self.assertEqual(result["total"], 263500)
        self.assertEqual(result["title"], "Лима")
        for q in (
            "Вклад 2000 на 61 месяц",
            "Переведи 2000 на 12 месяцев",
            "Вклад 10000001 на 1 месяц",
        ):
            self.assertNotEqual(self.post(self.b, "assistant", q=q)["kind"], "quote")
        with s.db() as c:
            self.assertFalse(c.execute("SELECT 1 FROM compare_sessions").fetchone())
