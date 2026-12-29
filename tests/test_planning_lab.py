"""End-to-end checks for the isolated planning exercises."""

from unittest.mock import patch

from test_release import Lab

import controls
import store

BASE = "/api/planning-lab"


class PlanningLab(Lab):
    def setUp(self):
        super().setUp()
        self.terms = {
            "amount": 100_001,
            "rate_bps": 1200,
            "months": 4,
            "first_due": "2028-01-31",
        }

    def get(self, path="", user=None):
        return (user or self.a).get(BASE + path).raise_for_status().json()

    def send(self, path, user=None, **data):
        return self.post(user or self.a, "planning-lab/" + path, **data)

    def denied(self, path, status, user=None, **data):
        response = (user or self.a).post(BASE + "/" + path, json=data)
        self.assertEqual(response.status_code, status, response.text)

    def book(self):
        with store.db() as c:
            return [
                [tuple(r) for r in c.execute("SELECT * FROM " + table)]
                for table in ("ledger", "entries", "wallets", "moves", "bills")
            ]

    def test_access_and_scoring_boundaries(self):
        args = {
            "income": 100_000,
            "obligations": 40_000,
            "payment": 10_000,
            "expenses": 50_000,
        }
        a = self.send("risk", **args)
        self.assertEqual(a, self.send("risk", self.b, **args))
        self.assertEqual(a["codes"], ["WITHIN_LIMITS"])
        self.assertEqual(a["ratio_bps"], 5000)
        # Even a one-kopeck excess counts before rounding the displayed ratio.
        args.update(payment=10_001, expenses=55_000)
        b = self.send("risk", **args)
        self.assertEqual(b["codes"], ["HIGH_LOAD", "CASH_GAP"])
        self.assertEqual(a["version"], b["version"])
        self.denied("risk", 422, **{**args, "income": 0})
        self.denied("risk", 422, **{**args, "income": True})
        self.denied("risk", 422, **args, owner="client")
        self.a.cookies.clear()
        self.assertEqual(self.a.get(BASE).status_code, 401)
        self.denied("risk", 401, **args)

    def test_investment_paths_have_assumptions_and_never_post(self):
        original = self.book()
        args = {
            "amount": 120_000,
            "rate_bps": 1200,
            "changed_bps": 0,
            "months": 3,
            "change_month": 2,
        }
        result = self.send("cashflow", **args)
        self.assertEqual(result["base"], [121200, 122412, 123636])
        self.assertEqual(result["changed"], [121200, 121200, 121200])
        self.assertEqual(result["difference"], -2436)
        self.assertEqual(result["inputs"], args)
        self.assertIn("капитализац", result["assumptions"])
        self.denied("cashflow", 400, **{**args, "change_month": 4})
        self.denied("cashflow", 422, **{**args, "months": 8000})
        self.assertEqual(original, self.book())

    def test_loan_revisions_are_reproducible_to_the_kopeck(self):
        original = self.book()
        preview = self.send("loans/preview", **self.terms)
        self.assertFalse(preview["insured"])
        self.assertEqual(
            preview["with_insurance"] - preview["without_insurance"], preview["premium"]
        )
        self.assertGreater(preview["premium"], 0)
        self.assertEqual(
            preview["without_insurance"], sum(x["due"] for x in preview["schedule"])
        )
        self.assertEqual(preview["schedule"][0]["interest"], 1000)
        consent = {"offer": preview["offer"], "accepted": True}
        self.denied("loans/confirm", 400, offer=preview["offer"], accepted=False)
        self.denied("loans/confirm", 422, **consent, insured="false")
        self.denied("loans/confirm", 409, self.b, **consent)
        loan = self.send("loans/confirm", **consent)
        self.assertEqual(loan["total"], preview["without_insurance"])
        self.assertFalse(loan["insured"])
        self.assertEqual(loan, self.send("loans/confirm", **consent))
        self.denied("loans/confirm", 409, **consent, insured=True)
        path = "loans/" + loan["id"]
        self.assertEqual(self.b.get(BASE + "/" + path).status_code, 404)
        self.denied(path + "/repay", 404, self.b, revision=1, principal=100)
        self.denied(path + "/repay", 400, revision=1, principal=100_002)
        partial = self.send(path + "/repay", revision=1, principal=100)
        self.assertEqual(partial["revision"], 2)
        self.assertEqual(partial["remaining"], 99_901)
        self.assertEqual(partial["next_date"], "2028-02-29")
        self.assertEqual(self.get("/" + path + "?revision=1"), loan)
        self.denied(path + "/repay", 409, revision=1, principal=100)
        early = self.send(path + "/repay", revision=2, principal=94_900)
        self.assertEqual(early["remaining"], 5_001)
        self.assertEqual(early["next_date"], "2028-03-31")
        self.assertEqual(early["schedule"][:1], partial["schedule"][:1])
        self.assertEqual(self.get("/" + path + "?revision=2"), partial)
        final = self.send(path + "/repay", revision=3, principal=5_001)
        self.assertEqual(final["remaining"], 0)
        self.assertIsNone(final["next_date"])
        self.assertEqual(
            final["total"], 100_001 + sum(x["interest"] for x in final["schedule"])
        )
        self.assertEqual(final, self.get("/" + path))
        self.denied(path + "/repay", 409, revision=4, principal=1)
        for item in (loan, partial, early, final):
            self.assertEqual(sum(r["principal"] for r in item["schedule"]), 100_001)
            self.assertEqual(item["schedule"][-1]["balance"], 0)
            self.assertTrue(all(r["principal"] > 0 for r in item["schedule"]))
        self.assertEqual(self.book(), original)

    def test_inclusive_final_period_and_small_amount(self):
        self.denied("loans/preview", 400, **{**self.terms, "amount": 3})
        self.denied("loans/preview", 422, **{**self.terms, "months": 0})
        offer = self.send(
            "loans/preview", **{**self.terms, "amount": 101, "rate_bps": 0}
        )
        loan = self.send("loans/confirm", offer=offer["offer"], accepted=True)
        path = "loans/" + loan["id"] + "/repay"
        short = self.send(path, revision=1, principal=100)
        self.assertEqual(sum(x["due"] for x in short["schedule"]), 101)
        self.assertEqual(len(short["schedule"]), 2)
        self.assertEqual(self.send(path, revision=2, principal=1)["remaining"], 0)

    def test_terms_are_bound_to_preview_and_searchable_per_owner(self):
        preview = self.send("loans/preview", **self.terms)
        old = self.send(
            "loans/confirm", offer=preview["offer"], accepted=True, insured=True
        )
        self.assertEqual(old["total"], preview["with_insurance"])
        first = self.get("/agreements?version=1")
        self.assertEqual(first[0]["terms"], preview["terms"])
        self.assertEqual(self.get("/agreements?version=1", self.b), [])
        outdated = self.send("loans/preview", **self.terms)
        policy = self.send("terms", version=1, insurance_bps=250)
        self.assertEqual(policy["version"], 2)
        self.denied("terms", 409, version=1, insurance_bps=200)
        self.denied("loans/confirm", 409, offer=outdated["offer"], accepted=True)
        current = self.send("loans/preview", **self.terms)
        self.assertNotEqual(current["terms"], preview["terms"])
        self.assertNotEqual(current["premium"], preview["premium"])
        next_loan = self.send("loans/confirm", offer=current["offer"], accepted=True)
        self.assertEqual(self.get("/agreements?version=2")[0]["id"], next_loan["id"])
        self.assertEqual(self.get("/agreements?version=1"), first)
        self.assertEqual(self.get("/loans/" + old["id"]), old)
        self.assertEqual(self.get(user=self.b)["terms"]["version"], 1)

    def test_exchange_expires_and_requires_new_confirmation(self):
        original = self.book()
        now = store.now()
        with patch.object(store, "now", return_value=now):
            quote = self.send("fx/preview", amount=150_000, currency="EUR")
            self.assertEqual(quote["amount"], 150_000)
            self.assertEqual(quote["at"], now)
            self.assertEqual(
                quote["foreign"], (150_000 * 100 + quote["rate"] // 2) // quote["rate"]
            )
            consent = {"offer": quote["offer"], "accepted": True}
            self.denied("fx/confirm", 409, self.b, **consent)
            self.denied("fx/confirm", 400, offer=quote["offer"], accepted=False)
            self.denied("fx/confirm", 422, **consent, rate=1)
        with patch.object(store, "now", return_value=quote["expires"]):
            self.denied("fx/confirm", 409, **consent)
            new = self.send("fx/preview", amount=150_000, currency="EUR")
            self.assertNotEqual(new["offer"], quote["offer"])
            self.denied("fx/confirm", 409, **consent)
            receipt = self.send("fx/confirm", offer=new["offer"], accepted=True)
            self.assertEqual(receipt["foreign"], new["foreign"])
            self.assertEqual(
                receipt, self.send("fx/confirm", offer=new["offer"], accepted=True)
            )
        self.assertEqual(len(self.get()["receipts"]), 1)
        self.assertEqual(self.book(), original)

    def test_no_promotion_after_opt_out_receipt_stays(self):
        self.assertFalse(self.get()["marketing"])
        self.assertFalse(self.send("campaign")["delivered"])
        self.send("notifications", enabled=True)
        self.assertTrue(self.send("campaign")["delivered"])
        offer = self.send("fx/preview", amount=100_000, currency="USD")
        self.send("fx/confirm", offer=offer["offer"], accepted=True)
        before = self.get()
        self.send("notifications", enabled=False)
        self.assertFalse(self.send("campaign")["delivered"])
        after = self.get()
        self.assertEqual(after["promotions"], before["promotions"])
        self.assertEqual(len(after["promotions"]), 1)
        self.assertEqual(after["receipts"], before["receipts"])
        self.assertTrue(after["receipts"])
        self.assertFalse(self.get(user=self.b)["receipts"])
        self.denied("notifications", 422, enabled="false")

    def test_only_the_assigned_mentor_gets_results(self):
        mentor = self.add("mentor", False, "hr")
        other = self.add("other", False, "hr")
        self.denied("practice/invite", 403, student="client")
        self.denied("practice/invite", 400, mentor, student="mentor")
        invite = self.send("practice/invite", mentor, student="client")
        self.assertEqual(self.get(user=self.b)["practice"][0]["id"], invite["id"])
        self.assertFalse(self.get()["practice"])
        data = {"id": invite["id"], "answers": [1, 0, 1]}
        self.denied("practice/submit", 404, self.a, **data)
        self.denied(
            "practice/submit", 422, self.b, id=invite["id"], answers=[True, 0, 1]
        )
        self.assertEqual(
            self.send("practice/submit", self.b, **data), {"received": True}
        )
        self.denied("practice/submit", 409, self.b, **data)
        self.assertEqual(self.b.get(BASE + "/practice/results").status_code, 403)
        self.assertEqual(self.get("/practice/results", other), [])
        self.assertFalse(self.get(user=self.b)["practice"])
        result = self.get("/practice/results", mentor)
        self.assertEqual(result[0]["score"], 3)
        self.assertEqual(result[0]["student"], "client")
        with store.db(True) as c:
            controls.change(c, "mentor", "hr", grant=False)
        self.assertEqual(mentor.get(BASE + "/practice/results").status_code, 401)
        self.assertEqual(
            self.session("mentor").get(BASE + "/practice/results").status_code, 403
        )

    def test_last_payment_and_offer_binding(self):
        first = self.send("loans/preview", **self.terms)
        second = self.send(
            "loans/preview", **{**self.terms, "amount": 151, "months": 1}
        )
        self.denied("loans/confirm", 409, offer=first["offer"], accepted=True)
        loan = self.send("loans/confirm", offer=second["offer"], accepted=True)
        path = "loans/" + loan["id"]
        self.denied(path + "/repay", 400, revision=1, principal=150)
        self.denied(path + "/repay", 422, revision=1, principal=-151)
        self.assertEqual(self.get("/" + path), loan)
        self.assertEqual(self.a.get(BASE + "/" + path + "?revision=0").status_code, 404)
        self.assertEqual(self.a.get(BASE + "/" + path + "?revision=2").status_code, 404)
        paid = self.send(path + "/repay", revision=1, principal=151)
        self.assertEqual(paid["remaining"], 0)

    def test_concurrent_repayments_commit_one_version(self):
        from concurrent.futures import ThreadPoolExecutor

        quote = self.send("loans/preview", **self.terms)
        loan = self.send("loans/confirm", offer=quote["offer"], accepted=True)
        path = "/loans/" + loan["id"]

        def pay(session):
            return session.post(
                BASE + path + "/repay", json={"revision": 1, "principal": 500}
            ).status_code

        with ThreadPoolExecutor(2) as pool:
            results = sorted(pool.map(pay, [self.a, self.session("owner")]))
        self.assertEqual(results, [200, 409])
        self.assertEqual(self.get(path)["remaining"], self.terms["amount"] - 500)
        self.assertEqual(len(self.get()["receipts"]), 2)

    def test_pending_practice_permissions_and_partial_score(self):
        mentor = self.add("teacher", False, "hr")
        store.account("sample", "practice-testing-pass", example=True)
        self.denied("practice/invite", 400, mentor, student="sample")
        assignment = self.send("practice/invite", mentor, student="client")
        self.assertEqual(
            assignment, self.send("practice/invite", mentor, student="client")
        )
        self.send("practice/submit", self.b, id=assignment["id"], answers=[0, 0, 1])
        result = self.get("/practice/results", mentor)
        self.assertEqual(result[0]["corrections"], [1])
        self.assertEqual(result[0]["score"], 2)
        assignment = self.send("practice/invite", mentor, student="client")
        with store.db(True) as c:
            controls.change(c, "teacher", "hr", grant=False)
        self.assertFalse(self.get(user=self.b)["practice"])
        self.denied(
            "practice/submit", 404, self.b, id=assignment["id"], answers=[1, 0, 1]
        )
