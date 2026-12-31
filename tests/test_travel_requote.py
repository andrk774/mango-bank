import json
import os

from test_release import Lab


class Requote(Lab):
    def test_withdraw_pending_only(self):
        tokens = ["x" * 40, "b" * 40]
        os.environ["BANK_PARTNERS_JSON"] = json.dumps(
            [
                {"token": key, "owner": "owner", "partner": p}
                for key, p in zip(tokens, ["travel", "bot"])
            ]
        )
        auth = {"Authorization": "Bearer " + tokens[0]}
        base = "/api/partner/orders"
        for paid in (False, True):
            external = "travel-" + ("1" if paid else "2") * 32
            data = {"amount": 25500, "title": "Проверка", "external": external}
            bid = (
                self.b.post(base, headers=auth, json=data)
                .raise_for_status()
                .json()["id"]
            )
            url = base + "/" + external + "/withdraw"
            body = {"bill": bid, "amount": 25500}
            if paid:
                self.post(self.a, "bills/" + bid + "/simulate", result="paid")
                self.assertEqual(
                    self.b.post(url, headers=auth, json=body).status_code, 409
                )
                continue
            self.assertEqual(
                self.b.post(
                    url, headers={"Authorization": "Bearer " + tokens[1]}, json=body
                ).status_code,
                403,
            )
            self.assertEqual(
                self.b.post(url, headers=auth, json=dict(body, amount=1)).status_code,
                409,
            )
            for _ in range(2):
                self.assertEqual(
                    self.b.post(url, headers=auth, json=body)
                    .raise_for_status()
                    .json()["status"],
                    "cancelled",
                )
            self.assertEqual(
                self.a.post(
                    "/api/bills/" + bid + "/simulate", json={"result": "paid"}
                ).status_code,
                409,
            )
