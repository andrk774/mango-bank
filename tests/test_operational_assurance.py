"""Operational evidence stays local, scoped and separate from payment creation."""

import asyncio
import json
import os
import sqlite3
import unittest
from unittest.mock import patch

from test_release import Lab

import controls
import operational_assurance as oa
import payments
import settlement
import store as s
from scripts import sandbox_probe


class GracefulShutdown(unittest.IsolatedAsyncioTestCase):
    async def test_cancellation_waits_for_the_claimed_tick(self):
        claimed = asyncio.Event()
        release = asyncio.Event()
        finished = asyncio.Event()

        async def in_progress(_):
            claimed.set()
            await release.wait()
            finished.set()

        with patch.object(asyncio, "to_thread", side_effect=in_progress):
            task = asyncio.create_task(settlement.worker())
            await claimed.wait()
            task.cancel()
            await asyncio.sleep(0)
            self.assertFalse(task.done())
            release.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertTrue(finished.is_set())


class Assurance(Lab):
    def test_contention_defers_sample_until_tick_exactly_once(self):
        with s.db(True):
            response = self.a.get("/health")
            self.assertEqual(response.status_code, 200)
            rid = response.headers["X-Request-ID"]
        settlement.tick()
        settlement.tick()
        with s.db() as c:
            self.assertEqual(
                c.execute(
                    "SELECT count(*) FROM http_samples WHERE request_id=?", (rid,)
                ).fetchone()[0],
                1,
            )

    def test_bounded_queue_marks_loss_and_does_not_replay_the_request(self):
        with patch.object(oa, "MAX_PENDING_HTTP", 1), s.db(True) as c:
            first = self.a.get("/health").headers["X-Request-ID"]
            with self.assertLogs("operational_assurance", level="WARNING"):
                self.assertEqual(self.a.get("/health").status_code, 200)
            report = oa.slo_report(c)
            self.assertTrue(report["collection_gap_observed"])
            self.assertFalse(report["sufficient_observation"])
            self.assertEqual(report["pending_http_samples"], 1)
        oa.flush_http()
        with s.db() as c:
            self.assertEqual(oa.slo_report(c)["pending_http_samples"], 0)
            self.assertEqual(
                c.execute(
                    "SELECT count(*) FROM http_samples WHERE request_id=?", (first,)
                ).fetchone()[0],
                1,
            )

    def test_worker_alert_uses_configured_target(self):
        with (
            patch.dict(
                os.environ, {"BANK_SLO_TARGETS_JSON": '{"worker_age_seconds":30}'}
            ),
            s.db(True) as c,
        ):
            c.execute("INSERT OR REPLACE INTO heartbeat VALUES(1,?)", (s.now() - 60,))
            self.assertTrue(oa.monitor_worker(c))

    def test_quality_detects_nonreciprocal_transfer_even_if_sum_balances(self):
        result = self.a.post(
            "/api/transfer",
            json={
                "recipient": "client",
                "amount": 1,
                "key": "89a0686c-2c78-4e74-aa43-a8adb748557a",
            },
        ).json()
        with s.db(True) as c:
            c.execute(
                "UPDATE ledger SET counterparty=name WHERE tx=? AND name='owner'",
                (result["tx"],),
            )
            report = oa.quality_report(c, "owner")
            self.assertIn(
                "unpaired_transfer",
                [issue["reason"] for issue in report["ledger"]["issues"]],
            )

    def test_journal_source_navigation_is_read_only_and_owner_scoped(self):
        with s.db(True) as c:
            own = c.execute(
                "INSERT INTO entries(name,day,amount,title,category) VALUES('owner',date('now'),-1,'Owned source','Fixture')"
            ).lastrowid
            foreign = c.execute(
                "INSERT INTO entries(name,day,amount,title,category) VALUES('client',date('now'),-1,'Foreign source','Fixture')"
            ).lastrowid
        response = self.a.post(
            "/api/find", json={"source": "entries", "exact": str(own), "literal": True}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["items"][0]["title"], "Owned source")
        self.assertEqual(
            self.a.post(
                "/api/find",
                json={"source": "entries", "exact": str(foreign), "literal": True},
            ).json()["items"],
            [],
        )

    def test_observation_failure_preserves_business_result(self):
        with (
            patch.object(
                oa,
                "record_http",
                side_effect=sqlite3.OperationalError("sensitive database payload"),
            ),
            self.assertLogs("operational_assurance", level="WARNING") as captured,
        ):
            result = self.a.post(
                "/api/entries",
                json={
                    "day": "2026-12-29",
                    "amount": -1,
                    "title": "private",
                    "category": "Fixture",
                },
            )
        self.assertEqual(result.status_code, 200)
        self.assertNotIn("sensitive", " ".join(captured.output))
        with s.db() as c:
            self.assertEqual(
                c.execute("SELECT count(*) FROM entries WHERE name='owner'").fetchone()[
                    0
                ],
                1,
            )

    def test_sandbox_probe_is_opt_in_and_refuses_live_before_any_call(self):
        manifest = {
            "contract_version": "local-adapter-v1",
            "cases": [
                {
                    "provider": "yookassa",
                    "owner": "owner",
                    "order_id": "test",
                    "remote": "test",
                    "amount": 4100,
                    "expected_status": "paid",
                }
            ],
        }
        with patch.object(payments, "reconcile") as network:
            with self.assertRaises(ValueError):
                sandbox_probe.probe(manifest)
            with (
                patch.dict(os.environ, {"PAYMENT_MODE": "live"}),
                self.assertRaises(ValueError),
            ):
                sandbox_probe.probe(manifest, allow=True)
            invalid = {
                **manifest,
                "cases": [
                    manifest["cases"][0],
                    {**manifest["cases"][0], "remote": "invalid/remote"},
                ],
            }
            with self.assertRaises(ValueError):
                sandbox_probe.probe(invalid, allow=True)
            network.assert_not_called()
        with patch.object(payments, "reconcile", return_value="paid"):
            result = sandbox_probe.probe(manifest, allow=True)
        self.assertTrue(result["passed"])
        self.assertNotIn("test_fake", json.dumps(result))
        self.assertNotIn("order_id", json.dumps(result))

    def test_server_request_id_links_creation_worker_and_result_without_payload(self):
        with patch.object(
            payments, "checkout", return_value=("remote-1", "https://yoomoney.ru/test")
        ):
            response = self.a.post(
                "/api/bills",
                headers={"X-Request-ID": "secret-client-content"},
                json={
                    "title": "private customer title",
                    "amount": 4100,
                    "gateway": "yookassa",
                    "mode": "test",
                    "key": "82ba9f42-f041-4b41-b596-817371a6d070",
                },
            )
        self.assertEqual(response.status_code, 200)
        bid = response.json()["id"]
        request_id = response.headers["X-Request-ID"]
        self.assertRegex(request_id, r"^[0-9a-f]{32}$")
        with s.db(True) as c:
            c.execute("UPDATE checks SET due=? WHERE bill=?", (s.now(), bid))
        with patch.object(payments, "reconcile", return_value="paid"):
            settlement.verify(bid)
        with s.db() as c:
            traced = c.execute(
                """SELECT a.event,x.correlation_id FROM audit a
                JOIN audit_context x ON x.audit_id=a.id WHERE a.ref=?""",
                (bid,),
            ).fetchall()
            self.assertTrue(
                {"bill.created", "check.start", "status.paid"} <= {r[0] for r in traced}
            )
            self.assertEqual({r[1] for r in traced}, {request_id})
            payload = json.dumps(
                [dict(r) for r in c.execute("SELECT * FROM http_samples")]
            )
            self.assertNotIn("private customer", payload)
            self.assertNotIn("secret-client-content", payload)
            self.assertNotIn(bid, payload)

    def test_slo_percentiles_window_and_single_worker_alert_recovery(self):
        with s.db(True) as c:
            c.execute("DELETE FROM http_samples")
            for i in range(100):
                oa.record_http(
                    c,
                    "/api/example/{id}",
                    "GET",
                    500 if i == 99 else 200,
                    i + 1,
                    s.now(),
                    f"{i:032x}",
                )
            oa.record_http(c, "/old", "GET", 500, 9999, s.now() - 86401, "f" * 32)
            report = oa.slo_report(c)
            self.assertEqual(
                (
                    report["requests"],
                    report["server_errors"],
                    report["p95_ms"],
                    report["p99_ms"],
                ),
                (100, 1, 95, 99),
            )
            self.assertFalse(report["sufficient_observation"])
            oa.monitor_worker(c)
            oa.monitor_worker(c)
            self.assertEqual(
                c.execute(
                    "SELECT count(*) FROM alerts WHERE kind='worker_stale' AND closed IS NULL"
                ).fetchone()[0],
                1,
            )
            c.execute("INSERT OR REPLACE INTO heartbeat VALUES(1,?)", (s.now(),))
            oa.monitor_worker(c)
            self.assertEqual(
                c.execute(
                    "SELECT count(*) FROM alerts WHERE kind='worker_stale' AND closed IS NULL"
                ).fetchone()[0],
                0,
            )

    def test_exhaustion_resume_requires_scope_and_only_schedules_status_read(self):
        bid = self.bill(True)
        with s.db(True) as c:
            c.execute(
                "UPDATE checks SET tries=?,due=NULL,checked=?,failures=1 WHERE bill=?",
                (len(settlement.RETRIES) + 1, s.now(), bid),
            )
        path = f"/api/bills/{bid}/resume-check"
        self.assertEqual(self.b.post(path, json={}).status_code, 403)
        with (
            patch.object(payments, "checkout") as checkout,
            patch.object(payments, "reconcile") as reconcile,
        ):
            self.assertEqual(self.a.post(path, json={}).status_code, 200)
            checkout.assert_not_called()
            reconcile.assert_not_called()
        self.assertEqual(self.a.post(path, json={}).status_code, 409)
        with s.db() as c:
            self.assertEqual(
                c.execute("SELECT count(*) FROM bills WHERE id=?", (bid,)).fetchone()[
                    0
                ],
                1,
            )
            self.assertEqual(
                c.execute("SELECT tries FROM checks WHERE bill=?", (bid,)).fetchone()[
                    0
                ],
                0,
            )
            self.assertEqual(
                c.execute(
                    "SELECT count(*) FROM audit WHERE ref=? AND event='check.resumed'",
                    (bid,),
                ).fetchone()[0],
                1,
            )

    def test_active_lease_cannot_be_resumed_and_incident_link_is_authorized(self):
        bid = self.bill(True)
        with s.db(True) as c:
            controls.change(c, "owner", "ops")
            incident = c.execute(
                "INSERT INTO incidents(area,owner,backup,due,scenario) VALUES('payment','owner','client',?,'timeout')",
                (s.now() + 300,),
            ).lastrowid
            c.execute(
                "UPDATE checks SET tries=?,due=NULL,lease='claimed',until_at=? WHERE bill=?",
                (len(settlement.RETRIES) + 1, s.now() + 30, bid),
            )
        self.a = self.session("owner")
        path = f"/api/bills/{bid}/resume-check"
        self.assertEqual(
            self.a.post(path, json={"incident": incident}).status_code, 409
        )
        with s.db(True) as c:
            c.execute("UPDATE checks SET until_at=0 WHERE bill=?", (bid,))
        self.assertEqual(
            self.a.post(path, json={"incident": incident}).status_code, 200
        )
        with s.db() as c:
            self.assertEqual(
                c.execute(
                    "SELECT incident FROM check_incidents WHERE bill=?", (bid,)
                ).fetchone()[0],
                incident,
            )

    def test_data_quality_has_scoped_sources_separate_totals_and_stale_revision_guard(
        self,
    ):
        with s.db(True) as c:
            c.execute(
                "INSERT INTO entries(name,day,amount,title,category,batch) VALUES('owner',date('now'),-123,'private title','Food','absent')"
            )
            c.execute(
                "INSERT INTO entries(name,day,amount,title,category) VALUES('client',date('now'),-987,'foreign title','Food')"
            )
        response = self.a.get("/api/data-quality")
        self.assertEqual(response.status_code, 200)
        report = response.json()
        self.assertEqual(report["journal"]["total"], -123)
        self.assertEqual(report["ledger"]["total"], 10000000)
        self.assertNotIn("total", report)
        self.assertNotIn("foreign title", response.text)
        self.assertNotIn("private title", response.text)
        self.assertIn(
            "missing_import_batch", [r["reason"] for r in report["journal"]["issues"]]
        )
        before = report["revision"]
        with s.db(True) as c:
            c.execute("UPDATE entries SET amount=-124 WHERE name='owner'")
        self.assertEqual(
            self.a.get("/api/data-quality", params={"revision": before}).status_code,
            409,
        )
        self.assertEqual(self.b.get("/api/operations/slo").status_code, 403)

    def test_retained_trace_and_http_storage_is_bounded(self):
        with s.db(True) as c:
            for i in range(oa.MAX_HTTP_SAMPLES + 2):
                oa.record_http(c, "/health", "GET", 200, 1, s.now(), f"{i:032x}")
            self.assertEqual(
                c.execute("SELECT count(*) FROM http_samples").fetchone()[0],
                oa.MAX_HTTP_SAMPLES,
            )
            self.assertTrue(oa.slo_report(c)["window_truncated"])

    def test_multiple_shops_without_selection_rejects_instead_of_leaking(self):
        self.add("other_shop", True)
        staff = self.add("observer", False, "read/owner", "read/other_shop")
        response = staff.get("/api/data-quality")
        self.assertEqual(response.status_code, 409)
