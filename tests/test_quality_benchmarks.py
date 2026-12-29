"""Release-quality reports must expose misses and never touch customer data."""

import unittest
from unittest.mock import patch

from test_release import Lab


class BenchmarkMath(unittest.TestCase):
    def test_holdout_is_disjoint_reproducible_and_reports_missing_pressure(self):
        import quality_benchmarks as q

        train = {x[0] for x in q.ANTIFRAUD_TRAIN}
        holdout = {x[0] for x in q.ANTIFRAUD_HOLDOUT}
        self.assertFalse(train & holdout)
        report = q.antifraud_report()
        self.assertEqual(report, q.antifraud_report())
        self.assertEqual(report["scope"], "synthetic_holdout_not_production")
        self.assertEqual(report["score"]["n"], len(holdout))
        self.assertGreater(report["unreported"]["fn"], 0)
        self.assertGreater(report["score"]["fp"], 0)
        self.assertTrue(all(len(report[k]) == 64 for k in ("data_sha", "rules_sha")))
        self.assertTrue(any(s["insufficient"] for s in report["segments"].values()))
        changed = q.antifraud_report(threshold=12_000_000)
        self.assertTrue(changed["changed_cases"])
        self.assertIn("recall", changed["delta"])
        self.assertEqual(q.scores([])["precision"], None)

    def test_forecast_runs_multiple_origins_and_excludes_future(self):
        import quality_benchmarks as q

        report = q.forecast_report()
        self.assertEqual(report, q.forecast_report())
        self.assertGreaterEqual(len({x["cutoff"][:7] for x in report["cases"]}), 3)
        self.assertIn("missing_month", report["segments"])
        self.assertGreater(report["segments"]["empty"]["insufficient"], 0)
        self.assertIn("pace_mae", report["segments"]["seasonal"])
        self.assertEqual(report["paired_baselines"]["pace"]["n"], 13)
        original = q.forecast_entries
        with patch.object(
            q,
            "forecast_entries",
            side_effect=lambda spec: original(spec) + [("2035-01-01", -(10**9))],
        ):
            self.assertEqual(report, q.forecast_report())
        with patch.object(
            q,
            "forecast_entries",
            side_effect=lambda spec: original(spec) + [("2026-09-28", -(10**9))],
        ):
            later_actual = q.forecast_report()
            self.assertEqual(
                [x["predictions"] for x in report["cases"]],
                [x["predictions"] for x in later_actual["cases"]],
            )

    def test_retrieval_keeps_source_and_numeric_checks_separate(self):
        import quality_benchmarks as q

        report = q.assistant_report()
        self.assertTrue(report["numeric"]["all_passed"])
        self.assertGreater(report["retrieval"]["n"], 3)
        self.assertIn("recall_at_2", report["retrieval"])
        self.assertIn("correct_refusal_rate", report["refusals"])
        self.assertTrue(all(x["sources_valid"] for x in report["retrieval"]["cases"]))
        with patch(
            "assistant.answer",
            return_value={"kind": "summary", "spent": 0, "items": [{"id": 999}]},
        ):
            self.assertFalse(q.assistant_report()["numeric"]["all_passed"])

    def test_missing_and_stale_source_cannot_count_as_valid(self):
        import handbook
        import quality_benchmarks as q

        with patch.object(
            handbook.index,
            "query",
            return_value={
                "kind": "help",
                "items": [{"id": "csv", "text": "stale", "version": "old"}],
            },
        ):
            self.assertTrue(
                all(
                    not x["sources_valid"]
                    for x in q.assistant_report()["retrieval"]["cases"]
                )
            )

    def test_experiment_excludes_unconsented_and_does_not_claim_effect(self):
        import quality_benchmarks as q

        events = [
            {"subject": "a", "variant": "A", "consent": False, "completed": True},
            {"subject": "b", "variant": "B", "consent": True, "completed": True},
        ]
        result = q.experiment_report(events)
        self.assertEqual(result["arms"]["A"]["n"], 0)
        self.assertEqual(result["arms"]["B"]["n"], 1)
        self.assertIsNone(result["effect"])
        self.assertEqual(result["status"], "insufficient")

    def test_support_guidance_is_status_bound_and_versioned(self):
        import quality_benchmarks as q

        paid = q.support_guidance("payment", "paid")
        unknown = q.support_guidance("payment", "unknown")
        self.assertNotEqual(paid["text"], unknown["text"])
        self.assertEqual(paid["source"], "support.py:draft")
        self.assertEqual(len(paid["version"]), 64)
        self.assertFalse(q.support_guidance("unrecognized", None)["available"])
        self.assertTrue(q.support_guidance("general", None)["available"])


class BenchmarkAPI(Lab):
    def test_support_metadata_is_current_status_bound_and_agent_only(self):
        import store

        agent = self.add("agent", False, "agent/payment")
        bill = self.bill()
        tid = self.post(
            self.a, "support", topic="general", body="Check this payment", bill=bill
        )["id"]
        url = f"support/{tid}"
        self.post(agent, url + "/route", topic="payment", agent="agent", revision=0)
        for status in ("pending", "unknown", "paid"):
            with store.db(True) as c:
                c.execute("UPDATE bills SET status=? WHERE id=?", (status, bill))
            result = agent.get("/api/" + url).json()
            self.assertEqual(result["draft"], result["draft_source"]["text"])
            self.assertEqual(result["draft_source"]["status"], status)
            self.assertEqual("подтвердил оплату" in result["draft"], status == "paid")
        self.assertIsNone(self.a.get("/api/" + url).json()["draft_source"])
        self.assertEqual(self.b.get("/api/" + url).status_code, 404)

    def test_failed_run_is_recorded_without_promoting_a_result(self):
        import store

        with (
            patch(
                "quality_benchmarks.run", side_effect=RuntimeError("fixture failure")
            ),
            self.assertRaises(RuntimeError),
        ):
            self.post(self.a, "validation/quality/runs", kind="antifraud")
        with store.db() as c:
            row = c.execute(
                "SELECT status,report FROM practice_quality_runs"
            ).fetchone()
            self.assertEqual(row["status"], "failed")
            self.assertIsNone(row["report"])

    def test_runs_are_owned_persisted_and_review_requires_reason(self):
        first = self.post(self.a, "validation/quality/runs", kind="antifraud")
        second = self.post(
            self.a, "validation/quality/runs", kind="antifraud", baseline_id=first["id"]
        )
        self.assertEqual(second["comparison"]["regressions"], [])
        self.assertGreaterEqual(second["latency_ms"], 0)
        self.assertEqual(
            self.b.get(f"/api/validation/quality/runs/{first['id']}").status_code, 404
        )
        url = f"validation/quality/runs/{first['id']}/review"
        self.assertEqual(
            self.a.post(
                "/api/" + url, json={"decision": "accept", "reason": ""}
            ).status_code,
            422,
        )
        self.post(self.a, url, decision="accept", reason="Synthetic limits reviewed")
        detail = self.a.get(f"/api/validation/quality/runs/{first['id']}").json()
        self.assertEqual(detail["review"]["actor"], "owner")
        self.assertEqual(detail["review"]["scope"], "own_practice_run")
        self.assertEqual(
            self.b.post(
                "/api/" + url,
                json={"decision": "accept", "reason": "Reviewed independently"},
            ).status_code,
            404,
        )

    def test_threshold_experiment_requires_prior_expectation(self):
        body = {"kind": "antifraud", "threshold": 12_000_000}
        self.assertEqual(
            self.a.post("/api/validation/quality/runs", json=body).status_code, 422
        )
        run = self.post(
            self.a,
            "validation/quality/runs",
            **body,
            expected_effect="Fewer pauses on minute series",
            legitimate_impact="Some legitimate series finish without pause",
        )
        self.assertTrue(run["report"]["changed_cases"])
