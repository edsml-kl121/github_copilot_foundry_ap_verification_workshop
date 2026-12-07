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

    def test_price_variance_evidence_uses_actual_sample_and_database(self):
        invoice = self.client.get("/api/samples/INV-TTS-2026-118").json()
        result = self.client.post("/api/verify", json={"invoice": invoice}).json()
        self.assertEqual(result["outcome"], "ON HOLD")
        check = next(c for c in result["checks"] if c["id"] == "unit_price")
        self.assertEqual(check["policy"]["section"], "3.2")
        self.assertIsNone(check["policy"]["page"])
        invoice_price, po_price = check["comparisons"][0]["sides"]
        self.assertEqual(invoice_price["value"], 1250)
        self.assertIn('["INV-TTS-2026-118.pdf"].lines[0].unit_price', invoice_price["source"]["path"])
        self.assertFalse(invoice_price["source"]["ocr"])
        self.assertEqual(po_price["value"], 1150)
        self.assertEqual(po_price["source"]["column"], "po_lines.unit_price")
        self.assertEqual(po_price["source"]["row_key"], {"po_number": "PO-2026-0102", "line_no": 1})
        calc = check["comparisons"][0]["calculations"]
        self.assertEqual(calc[0]["value"], 100)
        self.assertEqual(calc[1]["value"], 8.7)
        self.assertEqual(calc[1]["threshold"], 2)
        self.assertEqual(check["comparisons"][0]["item_code"], "SVC-LAPTOP-IMG")
        query = result["database_queries"][po_price["source"]["query_index"]]
        self.assertIn("FROM po_lines", query["sql"])
        self.assertEqual(query["parameters"], ["PO-2026-0102"])
        self.assertTrue(any(row["unit_price"] == 1150 for row in query["rows"]))

    def test_missing_vendor_and_po_capture_empty_queries_and_request_origin(self):
        invoice = self.client.get("/api/samples/INV-TTS-2026-118").json()
        invoice.update(vendor_tax_id="unknown", vendor_name="unknown")
        result = self.client.post("/api/verify", json={"invoice": invoice}).json()
        self.assertEqual(len(result["database_queries"]), 2)
        self.assertTrue(all(q["row_count"] == 0 and q["rows"] == [] for q in result["database_queries"]))
        self.assertEqual(result["database_queries"][0]["parameters"], ["unknown"])
        check = next(c for c in result["checks"] if c["id"] == "vendor_known")
        self.assertEqual(check["comparisons"][0]["sides"][0]["source"]["kind"], "request")
        self.assertEqual(check["comparisons"][0]["sides"][1]["source"]["query_indexes"], [0, 1])
        invoice = self.client.get("/api/samples/INV-TTS-2026-118").json()
        invoice["po_number"] = "PO-MISSING"
        result = self.client.post("/api/verify", json={"invoice": invoice}).json()
        check = next(c for c in result["checks"] if c["id"] == "po_exists")
        query_index = check["comparisons"][0]["sides"][1]["source"]["query_index"]
        self.assertEqual(result["database_queries"][query_index]["parameters"], ["PO-MISSING"])
        self.assertEqual(result["database_queries"][query_index]["rows"], [])

    def test_all_checks_have_comparisons_and_calculated_input_provenance(self):
        for number in ("INV-TTS-2026-118", "INV-SOS-2026-0415", "INV-BEL-7781"):
            with self.subTest(number=number):
                invoice = self.client.get(f"/api/samples/{number}").json()
                result = self.client.post("/api/verify", json={"invoice": invoice}).json()
                for check in result["checks"]:
                    self.assertTrue(check["comparisons"], check["id"])
                    self.assertTrue(all(len(item["sides"]) == 2 for item in check["comparisons"]))
                    self.assertIsNone(check["policy"]["page"])
                subtotal = next(c for c in result["checks"] if c["id"] == "subtotal")
                calculation = subtotal["comparisons"][0]["calculations"][0]
                self.assertEqual(calculation["field"], "expected_subtotal")
                self.assertTrue(calculation["inputs"])
                vat = next(c for c in result["checks"] if c["id"] == "vat")
                self.assertEqual(vat["comparisons"][0]["calculations"][0]["field"], "expected_vat")
                self.assertTrue(result["net_payable_calculation"]["inputs"])
                if number == "INV-TTS-2026-118":
                    self.assertEqual(calculation["value"], 82000)
                    self.assertEqual(vat["comparisons"][0]["calculations"][0]["value"], 6020)
                    self.assertEqual(result["net_payable_calculation"]["value"], 89440)

    def test_comparisons_cover_fallback_and_other_check_paths(self):
        invoice = self.client.get("/api/samples/INV-TTS-2026-118").json()
        invoice["vendor_tax_id"] = "unknown"
        result = self.client.post("/api/verify", json={"invoice": invoice}).json()
        vendor = next(c for c in result["checks"] if c["id"] == "vendor_known")
        self.assertEqual(len(result["database_queries"][0]["rows"]), 0)
        self.assertEqual(result["database_queries"][1]["parameters"], [invoice["vendor_name"]])
        self.assertTrue(any(c["sides"][0]["field"] == "vendor_name" for c in vendor["comparisons"]))
        invoice["buyer_tax_id"] = "other"
        invoice["po_number"] = "PO-2026-0101"
        invoice["lines"][0]["line_no"] = 99
        invoice["lines"][0]["item_code"] = "not-on-po"
        result = self.client.post("/api/verify", json={"invoice": invoice}).json()
        self.assertEqual(result["outcome"], "REJECTED")
        for check in result["checks"]:
            self.assertTrue(check["comparisons"], check["id"])
        self.assertTrue({"buyer_entity", "po_vendor", "line_match"} <= {c["id"] for c in result["checks"]})


if __name__ == "__main__":
    unittest.main()
