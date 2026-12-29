"""Workcase permissions, lifecycle, and isolation from money movement."""

from concurrent.futures import ThreadPoolExecutor
from itertools import pairwise
from unittest.mock import patch

from test_release import Lab, uid

import controls
import store as s
import workcases


class Cases(Lab):
    def setUp(self):
        super().setUp()
        self.agent = self.add(
            "agent", False, "agent/general", "agent/payment", "agent/identity"
        )

    def get(self, user, cid):
        return user.get(f"/api/workcases/{cid}").raise_for_status().json()

    def queue(self, user):
        return user.get("/api/workcases").raise_for_status().json()

    def start(self, kind, topic, **fields):
        fields.setdefault("agent", "agent")
        res = self.post(self.b, "workcases", kind=kind, topic=topic, **fields)
        return res["id"]

    def change(self, user, cid, action, **fields):
        revision = self.get(user, cid)["revision"]
        return self.post(
            user, f"workcases/{cid}", action=action, revision=revision, **fields
        )

    def reject(self, user, cid, action, status, revision=None, **fields):
        if revision is None:
            revision = self.get(user, cid)["revision"]
        resp = user.post(
            f"/api/workcases/{cid}",
            json=dict(revision=revision, action=action, **fields),
        )
        self.assertEqual(resp.status_code, status, resp.text)

    def test_linked_support_handoff_and_same_number(self):
        second = self.add("second", False, "agent/payment")
        foreign = self.queue(self.a)["operations"][0]["tx"]
        tx = self.queue(self.b)["operations"][0]["tx"]
        fields = {
            "kind": "support",
            "topic": "receipt",
            "tx": foreign,
            "channel": "chat",
        }
        self.assertEqual(self.b.post("/api/workcases", json=fields).status_code, 404)
        fields.update(tx=tx, agent="agent")
        cid = self.start(**fields)
        before = self.get(self.b, cid)
        self.assertEqual(
            self.post(self.b, "workcases", **fields), {"id": cid, "existing": True}
        )
        self.assertEqual(self.queue(second)["items"], [])
        self.assertEqual(second.get(f"/api/workcases/{cid}").status_code, 404)
        self.reject(second, cid, "accept", 404, revision=0)
        self.reject(self.b, cid, "accept", 403)
        self.change(self.agent, cid, "accept")
        self.change(self.b, cid, "channel", channel="phone")
        self.change(self.agent, cid, "assign", agent="second")
        after = self.get(second, cid)
        self.assertNotIn(tx, str(after))
        self.assertNotIn("amount", str(after))
        self.assertNotIn("client", str(after))
        self.assertEqual(after["channel"], "phone")
        self.assertEqual(after["due"], before["due"])
        self.assertEqual(after["state"], "open")
        self.assertEqual(
            [e["action"] for e in after["events"]],
            ["create", "accept", "channel", "assign"],
        )
        self.assertEqual(self.agent.get(f"/api/workcases/{cid}").status_code, 404)
        self.reject(self.agent, cid, "close", 404, revision=3, reason="checked")
        self.change(second, cid, "accept")
        self.change(second, cid, "close", reason="checked")
        self.reject(second, cid, "reopen", 403, reason="failed")

    def test_diagnostic_only_own_ledger_and_controlled_values(self):
        tx = self.queue(self.b)["operations"][0]["tx"]
        cid = self.start("diagnostic", "display", tx=tx, channel="office")
        item = self.get(self.agent, cid)
        self.assertEqual(item["tip"][0], "DEMO-03")
        self.assertNotIn(tx, str(item))
        self.assertNotIn("amount", str(item))
        self.assertNotIn("counterparty", str(item))
        self.reject(self.agent, cid, "accept", 422, password="test-secret")
        self.reject(self.b, cid, "channel", 400, channel="test-secret")
        self.reject(self.agent, cid, "accept", 400, agent="test-secret")
        self.assertNotIn("test-secret", str(self.get(self.agent, cid)))
        with s.db() as c:
            audit = str([dict(r) for r in c.execute("SELECT * FROM audit")])
            for token in (tx, "test-secret", self.b.cookies.get(s.COOKIE)):
                self.assertNotIn(token, audit)

    def test_missing_profile_recheck_is_independent_of_transfer(self):
        with s.db(True) as c:
            c.execute(
                "INSERT INTO holds(id,owner,recipient,amount,note,ready,expires,state) "
                "VALUES(?, 'client','owner', 42,'demo',?,?,'waiting')",
                (uid(), s.now(), s.now() + 60),
            )
            before = [tuple(r) for r in c.execute("SELECT * FROM ledger")]
        cid = self.start("profile", "initial", checks=["identity"])
        item = self.get(self.agent, cid)
        self.assertEqual(item["state"], "returned")
        self.assertEqual(item["events"][0]["reason"], "incomplete")
        self.assertEqual(len(item["missing"]), 2)
        self.reject(self.agent, cid, "accept", 403)
        self.reject(self.b, cid, "amend", 400, checks=["purpose"])
        checks = ["purpose", "identity", "source"]
        self.change(self.b, cid, "amend", checks=checks)
        self.change(self.agent, cid, "accept")
        self.reject(self.agent, cid, "send_back", 400)
        self.change(self.agent, cid, "send_back", reason="mismatch")
        self.change(self.b, cid, "amend", checks=checks)
        self.change(self.agent, cid, "accept")
        self.change(self.agent, cid, "close", reason="verified")
        self.assertEqual(self.get(self.b, cid)["result"], "verified")
        with s.db() as c:
            self.assertEqual(
                c.execute("SELECT state FROM holds").fetchone()[0], "waiting"
            )
            self.assertEqual(
                before, [tuple(r) for r in c.execute("SELECT * FROM ledger")]
            )

    def test_expired_mortgage_must_be_replaced(self):
        now = s.now()
        checks = ["application", "property", "income"]
        expired = {
            "kind": "mortgage",
            "topic": "flat",
            "checks": checks,
            "valid_until": now - 1,
        }
        self.assertEqual(self.b.post("/api/workcases", json=expired).status_code, 409)
        cid = self.start("mortgage", "flat", checks=checks, valid_until=now + 60)
        self.change(self.agent, cid, "accept")
        with patch.object(s, "now", return_value=now + 60):
            self.reject(self.agent, cid, "close", 409, reason="complete")
            self.change(self.agent, cid, "send_back", reason="expired")
            self.reject(self.b, cid, "amend", 409, checks=checks, valid_until=now + 60)
            self.change(self.b, cid, "amend", checks=checks, valid_until=now + 120)
            self.change(self.agent, cid, "accept")
            self.change(self.agent, cid, "close", reason="complete")
            self.assertEqual(self.get(self.b, cid)["missing"], [])

    def test_slot_move_release_cancel_and_racing_issue(self):
        slot = (s.now() // 1800 + 2) * 1800
        cid = self.start("meeting", "visit", slot=slot)
        new = {"kind": "meeting", "topic": "visit", "agent": "agent", "slot": slot}
        self.assertEqual(self.a.post("/api/workcases", json=new).status_code, 409)
        self.change(self.b, cid, "reschedule", slot=slot + 1800)
        other = self.post(self.a, "workcases", **new)["id"]
        self.reject(self.b, cid, "reschedule", 409, slot=slot)
        self.assertEqual(self.get(self.b, cid)["slot"], slot + 1800)
        self.reject(self.a, other, "cancel", 400)
        self.change(self.a, other, "cancel", reason="changed")
        self.reject(self.agent, other, "accept", 403)
        self.change(self.b, cid, "reschedule", slot=slot)
        self.change(self.agent, cid, "accept")
        self.reject(self.agent, cid, "issue", 409)
        extra = self.session("agent")
        with patch.object(s, "now", return_value=slot + 1):
            self.reject(self.agent, cid, "issue", 400, checks=["identity"])
            self.reject(self.b, cid, "issue", 403)
            body = {
                "revision": self.get(self.b, cid)["revision"],
                "action": "issue",
                "checks": ["identity", "package", "signed"],
            }

            def issue(client):
                return client.post(f"/api/workcases/{cid}", json=body).status_code

            with ThreadPoolExecutor(2) as pool:
                self.assertEqual(
                    sorted(pool.map(issue, (extra, self.agent))), [200, 409]
                )
            self.reject(self.agent, cid, "issue", 403, checks=body["checks"])
        with s.db() as c:
            self.assertEqual(
                c.execute("SELECT count(*) FROM workcase_issues").fetchone()[0], 1
            )
            self.assertEqual(c.execute("SELECT count(*) FROM ledger").fetchone()[0], 3)

    def test_incident_fix_verify_reopen_and_readonly_audit(self):
        auditor = self.add("audit", False, "auditor", "agent/general")
        cid = self.start("incident", "access")
        self.reject(self.b, cid, "cancel", 403, reason="changed")
        self.change(self.agent, cid, "accept")
        self.reject(self.b, cid, "fix", 403, reason="corrected")
        self.reject(self.agent, cid, "close", 403, reason="corrected")
        self.reject(self.agent, cid, "verify", 403)
        self.change(self.agent, cid, "fix", reason="corrected")
        self.reject(self.b, cid, "verify", 403)
        self.change(self.agent, cid, "verify")
        self.change(self.b, cid, "reopen", reason="recurred")
        before = self.get(auditor, cid)
        self.assertEqual(before["actions"], [])
        self.assertNotIn("client", str(before))
        self.assertEqual(before["events"][0]["actor"], "Заявитель")
        self.assertEqual(before["events"][1]["actor"], "Сотрудник № 1")
        self.assertEqual(before["events"][-3]["reason"], "corrected")
        self.assertEqual(before["events"][-2]["state"], "closed")
        self.reject(auditor, cid, "accept", 403)
        self.assertEqual(
            auditor.post(
                "/api/workcases", json={"kind": "task", "topic": "report"}
            ).status_code,
            403,
        )
        self.change(self.agent, cid, "accept")
        self.change(self.agent, cid, "fix", reason="restored")
        self.change(self.agent, cid, "verify")
        self.assertEqual(self.get(auditor, cid)["events"][:5], before["events"])

    def test_consent_is_explicit_and_can_be_withdrawn(self):
        cid = self.start("consult", "card")
        self.change(self.agent, cid, "accept")
        callback = s.now() + 7200
        self.reject(
            self.agent, cid, "close", 409, reason="interested", followup=callback
        )
        self.reject(self.agent, cid, "close", 422, reason="interested", consent=True)
        self.change(self.agent, cid, "close", reason="explained")
        cid = self.start("consult", "card", consent=True)
        self.change(self.agent, cid, "accept")
        self.reject(self.agent, cid, "close", 409, reason="declined", followup=callback)
        self.change(self.agent, cid, "close", reason="interested", followup=callback)
        self.assertEqual(self.get(self.b, cid)["followup"], callback)
        self.change(self.b, cid, "withdraw")
        self.assertIsNone(self.get(self.agent, cid)["followup"])
        self.reject(self.agent, cid, "reopen", 403)

    def test_document_single_receipt_and_revocation(self):
        cid = self.start("document", "act")
        self.reject(self.b, cid, "receive", 403)
        self.reject(self.agent, cid, "assign", 403, agent="owner")
        with s.db(True) as c:
            controls.change(c, "agent", "agent", "general", False)
        old = self.session("agent")
        self.assertEqual(old.get(f"/api/workcases/{cid}").status_code, 404)
        self.reject(old, cid, "receive", 404, revision=0)
        second = self.add("operator", False, "agent/general")
        self.change(self.b, cid, "assign", agent="operator")
        self.assertEqual(self.get(second, cid)["owner"], "client")
        self.change(second, cid, "receive")
        self.reject(second, cid, "receive", 403)
        history = self.get(self.b, cid)["events"]
        self.assertEqual(history[0]["actor"], "client")
        self.assertEqual(history[-1]["actor"], "operator")
        self.assertEqual(sum(e["action"] == "receive" for e in history), 1)

    def test_task_deadline_scope_and_stale_revision(self):
        second = self.add("second", False, "agent/general")
        s.account("training", uid(), example=True)
        with s.db(True) as c:
            controls.change(c, "training", "agent", "general")
        deadline = s.now() + 60
        cid = self.start("task", "report", due=deadline, agent="")
        self.reject(self.b, cid, "assign", 400, agent="training")
        self.reject(self.b, cid, "assign", 400, agent="client")
        self.change(self.b, cid, "assign", agent="agent")
        self.reject(self.agent, cid, "accept", 409, revision=0)
        self.change(self.agent, cid, "assign", agent="second")
        with patch.object(s, "now", return_value=deadline + 1):
            item = self.queue(second)["items"][0]
            self.assertTrue(item["overdue"])
            self.assertEqual(item["due"], deadline)
            self.change(second, cid, "accept")
            self.change(second, cid, "close", reason="done")
            self.assertFalse(self.get(self.b, cid)["overdue"])

    def test_equipment_result_and_downtime(self):
        cid = self.start("equipment", "atm")
        created = self.get(self.b, cid)["created"]
        self.change(self.agent, cid, "accept")
        self.reject(self.agent, cid, "close", 400)
        self.reject(self.agent, cid, "close", 400, reason="other")
        with patch.object(s, "now", return_value=created + 480):
            self.change(self.agent, cid, "close", reason="repaired")
        self.assertEqual(self.get(self.b, cid)["downtime"], 480)
        self.assertEqual(set(workcases.STATES), set(workcases.TRANSITIONS))

    def test_operator_may_not_change_team_or_read_other_contour(self):
        other = self.add("other", False, "agent/payment")
        s.account("outside", uid(), example=True)
        with s.db(True) as c:
            controls.change(c, "outside", "auditor")
        outsider = self.session("outside")
        cid = self.start("profile", "initial")
        self.assertEqual(outsider.get(f"/api/workcases/{cid}").status_code, 404)
        self.assertEqual(self.queue(outsider)["items"], [])
        self.reject(self.b, cid, "assign", 400, agent="other")
        self.assertEqual(other.get(f"/api/workcases/{cid}").status_code, 404)
        self.reject(self.b, cid, "amend", 400, checks=["income", "identity"])
        self.reject(self.b, cid, "amend", 400, checks=["purpose", "purpose"])
        self.reject(self.b, cid, "assign", 422, team="payment", agent="other")
        self.assertEqual(
            self.b.get("/api/workcases/999999999999999999999").status_code, 422
        )

    def test_operator_conflict_does_not_replace_the_previous_reservation(self):
        slot = (s.now() // 1800 + 2) * 1800
        other = self.add("other", False, "agent/general")
        self.start("meeting", "visit", slot=slot)
        cid = self.post(
            self.a,
            "workcases",
            kind="meeting",
            topic="office",
            slot=slot,
            agent="other",
        )["id"]
        self.reject(self.a, cid, "assign", 409, agent="agent")
        item = self.get(other, cid)
        self.assertEqual(item["agent"], "other")
        self.assertEqual(item["revision"], 0)
        self.assertEqual(len(item["events"]), 1)
        self.change(other, cid, "accept")
        with patch.object(s, "now", return_value=slot + 1800):
            self.reject(
                other, cid, "issue", 409, checks=["identity", "package", "signed"]
            )
            self.assertTrue(self.get(other, cid)["overdue"])

    def test_consented_reminder_can_only_be_completed_once(self):
        cid = self.start("consult", "service", consent=True)
        self.change(self.agent, cid, "accept")
        self.change(
            self.agent, cid, "close", reason="interested", followup=s.now() + 600
        )
        self.reject(self.b, cid, "contacted", 403)
        self.change(self.agent, cid, "contacted")
        self.reject(self.agent, cid, "contacted", 403)
        item = self.get(self.b, cid)
        self.assertIsNone(item["followup"])
        self.assertEqual(item["state"], "closed")
        self.assertEqual(item["events"][-1]["action"], "contacted")

    def test_every_state_and_edge_in_the_published_map(self):
        # Drive actual actions, then compare persisted state history to the map
        # exposed to clients. Same-state events such as a channel change are not edges.
        other = self.add("other", False, "agent/general")
        ids = []

        def create(*args, **fields):
            cid = self.start(*args, **fields)
            ids.append(cid)
            return cid

        for accepted in (False, True):
            cid = create("consult", "card")
            if accepted:
                self.change(self.agent, cid, "accept")
            self.change(self.b, cid, "cancel", reason="changed")
            self.reject(self.agent, cid, "accept", 403)
        cid = create("document", "act")
        self.change(self.agent, cid, "receive")
        self.reject(self.agent, cid, "accept", 403)
        self.reject(self.agent, cid, "reopen", 403, reason="failed")
        cid = create("profile", "initial", checks=["identity", "purpose", "source"])
        self.change(self.agent, cid, "accept")
        self.change(self.agent, cid, "send_back", reason="mismatch")
        self.change(self.b, cid, "amend", checks=["identity", "purpose", "source"])
        self.change(self.agent, cid, "accept")
        self.change(self.agent, cid, "send_back", reason="mismatch")
        self.change(self.b, cid, "cancel", reason="changed")
        cid = create("equipment", "atm")
        self.change(self.agent, cid, "accept")
        self.change(self.agent, cid, "assign", agent="other")
        self.change(other, cid, "accept")
        self.change(other, cid, "close", reason="repaired")
        cid = create("incident", "access")
        for action in ("reopen", "verify"):
            self.change(self.agent, cid, "accept")
            self.change(self.agent, cid, "fix", reason="corrected")
            self.change(
                self.agent,
                cid,
                action,
                **({"reason": "failed"} if action == "reopen" else {}),
            )
        self.change(self.b, cid, "reopen", reason="recurred")
        actual = {}
        for cid in ids:
            states = [x["state"] for x in self.get(self.b, cid)["events"]]
            for state in states:
                actual.setdefault(state, set())
            for a, b in pairwise(states):
                if a != b:
                    actual[a].add(b)
        mapping = self.b.get("/api/validation").raise_for_status().json()
        self.assertEqual(set(actual), set(mapping["states"]))
        self.assertEqual(actual, {k: set(v) for k, v in mapping["transitions"].items()})
