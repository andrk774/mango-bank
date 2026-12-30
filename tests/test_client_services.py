"""Isolated account, worker, clock and session tests for the client hub."""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from unittest.mock import patch

from test_release import Lab

import assistant
import client_services
import store as s


class ClientHub(Lab):
    def summary(self, client):
        return client.get("/api/client").raise_for_status().json()

    def test_separate_bank_permissions_revoke_and_expire(self):
        now = s.now()

        def consent(bank, scope, expires):
            self.post(
                self.a, "client/permission", bank=bank, scope=scope, expires=expires
            )

        for bank in ("north", "lake"):
            for scope in ("balance", "operations"):
                consent(bank, scope, now + 300 if bank == "lake" else now + 60)
        self.assertEqual(self.post(self.a, "client/sync")["updated"], 4)
        self.assertEqual(self.summary(self.b)["connections"], [])
        consent("north", "operations", 0)
        with patch.object(
            client_services, "sample", wraps=client_services.sample
        ) as read:
            self.assertEqual(self.post(self.a, "client/sync")["updated"], 3)
            self.assertNotIn(
                ("north", "operations"), [i.args for i in read.call_args_list]
            )
        with patch.object(s, "now", return_value=now + 60):
            active = self.summary(self.a)["connections"]
            self.assertEqual([x["bank"] for x in active], ["lake", "lake"])
            self.assertTrue(all(x["snapshot"] for x in active))
            self.assertEqual(self.post(self.a, "client/sync")["updated"], 2)

    def test_card_window_replay_and_late_credit(self):
        from datetime import UTC, datetime

        now = s.now()
        day = datetime.fromtimestamp(now, UTC).date().isoformat()
        tid = self.post(self.a, "client/trips", purpose="field", start=day, finish=day)[
            "trip"
        ]
        purchase = {
            "trip": tid,
            "amount": 42000,
            "event": "a" * 32,
            "category": "Топливо",
        }

        def send(**updates):
            return self.a.post("/api/client/trips/charge", json={**purchase, **updates})

        self.assertEqual(send(category="Участие").status_code, 403)
        self.assertEqual(
            self.b.post("/api/client/trips/charge", json=purchase).status_code, 404
        )
        with ThreadPoolExecutor(2) as executor:
            ids = list(
                executor.map(
                    lambda _: send().raise_for_status().json()["purchase"], range(2)
                )
            )
        self.assertEqual(ids[0], ids[1])
        self.assertEqual(send(amount=500).status_code, 409)
        self.assertEqual(self.summary(self.a)["trips"][0]["total"], 42000)
        with patch.object(s, "now", return_value=now + 86400):
            fresh = self.session("owner")
            self.assertEqual(
                fresh.post(
                    "/api/client/trips/charge", json={**purchase, "event": "c" * 32}
                ).status_code,
                409,
            )
            for _ in range(2):
                self.post(fresh, "client/trips/refund", trip=tid, purchase=ids[0])
            self.assertEqual(self.summary(fresh)["trips"][0]["total"], 0)
        self.a = self.session("owner")
        self.post(self.a, "client/trips/close", trip=tid)
        self.assertEqual(send(event="b" * 32).status_code, 409)
        self.assertEqual(self.summary(self.session("client"))["trips"], [])

    def assign(self):
        agent = self.add("operator", False, "agent/general")
        tid = self.post(self.a, "support", topic="general", body="Нужна консультация")[
            "id"
        ]
        self.post(
            agent,
            "support/" + str(tid) + "/route",
            agent="operator",
            topic="general",
            revision=0,
        )
        return agent, tid

    def test_allowlisted_draft_does_not_send(self):
        agent, tid = self.assign()
        other = self.post(
            self.b, "support", topic="general", body="Секрет другого клиента"
        )["id"]
        path = "/api/client/draft/"
        self.assertEqual(agent.get(path + str(other)).status_code, 404)
        self.assertEqual(self.a.get(path + str(tid)).status_code, 403)

        def state():
            return self.a.get(f"/api/support/{tid}").json()

        initial = state()
        with patch("support.draft", return_value="Черновик") as draft:
            self.assertEqual(
                agent.get(path + str(tid)).json(), {"ticket": tid, "draft": "Черновик"}
            )
            draft.assert_called_once_with("general", None)
        self.assertEqual(state(), initial)
        with patch.dict(os.environ, BANK_STAFF_NETWORKS="192.0.2.0/24"):
            self.assertEqual(agent.get(path + str(tid)).status_code, 403)

    def test_screen_consent_exact_allowlist_expiration_reassignment(self):
        agent, tid = self.assign()
        req = {"ticket": tid, "allow": True, "step": "send", "error": "NETWORK"}
        path = f"/api/client/screen/{tid}"
        for bad in ({"password": "secret"}, {"error": "123456"}, {"step": "1234"}):
            self.assertEqual(
                self.a.post("/api/client/screen", json={**req, **bad}).status_code, 422
            )
        self.assertEqual(self.b.post("/api/client/screen", json=req).status_code, 404)
        self.assertEqual(agent.post("/api/client/screen", json=req).status_code, 403)

        def share():
            return self.post(self.a, "client/screen", **req)["context"]

        ctx = share()
        self.assertEqual(set(ctx), {"step", "error", "expires"})
        self.assertEqual(agent.get(path).json()["context"], ctx)
        with patch.object(s, "now", return_value=ctx["expires"]):
            self.assertIsNone(agent.get(path).json()["context"])
        self.post(self.a, "client/screen", ticket=tid, allow=False)
        self.assertIsNone(agent.get(path).json()["context"])
        share()
        new = self.add("next", False, "agent/general")
        self.post(
            agent, f"support/{tid}/route", agent="next", topic="general", revision=1
        )
        self.assertIsNone(new.get(path).json()["context"])
        self.assertEqual(agent.get(path).status_code, 404)

    def test_tenant_quota_and_payment_isolation(self):
        b = self.add("second", True)
        started, release = Barrier(3), Event()

        def hold(c, n, *_):
            if n == "owner" and not release.is_set():
                started.wait(8)
                release.wait(8)
            return {"ok": True}

        def run(client):
            return client.post("/api/assistant", json={"q": "помощь"}).status_code

        with (
            patch.object(assistant, "answer", side_effect=hold),
            ThreadPoolExecutor(2) as pool,
        ):
            tasks = [pool.submit(run, self.a) for _ in range(2)]
            try:
                started.wait(8)
                self.assertEqual(run(self.a), 429)
                self.assertEqual(run(b), 200)
                self.assertTrue(self.bill())
            finally:
                release.set()
            self.assertEqual([t.result() for t in tasks], [200, 200])
            self.assertEqual(run(self.a), 200)
        with patch.dict(os.environ, BANK_ASSISTANT_ENABLED="0"):
            self.assertEqual(run(self.a), 503)
            self.assertTrue(self.bill())

    def test_offer_time_approval_channels_and_preserved_link(self):
        manager = self.add("editor", False, "manager", "ops")
        reviewer = self.add("checker", False, "ops")
        now = s.now()

        def new(title):
            return self.post(
                manager,
                "client/offers",
                campaign="bonus",
                title=title,
                terms="Условия первой кампании",
                channels=["home"],
                starts=now - 1,
                ends=now + 90,
            )["id"]

        def active():
            return self.a.get("/api/client/banner?channel=home").json()

        def apply(oid, channel="home"):
            return self.a.post(
                "/api/client/offers/apply", json={"id": oid, "channel": channel}
            )

        oid = new("Мой продукт")
        self.assertEqual(
            manager.post("/api/client/offers/approve", json={"id": oid}).status_code,
            409,
        )
        self.assertIsNone(active())
        self.post(reviewer, "client/offers/approve", id=oid)
        self.assertEqual(active()["id"], oid)
        self.assertEqual(apply(oid, "compare").status_code, 404)
        self.assertIsNone(self.a.get("/api/client/banner?channel=compare").json())
        self.assertEqual([apply(oid).status_code for _ in range(2)], [200, 200])
        self.assertFalse(
            self.b.get("/api/client/banner?channel=home").json()["requested"]
        )
        second = new("Обновлённый продукт")
        self.assertEqual(active()["id"], oid)
        self.post(reviewer, "client/offers/approve", id=second)
        self.assertEqual(apply(oid).status_code, 409)
        self.assertEqual(
            self.a.get(f"/api/client/offers/{oid}?channel=home").json()["title"],
            "Мой продукт",
        )
        with patch.object(s, "now", return_value=now + 90):
            self.assertIsNone(active())
            self.assertEqual(apply(second).status_code, 409)
            self.assertFalse(
                self.a.get(f"/api/client/offers/{second}?channel=home").json()["active"]
            )

    def test_reschedule_invalidates_receipt_visit_not_activation(self):
        manager = self.add("rep", False, "manager")
        slot = (s.now() // 1800 + 1) * 1800

        def request(at):
            self.post(self.b, "schedule", at=at, channel="phone")
            vid = self.post(self.b, "client/delivery/request", slot=at)["id"]
            self.post(manager, "client/delivery", action="assign", id=vid)
            return vid

        def act(client, vid, action):
            return client.post(
                "/api/client/delivery", json={"id": vid, "action": action}
            ).status_code

        first = request(slot)
        other = request(slot + 1800)
        self.assertEqual(act(manager, other, "visit"), 409)
        with patch.object(s, "now", return_value=slot + 1805):
            self.assertEqual(act(manager, first, "visit"), 409)
            self.assertEqual(act(self.b, other, "receive"), 409)
            self.assertEqual(act(manager, other, "visit"), 200)
            m = self.summary(self.b)["meetings"][0]
            self.assertEqual(m["agent"], "rep")
            self.assertIsNone(m["handed"])
            self.assertEqual(act(self.a, other, "receive"), 409)
            self.assertEqual(act(self.b, other, "receive"), 200)
            self.assertEqual(act(self.b, other, "receive"), 409)
            with s.db() as c:
                self.assertEqual(s.profile(c, "client")["frozen"], 0)

    def test_backup_does_not_restore_consent_or_inflight_reviews(self):
        import sqlite3
        from contextlib import closing

        import recovery

        agent, tid = self.assign()
        self.post(self.a, "client/screen", ticket=tid, allow=True, step="send")
        self.post(
            self.a,
            "client/permission",
            bank="north",
            scope="balance",
            expires=s.now() + 1800,
        )
        self.post(agent, "safety/calls", ticket=tid, action="start", reason="transfer")
        with s.db(True) as c:
            c.execute(
                "INSERT INTO safety_reviews VALUES('owner','k','f','payload',0,'waiting')"
            )
        with closing(sqlite3.connect(recovery.snapshot("client.sqlite"))) as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM cs_screen").fetchone()[0], 0
            )
            self.assertEqual(
                db.execute("SELECT count(*) FROM cs_grants").fetchone()[0], 0
            )
            self.assertIsNotNone(
                db.execute("SELECT closed FROM safety_calls").fetchone()[0]
            )
            self.assertEqual(
                db.execute("SELECT state,payload FROM safety_reviews").fetchone(),
                ("cancelled", ""),
            )
        self.assertIsNotNone(agent.get(f"/api/client/screen/{tid}").json()["context"])

    def test_future_offer_revision_does_not_hide_current(self):
        merchant = self.add("publisher", False, "manager")
        other = self.add("ops", False, "ops")
        now = s.now()
        for offset in (-10, 60):
            oid = self.post(
                merchant,
                "client/offers",
                campaign="season",
                title=str(offset) + " дни",
                terms="Действующие условия",
                channels=["home"],
                starts=now + offset,
                ends=now + 300,
            )["id"]
            self.post(other, "client/offers/approve", id=oid)
        url = "/api/client/banner?channel=home"
        first = self.a.get(url).json()
        old = f"/api/client/offers/{oid - 1}?channel=home"
        self.assertEqual(first["id"], oid - 1)
        self.assertEqual(first["effective_until"], now + 60)
        self.assertEqual(first["ends"], now + 300)
        self.assertEqual(self.a.get(old).json()["effective_until"], now + 60)
        self.assertEqual(
            self.a.get(f"/api/client/offers/{oid}?channel=home").status_code, 404
        )
        with patch.object(s, "now", return_value=now + 60):
            self.assertEqual(self.a.get(url).json()["id"], oid)
            archived = self.a.get(old).json()
            self.assertFalse(archived["active"])
            self.assertEqual(archived["terms"], first["terms"])
            self.assertEqual(archived["effective_until"], now + 60)
            self.assertEqual(
                self.a.post(
                    "/api/client/offers/apply", json={"id": oid - 1, "channel": "home"}
                ).status_code,
                409,
            )
        self.assertEqual(
            self.a.get(
                "/api/client/offers/99999999999999999999999?channel=home"
            ).status_code,
            422,
        )
