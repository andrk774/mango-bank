"""Synthetic demo users, local worker and a controlled UTC clock."""

import datetime as dt
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from test_release import Lab, uid

import recovery
import settlement
import store as s

PATH = "/api/transfer-schedules"
DAY = 86400


def noon(day):
    return int(dt.datetime.fromisoformat(day + "T12:00:00+00:00").timestamp())


class Schedules(Lab):
    def setUp(self):
        self.first = noon("2028-01-31")
        self.clock = self.enterContext(
            patch.object(s, "now", return_value=self.first - 30)
        )
        super().setUp()
        self.enterContext(patch.dict(os.environ, PAYMENT_MODE="offline"))
        self.tx = self.send(4000, note="Разовый комментарий")
        self.plan = {
            "tx": self.tx,
            "key": uid(),
            "period": "daily",
            "next_at": self.first,
        }

    def send(self, amount, **extra):
        return self.post(
            self.a, "transfer", key=uid(), recipient="client", amount=amount, **extra
        )["tx"]

    def create(self, **changes):
        r = self.a.post(PATH, json=dict(self.plan, **changes))
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def items(self, api):
        r = api.get(PATH)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["now"], s.now())
        return r.json()["items"]

    def tick(self, at):
        self.clock.return_value = at
        settlement.tick()

    def pref(self, api, **changes):
        self.post(
            api,
            "transfer-controls",
            version=api.get("/api/transfer-controls").json()["version"],
            **changes,
        )

    def test_due_once_across_restart_concurrent_ticks_and_http_retries(self):
        saved = self.create()
        self.assertEqual(saved["recipient"], "client")
        self.assertEqual(saved["label"], "client")
        self.assertEqual(saved["amount"], 4000)
        self.assertEqual(saved["tx"], self.tx)
        self.assertEqual(saved["state"], "active")
        self.assertIsNone(saved["last_status"])
        self.assertNotIn("Разовый комментарий", str(saved))
        self.assertEqual(self.items(self.a), [saved])
        s.setup()
        self.tick(self.first - 1)
        self.assertEqual(self.a.get("/api/state").json()["balance"], 9_996_000)
        self.clock.return_value = self.first
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda _: settlement.tick(), range(2)))
        settlement.tick()
        (item,) = self.items(self.a)
        self.assertEqual(self.create(), item)
        self.assertEqual(item["last_status"], "sent")
        self.assertEqual(item["last_at"], self.first)
        self.assertEqual(item["next_at"], self.first + DAY)
        self.assertNotEqual(item["last_tx"], self.tx)
        self.assertEqual(self.a.get("/api/state").json()["balance"], 9_992_000)
        self.assertEqual(self.b.get("/api/state").json()["balance"], 10_008_000)
        self.assertEqual(self.a.get("/api/transfer-controls").json()["spent"], 8000)
        receipt = self.b.get("/api/transfer-receipt/" + item["last_tx"]).json()
        self.assertEqual(receipt["remaining"], 4000)
        with s.db() as c:
            recovery.integrity(c)
            self.assertEqual(
                dict(
                    c.execute(
                        "SELECT name,title FROM ledger WHERE tx=?", (item["last_tx"],)
                    )
                ),
                {"owner": "client", "client": "owner"},
            )
        self.tick(self.first + DAY + 8)
        (again,) = self.items(self.session("owner"))
        self.assertEqual(again["next_at"], self.first + 2 * DAY)
        self.assertNotEqual(again["last_tx"], item["last_tx"])

    def test_same_key_or_same_terms_cannot_authorize_a_second_schedule(self):
        with ThreadPoolExecutor(2) as pool:
            results = list(
                pool.map(
                    lambda api: api.post(PATH, json=self.plan),
                    (self.a, self.session("owner")),
                )
            )
        self.assertEqual([r.status_code for r in results], [200, 200])
        self.assertEqual(results[0].json(), results[1].json())
        for change in (
            {"period": "weekly"},
            {"next_at": self.first + 1},
            {"tx": self.send(5000)},
            {"key": uid()},
            {"key": uid(), "tx": self.send(4000)},
        ):
            self.assertEqual(
                self.a.post(PATH, json=dict(self.plan, **change)).status_code, 409
            )
        self.assertEqual(len(self.items(self.a)), 1)

    def test_only_owner_can_inspect_or_cancel_and_a_retry_cannot_reactivate(self):
        saved = self.create()
        self.assertEqual(self.items(self.b), [])
        url = PATH + "/" + saved["id"] + "/cancel"
        self.assertEqual(self.b.post(url, json={}).status_code, 404)
        self.assertEqual(self.b.post(PATH, json=self.plan).status_code, 404)
        self.assertEqual(self.items(self.a), [saved])
        for _ in range(2):
            self.assertEqual(self.a.post(url, json={}).json(), {"ok": True})
        self.assertEqual(self.create()["state"], "cancelled")
        self.tick(self.first)
        self.assertEqual(self.a.get("/api/state").json()["balance"], 9_996_000)
        self.assertIsNone(self.items(self.a)[0]["next_at"])

    def test_requires_a_fresh_login_own_outgoing_payment_and_explicit_future_time(self):
        for change, code in (
            ({"tx": "a" * 32}, 404),
            ({"recipient": "owner"}, 422),
            ({"amount": 10}, 422),
            ({"next_at": s.now()}, 400),
            ({"next_at": s.now() + 367 * DAY}, 400),
            ({"next_at": True}, 422),
            ({"key": "x"}, 422),
            ({"period": "hourly"}, 422),
        ):
            with self.subTest(change):
                self.assertEqual(
                    self.a.post(PATH, json=dict(self.plan, **change)).status_code, code
                )
        returned = self.post(
            self.b,
            "transfer",
            key=uid(),
            recipient="owner",
            amount=100,
            return_of=self.tx,
        )["tx"]
        self.assertEqual(
            self.b.post(PATH, json=dict(self.plan, tx=returned)).status_code, 404
        )
        self.assertEqual(
            self.a.post(PATH, json=dict(self.plan, tx=returned)).status_code, 404
        )
        self.clock.return_value += 301
        r = self.a.post(PATH, json=dict(self.plan, next_at=self.first + DAY))
        self.assertEqual(r.status_code, 428)
        self.assertFalse(self.items(self.a))

    def test_month_end_anchor_survives_leap_day_and_long_outage(self):
        self.create(period="monthly")
        for day, expected, status in (
            ("2028-01-31", "2028-02-29", "sent"),
            ("2028-02-29", "2028-03-31", "sent"),
            ("2028-10-21", "2028-10-31", "skipped"),
            ("2028-10-31", "2028-11-30", "sent"),
        ):
            self.tick(noon(day))
            settlement.tick()
            (item,) = self.items(self.session("owner"))
            self.assertEqual(item["last_status"], status)
            self.assertEqual(item["next_at"], noon(expected))
        self.assertEqual(
            self.session("owner").get("/api/state").json()["balance"], 9_984_000
        )

    def test_overdue_week_is_skipped_without_catchup(self):
        self.create(period="weekly")
        self.tick(self.first + DAY)
        (item,) = self.items(self.session("owner"))
        self.assertEqual(item["state"], "active")
        self.assertEqual(item["last_status"], "skipped")
        self.assertEqual(item["next_at"], self.first + 7 * DAY)
        self.assertIsNone(item["last_tx"])
        self.tick(self.first + 7 * DAY)
        self.assertEqual(
            self.session("owner").get("/api/state").json()["balance"], 9_992_000
        )

    def assert_paused(self):
        with s.db() as c:
            total = c.execute("SELECT count(*) FROM ledger").fetchone()[0]
        self.tick(self.first)
        (item,) = self.items(self.a)
        self.assertEqual(item["state"], "paused")
        self.assertEqual(item["last_status"], "skipped")
        self.assertTrue(item["reason"])
        self.assertIsNone(item["next_at"])
        self.assertIsNone(item["last_tx"])
        self.tick(self.first + 2 * DAY)
        with s.db() as c:
            self.assertEqual(
                c.execute("SELECT count(*) FROM ledger").fetchone()[0], total
            )
            self.assertFalse(c.execute("SELECT 1 FROM permissions").fetchone())
            self.assertFalse(c.execute("SELECT 1 FROM holds").fetchone())

    def test_daily_limit_includes_manual_transfer(self):
        self.create()
        self.pref(self.a, daily=7999)
        self.assert_paused()

    def test_minute_risk_does_not_generate_a_hold_or_post(self):
        self.create()
        self.pref(self.a, minute=8500)
        self.assert_paused()

    def test_card_freeze(self):
        self.create()
        self.post(self.a, "card", frozen=True)
        self.assert_paused()

    def test_recipient_block(self):
        self.create()
        self.pref(self.b, blocked=["owner"])
        self.assert_paused()

    def test_changed_recipient_group(self):
        self.create()
        with s.db(True) as c:
            c.execute("UPDATE profiles SET example=1 WHERE name='client'")
        self.assert_paused()

    def test_manual_transfer_may_use_up_available_balance(self):
        self.create()
        self.send(5_000_000)
        self.send(4_995_000)
        self.assert_paused()

    def test_another_matching_manual_transfer_after_consent(self):
        self.create()
        self.send(4000)
        self.assert_paused()

    def test_helper_approval_is_never_borrowed(self):
        self.create()
        helper = self.add("third")
        self.post(self.a, "guardian", helper="third")
        self.post(helper, "helper/owner", action="accept")
        self.assert_paused()

    def test_helper_revoked_consent_even_under_the_limit(self):
        helper = self.add("third")
        self.post(self.a, "guardian", helper="third")
        self.post(helper, "helper/owner", action="accept")
        self.pref(self.a, helper_limit=100000)
        self.create()
        self.post(helper, "helper/owner", action="leave")
        self.assert_paused()

    def test_panic_cancels_even_if_card_is_later_thawed(self):
        self.create()
        self.post(self.a, "security/panic")
        self.a = self.session("owner")
        self.post(self.a, "card", frozen=False)
        self.tick(self.first)
        self.assertEqual(self.items(self.a)[0]["state"], "cancelled")
        self.assertEqual(self.a.get("/api/state").json()["balance"], 9_996_000)

    def test_password_reset_invalidates_consent(self):
        self.create()
        s.account("owner", uid(), reset=True)
        self.tick(self.first)
        self.assertEqual(self.items(self.session("owner"))[0]["state"], "cancelled")

    def test_migrate_a_v7_payment_and_restore_without_automatic_debits(self):
        with s.db(True) as c:
            c.execute("DROP TABLE IF EXISTS transfer_schedules")
            c.execute("PRAGMA user_version=7")
        s.setup()
        self.create()
        copy = recovery.snapshot("schedules.sqlite")
        restored = s.HOME / "isolated"
        recovery.restore(copy, restored)
        with patch.object(s, "HOME", restored):
            self.tick(self.first)
            api = self.session("owner")
            self.assertEqual(self.items(api)[0]["state"], "cancelled")
            self.assertEqual(api.get("/api/state").json()["balance"], 9_996_000)
        self.tick(self.first)
        self.assertEqual(self.items(self.a)[0]["state"], "active")
        self.assertEqual(self.a.get("/api/state").json()["balance"], 9_992_000)

    def test_previous_automatic_transfer_is_not_a_duplicate_after_worker_jitter(self):
        self.create()
        self.tick(self.first + 14)
        previous = self.items(self.a)[0]["last_tx"]
        self.tick(self.first + DAY + 4)
        api = self.session("owner")
        (item,) = self.items(api)
        self.assertEqual(item["state"], "active")
        self.assertEqual(item["last_status"], "sent")
        self.assertNotEqual(item["last_tx"], previous)
        self.assertEqual(item["next_at"], self.first + 2 * DAY)
        self.assertEqual(api.get("/api/state").json()["balance"], 9_988_000)

    def test_pending_manual_request_does_not_become_a_duplicate_after_a_minute(self):
        self.first += 60
        self.create(next_at=self.first)
        self.pref(self.a, minute=8000)
        pending = self.post(
            self.a, "transfer", recipient="client", key=uid(), amount=4000
        )
        self.assertIn("hold", pending)
        self.tick(self.first)
        self.assertEqual(self.items(self.a)[0]["state"], "paused")
        self.assertEqual(self.a.get("/api/state").json()["balance"], 9_996_000)
        self.post(self.a, "holds/" + pending["hold"], action="confirm")
        self.assertEqual(self.a.get("/api/state").json()["balance"], 9_992_000)

    def test_does_not_consume_funds_set_aside_for_holds(self):
        self.create()
        self.send(1_994_000)
        pending = self.post(
            self.a, "transfer", recipient="client", key=uid(), amount=8_000_000
        )
        self.assertIn("hold", pending)
        self.tick(self.first)
        self.assertEqual(self.items(self.a)[0]["state"], "paused")
        self.assertEqual(self.a.get("/api/transfer-controls").json()["available"], 2000)

    def test_one_paused_schedule_does_not_prevent_another_payment(self):
        self.create()
        tx = self.send(3000)
        self.create(tx=tx, key=uid())
        self.pref(self.a, daily=10000)
        self.tick(self.first)
        self.assertEqual(
            {row["amount"]: row["last_status"] for row in self.items(self.a)},
            {4000: "skipped", 3000: "sent"},
        )
        self.assertEqual(self.a.get("/api/transfer-controls").json()["spent"], 10000)

    def test_pending_returns_are_distinguished_and_cannot_be_scheduled_after_confirmation(
        self,
    ):
        self.pref(self.b, minute=2000)
        self.post(self.b, "transfer", recipient="owner", amount=1000, key=uid())
        returned = self.post(
            self.b,
            "transfer",
            recipient="owner",
            amount=1000,
            key=uid(),
            return_of=self.tx,
        )["hold"]
        normal = self.post(
            self.b, "transfer", recipient="owner", amount=1000, key=uid()
        )["hold"]
        items = self.b.get("/api/holds").json()["items"]
        self.assertEqual(len(items), 2)
        self.assertIs(
            next(row for row in items if row["id"] == returned).get("is_return"), True
        )
        self.assertIs(
            next(row for row in items if row["id"] == normal).get("is_return"), False
        )
        self.clock.return_value += 61
        tx = self.post(self.b, "holds/" + returned, action="confirm")["tx"]
        r = self.b.post(PATH, json=dict(self.plan, tx=tx, next_at=s.now() + DAY))
        self.assertEqual(r.status_code, 404)

    def test_late_database_failure_rolls_back_both_entries_and_tick_progress(self):
        saved = self.create()
        with s.db(True) as c:
            c.execute("""CREATE TRIGGER reject_tick BEFORE UPDATE ON transfer_schedules
                BEGIN SELECT RAISE(ABORT,'simulated failure after transfer'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.tick(self.first)
        self.assertEqual(self.items(self.a), [saved])
        self.assertEqual(self.a.get("/api/state").json()["balance"], 9_996_000)
        self.assertEqual(self.b.get("/api/state").json()["balance"], 10_004_000)
        with s.db(True) as c:
            c.execute("DROP TRIGGER reject_tick")
            recovery.integrity(c)
            self.assertEqual(
                c.execute("SELECT count(*) FROM transfer_clock").fetchone()[0], 1
            )
        settlement.tick()
        settlement.tick()
        self.assertEqual(self.a.get("/api/state").json()["balance"], 9_992_000)
        self.assertEqual(self.b.get("/api/state").json()["balance"], 10_008_000)

    def test_rewritten_source_cannot_change_the_consented_amount(self):
        self.create()
        with s.db(True) as c:
            c.execute("UPDATE ledger SET amount=amount*2 WHERE tx=?", (self.tx,))
        self.assert_paused()

    def test_pending_helper_request_survives_a_threshold_change_without_auto_duplicate(
        self,
    ):
        self.create()
        helper = self.add("third")
        self.post(self.a, "guardian", helper="third")
        self.post(helper, "helper/owner", action="accept")
        pending = self.post(
            self.a, "transfer", recipient="client", key=uid(), amount=4000
        )["pending"]
        self.pref(self.a, helper_limit=100000)
        self.tick(self.first)
        self.assertEqual(self.items(self.a)[0]["state"], "paused")
        self.assertEqual(self.a.get("/api/state").json()["balance"], 9_996_000)
        self.post(helper, "guardian/" + pending, decision="allow")
        self.assertEqual(self.a.get("/api/state").json()["balance"], 9_992_000)

    def test_quarterly_skip_and_refresh(self):
        saved = self.create(period="quarterly")
        url = PATH + "/" + saved["id"] + "/skip"
        body = {"due": self.first}
        self.assertEqual(self.b.post(url, json=body).status_code, 404)
        self.assertEqual(
            self.a.post(url, json=body).json()["next_at"], noon("2028-04-30")
        )
        self.assertEqual(self.a.post(url, json=body).status_code, 409)
        self.tick(noon("2028-04-30"))
        self.assertEqual(
            self.items(self.session("owner"))[0]["next_at"], noon("2028-07-31")
        )

    def test_ceiling_and_replay(self):
        self.create(ceiling=10000)
        for i in range(3):
            self.tick(self.first + i * DAY)
            self.tick(self.first + i * DAY)
        (item,) = self.items(self.session("owner"))
        self.assertEqual(item["paid"], 8000)
        self.assertEqual(item["state"], "paused")
        self.assertIn("лимит серии", item["reason"])

    def test_pending_decision_and_same_amount(self):
        helper = self.add("helper")
        self.post(self.a, "guardian", helper="helper")
        self.post(helper, "helper/owner", action="accept")
        key = uid()
        pid = self.post(self.a, "transfer", recipient="client", amount=4000, key=key)[
            "pending"
        ]
        self.assertEqual(self.post(self.a, "transfer/lookup", key=key)["pending"], pid)
        self.assertEqual(self.post(self.b, "transfer/lookup", key=key), {"key": key})
        self.post(helper, "guardian/" + pid, decision="allow")
        self.assertNotEqual(
            self.post(self.a, "transfer/lookup", key=key)["tx"], self.tx
        )

    def test_33_owners_no_starvation(self):
        self.create()
        for i in range(32):
            actor = self.add("demo" + str(i))
            tx = self.post(
                actor, "transfer", recipient="client", amount=4000, key=uid()
            )["tx"]
            self.post(actor, "transfer-schedules", **dict(self.plan, tx=tx))
        self.tick(self.first)
        self.tick(self.first)
        with s.db() as c:
            self.assertEqual(
                c.execute(
                    "SELECT count(*) FROM transfer_schedules WHERE last_status='sent'"
                ).fetchone()[0],
                33,
            )
            self.assertEqual(c.execute("SELECT count(*) FROM sent").fetchone()[0], 66)
