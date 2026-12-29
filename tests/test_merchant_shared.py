"""Bank-only compatibility and resilience checks on disposable SQLite installations."""

import os
import socket
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from unittest.mock import patch

from test_release import Lab, uid

import controls as ctl
import merchant_schema
import payments
import recovery
import services
import settlement
import store as s


class ConcurrentMigration(Lab):
    def test_second_start_reads_version_under_lock(self):
        path = s.HOME / "bank.db"
        waiting = threading.Event()

        def migrate():
            with closing(sqlite3.connect(path, timeout=5)) as other:
                other.set_trace_callback(
                    lambda sql: waiting.set() if "BEGIN IMMEDIATE" in sql else None
                )
                ctl.migrate(other)
                return other.execute("PRAGMA user_version").fetchone()[0]

        with ThreadPoolExecutor(1) as pool, closing(sqlite3.connect(path)) as first:
            first.execute("PRAGMA user_version=5")
            first.execute("BEGIN IMMEDIATE")
            first.execute("PRAGMA user_version=6")
            first.execute(
                """INSERT INTO permissions(id,owner,helper,state)
                             VALUES('fresh','owner','client','pending')"""
            )
            second = pool.submit(migrate)
            self.assertTrue(waiting.wait(3))
            self.assertFalse(second.done())
            first.commit()
            self.assertEqual(second.result(timeout=6), ctl.VERSION)
            self.assertEqual(
                first.execute(
                    "SELECT state FROM permissions WHERE id='fresh'"
                ).fetchone()[0],
                "pending",
            )

    def test_future_database_untouched_and_failure_rolls_back(self):
        path = s.HOME / "candidate.db"
        with closing(sqlite3.connect(path)) as c:
            c.execute(f"PRAGMA user_version={ctl.VERSION + 1}")
            prior = path.read_bytes()
            sql = []
            c.set_trace_callback(sql.append)
            with self.assertRaisesRegex(ValueError, "новее"):
                ctl.migrate(c)
            self.assertFalse(c.in_transaction)
            self.assertFalse(any("CREATE" in x for x in sql))
            self.assertEqual(prior, path.read_bytes())
            c.execute("PRAGMA user_version=1")
            with (
                patch.object(
                    merchant_schema,
                    "SCHEMA",
                    "CREATE TABLE sentinel(value TEXT DEFAULT 'a;b'); INVALID;",
                ),
                self.assertRaises(sqlite3.OperationalError),
            ):
                ctl.migrate(c)
            self.assertFalse(c.in_transaction)
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertFalse(c.execute("SELECT 1 FROM sqlite_master").fetchall())

    def test_setup_keeps_future_database_and_current_grants(self):
        path = s.HOME / "future"
        path.mkdir()
        file = path / "bank.db"
        with closing(sqlite3.connect(file)) as c:
            c.execute(f"PRAGMA user_version={ctl.VERSION + 1}")
        initial = file.read_bytes()
        with patch.object(s, "HOME", path), self.assertRaisesRegex(ValueError, "новее"):
            s.setup()
        self.assertEqual(initial, file.read_bytes())
        self.assertEqual([file], list(path.iterdir()))
        with s.db(True) as c:
            c.execute(
                "INSERT INTO permissions(id,owner,helper,state) VALUES('fresh','owner','client','pending')"
            )
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda _: s.setup(), range(8)))
        with s.db() as c:
            self.assertEqual(c.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(
                c.execute("SELECT state FROM permissions WHERE id='fresh'").fetchone()[
                    0
                ],
                "pending",
            )
            self.assertFalse(c.execute("PRAGMA foreign_key_check").fetchone())


class MerchantAssurances(Lab):
    def setUp(self):
        super().setUp()
        self.network = self.enterContext(
            patch.object(
                payments, "call", side_effect=AssertionError("No external gateways")
            )
        )

    def test_temporary_reviewer_and_stale_preview(self):
        self.post(self.a, "shop/grants", name="client", role="read", grant=True)
        self.post(self.a, "shop/grants", name="client", role="check", grant=True)
        expires = s.now() + 30
        self.post(self.a, "shop/limits", name="client", expires=expires)
        staff = self.session("client")
        self.assertEqual(staff.get("/api/state").json()["rights"], ["check", "read"])
        self.assertEqual(staff.get("/api/fulfillment").status_code, 403)
        args = {"name": "client", "profile": "cashier"}
        diff = self.post(self.a, "shop/profile", **args)
        self.assertEqual(diff["add"], ["fulfill", "issue"])
        self.assertEqual(diff["remove"], ["check"])
        with patch.object(s, "now", return_value=expires):
            self.assertEqual(staff.get("/api/state").json()["rights"], [])
            self.assertEqual(staff.get("/api/business").status_code, 403)
        self.post(self.a, "shop/grants", name="client", role="export", grant=True)
        self.assertEqual(
            self.a.post(
                "/api/shop/profile", json={**args, "confirm": diff["confirm"]}
            ).status_code,
            409,
        )

    def test_replay_during_provider_delay_and_after_interruption(self):
        request = {
            "key": uid(),
            "order": "order-test-93",
            "amount": 1500,
            "title": "Заказ",
            "mode": "test",
            "gateway": "yookassa",
        }
        started = threading.Event()
        finish = threading.Event()

        def interrupted(*args):
            started.set()
            if not finish.wait(timeout=5):
                raise AssertionError("request did not resume")
            raise TimeoutError()

        other = self.session("owner")
        with (
            patch.object(payments, "checkout", side_effect=interrupted) as checkout,
            ThreadPoolExecutor(1) as pool,
        ):
            first = pool.submit(lambda: self.a.post("/api/bills", json=request))
            self.assertTrue(started.wait(3))
            try:
                observed = self.post(other, "bills", **dict(request, key=uid()))
                self.assertEqual(observed["status"], "unknown")
            finally:
                finish.set()
            self.assertEqual(first.result(timeout=6).status_code, 502)
            s.setup()
            self.assertEqual(self.post(other, "bills", **request), observed)
            self.assertEqual(checkout.call_count, 1)
            with s.db() as c:
                self.assertEqual(
                    c.execute("SELECT count(*) FROM bills").fetchone()[0], 1
                )
        with patch.object(s, "now", return_value=s.now() + 72 * 3600):
            self.assertEqual(
                other.post(
                    "/api/bills", json=dict(request, order="new", key=uid())
                ).status_code,
                401,
            )
        with s.db() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM bills").fetchone()[0], 1)

    def test_restore_quarantine_and_rollback(self):
        bid = self.bill(True)
        with s.db(True) as c:
            c.execute("UPDATE checks SET due=? WHERE bill=?", (s.now(), bid))
            c.execute(
                "INSERT INTO inbox(bill,kind,ref,received) VALUES(?,?,?,?)",
                (bid, "refund.succeeded", "notification", s.now()),
            )
        snapshot = recovery.snapshot("shop-copy.sqlite")
        original = snapshot.read_bytes()
        target = s.HOME / "recovered"
        with (
            patch.object(
                merchant_schema, "SCHEMA", "CREATE TABLE sentinel(a); INVALID;"
            ),
            self.assertRaises(sqlite3.OperationalError),
        ):
            recovery.restore(snapshot, target)
        self.assertFalse(target.exists())
        self.assertEqual(snapshot.read_bytes(), original)
        self.assertEqual(self.a.get("/api/bills/" + bid).json()["status"], "pending")
        recovery.restore(snapshot, target)
        with patch.object(s, "HOME", target):
            self.assertTrue((target / "OFFLINE").is_file())
            with s.db() as c:
                self.assertFalse(c.execute("SELECT 1 FROM inbox").fetchone())
                self.assertFalse(c.execute("SELECT 1 FROM receipts").fetchone())
                self.assertFalse(c.execute("SELECT 1 FROM sessions").fetchone())
            with patch.object(
                payments, "reconcile", side_effect=AssertionError("No replay")
            ) as read:
                settlement.tick()
                read.assert_not_called()
                self.network.assert_not_called()
        self.assertEqual(snapshot.read_bytes(), original)

    def test_offline_sale_uses_no_network(self):
        with (
            patch.dict(os.environ, PAYMENT_MODE="offline"),
            # Start the persistent ASGI portal before denying socket connects.
            # Windows creates an internal loopback socketpair for its event loop.
            self.a,
            patch.object(
                socket.socket, "connect", side_effect=AssertionError("No network")
            ) as connect,
            patch.object(
                socket, "getaddrinfo", side_effect=AssertionError("No DNS")
            ) as resolve,
        ):
            bid = self.post(
                self.a,
                "bills",
                key=uid(),
                title="Демо",
                amount=100,
                mode="demo",
                gateway="demo",
            )["id"]
            self.post(self.a, "bills/" + bid + "/simulate", result="paid")
            self.post(self.a, "bills/" + bid + "/fulfill")
            self.desk(self.a)
            settlement.tick()
            connect.assert_not_called()
            resolve.assert_not_called()
            self.network.assert_not_called()

    def test_audit_without_customer_content_or_diagnostic_dependency(self):
        markers = [
            "CONTROL-ORDER",
            "CONTROL-TITLE",
            "CONTROL-SKU",
            "CONTROL-LINK",
            "CONTROL-REMOTE",
        ]
        self.post(self.a, "shop/grants", name="client", role="read", grant=True)
        with patch.object(
            payments,
            "checkout",
            return_value=(markers[4], "https://yoomoney.ru/" + markers[3]),
        ):
            b = self.post(
                self.a,
                "bills",
                order=markers[0],
                title=markers[1],
                amount=100,
                key=uid(),
                cart={
                    "lines": [
                        {
                            "sku": markers[2],
                            "title": markers[1],
                            "price": 100,
                            "quantity": 1,
                        }
                    ],
                    "discount": 0,
                    "delivery": 0,
                },
                mode="test",
                gateway="yookassa",
            )
        path = "bills/" + b["id"]
        self.post(self.a, path + "/open")
        with patch.object(payments, "reconcile", return_value="paid"):
            self.post(self.a, path + "/check")
        with s.db(True) as c:
            self.assertTrue(c.execute("SELECT 1 FROM gateway_metrics").fetchone())
            c.execute("UPDATE gateway_metrics SET hour=0")
            services.maintenance(c)
            self.assertFalse(c.execute("SELECT 1 FROM gateway_metrics").fetchone())
            records = list(c.execute("SELECT * FROM audit"))
            self.assertIn("grant.read", [r["event"] for r in records])
            self.assertIn("link.open", [r["event"] for r in records])
            for r in records:
                self.assertFalse(
                    any(marker in str(tuple(r)) for marker in markers),
                    "Чувствительный маркер в событии " + r["event"],
                )

    def test_previous_invoice_contract(self):
        # Old clients issue a test bill without an order field or a suffix.
        bid = self.bill(True)
        path = "bills/" + bid
        self.assertIsNone(self.a.get("/api/" + path).json()["url"])
        self.assertIn("url", self.post(self.a, path + "/open"))
        with patch.object(payments, "reconcile", return_value="paid"):
            self.assertEqual(self.post(self.a, path + "/check")["status"], "paid")
        self.assertEqual(
            self.a.post("/api/" + path + "/fulfill", json={}).status_code, 409
        )
        self.assertEqual(
            self.post(self.a, path + "/fulfill", suffix=bid[-4:]), {"number": 1}
        )
