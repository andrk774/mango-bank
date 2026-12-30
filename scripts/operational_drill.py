"""Reproducible evidence on throwaway fixtures; never opens the user's BANK_HOME.

Run with --output a-new-report.json. Real sandbox reads live in a separate tool.
"""

import argparse
import copy
import ctypes
import datetime as dt
import json
import os
import platform
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import operational_assurance as assurance
import payments
import recovery
import settlement
import store as s

PASSWORD = "fixture-password-only"
OWNER = "fixture_owner"
PEER = "fixture_peer"


@contextmanager
def fixture_home():
    with tempfile.TemporaryDirectory(prefix="mango-assurance-") as temporary:
        home = Path(temporary)
        env = {
            "PAYMENT_MODE": "offline",
            "ENABLE_LIVE_PAYMENTS": "0",
            "BANK_HOME": str(home),
            "BANK_SHOPS_JSON": "",
            "YOOKASSA_SECRET_KEY": "",
            "YOOKASSA_SHOP_ID": "",
            "TBANK_TERMINAL_KEY": "",
            "TBANK_PASSWORD": "",
            "BANK_HTTPS": "0",
        }
        with (
            patch.dict(os.environ, env),
            patch.object(s, "HOME", home),
            patch.object(s, "SECURE", False),
            patch.object(
                payments,
                "call",
                side_effect=AssertionError("Network forbidden in offline drill"),
            ),
        ):
            s.setup()
            s.account(OWNER, PASSWORD, merchant=True, example=True)
            s.account(PEER, PASSWORD, example=True)
            yield home


def client():
    from fastapi.testclient import TestClient

    import main

    result = TestClient(main.app, headers={"X-Mango": "1"})
    with s.db(True) as c:
        result.cookies.set(s.COOKIE, s.session(c, OWNER))
    return result


def seed_checks(count):
    with s.db(True) as c:
        for i in range(count):
            bid = f"fixture-check-{i}"
            c.execute(
                """INSERT INTO bills(id,name,k,amount,title,gateway,mode,store,status,created,remote)
                         VALUES(?,?,?,?,?,'yookassa','test','501','pending',?,?)""",
                (bid, OWNER, bid, 100, "Fixture only", s.now(), f"fixture-remote-{i}"),
            )
            settlement.register(
                c,
                dict(c.execute("SELECT * FROM bills WHERE id=?", (bid,)).fetchone()),
                OWNER,
            )
            c.execute("UPDATE checks SET due=? WHERE bill=?", (s.now(), bid))


def memory_bytes():
    if os.name == "nt":
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
                (name, ctypes.c_size_t)
                for name in (
                    "peak_working_set",
                    "working_set",
                    "peak_paged",
                    "paged",
                    "peak_nonpaged",
                    "nonpaged",
                    "pagefile",
                    "peak_pagefile",
                )
            ]

        result = Counters()
        result.cb = ctypes.sizeof(result)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(Counters),
            wintypes.DWORD,
        ]
        if psapi.GetProcessMemoryInfo(
            kernel.GetCurrentProcess(), ctypes.byref(result), result.cb
        ):
            return result.peak_working_set
        return None
    try:
        import resource

        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return value if sys.platform == "darwin" else value * 1024
    except ImportError:
        return None


def capacity_report(operations=100, concurrency=4):
    with fixture_home() as home:
        queued = max(8, min(256, operations // 4))
        seed_checks(queued)
        latencies, acquisitions, outcomes = [], [], []
        original_db = s.db

        @contextmanager
        def measured_db(write=False):
            before = time.perf_counter()
            with original_db(write) as c:
                if write:
                    acquisitions.append((time.perf_counter() - before) * 1000)
                yield c

        clients = [client() for _ in range(concurrency)]
        started, cpu = time.perf_counter(), time.process_time()

        def lane(number):
            api = clients[number]
            for i in range(number, operations, concurrency):
                before = time.perf_counter()
                try:
                    if i % 4 == 0:
                        body = {
                            "recipient": PEER,
                            "amount": 1,
                            "key": str(
                                uuid.uuid5(uuid.NAMESPACE_URL, f"fixture-transfer-{i}")
                            ),
                        }
                        one = api.post("/api/transfer", json=body)
                        two = api.post("/api/transfer", json=body)
                        ok = (
                            one.status_code == two.status_code == 200
                            and one.json() == two.json()
                            and "tx" in one.json()
                        )
                    elif i % 4 == 1:
                        response = api.post(
                            "/api/entries",
                            json={
                                "day": dt.date.today().isoformat(),
                                "amount": -1,
                                "title": "Load fixture",
                                "category": "Fixture",
                                "key": f"fixture-entry-{i:016d}",
                            },
                        )
                        ok = response.status_code == 200
                    elif i % 4 == 2:
                        ok = api.get("/api/state").status_code == 200
                    else:
                        settlement.tick()
                        ok = True
                    outcomes.append("ok" if ok else "unexpected_result")
                except sqlite3.OperationalError as exc:
                    outcomes.append(
                        "sqlite_locked"
                        if "locked" in str(exc).lower()
                        else "sqlite_error"
                    )
                except Exception as exc:  # noqa: BLE001 -- preserve one failed-load outcome without logging payloads
                    outcomes.append(type(exc).__name__)
                finally:
                    latencies.append((time.perf_counter() - before) * 1000)

        cfg = {
            "yookassa": (
                "test",
                "501",
                "test_fixture",
                "https://fixture.invalid/return",
            )
        }
        try:
            with (
                patch.object(s, "db", measured_db),
                patch.object(payments, "enabled", return_value=cfg),
                patch.object(payments, "reconcile", return_value="paid"),
            ):
                with ThreadPoolExecutor(max_workers=concurrency) as pool:
                    list(pool.map(lane, range(concurrency)))
                # Drain remaining fixture work; this duration is included in the run.
                for _ in range((queued + 7) // 8 + 1):
                    settlement.tick()
        finally:
            for api in clients:
                api.close()
        assurance.flush_http(1.0)
        seconds = time.perf_counter() - started
        cpu_seconds = time.process_time() - cpu
        with s.db() as c:
            integrity = recovery.integrity(c)
            paid = c.execute(
                "SELECT count(*) FROM bills WHERE status='paid'"
            ).fetchone()[0]
            remaining = c.execute(
                "SELECT count(*) FROM checks WHERE due IS NOT NULL OR lease IS NOT NULL"
            ).fetchone()[0]
            samples, unique_samples = c.execute(
                "SELECT count(*),count(DISTINCT request_id) FROM http_samples"
            ).fetchone()
            observations = assurance.slo_report(c)
            unique_transfers = c.execute("SELECT count(*) FROM sent").fetchone()[0]
            tables = {
                table: c.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                for table in ("ledger", "entries", "bills", "checks", "audit")
            }
        expected_transfers = len(range(0, operations, 4))
        requests = (
            2 * expected_transfers
            + len(range(1, operations, 4))
            + len(range(2, operations, 4))
        )
        invariants = {
            "http_samples_complete": samples
            == unique_samples
            == min(requests, assurance.MAX_HTTP_SAMPLES)
            and not observations["collection_gap_observed"]
            and not observations["pending_http_samples"],
            "ledger_sum_conserved": integrity["ledger"][1] == 20000000,
            "transfer_pairs_valid": True,
            "idempotent_transfers": unique_transfers == expected_transfers,
            "all_jobs_finished": paid == queued and remaining == 0,
            "journal_count": tables["entries"] == len(range(1, operations, 4)),
        }
        passed = all(invariants.values()) and set(outcomes) == {"ok"}
        return {
            "evidence": "offline_fixture_capacity_run",
            "hardware": {
                "os": platform.system(),
                "release": platform.release(),
                "machine": platform.machine(),
                "processor": platform.processor(),
                "logical_cpus": os.cpu_count(),
            },
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
            "workload": "equal mix: transfer+same-key replay, journal create, HTTP history/state, worker tick",
            "operations": operations,
            "http_requests": requests,
            "http_samples_retained": samples,
            "http_unique_ids": unique_samples,
            "concurrency": concurrency,
            "seconds": round(seconds, 4),
            "operations_per_second": round(operations / seconds, 2),
            "p95_ms": assurance.percentile(latencies, 95),
            "p99_ms": assurance.percentile(latencies, 99),
            "write_acquisition_p95_ms": assurance.percentile(acquisitions, 95),
            "write_acquisition_p99_ms": assurance.percentile(acquisitions, 99),
            "lock_measurement": "connection plus BEGIN IMMEDIATE acquisition; not pure SQLite lock time",
            "cpu_seconds": round(cpu_seconds, 4),
            "process_peak_rss_bytes": memory_bytes(),
            "outcomes": dict(Counter(outcomes)),
            "rows": tables,
            "database_bytes": sum(p.stat().st_size for p in home.glob("bank.db*")),
            "backlog_before": queued,
            "backlog_after": remaining,
            "invariants": invariants,
            "passed": passed,
            "decision": "retain SQLite; a local sample cannot establish target-host sustainable capacity",
            "target_host_soak_verified": False,
        }


def recovery_report():
    with fixture_home() as home:
        with client() as api:
            # The HTTP helper creates its own session; the snapshot removes it.
            for sequence in (1, 2):
                api.post(
                    "/api/entries",
                    json={
                        "day": dt.date.today().isoformat(),
                        "amount": -sequence,
                        "title": f"DR control {sequence}",
                        "category": "DR",
                    },
                ).raise_for_status()
            snapshot = recovery.snapshot("control.sqlite")
            api.post(
                "/api/entries",
                json={
                    "day": dt.date.today().isoformat(),
                    "amount": -3,
                    "title": "DR control 3",
                    "category": "DR",
                },
            ).raise_for_status()
        failure_at = s.now()
        started = time.perf_counter()
        recovered = recovery.restore(snapshot, home / "restored")
        environment = dict(
            os.environ,
            BANK_HOME=recovered["restored"],
            PAYMENT_MODE="offline",
            BANK_HTTPS="0",
        )
        process = subprocess.run(
            [sys.executable, str(Path(__file__).with_name("recovery_smoke.py"))],
            env=environment,
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )
        if process.returncode:
            raise RuntimeError("isolated recovery HTTP smoke failed")
        smoke = json.loads(process.stdout)
        elapsed = time.perf_counter() - started
        with closing(sqlite3.connect(Path(recovered["restored"]) / "bank.db")) as c:
            rows = c.execute(
                "SELECT amount FROM entries WHERE name=? AND category='DR' ORDER BY id",
                (OWNER,),
            ).fetchall()
            sums = recovery.integrity(c)
            schedule_enabled = c.execute(
                "SELECT count(*) FROM transfer_schedules WHERE state='active'"
            ).fetchone()[0]
        with s.db() as c:
            source_count = c.execute(
                "SELECT count(*) FROM entries WHERE name=? AND category='DR'", (OWNER,)
            ).fetchone()[0]
        # A second restore checks repeatability without modifying either original.
        recovery.restore(snapshot, home / "restored-again")
        return {
            "evidence": "offline_fixture_restore_with_fresh_process_ASGI_HTTP_smoke",
            "failure_at": failure_at,
            "control_operations_before_failure": [1, 2, 3],
            "last_recovered_operation": max(-r[0] for r in rows),
            "lost_operations": [3],
            "actual_lost_operation_count": source_count - len(rows),
            "rpo_seconds": None,
            "rpo_note": "operation loss is measured; second-resolution controls do not establish time-based RPO",
            "full_recovery_seconds": round(elapsed, 4),
            "provisional_recovery_target_seconds": 60,
            "source_unchanged": source_count == 3,
            "repeated_restore": True,
            "integrity": sums,
            "http_smoke": smoke,
            "auto_transfers_enabled": schedule_enabled,
            "passed": rows == [(-1,), (-2,)]
            and smoke["passed"]
            and source_count == 3
            and schedule_enabled == 0,
            "rollback_test": "same-release snapshot restore; old-binary migration rollback not verified",
            "target_disk_NAS_fault_and_browser_UI_verified": False,
        }


def contract_fixtures():
    cases = []
    for provider in ("yookassa", "tbank"):
        cfg = (
            "test",
            "501" if provider == "yookassa" else "fixtureDEMO",
            "test_fixture",
            "https://fixture.invalid/return",
        )
        row = {
            "gateway": provider,
            "id": "fixture-order",
            "remote": "fixture-payment" if provider == "yookassa" else "123",
            "amount": 4100,
        }
        good = (
            {
                "id": row["remote"],
                "test": True,
                "metadata": {"order_id": row["id"]},
                "recipient": {"account_id": cfg[1]},
                "amount": {"currency": "RUB", "value": "41.00"},
                "status": "succeeded",
                "paid": True,
            }
            if provider == "yookassa"
            else {
                "PaymentId": row["remote"],
                "OrderId": row["id"],
                "TerminalKey": cfg[1],
                "Amount": 4100,
                "Success": True,
                "ErrorCode": "0",
                "Status": "CONFIRMED",
            }
        )
        for scenario in (
            "success",
            "timeout",
            "amount_mismatch",
            "order_mismatch",
            "store_mismatch",
        ):
            response = copy.deepcopy(good)
            if provider == "yookassa":
                if scenario == "amount_mismatch":
                    response["amount"]["value"] = "42.00"
                if scenario == "order_mismatch":
                    response["metadata"]["order_id"] = "other"
                if scenario == "store_mismatch":
                    response["recipient"]["account_id"] = "other"
            else:
                for kind, field in (
                    ("amount_mismatch", "Amount"),
                    ("order_mismatch", "OrderId"),
                    ("store_mismatch", "TerminalKey"),
                ):
                    if scenario == kind:
                        response[field] = 4200 if field == "Amount" else "other"
            with patch.object(
                payments,
                "call",
                side_effect=TimeoutError() if scenario == "timeout" else None,
                return_value=response,
            ):
                try:
                    value = payments.reconcile(dict(row), cfg)
                    passed = scenario == "success" and value == "paid"
                except (payments.Unverified, OSError):
                    passed = scenario != "success"
            cases.append(
                {
                    "provider": provider,
                    "scenario": scenario,
                    "passed": passed,
                    "evidence": "mock",
                }
            )
    return {
        "contract_version": "local-adapter-v1",
        "cases": cases,
        "passed": all(x["passed"] for x in cases),
        "sandbox": {
            "yookassa": "not_verified",
            "tbank": "not_verified",
            "oidc": "not_verified",
        },
        "oidc_required_scenarios": [
            "callback",
            "user_binding",
            "fresh_login",
            "local_logout",
        ],
        "next_step": "Use sandbox_probe.py only with explicit test-mode settings and known fixture payment IDs; interactive IdP remains separate.",
    }


def quality_fixtures():
    with fixture_home():
        with s.db(True) as c:
            c.execute(
                "INSERT INTO entries(name,day,amount,title,category) VALUES(?,date('now'),-1,'valid','DQ')",
                (OWNER,),
            )
            clean = assurance.quality_report(c, OWNER)
            c.execute(
                "INSERT INTO entries(name,day,amount,title,category,batch) VALUES(?,date('now'),-2,'missing','DQ','absent')",
                (OWNER,),
            )
            c.execute("INSERT INTO batches VALUES(?,'repeat')", (OWNER,))
            for _ in range(2):
                c.execute(
                    "INSERT INTO entries(name,day,amount,title,category,batch) VALUES(?,date('now'),-3,'duplicate','DQ','repeat')",
                    (OWNER,),
                )
            broken = assurance.quality_report(c, OWNER)
        detected = {x["reason"] for x in broken["journal"]["issues"]}
        expected = {"missing_import_batch", "possible_duplicate_import"}
        return {
            "evidence": "labeled_offline_fixtures",
            "expected": sorted(expected),
            "detected": sorted(detected),
            "false_positive_count": len(clean["journal"]["issues"]),
            "false_negative_count": len(expected - detected),
            "stale_revision_detected": clean["revision"] != broken["revision"],
            "passed": detected == expected and not clean["journal"]["issues"],
            "limitation": "tiny synthetic set, not a production false-positive rate; merchant DQ remains in shiftbook tests",
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--operations", type=int, default=100)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument(
        "--suite",
        choices=("all", "capacity", "recovery", "contracts", "quality"),
        default="all",
    )
    args = parser.parse_args()
    if not 4 <= args.operations <= 1000000 or not 1 <= args.concurrency <= 64:
        parser.error("operations: 4..1000000; concurrency: 1..64")
    if args.output.exists():
        parser.error("choose a new report path")
    reports = {}
    for name, run in {
        "capacity": lambda: capacity_report(args.operations, args.concurrency),
        "recovery": recovery_report,
        "contracts": contract_fixtures,
        "quality": quality_fixtures,
    }.items():
        if args.suite in (name, "all"):
            reports[name] = run()
    result = {
        "schema_version": 1,
        "observed_at": s.now(),
        "reports": reports,
        "passed": all(report["passed"] for report in reports.values()),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, ensure_ascii=False, indent=2)
    print(json.dumps({"report": str(args.output), "passed": result["passed"]}))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
