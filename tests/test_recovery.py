"""Transfer checks on the pre-migration schema, with no index on sent.tx."""

import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import recovery
import store


class TransferIntegrity(unittest.TestCase):
    def database(self, count):
        c = self.enterContext(closing(sqlite3.connect(":memory:")))
        c.execute("PRAGMA foreign_keys=ON")
        c.executescript(store.SCHEMA)
        c.executescript("""
            INSERT INTO users(name) VALUES ('aa'), ('bb');
            INSERT INTO profiles(name,label,suffix) SELECT name,name,'0000' FROM users;
            INSERT INTO ledger(tx,name,amount,title,category,day)
            VALUES ('start','aa',10000,'start','demo','2026-01-01');
        """)
        c.executemany(
            "INSERT INTO sent VALUES ('aa',?,'demo',?)",
            [(str(i), f"tx{i}") for i in range(count)],
        )
        c.execute("""INSERT INTO ledger(tx,name,counterparty,amount,title,category,day)
            SELECT tx,'aa','bb',-1,'out','demo','2026-01-02' FROM sent
            UNION ALL
            SELECT tx,'bb','aa',1,'in','demo','2026-01-02' FROM sent""")
        c.commit()
        return c

    def test_missing_transfer_even_when_counts_and_amounts_match(self):
        c = self.database(2)
        c.execute("UPDATE sent SET tx='tx0' WHERE tx='tx1'")
        with self.assertRaisesRegex(ValueError, "Проводка без перевода"):
            recovery.integrity(c)

    def test_non_transfer_balance_does_not_require_sent(self):
        self.assertEqual(recovery.integrity(self.database(0))["ledger"], (1, 10000))

    def test_transfer_id_uses_sent_collation(self):
        c = self.database(1)
        # A more permissive ledger can pass the pair check for a wrong ID.
        c.execute("""CREATE TEMP VIEW ledger AS
            SELECT id,tx COLLATE NOCASE AS tx,name,counterparty,amount FROM main.ledger""")
        c.execute("UPDATE sent SET tx='TX0'")
        with self.assertRaisesRegex(ValueError, "Проводка без перевода"):
            recovery.integrity(c)

    def test_null_transfer_id_is_not_covered_by_other_transfers(self):
        c = self.database(2)
        c.execute("""CREATE TEMP VIEW ledger AS
            SELECT id,nullif(tx,'tx1') AS tx,name,counterparty,amount FROM main.ledger""")
        c.execute("DELETE FROM sent WHERE tx='tx1'")
        with self.assertRaisesRegex(ValueError, "Проводка без перевода"):
            recovery.integrity(c)

    def test_read_only_integrity_avoids_quadratic_transfer_scan(self):
        def work(count):
            c = self.database(count)
            c.execute("PRAGMA automatic_index=OFF")
            c.execute("PRAGMA query_only=ON")
            ticks = 0

            def progress():
                nonlocal ticks
                ticks += 1
                return 0

            c.set_progress_handler(progress, 1000)
            try:
                totals = recovery.integrity(c)
            finally:
                c.set_progress_handler(None, 0)
            self.assertEqual(totals["ledger"], (2 * count + 1, 10000))
            return ticks

        # Count SQLite VM work, independent of host speed. Quadrupling the
        # transfers allows room for sorting but not a 16-fold nested scan.
        small = work(256)
        self.assertLess(work(1024), 8 * small)
