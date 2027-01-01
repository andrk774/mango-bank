import unittest
import uuid

from test_release import Lab

from compare_control import Experiment, experiment, proportion


class Experiments(unittest.TestCase):
    def session(self, i, **changes):
        return {
            "owner": i,
            "created": 5,
            "variant": "A",
            "seen": 10,
            "accepted": 20,
            "answered": 15,
            "declined": None,
            "kind": "loan",
            "version": "old",
        } | changes

    def test_maturity_order_and_split(self):
        data = [self.session(i, variant="A" if i < 95 else "B") for i in range(100)]
        data.extend(
            [
                self.session("x", accepted=9),
                self.session("y", seen=999999, accepted=None, answered=None),
                self.session(0, variant="B"),
                self.session(1, version="new"),
            ]
        )
        result = experiment(data, 1000000, Experiment())
        self.assertTrue(result["imbalance"])
        self.assertEqual(result["excluded"], {"order": 1, "waiting": 1})
        self.assertEqual(result["mixed"], 1)
        self.assertEqual(len(result["segments"]), 3)
        self.assertLess(proportion(3, 3)["low"], 1)
        self.assertFalse(result["meets_goal"])

    def test_mix_and_refusals(self):
        data = [
            self.session(
                i,
                variant="A" if i < 10 else "B",
                kind="loan" if 4 <= i < 11 else "deposit",
                accepted=20 if 4 <= i < 11 else None,
                declined=None if 4 <= i < 11 else 15,
            )
            for i in range(20)
        ]
        result = experiment(data, 1000000, Experiment(goal=200))
        self.assertEqual([g["adjusted"] for g in result["groups"]], [0.5, 0.5])
        self.assertTrue(result["review"])


class Access(Lab):
    def test_second_browser_preserves_profile_assignment(self):
        sessions = [
            self.post(
                client,
                "compare/start",
                event=uuid.uuid4().hex,
                kind="loan",
                amount=10000000,
                months=12,
            )
            for client in [self.a, self.session("owner")]
        ]
        self.assertNotEqual(sessions[0]["id"], sessions[1]["id"])
        self.assertIn(sessions[0]["variant"], ("A", "B"))
        self.assertEqual(sessions[0]["variant"], sessions[1]["variant"])

    def test_role(self):
        path = "/api/compare/control/experiment"
        self.assertEqual(self.a.post(path, json={}).status_code, 403)
        self.add("mentor", False, "manager").post(path, json={}).raise_for_status()
