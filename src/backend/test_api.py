"""Offline tests of the public AP verification API."""

import unittest
import sqlite3

from fastapi.testclient import TestClient

from src.backend.main import app, read_only_database


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_list_and_load_workshop_samples(self):
        response = self.client.get("/api/samples")
        self.assertEqual(response.status_code, 200)
        samples = response.json()
        self.assertEqual(len(samples), 5)
        self.assertIn("INV-SOS-2026-0415", samples)
        response = self.client.get("/api/samples/INV-SOS-2026-0415")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["total"], 68587.0)

    def test_workshop_scenarios_and_duplicate(self):
        scenarios = {
            "INV-SOS-2026-0415": "APPROVED",
            "INV-TTS-2026-118": "ON HOLD",
            "INV-BEL-7781": "ON HOLD",
            "INV-CMP-2026-0057": "ON HOLD",
            "INV-ENG-2026-001": "APPROVED",
        }
        for number, expected in scenarios.items():
            with self.subTest(number=number):
                invoice = self.client.get(f"/api/samples/{number}").json()
                response = self.client.post("/api/verify", json={"invoice": invoice})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["outcome"], expected)
        invoice = self.client.get("/api/samples/INV-SOS-2026-0415").json()
        invoice["invoice_number"] = "INV-SOS-2026-0388"
        result = self.client.post("/api/verify", json={"invoice": invoice}).json()
        self.assertEqual(result["outcome"], "REJECTED")
        self.assertTrue(any(check["id"] == "duplicate" and check["status"] == "REJECT"
                            for check in result["checks"]))

    def test_bad_requests_return_thai_error_without_traceback(self):
        invoice = self.client.get("/api/samples/INV-SOS-2026-0415").json()
        for payload in ({}, {"invoice": []}, {"invoice": {**invoice, "invoice_date": "2026-99-99"}},
                        {"invoice": {**invoice, "total": -1}},
                        {"invoice": {**invoice, "subtotal": 1e308}}):
            with self.subTest(payload=payload):
                response = self.client.post("/api/verify", json=payload)
                self.assertEqual(response.status_code, 400)
                self.assertRegex(response.json()["detail"], r"[\u0e00-\u0e7f]")
                self.assertNotIn("Traceback", response.text)
        response = self.client.post("/api/verify", content="{", headers={"Content-Type": "application/json"})
        self.assertEqual(response.status_code, 400)
        self.assertRegex(response.json()["detail"], r"[\u0e00-\u0e7f]")
        self.assertEqual(self.client.get("/api/samples/unknown").status_code, 400)

    def test_database_rejects_writes_and_disabling_read_only(self):
        with read_only_database() as conn:
            for statement in ("DELETE FROM invoices", "CREATE TABLE unexpected (id INTEGER)",
                              "PRAGMA query_only = OFF"):
                with self.subTest(statement=statement), self.assertRaises(sqlite3.DatabaseError):
                    conn.execute(statement)
            self.assertGreater(conn.execute("SELECT COUNT(*) FROM invoices").fetchone()[0], 0)

    def test_verification_returns_workshop_calculation_and_checks(self):
        invoice = self.client.get("/api/samples/INV-SOS-2026-0415").json()
        result = self.client.post("/api/verify", json={"invoice": invoice}).json()
        self.assertIn("AP Manager", result["approver"])
        self.assertEqual(result["withholding_tax"], {"rate_pct": 0.0, "amount": 0.0, "net_payable": 68587.0})
        self.assertTrue(any(check["id"] == "duplicate" and check["status"] == "PASS"
                            and check["detail"] for check in result["checks"]))


if __name__ == "__main__":
    unittest.main()
