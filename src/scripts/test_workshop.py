"""Offline tests for the rules, Text2SQL guardrail and Content Understanding extraction."""

from __future__ import annotations

import importlib
import json
import os
import sqlite3
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from pypdf import PdfReader

from src.scripts.common import DATA, GROUND_TRUTH
from src.scripts import ap_tools
from src.scripts.text2sql import assert_read_only
from src.scripts.verify import verify_invoice
from src.scripts import workshop_api


class PythonWorkshopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn = sqlite3.connect(":memory:")
        cls.conn.row_factory = sqlite3.Row
        cls.conn.executescript((DATA / "ap_database.sql").read_text(encoding="utf-8"))
        cls.invoices = json.loads(GROUND_TRUTH.read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()

    def test_sample_outcomes_match_the_workshop_scenarios(self):
        expected = {
            "INV-SOS-2026-0415.pdf": "APPROVED",
            "INV-TTS-2026-118.pdf": "ON HOLD",
            "INV-BEL-7781.pdf": "ON HOLD",
            "INV-CMP-2026-0057.pdf": "ON HOLD",
            "INV-ENG-2026-001.pdf": "APPROVED",
        }
        for name, outcome in expected.items():
            with self.subTest(invoice=name):
                result = verify_invoice(self.conn, self.invoices[name])
                self.assertEqual(result["outcome"], outcome)

    def test_duplicate_invoice_is_rejected(self):
        invoice = dict(self.invoices["INV-SOS-2026-0415.pdf"])
        invoice["invoice_number"] = "INV-SOS-2026-0388"
        result = verify_invoice(self.conn, invoice)
        self.assertEqual(result["outcome"], "REJECTED")
        self.assertTrue(any(check["id"] == "duplicate" and check["status"] == "REJECT"
                            for check in result["checks"]))

    def test_sql_guardrail_accepts_select_and_blocks_writes(self):
        self.assertEqual(assert_read_only("SELECT 1;"), "SELECT 1")
        for sql in ("DELETE FROM invoices", "SELECT 1; DROP TABLE invoices", "PRAGMA table_info(invoices)"):
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                assert_read_only(sql)

    def test_policy_answers_report_only_cited_files_and_pages(self):
        policy = importlib.import_module("src.scripts.03_vector_search")
        citations = [
            SimpleNamespace(type="file_citation", filename="Contoso_AP_Invoice_Policy__page_0004.pdf", file_id="f4"),
            SimpleNamespace(type="file_citation", filename="Contoso_AP_Invoice_Policy__page_0004.pdf", file_id="f4"),
            SimpleNamespace(type="file_citation", filename="older-policy.pdf", file_id="old"),
        ]
        response = SimpleNamespace(
            output_text="คำตอบ",
            output=[SimpleNamespace(type="message", content=[SimpleNamespace(annotations=citations)])],
        )
        client = SimpleNamespace(responses=SimpleNamespace(create=unittest.mock.Mock(return_value=response)))
        answer = policy.ask_policy(client, "store", "คำถาม", "test")
        self.assertIn("Contoso_AP_Invoice_Policy.pdf, หน้า 4", answer)
        self.assertEqual(answer.count("หน้า 4"), 1)
        self.assertIn("older-policy.pdf, ไม่ระบุหน้า", answer)
        response.output = []
        self.assertIn("ไม่พบแหล่งอ้างอิงในคำตอบ", policy.ask_policy(client, "store", "คำถาม", "test"))

    def test_policy_index_uses_single_page_files_and_cleans_up_on_failure(self):
        policy = importlib.import_module("src.scripts.03_vector_search")
        client = unittest.mock.Mock()
        client.vector_stores.create.return_value = SimpleNamespace(id="store")
        pages = PdfReader(policy.POLICY_PDF).pages
        client.files.create.side_effect = [SimpleNamespace(id=f"file-{i}") for i in range(len(pages))]
        with patch.dict(os.environ, {"AP_POLICY_VECTOR_STORE_ID": ""}):
            store, created, file_ids = policy.ensure_policy_vector_store(client)
        self.assertEqual((store, created), ("store", True))
        self.assertEqual(len(file_ids), len(pages))
        for i, call in enumerate(client.files.create.call_args_list, start=1):
            page_file = call.kwargs["file"]
            self.assertEqual(page_file.name, f"{policy.POLICY_PDF.stem}__page_{i:04}.pdf")
            self.assertEqual(len(PdfReader(page_file).pages), 1)

        client = unittest.mock.Mock()
        client.vector_stores.create.return_value = SimpleNamespace(id="store")
        client.files.create.side_effect = [SimpleNamespace(id="file-1"), RuntimeError("upload failed")]
        with patch.dict(os.environ, {"AP_POLICY_VECTOR_STORE_ID": ""}), \
                self.assertRaisesRegex(RuntimeError, "upload failed"):
            policy.ensure_policy_vector_store(client)
        client.vector_stores.delete.assert_called_once_with("store")
        client.files.delete.assert_called_once_with("file-1")

        client = unittest.mock.Mock()
        with patch.dict(os.environ, {"AP_POLICY_VECTOR_STORE_ID": "existing"}):
            self.assertEqual(policy.ensure_policy_vector_store(client), ("existing", False, []))
        client.vector_stores.create.assert_not_called()

    def test_statement_data_is_available_to_read_only_agents(self):
        sql = (
            "SELECT i.invoice_number, p.net_paid, b.debit_amount FROM payments p "
            "JOIN invoices i ON i.invoice_id = p.invoice_id "
            "LEFT JOIN bank_statement_entries b ON b.payment_reference = i.invoice_number "
            "ORDER BY p.payment_id"
        )
        rows = json.loads(ap_tools.query_ap_database(sql))
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[0]["net_paid"], rows[0]["debit_amount"])
        self.assertEqual((rows[3]["invoice_number"], rows[3]["net_paid"], rows[3]["debit_amount"]),
                         ("INV-BEL-7702", 43248.0, 42800.0))
        self.assertIsNone(rows[4]["debit_amount"])
        unmatched = json.loads(ap_tools.query_ap_database(
            "SELECT b.payment_reference FROM bank_statement_entries b "
            "WHERE NOT EXISTS (SELECT 1 FROM payments p JOIN invoices i ON i.invoice_id=p.invoice_id "
            "WHERE i.invoice_number=b.payment_reference)"
        ))
        self.assertEqual(unmatched, [{"payment_reference": "UNKNOWN-2026-001"}])
        self.assertIn("error", json.loads(ap_tools.query_ap_database("DELETE FROM bank_statement_entries")))

        text2sql = importlib.import_module("src.scripts.04_text2sql")
        client = SimpleNamespace(responses=SimpleNamespace(
            create=unittest.mock.Mock(return_value=SimpleNamespace(output_text="ผลตัวอย่าง"))
        ))
        with patch.object(text2sql, "generate_sql", return_value={"sql": sql, "reasoning": "test"}):
            result = text2sql.text2sql(client, "เปรียบเทียบรายการจ่าย", {"chat_deployment": "test"})
        self.assertEqual(result["rows"], rows)

    def test_text2sql_repairs_missing_item_column_with_failed_sql_and_error(self):
        text2sql = importlib.import_module("src.scripts.04_text2sql")
        for item_code, quantity in (("LOG-BKK-RYG", 100), ("LOG-FUEL", 5)):
            with self.subTest(item_code=item_code):
                bad_sql = (
                    "SELECT SUM(quantity_received) AS received FROM grn_lines "
                    f"WHERE po_number='PO-2026-0103' AND grn_lines.item_code='{item_code}'"
                )
                corrected_sql = (
                    "SELECT SUM(g.quantity_received) AS received FROM grn_lines g "
                    "JOIN po_lines p ON p.po_number=g.po_number AND p.line_no=g.line_no "
                    f"WHERE g.po_number='PO-2026-0103' AND p.item_code='{item_code}'"
                )
                client = unittest.mock.Mock()
                client.responses.create.side_effect = [
                    SimpleNamespace(output_text=json.dumps({"sql": bad_sql, "reasoning": "first"})),
                    SimpleNamespace(output_text=json.dumps({"sql": corrected_sql, "reasoning": "repair"})),
                    SimpleNamespace(output_text=f"รับแล้ว {quantity} หน่วย"),
                ]
                result = text2sql.text2sql(client, f"รับ {item_code} ใน PO-2026-0103 กี่หน่วย",
                                          {"chat_deployment": "test", "as_of_date": "2026-11-24"})
                self.assertEqual(result["rows"], [{"received": quantity}])
                self.assertEqual(result["sql"], corrected_sql)
                self.assertEqual(result["reasoning"], "repair")
                retry = client.responses.create.call_args_list[1].kwargs
                self.assertIn(bad_sql, retry["input"])
                self.assertIn("no such column: grn_lines.item_code", retry["input"])
                self.assertIn("CREATE TABLE po_lines", retry["instructions"])
                self.assertIn("CREATE TABLE grn_lines", retry["instructions"])
                self.assertEqual(client.responses.create.call_count, 3)

    def test_text2sql_stops_after_three_failed_queries_without_answering(self):
        text2sql = importlib.import_module("src.scripts.04_text2sql")
        client = unittest.mock.Mock()
        conn = text2sql.open_database()
        with patch.object(text2sql, "open_database", return_value=conn), \
                patch.object(text2sql, "generate_sql",
                             return_value={"sql": "SELECT missing_column FROM grn_lines",
                                           "reasoning": "invalid"}) as generate:
            with self.assertRaisesRegex(ValueError, "3.*missing_column"):
                text2sql.text2sql(client, "คำถาม", {"chat_deployment": "test"})
        self.assertEqual(generate.call_count, 3)
        client.responses.create.assert_not_called()
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")

    def test_text2sql_checks_repaired_queries_before_execution(self):
        text2sql = importlib.import_module("src.scripts.04_text2sql")
        client = unittest.mock.Mock()
        with patch.object(text2sql, "generate_sql", side_effect=[
            {"sql": "SELECT missing_column FROM invoices", "reasoning": "invalid"},
            {"sql": "DELETE FROM invoices", "reasoning": "unsafe repair"},
            {"sql": "SELECT COUNT(*) AS count FROM invoices", "reasoning": "safe repair"},
        ]):
            result = text2sql.text2sql(client, "คำถาม", {"chat_deployment": "test"})
        count = self.conn.execute("SELECT COUNT(*) FROM invoices").fetchone()[0]
        self.assertEqual(result["rows"], [{"count": count}])
        client.responses.create.assert_called_once()

    def test_four_source_documents_link_to_historical_records(self):
        documents = DATA / "four_source"
        invoice = json.loads((documents / "invoice-INV-BEL-7702.json").read_text(encoding="utf-8"))
        tax = json.loads((documents / "tax-invoice-INV-BEL-7702.json").read_text(encoding="utf-8"))
        for field in ("invoice_number", "po_number", "document_date", "buyer_name", "buyer_tax_id",
                      "vendor_name", "vendor_tax_id", "subtotal", "vat", "total", "currency"):
            with self.subTest(field=field):
                self.assertEqual(invoice[field], tax[field])
        for stem, title, source in (
            ("invoice-INV-BEL-7702", "ใบแจ้งหนี้", invoice),
            ("tax-invoice-INV-BEL-7702", "ใบกำกับภาษี", tax),
        ):
            with self.subTest(document=stem):
                pages = PdfReader(documents / f"{stem}.pdf").pages
                self.assertEqual(len(pages), 1)
                text = pages[0].extract_text()
                for expected in (title, source["invoice_number"], source["po_number"],
                                 source["document_date"], source["vendor_name"], source["vendor_tax_id"],
                                 source["buyer_name"], source["buyer_tax_id"], "40,800.00",
                                 "2,856.00", "43,656.00"):
                    self.assertIn(expected, text)
                if "tax_invoice_number" in source:
                    self.assertIn(source["tax_invoice_number"], text)
        row = self.conn.execute(
            """SELECT i.po_number, i.invoice_date, i.subtotal, i.vat_amount, i.total_amount,
                      v.vendor_name, v.tax_id, p.net_paid, p.wht_amount, b.debit_amount
               FROM invoices i JOIN vendors v ON v.vendor_id = i.vendor_id
               JOIN payments p ON p.invoice_id = i.invoice_id
               JOIN bank_statement_entries b ON b.payment_reference = i.invoice_number
               WHERE i.invoice_number = ? AND i.status = 'PAID'""",
            (invoice["invoice_number"],),
        ).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual((row["po_number"], row["invoice_date"], row["subtotal"], row["vat_amount"],
                          row["total_amount"], row["vendor_name"], row["tax_id"]),
                         (invoice["po_number"], invoice["document_date"], invoice["subtotal"], invoice["vat"],
                          invoice["total"], invoice["vendor_name"], invoice["vendor_tax_id"]))
        self.assertEqual(row["net_paid"], invoice["total"] - row["wht_amount"])
        self.assertEqual(row["net_paid"] - row["debit_amount"], 448)

    def test_thai_invoices_remain_consistent_with_database_and_ocr(self):
        ocr = workshop_api._load("02_content_understanding.py", "ap_cu_test")
        for filename, invoice in self.invoices.items():
            with self.subTest(invoice=filename):
                vendor = self.conn.execute(
                    "SELECT vendor_name FROM vendors WHERE tax_id=?", (invoice["vendor_tax_id"],)
                ).fetchone()
                self.assertEqual(vendor["vendor_name"], invoice["vendor_name"])
                if not filename.endswith(".pdf"):
                    continue
                reader = PdfReader(DATA / "invoices" / filename)
                self.assertEqual(len(reader.pages), 1)
                text = reader.pages[0].extract_text()
                self.assertIn(invoice["vendor_name"], text)
                self.assertIn("TAX INVOICE" if filename == "INV-ENG-2026-001.pdf" else "ใบกำกับภาษี", text)
                self.assertIn(invoice["invoice_number"], text)
                self.assertEqual(
                    ocr._extract_bank_details(text), (invoice["bank_name"], invoice["bank_account"])
                )
                for line in invoice["lines"]:
                    self.assertIn(line["item_code"], text)
                    description = self.conn.execute(
                        "SELECT description FROM po_lines WHERE po_number=? AND item_code=?",
                        (invoice["po_number"], line["item_code"]),
                    ).fetchone()["description"]
                    self.assertEqual(line["description"], description)
                    self.assertIn("".join(description.split()), "".join(text.split()))

    def test_ocr_bank_parser_preserves_english_and_handles_thai(self):
        ocr = workshop_api._load("02_content_understanding.py", "ap_cu_test")
        for text, expected in (
            ("Please remit to: Bangkok Bank, Account No. 234-5-67890-1",
             ("Bangkok Bank", "234-5-67890-1")),
            ("โอนเงินไปยัง: ธนาคารกรุงเทพ,\nเลขที่บัญชี 234-5-67890-1",
             ("ธนาคารกรุงเทพ", "234-5-67890-1")),
            ("ไม่มีรายละเอียดบัญชี", (None, None)),
        ):
            with self.subTest(text=text):
                self.assertEqual(ocr._extract_bank_details(text), expected)

    CFG = {
        "cu_endpoint": "https://example.cognitiveservices.azure.com/",
        "api_key": "test-key",
        "chat_deployment": "test-chat",
        "cu_analyzer_id": "apInvoiceTh",
        "cu_completion_model": "gpt-4.1",
        "cu_embedding_model": "text-embedding-3-large",
    }

    @staticmethod
    def _cu_fields(invoice: dict) -> dict:
        def field(kind, value, confidence=0.95):
            key = {"string": "valueString", "date": "valueDate", "number": "valueNumber",
                   "integer": "valueInteger"}[kind]
            return {"type": kind, key: value, "confidence": confidence}

        cu = workshop_api._load("02_content_understanding.py", "ap_cu_fields_helper")
        fields = {name: field(kind, invoice[key])
                  for name, (key, kind, _method, _desc) in cu.CU_HEADER_FIELDS.items()}
        fields["Lines"] = {"type": "array", "valueArray": [
            {"type": "object", "valueObject": {
                name: field(kind, line[key]) for name, (key, kind, _desc) in cu.CU_LINE_FIELDS.items()
            }} for line in invoice["lines"]
        ]}
        return fields

    def test_layout_genai_sends_file_to_cu_layout_then_strict_schema(self):
        cu = workshop_api._load("02_content_understanding.py", "ap_cu_layout_test")
        invoice = {k: v for k, v in self.invoices["INV-TTS-2026-118.pdf"].items() if not k.startswith("_")}
        invoice["vendor_tax_id"] = "0-1055-62223-33-4"
        markdown = "# ใบกำกับภาษี\n\n| รหัสสินค้า | จำนวน |\n| --- | --- |\n| SVC-LAPTOP-IMG | 40 |\n"
        create = unittest.mock.Mock(return_value=SimpleNamespace(output_text=json.dumps(invoice)))
        client = SimpleNamespace(responses=SimpleNamespace(create=create))
        replies = [
            (202, {"Operation-Location": "https://example.test/op"}, b""),
            (200, {}, b'{"status": "Running"}'),
            (200, {}, json.dumps({"status": "Succeeded",
                                  "result": {"contents": [{"markdown": markdown}]}}).encode()),
        ]
        path = DATA / "invoices" / "INV-TTS-2026-118.pdf"
        with patch.object(cu, "_request", side_effect=replies) as request, \
                patch.object(cu.time, "sleep"), patch.object(cu, "client_for", return_value=client):
            result = cu.extract_layout_genai(path, self.CFG)
        analyze = request.call_args_list[0]
        self.assertIn("/contentunderstanding/analyzers/prebuilt-layout:analyzeBinary?api-version=2025-11-01",
                      analyze.args[0])
        self.assertEqual(analyze.kwargs["headers"]["Content-Type"], "application/pdf")
        self.assertEqual(analyze.kwargs["data"], path.read_bytes())
        payload = create.call_args.kwargs
        self.assertEqual(payload["model"], "test-chat")
        self.assertIn(markdown, payload["input"][0]["content"])
        self.assertEqual(payload["text"]["format"]["schema"], cu.INVOICE_SCHEMA)
        self.assertEqual(result["vendor_tax_id"], "0105562223334")
        truth = self.invoices["INV-TTS-2026-118.pdf"]
        self.assertTrue(all(row["match"] for row in cu.compare_to_truth(result, truth)))

    def test_setup_checks_only_the_models_and_layout_used_by_the_lab(self):
        setup = importlib.import_module("src.scripts.00_check_setup")
        cfg = {
            "endpoint": "https://example.test/",
            "cu_endpoint": "https://example.test/",
            "api_key": "test-key",
            "chat_deployment": "test-chat",
        }
        client = SimpleNamespace(responses=SimpleNamespace(
            create=unittest.mock.Mock(return_value=SimpleNamespace(output_text="ready"))
        ))
        with patch.object(setup, "config", return_value=cfg), \
                patch.object(setup, "client_for", return_value=client), \
                patch.object(setup.urllib.request, "urlopen") as urlopen, \
                patch("builtins.print"), self.assertRaises(SystemExit) as exit_code:
            setup.main()
        self.assertEqual(exit_code.exception.code, 0)
        urlopen.assert_called_once()
        self.assertIn("/analyzers/prebuilt-layout?", urlopen.call_args.args[0].full_url)

        with patch.object(setup, "config", return_value=cfg), \
                patch.object(setup, "client_for", return_value=client), \
                patch.object(setup.urllib.request, "urlopen", side_effect=OSError("unreachable")), \
                patch("builtins.print") as output, self.assertRaises(SystemExit) as exit_code:
            setup.main()
        self.assertEqual(exit_code.exception.code, 1)
        self.assertTrue(any("Content Understanding Layout" in str(call) and "FAIL" in str(call)
                            for call in output.call_args_list))

    def test_layout_is_the_default_for_the_script_and_workshop_api(self):
        cu = importlib.import_module("src.scripts.02_content_understanding")
        path = DATA / "invoices" / "INV-TTS-2026-118.pdf"
        with patch.object(cu, "extract_layout_genai", return_value={"invoice_number": "test"}) as layout:
            self.assertEqual(cu.extract_invoice(path, self.CFG)["invoice_number"], "test")
            layout.assert_called_once_with(path, self.CFG)

        with patch.object(cu, "config", return_value=self.CFG), \
                patch.object(cu, "extract_invoice", return_value={}) as extract, \
                patch.object(sys, "argv", ["02_content_understanding.py"]), patch("builtins.print"):
            cu.main()
        extract.assert_called_once_with(path, self.CFG, "layout-genai")

        with patch.object(workshop_api, "_load", return_value=cu), \
                patch.object(workshop_api, "config", return_value=self.CFG), \
                patch.object(cu, "extract_invoice", return_value={}) as extract:
            workshop_api.extract_invoice(path)
        extract.assert_called_once_with(path, self.CFG, "layout-genai")

    def test_pipeline_defaults_to_layout_extraction(self):
        pipeline = importlib.import_module("src.scripts.05_ap_verification_pipeline")
        filename = "INV-TTS-2026-118.pdf"
        path = DATA / "invoices" / filename
        cfg = {"chat_deployment": "test"}
        client = SimpleNamespace(responses=SimpleNamespace(
            create=unittest.mock.Mock(return_value=SimpleNamespace(output_text="memo"))
        ))
        extractor = SimpleNamespace(extract_invoice=unittest.mock.Mock(return_value=self.invoices[filename]))
        policy = SimpleNamespace(
            ensure_policy_vector_store=unittest.mock.Mock(return_value=("store", False, [])),
            ask_policy=unittest.mock.Mock(return_value="policy"),
        )
        with patch.object(pipeline, "config", return_value=cfg), \
                patch.object(pipeline, "client_for", return_value=client), \
                patch.object(pipeline, "_load_module", side_effect=[policy, extractor]), \
                patch.object(sys, "argv", ["05_ap_verification_pipeline.py", str(path)]), \
                patch("builtins.print"):
            pipeline.main()
        extractor.extract_invoice.assert_called_once_with(path, cfg, "layout-genai")

    def test_cu_fields_map_to_invoice_and_score_against_ground_truth(self):
        cu = workshop_api._load("02_content_understanding.py", "ap_cu_map_test")
        truth = self.invoices["INV-BEL-7781.pdf"]
        fields = self._cu_fields(truth)
        fields["VendorTaxId"]["valueString"] = "0 1055 59876 54 3"
        invoice = cu.cu_fields_to_invoice(fields)
        self.assertEqual(invoice["_method"], "cu-fields")
        self.assertEqual(invoice["_confidence"]["total"], 0.95)
        self.assertTrue(all(row["match"] for row in cu.compare_to_truth(invoice, truth)))
        self.assertEqual(verify_invoice(self.conn, {k: v for k, v in invoice.items() if not k.startswith("_")})
                         ["outcome"], "ON HOLD")

        invoice["lines"][0]["quantity"] = 999
        invoice["bank_account"] = "000-0-00000-0"
        failed = {row["field"]: row for row in cu.compare_to_truth(invoice, truth) if not row["match"]}
        self.assertEqual(set(failed), {"bank_account", "line 1"})
        self.assertEqual(failed["line 1"]["detail"], "quantity")

    def test_field_analyzer_is_created_once_with_thai_schema(self):
        cu = workshop_api._load("02_content_understanding.py", "ap_cu_create_test")
        with patch.object(cu, "_request", side_effect=[
            (404, {}, b'{"error": {"code": "NotFound"}}'),
            (201, {"Operation-Location": "https://example.test/op"}, b"{}"),
            (200, {}, b'{"status": "Succeeded"}'),
        ]) as request, patch.object(cu.time, "sleep"):
            self.assertEqual(cu.ensure_field_analyzer(self.CFG), "apInvoiceTh")
        put = request.call_args_list[1]
        self.assertEqual(put.kwargs["method"], "PUT")
        body = json.loads(put.kwargs["data"])
        self.assertEqual(body["baseAnalyzerId"], "prebuilt-document")
        self.assertEqual(body["models"]["completion"], "gpt-4.1")
        self.assertIn("เลขประจำตัวผู้เสียภาษี", body["fieldSchema"]["fields"]["VendorTaxId"]["description"])
        self.assertEqual(body["fieldSchema"]["fields"]["Lines"]["type"], "array")

        existing = json.dumps({"description": cu.ANALYZER_DESCRIPTION}).encode()
        with patch.object(cu, "_request", return_value=(200, {}, existing)) as request:
            self.assertEqual(cu.ensure_field_analyzer(self.CFG), "apInvoiceTh")
        request.assert_called_once()

        with patch.object(cu, "_request", return_value=(200, {}, b'{"description":"other"}')) as request:
            with self.assertRaisesRegex(RuntimeError, "different description"):
                cu.ensure_field_analyzer(self.CFG)
        request.assert_called_once()

    def test_cu_surfaces_failed_and_empty_analysis(self):
        cu = workshop_api._load("02_content_understanding.py", "ap_cu_errors_test")
        for response, error, message in (
            ({"status": "Failed", "error": {"message": "Unreadable file"}}, RuntimeError, "Unreadable file"),
            ({"status": "Succeeded", "result": {"contents": [{"markdown": " \n"}]}}, ValueError, "no invoice text"),
        ):
            with self.subTest(response=response), \
                    patch.object(cu, "_request", side_effect=[
                        (202, {"Operation-Location": "https://example.test/op"}, b""),
                        (200, {}, json.dumps(response).encode()),
                    ]), patch.object(cu.time, "sleep"), \
                    patch.object(cu, "client_for") as client, \
                    self.assertRaisesRegex(error, message):
                cu.extract_layout_genai(DATA / "invoices" / "INV-TTS-2026-118.pdf", self.CFG)
            client.assert_not_called()

    def test_chat_router_serializes_thai_context_for_responses_api(self):
        create = unittest.mock.Mock(return_value=SimpleNamespace(output_text="data"))
        client = SimpleNamespace(responses=SimpleNamespace(create=create))
        history = [{"role": "user", "content": str(index)} for index in range(12)]
        question = "ปี 2026 จ่ายเงินให้ผู้ขายรายใดมากที่สุด?"
        with patch.object(workshop_api, "config", return_value={"chat_deployment": "test"}), \
                patch.object(workshop_api, "client_for", return_value=client):
            self.assertEqual(workshop_api.route_chat(question, history), "data")
        payload = json.loads(create.call_args.kwargs["input"])
        self.assertEqual(payload["question"], question)
        self.assertEqual(payload["recent_conversation"], history[-10:])


if __name__ == "__main__":
    unittest.main()
