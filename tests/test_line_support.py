"""Checks of the local support workflow, isolated from real provider data."""

import os
from unittest.mock import patch

from test_release import Lab

import controls
import internet
import line_support
import store as s


class LineSupport(Lab):
    def setUp(self):
        super().setUp()
        self.agent = self.add("agent", False, "agent/payment")
        self.tid = self.assign(self.b)

    def assign(self, client):
        ticket = self.post(client, "support", topic="payment", body="Нет связи")["id"]
        self.post(
            self.agent,
            f"support/{ticket}/route",
            agent="agent",
            topic="payment",
            revision=0,
        )
        return ticket

    def detail(self, client, tid=None):
        return client.get(f"/api/support/{tid or self.tid}").raise_for_status().json()

    def schedule(self):
        call = self.post(
            self.agent,
            "safety/calls",
            ticket=self.tid,
            action="start",
            reason="support",
        )["call"]
        new = {"call": call, "street": "Сад", "slot": s.now() + 600}
        path = f"line-support/{self.tid}/visit"
        self.assertEqual(self.agent.post("/api/" + path, json=new).status_code, 409)
        self.post(
            self.b, "safety/calls", ticket=self.tid, action="acknowledge", call=call
        )
        self.assertEqual(
            self.agent.post(
                "/api/" + path, json={**new, "street": "Садовая 14"}
            ).status_code,
            422,
        )
        self.assertEqual(self.b.post("/api/" + path, json=new).status_code, 403)
        return self.post(self.agent, path, **new)["code"], new

    def test_visit_requires_customer_and_fresh_number_and_never_moves_money(self):
        original = self.b.get("/api/state").json()["balance"]
        code, new = self.schedule()
        appointment = self.detail(self.b)["line"]["visit"]
        self.assertEqual(appointment["street_mask"], "Сад•••, д. ••")
        check = f"line-support/{self.tid}/check"
        confirm = {"code": code, "action": "confirm"}
        for user, status in [(self.a, 404), (self.agent, 403)]:
            self.assertEqual(
                user.post("/api/" + check, json=confirm).status_code, status
            )
        self.post(self.b, check, **confirm)
        self.assertTrue(self.detail(self.agent)["line"]["visit"]["confirmed"])
        new["slot"] += 1800
        replacement = self.post(
            self.agent, f"line-support/{self.tid}/visit", previous=code, **new
        )["code"]
        self.assertNotEqual(code, replacement)
        self.assertIsNone(self.detail(self.b)["line"]["visit"]["confirmed"])
        self.assertEqual(self.b.post("/api/" + check, json=confirm).status_code, 409)
        self.assertEqual(
            self.agent.post(
                f"/api/line-support/{self.tid}/visit", json={**new, "previous": code}
            ).status_code,
            409,
        )
        self.post(self.b, check, action="revoke", code=replacement)
        self.assertEqual(
            self.b.post(
                "/api/" + check, json={**confirm, "code": replacement}
            ).status_code,
            409,
        )
        self.assertEqual(
            self.agent.post(
                f"/api/line-support/{self.tid}/visit",
                json={**new, "previous": replacement},
            ).status_code,
            409,
        )
        self.assertEqual(self.b.get("/api/line-support/visits").json(), [])
        self.assertEqual(self.b.get("/api/state").json()["balance"], original)

    def test_expiry_and_operator_revocation(self):
        code, new = self.schedule()
        self.assertEqual(
            self.b.get("/api/line-support/visits").json()[0]["ticket"], self.tid
        )
        with patch.object(s, "now", return_value=new["slot"] + line_support.WINDOW):
            self.assertFalse(self.detail(self.b)["line"]["visit"]["active"])
            self.assertEqual(
                self.b.post(
                    f"/api/line-support/{self.tid}/check",
                    json={"code": code, "action": "confirm"},
                ).status_code,
                409,
            )
        with s.db(True) as c:
            controls.change(c, "agent", "agent", "payment", False)
        self.assertTrue(self.detail(self.b)["line"]["visit"]["revoked"])

    def test_restored_snapshot_has_no_active_visit(self):
        self.schedule()
        with s.db(True) as c:
            line_support.sanitize(c)
            line_support.sanitize(c)
        self.assertFalse(self.detail(self.b)["line"]["visit"]["active"])

    def test_last_open_case_remains_available_for_node_recovery(self):
        result = self.post(
            self.agent,
            f"line-support/{self.tid}/outage",
            node="NW-5",
            expected=s.now() + 600,
        )
        path = f"/api/support/{self.tid}"
        for actor in (self.agent, self.b):
            self.assertEqual(actor.post(path + "/close").status_code, 409)
        self.assertEqual(
            self.agent.post(
                path + "/route", json={"revision": 1, "topic": "identity"}
            ).status_code,
            409,
        )
        second = self.assign(self.a)
        self.post(self.agent, f"line-support/{second}/link", **result)
        self.post(self.b, f"support/{self.tid}/close")
        self.assertEqual(self.a.post(f"/api/support/{second}/close").status_code, 409)
        self.post(self.agent, f"line-support/{second}/restore", **result)
        self.post(self.a, f"support/{second}/close")
        self.assertTrue(self.detail(self.b)["line"]["incident"]["restored"])

    def test_delayed_outage_form_cannot_reopen_a_recovered_node(self):
        path = f"line-support/{self.tid}/outage"
        form = {"node": "NW-4", "expected": s.now() + 600}
        result = self.post(self.agent, path, **form)
        self.post(self.agent, f"line-support/{self.tid}/restore", **result)
        self.assertEqual(self.agent.post("/api/" + path, json=form).status_code, 409)
        new = self.post(self.agent, path, **form, previous=result["incident"])
        self.assertNotEqual(new, result)
        self.post(self.agent, f"line-support/{self.tid}/restore", **new)
        second = self.assign(self.a)
        other = self.post(self.agent, f"line-support/{second}/outage", **form)
        link = f"line-support/{self.tid}/link"
        self.assertEqual(
            self.agent.post(
                "/api/" + link, json={**other, "previous": result["incident"]}
            ).status_code,
            409,
        )
        self.post(self.agent, link, **other, previous=new["incident"])
        self.assertEqual(
            self.detail(self.b)["line"]["incident"]["id"], other["incident"]
        )

    def test_staff_network_covers_the_ticket_without_locking_the_owner_out(self):
        path = f"/api/support/{self.tid}"
        self.post(
            self.b,
            f"support/{self.tid}/documents",
            kind="request",
            text="Личная заявка",
            preview=False,
        )
        with patch.dict(os.environ, BANK_STAFF_NETWORKS="192.0.2.0/24"):
            for suffix in ("", "/documents/request/1"):
                self.assertEqual(self.agent.get(path + suffix).status_code, 403)
                self.assertEqual(self.b.get(path + suffix).status_code, 200)
            for action, doc in (
                ("reply", {"body": "Ответ"}),
                ("route", {"topic": "payment", "revision": 1}),
                ("close", {}),
            ):
                self.assertEqual(
                    self.agent.post(f"{path}/{action}", json=doc).status_code, 403
                )
            desk = self.agent.get("/api/desk").raise_for_status().json()
            for key in ("queue", "agents", "teams"):
                self.assertEqual(desk[key], [])
            self.post(self.b, f"support/{self.tid}/reply", body="Вопрос")
            self.post(self.b, f"support/{self.tid}/close")

    def test_outage_distinct_customer_status_and_current_instruction(self):
        second = self.assign(self.a)
        path = f"line-support/{self.tid}/outage"
        eta = s.now() + 3600
        outage = {"node": "nw-14", "expected": eta}
        with patch.dict(os.environ, BANK_STAFF_NETWORKS="192.0.2.0/24"):
            self.assertEqual(
                self.agent.post("/api/" + path, json=outage).status_code, 403
            )
        self.assertEqual(self.b.post("/api/" + path, json=outage).status_code, 403)
        result = self.post(self.agent, path, **outage)
        self.assertEqual(self.agent.post("/api/" + path, json=outage).status_code, 409)
        # No cross-link restore without an explicit association.
        self.assertEqual(
            self.agent.post(
                f"/api/line-support/{second}/restore", json=result
            ).status_code,
            409,
        )
        for _ in range(2):
            self.post(self.agent, f"line-support/{second}/link", **result)
        source = self.detail(self.agent)["draft_source"]
        self.assertEqual(source["source"], "outage")
        self.assertIn("редакция 1", self.agent.get(source["url"]).text)
        self.assertEqual(self.b.get(source["url"]).status_code, 403)
        self.assertEqual(self.a.get(source["url"]).status_code, 404)
        self.assertNotIn("active", self.detail(self.b)["line"])
        self.post(self.agent, f"line-support/{second}/restore", **result)
        for client, tid in [(self.a, second), (self.b, self.tid)]:
            ticket = self.detail(client, tid)
            self.assertEqual(ticket["line"]["incident"]["expected"], eta)
            self.assertLess(ticket["line"]["incident"]["restored"], eta)
            self.assertIsNone(ticket["closed"])
        self.post(self.a, f"support/{second}/close")
        self.assertIsNone(self.detail(self.b)["closed"])
        self.post(self.b, f"support/{self.tid}/reply", body="Всё ещё нет сети")
        self.assertEqual(self.agent.get(source["url"]).status_code, 409)
        self.assertEqual(
            self.agent.post(
                f"/api/support/{self.tid}/reply",
                json={
                    "body": source["text"],
                    "guide_version": source["url"].rsplit("/", 1)[1],
                },
            ).status_code,
            409,
        )
        self.assertEqual(self.detail(self.agent)["draft_source"]["source"], "restored")

    def test_no_instruction_retains_operator_without_sending(self):
        self.post(
            self.agent,
            f"line-support/{self.tid}/outage",
            node="NW-4",
            expected=s.now() + 50,
        )
        previous = self.detail(self.b)["messages"]
        with patch.dict(line_support.GUIDES, clear=True):
            response = self.detail(self.agent)
            self.assertTrue(response["draft_source"]["manual"])
            self.assertIsNone(response["draft"])
            self.assertEqual(response["assignee"], "agent")
            self.assertFalse(response["closed"])
            self.assertIsNone(
                self.agent.get(f"/api/client/draft/{self.tid}?with_source=true").json()[
                    "draft"
                ]
            )
            self.assertEqual(self.detail(self.b)["messages"], previous)

    def test_payment_ticket_reference_scoped_and_merge_safe(self):
        with s.db(True) as c:
            tid = line_support.open_ticket(c, "client", "NET-1")
            self.assertEqual(tid, line_support.open_ticket(c, "client", "NET-1"))
            self.assertNotEqual(tid, line_support.open_ticket(c, "owner", "NET-1"))
        self.post(
            self.agent,
            f"support/{tid}/route",
            agent="agent",
            topic="payment",
            revision=0,
        )
        result = self.detail(self.agent, tid)
        self.assertEqual(result["line"]["reference"], "NET-1")
        self.assertEqual(
            sum(m["body"].startswith("Оплата зачислена") for m in result["messages"]), 1
        )
        self.assertEqual(result["draft_source"]["source"], "waiting")
        self.assertEqual(self.a.get(f"/api/support/{tid}").status_code, 404)
        self.assertEqual(
            self.b.post(
                f"/api/support/{self.tid}/merge", json={"source": tid}
            ).status_code,
            409,
        )

    def test_recheck_uses_current_line_status_after_credit(self):
        bill = self.post(
            self.b,
            "internet/connect",
            address=next(iter(internet.HOUSES)),
            plan="bay",
            revision=0,
        )
        self.post(self.b, "internet/demo-line", bill=bill["id"], online=False)
        result = self.post(
            self.b,
            "internet/demo-credit",
            bill=bill["id"],
            amount=125000,
            expected=125000,
        )
        tid = result["ticket"]
        self.post(
            self.agent,
            f"support/{tid}/route",
            agent="agent",
            topic="payment",
            revision=0,
        )
        details = self.detail(self.agent, tid)
        self.assertTrue(details["line"]["next_check"])
        self.assertEqual(details["draft_source"]["source"], "waiting")
        self.post(self.b, "internet/demo-line", bill=bill["id"], online=True)
        current = self.detail(self.agent, tid)
        self.assertTrue(current["line"]["line_restored"])
        self.assertIsNone(current["line"]["next_check"])
        self.assertIsNone(current["closed"])
        self.assertEqual(current["draft_source"]["source"], "online")
        self.assertEqual(
            self.agent.get(details["draft_source"]["url"]).status_code, 409
        )
