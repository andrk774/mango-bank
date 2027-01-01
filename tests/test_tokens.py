from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from test_release import Lab, uid

import store as s
from client_services import merge_pages

BASE = "/api/planning-lab/"


class TokenLab(Lab):
    def test_same_second_wallet_transfers(self):
        a, b = [
            self.post(self.a, "wallets", title=label, opening=100000)["id"]
            for label in ("Дом", "Запас")
        ]
        with patch.object(s, "now", return_value=s.now()):
            keys = [
                self.post(self.a, "wallets/move", key=uid(), src=a, dst=b, amount=v)[
                    "key"
                ]
                for v in (10, 100, 50)
            ]
        for wallet, expected in [
            (a, [99990, 99890, 99840]),
            (b, [100010, 100110, 100160]),
        ]:
            path = f"/api/wallets/{wallet}/timeline"
            events = self.a.get(path).raise_for_status().json()["items"]
            self.assertEqual([m["balance"] for m in events], expected)
            self.assertEqual([m["id"] for m in events], keys)
            self.assertEqual(self.b.get(path).status_code, 404)

    def test_isolated_single_reward(self):
        teacher = self.add("teacher", False, "hr")
        second = self.add("second", False, "hr")
        path = BASE + "rewards"
        body = {
            "student": "client",
            "reviewer": "second",
            "amount": 100,
            "title": "Приготовить обед",
            "bonus_percent": 50,
        }
        self.assertEqual(self.b.post(path, json=body).status_code, 403)
        item = teacher.post(path, json=body).raise_for_status().json()["id"]
        self.assertEqual(self.a.get(path).json()["assigned"], [])
        self.assertEqual(self.a.get(path).json()["review"], [])
        self.assertEqual(
            set(self.b.get(path).json()["assigned"][0]),
            {
                "id",
                "title",
                "amount",
                "bonus_percent",
                "approved",
                "gift",
                "dream",
                "bonus",
            },
        )
        with ThreadPoolExecutor(2) as pool:
            statuses = list(
                pool.map(
                    lambda actor: (
                        actor.post(f"{path}/{item}/approve", json={}).status_code
                    ),
                    [teacher, second],
                )
            )
        self.assertEqual(sorted(statuses), [200, 409])
        allocate = f"{path}/{item}/allocate"
        self.assertEqual(
            self.a.post(allocate, json={"gift": 10, "dream": 40}).status_code, 409
        )
        self.assertEqual(
            self.b.post(allocate, json={"gift": 80, "dream": 40}).status_code, 409
        )
        for rc in (200, 409):
            self.assertEqual(
                self.b.post(allocate, json={"gift": 10, "dream": 40}).status_code, rc
            )
            (reward,) = self.b.get(path).json()["assigned"]
            self.assertEqual(
                (reward["amount"], reward["gift"], reward["dream"], reward["bonus"]),
                (100, 10, 40, 20),
            )
        self.assertEqual(self.a.get("/api/state").json()["balance"], 10000000)

    def test_concurrent_contributions_and_reserves(self):
        clients = [self.add("teacher", False, "hr"), self.session("teacher")]
        path = BASE + "collections"
        project = (
            clients[0]
            .post(path, json={"title": "Краска", "target": 100})
            .raise_for_status()
            .json()["id"]
        )
        self.assertEqual(self.b.get(path).status_code, 403)
        with ThreadPoolExecutor(2) as pool:
            for kind, expected in [("contribute", [200, 200]), ("reserve", [200, 409])]:

                def send(client, kind=kind):
                    data = {
                        "key": uid().replace("-", ""),
                        "kind": kind,
                        "label": "Проба",
                        "amount": 60,
                    }
                    endpoint = path + "/" + project
                    code = client.post(endpoint, json=data).status_code
                    self.assertEqual(client.post(endpoint, json=data).status_code, code)
                    return code

                self.assertEqual(sorted(pool.map(send, clients)), expected)
        (state,) = clients[0].get(path).json()
        self.assertEqual(
            (state["available"], state["total"], state["reserve"], state["excess"]),
            (40, 120, 60, 20),
        )

    def test_stale_snapshots_and_page_boundary(self):
        at = s.now()
        with patch.object(s, "now", return_value=at) as clock:
            self.post(
                self.a,
                "client/permission",
                bank="north",
                scope="balance",
                expires=at + 500,
            )
            self.post(self.a, "client/sync")
            self.post(
                self.a,
                "client/permission",
                bank="lake",
                scope="balance",
                expires=at + 500,
            )
            self.assertIsNone(
                self.a.get("/api/client").json()["balance_summary"]["total"]
            )
            clock.return_value += 1
            self.post(self.a, "client/sync")
            self.assertEqual(
                self.a.get("/api/client").json()["balance_summary"],
                {"stale": False, "total": 5780500},
            )
            with s.db(True) as c:
                c.execute("UPDATE cs_grants SET refreshed=? WHERE bank='north'", (at,))
            self.assertTrue(
                self.a.get("/api/client").json()["balance_summary"]["stale"]
            )
            clock.return_value -= 2
            self.assertEqual(self.post(self.a, "client/sync")["updated"], 0)
            self.assertIsNone(self.b.get("/api/client").json()["balance_summary"])
        self.assertEqual(
            merge_pages([[("a", 10), ("b", 10)], [("b", 10), ("c", 10)]]),
            [("a", 10), ("b", 10), ("c", 10)],
        )

    def test_two_reviews(self):
        teacher = self.add("teacher", False, "hr")
        peer = self.add("examiner", False, "hr")
        other = self.add("other", False, "hr")
        path = BASE + "peer-review"
        d = {"title": "Номер карты изменился", "peer": "examiner"}
        self.assertEqual(peer.post(path, json=d).status_code, 409)

        def reviews(who):
            return who.get(BASE + "market").json()["studies"]

        for decision, verdict in [("check", "check"), ("clear", "disputed")]:
            key = teacher.post(path, json=d).raise_for_status().json()["id"]
            vote = path + "/" + key + "/"
            self.assertEqual(self.b.post(vote + "check", json={}).status_code, 403)
            self.assertEqual(other.post(vote + "check", json={}).status_code, 409)
            teacher.post(vote + "check", json={}).raise_for_status()
            self.assertEqual(reviews(other), [])
            self.assertEqual(
                reviews(peer)[0],
                {"id": key, "title": d["title"], "my_vote": None, "result": "waiting"},
            )
            peer.post(vote + decision, json={}).raise_for_status()
            self.assertEqual(reviews(teacher)[0]["result"], verdict)
            self.assertEqual(peer.post(vote + decision, json={}).status_code, 409)

    def test_frozen_recipe(self):
        path = BASE + "batches"
        data = {
            "token": uid().replace("-", ""),
            "count": 10,
            "waste": 2,
            "grams": 150,
            "cost": 400,
            "setup": 40,
            "price": 300,
            "share": 60,
        }
        for _ in range(2):
            self.a.post(path, json=data).raise_for_status()
        data["cost"] = 800
        self.assertEqual(self.a.post(path, json=data).status_code, 409)
        data["token"] = uid().replace("-", "")
        new, old = self.a.post(path, json=data).raise_for_status().json()
        self.assertEqual(
            (new["total_mills"], old["total_mills"], old["good"]), (1240000, 640000, 8)
        )
        self.assertEqual(self.a.get(path).json(), [new, old])
        self.assertEqual(self.b.get(path).json(), [])
        self.assertEqual(self.b.post(path, json={**data, "waste": 10}).status_code, 422)

    def test_exchange_and_market(self):
        teacher = self.add("tutor", False, "hr")
        # Two learners in one classroom.
        other = self.add("guest")
        ids = [
            teacher.post(
                BASE + "rewards",
                json={
                    "student": student,
                    "amount": 100,
                    "bonus_percent": 0,
                    "title": student + " lesson",
                },
            )
            .raise_for_status()
            .json()["id"]
            for student in ["guest", "client"]
        ]
        swap = (
            teacher.post(BASE + "swaps", json={"first": ids[0], "second": ids[1]})
            .raise_for_status()
            .json()["id"]
        )
        accept = BASE + "swaps/" + swap + "/accept"
        for _ in range(2):
            self.assertEqual(self.b.post(accept, json={}).json()["state"], "waiting")
            self.assertEqual(
                self.b.get(BASE + "rewards").json()["assigned"][0]["id"], ids[1]
            )
        other.post(accept, json={}).raise_for_status()
        self.assertEqual(
            self.b.get(BASE + "rewards").json()["assigned"][0]["id"], ids[0]
        )
        for who, key in zip([self.b, other], ids, strict=True):
            path = BASE + "rewards/" + key
            teacher.post(path + "/approve", json={}).raise_for_status()
            who.post(
                path + "/allocate", json={"gift": 5, "dream": 10}
            ).raise_for_status()
        base = BASE + "market"

        def offer(kind, goal):
            item = (
                teacher.post(
                    base,
                    json={
                        "type": kind,
                        "goal": goal,
                        "title": "Книга",
                        "stock": 1,
                        "days": 1,
                    },
                )
                .raise_for_status()
                .json()["id"]
            )
            return base + "/" + item

        def claim(who, item, amount):
            return who.post(
                item + "/claim", json={"reason": "Хочу читать", "amount": amount}
            ).status_code

        book = offer("item", 20)
        self.assertEqual(claim(self.a, book, 20), 404)
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(
                sorted(pool.map(lambda w: claim(w, book, 20), [self.b, other])),
                [200, 409],
            )
        too_much = offer("project", 1000)
        project = offer("project", 60)
        payment = {"amount": 50, "reason": "Настольные игры"}
        self.assertEqual(
            teacher.post(project + "/spend", json=payment).status_code, 409
        )
        for w in [self.b, other]:
            self.assertEqual(claim(w, too_much, 10), 200)
            self.assertEqual(claim(w, project, 30), 200)
        teacher.post(project + "/spend", json=payment).raise_for_status()
        view = self.b.get(base).json()
        self.assertEqual(view["offers"][0]["outcomes"][0]["amount"], 50)
        self.assertNotIn("buyer", str(view))
        self.assertEqual(len(teacher.get(base).json()["choices"]), 3)
        with patch.object(s, "now", return_value=s.now() + 86401):
            self.b = self.session("client")
            other = self.session("guest")
            self.b.post(project + "/vote/save", json={}).raise_for_status()
            other.post(project + "/vote/gift", json={}).raise_for_status()
            after = self.b.get(base).json()
            self.assertEqual(after["funds"]["tutor"], view["funds"]["tutor"] + 10)
            self.assertEqual(after["offers"][0]["result"], "открыто")
            self.assertTrue(after["offers"][1]["refund"])
