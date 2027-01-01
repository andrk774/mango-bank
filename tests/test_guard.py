"""Synthetic owner / client / helper. Never use payment gateways here."""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from test_release import Lab, uid

import recovery
import store as s


class TransferGuard(Lab):
    def pref(self, **kw):
        return self.post(
            self.a,
            "transfer-controls",
            version=self.a.get("/api/transfer-controls").json()["version"],
            **kw,
        )

    def draft(self, amount=40000, recipient="client"):
        return {"key": uid(), "amount": amount, "recipient": recipient}

    def invite(self):
        helper = self.add("third")
        self.post(self.a, "guardian", helper="third")
        self.post(helper, "helper/owner", action="accept")
        return helper

    def test_invalid_note_rejected_before_preview_hold_or_approval(self):
        self.invite()
        self.pref(helper_limit=20_000)
        for amount in (1_000, 40_000, 8_000_000):
            order = {**self.draft(amount), "note": "Запрос\tперевода"}
            for url in ("/api/transfer/preview", "/api/transfer"):
                with self.subTest(amount=amount, url=url):
                    self.assertEqual(self.a.post(url, json=order).status_code, 400)
        self.assertFalse(self.a.get("/api/holds").json()["items"])
        self.assertFalse(self.a.get("/api/guardian").json()["outgoing"])
        self.assertEqual(self.a.get("/api/state").json()["balance"], 10_000_000)

    def test_empty_note_is_optional_and_keeps_the_original_request_key(self):
        for note in ("", "   "):
            order = {**self.draft(), "note": note}
            preview = self.post(self.a, "transfer/preview", **order)
            order["expected"] = preview["expected"]
            tx = self.post(self.a, "transfer", **order)["tx"]
            self.assertEqual(self.post(self.a, "transfer", **order)["tx"], tx)
            with s.db() as c:
                self.assertEqual(
                    dict(c.execute("SELECT name,title FROM ledger WHERE tx=?", (tx,))),
                    {"owner": "client", "client": "owner"},
                )
        self.assertEqual(self.a.get("/api/state").json()["balance"], 9_920_000)

    def test_split_and_no_double_count(self):
        self.pref(minute=70000)
        one = self.draft()
        tx = self.post(self.a, "transfer", **one)["tx"]
        two = self.draft()
        x = self.post(self.a, "transfer/preview", **two)
        self.assertEqual(x["repeat"]["tx"], tx)
        self.assertIn("минут", x["warning"])
        self.assertTrue(x["pause"])
        pid = self.post(self.a, "transfer", **two)["hold"]
        self.assertEqual(self.post(self.a, "transfer", **two)["hold"], pid)
        settings = self.a.get("/api/transfer-controls").json()
        self.assertEqual((settings["pending"], settings["available"]), (40000, 9920000))
        self.post(self.a, "holds/" + pid, action="cancel")
        self.assertEqual(self.a.post("/api/transfer", json=two).status_code, 409)

    def test_daily_parallel_limit_and_approval(self):
        self.pref(daily=90000)
        with ThreadPoolExecutor(2) as pool:
            codes = list(
                pool.map(
                    lambda api: (
                        api.post("/api/transfer", json=self.draft(50000)).status_code
                    ),
                    [self.a, self.session("owner")],
                )
            )
        self.assertEqual(sorted(codes), [200, 409])
        helper = self.invite()
        self.pref(daily=100000)
        pid = self.post(self.a, "transfer", **self.draft(50000))["pending"]
        self.pref(daily=80000)
        self.assertEqual(
            helper.post("/api/guardian/" + pid, json={"decision": "allow"}).status_code,
            409,
        )
        self.assertEqual(self.a.get("/api/state").json()["balance"], 9950000)

    def test_lists_and_receipt(self):
        third = self.add("third")
        self.pref(only=True, allowed=["client"])
        for path in ("transfer", "transfer/preview"):
            self.assertEqual(
                self.a.post(
                    "/api/" + path, json=self.draft(recipient="third")
                ).status_code,
                409,
            )
        tx = self.post(self.a, "transfer", **self.draft())["tx"]
        for api, amt in ((self.a, -40000), (self.b, 40000)):
            data = api.get("/api/transfer-receipt/" + tx).json()
            self.assertEqual((data["tx"], data["amount"]), (tx, amt))
        self.assertEqual(third.get("/api/transfer-receipt/" + tx).status_code, 404)
        self.post(
            self.b,
            "transfer-controls",
            version=self.b.get("/api/transfer-controls").json()["version"],
            blocked=["owner"],
        )
        result = self.a.post("/api/transfer", json=self.draft())
        self.assertEqual(result.status_code, 409)
        self.assertNotIn("блок", result.text)

    def test_receipt_fields_for_both_parties_and_partial_return(self):
        s.account("guest", uid(), label="Учебный получатель")
        guest = self.session("guest")
        tx = self.post(
            self.a, "transfer", **self.draft(4000, "guest"), note="Личный комментарий"
        )["tx"]
        refund = self.post(guest, "transfer", **self.draft(125, "owner"), return_of=tx)[
            "tx"
        ]
        path = "/api/transfer-receipt/"
        for api, peer, label in (
            (self.a, "guest", "Учебный получатель"),
            (guest, "owner", "owner"),
        ):
            for operation in (tx, refund):
                r = api.get(path + operation).raise_for_status().json()
                self.assertEqual((r["counterparty"], r["label"]), (peer, label))
                self.assertEqual(r["fee"], 0)
                self.assertIs(r["is_return"], operation == refund)
                self.assertNotIn("Личный комментарий", str(r))
                self.assertNotIn("return_of", r)
                if operation == refund:
                    self.assertEqual(
                        r["pair"], {"tx": tx, "amount": 4000, "outstanding": 3875}
                    )
        self.assertEqual(guest.get(path + tx).json()["remaining"], 3875)
        self.assertEqual(self.b.get(path + refund).status_code, 404)
        guest.cookies.clear()
        self.assertEqual(guest.get(path + tx).status_code, 401)

    def test_consent_and_conflict_of_interest(self):
        self.post(self.a, "guardian", helper="client")
        self.assertEqual(
            self.a.post("/api/transfer", json=self.draft()).status_code, 409
        )
        self.assertFalse(self.b.get("/api/guardian").json()["incoming"])
        self.post(self.b, "helper/owner", action="accept")
        self.assertEqual(
            self.a.post("/api/transfer", json=self.draft()).status_code, 409
        )
        self.post(self.b, "helper/owner", action="leave")
        self.assertEqual(
            self.a.post("/api/transfer", json=self.draft()).status_code, 409
        )
        self.post(self.a, "guardian", helper="")
        self.assertIn("tx", self.post(self.a, "transfer", **self.draft()))

    def test_threshold_reason_and_history(self):
        helper = self.invite()
        self.pref(helper_limit=100000)
        self.assertIn("tx", self.post(self.a, "transfer", **self.draft(60000)))
        ids = [
            self.post(self.a, "transfer", **self.draft(60000))["pending"]
            for i in range(2)
        ]
        self.assertEqual(self.a.get("/api/transfer-controls").json()["pending"], 120000)
        self.post(helper, "guardian/" + ids[0], decision="deny", reason="recipient")
        x = self.a.get("/api/guardian").json()
        self.assertEqual(
            next(i for i in x["outgoing"] if i["id"] == ids[0])["reason"], "recipient"
        )
        self.assertEqual(len(helper.get("/api/guardian").json()["history"]), 1)
        self.assertEqual(self.b.get("/api/guardian").json()["history"], [])
        with s.db(True) as c:
            c.execute(
                "UPDATE confirmations SET at=0 WHERE session IN (SELECT hash FROM sessions WHERE name='third')"
            )
        self.assertEqual(
            helper.post(
                "/api/guardian/" + ids[1], json={"decision": "allow"}
            ).status_code,
            428,
        )
        self.post(self.session("third"), "guardian/" + ids[1], decision="allow")

    def test_typo_and_midnight(self):
        self.add("client1")
        self.pref(daily=50000)
        with patch.object(s, "now", return_value=s.now()):
            self.post(self.a, "transfer", **self.draft())
        x = self.post(self.a, "transfer/preview", **self.draft(1000, "client1"))
        self.assertIn("client", x["similar"])
        with patch.object(s, "now", return_value=s.now() + 86400):
            new = self.session("owner")
            self.assertIn("tx", self.post(new, "transfer", **self.draft()))

    def test_cooldown_and_restore(self):
        self.invite()
        self.pref(cooldown=True)
        self.post(self.a, "guardian", helper="")
        pid = self.post(self.a, "transfer", **self.draft(8000000))["hold"]
        with s.db() as c:
            self.assertGreater(
                c.execute("SELECT ready FROM holds WHERE id=?", (pid,)).fetchone()[0]
                - s.now(),
                600,
            )
        self.post(self.a, "guardian", helper="third")
        self.post(self.session("third"), "helper/owner", action="accept")
        path = recovery.snapshot("f.sqlite")
        recovery.restore(path, s.HOME / "result")
        with patch.object(s, "HOME", s.HOME / "result"), s.db() as c:
            self.assertEqual(
                c.execute(
                    "SELECT status FROM guard_consent WHERE owner='owner'"
                ).fetchone()[0],
                "invited",
            )

    def test_existing_hold_must_respect_new_cooldown(self):
        self.invite()
        self.pref(cooldown=True)
        order = self.draft(8_000_000)
        pid = self.post(self.a, "transfer", **order)["hold"]
        self.post(self.a, "guardian", helper="")
        start = s.now()
        with patch.object(s, "now", return_value=start + 61):
            self.assertEqual(
                self.a.post(
                    "/api/holds/" + pid, json={"action": "confirm"}
                ).status_code,
                409,
            )
            self.assertEqual(self.a.get("/api/transfer-controls").json()["spent"], 0)
        with patch.object(s, "now", return_value=start + 901):
            self.assertIn(
                "tx", self.post(self.session("owner"), "holds/" + pid, action="confirm")
            )

    def test_request_correction_reopens_only_as_new_draft(self):
        helper = self.invite()
        order = self.draft()
        pid = self.post(self.a, "transfer", **order)["pending"]
        self.post(helper, "guardian/" + pid, decision="review", reason="amount")
        self.assertEqual(self.a.post("/api/transfer", json=order).status_code, 409)
        self.assertEqual(
            helper.post("/api/guardian/" + pid, json={"decision": "allow"}).status_code,
            404,
        )
        changed = self.post(self.a, "transfer", **self.draft(50000))["pending"]
        self.assertNotEqual(changed, pid)
        self.assertEqual(self.a.get("/api/transfer-controls").json()["spent"], 0)
        self.post(helper, "guardian/" + changed, decision="allow")
        self.assertEqual(self.a.get("/api/transfer-controls").json()["spent"], 50000)

    def test_erase_incoming_note_and_partial_return(self):
        tx = self.post(self.a, "transfer", **self.draft(10000), note="Детали")["tx"]
        url = "transfer-receipt/" + tx
        self.assertEqual(
            self.a.post("/api/" + url + "/hide-note", json={}).status_code, 404
        )
        self.post(self.b, url + "/hide-note")
        with s.db() as c:
            rows = dict(c.execute("SELECT name,title FROM ledger WHERE tx=?", (tx,)))
            self.assertIn("Детали", rows["owner"])
            self.assertNotIn("Детали", rows["client"])
        order = dict(**self.draft(3000, "owner"), return_of=tx)
        x = self.post(self.b, "transfer", **order)
        self.assertEqual(self.post(self.b, "transfer", **order), x)
        self.assertEqual(self.b.get("/api/" + url).json()["remaining"], 7000)
        self.assertEqual(
            self.a.post(
                "/api/transfer", json=dict(**self.draft(), return_of=tx)
            ).status_code,
            409,
        )
        self.assertEqual(
            self.b.post(
                "/api/transfer", json=dict(**self.draft(7001, "owner"), return_of=tx)
            ).status_code,
            409,
        )
        helper = self.add("third")
        self.post(self.b, "guardian", helper="third")
        self.post(helper, "helper/client", action="accept")
        pending = [
            self.post(self.b, "transfer", **self.draft(7000, "owner"), return_of=tx)[
                "pending"
            ]
            for x in range(2)
        ]
        self.post(helper, "guardian/" + pending[0], decision="allow")
        self.assertEqual(
            helper.post(
                "/api/guardian/" + pending[1], json={"decision": "allow"}
            ).status_code,
            409,
        )
        self.assertEqual(self.b.get("/api/" + url).json()["remaining"], 0)

    def test_history_is_bound_to_consent_and_review_keeps_return(self):
        with patch.object(s, "now", return_value=s.now()):
            helper = self.invite()
            initial = self.post(self.b, "transfer", **self.draft(10000, "owner"))["tx"]
            order = dict(**self.draft(5000), return_of=initial)
            pid = self.post(self.a, "transfer", **order)["pending"]
            self.post(helper, "guardian/" + pid, decision="review")
            self.assertEqual(
                self.a.get("/api/guardian").json()["outgoing"][0]["return_of"], initial
            )
            self.assertEqual(len(helper.get("/api/guardian").json()["history"]), 1)
            self.post(self.a, "guardian", helper="")
            self.post(self.a, "guardian", helper="third")
            self.post(helper, "helper/owner", action="accept")
            self.assertEqual(helper.get("/api/guardian").json()["history"], [])
            order["key"] = uid()
            pid = self.post(self.a, "transfer", **order)["pending"]
            self.post(helper, "guardian/" + pid, decision="allow")
            self.assertEqual(len(helper.get("/api/guardian").json()["history"]), 1)
            self.assertEqual(
                self.a.get("/api/transfer-receipt/" + initial).json()["remaining"], 5000
            )

    def test_pause_expired_before_submit(self):
        self.pref(minute=70000)
        self.post(self.a, "transfer", **self.draft())
        second = self.draft()
        preview = self.post(self.a, "transfer/preview", **second)
        self.assertTrue(preview["pause"])
        with patch.object(s, "now", return_value=s.now() + 61):
            result = self.a.post(
                "/api/transfer", json=dict(second, expected=preview["expected"])
            )
            self.assertEqual(result.status_code, 409)
            self.assertEqual(
                self.a.get("/api/transfer-controls").json()["spent"], 40000
            )

    def test_stale_tabs_and_all_open_requests(self):
        version = self.a.get("/api/transfer-controls").json()["version"]
        self.pref(daily=30000, only=True, allowed=["client"])
        self.assertEqual(
            self.a.post(
                "/api/transfer-controls", json={"version": version, "minute": 70000}
            ).status_code,
            409,
        )
        self.assertTrue(self.a.get("/api/transfer-controls").json()["only"])
        self.invite()
        ids = [
            self.post(self.a, "transfer", **self.draft(100))["pending"]
            for i in range(31)
        ]
        self.assertEqual(
            set(ids),
            {row["id"] for row in self.a.get("/api/guardian").json()["outgoing"]},
        )
        self.post(self.a, "guardian/" + ids[0], decision="cancel")
        order = self.draft(100)
        preview = self.post(self.a, "transfer/preview", **order)
        self.post(self.a, "guardian", helper="")
        self.assertEqual(
            self.a.post(
                "/api/transfer", json=dict(order, expected=preview["expected"])
            ).status_code,
            409,
        )
        self.assertEqual(self.a.get("/api/transfer-controls").json()["spent"], 0)
