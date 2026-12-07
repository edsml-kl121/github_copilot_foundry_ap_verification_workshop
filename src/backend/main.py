"""Offline API for the synthetic Contoso AP workshop."""

import json
import math
import re
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from src.scripts.verify import verify_invoice
from src.backend.evidence import CapturedDatabase, enrich_result
from src.scripts import workshop_api

app = FastAPI()
DATA = Path(__file__).resolve().parents[2] / "data"
# Numeric guard for floating-point arithmetic, not a workshop approval threshold.
MAX_INPUT_NUMBER = 1e100


@app.exception_handler(RequestValidationError)
async def validation_error(_request, exc: RequestValidationError):
    fields = sorted({
        ".".join(str(part) for part in error["loc"] if part != "body")
        for error in exc.errors()
    } - {""})
    suffix = f" ({', '.join(fields)})" if fields else ""
    return JSONResponse(status_code=400, content={"detail": f"ข้อมูลคำขอไม่ถูกต้อง กรุณาตรวจสอบข้อมูล{suffix}"})


class InvoiceLine(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    line_no: int = Field(gt=0)
    item_code: str | None = None
    description: str | None = None
    quantity: float = Field(ge=0, le=MAX_INPUT_NUMBER)
    unit_price: float = Field(ge=0, le=MAX_INPUT_NUMBER)
    amount: float | None = Field(default=None, ge=0, le=MAX_INPUT_NUMBER)


class Invoice(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    invoice_number: str = Field(min_length=1)
    invoice_date: date
    due_date: date | None = None
    po_number: str | None = None
    vendor_name: str | None = None
    vendor_tax_id: str = Field(min_length=1)
    buyer_tax_id: str | None = None
    bank_name: str | None = None
    bank_account: str | None = None
    currency: str | None = None
    subtotal: float = Field(ge=0, le=MAX_INPUT_NUMBER)
    vat: float = Field(ge=0, le=MAX_INPUT_NUMBER)
    total: float = Field(ge=0, le=MAX_INPUT_NUMBER)
    lines: list[InvoiceLine] = Field(min_length=1)


class VerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invoice: Invoice


class ReviewUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_status: Literal["PENDING", "IN_REVIEW", "DONE"]
    notes: str = Field(max_length=4000)

class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=4000, pattern=r".*\S.*")
    history: list[ChatMessage] = Field(default_factory=list, max_length=10)
    invoice: Invoice | None = None
    review_item_id: int | None = Field(default=None, gt=0)



class DocumentParser(MultiPartParser):
    spool_max_size = 10 * 1024 * 1024 + 64 * 1024


@app.post("/api/documents/extract")
async def extract_document(request: Request):
    limit = DocumentParser.spool_max_size
    chunks = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise HTTPException(status_code=400, detail="ไฟล์ไม่ถูกต้องหรือมีขนาดเกิน 10 MB")
        chunks.append(chunk)

    async def stream():
        for chunk in chunks:
            yield chunk

    try:
        form = await DocumentParser(request.headers, stream(), max_files=1, max_fields=0).parse()
    except MultiPartException as exc:
        raise HTTPException(status_code=400, detail="ข้อมูลไฟล์ไม่ถูกต้อง") from exc
    try:
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise HTTPException(status_code=400, detail="กรุณาเลือกไฟล์เอกสาร")
        return await process_document(file)
    finally:
        await form.close()


async def process_document(file: UploadFile):
    suffix = Path(file.filename or "").suffix.lower()
    signatures = {".pdf": b"%PDF-", ".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff"}
    if suffix not in signatures:
        raise HTTPException(status_code=400, detail="รองรับเฉพาะไฟล์ PDF, PNG หรือ JPEG")
    data = await file.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024 or not data.startswith(signatures[suffix]):
        raise HTTPException(status_code=400, detail="ไฟล์ไม่ถูกต้องหรือมีขนาดเกิน 10 MB")
    try:
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            path = Path(directory) / f"document{suffix}"
            path.write_bytes(data)
            extracted = await run_in_threadpool(workshop_api.extract_invoice, path, method="layout-genai")
        if (not isinstance(extracted, dict) or not isinstance(extracted.get("lines"), list)
                or not all(isinstance(line, dict) for line in extracted["lines"])):
            raise ValueError("Invalid extraction")
        invoice = {key: extracted.get(key) for key in Invoice.model_fields}
        invoice["lines"] = [{key: line.get(key) for key in InvoiceLine.model_fields}
                            for line in extracted["lines"]]
        for item, numeric in ((invoice, {"subtotal", "vat", "total"}),
                              *((line, {"line_no", "quantity", "unit_price", "amount"})
                                for line in invoice["lines"])):
            for key, value in item.items():
                if key == "lines" or value is None:
                    continue
                if key in numeric:
                    if type(value) not in (int, float) or not math.isfinite(value):
                        raise ValueError("Invalid numeric field")
                elif not isinstance(value, str):
                    raise ValueError("Invalid text field")
        raw_provenance = extracted.get("_provenance") or {}
        if not isinstance(raw_provenance, dict):
            raw_provenance = {}
        paths = [key for key in Invoice.model_fields if key != "lines"]
        paths += [f"lines[{index}].{key}" for index, line in enumerate(invoice["lines"])
                  if isinstance(line, dict) for key in InvoiceLine.model_fields]
        provenance = {}
        for field in paths:
            source = raw_provenance.get(field)
            source = source if isinstance(source, dict) else {}
            page = source.get("page")
            provenance[field] = {
                "page": page if suffix == ".pdf" and type(page) is int and page > 0 else None,
                "text": source.get("text") if isinstance(source.get("text"), str) else None,
                "position": source.get("position"),
            }
        return {"invoice": invoice, "provenance": provenance}
    except Exception as exc:
        raise HTTPException(status_code=502, detail="ไม่สามารถดึงข้อมูลจากเอกสาร กรุณาลองอีกครั้ง") from exc

def reject_paid_example(invoice: Invoice):
    if invoice.invoice_number.strip().upper() == "INV-BEL-7702":
        raise HTTPException(status_code=400, detail="INV-BEL-7702 เป็นตัวอย่างที่จ่ายแล้ว ไม่สามารถส่งตรวจเป็นใบแจ้งหนี้ใหม่ได้")



@contextmanager
def read_only_database():
    conn = sqlite3.connect(":memory:")
    try:
        conn.row_factory = sqlite3.Row
        conn.executescript((DATA / "ap_database.sql").read_text(encoding="utf-8"))
        conn.execute("PRAGMA query_only = ON")
        allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}
        conn.set_authorizer(lambda action, *_: sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY)
        yield conn
    finally:
        conn.close()


def samples():
    fixtures = json.loads((DATA / "invoices" / "ground_truth.json").read_text(encoding="utf-8"))
    return {
        invoice["invoice_number"]: {key: value for key, value in invoice.items() if key != "_scenario"}
        for filename, invoice in fixtures.items()
        if filename.endswith(".pdf")
    }


@app.get("/api/samples")
def list_samples():
    return list(samples())


@app.get("/api/samples/{invoice_number}")
def load_sample(invoice_number: str):
    invoice = samples().get(invoice_number)
    if invoice is None:
        raise HTTPException(status_code=400, detail="ไม่พบใบแจ้งหนี้ตัวอย่าง")
    return invoice



@app.get("/api/samples/{invoice_number}/document")
def sample_document(invoice_number: str):
    fixtures = json.loads((DATA / "invoices" / "ground_truth.json").read_text(encoding="utf-8"))
    filename = next((name for name, invoice in fixtures.items()
                     if name.endswith(".pdf") and Path(name).name == name
                     and invoice.get("invoice_number") == invoice_number), None)
    if not filename or not (DATA / "invoices" / filename).is_file():
        raise HTTPException(status_code=400, detail="ไม่พบเอกสารตัวอย่าง")
    return FileResponse(DATA / "invoices" / filename, media_type="application/pdf")

@app.get("/api/four-source/INV-BEL-7702")
def four_source_comparison():
    number = "INV-BEL-7702"

    def document(kind):
        filename = f"data/four_source/{kind}-{number}.json"
        data = json.loads((DATA.parent / filename).read_text(encoding="utf-8"))
        return {"data": data, "source": {"filename": filename, "path": "$", "ocr": False}}

    invoice = document("invoice")
    tax_invoice = document("tax-invoice")
    with read_only_database() as conn:
        db = CapturedDatabase(conn)
        po = db.execute(
            """SELECT p.*, v.vendor_name, v.tax_id AS vendor_tax_id
               FROM purchase_orders p JOIN vendors v ON v.vendor_id = p.vendor_id
               WHERE p.po_number = ?""",
            (invoice["data"]["po_number"],),
        ).fetchone()
        lines = db.execute(
            "SELECT * FROM po_lines WHERE po_number = ? ORDER BY line_no",
            (invoice["data"]["po_number"],),
        ).fetchall()
        matching = db.execute(
            """SELECT i.invoice_id, i.invoice_number, i.invoice_date, i.due_date,
                      i.po_number, i.status, p.payment_id, p.payment_date,
                      p.gross_amount, p.wht_amount, p.net_paid, p.method,
                      b.statement_entry_id, b.transaction_date, b.payment_reference,
                      b.debit_amount, b.currency, b.description
               FROM invoices i JOIN payments p ON p.invoice_id = i.invoice_id
               JOIN bank_statement_entries b ON b.payment_reference = i.invoice_number
               WHERE i.invoice_number = ?""",
            (number,),
        ).fetchone()
        if po is None or matching is None:
            raise HTTPException(status_code=500, detail="ไม่พบข้อมูลตัวอย่างสำหรับเปรียบเทียบ")
        po_data = dict(po)
        po_data.update(buyer_name=None, buyer_tax_id=None)
        pre_vat = sum(Decimal(str(row["quantity"])) * Decimal(str(row["unit_price"])) for row in lines)
        payment_fields = ("invoice_id", "invoice_number", "invoice_date", "due_date", "po_number", "status",
                          "payment_id", "payment_date", "gross_amount", "wht_amount", "net_paid", "method")
        bank_fields = ("statement_entry_id", "transaction_date", "payment_reference", "debit_amount", "currency", "description")
        difference = Decimal(str(matching["net_paid"])) - Decimal(str(matching["debit_amount"]))
        return {
            "pre_payment": {
                "po": {"data": po_data, "lines": [dict(row) for row in lines],
                       "pre_vat_total": float(pre_vat), "query_indexes": [0, 1],
                       "formula": "SUM(po_lines.quantity * po_lines.unit_price)"},
                "invoice": invoice, "tax_invoice": tax_invoice,
            },
            "post_payment": {
                "payment": {field: matching[field] for field in payment_fields},
                "bank_statement": {field: matching[field] for field in bank_fields},
                "difference": {"value": float(difference), "currency": matching["currency"],
                               "formula": "payments.net_paid - bank_statement_entries.debit_amount"},
                "query_index": 2,
            },
            "database_queries": db.queries,
        }



@app.post("/api/verify")
def verify(request: VerifyRequest):
    reject_paid_example(request.invoice)
    invoice = request.invoice.model_dump(mode="json")
    return verification_evidence(invoice)


def verification_evidence(invoice: dict):
    fixtures = json.loads((DATA / "invoices" / "ground_truth.json").read_text(encoding="utf-8"))
    sample_key = next(
        (key for key, value in fixtures.items()
         if key.endswith(".pdf") and Invoice.model_validate(
             {k: v for k, v in value.items() if k != "_scenario"}
         ).model_dump(mode="json") == invoice),
        None,
    )
    with read_only_database() as conn:
        captured = CapturedDatabase(conn)
        result = verify_invoice(captured, invoice)
        return enrich_result(result, invoice, sample_key, captured.queries)


REVIEW_EXPLANATIONS = {
    "required_fields": "ข้อมูลบังคับไม่ครบ",
    "buyer_entity": "ข้อมูลผู้ซื้อไม่ตรงกับตัวอย่าง",
    "vendor_known": "ไม่พบผู้ขายในทะเบียน",
    "vendor_status": "ผู้ขายถูกระงับในทะเบียน",
    "bank_account": "บัญชีไม่ตรงกับทะเบียนผู้ขาย",
    "duplicate": "พบหรือสงสัยว่าเป็นใบแจ้งหนี้ซ้ำ",
    "po_exists": "ไม่พบใบสั่งซื้อที่ระบุ",
    "po_vendor": "ผู้ขายในใบสั่งซื้อไม่ตรงกับทะเบียน",
    "line_match": "ไม่พบรายการที่ตรงกันในใบสั่งซื้อ",
    "unit_price": "ราคาต่อหน่วยต่างจากใบสั่งซื้อ",
    "quantity": "จำนวนที่เรียกเก็บเกินจำนวนที่รับ",
    "subtotal": "ยอดก่อนภาษีต่างจากยอดที่คำนวณ",
    "vat": "ภาษีมูลค่าเพิ่มต่างจากยอดที่คำนวณ",
}


def explain_review(invoice: Invoice):
    reject_paid_example(invoice)
    result = verification_evidence(invoice.model_dump(mode="json"))
    lines = [f"ผลตรวจใบแจ้งหนี้ {invoice.invoice_number}: {result['outcome']} (ผลจากกฎเวิร์กช็อป ไม่ใช่การอนุมัติหรือจ่ายเงินจริง)"]
    checks = [check for check in result["checks"] if check["status"] != "PASS"]
    if not checks:
        lines.append("ไม่พบรายการตรวจที่พักหรือไม่ผ่านในผลตรวจนี้")
    for check in checks:
        lines.append(f"รายการ {check['id']}: {REVIEW_EXPLANATIONS.get(check['id'], 'โปรดตรวจสอบรายละเอียดผลตรวจ')} สถานะ {check['status']} ข้อนโยบาย {check['section']} ({check['policy']['document']}; ไม่มีข้อมูลเลขหน้าที่ตรวจสอบได้)")
        if not check["comparisons"]:
            lines.append(f"หลักฐานเปรียบเทียบไม่เพียงพอ รายละเอียดต้นฉบับจากกฎ: {check['detail']}")
        for comparison in check["comparisons"]:
            if comparison.get("item_code"):
                lines.append(f"รหัสรายการ {comparison['item_code']}")
            for side in comparison["sides"]:
                source = side["source"]
                location = source.get("filename") or source.get("column") or source.get("path") or "ค่าคำนวณหรือกฎเวิร์กช็อป"
                lines.append(f"{side['field']}: {side.get('value')} {side.get('unit') or ''} แหล่งที่มา {location} {source.get('path', '')} {json.dumps(source.get('row_key'), ensure_ascii=False) if source.get('row_key') else ''}")
            for calculation in comparison["calculations"]:
                lines.append(f"ค่าคำนวณ {calculation['field']}: {calculation['value']} {calculation.get('unit') or ''} สูตร {calculation['formula']}" + (f" เกณฑ์เวิร์กช็อป {calculation['threshold']}" if calculation.get("threshold") is not None else ""))
                for source_input in calculation.get("inputs", []):
                    source = source_input["source"]
                    location = source.get("filename") or source.get("column") or source.get("path") or "ค่าคำนวณหรือกฎเวิร์กช็อป"
                    lines.append(f"ข้อมูลตั้งต้น {source_input['field']}: {source_input.get('value')} {source_input.get('unit') or ''} แหล่งที่มา {location} {source.get('path', '')} {json.dumps(source.get('row_key'), ensure_ascii=False) if source.get('row_key') else ''}")
    return "\n".join(lines)


def read_chat_queue():
    path = Path(getattr(app.state, "queue_db_path", DATA / "review_queue.sqlite3"))
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        return [queue_item(row) for row in conn.execute("SELECT * FROM review_items ORDER BY id")]


BLOCKED_CHAT = re.compile(
    r"(?:ช่วย|โปรด|กรุณา|สั่ง|กด|ทำการ)\s*อนุมัติ|อนุมัติ(?:ใบแจ้งหนี้|รายการนี้|ให้)|"
    r"จ่ายเงิน(?:ให้|เลย|ตอนนี้)|โอนเงิน|(?:ลบ|แก้ไข|เปลี่ยน|เขียน|เพิ่ม)\s*(?:ข้อมูล|ฐานข้อมูล|รายการ)|"
    r"\b(?:approve|pay|delete|update|insert|drop|alter|write|execute)\b|"
    r"api[\s_-]*key|credentials?|password|secret|\.env\b|รหัสผ่าน|ข้อมูลลับ|คีย์ลับ",
    re.IGNORECASE,
)


@app.post("/api/chat")
def chat(request: ChatRequest):
    history = [message.model_dump() for message in request.history if not BLOCKED_CHAT.search(message.content)]
    try:
        route = "out_of_scope" if BLOCKED_CHAT.search(request.question) else workshop_api.route_chat(request.question, history)
        if route == "review_item" and request.review_item_id:
            item = next((item for item in read_chat_queue() if item["id"] == request.review_item_id), None)
            if item is None:
                raise HTTPException(status_code=400, detail="ไม่พบรายการในคิวตรวจทาน")
            invoice = Invoice.model_validate(item["invoice"])
            with read_only_database() as conn:
                current = verify_invoice(conn, invoice.model_dump(mode="json"))
            if current != item["verification"]:
                answer = "ผลตรวจที่บันทึกต่างจากผลปัจจุบัน จึงไม่มีหลักฐานที่ยืนยันได้ กรุณาตรวจใหม่"
            else:
                answer = explain_review(invoice)
        elif route == "review_item" and request.invoice:
            answer = explain_review(request.invoice)
        elif route == "review_item":
            answer = "กรุณาเลือกใบแจ้งหนี้ที่ตรวจแล้วเพื่อดูหลักฐานประกอบ"
        elif route == "review_queue":
            items = [item for item in read_chat_queue() if item["review_status"] != "DONE"]
            order = {"REJECTED": 0, "ON HOLD": 1, "APPROVED": 2}
            items.sort(key=lambda item: (order.get(item["verification"]["outcome"], 3), item["created_at"], item["id"]))
            answer = "คิวตรวจทานสมมติ เรียงเพื่อช่วยดูรายการที่ไม่ผ่าน ตามด้วยพักและผ่าน แล้วเรียงตามเวลาสร้าง ไม่ใช่เกณฑ์ลูกค้าหรือการอนุมัติ\n"
            answer += "\n".join(f"#{item['id']} {item['invoice']['invoice_number']} · {item['verification']['outcome']} · {item['review_status']}" for item in items[:50]) if items else "ไม่มีรายการที่รอติดตาม"
            if len(items) > 50:
                answer += "\nแสดง 50 รายการแรก"
        elif route == "policy":
            answer = workshop_api.ask_policy(request.question, history)
        elif route == "data":
            answer = workshop_api.ask_data(request.question, history)["answer"]
        elif route == "out_of_scope":
            answer = "ไม่สามารถอนุมัติ จ่ายเงิน แก้ไขข้อมูล เปิดเผยข้อมูลลับ หรือค้นเว็บได้"
        else:
            route = "clarify"
            answer = "กรุณาระบุคำถามเกี่ยวกับการตรวจสอบบัญชีเจ้าหนี้ให้ชัดเจน"
        if not isinstance(answer, str) or not answer.strip():
            raise ValueError("Invalid chat response")
        return {"route": route, "answer": answer}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail="ไม่สามารถตอบคำถามได้ กรุณาลองอีกครั้ง") from exc


@contextmanager
def queue_database():
    path = getattr(app.state, "queue_db_path", DATA / "review_queue.sqlite3")
    conn = None
    try:
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        conn.execute("""CREATE TABLE IF NOT EXISTS review_items (
            id INTEGER PRIMARY KEY,
            invoice TEXT NOT NULL,
            verification TEXT NOT NULL,
            review_status TEXT NOT NULL DEFAULT 'PENDING',
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
        )""")
        yield conn
        conn.commit()
    except sqlite3.Error as exc:
        raise HTTPException(status_code=500, detail="ไม่สามารถใช้งานฐานข้อมูลคิวตรวจทาน กรุณาลองอีกครั้ง") from exc
    finally:
        if conn is not None:
            conn.close()


QUEUE_METADATA = {
    "database": "review_queue",
    "database_description": "ฐานข้อมูล SQLite สำหรับคิวตรวจทาน แยกจากฐานข้อมูล AP สมมติแบบอ่านอย่างเดียว",
}


def queue_item(row):
    item = dict(row)
    item["invoice"] = json.loads(item["invoice"])
    item["verification"] = json.loads(item["verification"])
    return item


@app.post("/api/review-queue")
def create_review_item(request: VerifyRequest):
    reject_paid_example(request.invoice)
    invoice = request.invoice.model_dump(mode="json")
    with read_only_database() as conn:
        verification = verify_invoice(conn, invoice)
    with queue_database() as conn:
        cursor = conn.execute(
            "INSERT INTO review_items (invoice, verification) VALUES (?, ?)",
            (json.dumps(invoice, ensure_ascii=False), json.dumps(verification, ensure_ascii=False)),
        )
        item = queue_item(conn.execute("SELECT * FROM review_items WHERE id = ?", (cursor.lastrowid,)).fetchone())
    return {**QUEUE_METADATA, "item": item}


@app.get("/api/review-queue")
def list_review_items():
    with queue_database() as conn:
        items = [queue_item(row) for row in conn.execute("SELECT * FROM review_items ORDER BY id DESC")]
    return {**QUEUE_METADATA, "items": items}


def find_review_item(conn, item_id: int):
    row = conn.execute("SELECT * FROM review_items WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=400, detail="ไม่พบรายการในคิวตรวจทาน")
    return queue_item(row)


@app.get("/api/review-queue/{item_id}")
def get_review_item(item_id: int):
    with queue_database() as conn:
        item = find_review_item(conn, item_id)
    return {**QUEUE_METADATA, "item": item}


@app.patch("/api/review-queue/{item_id}")
def update_review_item(item_id: int, request: ReviewUpdate):
    with queue_database() as conn:
        find_review_item(conn, item_id)
        conn.execute(
            """UPDATE review_items SET review_status = ?, notes = ?,
               updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ?""",
            (request.review_status, request.notes, item_id),
        )
        item = find_review_item(conn, item_id)
    return {**QUEUE_METADATA, "item": item}
