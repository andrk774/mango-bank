"""Isolated household scope, period and revocation checks."""

from unittest.mock import patch

from test_release import Lab, uid


class Scopes(Lab):
    def setUp(self):
        super().setUp()
        self.path = "families/" + self.post(self.a, "families", title="Бюджет")["id"]
        self.url = "/api/" + self.path
        self.tx = {
            "day": "2026-06-01",
            "amount": 150,
            "title": "Молоко",
            "category": "Продукты",
            "key": uid(),
        }

    def ask(self, action="accept", **kw):
        inv = self.post(self.a, self.path + "/invite", login="client", **kw)
        self.post(self.b, "families/invitations/" + inv["id"], action=action)
        return inv["id"]

    def test_scope_controls(self):
        self.post(
            self.a,
            self.path + "/entries",
            audience=self.a.get(self.url).json()["audience"],
            **self.tx,
        )
        self.post(
            self.a,
            self.path + "/entries",
            audience=self.a.get(self.url).json()["audience"],
            **dict(self.tx, key=uid(), day="2025-10-01", title="Закрытая", amount=555),
        )
        opt = {"since": "2026-01-01", "read_only": True, "until": "2028-01-01"}
        self.assertEqual(
            self.post(self.a, self.path + "/visibility", login="client", **opt)[
                "count"
            ],
            1,
        )
        self.ask(**opt)
        page = self.b.get(self.url).json()
        self.assertEqual(page["balance"], 150)
        self.assertEqual(len(page["entries"]), 1)
        self.assertTrue(page["read_only"])
        self.assertEqual(
            self.b.post(self.url + "/entries", json=self.tx).status_code, 403
        )
        self.assertEqual(
            self.b.post(self.url + "/entries/1/delete", json={}).status_code, 403
        )
        with patch("family.today", return_value="2028-01-02"):
            self.assertEqual(self.b.get(self.url).status_code, 404)
            self.assertFalse(self.b.get("/api/families").json()["journals"])
            self.assertEqual(
                self.b.post(self.url + "/entries", json=self.tx).status_code, 404
            )

    def test_archive_and_readers(self):
        old = self.a.get(self.url).json()["audience"]
        self.ask()
        self.assertEqual(
            self.a.post(
                self.url + "/entries", json=dict(self.tx, audience=old)
            ).status_code,
            409,
        )
        self.post(
            self.b,
            self.path + "/entries",
            audience=self.b.get(self.url).json()["audience"],
            **self.tx,
        )
        self.add("third")
        inv = self.post(self.a, self.path + "/invite", login="third")
        self.post(self.a, self.path + "/archive")
        self.assertEqual(
            self.session("third")
            .post("/api/families/invitations/" + inv["id"], json={"action": "accept"})
            .status_code,
            404,
        )
        self.assertEqual(self.b.get(self.url).json()["balance"], 150)
        self.assertEqual(
            self.a.post(self.url + "/entries", json=self.tx).status_code, 403
        )

    def test_privacy(self):
        self.ask()
        self.post(self.b, self.path + "/alias", alias="Пилот")
        self.post(
            self.b,
            self.path + "/entries",
            audience=self.b.get(self.url).json()["audience"],
            **self.tx,
        )
        self.assertEqual(self.a.get(self.url).json()["entries"][0]["author"], "Пилот")
        self.post(self.b, self.path + "/leave", redact=True)
        self.assertNotIn("Молоко", self.a.get(self.url).text)
        self.ask("block")
        self.assertEqual(
            self.a.post(self.url + "/invite", json={"login": "client"}).status_code,
            409,
        )
        self.assertEqual(self.b.get("/api/families").json()["invites"], [])

    def test_alias_and_filter(self):
        self.ask()
        self.assertEqual(
            self.b.post(self.url + "/alias", json={"alias": "owner"}).status_code, 409
        )
        self.post(self.b, self.path + "/alias", alias="Участник")
        self.post(
            self.b,
            self.path + "/entries",
            audience=self.b.get(self.url).json()["audience"],
            **self.tx,
        )
        self.post(
            self.a,
            self.path + "/entries",
            audience=self.a.get(self.url).json()["audience"],
            **dict(self.tx, key=uid()),
        )
        filtered = self.a.get(
            self.url, params={"author": "Участник", "category": "Продукты"}
        ).json()
        self.assertEqual(filtered["balance"], 150)
        self.assertEqual(
            self.a.get(
                self.url, params={"author": "Участник", "category": "Кафе"}
            ).json()["balance"],
            0,
        )
        other = self.add("other")
        inv = self.post(self.a, self.path + "/invite", login="other")
        self.post(other, "families/invitations/" + inv["id"], action="accept")
        self.assertNotIn("client", other.get(self.url).text)

    def test_transfer_ownership(self):
        inv = self.ask()
        self.assertEqual(
            self.a.post(self.url + "/entries", json=self.tx).status_code, 409
        )
        self.post(self.a, self.path + "/handover", action="offer", invitation=inv)
        self.assertEqual(self.a.get(self.url).json()["owner"], "owner")
        self.assertEqual(
            self.a.post(
                self.url + "/handover", json={"action": "accept", "invitation": inv}
            ).status_code,
            404,
        )
        self.post(self.b, self.path + "/handover", action="accept", invitation=inv)
        self.assertEqual(self.a.get(self.url).json()["owner"], "client")
        self.assertEqual(self.a.post(self.url + "/archive", json={}).status_code, 404)
        self.post(self.b, self.path + "/archive")

    def test_no_handover_to_guest_or_second_owner(self):
        inv = self.ask(read_only=True)
        req = {"action": "offer", "invitation": inv}
        self.assertEqual(self.a.post(self.url + "/handover", json=req).status_code, 409)
        self.assertEqual(self.b.post(self.url + "/leave").status_code, 200)
        req["invitation"] = self.ask()
        self.post(self.a, self.path + "/handover", **req)
        self.post(self.b, "families", title="Свой")
        req["action"] = "accept"
        self.assertEqual(self.b.post(self.url + "/handover", json=req).status_code, 409)
