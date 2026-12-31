"""No external calls. Each scenario starts with a temporary database."""

from unittest.mock import patch

from test_release import Lab, uid

import payments
import protection
import recovery
import store as s
import transfer_schedules


class StopTests(Lab):
    def state(self, account=None):
        return (account or self.a).get("/api/state").raise_for_status().json()

    def transfer(self):
        return {"recipient": "client", "amount": 12000, "key": uid()}

    def change(self, action):
        return self.post(
            self.a,
            "protection",
            action=action,
            version=self.state()["protection"]["version"],
        )

    def test_stops_other_session_schedule_and_new_orders_survive_restart(self):
        second = self.session("owner")
        tx = self.post(self.a, "transfer", **self.transfer())["tx"]
        schedule = {"tx": tx, "key": uid(), "next_at": s.now() + 20, "period": "daily"}
        self.post(second, "transfer-schedules", **schedule)
        stale = self.transfer()
        before = self.post(second, "transfer/preview", **stale)
        self.change("stop")
        s.setup()
        self.assertTrue(self.state(second)["protection"]["blocked"])
        self.assertEqual(
            second.post(
                "/api/transfer", json={**stale, "expected": before["expected"]}
            ).status_code,
            409,
        )
        self.assertEqual(
            second.post("/api/transfer/preview", json=self.transfer()).status_code, 409
        )
        self.assertEqual(
            second.post(
                "/api/transfer-schedules", json={**schedule, "key": uid()}
            ).status_code,
            409,
        )
        with patch.object(s, "now", return_value=s.now() + 50), s.db(True) as c:
            transfer_schedules.run_due(c)
            self.assertEqual(
                c.execute("SELECT state FROM transfer_schedules").fetchone()[0],
                "paused",
            )
        self.assertEqual(self.state()["balance"], 10_000_000 - 12000)
        self.post(self.b, "transfer", recipient="owner", amount=21000, key=uid())
        self.assertEqual(self.state()["balance"], 10_000_000 + 9000)

    def test_operator_cannot_release_and_card_thaw_does_not_override_stop(self):
        agent = self.add("operator", False, "agent/payment")
        self.change("stop")
        self.post(self.a, "card", frozen=False)
        for body in [
            {"action": "request", "version": 1, "owner": "owner"},
            {"action": "release", "version": 1},
        ]:
            self.assertGreaterEqual(
                agent.post("/api/protection", json=body).status_code, 400
            )
        self.assertTrue(self.state()["protection"]["stopped"])
        self.assertIsNone(self.state()["protection"]["release_at"])
        self.assertEqual(
            self.a.post("/api/transfer", json=self.transfer()).status_code, 409
        )

    def test_delayed_release_cancellation_stale_tabs_fresh_login_and_restore(self):
        self.change("stop")
        request = self.change("request")
        self.assertEqual(
            self.a.post(
                "/api/protection",
                json={"version": request["version"], "action": "release"},
            ).status_code,
            409,
        )
        self.change("stop")
        self.assertIsNone(self.state()["protection"]["release_at"])
        self.assertEqual(
            self.a.post(
                "/api/protection",
                json={"version": request["version"], "action": "release"},
            ).status_code,
            409,
        )
        request = self.change("request")
        with patch.object(s, "now", return_value=request["release_at"]):
            self.assertTrue(self.state()["protection"]["blocked"])
            self.assertEqual(
                self.a.post(
                    "/api/protection",
                    json={"version": request["version"], "action": "release"},
                ).status_code,
                428,
            )
            self.a = self.session("owner")
            self.assertFalse(self.change("release")["blocked"])
            self.post(self.a, "transfer", **self.transfer())
            self.change("stop")
            self.change("request")
            with s.db(True) as c:
                recovery.sanitize(c)
                new = protection.status(c, "owner")
                self.assertTrue(new["stopped"])
                self.assertIsNone(new["release_at"])

    def test_pending_helper_approval_rechecks_stop(self):
        helper = self.add("assistant")
        self.post(self.a, "guardian", helper="assistant")
        self.post(helper, "helper/owner", action="accept")
        key = self.post(self.a, "transfer", **self.transfer())["pending"]
        self.change("stop")
        result = helper.post("/api/guardian/" + key, json={"decision": "allow"})
        self.assertEqual(result.status_code, 409)
        self.assertEqual(self.state()["balance"], 10_000_000)

    def test_calls_only_protect_the_customer_during_verified_window(self):
        agent = self.add("operator", False, "agent/payment")
        ticket = self.post(
            self.a, "support", topic="payment", body="Прошу сверить заявку"
        )["id"]
        self.post(
            agent,
            f"support/{ticket}/route",
            agent="operator",
            topic="payment",
            revision=0,
        )
        self.change("protect_calls")
        call = self.post(agent, "safety/calls", action="start", ticket=ticket)["call"]
        self.assertTrue(self.state()["protection"]["in_call"])
        self.assertFalse(self.state(agent)["protection"]["in_call"])
        self.assertEqual(
            self.a.post("/api/transfer", json=self.transfer()).status_code, 409
        )
        self.assertEqual(
            self.a.post(
                "/api/protection", json={"action": "allow_calls", "version": 1}
            ).status_code,
            409,
        )
        self.post(agent, "safety/calls", action="finish", call=call, ticket=ticket)
        self.post(self.a, "transfer", **self.transfer())

    def test_cases_only_for_owner_once_no_policy_change(self):
        tx = self.post(self.a, "transfer", **self.transfer())["tx"]
        pending = self.post(
            self.a, "transfer", recipient="client", amount=8_000_000, key=uid()
        )["hold"]
        for kind, ref in [("pressure", tx), ("false_hold", pending)]:
            form = {"kind": kind, "reference": ref}
            self.assertEqual(
                self.b.post("/api/protection/feedback", json=form).status_code, 404
            )
            ticket = self.post(self.a, "protection/feedback", **form)
            self.assertEqual(ticket, self.post(self.a, "protection/feedback", **form))
        self.assertEqual(self.a.get("/api/holds").json()["items"][0]["id"], pending)
        self.assertEqual(self.state()["balance"], 10_000_000 - 12000)
        with s.db() as c:
            self.assertEqual(
                c.execute(
                    "SELECT count(*) FROM tickets WHERE client='owner'"
                ).fetchone()[0],
                2,
            )


class CheckoutAndTrial(Lab):
    def test_changed_mode_or_merchant_id_rejects_saved_draft(self):
        state = self.a.get("/api/state").json()
        self.assertEqual(state["gateways"]["yookassa"], "test")
        draft = {
            "title": "Заказ",
            "amount": 2100,
            "key": uid(),
            "gateway": "yookassa",
            "mode": "test",
            "checkout_revision": state["checkout_revision"],
        }
        with patch.object(payments, "checkout") as checkout:
            for env in [{"PAYMENT_MODE": "offline"}, {"YOOKASSA_SHOP_ID": "502"}]:
                with patch.dict("os.environ", **env):
                    self.assertEqual(
                        self.a.post("/api/bills", json=draft).status_code, 409
                    )
            checkout.assert_not_called()
        with s.db() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM bills").fetchone()[0], 0)

    def test_baseline_candidate_overlap_unresolved_cost_and_later_cohort(self):
        form = {
            "percent": 80,
            "first": "series",
            "second": "velocity",
            "miss_cost": 2000,
            "minute_cost": 20,
        }
        reports = self.post(self.a, "protection/trial", **form)["reports"]
        self.assertEqual(len(reports), 2)
        for report in reports:
            self.assertTrue(report["changed"])
            for key in ("base", "candidate"):
                row = report[key]
                self.assertEqual(row["known"], 9)
                self.assertEqual(row["unresolved"], 1)
                self.assertEqual(
                    row["known"], sum(n for right, n in row["accuracy"].values())
                )
                self.assertEqual(
                    row["cost"], row["missed"] * 2000 + row["seconds"] // 60 * 20
                )
                self.assertEqual(row["percent"], 90 if key == "base" else 80)
        self.assertEqual(reports[0]["base"]["overlap"], 1)
        self.assertEqual(reports[0]["base"]["seconds"], 960)
        self.assertEqual(reports[0]["base"]["missed"], 2)
        self.assertEqual(reports[0]["candidate"]["missed"], 1)
        self.assertEqual(reports[0]["candidate"]["false_alarm"], 3)
        self.assertEqual(reports[1]["base"]["overlap"], 0)
        form.update(percent=90)
        for report in self.post(self.a, "protection/trial", **form)["reports"]:
            self.assertEqual(report["base"], report["candidate"])
            self.assertFalse(report["changed"])
        self.assertEqual(
            self.a.post(
                "/api/protection/trial", json=dict(form, first="velocity")
            ).status_code,
            400,
        )
        self.assertEqual(
            self.a.post(
                "/api/protection/trial", json=dict(form, percent=True)
            ).status_code,
            422,
        )
        with s.db() as c:
            self.assertFalse(c.execute("SELECT * FROM transfer_options").fetchall())

    def test_second_evaluation_is_blind_immutable_and_role_scoped(self):
        left = self.add("operator", False, "ops")
        right = self.add("operatorb", False, "ops")
        path = "/api/protection/opinion"
        self.assertEqual(self.a.post(path, json={"decision": "pass"}).status_code, 403)
        self.assertEqual(
            self.post(left, "protection/opinion", decision="pause")["others"], 0
        )
        self.assertEqual(right.get(path).status_code, 405)
        result = self.post(right, "protection/opinion", decision="pass")
        self.assertEqual(
            result, {"first": "pause", "mine": "pass", "paused": 1, "others": 1}
        )
        self.assertEqual(right.post(path, json={"decision": "pause"}).status_code, 409)
        self.assertEqual(
            self.post(left, "protection/opinion", decision="pause")["others"], 1
        )


class AnswerChecks(Lab):
    def test_equivalent_queries_include_identical_examples_and_dates(self):
        import datetime as dt

        import personal

        with patch.object(personal, "today", return_value=dt.date(2028, 2, 10)):
            for day in ("2028-02-01", "2028-02-09"):
                self.post(
                    self.a,
                    "entries",
                    day=day,
                    amount=-2300,
                    title="Кофе",
                    category="Кафе",
                )
            result = [
                self.post(self.a, "assistant", q=q)
                for q in (
                    "Расходы за неделю",
                    "Траты за последние 7 дней",
                    "Сколько я потратил за неделю?",
                )
            ]
            self.assertEqual(result[0]["spent"], 2300)
            self.assertEqual(result[1:], result[:1] * 2)
            past = self.post(self.a, "assistant", q="Расходы за прошлую неделю")
            self.assertNotEqual(past["start"], result[0]["start"])
