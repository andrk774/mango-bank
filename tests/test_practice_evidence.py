"""Owner-scoped provenance and requirement -> code -> test evidence."""

from test_release import Lab


class PracticeEvidence(Lab):
    def role(self):
        return self.post(
            self.a,
            "validation/roles",
            title="Analyst",
            source="https://hh.ru/vacancy/12345",
        )["id"]

    def metadata(self, rid, **changes):
        data = {
            "employer": "Example bank",
            "employer_class": "bank",
            "read_at": "2026-12-29",
            "read_status": "full",
            "posting_status": "published",
            "classification_note": "Reviewed employer in supplied source",
        }
        return self.post(
            self.a, f"validation/roles/{rid}/provenance", **(data | changes)
        )

    def requirement(self, rid, **changes):
        data = {
            "requirement": "Explain independent quality checks",
            "relationship": "mandatory",
            "existing_base": "Existing guard-2 and practice examples",
            "plan": "Add an independent synthetic holdout",
            "acceptance": "Report false positives and missed pressure",
            "code_url": "https://github.com/andrk774/mango-bank/blob/"
            + "a" * 40
            + "/validation_lab.py#L60",
            "test_path": "tests/test_quality_benchmarks.py",
        }
        return self.post(
            self.a, f"validation/roles/{rid}/requirements", **(data | changes)
        )

    def test_same_source_with_new_title_is_not_duplicate(self):
        rid = self.role()
        again = self.post(
            self.a,
            "validation/roles",
            title="Updated role title",
            source="https://hh.ru/vacancy/12345/",
        )
        self.assertEqual(rid, again["id"])

    def test_provenance_can_be_corrected_without_promoting_unread_source(self):
        rid = self.role()
        self.metadata(rid, read_status="partial", posting_status="archived")
        url = f"/api/validation/roles/{rid}/requirements"
        self.assertEqual(
            self.a.post(
                url,
                json={
                    "requirement": "A requirement",
                    "relationship": "mandatory",
                    "existing_base": "Existing features",
                    "plan": "Add verification",
                    "acceptance": "Pass checks",
                    "code_url": "https://github.com/a/b/blob/" + "a" * 40 + "/x.py",
                    "test_path": "tests/test_x.py",
                },
            ).status_code,
            409,
        )
        req = self.requirement(rid, relationship="engineering_idea")
        self.metadata(rid, employer_class="affiliate")
        roles = self.a.get("/api/validation").json()["roles"]
        self.assertEqual(roles[0]["provenance"]["employer_class"], "affiliate")
        self.assertFalse(roles[0]["requirements"][0]["proven_requirement"])
        self.assertEqual(req["id"], roles[0]["requirements"][0]["id"])

    def test_evidence_is_traceable_and_all_children_enforce_owner(self):
        rid = self.role()
        self.metadata(rid)
        req = self.requirement(rid)
        run = self.post(self.a, "validation/quality/runs", kind="antifraud")
        url = f"validation/roles/{rid}/requirements/{req['id']}/evidence"
        data = {
            "commit_sha": "a" * 40,
            "run_id": run["id"],
            "result": "passed",
            "note": "Local synthetic benchmark executed",
        }
        self.assertEqual(self.b.post("/api/" + url, json=data).status_code, 404)
        self.post(self.a, url, **data)
        row = self.a.get("/api/validation").json()["roles"][0]["requirements"][0]
        self.assertEqual(row["evidence"][0]["run_id"], run["id"])
        self.assertEqual(
            row["evidence"][0]["verification"], "user_asserted_with_local_run"
        )
        self.assertEqual(self.b.get("/api/validation").json()["roles"], [])
        self.assertEqual(
            self.a.post(
                "/api/" + url, json=data | {"commit_sha": "b" * 40}
            ).status_code,
            409,
        )

    def test_unpinned_code_and_external_runs_are_rejected(self):
        rid = self.role()
        self.metadata(rid)
        data = {
            "requirement": "Check code mapping",
            "relationship": "adapted_practice",
            "existing_base": "Current tests",
            "plan": "Add tests",
            "acceptance": "Pass tests",
            "code_url": "https://github.com/a/b/blob/main/x.py",
            "test_path": "../secret",
        }
        self.assertEqual(
            self.a.post(
                f"/api/validation/roles/{rid}/requirements", json=data
            ).status_code,
            422,
        )
        req = self.requirement(rid)
        foreign = self.post(self.b, "validation/quality/runs", kind="antifraud")
        url = f"validation/roles/{rid}/requirements/{req['id']}/evidence"
        self.assertEqual(
            self.a.post(
                "/api/" + url,
                json={
                    "commit_sha": "a" * 40,
                    "run_id": foreign["id"],
                    "result": "passed",
                    "note": "This run belongs to a different user",
                },
            ).status_code,
            404,
        )

    def test_archiving_source_demotes_existing_claim_and_incomplete_run_is_not_evidence(
        self,
    ):
        import store

        rid = self.role()
        self.metadata(rid)
        req = self.requirement(rid)
        self.metadata(rid, posting_status="archived")
        self.assertFalse(
            self.a.get("/api/validation").json()["roles"][0]["requirements"][0][
                "proven_requirement"
            ]
        )
        with store.db(True) as c:
            cursor = c.execute(
                "INSERT INTO practice_quality_runs(owner,kind,at,proposal,status) VALUES('owner','antifraud',1,'{}','running')"
            )
            run_id = cursor.lastrowid
        url = f"validation/roles/{rid}/requirements/{req['id']}/evidence"
        self.assertEqual(
            self.a.post(
                "/api/" + url,
                json={
                    "commit_sha": "a" * 40,
                    "run_id": run_id,
                    "result": "passed",
                    "note": "This run is not complete",
                },
            ).status_code,
            409,
        )
