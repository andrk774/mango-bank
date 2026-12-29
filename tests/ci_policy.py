"""Run in CI before installing project dependencies. Uses PyYAML 6.0.3."""

import os
import re
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/mango-bank.yml"


def verify(source):
    workflow = yaml.load(source, Loader=yaml.BaseLoader)
    read_only = {"contents": "read"}
    if workflow.get("permissions") != read_only or set(workflow["on"]) - {
        "push",
        "pull_request",
        "workflow_dispatch",
    }:
        raise ValueError("Unexpected token permissions or workflow trigger")
    if re.search(
        r"\b(secrets|github\s*\.\s*token)\b|docker\s+(?:login|push)|gh\s+release",
        source,
        re.IGNORECASE,
    ):
        raise ValueError("Publishing and production keys must stay outside CI")
    for job in workflow["jobs"].values():
        if (
            job.get("permissions", read_only) != read_only
            or job.get("runs-on") != "ubuntu-latest"
            or "environment" in job
        ):
            raise ValueError("Use disposable runners without deployment access")
        for step in job["steps"]:
            action = step.get("uses")
            if action:
                if (
                    action
                    == "actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02"
                ):
                    settings = step.get("with", {})
                    if (
                        settings.get("path") != "artifacts/"
                        or settings.get("include-hidden-files") != "false"
                        or settings.get("retention-days") != "14"
                        or settings.get("if-no-files-found") != "error"
                    ):
                        raise ValueError(
                            "Unexpected artifact path, retention or visibility"
                        )
                    continue
                if not re.fullmatch(
                    r"actions/(checkout|setup-python)@[a-f0-9]{40}", action
                ):
                    raise ValueError("Unpinned or unexpected action")
                if (
                    action.startswith("actions/checkout@")
                    and step.get("with", {}).get("persist-credentials") != "false"
                ):
                    raise ValueError("Disable persisted Git credentials")


if __name__ == "__main__":
    verify(WORKFLOW.read_text(encoding="utf-8"))
    if any(
        os.environ.get(key)
        for key in (
            "MANGO_CLIENT_SECRET",
            "YOOKASSA_SECRET_KEY",
            "TBANK_PASSWORD",
            "BANK_PARTNERS_JSON",
            "MANGO_COMPARE_TOKEN",
            "ENABLE_LIVE_PAYMENTS",
        )
    ):
        raise SystemExit("Unexpected service settings in the test environment")
    print("Read-only CI permissions, pinned actions and isolated environment verified")
