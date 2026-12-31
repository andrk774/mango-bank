"""Isolated accounts and authenticated multi-user exercises."""

from test_release import Lab

import store


class Study(Lab):
    def start(self, kind, **opts):
        r = self.post(
            self.a, "study", kind=kind, names=["client", "third"], title="Урок", **opts
        )
        self.path = "/api/study/" + r["id"]
        self.assertEqual(self.add("other").get(self.path).status_code, 404)
        self.third = self.added
        for actor in self.b, self.third:
            self.action(actor, "accept")

    def setUp(self):
        super().setUp()
        self.added = self.add("third")

    def view(self, actor):
        return actor.get(self.path).raise_for_status().json()

    def action(self, actor, action, status=200, **opts):
        d = {"action": action, "version": self.view(actor)["version"], **opts}
        r = actor.post(self.path, json=d)
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def test_learning(self):
        self.start("lesson", steps=["add", "discount", "split", "interest"])
        self.action(self.a, "branch", step=1, answer=0, note="К подсказке")
        self.action(self.a, "snapshot", label="Начало")
        self.action(self.b, "submit", answers=[0] * 4)
        self.action(self.a, "publish", 400)
        self.action(self.b, "publish", 403)
        self.assertNotIn("solutions", self.view(self.b))
        self.assertNotIn("submissions", self.view(self.third))
        self.action(self.third, "submit", answers=[0] * 4)
        self.action(self.a, "mark", 400, step=2, member="client", note="Рано")
        self.action(self.a, "mark", step=1, member="client", note="Сложите числа")
        self.action(self.a, "publish")
        store.setup()
        result = self.view(self.b)
        self.assertEqual(result["events"][0], "К подсказке")
        self.assertEqual(result["mark"]["step"], 1)
        self.assertEqual(len(result["practice"]), 4)
        self.assertIsNone(self.view(self.third)["mark"])
        result = self.action(self.b, "practice", answer=0, step=2)
        self.assertFalse(result["practice"][1]["correct"])
        self.action(self.third, "restore", 403, label="Начало")
        self.action(self.a, "restore", label="Начало")
        self.assertFalse(self.view(self.b)["submitted"])
        self.action(self.a, "delete")
        self.assertEqual(self.b.get(self.path).status_code, 404)

    def test_travel(self):
        self.start(
            "trip", start="2027-02-04", end="2027-02-06", budget=12000, daily=500
        )
        self.action(self.b, "expense", amount=150, note="Метро")
        self.assertFalse(self.view(self.third)["expenses"])
        self.assertEqual(self.view(self.a)["remaining"], 14850)
        self.action(self.b, "extend", end="2027-02-08")
        self.action(self.b, "approve", 403)
        self.assertEqual(self.view(self.a)["requests"][0]["delta"], 2000)
        self.assertEqual(self.view(self.b)["limit"], 15000)
        self.action(self.a, "approve")
        self.assertEqual(self.view(self.b)["limit"], 17000)
        self.action(self.a, "approve", 400)

    def test_profiles(self):
        for extra in [
            {"steps": []},
            {"steps": ["add"], "names": ["client", "client"]},
            {"steps": ["add"], "names": ["missing"]},
            {"steps": ["add"], "names": ["owner"]},
        ]:
            self.assertEqual(
                self.a.post(
                    "/api/study",
                    json={
                        "title": "Урок",
                        "kind": "lesson",
                        "names": ["client"],
                        **extra,
                    },
                ).status_code,
                400,
            )
        p = {"a": "#006957", "b": "#562d74", "finish": "matte"}
        self.b.post(
            "/api/study/palette", json={"label": "Море", **p}
        ).raise_for_status()
        for actor, n in [(self.b, 1), (self.a, 0)]:
            self.assertEqual(len(actor.get("/api/state").json()["palettes"]), n)
