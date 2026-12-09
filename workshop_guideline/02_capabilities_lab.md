# Lab 2: Capabilities

**Goal:** try document extraction, policy search, Text2SQL and the rules pipeline. **Time: 25 minutes.**

**The client discovery.** Finance described manual AP document review. The requested direction is to use OCR and AI to read and compare documents, then surface mismatches for people to review:

```
Purchase Order + Invoice + Tax Invoice -> identify differences for human review
Payment + Bank Statement              -> possible follow-on reconciliation
```

Client fields and rules are unconfirmed. The Contoso fixtures are fictional.

| Capability | AP question | Script in `src/scripts/` |
|---|---|---|
| Content Understanding | What does this invoice say? | `02_content_understanding.py` |
| Vector Search | What does our policy say? | `03_vector_search.py` |
| Text2SQL | What do our records say? | `04_text2sql.py` |
| All together + rules | What should a reviewer look at? | `05_ap_verification_pipeline.py` |

## Lab 2.1: Warm-up chat

```bash
python src/scripts/01_basic_chat.py
```

## Lab 2.2: Extract invoice fields

```bash
python src/scripts/02_content_understanding.py --method layout-genai data/invoices/INV-TTS-2026-118.pdf
python src/scripts/02_content_understanding.py --method layout-genai data/invoices/INV-BEL-7781_scan.png
python src/scripts/02_content_understanding.py --method layout-genai data/invoices/INV-ENG-2026-001.pdf
```

These commands use the prebuilt Layout analyzer, followed by the chat model to extract fields from fictional Thai and English invoices. No CU model defaults or custom analyzer setup is needed.

![Content Understanding script help](../images/lab2-cu-cli-terminal.png)

## Lab 2.3: Vector Search (ask the policy)

```bash
python src/scripts/03_vector_search.py
python src/scripts/03_vector_search.py "ต้องเก็บใบแจ้งหนี้ไว้นานเท่าไร?"
```

Ask about the fictional policy's price variance and a bank-account change. The answer lists cited files and PDF page numbers. The script indexes each policy page separately; an existing vector store created with the whole PDF may show a file without a page number. File Search and model responses may incur Azure charges.

## Lab 2.4: Text2SQL (ask the database)

```bash
python src/scripts/04_text2sql.py
python src/scripts/04_text2sql.py "ลบใบแจ้งหนี้ที่ถูกปฏิเสธทั้งหมด"
```

Ask which invoices are on hold. Then try the delete request and inspect the read-only guardrail.

If SQL validation or execution fails, the script sends the failed SQL, error and schema back to the model for correction, with **three attempts total**. Every attempt must pass the read-only guard, and SQLite also blocks writes. If all attempts fail, the script reports `[blocked]` and does not generate an answer. Repairs make extra model calls and may incur Azure charges; inspect the final SQL and rows even when execution succeeds.

Try the fictional bank-statement data:

```bash
python src/scripts/04_text2sql.py "เปรียบเทียบยอดจ่ายสุทธิกับรายการเดินบัญชีของ INV-BEL-7702"
```

Inspect the SQL and rows: the payment is THB 43,248 and the statement debit is THB 42,800. The mismatch is for human review, not a confirmed reconciliation or a payment action. The database also includes a payment without a statement entry and a statement entry without a payment. References and matching rules are fictional and need client confirmation.

## Lab 2.5: Everything together

```bash
python src/scripts/05_ap_verification_pipeline.py --extractor layout-genai
python src/scripts/05_ap_verification_pipeline.py --extractor layout-genai data/invoices/INV-BEL-7781_scan.png
```

```
EXTRACT (Content Understanding) -> RULES (verify.py decides) -> POLICY (File Search) -> MEMO (LLM, Thai)
```

`verify_invoice` alone decides the synthetic outcome. The model only explains it.

Verify the received quantities for `PO-2026-0103` in the fictional database:

```bash
python src/scripts/04_text2sql.py "สำหรับ PO-2026-0103 ได้รับสินค้าเฉพาะรหัส LOG-BKK-RYG แล้วทั้งหมดกี่หน่วย โดยไม่รวมรหัสสินค้าอื่น?"
python src/scripts/04_text2sql.py "สำหรับ PO-2026-0103 ได้รับสินค้าเฉพาะรหัส LOG-FUEL แล้วทั้งหมดกี่หน่วย โดยไม่รวมรหัสสินค้าอื่น?"
```

Expected received quantities: **100** for `LOG-BKK-RYG` and **5** for `LOG-FUEL`, compared with invoiced quantities of **120** and **6**. Inspect the generated SQL and rows: each query must filter by both PO number and item code, joining `grn_lines` to `po_lines` on `po_number` and `line_no`. A result of **105** combines both items and does not answer either item-specific question.

Continue to [Lab 3](03_agentdev.md).
