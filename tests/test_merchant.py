"""Synthetic merchant scenarios. No external payment traffic."""

import datetime as dt
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from test_release import Lab, uid

import main
import payments
import store as s


class Merchant(Lab):
    def setUp(self):
        super().setUp()
        self.enterContext(
            patch.object(payments, "call", side_effect=AssertionError("No network"))
        )

    def get(self, path, who=None):
        return (who or self.a).get("/api/" + path).raise_for_status().json()

    def paid(self):
        bid = self.bill(True)
        self.verify(bid, "paid")
        return bid

    def verify(self, bid, status, refund=None):
        def reply(row, cfg):
            if refund is not None:
                row["_refund"] = refund
            return status

        with patch.object(payments, "reconcile", side_effect=reply):
            return self.post(self.a, "bills/" + bid + "/check")

    def line(self, bid, **changes):
        with s.db() as c:
            b = c.execute("SELECT * FROM sales WHERE id=?", (bid,)).fetchone()
        return dict(
            {
                "order": bid,
                "remote": b["remote"],
                "shop": b["store"],
                "currency": "RUB",
                "status": b["status"],
                "amount": b["amount"],
            },
            **changes,
        )

    def registry(self, *lines, **options):
        return self.post(
            self.a,
            "registry",
            provider="yookassa",
            mode="test",
            lines=list(lines),
            **options,
        )

    def attempt(self, bid, who=None, **body):
        return (who or self.a).post(
            "/api/bills/" + bid + "/fulfill", json={"suffix": bid[-4:], **body}
        )

    def test_checkout_requested_only(self):
        bid = self.bill(True)
        path = "bills/" + bid
        reader = self.add("reader", False, "read/owner")
        for client in [self.a, reader]:
            for info in [self.get("state", client)["bills"][0], self.get(path, client)]:
                self.assertNotIn("https://yoomoney.ru", str(info))
                self.assertIsNone(info["url"])
            self.assertEqual(self.get(path, client)["can_open"], client == self.a)
        self.assertEqual(
            reader.post("/api/" + path + "/open", json={}).status_code, 403
        )
        self.assertEqual(
            self.post(self.a, path + "/open?copy=true")["url"],
            "https://yoomoney.ru/test",
        )
        self.assertEqual(len(self.desk(self.a)["shop"]["funnel"]), 1)
        self.verify(bid, "paid")
        self.assertEqual(
            self.a.post("/api/" + path + "/open", json={}).status_code, 404
        )

    def test_risk_hold_two_reviewers_and_new_episode(self):
        bid = self.paid()
        checker = self.add("checker", False, "read/owner", "check/owner")
        clerk = self.add("clerk", False, "read/owner", "fulfill/owner")
        line = self.line(bid, amount=4101)
        self.assertEqual(
            self.registry(line)[0]["differences"]["amount"],
            {"expected": 4100, "actual": 4101, "delta": 1},
        )
        self.verify(bid, "paid")
        self.assertEqual(self.attempt(bid, checker).status_code, 403)
        self.assertEqual(self.attempt(bid, clerk).status_code, 409)
        signal = self.desk(self.a)["shop"]["signals"][0]
        path = "risk/" + str(signal["id"])
        self.assertEqual(self.desk(clerk)["shop"]["signals"], [])
        self.assertEqual(self.desk(clerk)["shop"]["traces"], [])
        self.assertEqual(clerk.get("/api/" + path + "/replay").status_code, 403)
        self.assertNotIn("Реестр", str(self.get("bills/" + bid, clerk)))
        self.assertTrue(self.post(self.a, path, reason="resolved")["pending"])
        self.assertEqual(
            self.a.post("/api/" + path, json={"reason": "resolved"}).status_code, 409
        )
        self.assertEqual(self.attempt(bid, clerk).status_code, 409)
        self.post(checker, path, reason="resolved")
        self.assertFalse(self.get("bills/" + bid, clerk)["hold"])
        self.registry(line)
        self.assertFalse(self.get("bills/" + bid, clerk)["hold"])
        revision = self.get(path + "/replay")["revision"]
        self.registry(dict(line, amount=4102))
        self.assertEqual(
            checker.post(
                "/api/" + path, json={"reason": "resolved", "revision": revision}
            ).status_code,
            409,
        )
        self.assertEqual(self.attempt(bid, clerk).status_code, 409)
        replay = self.get(path + "/replay")
        self.assertEqual(replay["history"][0]["reviewer"], "checker")
        self.assertEqual(replay["history"][0]["first_reviewer"], "owner")
        self.assertEqual(replay["history"][0]["differences"]["amount"]["actual"], 4101)
        self.assertEqual(replay["differences"]["amount"]["actual"], 4102)

    def test_refund_pending_and_during_read(self):
        bid = self.paid()
        os.environ["BANK_YOOKASSA_HOOK"] = "x" * 40
        remote = self.line(bid)["remote"]

        def notify(ref):
            payload = {
                "type": "notification",
                "event": "refund.succeeded",
                "object": {
                    "id": ref,
                    "payment_id": remote,
                    "status": "succeeded",
                    "amount": {"currency": "RUB", "value": "1.00"},
                },
            }
            self.a.post("/hooks/yookassa/" + "x" * 40, json=payload).raise_for_status()

        notify("r-1")
        self.assertEqual(self.attempt(bid).status_code, 409)
        with s.db(True) as c:
            main.connectors.dispatch(c)
        self.assertEqual(self.attempt(bid).status_code, 409)

        def reply(*_):
            notify("r-2")
            return "paid"

        with patch.object(payments, "reconcile", side_effect=reply):
            self.post(self.a, "bills/" + bid + "/check")
        self.assertEqual(self.attempt(bid).status_code, 409)
        self.verify(bid, "paid")
        notify("r-2")
        self.assertEqual(self.attempt(bid).raise_for_status().json(), {"number": 1})
        self.verify(bid, "partial_refund", 100)
        self.verify(bid, "partial_refund", 100)
        self.verify(bid, "refunded", 4100)
        bill = self.get("bills/" + bid)
        self.assertEqual(bill["number"], 1)
        self.assertEqual([x["amount"] for x in bill["refunds"]], [100, 4000])
        signal = self.desk(self.a)["shop"]["signals"][0]
        self.assertEqual(signal["rule"], "late_refund")
        self.assertIn("№ 1", signal["evidence"])
        self.assertIsNone(signal["decision"])
        self.assertEqual(self.desk(self.a)["shop"]["refunds"][0]["total"], 4100)

    def test_receipt_and_unknown_refund(self):
        with patch.object(
            payments, "checkout", return_value=("r1", "https://yoomoney.ru/pay")
        ) as call:
            bid = self.post(
                self.a,
                "bills",
                title="Private",
                amount=999,
                key=uid(),
                gateway="yookassa",
                mode="test",
            )["id"]
        token = call.call_args.args[1][3].split("#")[1]
        self.verify(bid, "partial_refund")
        for amount, remaining in [(None, None), (123, 876), (999, 0)]:
            if amount:
                self.verify(bid, "partial_refund" if remaining else "refunded", amount)
            info = self.post(self.b, "receipt", token=token)
            self.assertEqual(
                (info["amount"], info["refund"], info["net"]), (999, amount, remaining)
            )
            self.assertNotIn(bid, str(info))
            self.assertNotIn("Private", str(info))

    def test_complete_registry_boundaries_revision_and_unknown(self):
        before, after = self.paid(), self.paid()
        today = dt.date.fromisoformat(str(main.today()))
        boundary = (
            int(dt.datetime.combine(today, dt.time(), tzinfo=dt.UTC).timestamp())
            - 10800
        )
        with s.db(True) as c:
            for sec, bid in [(-1, before), (0, after)]:
                c.execute(
                    "UPDATE checks SET paid=? WHERE bill=?", (boundary + sec, bid)
                )
        yesterday = str(today - dt.timedelta(days=1))
        options = {"day": str(today), "offset_minutes": 180, "complete": True}
        result = self.registry(**{**options, "day": yesterday})
        self.assertEqual([r["order"] for r in result["rows"]], [before])
        self.assertTrue(self.registry(**options, declared_count=2)["incomplete"])
        self.assertFalse(self.registry(**options, declared_total=4100)["rows"])
        self.assertEqual(self.registry(**options)["rows"][0]["order"], after)
        first = self.line(after)
        second = self.line(before)
        result = self.registry(first, second, **options)
        self.assertEqual(set(result["revisions"]["added"]), {before, after})
        result = self.registry(dict(first, amount=4110), **options)
        self.assertEqual(
            result["revisions"], {"added": [], "removed": [before], "changed": [after]}
        )
        os.environ["BANK_SHOP_OWNER"] = "owner"
        foreign = self.add("other", True)
        foreign_bid = self.bill(client=foreign)
        unknown = [dict(first, order=x) for x in [uuid.uuid4().hex, foreign_bid]]
        result = self.registry(*unknown, first)
        self.assertEqual([r["issues"] for r in result], [["unknown"], ["unknown"], []])

    def test_refund_registry_and_payment_delays(self):
        bid = self.paid()
        self.verify(bid, "partial_refund", 500)
        result = self.registry(self.line(bid, refund=501))[0]
        self.assertEqual(result["issues"], ["refund"])
        self.assertEqual(
            result["differences"]["refund"],
            {"expected": 500, "actual": 501, "delta": 1},
        )
        a, b = self.bill(True), self.bill(True)
        with s.db(True) as c:
            c.execute(
                "UPDATE bills SET remote=NULL,created=created-3601 WHERE id=?", (a,)
            )
            c.execute("UPDATE bills SET created=created-1000 WHERE id=?", (b,))
        report = self.desk(self.a)["shop"]
        self.assertEqual(
            {(d["reason"], d["age"]) for d in report["delays"]},
            {
                ("Нет номера у провайдера", "Час и более"),
                ("Ждём ответа", "15–59 минут"),
            },
        )
        self.assertEqual(report["cohorts"][0]["paid"], 1)
        self.assertEqual(sum(x["count"] for x in report["cohorts"]), 3)

    def test_claim_access_review_and_revoke(self):
        bid = self.paid()
        self.registry(self.line(bid, amount=1))
        staff = self.add("reviewer", False, "read/owner", "check/owner", "export/owner")
        second = self.add("another", False, "read/owner", "check/owner")
        fid = self.desk(self.a)["shop"]["signals"][0]["id"]

        def claim(user):
            return user.post(
                "/api/risk/" + str(fid), json={"reason": "review"}
            ).status_code

        with ThreadPoolExecutor(2) as pool:
            attempts = list(pool.map(claim, [staff, second]))
        self.assertEqual(sorted(attempts), [200, 409])
        name = ["reviewer", "another"][attempts.index(200)]
        self.assertEqual(staff.get("/api/shop/access").status_code, 403)
        self.assertEqual(self.get("shop/access")[name]["tasks"], [fid])
        self.assertIsNone(self.get("shop/access")["reviewer"]["usage"]["export"])
        staff.get("/api/shop.csv?day=" + main.today()).raise_for_status()
        matrix = self.get("shop/access")
        self.assertTrue(matrix["reviewer"]["usage"]["export"])
        self.assertTrue(matrix[name]["usage"]["check"])
        self.post(self.a, "shop/grants", name=name, role="read", grant=False)
        self.assertNotIn(name, self.get("shop/access"))
        self.assertIsNone(self.desk(self.a)["shop"]["signals"][0]["reviewer"])
        self.assertEqual(claim(self.a), 200)

    def test_profile_shift_scope_and_ceiling(self):
        args = {"name": "client", "profile": "cashier"}
        preview = self.post(self.a, "shop/profile", **args)
        self.assertEqual(set(preview["add"]), {"read", "issue", "fulfill"})
        self.post(self.a, "shop/profile", **args, confirm=preview["confirm"])
        expiry = s.now() + 60
        self.post(self.a, "shop/limits", name="client", expires=expiry, ceiling=4100)
        clerk = self.session("client")
        bid = self.bill(client=clerk)
        body = {
            "key": uid(),
            "title": "Сверх лимита",
            "amount": 4200,
            "gateway": "demo",
            "mode": "demo",
        }
        self.assertEqual(clerk.post("/api/bills", json=body).status_code, 403)
        self.post(self.a, "bills/" + bid + "/simulate", result="paid")
        with patch.object(s, "now", return_value=expiry):
            self.assertEqual(self.attempt(bid, clerk).status_code, 403)
            self.assertNotIn("client", self.get("shop/access"))
        self.post(self.a, "shop/grants", name="client", role="read", grant=False)
        self.post(self.a, "shop/grants", name="client", role="read", grant=True)
        self.assertIsNone(self.get("shop/access")["client"]["ceiling"])
        self.assertEqual(self.get("shop/access")["client"]["rights"], ["read"])

    def test_cart_discount_weight_packing_and_queue(self):
        cart = {
            "lines": [
                {
                    "title": "Печенье",
                    "sku": "AA",
                    "quantity": 125,
                    "grams": True,
                    "price": 20000,
                },
                {"title": "Торт", "quantity": 2, "price": 16000, "discount": 2000},
            ],
            "discount": 3250,
            "delivery": 0,
        }
        order = {
            "order": "ORD-101",
            "cart": cart,
            "title": "Обед",
            "amount": 29250,
            "key": uid(),
            "gateway": "yookassa",
            "mode": "test",
        }
        with patch.object(
            payments, "checkout", return_value=("AA", "https://yoomoney.ru/pay")
        ) as checkout:
            bid = self.post(self.a, "bills", **order)["id"]
            duplicate = self.post(self.a, "bills", **dict(order, key=uid()))
            self.assertEqual(bid, duplicate["id"])
            self.assertEqual(checkout.call_count, 1)
            self.assertEqual(
                self.a.post(
                    "/api/bills", json=dict(order, key=uid(), title="Вечер")
                ).status_code,
                409,
            )
        path = "bills/" + bid
        start = s.now()
        with patch.object(s, "now", return_value=start):
            self.verify(bid, "paid")
        self.assertEqual(self.get(path)["estimates"], [2250, 27000])
        self.assertEqual(self.get("fulfillment")[0]["external"], "ORD-101")
        self.assertEqual(self.b.get("/api/fulfillment").status_code, 403)
        self.assertEqual(
            self.post(self.a, path + "/ready", quantities=[125, 1])["missing"], [0, 1]
        )
        with patch.object(s, "now", return_value=start + 30):
            self.assertTrue(
                self.post(self.a, path + "/ready", quantities=[125, 2])["ready"]
            )
        with patch.object(s, "now", return_value=start + 45):
            self.assertEqual(self.attempt(bid, suffix="zzzz").status_code, 409)
            self.attempt(bid).raise_for_status()
        self.assertEqual(self.get("fulfillment"), [])
        b = self.get(path)
        self.assertEqual((b["assembly"], b["waiting"]), (30, 15))
        self.assertEqual(b["cart"], cart)

    def test_payout_versions_tariff_and_holds(self):
        with patch.object(
            payments, "checkout", return_value=("k", "https://yoomoney.ru/pay")
        ):
            bid = self.post(
                self.a,
                "bills",
                title="Абонемент",
                amount=100000,
                key=uid(),
                gateway="yookassa",
                mode="test",
            )["id"]
        self.verify(bid, "paid")
        path = "bills/" + bid + "/payout"
        p = self.post(self.a, path, amount=95000, fee=0, held=5000, rate=200)
        self.assertEqual(
            (p["tariff"], p["expected"], p["difference"]), (2000, 95000, 0)
        )
        self.assertEqual(self.get("attention")["issues"], [])
        self.assertEqual(
            self.a.post(
                "/api/" + path, json={"amount": 98000, "fee": 2000}
            ).status_code,
            400,
        )
        p = self.post(
            self.a, path, amount=98000, fee=2000, rate=200, reason="Удержание снято"
        )
        self.assertEqual(p["difference"], 0)
        self.assertEqual(len(p["versions"]), 2)
        self.assertEqual(p["versions"][0]["amount_delta"], 3000)
        self.assertEqual(p["versions"][0]["fee_delta"], 2000)
        reader = self.add("reader", False, "read/owner")
        self.assertNotIn("versions", self.get("bills/" + bid, reader))
        self.assertEqual(reader.post("/api/shop/forecast", json={}).status_code, 403)
        self.assertEqual(self.post(self.a, "shop/forecast")["rates"][0]["rate"], 200)

    def test_payout_parts_unique_overdue_and_calendar(self):
        def paid(amount):
            bid = self.post(
                self.a,
                "bills",
                title="Товар",
                amount=amount,
                key=uid(),
                gateway="demo",
                mode="demo",
            )["id"]
            self.post(self.a, "bills/" + bid + "/simulate", result="paid")
            return bid

        a, b = paid(100000), paid(50000)
        first = {
            "reference": "pay1",
            "amount": 90000,
            "lines": [
                {"bill": a, "amount": 40000, "fee": 2500},
                {"bill": b, "amount": 49500, "fee": 500},
            ],
        }
        result = self.post(self.a, "shop/payouts", **first)
        self.assertEqual(result["unallocated"], 500)
        self.assertEqual(self.post(self.a, "shop/payouts", **first), result)
        self.assertEqual(
            self.a.post(
                "/api/shop/payouts", json=dict(first, amount=91000)
            ).status_code,
            409,
        )
        self.assertEqual(self.b.post("/api/shop/payouts", json=first).status_code, 403)
        with s.db(True) as c:
            c.execute(
                "UPDATE checks SET paid=strftime('%s','2025-01-03') WHERE bill=?", (a,)
            )
        f = self.post(self.a, "shop/forecast")
        self.assertEqual(f["rates"][0]["rate"], 200)
        self.assertEqual(f["overdue"][0]["total"], 57500)
        self.assertEqual(f["upcoming"][0]["due"], "2025-01-06")
        self.assertEqual(
            self.post(self.a, "shop/forecast", excluded=["2025-01-06"])["upcoming"][0][
                "due"
            ],
            "2025-01-07",
        )
        self.post(
            self.a,
            "shop/payouts",
            reference="pay2",
            amount=57500,
            lines=[{"bill": a, "amount": 57500}],
        )
        p = self.get("bills/" + a)
        self.assertEqual(p["difference"], 0)
        self.assertEqual(len(p["parts"]), 2)
        self.assertFalse(self.post(self.a, "shop/forecast")["upcoming"])

    def test_order_cost_margin_and_budget(self):
        bid = self.paid()
        path = "bills/" + bid
        self.post(self.a, path + "/payout", amount=4000, fee=100)
        # Both months in the comparison always include the first day.
        day = main.today()[:8] + "01"
        self.post(
            self.a,
            "shop/budget",
            month=day[:7],
            category="purchase",
            amount=40000,
            mode="test",
        )

        def expense(amount, **args):
            return self.post(
                self.a,
                "expenses",
                key=uid(),
                day=day,
                amount=amount,
                title="Закупка",
                **args,
            )["id"]

        demo_id = expense(500, mode="demo", category="purchase")
        eid = expense(22200, mode="test", bill=bid, category="purchase")
        expense(20000, original=eid)
        shipping = expense(1100, mode="test", bill=bid, category="delivery")
        test = self.get("business?mode=test")
        self.assertEqual(test["periods"][0]["total"], 3300)
        self.assertEqual(test["budgets"][0]["spent"], 2200)
        demo = self.get("business?mode=demo")
        self.assertEqual(demo["periods"][0]["total"], 500)
        self.assertEqual([r["id"] for r in demo["refundable"]], [demo_id])
        self.assertEqual(
            {r["id"]: r["available"] for r in test["refundable"]},
            {eid: 2200, shipping: 1100},
        )
        self.assertEqual(
            {r["id"]: r["mode"] for r in self.get("business")["refundable"]},
            {demo_id: "demo", eid: "test", shipping: "test"},
        )
        self.assertEqual(self.get("business?mode=live")["refundable"], [])
        wrong_mode = self.a.post(
            "/api/expenses",
            json={
                "key": uid(),
                "title": "Возврат",
                "amount": 100,
                "day": day,
                "original": eid,
                "mode": "demo",
            },
        )
        self.assertEqual(wrong_mode.status_code, 409)
        self.assertEqual(self.get(path)["margin"], 700)
        self.verify(bid, "partial_refund")
        self.assertIsNone(self.get(path)["margin"])
        self.assertEqual(
            self.post(self.a, "shop/break-even", fixed=95000, margin=10000)["count"], 10
        )

    def test_review_expiry_and_payroll_change(self):
        self.post(
            self.a,
            "reviews",
            party="Тест",
            source="Контроль",
            day="2024-01-01",
            days=30,
            reason="Сверено",
        )
        with patch("business.today", return_value=dt.date(2024, 1, 31)):
            r = self.get("business")["reviews"][0]
            self.assertTrue(r["stale"])
            self.assertEqual(r["reason"], "Сверено")
        info = self.post(
            self.a,
            "payroll",
            text="code;kopecks\nTEST-101;20",
            expected=20,
            previous="code;kopecks\nTEST-101;10\nTEST-102;10",
        )
        self.assertFalse(info["ok"])
        self.assertEqual(info["missing"], ["TEST-102"])
        self.assertEqual(info["changed"], ["TEST-101"])

    def test_draft_catalog_and_dispute(self):
        with patch.object(
            payments, "checkout", side_effect=AssertionError("No checkout")
        ):
            line = {
                "sku": "A",
                "title": "",
                "price": "",
                "quantity": "3",
                "discount": "0",
                "grams": False,
            }
            draft = {
                "order": "N1",
                "title": "Сервис",
                "delivery": "",
                "discount": "",
                "lines": [line],
            }
            self.post(self.a, "shop/draft", **draft)
            self.assertEqual(self.get("shop/draft"), draft)
            staff = self.add("clerk", False, "read/owner", "issue/owner")
            self.assertEqual(staff.get("/api/shop/draft").status_code, 404)
            product = {"sku": "A", "title": "Печенье", "price": 4100}
            self.assertEqual(
                staff.post("/api/shop/products", json=product).status_code, 403
            )
            self.post(self.a, "shop/products", **product)
            self.assertEqual(self.get("shop/products", staff), [product])
            order = self.post(
                self.a,
                "bills",
                key=uid(),
                title="Продажа",
                amount=4100,
                mode="demo",
                gateway="demo",
                cart={
                    "lines": [dict(product, quantity=1)],
                    "delivery": 0,
                    "discount": 0,
                },
            )
            self.post(self.a, "shop/products", **dict(product, price=4200))
            path = "bills/" + order["id"]
            self.assertEqual(self.get(path)["cart"]["lines"][0]["price"], 4100)
            self.post(self.a, path + "/simulate", result="paid")
            self.post(
                self.a,
                path + "/dispute",
                amount=4100,
                internal="2027-01-11",
                partner="2027-01-10",
            )
            self.assertIsNone(self.get(path, staff)["dispute"])
            self.assertEqual(self.get(path)["net"], 4100)
            self.assertEqual(
                self.get("attention")["issues"][0]["reason"], "Ответить партнёру"
            )
            self.post(self.a, path + "/dispute/close")
            self.assertEqual(self.get("attention")["issues"], [])
