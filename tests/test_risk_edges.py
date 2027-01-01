"""Transfer risk at commit time, with local users and no payment gateways."""

import json
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from test_release import Lab, uid

import store as s


class TransferRiskEdges(Lab):
    def setUp(self):
        super().setUp()
        # Freeze elapsed time so thread scheduling cannot affect the minute window.
        self.clock = self.enterContext(patch.object(s, "now", return_value=s.now()))
        controls = self.a.get("/api/transfer-controls").raise_for_status().json()
        self.post(
            self.a, "transfer-controls", version=controls["version"], minute=100_000
        )

    def order(self, amount=45_000, peer="client"):
        return {"key": uid(), "recipient": peer, "amount": amount, "note": "Тест"}

    def helper(self):
        helper = self.add("third")
        self.post(self.a, "guardian", helper="third")
        self.post(helper, "helper/owner", action="accept")
        return helper

    def committed(self):
        with s.db() as c:
            return dict(
                c.execute("SELECT tx,amount FROM transfer_clock WHERE owner='owner'")
            )

    def test_cancel_from_other_tab_at_timer_boundary(self):
        other = self.session("owner")
        draft = self.order(8_000_000)
        hold = self.post(self.a, "transfer", **draft)["hold"]
        path = "/api/holds/" + hold
        self.assertEqual(other.post(path, json={"action": "confirm"}).status_code, 409)
        ready = self.a.get("/api/holds").json()["items"][0]["ready"]
        self.clock.return_value = ready
        with ThreadPoolExecutor(2) as pool:
            cancelled = pool.submit(self.a.post, path, json={"action": "cancel"})
            reading = pool.submit(other.get, "/api/holds")
            self.assertTrue(cancelled.result().raise_for_status().json()["cancelled"])
            reading.result().raise_for_status()
        self.assertEqual(other.post(path, json={"action": "confirm"}).status_code, 404)
        self.assertEqual(self.a.get("/api/holds").json()["items"], [])
        self.assertFalse(self.committed())

    def test_two_tabs_cross_series_threshold_once(self):
        # Each draft fits on its own. Together they reach 90%, not 100%.
        clients = (self.a, self.session("owner"))
        orders = [self.order() for _ in clients]
        with ThreadPoolExecutor(2) as pool:
            results = list(
                pool.map(
                    lambda api, d: self.post(api, "transfer", **d), clients, orders
                )
            )
        self.assertCountEqual([list(x) for x in results], [["tx"], ["hold"]])
        sent = next(x["tx"] for x in results if "tx" in x)
        self.assertEqual(self.committed(), {sent: 45_000})
        for d, result in zip(orders, results):
            self.assertEqual(self.post(self.a, "transfer", **d), result)
        self.assertEqual(len(self.a.get("/api/holds").json()["items"]), 1)
        self.assertEqual(
            self.a.get("/api/state").json()["balance"], 10_000_000 - 45_000
        )

    def test_approval_rechecks_series_after_another_approval(self):
        helper = self.helper()
        orders = [self.order(), self.order()]
        requests = [self.post(self.a, "transfer", **d)["pending"] for d in orders]
        self.assertFalse(self.committed())
        self.post(helper, "guardian/" + requests[0], decision="allow")
        path = "/api/guardian/" + requests[1]
        self.assertEqual(helper.post(path, json={"decision": "allow"}).status_code, 409)
        self.assertEqual(len(self.committed()), 1)
        self.assertEqual(
            self.post(self.a, "transfer", **orders[1]), {"pending": requests[1]}
        )
        self.clock.return_value += 61
        self.post(helper, "guardian/" + requests[1], decision="allow")
        self.assertEqual(helper.post(path, json={"decision": "allow"}).status_code, 404)
        txs = [self.post(self.a, "transfer", **d)["tx"] for d in orders]
        self.assertEqual(len(set(txs)), 2)
        self.assertEqual(self.committed(), dict.fromkeys(txs, 45_000))

    def test_simultaneous_retries_share_one_hold_and_one_approval(self):
        self.post(self.a, "transfer", **self.order(40_000))
        helper = self.helper()
        order = self.order(55_000)
        preview = self.post(self.a, "transfer/preview", **order)
        self.assertTrue(preview["pause"])
        order["expected"] = preview["expected"]
        clients = (self.a, self.session("owner"))
        with ThreadPoolExecutor(2) as pool:
            results = list(
                pool.map(lambda api: self.post(api, "transfer", **order), clients)
            )
        self.assertEqual(results[0], results[1])
        held = results[0]["hold"]
        self.assertFalse(helper.get("/api/guardian").json()["incoming"])
        self.clock.return_value += 61
        pending = self.post(self.a, "holds/" + held, action="confirm")
        self.assertEqual(
            self.post(self.a, "transfer", **order, pressure=False), pending
        )
        self.assertEqual(len(self.committed()), 1)
        self.post(helper, "guardian/" + pending["pending"], decision="allow")
        paid = self.post(self.a, "transfer", **order)
        self.assertEqual(self.post(self.a, "transfer", **order, pressure=False), paid)
        self.assertEqual(self.committed()[paid["tx"]], 55_000)
        self.assertEqual(len(self.committed()), 2)

    def test_large_history_applies_only_to_the_same_recipient(self):
        self.add("other")
        held = self.post(self.a, "transfer", **self.order(8_000_000))["hold"]
        self.clock.return_value += 61
        self.post(self.a, "holds/" + held, action="confirm")
        self.clock.return_value += 61
        for peer in ("client", "other"):
            self.assertIn(
                "tx", self.post(self.a, "transfer", **self.order(45_000, peer))
            )
        self.assertIn("tx", self.post(self.a, "transfer", **self.order()))
        self.assertIn("hold", self.post(self.a, "transfer", **self.order(peer="other")))
        self.assertIn("hold", self.post(self.a, "transfer", **self.order(10_000)))

    def test_cancelled_large_draft_does_not_build_history(self):
        held = self.post(self.a, "transfer", **self.order(8_000_000))["hold"]
        self.post(self.a, "holds/" + held, action="cancel")
        self.post(self.a, "transfer", **self.order())
        self.assertIn("hold", self.post(self.a, "transfer", **self.order()))
        self.assertEqual(len(self.committed()), 1)

    def test_incoming_large_transfer_does_not_establish_outgoing_history(self):
        held = self.post(self.b, "transfer", **self.order(8_000_000, "owner"))["hold"]
        self.clock.return_value += 61
        self.post(self.b, "holds/" + held, action="confirm")
        self.assertIn("tx", self.post(self.a, "transfer", **self.order()))
        self.assertIn("hold", self.post(self.a, "transfer", **self.order()))
        self.assertEqual(len(self.committed()), 1)

    def test_declared_pressure_cannot_open_a_return_or_helper_request(self):
        incoming = self.post(self.b, "transfer", **self.order(5_000, "owner"))["tx"]
        helper = self.helper()
        order = dict(return_of=incoming, **self.order(2_000))
        preview = self.post(self.a, "transfer/preview", **order)
        changed = dict(order, expected=preview["expected"], pressure=True)
        self.assertEqual(self.a.post("/api/transfer", json=changed).status_code, 409)
        self.assertFalse(helper.get("/api/guardian").json()["incoming"])
        self.assertFalse(self.committed())
        with s.db() as c:
            self.assertIsNone(c.execute("SELECT 1 FROM transfer_returns").fetchone())
            self.assertIsNone(c.execute("SELECT 1 FROM holds").fetchone())
        self.assertEqual(
            self.a.get("/api/transfer-receipt/" + incoming).json()["remaining"], 5_000
        )

    def test_legacy_fingerprints_for_transfers_and_linked_returns(self):
        incoming = self.post(self.b, "transfer", **self.order(5_000, "owner"))["tx"]
        for d in (self.order(1_000), dict(return_of=incoming, **self.order(2_000))):
            with self.subTest(linked="return_of" in d):
                # The previous API used this exact compact JSON field order.
                legacy = s.digest(
                    json.dumps(d, ensure_ascii=False, separators=(",", ":"))
                )
                receipt = self.post(self.a, "transfer", **d)
                with s.db() as c:
                    fingerprint = c.execute(
                        "SELECT fingerprint FROM sent WHERE name='owner' AND k=?",
                        (d["key"],),
                    ).fetchone()[0]
                self.assertEqual(fingerprint, legacy)
                self.assertEqual(
                    self.post(self.a, "transfer", **d, pressure=False), receipt
                )
                self.assertEqual(
                    self.a.post(
                        "/api/transfer", json=d | {"note": "Другой"}
                    ).status_code,
                    409,
                )
        self.assertEqual(len(self.committed()), 2)
        self.assertEqual(
            self.a.get("/api/transfer-receipt/" + incoming).json()["remaining"], 3_000
        )
