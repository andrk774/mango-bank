"""Migrate an isolated old-source fixture, then restore with that old source.

The previous checkout must be trusted. No installed BANK_HOME is opened and no
production provider configuration is inherited. Reports contain no passwords.
"""

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHILD = """
import json, os
import store as s, controls, main, recovery
from fastapi.testclient import TestClient
mode=os.environ['DRILL_MODE']
if mode=='restore':
    recovery.restore(os.environ['DRILL_SNAPSHOT'], str(s.HOME))
else:
    s.setup()
if mode=='seed':
    s.account('fixture','fixture-password-only',example=True)
    with s.db(True) as c:
        c.execute("INSERT INTO entries(name,day,amount,title,category) VALUES('fixture','2026-12-29',-123,'Fixture','test')")
    recovery.snapshot('before.sqlite')
with TestClient(main.app,headers={'X-Mango':'1'}) as api:
    api.post('/api/login',json={'name':'fixture','password':'fixture-password-only'}).raise_for_status()
    api.get('/api/state').raise_for_status()
    api.post('/api/logout',json={}).raise_for_status()
    assert api.get('/api/state').status_code==401
with s.db() as c:
    c.row_factory=None
    values={'schema':c.execute('PRAGMA user_version').fetchone()[0],
        'balances':recovery.balances(c),'integrity':recovery.integrity(c),
        'journal':[list(x) for x in c.execute("SELECT id,day,amount,title,category FROM entries WHERE name='fixture' ORDER BY id")],
        'login_logout':True,'offline_marker':(s.HOME/'OFFLINE').is_file()}
print(json.dumps(values))
"""


def drill(previous):
    previous = previous.resolve(strict=True)
    for filename in ("main.py", "store.py", "recovery.py"):
        if not (previous / filename).is_file():
            raise ValueError("Previous trusted source checkout is required")
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="mango-schema-drill-") as tmp:
        state = Path(tmp) / "original"
        restored = Path(tmp) / "restored"
        env = {
            "PATH": os.environ["PATH"],
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "PAYMENT_MODE": "offline",
            "ENABLE_LIVE_PAYMENTS": "0",
            "BANK_HTTPS": "0",
        }
        if os.name == "nt":
            env["SystemRoot"] = os.environ["SystemRoot"]

        def run(root, mode, home):
            process = subprocess.run(
                [sys.executable, "-c", CHILD],
                check=False,
                cwd=root,
                env=dict(
                    env,
                    DRILL_MODE=mode,
                    BANK_HOME=str(home),
                    DRILL_SNAPSHOT=str(state / "before.sqlite"),
                ),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=60,
            )
            if process.returncode:
                raise RuntimeError(f"{mode} fixture failed: " + process.stderr[-2000:])
            return json.loads(process.stdout)

        before = run(previous, "seed", state)
        after = run(ROOT, "upgrade", state)
        rollback = run(previous, "restore", restored)
        preserved = all(
            before[k] == after[k] == rollback[k]
            for k in ("balances", "integrity", "journal")
        )
        return {
            "observed_at": dt.datetime.now(dt.UTC).isoformat(),
            "before": before,
            "after": after,
            "rollback": rollback,
            "seconds": round(time.perf_counter() - started, 3),
            "passed": preserved
            and after["schema"] >= before["schema"]
            and rollback["schema"] == before["schema"]
            and rollback["offline_marker"],
            "scope": "Old-source snapshot -> current-source migration -> old-source restore, fresh-process ASGI login/logout. Not a production rollback or old-binary read of migrated data.",
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous-source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new report path")
    result = drill(args.previous_source)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as output:
        output.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(
        json.dumps(
            {
                "passed": result["passed"],
                "schemas": [
                    result[x]["schema"] for x in ("before", "after", "rollback")
                ],
            }
        )
    )
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
