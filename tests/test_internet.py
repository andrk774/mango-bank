"""Checks of the local provider simulator, with disposable profiles and a fixed UTC clock."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from unittest.mock import patch

from test_release import Lab

import internet
import recovery
import settlement
import store as s


class ProviderCases(Lab):
    def setUp(self):
        self.now = int(datetime(2026, 2, 10, tzinfo=UTC).timestamp())
        self.clock = self.enterContext(patch.object(s, "now", return_value=self.now))
        super().setUp()
        self.address = next(iter(internet.HOUSES))
        self.ref = self.connect()
        self.bill = {"bill": self.ref}
        self.draft = dict(**self.bill, expected=125000, revision=0)
        self.consent = dict(**self.bill, revision=0, version=0)

    def connect(self, plan="bay", client=None, address=None):
        return self.post(
            client or self.a,
            "internet/connect",
            address=address or self.address,
            revision=0,
            plan=plan,
        )["id"]

    def see(self, client=None, ref=None):
        return (
            (client or self.a)
            .get("/api/internet/invoice/" + (ref or self.ref))
            .raise_for_status()
            .json()
        )

    def plan(self, cap=125000, version=0):
        self.post(
            self.a,
            "internet/schedule",
            **dict(self.consent, version=version),
            due=self.now + 60,
            cap=cap,
        )

    def run_worker(self, seconds=60):
        self.clock.return_value = self.now + seconds
        settlement.tick()

    def test_house_match_costs_and_partial_data(self):
        def plans(addr):
            result = self.post(self.a, "internet/coverage", address=addr)
            return {t["plan"]: t for t in result["offers"]}

        self.assertEqual(self.ref, self.connect())
        for addr in ("Миасс", "Челябинская область", self.address + "а"):
            self.assertFalse(any(t["covered"] for t in plans(addr).values()))
            r = self.a.post(
                "/api/internet/connect",
                json={"address": addr, "plan": "bay", "revision": 0},
            )
            self.assertEqual(r.status_code, 409)
        p = plans(self.address)
        self.assertEqual(p["bay"]["year"], 825000)
        self.assertEqual(p["ray"]["year"], 1080000)
        self.assertEqual(p["ray"]["year_auto"], 918000)
        self.assertTrue(p["bay"]["covered"])
        self.assertNotIn("old", p)
        self.assertIsNone(p["sky"]["year"])
        for addr, plan in [(list(internet.HOUSES)[1], "sky"), (self.address, "old")]:
            self.assertEqual(
                self.a.post(
                    "/api/internet/connect",
                    json={"address": addr, "plan": plan, "revision": 0},
                ).status_code,
                409,
            )

    def test_cross_channel_pay_once_and_failover(self):
        with ThreadPoolExecutor(4) as pool:
            output = list(
                pool.map(
                    lambda ch: self.post(
                        self.a, "internet/pay", **self.draft, channel=ch
                    ),
                    ["qr", "bot", "site", "qr"],
                )
            )
        tx = output[0]["receipt"]["tx"]
        self.assertEqual({r["receipt"]["tx"] for r in output}, {tx})
        for _ in range(3):
            self.assertEqual(self.see()["receipt"]["tx"], tx)
        with s.db() as c:
            self.assertEqual(
                c.execute(
                    "SELECT count(*) FROM audit WHERE event='internet.paid'"
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                c.execute(
                    "SELECT sum(amount) FROM ledger WHERE tx=?", (tx,)
                ).fetchone()[0],
                -125000,
            )
        self.assertEqual(
            self.b.get("/api/internet/invoice/" + self.ref).status_code, 404
        )
        self.assertEqual(
            self.b.post("/api/internet/pay", json=self.draft).status_code, 403
        )
        self.assertEqual(self.b.get("/api/internet").json()["invoices"], [])

    def test_credit_outage_and_resumption(self):
        self.post(self.a, "internet/demo-line", **self.bill, online=False)
        receipt = self.post(self.a, "internet/pay", **self.draft)
        self.assertIsNone(receipt["credited"])
        self.assertFalse(receipt["can_pay"])
        self.run_worker()
        info = self.see()
        self.assertTrue(info["credited"])
        self.assertIsNone(info["restored"])
        self.assertGreater(info["next_check"], info["credited"])
        self.assertTrue(info["ticket"])
        self.run_worker(125)
        self.assertEqual(self.see()["ticket"], info["ticket"])
        restored = self.post(self.a, "internet/demo-line", **self.bill, online=True)
        self.assertTrue(restored["restored"])
        self.assertIsNone(restored["next_check"])
        with s.db() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM tickets").fetchone()[0], 1)

    def test_autopay_limited_to_remaining_at_execution(self):
        self.plan(40000)
        credit = dict(**self.bill, amount=90000, expected=125000)
        self.post(self.a, "internet/demo-credit", **credit)
        self.assertEqual(
            self.a.post("/api/internet/demo-credit", json=credit).status_code, 409
        )
        self.assertEqual(
            self.a.post("/api/internet/pay", json=self.draft).status_code, 409
        )
        self.run_worker()
        self.run_worker(90)
        self.assertEqual(self.see()["receipt"]["amount"], 35000)
        self.assertEqual(self.see()["auto"]["state"], "paid")
        self.assertTrue(self.see()["restored"])

    def test_autopay_skips_external_payment(self):
        self.plan()
        self.post(
            self.a, "internet/demo-credit", **self.bill, amount=125000, expected=125000
        )
        self.run_worker()
        info = self.see()
        self.assertEqual(info["auto"]["state"], "skipped")
        self.assertNotIn("receipt", info)
        self.assertEqual(info["due"], 0)

    def test_autopay_vs_manual_race(self):
        self.plan()
        self.clock.return_value = self.now + 60
        with ThreadPoolExecutor(2) as pool:
            task = pool.submit(settlement.tick)
            self.post(self.a, "internet/pay", **self.draft, version=1)
            task.result()
        with s.db() as c:
            self.assertEqual(
                c.execute("SELECT count(*) FROM net_receipts").fetchone()[0], 1
            )
            self.assertEqual(
                c.execute(
                    "SELECT sum(amount) FROM ledger WHERE name='owner'"
                ).fetchone()[0],
                9875000,
            )

    def test_limits_frozen_and_expiry(self):
        self.plan(124999)
        self.run_worker()
        self.assertEqual(self.see()["auto"]["state"], "limit")
        self.post(self.a, "card", frozen=True)
        self.assertEqual(
            self.a.post("/api/internet/pay", json=self.draft).status_code, 409
        )
        self.post(self.a, "card", frozen=False)
        self.post(
            self.a,
            "internet/schedule",
            **dict(self.consent, version=self.see()["version"]),
            due=self.now + 100,
            cap=125000,
        )
        self.run_worker(32 * 86400)
        self.assertEqual(self.see(self.session("owner"))["auto"]["state"], "cancelled")

    def test_expiry_during_dashboard_read_cannot_break_the_list_or_allow_payment(self):
        d = dict(**self.consent, payer="client", expires=self.now + 60, cap=125000)
        permission = self.post(self.a, "internet/delegate", **d)["permission"]
        render = internet.present

        def at_expiry(*args, **kwargs):
            self.clock.return_value = d["expires"]
            return render(*args, **kwargs)

        with patch.object(internet, "present", side_effect=at_expiry):
            result = self.b.get("/api/internet")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.b.get("/api/internet").json()["invoices"], [])
        self.assertEqual(
            self.b.post(
                "/api/internet/pay", json=dict(self.draft, permission=permission)
            ).status_code,
            403,
        )

    def test_revoke_invalidates_window_even_after_new_grant(self):
        d = dict(**self.consent, payer="client", expires=self.now + 60, cap=125000)
        grant = self.post(self.a, "internet/delegate", **d)["permission"]
        meta = self.see(self.b)
        self.assertTrue(meta["can_pay"])
        self.assertFalse(
            {"owner", "contract", "address", "ticket", "external", "grant"}
            & meta.keys()
        )
        self.post(self.a, "internet/revoke", **dict(self.consent, version=1))
        old = dict(**self.draft, permission=grant)
        self.assertEqual(self.b.post("/api/internet/pay", json=old).status_code, 403)
        self.assertEqual(self.a.post("/api/internet/delegate", json=d).status_code, 409)
        self.post(self.a, "internet/delegate", **dict(d, version=2))
        self.assertEqual(self.b.post("/api/internet/pay", json=old).status_code, 403)
        self.clock.return_value = self.now + 60
        self.assertEqual(
            self.b.get("/api/internet/invoice/" + self.ref).status_code, 404
        )
        self.assertEqual(self.b.post("/api/internet/pay", json=old).status_code, 403)

    def test_payer_pays_only_their_own_funds(self):
        d = dict(**self.consent, payer="client", expires=self.now + 60, cap=100000)
        g = self.post(self.a, "internet/delegate", **d)["permission"]
        self.assertEqual(
            self.b.post(
                "/api/internet/pay", json=dict(**self.draft, permission=g)
            ).status_code,
            403,
        )
        self.post(
            self.a, "internet/demo-credit", **self.bill, expected=125000, amount=25000
        )
        paid = self.post(
            self.b, "internet/pay", **dict(self.draft, expected=100000, permission=g)
        )
        self.assertEqual(self.see()["receipt"], paid["receipt"])
        self.assertNotIn("address", paid)
        with s.db() as c:
            self.assertEqual(
                c.execute(
                    "SELECT name FROM ledger WHERE tx=?", (paid["receipt"]["tx"],)
                ).fetchone()[0],
                "client",
            )

    def test_archived_and_reverified_does_not_replay_old_instructions(self):
        checker = self.add("checker", False, "ops")
        self.plan()
        self.post(
            self.a,
            "internet/delegate",
            **dict(self.consent, version=1),
            payer="client",
            expires=self.now + 90,
            cap=125000,
        )
        params = {"plan": "bay", "revision": 0, "verified": False}
        self.assertEqual(
            self.a.post("/api/internet/verify", json=params).status_code, 403
        )
        self.post(checker, "internet/verify", **params)
        self.assertFalse(self.see()["verified"])
        self.assertEqual(
            self.a.post("/api/internet/pay", json=self.draft).status_code, 409
        )
        self.post(checker, "internet/verify", **dict(params, verified=True, revision=1))
        self.run_worker()
        self.assertFalse(self.see()["grant"])
        self.assertEqual(self.see()["auto"]["state"], "cancelled")
        self.assertEqual(
            self.a.post("/api/internet/pay", json=self.draft).status_code, 409
        )
        self.post(
            self.a,
            "internet/pay",
            **dict(self.draft, revision=2, version=self.see()["version"]),
        )
        self.post(checker, "internet/verify", **dict(params, revision=2))
        self.assertTrue(self.see()["receipt"])
        self.assertFalse(self.see()["can_pay"])

    def test_freeze_invalidates_open_consent_forms(self):
        self.plan()
        self.post(self.a, "card", frozen=True)
        self.post(self.a, "card", frozen=False)
        data = dict(
            self.consent, version=1, payer="client", expires=self.now + 60, cap=125000
        )
        self.assertEqual(
            self.a.post("/api/internet/delegate", json=data).status_code, 409
        )
        data["version"] = self.see()["version"]
        self.post(self.b, "card", frozen=True)
        self.assertNotEqual(
            self.a.post("/api/internet/delegate", json=data).status_code, 200
        )
        self.assertIsNone(self.see()["grant"])

    def test_copy_keeps_history_and_not_authority(self):
        self.plan()
        self.post(
            self.a,
            "internet/delegate",
            **dict(self.consent, version=1),
            payer="client",
            expires=self.now + 90,
            cap=125000,
        )
        path = recovery.snapshot("test.sqlite")
        with sqlite3.connect(path) as c:
            self.assertEqual(
                c.execute("SELECT count(*) FROM net_grants").fetchone()[0], 0
            )
            self.assertEqual(
                c.execute("SELECT state FROM net_autopay").fetchone()[0], "cancelled"
            )
        self.assertTrue(self.see()["grant"])
        self.post(self.a, "card", frozen=True)
        self.assertIsNone(self.see()["grant"])
        self.assertEqual(self.see()["auto"]["state"], "cancelled")

    def test_subsequent_period_excludes_installation(self):
        self.post(self.a, "internet/pay", **self.draft)
        self.clock.return_value = self.now + 32 * 86400
        fresh = self.session("owner")
        next1 = self.post(fresh, "internet/renew", **self.bill)
        self.assertEqual(next1, self.post(fresh, "internet/renew", **self.bill))
        self.assertEqual(self.see(fresh, next1["id"])["amount"], 35000)
        self.assertNotEqual(next1["id"], self.ref)
        self.assertEqual(self.connect(client=fresh), next1["id"])
        self.assertFalse(self.see(fresh)["latest"])
        latest = self.see(fresh, next1["id"])
        self.assertEqual(latest["current_month"], "2026-03")
        self.assertEqual(latest["server_now"], self.now + 32 * 86400)
        self.assertTrue(latest["latest"])

    def test_autopay_keeps_the_original_offer_and_reconciles_discount(self):
        ref = self.connect("ray", address=list(internet.HOUSES)[1])
        bill = {"bill": ref}
        self.post(
            self.a,
            "internet/schedule",
            **bill,
            version=0,
            revision=0,
            due=self.now + 60,
            cap=63000,
        )
        with patch.dict(
            internet.TARIFFS, ray=internet.Tariff("Другой", 300, 205000, 0, 0)
        ):
            self.run_worker()
        invoice = self.see(ref=ref)
        self.assertEqual(invoice["amount"], 90000)
        self.assertEqual(invoice["discount"], 27000)
        self.assertEqual(invoice["receipt"]["amount"], 63000)
        self.assertEqual(invoice["due"], 0)
        with s.db(True) as c:
            recovery.integrity(c)
            c.execute(
                "UPDATE ledger SET amount=-1 WHERE tx=?", (invoice["receipt"]["tx"],)
            )
            with self.assertRaisesRegex(ValueError, "Чек интернета"):
                recovery.integrity(c)

    def test_partial_external_credit_covers_promotional_price(self):
        ref = self.connect("ray", address=list(internet.HOUSES)[1])
        self.post(
            self.a,
            "internet/schedule",
            bill=ref,
            version=0,
            revision=0,
            due=self.now + 60,
            cap=63000,
        )
        self.post(
            self.a, "internet/demo-credit", bill=ref, expected=90000, amount=65000
        )
        self.run_worker()
        invoice = self.see(ref=ref)
        self.assertNotIn("receipt", invoice)
        self.assertEqual(invoice["external"] + invoice["discount"], invoice["amount"])
        self.assertEqual(invoice["due"], 0)

    def test_expired_cases_do_not_stop_worker_or_remove_receipts(self):
        self.post(self.a, "internet/demo-line", **self.bill, online=False)
        receipt = self.post(self.a, "internet/pay", **self.draft)["receipt"]
        self.run_worker()
        ticket = self.see()["ticket"]
        self.post(self.a, "internet/demo-line", **self.bill, online=True)
        dispute = self.post(self.a, "safety/dispute", tx=receipt["tx"])["ticket"]
        other = self.connect("ray", address=list(internet.HOUSES)[1])
        with s.db(True) as c:
            cutoff = self.now + 120 - 90 * 86400
            c.execute(
                "INSERT INTO safety_calls(ticket,operator,reason,expires,closed) VALUES(?,'client','support',?,?)",
                (ticket, cutoff, cutoff),
            )
            c.execute(
                "UPDATE tickets SET closed=? WHERE id IN (?,?)",
                (cutoff, ticket, dispute),
            )
            recent = c.execute(
                "INSERT INTO tickets(client,topic,created,due,closed) VALUES('owner','payment',?,?,?)",
                (cutoff, cutoff, cutoff + 1),
            ).lastrowid
        self.post(
            self.a,
            "internet/schedule",
            bill=other,
            revision=0,
            version=0,
            due=self.now + 120,
            cap=63000,
        )
        self.run_worker(120)
        self.assertIsNone(self.see()["ticket"])
        self.assertEqual(self.see()["receipt"], receipt)
        self.assertEqual(self.see(ref=other)["auto"]["state"], "paid")
        with s.db() as c:
            self.assertEqual(
                [r[0] for r in c.execute("SELECT id FROM tickets")], [recent]
            )
            self.assertFalse(c.execute("PRAGMA foreign_key_check").fetchall())
            recovery.integrity(c)

    def test_restore_refuses_missing_receipt_before_or_after_credit(self):
        self.post(self.a, "internet/pay", **self.draft)
        for step in (0, 60):
            if step:
                self.run_worker()
            with s.db(True) as c:
                c.execute("SAVEPOINT missing")
                c.execute("DELETE FROM net_receipts")
                with self.assertRaisesRegex(ValueError, "Чек интернета"):
                    recovery.integrity(c)
                c.execute("ROLLBACK TO missing")

    def test_unfreeze_requires_new_owner_confirmation(self):
        self.post(self.a, "card", frozen=True)
        blocked = self.see()
        self.assertFalse(blocked["can_pay"])
        self.post(self.a, "card", frozen=False)
        self.assertEqual(
            self.a.post("/api/internet/pay", json=self.draft).status_code, 409
        )
        current = self.see()
        self.assertTrue(current["can_pay"])
        self.post(self.a, "internet/pay", **self.draft, version=current["version"])
        self.assertEqual(self.see()["due"], 0)

    def test_restore_rejects_orphan_debit_and_live_retry_is_blocked(self):
        self.post(self.a, "internet/pay", **self.draft)
        with s.db(True) as c:
            c.execute("DELETE FROM net_receipts")
            c.execute("UPDATE net_bills SET next_check=NULL")
            with self.assertRaisesRegex(ValueError, "Чек интернета"):
                recovery.integrity(c)
        self.assertEqual(
            self.a.post("/api/internet/pay", json=self.draft).status_code, 409
        )
        with s.db() as c:
            self.assertEqual(
                c.execute(
                    "SELECT count(*) FROM ledger WHERE category='Связь'"
                ).fetchone()[0],
                1,
            )

    def test_restore_rejects_stalled_reconciliation(self):
        self.post(self.a, "internet/pay", **self.draft)
        self.run_worker()
        with s.db(True) as c:
            c.execute("UPDATE net_bills SET restored=NULL")
            with self.assertRaisesRegex(ValueError, "Чек интернета"):
                recovery.integrity(c)

    def test_damaged_snapshot_cannot_restore_as_an_unpaid_bill(self):
        self.post(self.a, "internet/pay", **self.draft)
        backup = recovery.snapshot("damaged.sqlite")
        with sqlite3.connect(backup) as c:
            c.execute("DELETE FROM net_receipts")
            c.execute("UPDATE net_bills SET next_check=NULL")
        target = s.HOME / "restored"
        with self.assertRaisesRegex(ValueError, "Чек интернета"):
            recovery.restore(backup, target)
        self.assertFalse(target.exists())
        self.assertEqual(self.see()["due"], 0)

    def test_change_plan_and_returned_device(self):
        self.post(self.a, "internet/pay", **self.draft)

        def advance(month, ref, plan, returned, expected):
            self.clock.return_value = int(
                datetime(2026, month, 10, tzinfo=UTC).timestamp()
            )
            fresh = self.session("owner")
            prior = self.see(fresh, ref)
            proposed = next(
                t
                for t in prior["options"]
                if t["plan"] == plan and t["returned"] == returned
            )
            params = {
                "bill": ref,
                **{k: proposed[k] for k in ("plan", "period", "returned", "revision")},
            }
            path = "internet/renew-plan"
            self.assertEqual(self.b.post("/api/" + path, json=params).status_code, 401)
            self.assertEqual(
                fresh.post(
                    "/api/" + path, json={**params, "period": "2027-01"}
                ).status_code,
                409,
            )
            result = self.post(fresh, path, **params)
            self.assertEqual(self.post(fresh, path, **params), result)
            nxt = self.see(fresh, result["id"])
            self.assertEqual(nxt["amount"], expected)
            self.assertEqual(nxt["returned"], returned)
            self.assertEqual(prior["title"], self.see(fresh, ref)["title"])
            self.post(
                fresh, "internet/pay", bill=nxt["id"], expected=expected, revision=0
            )
            return nxt["id"]

        ref = self.ref
        for month, plan, returned, amount in [
            (3, "bay", False, 35000),
            (4, "bay", False, 35000),
            (5, "ray", False, 90000),
            (6, "ray", True, 82000),
            (7, "ray", True, 82000),
            (8, "bay", False, 70000),
        ]:
            ref = advance(month, ref, plan, returned, amount)
