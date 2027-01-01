"""Role boundaries, campaign attribution and browser/hold correlation."""

from unittest.mock import patch

from test_release import Lab, uid

import compare
import compare_ops as ops
import controls
import store as s

PATH = "/api/compare/ops"


class CompareOperations(Lab):
    def setUp(self):
        super().setUp()
        self.curator = self.add("curator", False, "manager")
        self.watch = self.add("watch", False, "ops")
        self.review = {
            "provider": "lima",
            "merchant": "owner",
            "approved": True,
            "tariff": compare.TARIFF,
        }
        self.creative = {
            "title": "Полярное лето",
            "material": "Подберите условия",
            "cost": 13001,
            "ends": ops.today().isoformat(),
            "request_id": uid().replace("-", ""),
            "approved": True,
        }

    def submit(self, action, payload):
        return self.post(self.curator, "compare/ops/" + action, **payload)

    def connect(self):
        account = {"provider": "lima", **self.submit("review", self.review)}
        self.submit("probe", account)
        return account

    def publish(self):
        return self.submit("campaign", {**self.connect(), **self.creative})["code"]

    def report(self, user):
        return user.get(PATH).raise_for_status().json()

    def test_capabilities_and_privacy(self):
        self.assertEqual(self.b.get(PATH).status_code, 403)
        self.assertEqual(self.a.get(PATH + "/pulse").status_code, 403)
        self.assertEqual(self.curator.get(PATH + "/pulse").status_code, 403)
        self.assertEqual(set(self.report(self.watch)), {"monitor"})
        for user in (self.b, self.a, self.watch):
            self.assertEqual(
                user.post(PATH + "/review", json=self.review).status_code, 403
            )
        self.publish()
        self.assertEqual(self.report(self.add("other", True)), {"campaigns": []})
        self.assertEqual(
            set(self.report(self.a)["campaigns"][0]),
            {"code", "provider", "title", "material", "ends", "live", "provider_title"},
        )
        with s.db(True) as c:
            controls.change(c, "curator", "manager", grant=False)
        self.assertEqual(self.curator.get(PATH).status_code, 401)
        self.assertEqual(self.session("curator").get(PATH).status_code, 403)
        with s.db() as c:
            self.assertEqual(ops.active(c), [])

    def test_regrant_requires_new_partner_onboarding(self):
        self.publish()
        with s.db(True) as c:
            controls.change(c, "owner", "merchant", grant=False)
            controls.change(c, "owner", "merchant")
            self.assertEqual(ops.active(c), [])
        self.assertEqual(self.report(self.session("owner")), {"campaigns": []})

    def test_steps_revision_consent_and_idempotency(self):
        for delta in [
            {"merchant": "client"},
            {"tariff": "expired"},
            {"approved": False},
            {"approved": 1},
        ]:
            self.assertGreaterEqual(
                self.curator.post(
                    PATH + "/review", json={**self.review, **delta}
                ).status_code,
                400,
            )
        p = {"provider": "lima", **self.submit("review", self.review)}
        campaign = {**p, **self.creative}
        self.assertEqual(
            self.curator.post(PATH + "/campaign", json=campaign).status_code, 409
        )
        first = self.submit("probe", p)
        self.assertEqual(first, self.submit("probe", p))
        self.assertGreater(first["total"], 10_000_000)
        for delta in [
            {"approved": False},
            {"cost": -50},
            {"ends": "2025-02-30"},
            {"ends": "2020-01-01"},
        ]:
            self.assertGreaterEqual(
                self.curator.post(
                    PATH + "/campaign", json={**campaign, **delta}
                ).status_code,
                400,
            )
        saved = self.submit("campaign", campaign)
        self.assertEqual(saved, self.submit("campaign", campaign))
        self.assertEqual(
            self.curator.post(
                PATH + "/campaign", json={**campaign, "title": "Другая"}
            ).status_code,
            409,
        )
        with s.db() as c:
            self.assertEqual(
                set(ops.active(c)[0]), {"code", "provider", "title", "material", "ends"}
            )
            self.assertEqual(
                c.execute("SELECT count(*) FROM compare_choices").fetchone()[0], 0
            )
            self.assertEqual(c.execute("SELECT count(*) FROM bills").fetchone()[0], 0)
        self.submit("stop", saved)
        with s.db() as c:
            self.assertEqual(ops.active(c), [])
        self.submit("disconnect", p)
        self.assertEqual(self.report(self.a)["campaigns"], [])
        self.connect()
        self.assertEqual(self.curator.post(PATH + "/probe", json=p).status_code, 409)

    def test_inactive_source_and_revoked_permission(self):
        code = self.publish()
        self.submit("stop", {"code": code})
        self.start(self.b, code)
        self.assertEqual(
            self.report(self.curator)["campaigns"][0]["metrics"]["acquired"], 0
        )
        with s.db() as c:
            self.assertEqual(
                c.execute("SELECT source FROM compare_sessions").fetchone()[0], "direct"
            )
        with patch.object(s, "now", return_value=s.now() + 301):
            self.assertEqual(
                self.curator.post(
                    PATH + "/review", json={**self.review, "provider": "north"}
                ).status_code,
                428,
            )

    def test_automatic_expiry_and_tariff_change(self):
        self.publish()
        with s.db() as c:
            self.assertEqual(len(ops.active(c)), 1)
            with patch.object(compare, "TARIFF", "replacement"):
                self.assertEqual(ops.active(c), [])
            with patch.object(s, "now", return_value=s.now() + ops.DAY):
                self.assertEqual(ops.active(c), [])

    def start(self, user, code="direct"):
        return self.post(
            user,
            "compare/start",
            event=uid().replace("-", ""),
            kind="loan",
            amount=10_000_000,
            months=12,
            campaign=code,
        )

    def test_first_touch_cost_and_complete_weeks_only(self):
        code = self.publish()
        start = s.now()
        with patch.object(s, "now", return_value=start):
            self.start(self.a)  # pre-existing user
            self.start(self.a, code)
            session = self.start(self.b, code)
            offer = next(x for x in session["offers"] if x["provider"] == "lima")
            self.post(
                self.b,
                "compare/choose",
                id=session["id"],
                provider="lima",
                extra=False,
                version=session["version"],
                total=offer["without"],
                consent=True,
            )
            self.start(self.b, code)
            self.assertNotIn("metrics", self.report(self.a)["campaigns"][0])
            self.start(self.curator, code)
        visible = self.report(self.a)["campaigns"][0]
        self.assertEqual(
            visible["metrics"], {"sessions": 4, "visitors": 3, "choices": 1}
        )
        manager = self.report(self.curator)
        self.assertNotIn("client", str(manager))
        stats = manager["campaigns"][0]["metrics"]
        self.assertEqual(stats["acquired"], 2)
        self.assertEqual(stats["cac"], 6501)
        self.assertEqual(stats["mature"], 0)
        with patch.object(s, "now", return_value=start + 30 * ops.DAY):
            self.start(self.session("client"))
        with patch.object(s, "now", return_value=start + 37 * ops.DAY):
            self.start(self.session("curator"))
            manager = self.report(self.session("curator"))
            stats = manager["campaigns"][0]["metrics"]
            self.assertEqual((stats["returned"], stats["mature"]), (1, 2))

    def test_browser_cookie_plus_hold_only_same_session_and_no_duplicate(self):
        credentials = {"name": "traveller", "password": uid()}
        s.account(credentials["name"], credentials["password"])
        one, two = self.session("traveller"), self.session("traveller")
        one.cookies.clear()
        two.cookies.clear()
        self.post(one, "login", **credentials)
        self.post(one, "login", **credentials)
        with s.db() as c:
            self.assertEqual(
                c.execute("SELECT count(*) FROM mc_changes").fetchone()[0], 0
            )
        self.post(two, "login", **credentials)
        request = {"recipient": "owner", "amount": 8_000_000, "key": uid()}
        first = self.post(one, "transfer", **request)
        self.post(one, "holds/" + first["hold"], action="cancel")
        self.post(two, "transfer", recipient="owner", amount=100, key=uid())
        self.assertEqual(self.report(self.watch)["monitor"]["signals"], [])
        request["key"] = uid()
        transfer = self.post(two, "transfer", **request)
        self.assertEqual(self.post(two, "transfer", **request), transfer)
        observed = self.report(self.watch)["monitor"]["signals"]
        self.assertEqual(len(observed), 1)
        self.assertEqual(set(observed[0]), {"at", "lag"})
        self.assertEqual(
            two.get("/api/state").json()["notices"][0]["kind"], "compare_device"
        )
        self.post(two, "holds/" + transfer["hold"], action="cancel")
        with patch.object(s, "now", return_value=s.now() + ops.WINDOW + 1):
            self.post(two, "transfer", **{**request, "key": uid()})
            self.assertEqual(self.report(self.watch)["monitor"]["signals"], observed)
        self.post(two, "logout")
        with s.db() as c:
            self.assertEqual(
                c.execute("SELECT count(*) FROM mc_changes").fetchone()[0], 0
            )

    def test_heartbeat_distinct_from_zero_holds(self):
        self.assertTrue(self.report(self.watch)["monitor"]["stale"])
        now = s.now()
        with patch.object(s, "now", return_value=now) as clock, s.db(True) as c:
            c.execute("INSERT OR REPLACE INTO heartbeat VALUES(1,?)", (now,))
            self.assertTrue(ops.status(c)["stale"])
            ops.maintenance(c)
            self.assertEqual(ops.status(c)["last"], now)
            self.assertFalse(ops.status(c)["stale"])
            clock.return_value = now + 180
            self.assertFalse(ops.status(c)["stale"])
            clock.return_value = now + 181
            self.assertTrue(ops.status(c)["stale"])
            c.execute("UPDATE heartbeat SET at=?", (s.now(),))
            self.assertTrue(ops.status(c)["stale"])
            ops.maintenance(c)
            self.assertFalse(ops.status(c)["stale"])
            self.assertEqual(ops.status(c)["signals"], [])
            self.assertEqual(
                c.execute("SELECT count(*) FROM mc_signals").fetchone()[0], 1
            )
