"""Exercises the practice desk with actual shop permissions and disposable bills."""

import csv
import datetime as dt
import io
import os
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from test_release import Lab

import payments
import store as s


class ShiftBook(Lab):
    def setUp(self):
        super().setUp()
        self.reader = self.add("reader", False, "read/owner")
        self.second = self.add("second", True)
        self.enterContext(patch.object(payments, "call", side_effect=AssertionError))

    def get(self, path="", actor=None, **params):
        return (
            (actor or self.a)
            .get("/api/shiftbook" + path, params=params)
            .raise_for_status()
            .json()
        )

    def write(self, path, actor=None, **body):
        return self.post(actor or self.a, "shiftbook/" + path, **body)

    def denied(self, code, actor, path, **body):
        r = actor.post("/api/shiftbook/" + path, json=body)
        self.assertEqual(r.status_code, code, r.text)

    def test_safe_reconciliation(self):
        clerk = self.add("clerk", False, "read/owner", "issue/owner", "fulfill/owner")
        shift = self.write("shifts", opening=5000)
        path = "shifts/" + str(shift["id"])
        shift = self.write(
            path, kind="expense", amount=1000, reason="Сейф", revision=0, to_safe=True
        )
        entry = shift["revision"]
        shift = self.write(path, kind="count", amount=4000, revision=entry)
        shift = self.write(path, kind="close", revision=shift["revision"])
        self.assertIsNone(shift["safe"][0]["accepted"])
        accept = path + "/safe/" + str(entry)
        self.denied(409, self.a, accept)
        self.assertEqual(self.write(accept, clerk)["safe"][0]["receiver"], "clerk")
        self.denied(409, clerk, accept)

    def test_cash_revision_and_balance(self):
        clerk = self.add("clerk", False, "read/owner", "issue/owner", "fulfill/owner")
        bill = self.bill()
        self.assertEqual(self.get("/consult/" + bill, self.reader)["status"], "pending")
        self.assertEqual(
            self.second.get("/api/shiftbook/consult/" + bill).status_code, 404
        )
        self.denied(403, self.reader, "shifts", opening=1000)
        shift = self.write("shifts", clerk, opening=1000)
        path = "shifts/" + str(shift["id"])
        self.denied(409, self.a, "shifts", opening=50)
        args = {"kind": "receipt", "amount": 200, "revision": 0, "reason": "Покупка"}
        self.denied(403, self.reader, path, **args)
        self.denied(404, self.second, path, **args)
        shift = self.write(path, clerk, **args)
        self.denied(409, self.a, path, **args)
        self.assertEqual(shift["expected"], 1200)
        original = shift["events"][0]
        self.denied(
            400, clerk, path, revision=shift["revision"], kind="count", amount=1100
        )
        shift = self.write(
            path,
            clerk,
            revision=shift["revision"],
            kind="count",
            amount=1100,
            reason="Ошибка в сумме покупки",
        )
        self.assertEqual(shift["difference"], -100)
        self.assertEqual(shift["unmatched"], [original["id"]])
        self.denied(409, self.a, path, revision=shift["revision"], kind="close")
        shift = self.write(
            path,
            clerk,
            revision=shift["revision"],
            kind="correct",
            entry=original["id"],
            amount=100,
            reason="Исправление по чеку",
        )
        self.assertEqual(shift["expected"], 1100)
        self.assertEqual(shift["events"][0], original)
        self.assertEqual(shift["events"][-1]["delta"], -100)
        self.denied(409, self.a, path, revision=shift["revision"], kind="close")
        shift = self.write(
            path, clerk, revision=shift["revision"], kind="count", amount=1100
        )
        closed = self.write(path, clerk, revision=shift["revision"], kind="close")
        self.assertIsNotNone(closed["closed"])
        self.assertEqual(closed["unmatched"], [])
        self.assertEqual(self.get("/" + path, self.reader), closed)
        self.assertIsNone(self.get()["cash"])
        self.denied(
            409,
            clerk,
            path,
            revision=closed["revision"],
            kind="expense",
            amount=10,
            reason="Поздно",
        )
        with s.db() as c:
            self.assertEqual(
                c.execute("SELECT count(*) FROM ledger WHERE name='owner'").fetchone()[
                    0
                ],
                1,
            )
            self.assertEqual(
                c.execute("SELECT status FROM bills WHERE id=?", (bill,)).fetchone()[0],
                "pending",
            )

    def test_shift_limit_and_shop_context(self):
        self.add("clerk", False, "read/owner", "issue/owner", "fulfill/owner")
        self.post(self.a, "shop/limits", name="clerk", ceiling=100)
        clerk = self.session("clerk")
        shift = self.write("shifts", clerk, opening=50)
        path = "shifts/" + str(shift["id"])
        self.denied(
            403, clerk, path, revision=0, kind="receipt", amount=101, reason="Чек"
        )
        self.denied(
            409, clerk, path, revision=0, kind="expense", amount=51, reason="Сдача"
        )
        self.assertEqual(self.get()["cash"]["events"], [])
        self.assertEqual(
            self.a.get(
                "/api/shiftbook", headers={"X-Mango-Shop": "second"}
            ).status_code,
            409,
        )

    def test_report_reconciles_and_blocks_stale_export(self):
        tz = dt.timezone(dt.timedelta(hours=3))
        day = dt.datetime.fromtimestamp(s.now(), tz).date() - dt.timedelta(days=2)
        then = int(dt.datetime.combine(day, dt.time(), tzinfo=tz).timestamp())
        with patch.object(s, "now", return_value=then):
            paid, cancelled, late = self.bill(), self.bill(), self.bill()
            self.post(self.a, f"bills/{paid}/simulate", result="paid")
            self.post(self.a, f"bills/{cancelled}/simulate", result="cancelled")
            self.bill(client=self.second)
            with patch.object(s, "now", return_value=then + 86400):
                self.bill()
                dates = {
                    "start": day.isoformat(),
                    "end": day.isoformat(),
                    "offset_minutes": 180,
                }
                report = self.get("/report", self.reader, **dates)
                self.assertFalse(report["incomplete"])
                self.assertEqual(report["counts"]["issued"], 3)
                self.assertEqual(report["counts"]["paid"], 1)
                self.assertEqual(report["counts"]["cancelled"], 1)
                self.assertEqual(
                    [v["id"] for v in report["rows"] if v["overdue"]], [late]
                )
                self.assertEqual(
                    self.get("/report", **dates)["counts"], report["counts"]
                )
                snapshot = dict(dates, revision=report["revision"])
                path = "/api/shiftbook/report.csv"
                self.assertEqual(
                    self.reader.get(path, params=snapshot).status_code, 403
                )
                response = self.a.get(path, params=snapshot).raise_for_status()
                rows = list(
                    csv.DictReader(
                        io.StringIO(response.content.decode("utf-8-sig")), delimiter=";"
                    )
                )
                self.assertEqual(len(rows), report["counts"]["issued"])
                self.assertEqual(sum(int(v["net"]) for v in rows), report["net"])
                self.assertEqual({v["currency"] for v in rows}, {"RUB"})
                self.post(self.a, f"bills/{late}/simulate", result="cancelled")
                self.assertEqual(self.a.get(path, params=snapshot).status_code, 409)
                self.assertEqual(self.get("/report", **dates)["counts"]["overdue"], 0)

    def test_refund_is_cumulative_and_has_one_detail_line(self):
        self.enterContext(patch.dict(os.environ, BANK_SHOP_OWNER="owner"))
        bid = self.bill(True)

        def check(row, cfg):
            row["_refund"] = 900
            return "partial_refund"

        with patch.object(payments, "reconcile", side_effect=check):
            for _ in range(2):
                self.post(self.a, f"bills/{bid}/check")
        report = self.get("/report", mode="test")
        self.assertEqual((report["net"], report["refund"]), (3200, 900))
        self.assertEqual(report["counts"]["refunds"], 1)
        self.assertEqual(len(report["rows"]), 1)
        self.assertTrue(report["incomplete"])
        self.assertEqual(self.get("/report")["counts"]["issued"], 0)
        with s.db(True) as c:
            c.execute("DELETE FROM refunds WHERE bill=?", (bid,))
        report = self.get("/report", mode="test")
        self.assertEqual(report["counts"]["review"], 1)
        self.assertIsNone(report["rows"][0]["net"])

    def test_registry_preview_integrity_and_separation(self):
        creator = self.add("author", False, "read/owner", "payroll/owner")
        bad = "code;kopecks\nTEST-001;90\nTEST-001;20\nBAD;-1"
        errors = self.write("preview", creator, text=bad, expected=110)
        self.assertEqual((errors["total"], errors["skipped"]), (90, 2))
        self.assertTrue(errors["errors"])
        self.assertFalse(errors["proof"])
        self.assertEqual(self.get()["registry"], [])
        payload = {"text": "code;kopecks\nTEST-001;90\nTEST-002;20", "expected": 110}
        self.denied(403, self.reader, "preview", **payload)
        preview = self.write("preview", creator, **payload)
        changed = dict(
            payload, text=payload["text"].replace("90", "89").replace(";20", ";21")
        )
        self.denied(409, creator, "registers", proof=preview["proof"], **changed)
        self.assertEqual(self.get()["registry"], [])
        request = dict(payload, proof=preview["proof"])
        with ThreadPoolExecutor(2) as pool:
            results = list(
                pool.map(
                    lambda _: self.write("registers", creator, **request), range(2)
                )
            )
        self.assertEqual(results[0]["id"], results[1]["id"])
        batch = results[0]
        action = f"registers/{batch['id']}/approve"
        self.denied(403, creator, action, revision=batch["revision"])
        self.denied(404, self.second, action, revision=batch["revision"])
        self.denied(409, self.a, action, revision="0" * 64)
        done = self.write(action, revision=batch["revision"])
        self.assertEqual(done["approved_by"], "owner")
        self.assertEqual(self.write(action, revision=batch["revision"]), done)
        self.assertEqual(self.get("", self.reader)["registry"], [])
        reordered = {
            "text": "code;kopecks\r\nTEST-002;20\r\nTEST-001;90",
            "expected": 110,
        }
        duplicate = self.write("preview", creator, **reordered)
        self.assertEqual(
            self.write("registers", creator, proof=duplicate["proof"], **reordered),
            done,
        )
        self.assertEqual(len(self.get()["registry"]), 1)
        with s.db() as c:
            self.assertEqual(
                c.execute("SELECT count(*) FROM ledger WHERE name='owner'").fetchone()[
                    0
                ],
                1,
            )
            self.assertEqual(c.execute("SELECT count(*) FROM payouts").fetchone()[0], 0)

    def test_delayed_refund_notification_reconciled_once(self):
        self.enterContext(
            patch.dict(os.environ, BANK_SHOP_OWNER="owner", BANK_YOOKASSA_HOOK="q" * 40)
        )
        bid = self.bill(True)
        with patch.object(payments, "reconcile", return_value="paid"):
            self.post(self.a, f"bills/{bid}/check")
        with s.db() as c:
            remote = c.execute(
                "SELECT remote FROM bills WHERE id=?", (bid,)
            ).fetchone()[0]

        def notify():
            self.a.post(
                "/hooks/yookassa/" + "q" * 40,
                json={
                    "type": "notification",
                    "event": "refund.succeeded",
                    "object": {
                        "id": "r-7",
                        "payment_id": remote,
                        "status": "succeeded",
                        "amount": {"currency": "RUB", "value": "41.00"},
                    },
                },
            ).raise_for_status()

        notify()
        notify()
        pending = self.get("/report", mode="test")
        self.assertEqual(pending["counts"]["review"], 1)
        self.assertEqual(pending["net"], 4100)
        with patch.object(payments, "reconcile", return_value="refunded"):
            self.post(self.a, f"bills/{bid}/check")
        notify()
        result = self.get("/report", mode="test")
        self.assertEqual(result["counts"]["review"], 0)
        self.assertEqual(result["counts"]["paid"], 1)
        self.assertEqual(result["counts"]["refunds"], 1)
        self.assertEqual(
            (result["gross"], result["refund"], result["net"]), (4100, 4100, 0)
        )
        with s.db() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM inbox").fetchone()[0], 1)
            self.assertEqual(
                c.execute("SELECT count(*) FROM refund_changes").fetchone()[0], 1
            )

    def test_registry_proof_is_bound_to_author_and_session(self):
        payroll = self.add("other", False, "read/owner", "payroll/owner")
        payload = {"text": "code;kopecks\nTEST-001;7", "expected": 7}
        proposed = self.write("preview", **payload)
        for invalid in (payroll, self.second, self.session("owner")):
            self.denied(409, invalid, "registers", proof=proposed["proof"], **payload)
        first = self.write("registers", proof=proposed["proof"], **payload)
        second = self.write("preview", self.second, **payload)
        self.assertIsNone(second["existing"])
        self.denied(
            422,
            payroll,
            f"registers/{first['id']}/approve",
            revision=first["revision"],
            amount=99,
        )
        self.assertEqual(self.get()["registry"], [first])

    def test_period_and_mode_validation(self):
        for params in (
            {"offset_minutes": 841},
            {"start": "2025-01-01", "end": "2024-02-05"},
            {"start": "2020-01-01", "end": "2024-02-05"},
            {"mode": "anything"},
            {"start": "bad"},
        ):
            self.assertIn(
                self.a.get("/api/shiftbook/report", params=params).status_code,
                (400, 422),
            )
        self.assertEqual(self.b.get("/api/shiftbook").status_code, 403)

    def test_expense_correction_replaces_latest_amount_only_in_own_shift(self):
        shift = self.write("shifts", opening=1000)
        path = f"shifts/{shift['id']}"
        state = self.write(
            path, kind="expense", revision=0, amount=700, reason="Выдача"
        )
        target = state["events"][0]["id"]
        for amount in (400, 250, 0):
            state = self.write(
                path,
                kind="correct",
                revision=state["revision"],
                entry=target,
                amount=amount,
                reason="Уточнили сумму",
            )
            self.assertEqual(state["expected"], 1000 - amount)
            self.assertEqual(state["unmatched"], [target])
        state = self.write(path, kind="count", revision=state["revision"], amount=1000)
        self.write(path, kind="close", revision=state["revision"])
        self.denied(409, self.a, "shifts", opening=5000)
        transfer = self.write("handoff", opening=5000)
        self.assertEqual(transfer["difference"], 4000)
        self.assertEqual(self.write("handoff", opening=1000)["first"], 5000)
        self.denied(409, self.a, "shifts", opening=1000)
        next_shift = self.write(
            "shifts",
            opening=200,
            previous=shift["id"],
            reason="Остальное изъяли до открытия",
        )
        self.assertEqual(next_shift["handoff"][0]["counted"], 5000)
        self.denied(
            404,
            self.a,
            f"shifts/{next_shift['id']}",
            kind="correct",
            revision=0,
            entry=target,
            amount=100,
            reason="Запись прошлой смены",
        )
        self.assertEqual(self.get()["cash"]["expected"], 200)

    def test_read_only_mode_isolation_and_private_fields(self):
        dummy = self.bill()
        with s.db(True) as c:
            c.execute(
                """UPDATE bills SET mode='live',gateway='yookassa',
                   url='https://example.invalid/hidden',remote='provider-secret',
                   title='=SUM(1+1)' WHERE id=?""",
                (dummy,),
            )
            before = dict(
                c.execute("SELECT * FROM bills WHERE id=?", (dummy,)).fetchone()
            )
        self.assertFalse(self.get("/report")["rows"])
        live = self.get("/report", mode="live")
        self.assertEqual(live["counts"]["issued"], 1)
        csv_file = (
            self.a.get(
                "/api/shiftbook/report.csv",
                params={"mode": "live", "revision": live["revision"]},
            )
            .raise_for_status()
            .text
        )
        self.assertNotIn("=SUM", csv_file)
        for response in (
            csv_file,
            str(live),
            str(self.get("/consult/" + dummy, self.reader)),
        ):
            self.assertNotIn("provider-secret", response)
            self.assertNotIn("example.invalid", response)
        with s.db() as c:
            self.assertEqual(
                dict(c.execute("SELECT * FROM bills WHERE id=?", (dummy,)).fetchone()),
                before,
            )
