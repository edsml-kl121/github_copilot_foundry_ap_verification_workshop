"""Offline tests of the public AP verification API."""

import unittest
import sqlite3
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.backend.main import app, read_only_database


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_queue_saves_verified_invoice_and_lists_it(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            app.state.queue_db_path = Path(directory) / "queue.sqlite3"
            self.addCleanup(lambda: delattr(app.state, "queue_db_path"))
            invoice = self.client.get("/api/samples/INV-TTS-2026-118").json()
            response = self.client.post("/api/review-queue", json={"invoice": invoice})
            self.assertEqual(response.status_code, 200)
            item = response.json()["item"]
            self.assertEqual(item["invoice"]["invoice_number"], invoice["invoice_number"])
            self.assertEqual(item["verification"]["outcome"], "ON HOLD")
            self.assertEqual(item["review_status"], "PENDING")
            listing = self.client.get("/api/review-queue").json()
            self.assertEqual(listing["database"], "review_queue")
            self.assertRegex(listing["database_description"], r"[\u0e00-\u0e7f]")
            self.assertEqual(listing["items"][0]["id"], item["id"])

    def test_queue_rejects_caller_supplied_outcome_and_reports_storage_errors(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            app.state.queue_db_path = Path(directory) / "queue.sqlite3"
            self.addCleanup(lambda: delattr(app.state, "queue_db_path"))
            invoice = self.client.get("/api/samples/INV-TTS-2026-118").json()
            response = self.client.post("/api/review-queue", json={
                "invoice": invoice, "outcome": "APPROVED",
            })
            self.assertEqual(response.status_code, 400)
            self.assertRegex(response.json()["detail"], r"[\u0e00-\u0e7f]")
            self.assertEqual(self.client.get("/api/review-queue").json()["items"], [])
            app.state.queue_db_path = Path(directory)
            response = self.client.get("/api/review-queue")
            self.assertEqual(response.status_code, 500)
            self.assertRegex(response.json()["detail"], r"[\u0e00-\u0e7f]")
            self.assertNotIn("Traceback", response.text)

    def test_queue_details_and_review_updates_persist_with_validation(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            app.state.queue_db_path = Path(directory) / "queue.sqlite3"
            self.addCleanup(lambda: delattr(app.state, "queue_db_path"))
            invoice = self.client.get("/api/samples/INV-TTS-2026-118").json()
            item = self.client.post("/api/review-queue", json={"invoice": invoice}).json()["item"]
            url = f"/api/review-queue/{item['id']}"
            self.assertEqual(self.client.get(url).json()["item"], item)
            response = self.client.patch(url, json={"review_status": "IN_REVIEW", "notes": "ตรวจสอบกับผู้ขาย"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["database"], "review_queue")
            saved = TestClient(app).get(url).json()["item"]
            self.assertEqual(saved["review_status"], "IN_REVIEW")
            self.assertEqual(saved["notes"], "ตรวจสอบกับผู้ขาย")
            self.assertEqual(saved["verification"], item["verification"])
            for method, path, payload in (
                ("patch", url, {"review_status": "APPROVED", "notes": ""}),
                ("patch", url, {"review_status": "DONE", "notes": [], "outcome": "APPROVED"}),
                ("get", "/api/review-queue/999999", None),
                ("post", "/api/review-queue", {"invoice": {}}),
            ):
                with self.subTest(path=path, payload=payload):
                    response = self.client.request(method, path, json=payload)
                    self.assertEqual(response.status_code, 400)
                    self.assertRegex(response.json()["detail"], r"[\u0e00-\u0e7f]")
            self.assertEqual(self.client.get(url).json()["item"], saved)

    def test_queue_actions_leave_synthetic_ap_database_unchanged(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory, read_only_database() as ap:
            app.state.queue_db_path = Path(directory) / "queue.sqlite3"
            self.addCleanup(lambda: delattr(app.state, "queue_db_path"))

            def snapshot(conn):
                tables = [row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
                )]
                return {name: [tuple(row) for row in conn.execute(f'SELECT * FROM "{name}"')] for name in tables}

            snapshots = []
            @contextmanager
            def shared_ap():
                with read_only_database() as conn:
                    before = snapshot(conn)
                    yield conn
                    snapshots.append((before, snapshot(conn)))

            before = snapshot(ap)
            invoice = self.client.get("/api/samples/INV-TTS-2026-118").json()
            with patch("src.backend.main.read_only_database", shared_ap):
                item = self.client.post("/api/review-queue", json={"invoice": invoice}).json()["item"]
                self.client.get("/api/review-queue")
                self.client.get(f"/api/review-queue/{item['id']}")
                self.client.patch(f"/api/review-queue/{item['id']}", json={
                    "review_status": "DONE", "notes": "ติดตามแล้ว"
                })
            self.assertEqual(snapshot(ap), before)
            self.assertEqual(len(snapshots), 1)
            self.assertEqual(snapshots[0], (before, before))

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
