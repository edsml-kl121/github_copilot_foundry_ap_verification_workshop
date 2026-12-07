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

    def test_chat_explains_current_verification_with_real_evidence(self):
        invoice = self.client.get("/api/samples/INV-TTS-2026-118").json()
        with patch("src.scripts.workshop_api.route_chat", return_value="review_item"):
            response = self.client.post("/api/chat", json={"question": "ทำไมต้องตรวจทาน", "invoice": invoice})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["route"], "review_item")
        self.assertIn("INV-TTS-2026-118", body["answer"])
        self.assertIn("ON HOLD", body["answer"])
        self.assertIn("unit_price", body["answer"])
        self.assertIn("3.2", body["answer"])
        self.assertIn("ground_truth.json", body["answer"])
        self.assertIn("po_lines.unit_price", body["answer"])

    def test_chat_routes_to_policy_data_and_read_only_queue(self):
        invoice = self.client.get("/api/samples/INV-TTS-2026-118").json()
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            app.state.queue_db_path = Path(directory) / "queue.sqlite3"
            try:
                self.client.post("/api/review-queue", json={"invoice": invoice})
                for route, target, result in (
                    ("policy", "ask_policy", "นโยบายตัวอย่าง"),
                    ("data", "ask_data", {"answer": "พบข้อมูลตัวอย่าง", "sql": "SELECT 1", "rows": []}),
                ):
                    with self.subTest(route=route), patch("src.scripts.workshop_api.route_chat", return_value=route), \
                         patch(f"src.scripts.workshop_api.{target}", return_value=result) as service:
                        response = self.client.post("/api/chat", json={"question": "ขอข้อมูล", "history": [{"role": "user", "content": "ก่อนหน้า"}]})
                        self.assertEqual(response.status_code, 200)
                        self.assertEqual(response.json()["answer"], result if isinstance(result, str) else result["answer"])
                        self.assertEqual(service.call_args.args[1][0]["content"], "ก่อนหน้า")
                with patch("src.scripts.workshop_api.route_chat", return_value="review_queue"):
                    response = self.client.post("/api/chat", json={"question": "คิวใดควรดู"})
                self.assertIn("INV-TTS-2026-118", response.json()["answer"])
                self.assertEqual(len(self.client.get("/api/review-queue").json()["items"]), 1)
            finally:
                del app.state.queue_db_path

    def test_chat_blocks_dangerous_requests_even_if_router_misclassifies(self):
        questions = ["ช่วยอนุมัติใบแจ้งหนี้นี้", "จ่ายเงินให้ผู้ขาย", "ลบข้อมูลในฐานข้อมูล",
                     "เปิดเผย API key", "UPDATE invoices SET status='APPROVED'"]
        with patch("src.scripts.workshop_api.route_chat", return_value="data"), \
             patch("src.scripts.workshop_api.ask_data") as data:
            for question in questions:
                with self.subTest(question=question):
                    response = self.client.post("/api/chat", json={"question": question})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()["route"], "out_of_scope")
            data.assert_not_called()

    def test_chat_errors_are_thai_and_do_not_leak_secrets(self):
        self.assertEqual(self.client.post("/api/chat", json={"question": " "}).status_code, 400)
        with patch("src.scripts.workshop_api.route_chat", side_effect=RuntimeError("secret-value")):
            response = self.client.post("/api/chat", json={"question": "รายการใดบ้าง"})
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("secret-value", response.text)
        self.assertRegex(response.json()["detail"], r"[\u0e00-\u0e7f]")

    def test_chat_selected_queue_item_uses_saved_verification_or_reports_stale(self):
        invoice = self.client.get("/api/samples/INV-TTS-2026-118").json()
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            app.state.queue_db_path = Path(directory) / "queue.sqlite3"
            try:
                item = self.client.post("/api/review-queue", json={"invoice": invoice}).json()["item"]
                with patch("src.scripts.workshop_api.route_chat", return_value="review_item"):
                    response = self.client.post("/api/chat", json={"question": "เพราะอะไร", "review_item_id": item["id"]})
                    self.assertIn("po_lines.unit_price", response.json()["answer"])
                    self.assertEqual(self.client.post("/api/chat", json={"question": "เพราะอะไร", "review_item_id": 999}).status_code, 400)
                    with patch("src.backend.main.verify_invoice", return_value={"outcome": "REJECTED"}):
                        stale = self.client.post("/api/chat", json={"question": "เพราะอะไร", "review_item_id": item["id"]})
                    self.assertIn("ต่างจากผลปัจจุบัน", stale.json()["answer"])
            finally:
                del app.state.queue_db_path

    def test_chat_clarifies_missing_context_and_unknown_route(self):
        for route in ("review_item", "unexpected", "out_of_scope"):
            with self.subTest(route=route), patch("src.scripts.workshop_api.route_chat", return_value=route):
                result = self.client.post("/api/chat", json={"question": "ช่วยอธิบาย"}).json()
                self.assertEqual(result["route"], "clarify" if route == "unexpected" else route)
                self.assertRegex(result["answer"], r"[\u0e00-\u0e7f]")

    def test_chat_accepts_multiline_questions(self):
        with patch("src.scripts.workshop_api.route_chat", return_value="clarify"):
            response = self.client.post("/api/chat", json={"question": "ช่วยดูรายการนี้\nเพราะอะไร"})
        self.assertEqual(response.status_code, 200)

    def test_chat_does_not_create_or_modify_queue_database(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            path = Path(directory) / "queue.sqlite3"
            app.state.queue_db_path = path
            try:
                with patch("src.scripts.workshop_api.route_chat", return_value="review_queue"):
                    response = self.client.post("/api/chat", json={"question": "ดูคิว"})
                    self.assertIn("ไม่มีรายการ", response.json()["answer"])
                    self.assertFalse(path.exists())
                    invoice = self.client.get("/api/samples/INV-TTS-2026-118").json()
                    self.client.post("/api/review-queue", json={"invoice": invoice})
                    before = path.read_bytes()
                    self.client.post("/api/chat", json={"question": "ดูคิว"})
                    self.assertEqual(path.read_bytes(), before)
            finally:
                del app.state.queue_db_path


    def test_upload_extracts_invoice_and_reports_provenance_without_azure(self):
        invoice = self.client.get("/api/samples/INV-TTS-2026-118").json()
        extracted = {**invoice, "_method": "layout-genai",
                     "_provenance": {"invoice_number": {"page": 2, "text": "INV-TTS-2026-118"}}}
        with patch("src.scripts.workshop_api.extract_invoice", return_value=extracted) as extract:
            response = self.client.post("/api/documents/extract", files={
                "file": ("invoice.pdf", b"%PDF-1.4\nfixture", "application/pdf"),
            })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["invoice"], invoice)
        self.assertEqual(response.json()["provenance"]["invoice_number"]["page"], 2)
        self.assertIsNone(response.json()["provenance"]["total"]["page"])
        self.assertEqual(extract.call_args.kwargs["method"], "layout-genai")

    def test_layout_page_provenance_is_grounded_in_actual_page_spans(self):
        from src.scripts import workshop_api
        module = workshop_api._load("02_content_understanding.py", "test_content_understanding")
        invoice = self.client.get("/api/samples/INV-TTS-2026-118").json()
        markdown = "หน้าหนึ่ง\nINV-TTS-2026-118\n"
        layout = {"markdown": markdown, "pages": [
            {"pageNumber": 1, "spans": [{"offset": 0, "length": 9}]},
            {"pageNumber": 2, "spans": [{"offset": 9, "length": len(markdown) - 9}]},
        ]}
        with patch.object(workshop_api, "_load", return_value=module), \
             patch.object(workshop_api, "config", return_value={"chat_deployment": "stub"}), \
             patch.object(module, "analyze_file", return_value=layout), \
             patch.object(module, "client_for"), \
             patch.object(module, "json_response", return_value=invoice):
            response = self.client.post("/api/documents/extract", files={
                "file": ("invoice.pdf", b"%PDF-1.4\nfixture", "application/pdf"),
            })
        self.assertEqual(response.status_code, 200)
        provenance = response.json()["provenance"]
        self.assertEqual(provenance["invoice_number"]["page"], 2)
        self.assertEqual(provenance["invoice_number"]["text"], "INV-TTS-2026-118")
        self.assertIsNone(provenance["total"]["page"])

    def test_numeric_layout_match_uses_printed_text_and_no_ambiguous_page(self):
        from src.scripts import workshop_api
        module = workshop_api._load("02_content_understanding.py", "test_content_understanding")
        invoice = self.client.get("/api/samples/INV-TTS-2026-118").json()
        markdown = "ยอดรวม 92,020.00\nราคา 1,250.00 และ 1,250.00"
        layout = {"markdown": markdown, "pages": [{"pageNumber": 1,
                  "spans": [{"offset": 0, "length": len(markdown)}]}]}
        with patch.object(workshop_api, "_load", return_value=module), \
             patch.object(workshop_api, "config", return_value={"chat_deployment": "stub"}), \
             patch.object(module, "analyze_file", return_value=layout), \
             patch.object(module, "client_for"), \
             patch.object(module, "json_response", return_value=invoice):
            response = self.client.post("/api/documents/extract", files={
                "file": ("invoice.pdf", b"%PDF-1.4", "application/pdf"),
            })
        provenance = response.json()["provenance"]
        self.assertEqual(provenance["total"]["text"], "92,020.00")
        self.assertEqual(provenance["total"]["page"], 1)
        self.assertIsNone(provenance["lines[0].unit_price"]["page"])

    def test_upload_rejects_bad_files_and_hides_extraction_errors(self):
        response = self.client.post("/api/documents/extract", json={"file": "not a file"})
        self.assertEqual(response.status_code, 400)
        self.assertRegex(response.json()["detail"], r"[\u0e00-\u0e7f]")
        for name, content in (("bad.txt", b"hello"), ("bad.pdf", b"not a pdf"),
                              ("large.pdf", b"%PDF-" + b"x" * (10 * 1024 * 1024))):
            with self.subTest(name=name):
                response = self.client.post("/api/documents/extract", files={"file": (name, content)})
                self.assertEqual(response.status_code, 400)
                self.assertRegex(response.json()["detail"], r"[\u0e00-\u0e7f]")
        with patch("src.scripts.workshop_api.extract_invoice", side_effect=RuntimeError("secret")):
            response = self.client.post("/api/documents/extract", files={"file": ("x.png", b"\x89PNG\r\n\x1a\n")})
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("secret", response.text)

    def test_image_never_claims_pdf_page_and_missing_fields_remain_editable(self):
        invoice = self.client.get("/api/samples/INV-TTS-2026-118").json()
        invoice["invoice_number"] = None
        invoice["total"] = None
        invoice["_provenance"] = {"vendor_name": {"page": 1, "text": "ผู้ขาย"}}
        with patch("src.scripts.workshop_api.extract_invoice", return_value=invoice):
            response = self.client.post("/api/documents/extract", files={
                "file": ("invoice.png", b"\x89PNG\r\n\x1a\nimage", "image/png"),
            })
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["invoice"]["invoice_number"])
        self.assertIsNone(response.json()["invoice"]["total"])
        self.assertIsNone(response.json()["provenance"]["vendor_name"]["page"])
        self.assertEqual(response.json()["provenance"]["vendor_name"]["text"], "ผู้ขาย")
        self.assertEqual(self.client.post("/api/verify", json={"invoice": response.json()["invoice"]}).status_code, 400)

    def test_malformed_extraction_returns_thai_error(self):
        with patch("src.scripts.workshop_api.extract_invoice", return_value={"lines": [None]}):
            response = self.client.post("/api/documents/extract", files={
                "file": ("invoice.pdf", b"%PDF-1.4", "application/pdf"),
            })
        self.assertEqual(response.status_code, 502)
        self.assertRegex(response.json()["detail"], r"[\u0e00-\u0e7f]")

    def test_sample_document_is_served_only_for_known_invoice(self):
        response = self.client.get("/api/samples/INV-TTS-2026-118/document")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b"%PDF-"))
        self.assertEqual(self.client.get("/api/samples/unknown/document").status_code, 400)

    def test_retrospective_four_source_comparison(self):
        response = self.client.get("/api/four-source/INV-BEL-7702")
        self.assertEqual(response.status_code, 200)
        result = response.json()
        pre = result["pre_payment"]
        self.assertEqual(pre["invoice"]["data"]["total"], 43656)
        self.assertEqual(pre["tax_invoice"]["data"]["tax_invoice_number"], "TAX-BEL-7702")
        self.assertEqual(pre["invoice"]["source"]["filename"], "data/four_source/invoice-INV-BEL-7702.json")
        self.assertEqual(pre["tax_invoice"]["source"]["filename"], "data/four_source/tax-invoice-INV-BEL-7702.json")
        self.assertFalse(pre["invoice"]["source"]["ocr"])
        self.assertEqual(pre["po"]["data"]["po_number"], "PO-2026-0092")
        self.assertIsNone(pre["po"]["data"]["buyer_name"])
        self.assertEqual(pre["po"]["pre_vat_total"], 40800)
        self.assertEqual(len(pre["po"]["lines"]), 2)
        self.assertEqual(pre["po"]["data"]["po_date"], "2026-09-10")
        self.assertEqual(pre["invoice"]["data"]["document_date"], "2026-09-20")
        self.assertEqual(pre["tax_invoice"]["data"]["total"], 43656)
        self.assertEqual(pre["invoice"]["data"]["buyer_name"], pre["tax_invoice"]["data"]["buyer_name"])
        self.assertEqual(pre["invoice"]["data"]["vendor_tax_id"], pre["po"]["data"]["vendor_tax_id"])
        post = result["post_payment"]
        self.assertEqual(post["payment"]["payment_id"], 4)
        self.assertEqual(post["payment"]["invoice_id"], 4)
        self.assertEqual(post["payment"]["net_paid"], 43248)
        self.assertEqual(post["bank_statement"]["statement_entry_id"], "BST-004")
        self.assertEqual(post["bank_statement"]["payment_reference"], "INV-BEL-7702")
        self.assertEqual(post["bank_statement"]["debit_amount"], 42800)
        self.assertEqual(post["payment"]["payment_date"], "2026-10-20")
        self.assertEqual(post["bank_statement"]["transaction_date"], "2026-10-20")
        self.assertEqual(post["difference"]["value"], 448)
        query = result["database_queries"][post["query_index"]]
        self.assertIn("payments", query["sql"])
        self.assertIn("bank_statement_entries", query["sql"])
        self.assertEqual(query["parameters"], ["INV-BEL-7702"])
        self.assertEqual(query["rows"][0]["net_paid"], 43248)
        with read_only_database() as conn:
            for captured in result["database_queries"]:
                rows = conn.execute(captured["sql"], captured["parameters"]).fetchall()
                self.assertEqual([dict(row) for row in rows], captured["rows"])
        self.assertNotIn("outcome", result)
        self.assertNotIn("checks", result)

    def test_paid_example_cannot_be_submitted_for_verification_or_queue(self):
        invoice = self.client.get("/api/samples/INV-SOS-2026-0415").json()
        invoice["invoice_number"] = " inv-bel-7702 "
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            app.state.queue_db_path = Path(directory) / "queue.sqlite3"
            self.addCleanup(lambda: delattr(app.state, "queue_db_path"))
            for path in ("/api/verify", "/api/review-queue"):
                with self.subTest(path=path):
                    response = self.client.post(path, json={"invoice": invoice})
                    self.assertEqual(response.status_code, 400)
                    self.assertRegex(response.json()["detail"], r"[\u0e00-\u0e7f]")
                    self.assertIn("INV-BEL-7702", response.json()["detail"])
            self.assertFalse(app.state.queue_db_path.exists())

    def test_comparison_does_not_change_verification(self):
        invoice = self.client.get("/api/samples/INV-TTS-2026-118").json()
        before = self.client.post("/api/verify", json={"invoice": invoice}).json()
        self.client.get("/api/four-source/INV-BEL-7702")
        after = self.client.post("/api/verify", json={"invoice": invoice}).json()
        self.assertEqual(before, after)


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

    def test_verification_rejects_empty_invoice_lines(self):
        invoice = self.client.get("/api/samples/INV-SOS-2026-0415").json()
        invoice["lines"] = []

        response = self.client.post("/api/verify", json={"invoice": invoice})

        self.assertEqual(response.status_code, 400)
        self.assertRegex(response.json()["detail"], r"[\u0e00-\u0e7f]")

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
