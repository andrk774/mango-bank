"""End-to-end API scenarios on an isolated two-party demo ledger."""

import json
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from test_release import Lab, uid

import store as s
import transfer_guard


class BankSafety(Lab):
    def safety(self, client):
        return client.get("/api/safety").raise_for_status().json()

    def test_calls_follow_assigned_ticket_not_transfer(self):
        agent = self.add("agent", False, "agent/payment")
        ticket = self.post(self.b, "support", topic="payment", body="Проверьте звонок")[
            "id"
        ]
        self.post(
            agent, f"support/{ticket}/route", agent="agent", topic="payment", revision=0
        )
        begin = {"ticket": ticket, "action": "start", "reason": "transfer"}
        path = "/api/safety/calls"
        self.assertEqual(self.b.post(path, json=begin).status_code, 403)
        call = self.post(agent, "safety/calls", **begin)["call"]
        self.assertEqual(self.safety(self.b)["calls"][0]["reason"], "transfer")
        self.assertEqual(self.safety(self.a)["calls"], [])
        ack = {"ticket": ticket, "action": "acknowledge", "call": call}
        self.assertEqual(self.a.post(path, json=ack).status_code, 404)
        self.post(self.b, "safety/calls", **ack)
        self.assertTrue(self.safety(agent)["calls"][0]["acknowledged"])
        self.post(agent, "safety/calls", ticket=ticket, call=call, action="finish")
        self.assertFalse(self.safety(self.b)["calls"])
        self.assertEqual(self.b.post(path, json=ack).status_code, 404)
        self.post(agent, "safety/calls", **begin)
        with patch.object(s, "now", return_value=s.now() + 601):
            self.assertFalse(self.safety(self.b)["calls"])
        with s.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM sent").fetchone()[0], 0)

    def test_domain_change_blocks_even_pending_demo_payments_but_not_refund(self):
        ops = self.add("checker", False, "ops")
        shop = {"domain": "travel.example.org", "company": "Пример"}
        version = self.post(self.a, "safety/shop", revision=0, **shop)["revision"]
        stamp = dict(approve_for="owner", revision=version, **shop)
        self.assertEqual(self.b.post("/api/safety/shop", json=stamp).status_code, 403)
        with patch.dict("os.environ", BANK_STAFF_NETWORKS="192.0.2.0/24"):
            self.assertEqual(ops.post("/api/safety/shop", json=stamp).status_code, 403)
        self.post(ops, "safety/shop", **stamp)
        paid = self.bill()
        self.post(self.a, f"bills/{paid}/simulate", result="paid")
        pending = self.bill()
        self.post(
            self.a,
            "safety/shop",
            revision=1,
            domain="other.example.org",
            company="Пример",
        )
        self.assertEqual(ops.post("/api/safety/shop", json=stamp).status_code, 409)
        self.assertEqual(
            self.a.post(
                f"/api/bills/{pending}/simulate", json={"result": "paid"}
            ).status_code,
            409,
        )
        invoice = {
            "key": uid(),
            "title": "Новый",
            "gateway": "demo",
            "mode": "demo",
            "amount": 1,
        }
        self.assertEqual(self.a.post("/api/bills", json=invoice).status_code, 409)
        for _ in range(2):
            self.post(self.a, "safety/refund", bill=paid)
        with s.db() as c:
            self.assertEqual(
                c.execute("SELECT status FROM bills WHERE id=?", (paid,)).fetchone()[0],
                "refunded",
            )
            self.assertEqual(
                c.execute(
                    "SELECT count(*) FROM refund_changes WHERE bill=?", (paid,)
                ).fetchone()[0],
                1,
            )
        self.post(
            ops, "safety/shop", **dict(stamp, domain="other.example.org", revision=2)
        )
        self.assertTrue(self.post(self.a, "bills", **invoice))
        self.post(
            self.a,
            "safety/shop",
            revision=2,
            domain="other.example.org",
            company="Другой пример",
        )
        self.assertEqual(
            self.a.post("/api/bills", json=dict(invoice, key=uid())).status_code, 409
        )

    def test_group_reservation_serializes_across_branches_and_releases_once(self):
        self.post(self.a, "safety/group", ceiling=10_000_000)
        teams = [
            self.add(person, False, "read/owner", "finance/owner")
            for person in ("north", "east")
        ]
        requests = [
            {"key": uid(), "amount": 6_000_000, "branch": p}
            for p in ("Север", "Восток")
        ]

        def submit(i):
            return teams[i].post("/api/safety/reserve", json=requests[i]).status_code

        with ThreadPoolExecutor(2) as pool:
            codes = list(pool.map(submit, [0, 1]))
        self.assertEqual(sorted(codes), [200, 409])
        first = codes.index(200)
        self.assertEqual(submit(first), 200)
        self.assertEqual(self.safety(self.a)["group"]["free"], 4_000_000)
        self.assertIsNone(self.safety(self.b)["group"])
        key = requests[first]["key"]
        self.assertEqual(
            teams[1 - first].post("/api/safety/cancel", json={"key": key}).status_code,
            404,
        )
        self.assertEqual(
            self.a.post("/api/safety/group", json={"ceiling": 5_000_000}).status_code,
            409,
        )
        self.post(teams[first], "safety/cancel", key=key)
        self.assertEqual(submit(1 - first), 200)
        self.post(teams[first], "safety/cancel", key=key)
        self.assertEqual(self.safety(self.a)["group"]["reserved"], 6_000_000)
        self.assertEqual(submit(first), 409)

    def test_timeout_survives_restart_requires_fresh_risk_and_never_autoexecutes(self):
        d = {"key": uid(), "amount": 70_000, "recipient": "client"}
        prev = self.post(self.a, "transfer/preview", **d)
        with patch.object(transfer_guard, "assess", side_effect=TimeoutError):
            result = self.post(self.a, "transfer", **d, expected=prev["expected"])
        self.assertEqual(result, {"review": d["key"]})
        s.setup()
        self.assertEqual(self.post(self.a, "transfer", **d), result)
        self.assertEqual(
            self.a.post("/api/transfer", json=dict(d, amount=1)).status_code, 409
        )
        self.assertEqual(self.a.get("/api/state").json()["balance"], 10_000_000)
        self.assertEqual(self.safety(self.b)["reviews"], [])
        request = {"action": "preview", "key": d["key"]}
        path = "/api/safety/recheck"
        self.assertEqual(self.b.post(path, json=request).status_code, 404)
        with patch.object(transfer_guard, "assess", side_effect=TimeoutError):
            self.assertEqual(self.a.post(path, json=request).status_code, 503)
        preview = self.post(self.a, "safety/recheck", **request)
        confirm = dict(request, action="confirm")
        self.assertEqual(self.a.post(path, json=confirm).status_code, 409)
        confirm["expected"] = preview["expected"]
        with patch.object(transfer_guard, "assess", side_effect=ConnectionError):
            self.assertEqual(self.post(self.a, "safety/recheck", **confirm), result)
        self.assertEqual(self.a.get("/api/state").json()["balance"], 10_000_000)
        with ThreadPoolExecutor(2) as pool:
            replies = list(
                pool.map(
                    lambda client: self.post(client, "safety/recheck", **confirm),
                    [self.a, self.session("owner")],
                )
            )
        self.assertEqual(replies[0], replies[1])
        self.assertIn("tx", replies[0])
        self.assertEqual(self.a.get("/api/state").json()["balance"], 9_930_000)
        self.assertFalse(self.safety(self.a)["reviews"])

    def test_recheck_after_change_or_cancel_does_not_send(self):
        d = {"key": uid(), "amount": 70_000, "recipient": "client"}
        with patch.object(transfer_guard, "explain", side_effect=TimeoutError):
            self.post(self.a, "transfer", **d)
        review = {"key": d["key"], "action": "preview"}
        preview = self.post(self.a, "safety/recheck", **review)
        self.post(self.a, "transfer", key=uid(), amount=1000, recipient="client")
        self.assertEqual(
            self.a.post(
                "/api/safety/recheck",
                json=dict(review, action="confirm", expected=preview["expected"]),
            ).status_code,
            409,
        )
        self.post(self.a, "safety/recheck", key=d["key"], action="cancel")
        self.assertEqual(self.a.post("/api/transfer", json=d).status_code, 409)

    def test_leap_day_and_year_end_actual_actual_round_half_up_and_restart(self):
        def close(key, day):
            return self.post(self.a, "safety/deposit/close", key=key, day=day)[
                "interest"
            ]

        for start, following, principal, first, second in [
            ("2024-02-29", "2024-03-01", 1830, 1, 1),
            ("2023-12-31", "2024-01-01", 1_000_000, 274, 273),
        ]:
            key = uid()
            self.post(
                self.a,
                "safety/deposit",
                key=key,
                principal=principal,
                bps=1000,
                opened=start,
            )
            self.assertEqual(
                self.b.post(
                    "/api/safety/deposit/close", json={"key": key, "day": start}
                ).status_code,
                404,
            )
            self.assertEqual(
                self.a.post(
                    "/api/safety/deposit/close", json={"key": key, "day": following}
                ).status_code,
                409,
            )
            self.assertEqual(close(key, start), first)
            s.setup()
            self.assertEqual(close(key, start), first)
            self.assertEqual(close(key, following), second)
            self.assertEqual(close(key, start), first)
            deposit = self.safety(self.a)["deposits"][0]
            self.assertEqual(
                (deposit["days"], deposit["interest"]), (2, first + second)
            )

    def test_dispute_export_scoped_to_debit_without_raw_details(self):
        tx = self.post(
            self.a,
            "transfer",
            key=uid(),
            amount=40_000,
            recipient="client",
            note="1111222233334444",
        )["tx"]
        other = self.post(
            self.a, "transfer", key=uid(), amount=70_000, recipient="client"
        )["tx"]
        result = self.post(self.a, "safety/dispute", tx=tx)
        self.assertEqual(result, self.post(self.a, "safety/dispute", tx=tx))
        self.assertEqual(result["receipt"]["amount"], 40000)
        for s0 in ("1111222233334444", tx, other, "client", "owner"):
            self.assertNotIn(s0, str(result))
        self.assertEqual(
            self.b.post("/api/safety/dispute", json={"tx": tx}).status_code, 404
        )
        self.post(self.a, "support/" + str(result["ticket"]) + "/close")
        self.assertEqual(len(self.post(self.a, "safety/dispute", tx=tx)["timeline"]), 3)

    def test_drill_cross_shift_and_failure_record(self):
        owner = self.add("duty", False, "ops")
        backup = self.add("night", False, "ops")
        incident = self.post(
            owner,
            "incident",
            owner="duty",
            backup="night",
            scenario="timeout",
            area="payment",
            due=s.now() + 3000,
        )["id"]
        self.post(
            owner, "safety/drill", incident=incident, action="assign", shift="day"
        )
        correct = {"incident": incident, "action": "reconcile", "shift": "night"}
        self.assertEqual(owner.post("/api/safety/drill", json=correct).status_code, 403)
        self.assertEqual(
            backup.post(
                "/api/safety/drill", json=dict(correct, shift="day")
            ).status_code,
            403,
        )
        wrong = self.post(backup, "safety/drill", **dict(correct, action="monitor"))
        self.assertFalse(wrong["closed"])
        self.assertTrue(wrong["reason"])
        self.assertEqual(self.safety(owner)["drills"][0]["reason"], wrong["reason"])
        self.assertTrue(self.post(backup, "safety/drill", **correct)["closed"])
        self.assertFalse(self.safety(self.b)["drills"])
        with s.db() as c:
            self.assertEqual(
                [
                    r[0]
                    for r in c.execute(
                        "SELECT success FROM safety_attempts WHERE incident=? ORDER BY id",
                        (incident,),
                    )
                ],
                [0, 1],
            )

    def test_recheck_and_cancel_cannot_both_win(self):
        clients = [self.a, self.session("owner")]
        d = {"key": uid(), "recipient": "client", "amount": 47000}
        with patch.object(transfer_guard, "assess", side_effect=TimeoutError):
            self.post(self.a, "transfer", **d)
        checked = self.post(self.a, "safety/recheck", key=d["key"], action="preview")
        choices = [
            {"action": "confirm", "expected": checked["expected"]},
            {"action": "cancel"},
        ]

        def run(i):
            return clients[i].post(
                "/api/safety/recheck", json={"key": d["key"], **choices[i]}
            )

        with ThreadPoolExecutor(2) as pool:
            confirm, cancel = pool.map(run, [0, 1])
        self.assertEqual(sorted([cancel.status_code, confirm.status_code]), [200, 409])
        with s.db() as c:
            state = c.execute(
                "SELECT state FROM safety_reviews WHERE k=?", (d["key"],)
            ).fetchone()[0]
            count = c.execute(
                "SELECT count(*) FROM sent WHERE k=?", (d["key"],)
            ).fetchone()[0]
            self.assertEqual(
                (state, count),
                ("complete", 1) if confirm.is_success else ("cancelled", 0),
            )
        self.assertFalse(self.safety(self.a)["reviews"])

    def test_partner_enrollment_does_not_block_prior_order_lookup(self):
        token = "p" * 40
        with patch.dict(
            "os.environ",
            BANK_PARTNERS_JSON=json.dumps(
                [{"owner": "owner", "partner": "travel", "token": token}]
            ),
        ):

            def order(external):
                return self.b.post(
                    "/api/partner/orders",
                    json={"external": external, "title": "Тур", "amount": 12300},
                    headers={"Authorization": "Bearer " + token},
                )

            prior = order("old").raise_for_status().json()
            self.post(
                self.a, "safety/shop", domain="example.org", company="Север", revision=0
            )
            self.assertEqual(order("new").status_code, 409)
            self.assertEqual(prior, order("old").json())

    def test_reassignment_invalidates_active_call(self):
        a = self.add("primary", False, "agent/payment")
        b = self.add("standby", False, "agent/payment")
        ticket = self.post(self.b, "support", topic="payment", body="Проверка")["id"]
        route = f"support/{ticket}/route"
        self.post(a, route, agent="primary", topic="payment", revision=0)
        first = self.post(a, "safety/calls", ticket=ticket, action="start")
        self.post(a, route, agent="standby", topic="payment", revision=1)
        self.assertFalse(self.safety(self.b)["calls"])
        self.assertEqual(
            self.b.post(
                "/api/safety/calls",
                json={"ticket": ticket, "action": "acknowledge", **first},
            ).status_code,
            404,
        )
        second = self.post(b, "safety/calls", ticket=ticket, action="start")
        self.assertNotEqual(first, second)
        self.post(b, "support/" + str(ticket) + "/close")
        self.assertFalse(self.safety(self.b)["calls"])
