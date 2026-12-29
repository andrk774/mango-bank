"""Contracts for practice, using temporary profiles and a disposable database."""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from test_release import Lab, uid

import recovery
import store as s
import transfer_guard as guard


class Practice(Lab):
    def checkup(self, client=None):
        return (client or self.a).get("/api/validation").raise_for_status().json()

    def test_replay_version_counters_and_actor_isolation(self):
        baseline = self.checkup()
        self.assertEqual(baseline, self.checkup())
        score = baseline["score"]
        self.assertEqual(baseline["baseline"], {"tp": 4, "fp": 3, "fn": 2, "tn": 3})
        self.assertEqual(score, {"tp": 6, "fp": 3, "fn": 0, "tn": 3})
        self.assertEqual(
            baseline["unreported_score"], {"tp": 5, "fp": 3, "fn": 1, "tn": 3}
        )
        self.assertEqual(baseline["risk_score"], {"tp": 6, "fp": 0, "fn": 0, "tn": 6})
        self.assertEqual(len(baseline["risk_rules"]), 3)
        self.assertTrue(
            all(
                not x["alerts"] and not x["hits"] and x["risk"] is None
                for x in baseline["examples"]
            )
        )
        self.assertEqual(sum(score.values()), len(baseline["examples"]))
        self.assertEqual(len(baseline["rules"]), 3)
        item = baseline["examples"][0]
        vote = {
            "version": baseline["version"],
            "sample": item["id"],
            "decision": "pause",
        }
        self.post(self.a, "validation/review", **vote)
        self.post(self.a, "validation/review", **vote)
        self.assertEqual(self.checkup()["examples"][0]["decision"], "pause")
        self.assertIsNone(self.checkup(self.b)["examples"][0]["decision"])
        for change, code in [
            ({"sample": 999}, 404),
            ({"decision": "pass"}, 409),
            ({"version": "0" * 64}, 409),
            ({"reviewer": "client"}, 422),
        ]:
            self.assertEqual(
                self.a.post("/api/validation/review", json=vote | change).status_code,
                code,
            )
        with s.db() as c:
            self.assertEqual(
                c.execute("SELECT count(*) FROM practice_decisions").fetchone()[0], 1
            )
            self.assertEqual(c.execute("SELECT count(*) FROM ledger").fetchone()[0], 2)

    def test_assistant_uses_real_engine_and_no_client_data(self):
        self.post(
            self.a,
            "entries",
            amount=1451,
            title="Закрытая покупка",
            category="Дом",
            day="2026-01-01",
        )
        result = self.post(self.a, "validation/ai")
        self.assertGreaterEqual(len(result["checks"]), 6)
        self.assertTrue(all(x["passed"] for x in result["checks"]), result)
        self.assertNotIn("Закрытая", str(result))
        with patch("assistant.answer", return_value={"kind": "unknown"}):
            self.assertTrue(
                any(
                    not x["passed"]
                    for x in self.post(self.a, "validation/ai")["checks"]
                )
            )
        self.assertEqual(
            self.a.post("/api/validation/ai", json={"query": "other"}).status_code, 422
        )

    def test_drill_age_status_and_no_sensitive_details(self):
        self.bill()
        admin = self.add("inspector", False, "ops")
        self.assertIsNone(self.checkup(admin)["drill"])
        # Measure from snapshot creation, regardless of disk or scheduler latency.
        created = s.now()
        with patch.object(s, "now", return_value=created) as clock:
            path = recovery.snapshot("lab.sqlite")
            clock.return_value = created + 75
            check = recovery.drill(path)
        self.assertEqual(check["backup_age_seconds"], 75)
        self.assertTrue(check["statuses"])
        self.assertGreaterEqual(check["drill_seconds"], check["seconds"])
        self.assertIsNone(self.checkup()["drill"])
        summary = self.checkup(admin)["drill"]
        self.assertEqual(summary["bills"], 1)
        self.assertEqual(summary["entries"], 3)
        self.assertNotIn("owner", str(summary))
        self.assertNotIn("lab.sqlite", str(summary))
        self.assertNotIn("shop", str(summary))

    def test_status_corruption_must_abort_restore(self):
        self.bill()
        original = recovery.sanitize

        def damaged(c):
            original(c)
            c.execute("UPDATE bills SET status='paid'")

        with patch.object(recovery, "sanitize", damaged), self.assertRaises(ValueError):
            recovery.restore(s.HOME / "bank.db", s.HOME / "broken")
        self.assertFalse((s.HOME / "broken").exists())

    def test_parallel_replay_and_conflict(self):
        order = {"recipient": "client", "amount": 3501, "key": uid()}
        preview = self.post(self.a, "transfer/preview", **order)
        self.assertEqual(preview["after"], 10000000 - 3501)
        order["expected"] = preview["expected"]
        with ThreadPoolExecutor(2) as pool:
            results = list(
                pool.map(
                    lambda c: self.post(c, "transfer", **order),
                    [self.a, self.session("owner")],
                )
            )
        self.assertEqual(results[0]["tx"], results[1]["tx"])
        self.assertEqual(
            self.a.post("/api/transfer", json=order | {"amount": 3502}).status_code, 409
        )
        with s.db() as c:
            self.assertEqual(guard.spent(c, "owner"), 3501)

    def test_old_preview_with_changed_balance_and_pending_hold(self):
        order = {"recipient": "client", "amount": 1000, "key": uid()}
        preview = self.post(self.a, "transfer/preview", **order)
        self.post(self.a, "transfer", **(order | {"amount": 1500, "key": uid()}))
        self.assertEqual(
            self.a.post(
                "/api/transfer", json=order | {"expected": preview["expected"]}
            ).status_code,
            409,
        )
        big = {"recipient": "client", "amount": guard.LARGE, "key": uid()}
        big["expected"] = self.post(self.a, "transfer/preview", **big)["expected"]
        waiting = self.post(self.a, "transfer", **big)
        self.post(self.a, "transfer", **(order | {"amount": 1100, "key": uid()}))
        self.assertEqual(self.post(self.a, "transfer", **big), waiting)
        self.assertEqual(
            self.a.post("/api/transfer", json=big | {"note": "Иная цель"}).status_code,
            409,
        )

    def test_helper_revocation_applies_to_already_open_session(self):
        helper = self.add("helper")
        self.post(self.a, "guardian", helper="helper")
        self.post(helper, "helper/owner", action="accept")
        pid = self.post(
            self.a, "transfer", key=uid(), amount=10000, recipient="client"
        )["pending"]
        self.post(self.a, "guardian", helper="")
        self.assertEqual(helper.get("/api/guardian").json()["incoming"], [])
        self.assertEqual(
            helper.post("/api/guardian/" + pid, json={"decision": "allow"}).status_code,
            404,
        )

    def test_request_clarification_before_changing_a_role(self):
        obj = {"title": "Специалист", "source": "https://hh.ru/vacancy/12345"}
        item = self.post(self.a, "validation/roles", **obj)
        self.assertFalse(self.checkup(self.b)["roles"])
        url = "validation/roles/" + str(item["id"])
        self.assertEqual(
            self.b.post(
                "/api/" + url, json={"task": "Проверка анкет клиентов"}
            ).status_code,
            404,
        )
        self.assertEqual(
            self.a.post("/api/" + url, json={"task": " "}).status_code, 422
        )
        self.post(self.a, url, task="Проверка анкет клиентов")
        self.assertEqual(
            self.a.post("/api/" + url, json={"task": "Смена данных"}).status_code, 409
        )
        self.assertEqual(self.checkup()["roles"][0]["task"], "Проверка анкет клиентов")
        self.assertEqual(
            self.a.post(
                "/api/validation/roles", json=obj | {"source": "javascript:alert(1)"}
            ).status_code,
            422,
        )
        self.assertEqual(
            self.a.post(
                "/api/validation/roles/9223372036854775808",
                json={"task": "Проверка анкет клиентов"},
            ).status_code,
            422,
        )

    def test_one_decision_for_preview_and_submission(self):
        order = {"recipient": "client", "amount": guard.LARGE, "key": uid()}
        order["expected"] = self.post(self.a, "transfer/preview", **order)["expected"]
        with patch.object(guard, "pause", wraps=guard.pause) as decisions:
            self.assertIn("hold", self.post(self.a, "transfer", **order))
            self.assertEqual(decisions.call_count, 1)
        helper = self.add("helper")
        self.post(self.a, "guardian", helper="helper")
        self.post(helper, "helper/owner", action="accept")
        small = {"recipient": "client", "amount": 10, "key": uid()}
        small["expected"] = self.post(self.a, "transfer/preview", **small)["expected"]
        with patch.object(guard, "need_helper", side_effect=["helper", None]) as check:
            self.assertIn("pending", self.post(self.a, "transfer", **small))
            self.assertEqual(check.call_count, 1)

    def test_latest_by_creation_not_copy_time(self):
        import os

        now = s.now()
        with patch.object(s, "now", return_value=now - 300):
            old = recovery.snapshot("old.sqlite")
        with patch.object(s, "now", return_value=now - 80):
            recent = recovery.snapshot("recent.sqlite")
        os.utime(recent, (now - 80, now - 80))
        os.utime(old, (now, now))
        with patch.object(s, "now", return_value=now):
            self.assertEqual(recovery.status(s.HOME)["backup_age_seconds"], 80)
            with patch.object(recovery, "drill") as drill:
                recovery.latest(s.HOME)
                drill.assert_called_once_with(recent)

    def test_unanswered_and_unexpected_results_are_hidden(self):
        self.assertTrue(
            all(
                x["risk"] is None and x["hits"] == []
                for x in self.checkup()["examples"]
            )
        )
        with patch(
            "assistant.answer", return_value={"kind": "unknown", "data": "foreign"}
        ):
            self.assertFalse(
                any(x["passed"] for x in self.post(self.a, "validation/ai")["checks"])
            )
