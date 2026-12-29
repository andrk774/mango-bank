"""Offline release inventory and narrowly scoped, redacted credential scan.

This is not a vulnerability audit. Run the separate pinned pip-audit check for
published advisories. No file contents or matched credentials enter the report.
"""

import argparse
import datetime as dt
import hashlib
import json
import re
import subprocess
from pathlib import Path

VERSION = "1"
PATTERNS = {
    "test-marker": re.compile("MANGO_SECRET_" + r"SCAN_TEST_[A-Za-z0-9]{20,}"),
    "github-token": re.compile(r"\bgh[pousr]_" + r"[A-Za-z0-9]{36,}\b"),
    "github-fine-grained": re.compile("github_" + r"pat_[A-Za-z0-9_]{60,}\b"),
    "aws-access-key": re.compile(r"\bAKIA" + r"[A-Z0-9]{16}\b"),
    "private-key": re.compile("-----BEGIN " + r"(?:[A-Z0-9]+ )?PRIVATE KEY-----"),
}


def scan_text(path, text):
    findings = []
    for number, line in enumerate(text.splitlines(), 1):
        for kind, pattern in PATTERNS.items():
            if pattern.search(line):
                fingerprint = hashlib.sha256(
                    f"{path}:{kind}:{line}".encode()
                ).hexdigest()
                findings.append(
                    {
                        "path": path,
                        "line": number,
                        "kind": kind,
                        "fingerprint": fingerprint,
                        "match": "[REDACTED]",
                    }
                )
    return findings


def apply_exceptions(findings, exceptions, today=None):
    today = today or dt.datetime.now(dt.UTC).date()
    approved = {}
    for item in exceptions:
        if not item.get("owner", "").strip() or not item.get("reason", "").strip():
            raise ValueError("Exception requires owner and reason")
        if dt.date.fromisoformat(item["review_by"]) < today:
            raise ValueError("Exception review expired")
        fingerprint = item["fingerprint"]
        if not re.fullmatch(r"[a-f0-9]{64}", fingerprint) or fingerprint in approved:
            raise ValueError("Invalid or duplicate exception fingerprint")
        approved[fingerprint] = item
    return [dict(f, accepted_exception=f["fingerprint"] in approved) for f in findings]


def requirements(root, files, seen=None):
    root = root.resolve()
    seen = set() if seen is None else seen
    rows = []
    for filename in files:
        file = (root / filename).resolve()
        if not file.is_relative_to(root):
            raise ValueError("Requirement path escapes checkout")
        if file in seen:
            continue
        seen.add(file)
        for line in file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("-r "):
                nested = (file.parent / line[3:].strip()).relative_to(root)
                rows.extend(requirements(root, [nested], seen))
                continue
            match = re.fullmatch(r"([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+!-]+)", line)
            if not match:
                raise ValueError(f"Unpinned/unsupported requirement in {file.name}")
            rows.append(
                {
                    "name": match[1],
                    "version": match[2],
                    "source": file.relative_to(root).as_posix(),
                }
            )
    return rows


def git(root, *args):
    output = subprocess.check_output(
        ["git", "-C", str(root), *args], stderr=subprocess.PIPE
    ).decode("utf-8")
    # Leading whitespace can be part of a tracked filename. NUL-delimited
    # inventories must preserve it rather than silently skip a different path.
    return output if "-z" in args else output.strip()


def contract_baseline(root, revision, output):
    """Extract a previous contract as data only; never run code from the base."""
    if revision and not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("Baseline must be an exact lowercase commit SHA")
    if output.resolve() == (root / "docs" / "openapi.json").resolve():
        raise ValueError("Baseline output must not overwrite the current contract")
    output.unlink(missing_ok=True)
    if revision == "0" * 40:
        return {"status": "skipped", "reason": "initial_push", "commit": None}
    if not revision:
        try:
            revision = git(
                root, "rev-parse", "--verify", "refs/remotes/origin/main^{commit}"
            )
        except subprocess.CalledProcessError:
            return {"status": "skipped", "reason": "no_main_baseline", "commit": None}
    try:
        resolved = git(root, "rev-parse", "--verify", revision + "^{commit}")
    except subprocess.CalledProcessError:
        raise ValueError("Requested baseline commit is unavailable") from None
    if resolved != revision or not re.fullmatch(r"[0-9a-f]{40}", resolved):
        raise ValueError("Baseline did not resolve to the requested commit")
    path = git(root, "ls-tree", "--name-only", revision, "--", "docs/openapi.json")
    if not path:
        return {
            "status": "skipped",
            "reason": "no_historical_contract",
            "commit": revision,
        }
    if path != "docs/openapi.json":
        raise ValueError("Unexpected baseline contract path")
    try:
        document = json.loads(git(root, "show", revision + ":docs/openapi.json"))
    except json.JSONDecodeError:
        raise ValueError("Historical contract is not valid JSON") from None
    if not isinstance(document, dict) or not isinstance(document.get("paths"), dict):
        raise TypeError("Historical contract does not contain an OpenAPI paths object")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return {"status": "available", "commit": revision, "artifact": output.name}


def build(root, exceptions):
    root = root.resolve()
    filenames = sorted(
        set(
            git(
                root, "ls-files", "--cached", "--others", "--exclude-standard", "-z"
            ).split("\0")
        )
        - {""}
    )
    inventory, findings, skipped = [], [], []
    for filename in filenames:
        file = root / filename
        if file.is_symlink() or not file.resolve().is_relative_to(root):
            raise ValueError("Source symlink requires manual review")
        if not file.is_file():
            continue
        data = file.read_bytes()
        inventory.append(
            {
                "path": filename,
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
        if len(data) > 2_000_000 or b"\0" in data:
            skipped.append({"path": filename, "reason": "binary_or_over_2MB"})
            continue
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            skipped.append({"path": filename, "reason": "not_utf8"})
            continue
        findings.extend(scan_text(filename, text))
    findings = apply_exceptions(findings, exceptions)
    return {
        "schema_version": 1,
        "tool": {"name": "mango-offline-supply-chain", "version": VERSION},
        "recorded_at": dt.datetime.now(dt.UTC).isoformat(),
        "commit": git(root, "rev-parse", "HEAD"),
        "dirty": bool(git(root, "status", "--porcelain")),
        "requirements": requirements(
            root,
            ["requirements.txt", "requirements-test.txt", "requirements-audit.txt"],
        ),
        "files": inventory,
        "secret_scan": {
            "findings": findings,
            "skipped": skipped,
            "passed": not any(not f["accepted_exception"] for f in findings),
        },
        "coverage": "Known credential patterns in UTF-8 files <=2MB; binary/skipped files need separate review. Not proof that no secrets exist.",
        "advisory_audit": "Separate pip-audit result required; this offline report makes no vulnerability claim.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path, default=Path(__file__).resolve().parents[1]
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--exceptions", type=Path)
    parser.add_argument(
        "--baseline-commit", help="Exact base SHA; empty selects origin/main"
    )
    parser.add_argument("--baseline-output", type=Path)
    args = parser.parse_args()
    if args.baseline_commit is not None and args.baseline_output is None:
        parser.error("--baseline-commit requires --baseline-output")
    exceptions = (
        json.loads(args.exceptions.read_text(encoding="utf-8"))
        if args.exceptions
        else []
    )
    report = build(args.root, exceptions)
    if args.baseline_commit is not None:
        report["contract_baseline"] = contract_baseline(
            args.root, args.baseline_commit, args.baseline_output
        )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "passed": report["secret_scan"]["passed"],
                "files": len(report["files"]),
                "findings": len(report["secret_scan"]["findings"]),
            }
        )
    )
    return 0 if report["secret_scan"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
