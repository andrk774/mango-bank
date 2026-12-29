from test_release import Lab


class Statement(Lab):
    def test_selection_and_budget(self):
        date = "2026-01-03"
        self.post(self.a, "budgets", month="2026-01", category="Кафе", amount=7500)
        for i in range(3):
            self.post(
                self.a,
                "entries",
                day=date,
                title="Кофе " + str(i),
                category="Кафе",
                amount=-1500,
            )
        text = "date;description;amount;category\n" + "".join(
            f"{date};Кофе {i};-15;Кафе\n" for i in range(3)
        )
        preview = self.post(self.a, "import", text=text)
        self.assertEqual([x["line"] for x in preview["duplicates"]], [2, 3, 4])
        cap = preview["limits"][0]
        self.assertEqual(cap["spent"], 4500)
        self.assertGreater(
            cap["spent"] + sum(e["amount"] for e in cap["entries"]), cap["limit"]
        )
        self.assertLess(cap["spent"] + cap["entries"][1]["amount"], cap["limit"])
        req = {"text": text, "confirm": preview["fingerprint"], "overlap": "keep"}
        self.assertEqual(
            self.a.post("/api/import", json=dict(**req, exclude=[5])).status_code, 409
        )
        self.assertEqual(
            self.post(self.a, "import", **req, exclude=[2, 4])["imported"], 1
        )
        self.assertEqual(
            self.a.post("/api/import", json=dict(**req, exclude=[2, 4])).status_code,
            409,
        )

    def test_filters_totals_and_boundary(self):
        import store

        with store.db(True) as db:
            db.executemany(
                "INSERT INTO entries(id,name,day,title,category,amount) VALUES(?,?,'2026-01-05','Карточка 12','Счёт',?)",
                [
                    (i, "owner", x)
                    for i, x in enumerate(
                        [5000, -5000, 10000, -10000, 4999, -10001] + [20000] * 110, 1
                    )
                ],
            )

        def find(**kw):
            return self.post(self.a, "find", source="entries", **kw)

        rows = find(minimum=5000, maximum=10000, direction="debit")
        self.assertEqual(sorted(x["amount"] for x in rows["items"]), [-10000, -5000])
        self.assertEqual([x["ref"] for x in find(exact="12")["items"]], ["12"])
        first = find()
        self.post(
            self.a,
            "entries",
            day="2026-01-07",
            title="Новая",
            category="Кафе",
            amount=150,
        )
        second = find(page=1, boundary=first["boundary"])
        self.assertEqual(second["totals"], first["totals"])
        self.assertEqual(second["totals"][0]["count"], 116)
        self.assertFalse(
            {x["ref"] for x in first["items"]} & {x["ref"] for x in second["items"]}
        )
        self.assertEqual(find()["totals"][0]["count"], 117)
        self.assertFalse(
            self.post(self.b, "find", source="entries", exact="12")["items"]
        )
        self.assertEqual(
            self.a.post("/api/find", json={"minimum": 2, "maximum": 1}).status_code, 400
        )

    def test_demo_period(self):
        import store

        with store.db(True) as db:
            db.execute(
                "UPDATE ledger SET amount=70000, day='2026-01-01' WHERE name='owner'"
            )
            db.executemany(
                "INSERT INTO ledger(name,tx,amount,day,category,title) VALUES('owner',?,?,'2026-02-02','Демо','Пример')",
                [("extra", 20000), ("spent", -15000)],
            )
        out = self.post(
            self.a, "find", source="ledger", start="2026-02-01", end="2026-02-28"
        )
        self.assertEqual(
            out["statement"],
            {"opening": 70000, "credit": 20000, "debit": 15000, "closing": 75000},
        )
