"""Opt-in status reads of known test payments; never creates a checkout."""

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import payments
import store as s


def probe(manifest, allow=False):
    if (
        not allow
        or os.getenv("PAYMENT_MODE") != "test"
        or os.getenv("ENABLE_LIVE_PAYMENTS", "0") != "0"
    ):
        raise ValueError(
            "Explicit sandbox status-read permission and PAYMENT_MODE=test with ENABLE_LIVE_PAYMENTS=0 required"
        )
    if (
        not isinstance(manifest, dict)
        or manifest.get("contract_version") != "local-adapter-v1"
    ):
        raise ValueError("Unknown manifest contract")
    cases = manifest.get("cases")
    if not isinstance(cases, list) or not 1 <= len(cases) <= 20:
        raise ValueError("Provide 1..20 known sandbox payment cases")
    payments.validate_environment()
    validated = []
    # Validate every case before performing any network request.
    for case in cases:
        if not isinstance(case, dict) or set(case) != {
            "provider",
            "owner",
            "order_id",
            "remote",
            "amount",
            "expected_status",
        }:
            raise ValueError("Invalid case fields")
        if (
            not isinstance(case["provider"], str)
            or not isinstance(case["expected_status"], str)
            or case["provider"] not in ("yookassa", "tbank")
            or case["expected_status"] not in payments.FINAL | {"pending"}
        ):
            raise ValueError("Unknown provider or expected status")
        if any(
            not isinstance(case[key], str) or not 1 <= len(case[key]) <= 64
            for key in ("owner", "order_id", "remote")
        ):
            raise ValueError("Invalid fixture identifiers")
        remote_pattern = (
            r"[a-zA-Z0-9-]{1,64}" if case["provider"] == "yookassa" else r"[0-9]{1,30}"
        )
        if not re.fullmatch(remote_pattern, case["remote"]):
            raise ValueError("Invalid sandbox remote identifier")
        if type(case["amount"]) is not int or not 0 < case["amount"] <= 100000000:
            raise ValueError("Invalid fixture amount")
        cfg = payments.options(
            {"name": case["owner"], "merchant": True, "example": False}
        ).get(case["provider"])
        if not cfg or cfg[0] != "test":
            raise ValueError("Configured test provider required; no live fallback")
        validated.append((case, cfg))
    result = []
    for index, (case, cfg) in enumerate(validated, 1):
        row = {
            "gateway": case["provider"],
            "id": case["order_id"],
            "remote": case["remote"],
            "amount": case["amount"],
        }
        started = time.monotonic()
        try:
            status = payments.reconcile(row, cfg)
            outcome = (
                "expected_status"
                if status == case["expected_status"]
                else "unexpected_status"
            )
        except (payments.Unverified, ValueError, TypeError, KeyError, OSError):
            outcome = "unverified_response_or_transport_error"
        result.append(
            {
                "case": index,
                "provider": case["provider"],
                "mode": "test",
                "outcome": outcome,
                "milliseconds": round((time.monotonic() - started) * 1000, 3),
            }
        )
    return {
        "contract_version": "local-adapter-v1",
        "evidence": "configured_sandbox_status_reads",
        "observed_at": s.now(),
        "cases": result,
        "passed": all(row["outcome"] == "expected_status" for row in result),
        "not_verified": [
            "checkout_creation",
            "real_timeout_injection",
            "real_mismatch_injection",
            "interactive_oidc",
            "live_payments",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--allow-sandbox-status-read", action="store_true")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("choose a new report path")
    try:
        report = probe(
            json.loads(args.manifest.read_text(encoding="utf-8")),
            args.allow_sandbox_status_read,
        )
    except ValueError as exc:
        parser.error(str(exc))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2)
    print(json.dumps({"report": str(args.output), "passed": report["passed"]}))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
