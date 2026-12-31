"""Owner isolation, reminders, correction and deletion of an annotated entry."""

import datetime as dt
from unittest.mock import patch

from test_release import Lab

import purchases


class PurchaseTests(Lab):
    def list(self, account):
        return account.get("/api/purchases").raise_for_status().json()

    def test_protect_version_date_and_owner_then_cascade(self):
        item = {
            "title": "Стол",
            "amount": -99900,
            "day": "2026-01-10",
            "category": "Дом",
        }
        number = self.post(self.a, "entries", **item)["id"]
        url = f"purchases/entry/{number}"
        body = {
            "version": 0,
            "amount": -99900,
            "start": item["day"],
            "uses": 10,
            "place": "Дача",
            "warranty": "2027-01-10",
            "remind": "2027-01-04",
        }
        self.assertEqual(self.b.post("/api/" + url, json=body).status_code, 404)
        for flags in [{"remind": "2027-01-11"}, {"uses": -1}, {"place": "Квартира 10"}]:
            self.assertGreaterEqual(
                self.a.post("/api/" + url, json=body | flags).status_code, 400
            )
        self.assertEqual(self.post(self.a, url, **body)["version"], 1)
        self.assertEqual(self.a.post("/api/" + url, json=body).status_code, 409)
        self.assertFalse(self.list(self.b)["notes"])
        self.assertEqual(self.list(self.a)["notes"][0]["uses"], 10)
        self.post(self.a, f"entries/{number}/delete")
        self.assertFalse(self.list(self.a)["notes"])
        self.assertEqual(self.a.post("/api/" + url, json=body).status_code, 404)

    def test_review_once_without_debit(self):
        before = self.a.get("/api/state").json()
        tomorrow = purchases.today() + dt.timedelta(days=1)
        body = {"title": "Кресло", "amount": 19500, "review": tomorrow.isoformat()}
        first = self.post(self.a, "purchases/wish", **body)
        self.assertEqual(first, self.post(self.a, "purchases/wish", **body))
        self.assertEqual(len(self.list(self.a)["wishes"]), 1)
        with patch.object(purchases, "today", return_value=tomorrow):
            state = self.a.get("/api/state").json()
            self.assertEqual(state["purchases_due"], 1)
            self.assertEqual(state["balance"], before["balance"])
        url = f"purchases/wish/{first['id']}/remove"
        self.assertEqual(self.b.post("/api/" + url, json={}).status_code, 404)
        self.post(self.a, url)
        self.assertFalse(self.list(self.a)["wishes"])
