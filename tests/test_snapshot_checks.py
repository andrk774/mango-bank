import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from unittest.mock import patch

from test_release import Lab, uid

import recovery
import store as s


class SnapshotChecks(Lab):
    def send(self, amount=10000):
        return self.post(
            self.a, "transfer", key=uid(), recipient="client", amount=amount
        )["tx"]

    def test_over_refund_uses_posted_returns_only(self):
        original = self.send()
        for value in (6000, 4000):
            tx = self.post(
                self.b,
                "transfer",
                key=uid(),
                recipient="owner",
                amount=value,
                return_of=original,
            )["tx"]
        with s.db(True) as c:
            recovery.integrity(c)
            c.execute("UPDATE ledger SET amount=amount*3/2 WHERE tx=?", (tx,))
            with self.assertRaisesRegex(ValueError, "Возврат"):
                recovery.integrity(c)

    def test_wrong_owner(self):
        bill = self.bill()
        with s.db(True) as c:
            c.execute("INSERT INTO merchant_orders VALUES('client','X',?)", (bill,))
            with self.assertRaisesRegex(ValueError, "Владелец"):
                recovery.integrity(c)

    def test_summary(self):
        with s.db(True) as c:
            c.execute("INSERT INTO families VALUES('f','owner','Дом',0)")
            for n in range(5):
                c.execute("INSERT INTO users(name) VALUES (?)", (f"new{n}",))
                c.execute(
                    "INSERT INTO profiles(name,label,suffix) VALUES (?,'test','0000')",
                    (f"new{n}",),
                )
                c.execute(
                    "INSERT INTO family_access VALUES (?,'f',?,2000000000,NULL)",
                    (n, f"new{n}"),
                )
        path = recovery.snapshot("example.sqlite")
        for n in range(3):
            self.send(1000 + n)
        self.assertEqual(recovery.status(s.HOME)["transfers_since_snapshot"], 3)
        with (
            patch.object(recovery, "time") as clock,
            patch("recovery.copy_database", side_effect=lambda a, b: a.backup(b)),
        ):
            clock.monotonic.side_effect = (0, 2, 3, 11, 13)
            report = recovery.restore(path, s.HOME / "recovered")
        self.assertEqual(
            report["steps_seconds"], {"transfer": 2, "migration": 8, "verification": 3}
        )
        self.assertEqual(report["seconds"], 13)
        self.assertEqual(report["snapshot"]["revoked"]["family_access"], 5)
        self.assertEqual(
            report["snapshot"]["minimum_reader_schema"], recovery.controls.VERSION
        )

    def test_wal_probe_and_timeout(self):
        sample = s.HOME / "file"
        sample.write_bytes(b"abc")
        minimum = recovery.required_space(sample)
        (s.HOME / "file-wal").write_bytes(b"def")
        self.assertGreater(recovery.required_space(sample), minimum)
        with (
            patch("recovery.os.link", side_effect=OSError()),
            patch("recovery.copy_database") as backup,
        ):
            with self.assertRaisesRegex(OSError, "жёсткую"):
                recovery.snapshot("blocked.sqlite")
            backup.assert_not_called()
        with (
            patch("recovery.time.monotonic", side_effect=[0, 31]),
            self.assertRaises(TimeoutError),
        ):
            recovery.snapshot("blocked.sqlite")
        self.assertFalse((s.HOME / "blocked.sqlite").exists())

    def test_race_and_too_new(self):
        def save(name):
            try:
                return recovery.snapshot(name)
            except FileExistsError:
                return None

        with ThreadPoolExecutor(2) as pool:
            (path,) = filter(None, pool.map(save, ["Demo.sqlite", "demo.sqlite"]))
        with closing(sqlite3.connect(path)) as c:
            recovery.integrity(c)
            c.execute("PRAGMA user_version=999")
        with patch("recovery.copy_database") as backup:
            with self.assertRaisesRegex(ValueError, "Схема 999"):
                recovery.restore(path, s.HOME / "newer")
            backup.assert_not_called()

    def test_health_uses_last_valid_snapshot(self):
        with patch.object(s, "now", return_value=s.now() - 60):
            good = recovery.snapshot("good.sqlite")
        for i in range(3):
            self.send(2000 + i)
        latest = recovery.snapshot("latest.sqlite")
        with closing(sqlite3.connect(latest)) as c:
            c.execute("DELETE FROM sent")
            c.commit()
        (s.HOME / "broken.sqlite").write_bytes(b"bad")
        self.assertEqual(recovery.newest(s.HOME, usable=True)[0], good)
        self.assertEqual(recovery.status(s.HOME)["transfers_since_snapshot"], 3)
