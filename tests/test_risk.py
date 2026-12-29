"""Offline anti-fraud contract. Labels and captions are never detector inputs."""

from unittest.mock import patch

from test_release import Lab, uid

import store as s
import transfer_guard as guard
import validation_lab as lab


class Limits(Lab):
    def pref(self, **values):
        version = self.a.get("/api/transfer-controls").json()["version"]
        self.post(self.a, "transfer-controls", version=version, **values)

    def order(self, amount, **values):
        return dict(key=uid(), amount=amount, recipient="client", **values)

    def test_pressure_stops_before_hold_or_approval(self):
        for amount in (1, 10_000, guard.LARGE):
            order = self.order(amount, pressure=True)
            preview = self.post(self.a, "transfer/preview", **order)
            self.assertTrue(preview["blocked"])
            self.assertIn("pressure", preview["alerts"])
            self.assertNotIn("expected", preview)
            self.assertEqual(self.a.post("/api/transfer", json=order).status_code, 409)
        self.assertTrue(
            self.post(
                self.a, "transfer/preview", **self.order(99_999_999, pressure=True)
            )["blocked"]
        )
        for invalid in ("false", 1, None):
            self.assertEqual(
                self.a.post(
                    "/api/transfer", json=self.order(1, pressure=invalid)
                ).status_code,
                422,
            )
        self.assertEqual(self.a.get("/api/state").json()["balance"], 10_000_000)
        with s.db() as c:
            for table in ("sent", "holds", "permissions", "transfer_clock"):
                self.assertEqual(
                    c.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0
                )

    def test_window_uses_kopecks_and_previous_debits_only(self):
        self.pref(minute=70_001)
        start = s.now()
        with patch.object(s, "now", return_value=start):
            self.assertFalse(
                self.post(self.a, "transfer/preview", **self.order(80_000))["pause"]
            )
            self.post(self.a, "transfer", **self.order(40_000))
        with patch.object(s, "now", return_value=start + 59):
            self.assertFalse(
                self.post(self.a, "transfer/preview", **self.order(23_000))["pause"]
            )
            order = self.order(23_001)
            preview = self.post(self.a, "transfer/preview", **order)
            self.assertTrue(preview["pause"])
            self.assertIn("velocity", preview["alerts"])
            self.assertEqual(preview["ready"], start + 119)
        with patch.object(s, "now", return_value=start + 60):
            self.assertFalse(self.post(self.a, "transfer/preview", **order)["pause"])
            self.assertEqual(
                self.a.post(
                    "/api/transfer", json=dict(order, expected=preview["expected"])
                ).status_code,
                409,
            )
        self.pref(minute=0)
        with patch.object(s, "now", return_value=start + 20):
            self.assertFalse(
                self.post(self.a, "transfer/preview", **self.order(40_000))["pause"]
            )

    def test_old_mandatory_checks_survive_without_risk_label(self):
        for amount, previous, first, cooldown, reason in [
            (guard.LARGE, 0, True, False, "large"),
            (guard.LARGE, 0, False, True, "cooldown"),
            (20_000, 50_000, False, False, "series"),
        ]:
            result = guard.assess(
                amount,
                previous=previous,
                first_large=first,
                delay_active=cooldown,
                threshold=70_000,
                pressure=False,
            )
            self.assertEqual(result.mandatory, (reason,))
            self.assertFalse(result.alerts)
            self.assertTrue(result.stop)

    def test_signal_independent_of_comment_and_training_label(self):
        self.assertFalse(
            self.post(
                self.a,
                "transfer/preview",
                **self.order(100, note="Малая сумма под давлением"),
            )["pause"]
        )
        original = lab.SAMPLES
        changed = tuple(
            (str(i), *row[1:-1], not row[-1]) for i, row in enumerate(original)
        )
        before = self.a.get("/api/validation").json()
        with patch.object(lab, "SAMPLES", changed):
            other = self.a.get("/api/validation").json()
        self.assertNotEqual(before["version"], other["version"])
        self.assertEqual(other["risk_score"]["tp"], before["risk_score"]["fp"])
        self.assertEqual(other["risk_score"]["fp"], before["risk_score"]["tp"])
        for score in ("baseline", "score", "risk_score", "unreported_score"):
            self.assertEqual(sum(before[score].values()), len(original))

    def test_transfer_uses_one_instant_across_midnight(self):
        self.pref(daily=1500)
        instant = s.now() // 86400 * 86400 + 86399
        original = guard.validate

        def boundary(*args, **kwargs):
            result = original(*args, **kwargs)
            clock.return_value += 1
            return result

        with (
            patch.object(s, "now", return_value=instant) as clock,
            patch.object(guard, "validate", side_effect=boundary),
        ):
            api = self.session("owner")
            tx = self.post(api, "transfer", **self.order(1500))["tx"]
        with s.db() as c:
            self.assertEqual(
                c.execute("SELECT at FROM transfer_clock WHERE tx=?", (tx,)).fetchone()[
                    0
                ],
                instant,
            )
            self.assertEqual(
                c.execute("SELECT day FROM ledger WHERE tx=?", (tx,)).fetchone()[0],
                guard.utc_day(instant),
            )
