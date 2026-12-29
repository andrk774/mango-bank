"""Release evidence should fail closed and never echo matched credential material."""

import datetime as dt
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import supply_chain


class SupplyChainTests(unittest.TestCase):
    def test_git_null_delimited_paths_preserve_leading_whitespace(self):
        with patch.object(
            supply_chain.subprocess, "check_output", return_value=b" leading.txt\0"
        ):
            self.assertEqual(
                supply_chain.git(Path("."), "ls-files", "-z"), " leading.txt\0"
            )

    def test_inventory_includes_the_isolated_audit_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for filename, content in {
                "requirements.txt": "runtime==1.0\n",
                "requirements-test.txt": "-r requirements.txt\ntest-tool==2.0\n",
                "requirements-audit.txt": "audit-tool==3.0\n",
            }.items():
                (root / filename).write_text(content, encoding="utf-8")
            with patch.object(
                supply_chain,
                "git",
                side_effect=[
                    "requirements.txt\0requirements-test.txt\0requirements-audit.txt\0",
                    "a" * 40,
                    "",
                ],
            ):
                report = supply_chain.build(root, [])
            self.assertIn(
                {
                    "name": "audit-tool",
                    "version": "3.0",
                    "source": "requirements-audit.txt",
                },
                report["requirements"],
            )

    def test_baseline_extracts_only_json_from_the_requested_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "artifacts" / "baseline.json"
            document = {"openapi": "3.1.0", "paths": {"/existing": {}}}
            revision = "a" * 40
            with patch.object(
                supply_chain,
                "git",
                side_effect=[revision, "docs/openapi.json", json.dumps(document)],
            ) as git:
                result = supply_chain.contract_baseline(root, revision, target)
            self.assertEqual(result["status"], "available")
            self.assertEqual(result["commit"], revision)
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), document)
            self.assertEqual(
                git.call_args_list[-1].args,
                (root, "show", revision + ":docs/openapi.json"),
            )

    def test_absent_historical_contract_is_an_explicit_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "baseline.json"
            target.write_text('{"paths": {"/stale": {}}}', encoding="utf-8")
            with patch.object(supply_chain, "git", side_effect=["a" * 40, ""]):
                result = supply_chain.contract_baseline(root, "a" * 40, target)
            self.assertEqual(result["status"], "skipped")
            self.assertEqual(result["reason"], "no_historical_contract")
            self.assertFalse(target.exists())

    def test_baseline_falls_back_to_main_and_handles_initial_push(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "baseline.json"
            with patch.object(
                supply_chain, "git", side_effect=["a" * 40, "a" * 40, ""]
            ) as git:
                result = supply_chain.contract_baseline(root, "", target)
            self.assertEqual(result["commit"], "a" * 40)
            self.assertEqual(
                git.call_args_list[0].args[-1], "refs/remotes/origin/main^{commit}"
            )
            with patch.object(supply_chain, "git") as git:
                result = supply_chain.contract_baseline(root, "0" * 40, target)
                git.assert_not_called()
            self.assertEqual(result["reason"], "initial_push")

    def test_requested_missing_commit_cannot_silently_skip(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(
                supply_chain,
                "git",
                side_effect=subprocess.CalledProcessError(128, ["git"]),
            ),
            self.assertRaisesRegex(ValueError, "unavailable"),
        ):
            supply_chain.contract_baseline(
                Path(tmp), "a" * 40, Path(tmp) / "baseline.json"
            )

    def test_dangling_source_symlink_requires_review(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(supply_chain, "git", return_value="dangling\0"),
            patch.object(Path, "is_symlink", return_value=True),
            patch.object(Path, "is_file", return_value=False),
            self.assertRaisesRegex(ValueError, "symlink"),
        ):
            supply_chain.build(Path(tmp), [])

    def test_baseline_revision_and_document_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for revision in ("main;command", "--help", "../main"):
                with self.subTest(revision=revision), self.assertRaises(ValueError):
                    supply_chain.contract_baseline(
                        root, revision, root / "baseline.json"
                    )
            for payload in ("not json", "[]", '{"paths": []}'):
                with (
                    self.subTest(payload=payload),
                    patch.object(
                        supply_chain,
                        "git",
                        side_effect=["a" * 40, "docs/openapi.json", payload],
                    ),
                    self.assertRaises((ValueError, TypeError)),
                ):
                    supply_chain.contract_baseline(
                        root, "a" * 40, root / "baseline.json"
                    )

    def test_safe_marker_is_detected_and_redacted(self):
        marker = "MANGO_SECRET_" + "SCAN_TEST_" + "x" * 24
        findings = supply_chain.scan_text("test.txt", marker)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["kind"], "test-marker")
        self.assertNotIn(marker, json.dumps(findings))

    def test_exception_requires_owner_reason_and_future_review(self):
        f = supply_chain.scan_text("test.txt", "ghp_" + "x" * 36)[0]
        today = dt.date(2026, 12, 29)
        good = {
            "fingerprint": f["fingerprint"],
            "owner": "release-owner",
            "reason": "Reviewed fake fixture",
            "review_by": "2027-01-10",
        }
        self.assertTrue(
            supply_chain.apply_exceptions([f], [good], today)[0]["accepted_exception"]
        )
        for edit in [{"owner": ""}, {"reason": ""}, {"review_by": "2026-12-28"}]:
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                supply_chain.apply_exceptions([f], [dict(good, **edit)], today)

    def test_requirement_inventory_is_pinned_and_does_not_resolve_urls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "requirements.txt").write_text("example==1.2.3\n", encoding="utf-8")
            rows = supply_chain.requirements(root, ["requirements.txt"])
            self.assertEqual(
                rows,
                [{"name": "example", "version": "1.2.3", "source": "requirements.txt"}],
            )
            (root / "requirements.txt").write_text(
                "example @ https://bad.invalid/private\n", encoding="utf-8"
            )
            with self.assertRaises(ValueError):
                supply_chain.requirements(root, ["requirements.txt"])

    def test_fingerprint_changes_when_matching_line_changes(self):
        one = supply_chain.scan_text("x", "ghp_" + "a" * 36)[0]
        two = supply_chain.scan_text("x", "ghp_" + "b" * 36)[0]
        self.assertNotEqual(one["fingerprint"], two["fingerprint"])


if __name__ == "__main__":
    unittest.main()
