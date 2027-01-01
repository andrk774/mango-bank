from concurrent.futures import ThreadPoolExecutor

from test_release import Lab


class GiftCards(Lab):
    base = "/api/planning-lab/gifts"

    def issue(self, value):
        return (
            self.a.post(self.base, json={"cost": 900, "face": value})
            .raise_for_status()
            .json()["card"]
        )

    def test_sources_and_replacement(self):
        old = self.issue(1000)
        body = {"card": old, "goods": 400, "delivery": 50, "use": 300}
        self.assertEqual(self.b.post(self.base + "/pay", json=body).status_code, 404)
        out = self.a.post(self.base + "/pay", json=body).raise_for_status().json()
        self.assertEqual((out["remaining"], out["demo"]), (700, 150))
        card = (
            self.a.post(self.base + "/" + old + "/replace", json={})
            .raise_for_status()
            .json()
        )
        self.assertEqual(card["balance"], 700)
        self.assertEqual(self.a.post(self.base + "/pay", json=body).status_code, 409)
        for _ in range(2):
            result = (
                self.a.post(self.base + "/" + out["sale"] + "/cancel", json={})
                .raise_for_status()
                .json()
            )
            self.assertEqual(result, {"gift": 300, "demo": 150})
        report = self.a.get(self.base).json()
        self.assertEqual(
            (report["revenue"], report["demo"], report["liability"]), (0, 0, 1000)
        )
        self.assertEqual(report["cards"][1]["balance"], 0)
        self.assertEqual(report["cards"][1]["cost"], 900)

    def test_concurrent_last_purchase(self):
        card = self.issue(700)
        for use in [300, 200, 150]:
            self.a.post(
                self.base + "/pay",
                json={"card": card, "goods": use, "delivery": 0, "use": use},
            ).raise_for_status()
        with ThreadPoolExecutor(2) as pool:
            results = list(
                pool.map(
                    lambda session: session.post(
                        self.base + "/pay",
                        json={"card": card, "goods": 50, "delivery": 10, "use": 50},
                    ),
                    [self.a, self.session("owner")],
                )
            )
        self.assertEqual(sorted(r.status_code for r in results), [200, 409])
        self.assertEqual(
            [r["remaining"] for r in self.a.get(self.base).json()["sales"]],
            [0, 50, 200, 400],
        )
