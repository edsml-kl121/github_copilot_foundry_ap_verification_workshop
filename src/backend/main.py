"""Offline API for the synthetic Contoso AP workshop."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from src.scripts.verify import verify_invoice
from src.backend.evidence import CapturedDatabase, enrich_result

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
    lines: list[InvoiceLine]


class VerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invoice: Invoice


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


@app.post("/api/verify")
def verify(request: VerifyRequest):
    invoice = request.invoice.model_dump(mode="json")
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
