"""Snapshots are immutable, never restored over a running database."""

import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing, contextmanager
from pathlib import Path

import controls
import store as s
import transfer_schedules


def integrity(c):
    if (
        c.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
        or c.execute("PRAGMA foreign_key_check").fetchone()
    ):
        raise ValueError("Повреждена структура или связи")
    if (
        c.execute(
            """SELECT tx FROM ledger WHERE counterparty IS NOT NULL GROUP BY tx
        HAVING count(*)!=2 OR sum(amount)!=0 OR count(distinct name)!=2"""
        ).fetchone()
        or c.execute(
            """SELECT 1 FROM sent s LEFT JOIN ledger a ON a.tx=s.tx AND a.name=s.name
           LEFT JOIN ledger b ON b.tx=s.tx AND b.name=a.counterparty
           WHERE a.id IS NULL OR a.amount>=0 OR b.id IS NULL OR b.counterparty IS NOT a.name OR a.amount!=-b.amount"""
        ).fetchone()
    ):
        raise ValueError("Нарушена парность переводов")
    # Read unindexed sent.tx once. COALESCE keeps the value but drops
    # ledger's implicit collation, preserving the comparison sent.tx = l.tx.
    if c.execute(
        """SELECT 1 FROM ledger l WHERE counterparty IS NOT NULL
           AND (l.tx IS NULL OR coalesce(l.tx,NULL) NOT IN
                (SELECT tx FROM sent WHERE tx IS NOT NULL))"""
    ).fetchone():
        raise ValueError("Проводка без перевода")
    version = c.execute("PRAGMA user_version").fetchone()[0]
    if (
        version >= 6
        and c.execute(
            """SELECT 1 FROM transfer_returns r
           JOIN sent p ON p.name=r.owner AND p.k=r.k
           JOIN ledger debit ON debit.name=p.name AND debit.tx=p.tx
           JOIN ledger credit ON credit.name=r.owner AND credit.tx=r.original
           GROUP BY r.owner,r.original
           HAVING credit.amount<=0 OR sum(-debit.amount)>credit.amount
              OR max(debit.counterparty IS NOT credit.counterparty)"""
        ).fetchone()
    ):
        # Pending requests (no sent row) did not move funds.
        raise ValueError("Возврат не соответствует зачислению")
    if (
        version >= 7
        and c.execute(
            """SELECT 1 FROM merchant_orders m LEFT JOIN bills b ON m.bill=b.id
           WHERE b.id IS NULL OR m.owner IS NOT b.name"""
        ).fetchone()
    ):
        raise ValueError("Владелец заказа не совпадает со счётом")
    if c.execute("PRAGMA user_version").fetchone()[0] >= 2:
        if c.execute(
            "SELECT 1 FROM bills b LEFT JOIN checks j ON b.id=j.bill WHERE j.bill IS NULL"
        ).fetchone():
            raise ValueError("Счёт без состояния проверки")
        if (
            c.execute("SELECT coalesce(sum(income-spent),0) FROM monthly").fetchone()[0]
            != c.execute("SELECT coalesce(sum(amount),0) FROM entries").fetchone()[0]
        ):
            raise ValueError("Неверная сумма в журнале")
    if (
        c.execute("PRAGMA user_version").fetchone()[0] >= 11
        and c.execute(
            """SELECT 1 FROM net_bills b LEFT JOIN net_receipts r ON b.id=r.bill
               LEFT JOIN ledger l ON l.name=r.payer AND l.tx=r.tx
               WHERE (r.bill IS NOT NULL AND (
                    l.id IS NULL OR l.amount!=-r.amount OR l.counterparty IS NOT NULL OR l.category!='Связь'
                    OR b.amount!=r.amount+b.external+b.discount
                    OR (b.credited IS NULL AND b.next_check IS NULL)))
                  OR (r.bill IS NULL AND (
                        (b.credited IS NOT NULL AND b.amount!=b.external+b.discount)
                     OR (b.credited IS NULL AND (b.next_check IS NOT NULL OR b.discount>0 OR b.external=b.amount))))
                  OR (b.credited IS NULL AND b.restored IS NOT NULL)
                  OR (b.credited IS NOT NULL AND (b.restored IS NULL)=(b.next_check IS NULL))
               UNION ALL
               SELECT 1 FROM ledger l LEFT JOIN net_receipts r ON r.payer=l.name AND r.tx=l.tx
               WHERE l.category='Связь' AND l.amount<0 AND l.counterparty IS NULL AND r.bill IS NULL
               LIMIT 1"""
        ).fetchone()
    ):
        raise ValueError("Чек интернета не соответствует списанию или сумме счёта")
    return {
        k: c.execute(f"SELECT count(*),coalesce(sum(amount),0) FROM {k}").fetchone()[:]
        for k in ("ledger", "entries", "budgets", "bills")
    }


def sanitize(c):
    if c.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='transfer_stop'"
    ).fetchone():
        c.execute(
            "UPDATE transfer_stop SET release_at=NULL, version=version+1 WHERE release_at IS NOT NULL"
        )
    if c.execute("PRAGMA user_version").fetchone()[0] >= 11:
        import internet
        import line_support

        internet.cancel_permissions(c)
        line_support.sanitize(c)
    if c.execute("PRAGMA user_version").fetchone()[0] >= 10:
        # A restore must never revive a handoff, temporary consent or authorization.
        c.execute("DELETE FROM cs_screen")
        c.execute("DELETE FROM cs_grants")
        c.execute("DELETE FROM cs_delivery WHERE handed IS NULL")
        c.execute("UPDATE safety_shops SET approved_by=NULL")
        c.execute("UPDATE safety_calls SET closed=? WHERE closed IS NULL", (s.now(),))
        c.execute(
            "UPDATE safety_reviews SET state='cancelled',payload='' WHERE state='waiting'"
        )
    if c.execute("PRAGMA user_version").fetchone()[0] >= 8:
        transfer_schedules.revoke(c)
    if c.execute("PRAGMA user_version").fetchone()[0] >= 6:
        c.execute("DELETE FROM guard_visibility")
        c.execute("DELETE FROM family_handover")
        c.execute(
            "UPDATE guard_consent SET status='invited',updated=0 WHERE status='accepted'"
        )
    if c.execute("PRAGMA user_version").fetchone()[0] >= 5:
        c.execute("DELETE FROM family_access WHERE accepted IS NULL")
    for t in ("sessions", "attempts", "oidc"):
        c.execute("DELETE FROM " + t)
    c.execute("DELETE FROM approvals")
    if c.execute("PRAGMA user_version").fetchone()[0] >= 3:
        c.execute("DELETE FROM receipts")
        c.execute("DELETE FROM inbox")
        c.execute(
            "UPDATE checks SET due=NULL WHERE bill IN (SELECT id FROM bills WHERE remote IS NULL)"
        )
        c.execute("UPDATE permissions SET state='revoked' WHERE state='pending'")
    if c.execute("PRAGMA user_version").fetchone()[0] >= 4:
        c.execute("DELETE FROM confirmations")
        c.execute("DELETE FROM heartbeat")
        c.execute("UPDATE holds SET state='revoked' WHERE state='waiting'")
    c.execute("UPDATE checks SET lease=NULL,until_at=0")
    c.commit()
    c.execute("VACUUM")
    integrity(c)


def required_space(source):
    size = source.stat().st_size
    try:
        size += Path(str(source) + "-wal").stat().st_size
    except FileNotFoundError:
        pass
    return 3 * size + 2**20


@contextmanager
def reserve_name(root, filename):
    # O_EXCL protects both case-sensitive and case-insensitive volumes.
    lock = root / ("." + filename.casefold() + ".creating")
    lock.touch(mode=0o600, exist_ok=False)
    try:
        if any(p.name.casefold() == filename.casefold() for p in root.iterdir()):
            raise FileExistsError(filename)
        yield
    finally:
        lock.unlink()


def copy_database(original, copy, timeout=30):
    deadline = time.monotonic() + timeout

    def progress(status, remaining, total):
        if status != sqlite3.SQLITE_DONE and time.monotonic() >= deadline:
            raise TimeoutError("База занята или перенос превысил лимит времени")

    original.backup(copy, pages=256, progress=progress, sleep=0.05)


def version_info(c):
    version = c.execute("PRAGMA user_version").fetchone()[0]
    if version > controls.VERSION:
        raise ValueError(
            f"Схема {version} требует сборку с поддержкой этой версии. Доступна {controls.VERSION}."
        )
    return {"schema": version, "minimum_reader_schema": version}


def revocations(c):
    result = {}
    for table, where in (
        ("family_access", "accepted IS NULL"),
        ("guard_consent", "status='accepted'"),
        ("transfer_schedules", "state='active'"),
        ("permissions", "state='pending'"),
        ("holds", "state='waiting'"),
        ("cs_grants", "1"),
        ("sessions", "1"),
    ):
        if c.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone():
            result[table] = c.execute(
                f"SELECT count(*) FROM {table} WHERE {where}"
            ).fetchone()[0]
    return result


def describe(c):
    info = version_info(c)
    info["created"] = created_at(c)
    info["revoked"] = {}
    if c.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='snapshot_revoked'"
    ).fetchone():
        info["revoked"] = dict(c.execute("SELECT consent,n FROM snapshot_revoked"))
    return info


def snapshot(filename, folder=None):
    if not re.fullmatch("[A-Za-z0-9_-][A-Za-z0-9._-]{0,100}\\.sqlite", filename):
        raise ValueError("Укажите имя новой копии .sqlite")
    root = Path(folder or s.HOME)
    target = root / filename
    if shutil.disk_usage(root).free < required_space(s.HOME / "bank.db"):
        raise OSError("Недостаточно места для копии")
    with reserve_name(root, filename), tempfile.TemporaryDirectory(dir=root) as tmp:
        draft = Path(tmp) / "snapshot"
        draft.touch(mode=0o600)
        try:
            probe = Path(tmp) / "probe"
            os.link(draft, probe)
            probe.unlink()
        except OSError as exc:
            raise OSError("Не удалось создать жёсткую ссылку в каталоге копий") from exc
        with (
            closing(sqlite3.connect(s.HOME / "bank.db", timeout=0.1)) as original,
            closing(sqlite3.connect(draft)) as copy,
        ):
            version_info(original)
            copy_database(original, copy)
            created = s.now()
            copy.execute("PRAGMA journal_mode=DELETE")
            copy.execute("PRAGMA foreign_keys=ON")
            counts = revocations(copy)
            sanitize(copy)
            copy.execute(
                "CREATE TABLE IF NOT EXISTS snapshot_revoked(consent TEXT PRIMARY KEY,n INTEGER)"
            )
            copy.execute("DELETE FROM snapshot_revoked")
            copy.executemany("INSERT INTO snapshot_revoked VALUES(?,?)", counts.items())
            # Persist the creation time in the snapshot, not its filesystem timestamp.
            copy.execute(
                "CREATE TABLE IF NOT EXISTS snapshot_time (created INTEGER NOT NULL)"
            )
            copy.execute("DELETE FROM snapshot_time")
            copy.execute("INSERT INTO snapshot_time VALUES(?)", (created,))
            copy.commit()
        os.link(draft, target)
    return target


def balances(c):
    personal = tuple(
        c.execute("SELECT name,sum(amount) FROM ledger GROUP BY name ORDER BY name")
    )
    journal = tuple(
        c.execute("SELECT name,sum(amount) FROM entries GROUP BY name ORDER BY name")
    )
    wallets = ()
    if c.execute("PRAGMA user_version").fetchone()[0] >= 4:
        wallets = tuple(
            c.execute("SELECT owner,id,balance FROM balances ORDER BY owner,id")
        )
        if (
            any(row[2] < 0 for row in wallets)
            or c.execute("""SELECT 1 FROM moves m
          JOIN wallets a ON m.src=a.id JOIN wallets b ON m.dst=b.id
          WHERE m.owner!=a.owner OR m.owner!=b.owner""").fetchone()
        ):
            raise ValueError("Нарушен учёт кошельков")
    shared = ()
    if c.execute("PRAGMA user_version").fetchone()[0] >= 5:
        shared = tuple(
            c.execute(
                "SELECT family,count(*),sum(amount) FROM family_entries GROUP BY family ORDER BY family"
            )
        )
    return personal, journal, wallets, shared


def bill_states(c):
    return tuple(c.execute("SELECT id, status FROM bills ORDER BY id"))


def created_at(c):
    if not c.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='snapshot_time'"
    ).fetchone():
        return None
    count, created = c.execute(
        "SELECT count(*),min(created) FROM snapshot_time"
    ).fetchone()
    if count != 1 or not isinstance(created, int) or created < 0:
        raise ValueError("Некорректное время создания копии")
    return created


def restore(filename, folder):
    start = time.monotonic()
    source = Path(filename).resolve(strict=True)
    target = Path(folder).absolute()
    if target.exists():
        raise FileExistsError("Выберите новый каталог")
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        draft = Path(tmp) / "bank.db"
        draft.touch(mode=0o600)
        with (
            closing(
                sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)
            ) as original,
            closing(sqlite3.connect(draft)) as copy,
        ):
            version_info(original)
            copy_database(original, copy)
            transferred = time.monotonic()
            copy.execute("PRAGMA journal_mode=DELETE")
            copy.execute("PRAGMA foreign_keys=ON")
            before = integrity(copy)
            accounts = balances(copy)
            statuses = bill_states(copy)
            info = describe(copy)
            created = info["created"]
            copy.execute("DROP TABLE IF EXISTS snapshot_revoked")
            if created is not None:
                copy.execute("DROP TABLE snapshot_time")
                copy.commit()
            copy.commit()
            checked = time.monotonic()
            controls.migrate(copy)
            migrated = time.monotonic()
            sanitize(copy)
            if statuses != bill_states(copy):
                raise ValueError("Статусы счетов после восстановления изменились")
            if before != integrity(copy) or accounts != balances(copy):
                raise ValueError("Суммы после миграции изменились")
            if any(
                copy.execute(f"SELECT 1 FROM {t}").fetchone()
                for t in ("sessions", "oidc", "attempts", "approvals")
            ):
                raise ValueError("Не очищены сессии или допуски")
        target.mkdir(mode=0o700)
        (target / "OFFLINE").touch(mode=0o600)
        os.link(draft, target / "bank.db")
    end = time.monotonic()
    return {
        "snapshot": info,
        "steps_seconds": {
            "transfer": round(transferred - start, 3),
            "migration": round(migrated - checked, 3),
            "verification": round(checked - transferred + end - migrated, 3),
        },
        "restored": str(target),
        "at": s.now(),
        "seconds": round(end - start, 3),
        "totals": before,
        "statuses": True,
        "backup_age_seconds": max(0, s.now() - created)
        if created is not None
        else None,
    }


def drill(copy):
    started = time.monotonic()
    with tempfile.TemporaryDirectory(dir=s.HOME) as tmp:
        info = restore(copy, Path(tmp) / "drill")
        with closing(sqlite3.connect(Path(tmp) / "drill" / "bank.db")) as c:
            integrity(c)
            c.execute("SELECT * FROM profiles LIMIT 1").fetchone()
        subprocess.run(
            [
                sys.executable,
                "-c",
                """
import store as s
from starlette.requests import Request
from uuid import uuid4
if not (s.HOME/"OFFLINE").is_file():raise RuntimeError("Not isolated")
name="drill"+uuid4().hex
pw=s.token()
s.account(name,pw)
token=s.login(name,pw,"local-drill")
req=Request({"type":"http","headers":[(b"cookie",(s.COOKIE+"="+token).encode())]})
with s.db() as c:
    if s.user(c,req)!=name:raise RuntimeError("Session failed")
""",
            ],
            cwd=Path(__file__).resolve().parent,
            env=dict(
                BANK_HOME=info["restored"],
                PAYMENT_MODE="offline",
                PYTHONDONTWRITEBYTECODE="1",
                PATH=os.environ["PATH"],
                # Windows needs its system directory to load the socket provider.
                **({"SystemRoot": os.environ["SystemRoot"]} if os.name == "nt" else {}),
            ),
            check=True,
            timeout=30,
        )
        info.update(login=True, relations=True, balances=True)
        del info["restored"]
    info["drill_seconds"] = round(time.monotonic() - started, 3)
    with s.db(True) as c:
        c.execute(
            """INSERT INTO practice_drills(at,age,ms,entries,bills) VALUES(?,?,?,?,?)""",
            (
                s.now(),
                info["backup_age_seconds"],
                round(info["drill_seconds"] * 1000),
                info["totals"]["ledger"][0],
                info["totals"]["bills"][0],
            ),
        )
        controls.event(c, "maintenance", "restore.verified")
    return info


def newest(folder, *, usable=False):
    # Keep drill-latest strict. For the health summary, ignore damaged or
    # incompatible snapshots and verify candidates newest first.
    files = []
    for path in Path(folder).glob("*.sqlite"):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            with closing(
                sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)
            ) as c:
                stamp = created_at(c)
            files.append(
                (
                    stamp is not None,
                    stamp or 0,
                    path.stat().st_mtime_ns,
                    path.name,
                    path,
                    stamp,
                )
            )
        except (sqlite3.DatabaseError, ValueError, OSError):
            if not usable:
                raise
    for *_, path, stamp in sorted(files, reverse=True):
        if usable:
            try:
                with closing(
                    sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)
                ) as c:
                    version_info(c)
                    integrity(c)
                    balances(c)
            except (sqlite3.DatabaseError, ValueError, OSError):
                continue
        return path, stamp
    return None, None


def status(folder):
    root = Path(folder)
    path, stamp = newest(root, usable=True)
    info, delta = None, None
    if path:
        with closing(
            sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)
        ) as copy:
            info = describe(copy)
            # sent is append-only. Count completed transfers, never both ledger sides.
            previous = copy.execute("SELECT count(*) FROM sent").fetchone()[0]
    with s.db() as c:
        if info:
            delta = max(
                0, c.execute("SELECT count(*) FROM sent").fetchone()[0] - previous
            )
        last = c.execute(
            "SELECT max(at) FROM audit WHERE event='restore.verified'"
        ).fetchone()[0]
    return {
        "snapshot": info,
        "transfers_since_snapshot": delta,
        "free_bytes": shutil.disk_usage(root).free,
        "backup_age_seconds": max(0, s.now() - stamp) if stamp is not None else None,
        "restore_age_seconds": s.now() - last if last else None,
    }


def latest(folder):
    path, _ = newest(folder)
    if path is None:
        raise ValueError("Нет копии для испытания")
    return drill(path)
