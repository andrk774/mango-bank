import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import api_contract
import main
import store as s


class Contract(unittest.TestCase):
    def test_compare_keeps_existing_request_types_stable(self):
        paths = api_contract.build()["paths"]
        for path, model in {
            "/api/plans": "Plan",
            "/api/select": "Selection",
            "/api/subscriptions/suggestions/{fingerprint}": "Choice",
        }.items():
            with self.subTest(path=path):
                body = paths[path]["post"]["requestBody"]["content"]["application/json"]
                self.assertEqual(
                    body["schema"]["$ref"], "#/components/schemas/" + model
                )

    def test_compare_session_and_travel_contracts(self):
        contract = api_contract.build()
        paths = contract["paths"]
        schemes = contract["components"]["securitySchemes"]
        self.assertEqual(schemes["TravelBearer"], {"type": "http", "scheme": "bearer"})
        for endpoint, status in [("quote", "429"), ("check", "409")]:
            with self.subTest(endpoint=endpoint):
                operation = paths["/api/compare/travel/" + endpoint]["post"]
                self.assertEqual(operation["security"], [{"TravelBearer": []}])
                self.assertIn("целые рубли", operation["x-money-units"])
                headers = {p["name"] for p in operation["parameters"] if p["required"]}
                self.assertIn("X-Mango", headers)
                codes = operation["responses"].keys()
                self.assertTrue({"401", "403", "503", status} <= codes)
                self.assertNotIn("428", codes)
        start = paths["/api/compare/start"]["post"]
        self.assertEqual(start["security"], paths["/api/state"]["get"]["security"])
        self.assertEqual(start["x-idempotency"]["field"], "event")
        self.assertIn("429", start["responses"])
        for path, role in [
            ("ops/pulse", "ops"),
            ("metrics", "manager"),
            ("control", "manager"),
        ]:
            auth = paths["/api/compare/" + path]["get"]["x-authentication"]
            self.assertIn("BANK_STAFF_NETWORKS", auth)
            self.assertIn(role, auth)

    def test_non_session_routes_match_their_actual_authentication(self):
        contract = api_contract.build()
        for path, operations in contract["paths"].items():
            if path.startswith("/api/partner/"):
                for operation in operations.values():
                    self.assertEqual(operation["security"], [{"PartnerBearer": []}])
        receipt = contract["paths"]["/api/receipt"]["post"]
        self.assertEqual(receipt["security"], [])
        self.assertIn("body token", receipt["x-authentication"])
        self.assertEqual(contract["paths"]["/api/logout"]["post"]["security"], [])
        schemes = contract["components"]["securitySchemes"]
        self.assertEqual(schemes["PartnerBearer"], {"type": "http", "scheme": "bearer"})
        self.assertEqual(schemes["LocalBrowserSession"]["name"], "mgb_local")
        self.assertIn("403", contract["paths"]["/api/login"]["post"]["responses"])
        self.assertIn("404", receipt["responses"])

    def test_partner_and_receipt_work_without_a_browser_session(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(s, "HOME", Path(directory)),
            patch.object(s, "SECURE", True),
            patch.dict(os.environ, PAYMENT_MODE="offline"),
        ):
            s.setup()
            s.account("owner", "local-test-password", merchant=True)
            token = "p" * 40
            settings = json.dumps(
                [{"owner": "owner", "partner": "bot", "token": token}]
            )
            client = TestClient(
                main.app, base_url="https://bank.example", headers={"X-Mango": "1"}
            )
            self.addCleanup(client.close)
            with patch.dict(os.environ, BANK_PARTNERS_JSON=settings):
                denied = client.post(
                    "/api/partner/orders",
                    json={"external": "one", "amount": 100, "title": "Local order"},
                )
                self.assertEqual(denied.status_code, 403)
                order = client.post(
                    "/api/partner/orders",
                    json={"external": "one", "amount": 100, "title": "Local order"},
                    headers={"Authorization": "Bearer " + token},
                )
                self.assertEqual(order.status_code, 200, order.text)
            receipt_token = "r" * 43
            with s.db(True) as conn:
                conn.execute(
                    "INSERT INTO receipts VALUES(?,?,?)",
                    (s.digest(receipt_token), order.json()["id"], s.now() + 60),
                )
            receipt = client.post("/api/receipt", json={"token": receipt_token})
            self.assertEqual(receipt.status_code, 200, receipt.text)
            self.assertEqual(client.post("/api/logout", json={}).status_code, 200)
            self.assertEqual(client.get("/api/state").status_code, 401)

    def test_session_and_provider_boundaries_are_explicit(self):
        contract = api_contract.build()
        self.assertEqual(contract["paths"]["/api/login"]["post"]["security"], [])
        self.assertEqual(contract["paths"]["/api/identity"]["get"]["security"], [])
        self.assertEqual(
            contract["paths"]["/api/state"]["get"]["security"],
            [{"BrowserSession": []}, {"LocalBrowserSession": []}],
        )
        self.assertIn(
            "provider",
            contract["paths"]["/hooks/yookassa/{key}"]["post"]["x-authentication"],
        )
        self.assertEqual(
            contract["components"]["securitySchemes"]["BrowserSession"]["in"], "cookie"
        )
        self.assertEqual(TestClient(main.app).get("/openapi.json").status_code, 404)

    def test_money_and_replay_contract(self):
        contract = api_contract.build()
        entry = contract["paths"]["/api/entries"]["post"]
        self.assertIn("owner", entry["x-idempotency"]["scope"])
        self.assertEqual(entry["x-idempotency"]["conflict_status"], 409)
        self.assertIn("копей", contract["x-money-units"])
        self.assertIn("409", entry["responses"])
        self.assertIn("unknown", contract["x-payment-states"])
        bill = contract["paths"]["/api/bills"]["post"]["x-idempotency"]
        transfer = contract["paths"]["/api/transfer"]["post"]["x-idempotency"]
        self.assertIn("merchant", bill["scope"])
        self.assertIn("current", bill["rule"])
        self.assertIn("hold", transfer["rule"])
        self.assertIn("deleted", entry["x-idempotency"]["rule"])

    def test_operation_payload_and_parameter_narrowing_are_detected(self):
        old = {
            "paths": {
                "/a": {
                    "post": {
                        "parameters": [
                            {
                                "name": "limit",
                                "in": "query",
                                "schema": {"type": "integer", "maximum": 100},
                            }
                        ],
                        "requestBody": {
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "amount": {"type": "integer", "minimum": 1}
                                        },
                                    }
                                }
                            }
                        },
                    }
                }
            }
        }
        new = copy.deepcopy(old)
        operation = new["paths"]["/a"]["post"]
        operation["parameters"][0]["schema"]["maximum"] = 10
        operation["requestBody"]["content"]["application/json"]["schema"]["properties"][
            "amount"
        ]["minimum"] = 50
        differences = api_contract.breaking_changes(old, new)
        self.assertTrue(
            any("maximum" in item and "limit" in item for item in differences),
            differences,
        )
        self.assertTrue(
            any("minimum" in item and "amount" in item for item in differences),
            differences,
        )

    def test_changed_request_schema_and_new_authentication_are_detected(self):
        old = {
            "paths": {
                "/a": {
                    "post": {
                        "security": [],
                        "requestBody": {
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Old"}
                                }
                            }
                        },
                    }
                }
            }
        }
        new = copy.deepcopy(old)
        new["paths"]["/a"]["post"]["security"] = [{"PartnerBearer": []}]
        new["paths"]["/a"]["post"]["requestBody"]["content"]["application/json"][
            "schema"
        ] = {"$ref": "#/components/schemas/New"}
        differences = api_contract.breaking_changes(old, new)
        self.assertTrue(
            any("authentication" in item for item in differences), differences
        )
        self.assertTrue(any("$ref" in item for item in differences), differences)

    def test_additional_auth_alternative_and_removed_constraint_are_compatible(self):
        old = {
            "paths": {
                "/a": {
                    "get": {
                        "security": [{"BrowserSession": []}],
                        "parameters": [
                            {
                                "name": "q",
                                "in": "query",
                                "schema": {"type": "string", "pattern": "^[a-z]+$"},
                            }
                        ],
                    }
                }
            }
        }
        new = copy.deepcopy(old)
        operation = new["paths"]["/a"]["get"]
        operation["security"].append({"LocalBrowserSession": []})
        del operation["parameters"][0]["schema"]["pattern"]
        self.assertEqual(api_contract.breaking_changes(old, new), [])

    def test_optional_field_is_compatible_but_required_and_removed_route_are_not(self):
        old = {
            "paths": {"/a": {"post": {}}},
            "components": {
                "schemas": {
                    "Input": {
                        "type": "object",
                        "properties": {"amount": {"type": "integer", "minimum": 1}},
                        "required": ["amount"],
                    }
                }
            },
        }
        new = copy.deepcopy(old)
        new["components"]["schemas"]["Input"]["properties"]["memo"] = {"type": "string"}
        self.assertEqual(api_contract.breaking_changes(old, new), [])
        new["components"]["schemas"]["Input"]["required"].append("memo")
        self.assertTrue(
            any("required" in x for x in api_contract.breaking_changes(old, new))
        )
        del new["paths"]["/a"]
        self.assertTrue(any("/a" in x for x in api_contract.breaking_changes(old, new)))

    def test_narrower_range_and_enum_are_detected(self):
        old = {
            "components": {
                "schemas": {
                    "Input": {
                        "properties": {
                            "amount": {"type": "integer", "minimum": 1, "maximum": 100},
                            "kind": {"type": "string", "enum": ["a", "b"]},
                        }
                    }
                }
            }
        }
        new = copy.deepcopy(old)
        new["components"]["schemas"]["Input"]["properties"]["amount"]["maximum"] = 50
        new["components"]["schemas"]["Input"]["properties"]["kind"]["enum"] = ["a"]
        differences = api_contract.breaking_changes(old, new)
        self.assertTrue(any("maximum" in x for x in differences))
        self.assertTrue(any("enum" in x for x in differences))


if __name__ == "__main__":
    unittest.main()
